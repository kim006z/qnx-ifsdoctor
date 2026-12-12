"""Static rules for QNX boot image buildfiles.

Every rule is written so that a reader can check the reasoning from the
buildfile alone; where a rule depends on an assumption (for example that a
shared image links against libc), the assumption is named in the message and
documented in docs/format-notes.md.
"""

from __future__ import annotations

import os
from typing import Dict, Iterable, List, Optional

from .model import Buildfile, Entry, ImageNode, Issue, Report

#: Words handled by the buildfile script interpreter itself (mkifs boot script),
#: so they must not be reported as "program missing from the image".
SCRIPT_BUILTINS = {
    "reopen", "display_msg", "waitfor", "procmgr_symlink", "export", "if", "then",
    "else", "fi", "while", "do", "done", "echo", "printf", "set", "cd", "sleep",
    "true", "false", "shift", "test", "read", "umask", "unset", "source",
}

#: Names that look like a QNX binary even when the source file is unavailable.
BINARY_PREFIXES = (
    "startup-", "procnto", "devc-", "io-pkt", "io-", "pci-server", "slogger2",
    "pipe", "mqueue", "fs-", "dumper", "app", "sh",
)

LIBRARY_MARKERS = (".so", ".so.", "libc")

DEFAULT_SIZE_LIMIT = 16 * 1024 * 1024  # a boot image this large is usually a mistake


def _basename(path: str) -> str:
    return path.rstrip("/").rsplit("/", 1)[-1]


def _looks_like_binary(name: str) -> bool:
    base = _basename(name)
    if base.startswith(BINARY_PREFIXES):
        return True
    if base.endswith((".so", ".so.4", ".so.5", ".so.6")):
        return False
    return False


def _is_library(name: str) -> bool:
    base = _basename(name)
    return ".so" in base or base.startswith("lib")


def _file_size(path: str, root: Optional[str]) -> int:
    if not root:
        return 0
    candidate = os.path.join(root, path.lstrip("./"))
    try:
        if os.path.isfile(candidate):
            return os.path.getsize(candidate)
    except OSError:
        return 0
    return 0


def _src_exists(entry: Entry, root: Optional[str]) -> Optional[bool]:
    """True/False when we can check the source file, None when we cannot.

    Only relative paths with a directory part are treated as project files.
    A bare name (`libc.so`, `devc-ser8250`) and an absolute path are resolved by
    mkifs from the QNX SDP search path, so their absence here says nothing.
    """
    if not root or not entry.src or entry.is_link or entry.is_ditto:
        return None
    src = entry.src
    if src.startswith("$") or src.startswith("+") or src.startswith("/"):
        return None
    if "/" not in src:
        return None
    return os.path.exists(os.path.join(root, src.lstrip("./")))


