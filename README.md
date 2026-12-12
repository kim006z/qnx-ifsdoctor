# ifsdoctor

**Static review of QNX 8.0 boot image build files — before the build cycle, not on the target.**

A QNX boot image is described by a *buildfile*: a bootstrap section, a boot script, and the list of
files that end up in `/proc/boot`. `mkifs` compiles it into the image, and when something is wrong —
a driver started but never shipped, a symlink pointing into an empty directory, a program linked
against a libc that is not in the image — the usual way to find out is to build, flash, boot, and
watch a serial console that says nothing.

`ifsdoctor` reads the buildfile instead and tells you what would go wrong, with the line number and
the fix.

```
$ ifsdoctor examples/broken-gateway.build --root examples/root -v
ifsdoctor · examples/broken-gateway.build

  error E012  the first line of .bootstrap runs `procnto-smp-instr`, not a startup-* image  (line 5)
        → The first program in .bootstrap must be the board startup (startup-x86_64, startup-imx8...) followed by the kernel.
  error E024  source file `build/gatewayd` for /proc/boot/gatewayd is not on disk under examples/root  (line 20)
        → mkifs fails on a missing source; fix the path or the working directory.
  error E020  duplicate image path /proc/boot/gatewayd (already added on line 20)  (line 21)
        → mkifs keeps the last one; delete the earlier entry if that is not intended.
  warn  W031  boot script runs `io-pkt-v6-hc`, but the image does not contain it  (line 11)
        → Add the program to the buildfile, or drop the line if it is handled elsewhere.
  warn  W023  symlink /var/log points at /proc/boot/logs, which the image does not contain  (line 16)
        → Add the target file to the buildfile or point the link somewhere that exists.
  warn  W022  symlink /usr/lib/ldqnx.so.2 points at relative target `../../proc/boot/libc.so.4`  (line 17)
        → Link targets inside an image are absolute, e.g. /dev/ser1.
  warn  W030  the image contains programs but no libc: dynamically linked QNX programs will not start  (line 23)
        → Add `libc.so` (mkifs resolves it from the QNX SDP) unless every program is statically linked.

  3 error(s), 4 warning(s), 0 info, 7 image entries, 0.0 KiB of data
```

## Where this sits in a QNX workflow

```
        buildfile ──► ifsdoctor ──► mkifs ──► image ──► QEMU / board ──► serial console
                        │                 │
                        └ findings,       └ the tool never claims to build an image:
                          exit codes         it only predicts what the build would complain about
```

It is a **host tool**: it runs on Linux/macOS/Windows with Python 3.11+, needs no QNX runtime, no QNX
SDP, no license, and no target. That is deliberate — the checks are cheap, so they belong in a pull
request, not in a boot cycle.

## What it checks

| Code | Severity | Rule |
| --- | --- | --- |
| E001 | error | buildfile syntax the parser cannot read (unterminated section, stray brace, unreadable entry) |
| E010 | error | no `.bootstrap` section — no startup, no kernel |
| E011 | error | a second `.bootstrap` section |
| E012 | error | the first program in `.bootstrap` is not a `startup-*` image |
| W013 | warning | `.bootstrap` never starts `procnto` |
| W014 | warning | no `[+script]` section (an image that boots into nothing) |
| E020 | error | the same image path added twice (mkifs keeps the last one) |
| W021 | warning | `perms` that is not an octal mode |
| W022 | warning | a `[type=link]` symlink with a relative target |
| W023 | warning | a symlink into `/proc/boot` whose target the image does not contain |
| E024 | error | `dest = src` whose source file is missing (mkifs fails here) |
| W030 | warning | programs in the image but no `libc` — dynamically linked QNX programs will not start |
| W031 | warning | the boot script runs a program the image does not contain |
| W040 | info | image data above the review threshold (default 16 MiB) |
| W041 | warning | the buildfile adds no files at all |

Script builtins (`reopen`, `display_msg`, `waitfor`, `procmgr_symlink`, `export`, shell keywords) are
never reported as missing programs.

The rules are deliberately conservative: when the tool cannot verify something (a bare `libc.so` is
resolved by mkifs from the SDP, not from your tree) it stays quiet instead of guessing. What it does
not model is written down in [`docs/format-notes.md`](docs/format-notes.md).

## Use it

```bash
git clone https://github.com/kim006z/qnx-ifsdoctor
cd qnx-ifsdoctor

python3 -m ifsdoctor path/to/buildfile                    # review
python3 -m ifsdoctor path/to/buildfile --root .           # also check that sources exist
python3 -m ifsdoctor path/to/buildfile --tree             # print the simulated image
python3 -m ifsdoctor path/to/buildfile --json             # machine readable, for CI
```

Exit codes: `0` clean, `1` warnings only, `2` errors. A CI step is therefore:

```yaml
- run: python3 -m ifsdoctor images/gateway.build --root . --quiet
```

### QNX version and target

- **Analyzes:** buildfiles written for QNX Neutrino 8.0 (`QNX SDP 8.0`, "QNX Everywhere") — the
  `.bootstrap` / `[+script]` / entry-attribute syntax that `mkifs` consumes.
- **Runs on:** any host with Python 3.11+ (developed and tested on Linux x86_64, Python 3.12).
- **Target:** none. No QNX target hardware, no QEMU image and no QNX toolchain is used or required;
  the tool never builds an image, it reviews the input to `mkifs`.
- **Toolchain:** none beyond CPython and Pillow (Pillow only for the optional demo renderer in
  `tools/`). There are no runtime dependencies.

## Example buildfiles

`examples/qemu-x86_64.build` is a clean, modelled-on-a-real-BSP buildfile for a headless sensor
gateway: startup + kernel, a boot script that starts a serial driver, `io-pkt`, and the application,
plus the links and files the script needs. It is the "this should pass" case.

`examples/broken-gateway.build` is the opposite: every mistake in it is one that costs a boot cycle.
Between them they cover every rule above.

```bash
python3 -m ifsdoctor examples/qemu-x86_64.build  --root examples/root --tree   # exit 0
python3 -m ifsdoctor examples/broken-gateway.build --root examples/root -v     # exit 2
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

38 tests: parser (attributes, section kinds, bare names landing in `/proc/boot`, env-prefixed
bootstrap lines, line numbers, unterminated sections), every rule (both directions — it fires when it
should and stays quiet when it should not), the CLI (JSON shape, tree output, quiet mode, exit codes),
and the example files themselves.

## Layout

```
ifsdoctor/parser.py     buildfile grammar -> model (never raises; problems become E001)
ifsdoctor/model.py      Section / Entry / Attributes / Command / Report
ifsdoctor/rules.py      the checks and the image simulation
ifsdoctor/cli.py        argument parsing, text and JSON rendering, exit codes
examples/               a clean buildfile and a deliberately broken one (+ a fake root)
tests/                  38 unittest cases
tools/make_demo.py      renders docs/demo.mp4 from real runs (Pillow + ffmpeg)
docs/format-notes.md    what the parser models, and what it deliberately does not
```

## License

MIT — see [LICENSE](LICENSE).
