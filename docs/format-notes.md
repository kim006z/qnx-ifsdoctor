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

## Not modelled (on purpose)

- **Variable expansion.** `$MKIFS`, `$VERSION`, `$HOME` and friends are treated as opaque strings. A
  rule that needs a literal path therefore treats them as "unknown".
- **`mkifs` search-path resolution.** A bare name such as `libc.so` or `devc-ser8250` is resolved by
  `mkifs` from the QNX SDP (`$QNX_TARGET/...`), not from your tree. Without `--root` the tool cannot
  know whether it exists, so it says nothing rather than guessing.
- **The image format itself** (IFS headers, compression, startup signatures, the `.altattr` block).
  ifsdoctor never produces a binary; it reviews the buildfile.
- **Boot script semantics.** The tool checks that a program the script runs exists in the image. It
  does not simulate the script, so it cannot tell you that `reopen /dev/ser1` came before the driver
  that creates `/dev/ser1`. That is a real class of bug and a natural next rule; it needs a model of
  which driver creates which node.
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

## Known gaps worth a follow-up

1. Script ordering versus device nodes (see above).
2. `mkifs` include files (`$MKIFS`-style) are not followed.
3. A rule for "entry has `perms=0644` but is a program" — needs the source file to know, so it would
   only run with `--root`.