def check(build: Buildfile, root: Optional[str] = None, size_limit: int = DEFAULT_SIZE_LIMIT,
          script_check: bool = True) -> Report:
    """Run every rule against a parsed buildfile."""
    report = Report(buildfile=build.path)
    issues = report.issues

    # --- parse errors --------------------------------------------------
    for problem in build.errors:
        issues.append(Issue("E001", "error", f"buildfile syntax: {problem.message}", problem.line,
                            "Fix the syntax before mkifs sees it; mkifs stops at the first bad line."))

    sections = build.sections
    bootstraps = [s for s in sections if s.is_bootstrap]

    # --- structure -----------------------------------------------------
    if not bootstraps:
        issues.append(Issue("E010", "error", "no .bootstrap section: the image would have no startup and kernel",
                            0, "Add `[virtual=x86_64,raw] .bootstrap = { startup-x86_64 procnto-smp-instr }`."))
    elif len(bootstraps) > 1:
        for extra in bootstraps[1:]:
            issues.append(Issue("E011", "error", f"second .bootstrap section (first one is on line {bootstraps[0].line})",
                                extra.line, "mkifs builds one image per invocation; keep a single .bootstrap."))

    for bootstrap in bootstraps[:1]:
        programs = [c.program for c in bootstrap.commands if c.program]
        if programs and not _basename(programs[0]).startswith("startup-"):
            issues.append(Issue("E012", "error",
                                f"the first line of .bootstrap runs `{programs[0]}`, not a startup-* image",
                                bootstrap.commands[0].line if bootstrap.commands else bootstrap.line,
                                "The first program in .bootstrap must be the board startup (startup-x86_64, startup-imx8...) "
                                "followed by the kernel."))
        if not any("procnto" in p for p in programs):
            issues.append(Issue("W013", "warning", ".bootstrap does not start procnto",
                                bootstrap.line, "Without the QNX kernel the image boots into nothing."))

    if not build.scripts:
        issues.append(Issue("W014", "warning", "no [+script] section: the boot script is empty",
                            0, "Most images need a script that starts drivers and mounts filesystems."))

    # --- entries -------------------------------------------------------
    seen: Dict[str, Entry] = {}
    for entry in build.entries:
        if entry.dest in seen:
            issues.append(Issue("E020", "error",
                                f"duplicate image path {entry.dest} (already added on line {seen[entry.dest].line})",
                                entry.line, "mkifs keeps the last one; delete the earlier entry if that is not intended."))
        else:
            seen[entry.dest] = entry

        if entry.attributes.perms is not None and not _valid_octal(entry.attributes.perms):
            issues.append(Issue("W021", "warning",
                                f"perms `{entry.attributes.perms}` on {entry.dest} is not an octal mode",
                                entry.line, "Use a mode such as 0644 or 0755."))

        if entry.is_link:
            target = entry.src or ""
            if not target.startswith("/"):
                issues.append(Issue("W022", "warning",
                                    f"symlink {entry.dest} points at relative target `{target}`",
                                    entry.line, "Link targets inside an image are absolute, e.g. /dev/ser1."))
            elif target.startswith("/proc/boot/") and target not in seen:
                issues.append(Issue("W023", "warning",
                                    f"symlink {entry.dest} points at {target}, which the image does not contain",
                                    entry.line, "Add the target file to the buildfile or point the link somewhere that exists."))

        exists = _src_exists(entry, root)
        if exists is False:
            issues.append(Issue("E024", "error",
                                f"source file `{entry.src}` for {entry.dest} is not on disk under {root}",
                                entry.line, "mkifs fails on a missing source; fix the path or the working directory."))

    # --- libraries and binaries ---------------------------------------
    binaries = [e for e in build.entries if _looks_like_binary(e.src or e.dest)]
    libraries = [e for e in build.entries if _is_library(e.src or e.dest)]
    has_libc = any("libc" in _basename(e.dest) for e in libraries)
    if binaries and not has_libc:
        issues.append(Issue("W030", "warning",
                            "the image contains programs but no libc: dynamically linked QNX programs will not start",
                            binaries[0].line,
                            "Add `libc.so` (mkifs resolves it from the QNX SDP) unless every program is statically linked."))

    # --- boot script ---------------------------------------------------
    if script_check:
        available = {_basename(e.dest) for e in build.entries}
        for script in build.scripts:
            for command in script.commands:
                program = command.program
                if not program:
                    continue
                base = _basename(program)
                if base in SCRIPT_BUILTINS:
                    continue
                if program.startswith("$"):
                    continue
                if base in available:
                    continue
                issues.append(Issue("W031", "warning",
                                    f"boot script runs `{base}`, but the image does not contain it",
                                    command.line,
                                    "Add the program to the buildfile, or drop the line if it is handled elsewhere."))

    # --- image simulation ---------------------------------------------
    nodes: List[ImageNode] = []
    total = 0
    for entry in build.entries:
        if entry.is_link:
            nodes.append(ImageNode(path=entry.dest, kind="link", target=entry.src, line=entry.line))
            continue
        if entry.is_ditto:
            nodes.append(ImageNode(path=entry.dest, kind="dir", line=entry.line, perms=entry.attributes.perms))
            continue
        size = _file_size(entry.src or "", root)
        total += size
        nodes.append(ImageNode(path=entry.dest, kind="file", size=size, perms=entry.attributes.perms, line=entry.line))

    report.nodes = nodes
    report.total_bytes = total

    if total > size_limit:
        issues.append(Issue("W040", "info",
                            f"image data is {total / (1024 * 1024):.1f} MiB, above the {size_limit / (1024 * 1024):.0f} MiB review threshold",
                            0, "Check for debug binaries or directories added with [ditto]."))

    if not build.entries:
        issues.append(Issue("W041", "warning", "the buildfile adds no files to the image", 0,
                            "An image with only a bootstrap has no /proc/boot to run anything from."))

    return report


def _valid_octal(value: str) -> bool:
    try:
        parsed = int(value, 8)
    except (TypeError, ValueError):
        return False
    return 0 <= parsed <= 0o7777
