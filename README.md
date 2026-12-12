# ifsdoctor

**Static review of QNX 8.0 boot image buildfiles — the image, the boot order, and the services that
depend on each other. Before the build cycle, not on the target.**

A QNX boot image is described by a *buildfile*: a bootstrap section, a boot script, and the list of
files that end up in `/proc/boot`. `mkifs` compiles it, and when something is wrong — a driver
started but never shipped, a filesystem mounted before the storage driver published its device
node, `dhcpcd` started before the network stack, a program linked against a libc that is not in the
image — the usual way to find out is to build, flash, boot, and watch a serial console that says
nothing.

`ifsdoctor` reads the buildfile instead, tells you what would go wrong and on which line, shows the
boot order it implies, and offers the patch.

```
$ ifsdoctor examples/broken-gateway.build --root examples/root -v
ifsdoctor · examples/broken-gateway.build

  error E012  the first line of .bootstrap runs `procnto-smp-instr`, not a startup-* image  (line 12)
        → The first program in .bootstrap must be the board startup (startup-x86_64, startup-imx8...) followed by the kernel.
  error E102  `dhcpcd` runs before the network stack is started  (line 20)
        → Start io-sock (or io-pkt) first. Without the stack there is no /dev/socket and the command exits at boot with 'no such device'.
  error E024  source file `build/gatewayd` for /proc/boot/gatewayd is not on disk under examples/root  (line 36)
  error E020  duplicate image path /proc/boot/gatewayd (already added on line 36)  (line 37)
        fix (safe): delete the earlier /proc/boot/gatewayd entry on line 36
  warn  W031  boot script runs `dhcpcd`, but the image does not contain it  (line 20)
  warn  W116  `io-sock -m phy` loads the phy module, but the image has no devnp-* driver  (line 23)
  warn  W103  mount of /dev/hd0t179 runs without a preceding `waitfor` on the device  (line 26)
        fix (safe): wait for /dev/hd0t179 before mounting it
  warn  W112  mount point /data is not created by this image  (line 26)
  warn  W023  symlink /var/log points at /proc/boot/logs, which the image does not contain  (line 32)
  warn  W022  symlink /usr/lib/ldqnx.so.2 points at relative target `../../proc/boot/libc.so.4`  (line 33)
        fix (safe): resolve the link target to /proc/boot/libc.so.4
  warn  W030  the image contains programs but no libc: dynamically linked QNX programs will not start  (line 39)
        fix (needs review): add `libc.so` to the image (resolved from the QNX SDP)
  info  W025  perms `644` on /etc/gateway.conf is octal but written without the leading zero  (line 35)

  4 error(s), 7 warning(s), 1 info, 10 image entries, 0.0 KiB of data
  boot script: 7 steps, ~2240 ms estimated
```

Exit codes are usable in CI: `2` for findings that stop a boot, `1` for warnings, `0` for a clean
image.

## Three families of checks

**1. The image.** Structure, duplicate paths, permissions, symlink targets, missing sources, libc,
image size. These are the checks `mkifs` will make, or should.

**2. The boot order.** The script section is ordered exactly as `mkifs` would run it, and each step
is tagged with what it *provides* (a device node, the network stack, an interface) and what it
*needs*. A step that needs something no earlier step provided is a boot failure waiting for a slow
device — the kind that passes on your desk and fails in the field.

| Capability | Provided by | Consumed by |
| --- | --- | --- |
| storage | `devb-*` (and its `automount=` device) | `mount`, `fs-*` |
| network stack | `io-sock`, `io-pkt-*` | `dhcpcd`, `ifconfig`, `ntpd`, `sshd`, `inetd`, … |
| network interface | the stack when started with `-d <driver>` | `dhcpcd` |
| serial device | `devc-ser*` | `reopen /dev/ser*` |

```
$ ifsdoctor examples/broken-gateway.build --root examples/root --boot --no-color
boot order · estimated, from the script section only

     180 ms  L16  devc-ser8250      provides serial device
     200 ms  L17  reopen            needs serial device
    1100 ms  L20  dhcpcd            needs network stack, network interface
    1360 ms  L23  io-sock           provides network stack
    1780 ms  L25  devb-eide         provides storage
    1900 ms  L26  mount             needs storage
    2020 ms  L28  gatewayd

  estimated boot total 2240 ms over 7 steps
```

The timings are order-of-magnitude estimates from the step type (`startup` 150 ms, a blk driver
420 ms, `dhcpcd` 900 ms). They exist to make the *sequence* legible, not to predict your board.

**3. The fixes.** Rules that can be repaired without changing what the image contains attach a
concrete edit list. `--diff` shows the patch, `--fix` writes `<file>.fixed`, `--in-place` keeps a
`.bak`. Unsafe repairs (adding a library, reordering services) are offered behind `--fix-all`.

```diff
$ ifsdoctor examples/broken-gateway.build --diff
--- examples/broken-gateway.build
+++ examples/broken-gateway.build (fixed)
@@ -24,4 +24,5 @@

     devb-eide blk
+    waitfor /dev/hd0t179
     mount -T io-blk /dev/hd0t179 /data

@@ -31,8 +32,7 @@
 [type=link] /dev/console = /dev/ser1
 [type=link] /var/log = /proc/boot/logs
-[type=link] /usr/lib/ldqnx.so.2 = ../../proc/boot/libc.so.4
+[type=link] /usr/lib/ldqnx.so.2 = /proc/boot/libc.so.4

-[perms=644] /etc/gateway.conf = config/gateway.conf
-[perms=0755] /proc/boot/gatewayd = build/gatewayd
+[perms=0644] /etc/gateway.conf = config/gateway.conf
 [perms=0755] /proc/boot/gatewayd = build/gatewayd.old
```

