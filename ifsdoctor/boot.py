"""Boot-script order and service-dependency analysis for QNX images.

`mkifs` will happily build an image whose boot script asks for things that do
not exist yet: a filesystem mounted before the storage driver published its
device node, `dhcpcd` started before the network stack, `reopen /dev/ser1`
before a serial driver.  On target that is one failed boot per mistake.

This module turns the script section into an ordered list of steps, tracks the
capabilities each step provides, and reports the first step that consumes a
capability nothing has provided yet.  Everything is static: no QNX host, no
target, no guessing about hardware that the buildfile does not mention.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .model import Buildfile, Command, Edit, Entry, Fix, Issue

# --- program families -------------------------------------------------------

STORAGE_DRIVERS = (
    "devb-eide", "devb-sdmmc", "devb-umass", "devb-nvme", "devb-ahci",
    "devb-ram", "devb-loop", "devb-virtio",
)
NET_STACKS = ("io-sock", "io-pkt-v6-hc", "io-pkt-v4-hc", "io-pkt-v6", "io-pkt-v4", "io-pkt")
NET_APPS = (
    "dhcpcd", "ifconfig", "ntpd", "ntpdate", "sshd", "inetd", "telnetd", "ftpd",
    "ping", "route", "tcpdump", "wpa_supplicant", "curl", "wget", "mount_nfs",
)
SERIAL_DRIVERS = ("devc-ser", "devc-virtio-ser", "devc-pl011", "devc-8250")
MOUNT_PROGRAMS = ("mount", "fs-nfs3", "fs-cifs", "fs-ssh", "fs-qnx6", "fs-dos", "fs-ext2")
#: Programs the boot script interpreter runs itself — they provide nothing and
#: consume nothing, so they are timeline noise at worst.
SCRIPT_WORDS = {
    "reopen", "display_msg", "waitfor", "procmgr_symlink", "export",
    "if", "then", "else", "fi", "while", "do", "done", "echo", "printf",
    "set", "cd", "sleep", "true", "false", "shift", "test", "read", "umask",
    "unset", "source", "on", "sloginfo",
}

CAP_STORAGE = "storage"
CAP_NET = "network stack"
CAP_NET_IF = "network interface"
CAP_SERIAL = "serial device"
CAP_MOUNT = "filesystem"

#: Rough per-step costs, used only for the boot-time estimate in the report.
#: They are order-of-magnitude numbers from typical QNX targets, not measurements.
ESTIMATE_MS = {
    "startup": 150,
    "kernel": 220,
    "serial-driver": 180,
    "storage-driver": 420,
    "network-stack": 260,
    "network-app": 90,
    "dhcp": 900,
    "mount": 120,
    "service": 120,
    "waitfor": 140,
    "reopen": 20,
    "words": 10,
    "other": 60,
}


def _base(path: str) -> str:
    return path.rstrip("/").rsplit("/", 1)[-1]


def program_of(command: Command) -> Optional[str]:
    return command.program


def role_of(program: str) -> str:
    base = _base(program)
    if base.startswith("startup-"):
        return "startup"
    if "procnto" in base:
        return "kernel"
    if base.startswith(STORAGE_DRIVERS):
        return "storage-driver"
    if base in NET_STACKS:
        return "network-stack"
    if base.startswith("devc-ser") or base.startswith(SERIAL_DRIVERS):
        return "serial-driver"
    if base in MOUNT_PROGRAMS:
        return "mount"
    if base == "waitfor":
        return "waitfor"
    if base == "reopen":
        return "reopen"
    if base == "dhcpcd":
        return "dhcp"
    if base in NET_APPS:
        return "network-app"
    if base in SCRIPT_WORDS:
        return "words"
    return "service"


@dataclass
class BootStep:
    """One executable line of a script section, with what it needs and gives."""

    index: int
    line: int
    section: str
    text: str
    program: str
    role: str
    provides: List[str] = field(default_factory=list)
    requires: List[str] = field(default_factory=list)
    devices: List[str] = field(default_factory=list)
    target: Optional[str] = None          # waitfor / reopen / mount source
    estimate_ms: int = 0
    at_ms: int = 0
    depends_on: List[int] = field(default_factory=list)

    def as_dict(self) -> Dict[str, object]:
        return {
            "index": self.index,
            "line": self.line,
            "program": self.program,
            "role": self.role,
            "text": self.text,
            "provides": self.provides,
            "requires": self.requires,
            "devices": self.devices,
            "estimate_ms": self.estimate_ms,
            "at_ms": self.at_ms,
            "depends_on": self.depends_on,
        }


@dataclass
class BootAnalysis:
    steps: List[BootStep]
    total_ms: int
    provided_at: Dict[str, int]
    devices_at: Dict[str, int]
    issues: List[Issue]

    def as_dict(self) -> Dict[str, object]:
        return {
            "total_ms": self.total_ms,
            "steps": [step.as_dict() for step in self.steps],
            "provided_at": self.provided_at,
        }


def _arguments(text: str) -> List[str]:
    tokens = text.split()
    while tokens and "=" in tokens[0]:
        tokens.pop(0)
    return tokens[1:] if tokens else []


def _device_nodes(args: List[str]) -> List[str]:
    nodes: List[str] = []
    for token in args:
        if token.startswith("/dev/"):
            nodes.append(token)
            continue
        if token.startswith("automount="):
            value = token.split("=", 1)[1]
            device = value.split(":", 1)[0]
            if device:
                nodes.append("/dev/" + device.lstrip("/"))
            continue
        if token.startswith("blk") or token.startswith("mount="):
            continue
    return nodes


def _classify(command: Command, index: int) -> Optional[BootStep]:
    program = command.program
    if not program:
        return None
    base = _base(program)
    role = role_of(base)
    args = _arguments(command.text)
    step = BootStep(
        index=index,
        line=command.line,
        section=command.section,
        text=command.text,
        program=base,
        role=role,
    )

    if role == "storage-driver":
        step.provides = [CAP_STORAGE]
        step.devices = _device_nodes(args)
        if not step.devices:
            # A driver without an explicit device still publishes the usual names.
            step.devices = ["/dev/hd0"]
    elif role == "network-stack":
        step.provides = [CAP_NET]
        if "-d" in args or any(a.startswith("-d") and len(a) > 2 for a in args):
            step.provides.append(CAP_NET_IF)
        if "-m" in args and "phy" in args:
            # io-sock -m phy needs a devnp-* driver later; not an interface yet.
            step.provides = [CAP_NET]
    elif role == "serial-driver":
        step.provides = [CAP_SERIAL]
        step.devices = _device_nodes(args) or ["/dev/ser1"]
    elif role == "mount":
        step.requires = [CAP_STORAGE]
        source = None
        for token in args:
            if token.startswith("/dev/"):
                source = token
                break
        step.target = source
    elif role == "network-app":
        step.requires = [CAP_NET]
    elif role == "dhcp":
        step.requires = [CAP_NET, CAP_NET_IF]
    elif role == "waitfor":
        step.target = args[0] if args else None
        step.estimate_ms = ESTIMATE_MS["waitfor"]
    elif role == "reopen":
        step.target = args[0] if args else None
        if step.target and step.target.startswith("/dev/ser"):
            step.requires = [CAP_SERIAL]

    if not step.estimate_ms:
        step.estimate_ms = ESTIMATE_MS.get(role, ESTIMATE_MS["other"])
    return step


def build_steps(build: Buildfile) -> List[BootStep]:
    """Every executable line, in the order mkifs would run it.

    The bootstrap runs first (startup, then the kernel); the scripts follow.
    Bootstrap steps carry index -1 because they are not part of the numbered
    script timeline, but they still cost boot time and are shown in the report.
    """
    steps: List[BootStep] = []
    for section in build.sections:
        if not section.is_bootstrap:
            continue
        for command in section.commands:
            program = command.program
            if not program:
                continue
            role = role_of(_base(program))
            if role not in ("startup", "kernel"):
                continue
            steps.append(BootStep(index=-1, line=command.line, section=section.name,
                                  text=command.text, program=_base(program), role=role,
                                  estimate_ms=ESTIMATE_MS.get(role, 100)))
    for section in build.scripts:
        for command in section.commands:
            step = _classify(command, len([s for s in steps if s.index >= 0]))
            if step is not None:
                steps.append(step)
    return steps


def _image_paths(build: Buildfile) -> List[str]:
    paths = [entry.dest for entry in build.entries]
    return paths


def analyse(build: Buildfile, image_entries: Optional[List[Entry]] = None) -> BootAnalysis:
    """Order the boot script and find steps that consume a missing capability."""
    steps = build_steps(build)
    issues: List[Issue] = []
    provided_at: Dict[str, int] = {}
    devices_at: Dict[str, int] = {}
    mounted: List[str] = []
    seen_waitfor: Dict[str, int] = {}
    seen_stack: Dict[str, int] = {}
    has_mount = any(step.role == "mount" for step in steps)
    storage_driver_seen = False
    waitfor_seen = False

    # Walk in boot order; a step can only use what an earlier step provided.
    at = 0
    for step in steps:
        # --- checks that look backwards -----------------------------------
        if step.role == "mount":
            if CAP_STORAGE not in provided_at:
                issues.append(Issue(
                    "E101", "error",
                    f"boot script mounts at {step.target or 'a filesystem'} before any storage driver is started",
                    step.line,
                    "Start the blk driver first (e.g. `devb-eide blk automount=hd0t179:/:qnx6`) and `waitfor` its device "
                    "node; a mount with no driver behind it fails and the rest of the script runs against a missing path."))
            elif step.target and not waitfor_seen:
                issues.append(Issue(
                    "W103", "warning",
                    f"mount of {step.target} runs without a preceding `waitfor` on the device",
                    step.line,
                    f"Insert `waitfor {step.target}` after the storage driver: mkifs does not wait for the driver to "
                    "publish its node, and a mount that races the driver is the classic intermittent boot failure.",
                    fix=Fix(summary=f"wait for {step.target} before mounting it",
                            edits=[Edit(line=step.line, action="insert_before",
                                        text=f"    waitfor {step.target}",
                                        note="mkifs does not wait for a driver to publish its device node")],
                            safe=True)))
            mountpoint = _mountpoint(_arguments(step.text))
            if mountpoint and image_entries is not None:
                dests = {entry.dest for entry in image_entries}
                created = mountpoint in dests or any(
                    dest.startswith(mountpoint.rstrip("/") + "/") for dest in dests)
                if not created and mountpoint != "/":
                    issues.append(Issue(
                        "W112", "warning",
                        f"mount point {mountpoint} is not created by this image",
                        step.line,
                        "Add the directory to the buildfile (a file under it, or an explicit entry) so the mount has "
                        "somewhere to land."))
            mounted.append(step.target or "?")
        if step.role in ("network-app", "dhcp"):
            if CAP_NET not in provided_at:
                issues.append(Issue(
                    "E102", "error",
                    f"`{step.program}` runs before the network stack is started",
                    step.line,
                    "Start io-sock (or io-pkt) first. Without the stack there is no /dev/socket and the command exits "
                    "at boot with 'no such device'."))
            elif step.role == "dhcp" and CAP_NET_IF not in provided_at:
                issues.append(Issue(
                    "W106", "warning",
                    "dhcpcd runs before any network interface exists",
                    step.line,
                    "Give the stack a driver (`io-sock -d e1000` or `-m phy` plus a devnp-* driver) before dhcpcd, "
                    "or dhcpcd will retry against nothing."))
        if step.role == "reopen" and step.target and step.target.startswith("/dev/ser"):
            if CAP_SERIAL not in provided_at:
                issues.append(Issue(
                    "W105", "warning",
                    f"`reopen {step.target}` before a serial driver is started",
                    step.line,
                    "Start devc-ser* for the port first; otherwise the console never opens and boot diagnostics are lost."))
        if step.role == "waitfor" and step.target in seen_waitfor:
            issues.append(Issue(
                "W108", "info",
                f"`waitfor {step.target}` is issued twice (first on line {seen_waitfor[step.target]})",
                step.line,
                "One waitfor is enough; the second only costs boot time."))
        if step.role == "network-stack":
            if step.program in seen_stack:
                issues.append(Issue(
                    "W114", "warning",
                    f"`{step.program}` is started twice (first on line {seen_stack[step.program]})",
                    step.line,
                    "A second stack instance fails to bind the same sockets; delete the second start.",
                    fix=Fix(summary=f"delete the second {step.program} start",
                            edits=[Edit(line=step.line, action="delete",
                                        note="one stack instance per image")],
                            safe=True)))
            seen_stack.setdefault(step.program, step.line)
        if step.role == "storage-driver":
            storage_driver_seen = True

        # --- record what this step provides --------------------------------
        for capability in step.provides:
            provided_at.setdefault(capability, step.index if step.index >= 0 else -1)
            step.depends_on = step.depends_on
        for device in step.devices:
            devices_at.setdefault(device, step.index)
        if step.role == "waitfor" and step.target:
            waitfor_seen = True
            seen_waitfor.setdefault(step.target, step.line)
            # A waitfor does not create the node; it only waits for one that a
            # driver is expected to publish. Registering it here would make
            # W107 unable to fire at all.
        if step.role == "network-stack":
            args = _arguments(step.text)
            has_driver = any(arg == "-d" or arg.startswith("-d") for arg in args)
            has_module = any(arg == "-m" or arg.startswith("-m") for arg in args)
            if not has_driver and not has_module:
                issues.append(Issue(
                    "W104", "warning",
                    f"`{step.program}` is started without a driver or module",
                    step.line,
                    "Give it a driver (`-d e1000`) or a module (`-m phy`) — otherwise the stack runs with no interface."))
            elif not has_driver and has_module and image_entries is not None:
                driver_present = any(
                    entry.dest.rsplit("/", 1)[-1].startswith("devnp-") for entry in image_entries)
                if not driver_present:
                    issues.append(Issue(
                        "W116", "warning",
                        f"`{step.program} -m phy` loads the phy module, but the image has no devnp-* driver",
                        step.line,
                        "Add the network driver for the board (e.g. `devnp-e1000.so`) and load it after the stack, "
                        "or the stack comes up with no interface."))

        # --- timeline estimate --------------------------------------------
        at += step.estimate_ms
        step.at_ms = at

    # waitfor targets that nothing in the image creates
    if image_entries is not None:
        image_paths = {entry.dest for entry in image_entries}
        for step in steps:
            if step.role != "waitfor" or not step.target:
                continue
            target = step.target
            if target in image_paths:
                continue
            provider = target in devices_at
            if not provider:
                issues.append(Issue(
                    "W107", "warning",
                    f"`waitfor {target}` waits for a node nothing in this image creates",
                    step.line,
                    "Either the driver that publishes it is missing from the buildfile, or the wait will time out "
                    "(mkifs waits only so long) and the boot continues without it."))

    # Dependency edges: which earlier step provided the thing a step consumes.
    for step in steps:
        for capability in step.requires:
            provider = provided_at.get(capability)
            if provider is not None and provider not in step.depends_on and provider != step.index:
                step.depends_on.append(provider)

    for issue in issues:
        issue.category = "boot"

    return BootAnalysis(
        steps=steps,
        total_ms=at,
        provided_at=provided_at,
        devices_at=devices_at,
        issues=issues,
    )


def _mountpoint(args: List[str]) -> Optional[str]:
    """The destination argument of `mount ... src dest`, if there is one."""
    positional = [arg for arg in args if not arg.startswith("-")]
    if len(positional) >= 2:
        return positional[-1]
    if len(positional) == 1 and positional[0].startswith("/dev/"):
        return None
    return None


def render_timeline(analysis: BootAnalysis) -> str:
    """A compact text timeline for the CLI (`--boot`)."""
    lines = ["boot order · estimated, from the script section only", ""]
    for step in analysis.steps:
        if step.index < 0:
            continue
        label = f"{step.at_ms:>6} ms"
        needs = f"  needs {', '.join(step.requires)}" if step.requires else ""
        gives = f"  provides {', '.join(step.provides)}" if step.provides else ""
        lines.append(f"  {label}  L{step.line:<3} {step.program:<16}{needs}{gives}")
    lines.append("")
    lines.append(f"  estimated total {analysis.total_ms} ms over {len([s for s in analysis.steps if s.index >= 0])} steps")
    return "\n".join(lines)
