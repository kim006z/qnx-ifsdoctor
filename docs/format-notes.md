# What ifsdoctor models, and what it does not

This file exists so that a reviewer can tell the difference between "the tool checked this" and "the
tool stayed quiet". Everything below is about the *input* format (`mkifs` buildfiles), not about the
image format itself.

## Modelled

- **Sections**: `NAME = { ... }` with attributes in front. `.bootstrap` is treated as the bootstrap
  section; any section carrying `[+script]` or `[+rawscript]` is treated as a boot script. Other
  sections are file lists.
- **Attributes**: `virtual=`, `type=link`, `type=file`, `data=copy`, `perms=`, `uid=`, `gid=`,
  `ditto`, `+script`, `+rawscript`. Unknown attributes are kept verbatim so they round-trip, but no
  rule depends on them.
- **Entries**: `dest = src`, and the bare form `name` which lands in `/proc/boot/name`.
- **Bootstrap and script bodies** are read as command lines. Leading `VAR=value` assignments are
  skipped so `PATH=/proc/boot procnto-smp-instr` yields `procnto-smp-instr` as the program.
- **Comments**: a line whose first non-space character is `#` is ignored. Inline `#` comments are not
  stripped, because `#` can appear inside a path.
- **Duplicate paths, missing sources, symlink targets, program availability, permissions syntax and
  total data size** — see the rule table in the README.
- **Boot script order.** Every executable line of a script section becomes a step with a *role*, a
  list of *capabilities provided*, a list of *capabilities required*, and (for `waitfor`, `reopen`
  and `mount`) a target path. The analyser walks the steps once, in order, and reports the first
  consumer of a capability nothing has provided yet. That is what makes `dhcpcd` before `io-sock`
  or a mount before `devb-*` a finding rather than a hunch.

## The boot capability model

| Role | Recognised by | Provides | Requires |
| --- | --- | --- | --- |
| `startup` | `startup-*` | — | — |
| `kernel` | `procnto*` | — | — |
| `serial-driver` | `devc-ser*`, `devc-pl011`, `devc-8250` | serial device (`/dev/ser*`) | — |
| `storage-driver` | `devb-eide`, `devb-sdmmc`, `devb-umass`, `devb-nvme`, `devb-ahci`, `devb-ram`, `devb-loop`, `devb-virtio` | storage + `/dev/…` from `automount=` | — |
| `network-stack` | `io-sock`, `io-pkt-*` | network stack; interface when started with `-d` | — |
| `dhcp` | `dhcpcd` | — | network stack, interface |
| `network-app` | `dhcpcd` read-only peers: `ifconfig`, `ntpd`, `sshd`, `inetd`, `ping`, `route`, … | — | network stack |
| `mount` | `mount`, `fs-nfs3`, `fs-cifs`, `fs-qnx6`, … | — | storage |
| `waitfor` | `waitfor <path>` | — | the path is expected from an earlier driver |
| `reopen` | `reopen /dev/ser*` | — | serial device |

A driver's device nodes come from its arguments: `/dev/...` tokens, or the device part of
`automount=hd0t179:/:qnx6`. A driver with none of those is assumed to publish `/dev/hd0` / `/dev/ser1`
so that the common case does not produce noise; the message for a suspicious `waitfor` says "nothing
in this image creates it", which is literally what the tool knows.

## Not modelled (on purpose)

- **Variable expansion.** `$MKIFS`, `$VERSION`, `$HOME` and friends are treated as opaque strings. A
  rule that needs a literal path therefore treats them as "unknown".
- **`mkifs` search-path resolution.** A bare name such as `libc.so` or `devc-ser8250` is resolved by
  `mkifs` from the QNX SDP (`$QNX_TARGET/...`), not from your tree. Without `--root` the tool cannot
  know whether it exists, so it says nothing rather than guessing.
- **The image format itself** (IFS headers, compression, startup signatures, the `.altattr` block).
  ifsdoctor never produces a binary; it reviews the buildfile.
- **Boot script simulation.** The tool orders the script and tracks the capabilities listed below.
  It does not execute it, expand conditionals (`if`/`while` bodies are read as straight-line code),
  or know what a custom driver creates. `waitfor` is treated as a consumer, never as a provider.
- **Timing.** Step durations are a table of order-of-magnitude estimates by step type. They are not
  measured and are only used to make the order legible.
- **`[ditto]` contents.** A `[ditto]` entry is reported as a directory and contributes no size.
- **Runtime behaviour on QNX.** Whether a program actually starts, which is what a serial console
  tells you.

## Assumptions a reader should know about

- **W030 (no libc)** assumes that a program in the image is dynamically linked unless the build says
  otherwise. Statically linked images are rare but legal; that is why the finding is a warning and
  says "unless every program is statically linked".
- **W031 (program missing from the image)** assumes the boot script interpreter only knows the
  builtins listed in `rules.SCRIPT_BUILTINS`. If a BSP uses a builtin that is not on that list, the
  finding is a false positive; adding the word to the set is a one-line fix.
- **`--root`** is the directory `dest = src` sources are resolved against — the same directory you
  would run `mkifs` from. Only relative paths that contain a directory part are checked; bare names
  and absolute paths are left to the SDP search path.

- **Boot capabilities** assume the program families in the table above. A BSP with a differently
  named network stack (`io-pkt-v4-hc` is included; a vendor fork is not) will not be recognised, and
  the tool will stay quiet rather than guess. Adding a name is a one-line change in `boot.py`.

## Known gaps worth a follow-up

1. `mkifs` include files (`$MKIFS`-style) are not followed.
2. A rule for "entry has `perms=0644` but is a program" — needs the source file to know, so it would
   only run with `--root`.
3. Conditional script bodies: `if … fi` is read straight through, so a step inside a branch is
   treated as always running. Conservative in the direction of more findings, never fewer.