## The HTML report

```bash
ifsdoctor images/gateway.build --root images/root --html report.html
```

One self-contained file, no network, no JavaScript: open it from a USB stick on a machine that has
never seen your build.

- **Boot order** — a timeline of the script with the estimated cost of each step and the broken ones
  outlined.
- **Service dependencies** — an SVG graph of which step provides what, with arrows from provider to
  consumer. This is the diagram to look at when a board boots to a blank console.
- **What is in the image** — sizes split into libraries, programs and config, plus the largest
  entries, so a boot-image budget can be argued with numbers.
- **Findings** — every issue with its line, hint and proposed edit, marked safe or needs-review.

Everything user-controlled is HTML-escaped; a buildfile containing `<script>` cannot inject anything
into the report.

## Rules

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
| W025 | info | `perms` written without its leading zero (`644` → `0644`) |
| W030 | warning | programs in the image but no `libc` — dynamically linked QNX programs will not start |
| W031 | warning | the boot script runs a program the image does not contain |
| W040 | info | image data above the review threshold (default 16 MiB) |
| W041 | warning | the buildfile adds no files at all |
| E101 | error | a filesystem is mounted before any storage driver is started |
| E102 | error | a network application runs before the network stack |
| W103 | warning | a mount with no preceding `waitfor` on its device |
| W104 | warning | the network stack is started with no driver and no module |
| W105 | warning | `reopen /dev/ser*` before a serial driver |
| W106 | warning | `dhcpcd` before any interface exists |
| W107 | warning | `waitfor` on a node nothing in the image creates |
| W108 | info | the same `waitfor` issued twice |
| W112 | warning | a mount point the image never creates |
| W114 | warning | the network stack started twice |
| W116 | warning | `io-sock -m phy` with no `devnp-*` driver in the image |

Script builtins (`reopen`, `display_msg`, `waitfor`, `procmgr_symlink`, `export`, shell keywords) are
never reported as missing programs.

The rules are deliberately conservative: when the tool cannot verify something (a bare `libc.so` is
resolved by mkifs from the SDP, not from your tree) it stays quiet instead of guessing. What is
modelled, and what is not, is written down in [`docs/format-notes.md`](docs/format-notes.md).

## CI and pre-commit

The workflow in [`.github/workflows/ifsdoctor.yml`](.github/workflows/ifsdoctor.yml) runs the test
suite on Python 3.10–3.12, reviews the clean example (must pass), asserts that the broken fixture
still fails with `W103`, and uploads the HTML report as an artifact.

Pre-commit is one block — see [`docs/pre-commit.md`](docs/pre-commit.md):

```yaml
repos:
  - repo: https://github.com/kim006z/qnx-ifsdoctor
    rev: v0.4.0
    hooks:
      - id: ifsdoctor
```

## Install and use

```bash
git clone https://github.com/kim006z/qnx-ifsdoctor
cd qnx-ifsdoctor
python3 -m pip install -e .        # gives you the `ifsdoctor` command

ifsdoctor examples/qemu-x86_64.build --root examples/root   # clean image, exit 0
ifsdoctor examples/broken-gateway.build --root examples/root -v
```

Options: `--json`, `--tree`, `--boot`, `--html PATH`, `--diff`, `--fix`, `--fix-all`, `--in-place`,
`--root DIR`, `--size-limit-mib N`, `--no-script-check`, `--no-boot-check`, `--color auto|always|never`,
`--quiet`, `-v`.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

105 tests, no third-party dependency, no QNX host:

| File | Tests | What it covers |
| --- | --- | --- |
| `tests/test_parser.py` | 18 | sections, attributes, entries, syntax errors, never raising |
| `tests/test_rules.py` | 45 | every image rule, categories, ordering, CLI shape |
| `tests/test_boot.py` | 29 | classification, order violations, capability graph, timeline |
| `tests/test_fixes.py` | 20 | safe/unsafe application, idempotence, diff, `--fix`, `--in-place` |
| `tests/test_report.py` | 14 | structure, escaping, self-containment |

## Layout

```
ifsdoctor/parser.py   buildfile → model (sections, entries, commands)
ifsdoctor/model.py    dataclasses: Buildfile, Entry, Issue, Fix, Report
ifsdoctor/rules.py    image rules + fix attachment
ifsdoctor/boot.py     boot order, capabilities, dependency graph, timeline
ifsdoctor/fixes.py    apply edits, unified diff
ifsdoctor/report.py   self-contained HTML report
ifsdoctor/cli.py      argument parsing, text/JSON/tree/timeline output
examples/             a clean image and a deliberately broken one, with a root tree
docs/                 format notes, pre-commit guide, project story, demo video
tools/                the demo-video renderer (frames from real command output)
```

## Honest limits

- It never runs `mkifs` and never boots anything. It predicts what the build would complain about and
  what the script's order implies; a serial console is still the final word.
- The boot model knows the service families listed above. A custom driver that creates
  `/dev/mysensor` is not in the table, so `waitfor /dev/mysensor` may be reported as waiting for
  something nothing creates. The message says "nothing in this image", not "you are wrong".
- Timings are estimates from step types, not measurements.
- `--fix` only touches the text it can prove is safe; anything that changes what the image contains
  needs `--fix-all` and a human.
- It reads buildfiles, not the image format: no IFS headers, compression, or startup signatures.

## License

MIT — see [LICENSE](LICENSE).
