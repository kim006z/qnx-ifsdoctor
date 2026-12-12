## Inspiration

A QNX boot image is built from a buildfile: a bootstrap section, a boot script, and the list of files that make up `/proc/boot`. When something is wrong — a driver the script starts but never ships, a symlink into an empty directory, a program linked against a libc that is not in the image — the usual way to find out is to build the image, boot it on a board or in QEMU, and read a serial console that says nothing at all. Each of those attempts costs a flash cycle, and the mistake was visible in a text file the whole time.

The second, subtler class of mistake costs more: the image is valid, `mkifs` is happy, and the board still boots to a blank console because the script asked for things in the wrong order. `dhcpcd` before `io-sock`. A filesystem mounted before the storage driver published `/dev/hd0t179`. `reopen /dev/ser1` before the serial driver exists. These are not build errors; they are boot-order errors, and the only tool that finds them today is a target.

I had never built on QNX before this hackathon. That turned out to be useful: the first thing I could do for QNX was read the buildfiles carefully enough to turn "what will this do" into rules a machine can check.

## What it does

`ifsdoctor` parses a buildfile, simulates the image it describes, orders the boot script the way `mkifs` would run it, and reports what would break — with the line number, the reason, and the patch.

**27 rules** in three families:

- **Image (16)**: structure (`E010` no `.bootstrap`, `E012` the first line is not a `startup-*` image), content (`E020` duplicate path, `E024` a source file that is not on disk, `W023` a symlink into `/proc/boot` whose target the image does not contain, `W030` programs but no `libc`), and budget (`W040` image data over a threshold).
- **Boot order (11)**: each script line becomes a step with a *role*, what it *provides* and what it *needs*. `E102` — `dhcpcd` runs before the network stack. `E101` — a filesystem is mounted before any storage driver. `W103` — the mount has no `waitfor` on its device. `W106` — `dhcpcd` with no interface. `W116` — `io-sock -m phy` with no `devnp-*` driver in the image. `W107` — `waitfor` on a node nothing creates. And so on.
- **Fixes**: rules that can be repaired without changing what the image contains attach a concrete edit list. `--diff` prints a unified diff, `--fix` writes `<file>.fixed`, `--in-place` keeps a `.bak`. Adding a library or reordering services is offered behind `--fix-all`, because that changes the image and only the author knows if that is what they meant.

**The HTML report** (`--html report.html`) is one self-contained file with no JavaScript and no network: a boot timeline with the estimated cost of each step, an SVG graph of which step provides what to which consumer, the image's size split into libraries / programs / config, and every finding with its proposed edit. It is built to be opened from a USB stick on a machine that has never seen your build.

**CI-shaped**: `--json` emits a stable report, exit codes are `0` clean / `1` warnings / `2` errors, there is a GitHub Actions workflow in the repository, and `ifsdoctor` is a pre-commit hook (`.pre-commit-hooks.yaml`).

```
$ ifsdoctor examples/broken-gateway.build --root examples/root -v
error E102  `dhcpcd` runs before the network stack is started  (line 20)
warn  W103  mount of /dev/hd0t179 runs without a preceding `waitfor` on the device  (line 26)
            fix (safe): wait for /dev/hd0t179 before mounting it
warn  W116  `io-sock -m phy` loads the phy module, but the image has no devnp-* driver  (line 23)
```

## Where the QNX 8.0 connection is in the code

Everything is buildfile-specific, and a reviewer can check each of these without running anything:

- `ifsdoctor/parser.py` — the `mkifs` grammar: `[virtual=...,raw] .bootstrap = { ... }`, `[+script] .script = { ... }`, entry attributes (`type=link`, `type=file`, `data=copy`, `perms=`, `uid=`, `gid=`, `ditto`), bare names that land in `/proc/boot`, and the `PATH=/proc/boot procnto-smp-instr` form where the kernel line is preceded by an environment assignment.
- `ifsdoctor/rules.py` — the image checks: startup → procnto ordering, `/proc/boot` symlink targets, `libc` presence, permissions, and boot-script programs versus the image contents (with the interpreter builtins `reopen`, `display_msg`, `waitfor`, `procmgr_symlink` excluded).
- `ifsdoctor/boot.py` — the part that only makes sense if you know QNX: `devb-*` publishes block devices and its `automount` target; `io-sock`/`io-pkt-*` is the network stack and needs `-d` for an interface; `devc-ser*` owns `/dev/ser*`; `mount` consumes a device node that a driver publishes asynchronously. The capability table is written down in `docs/format-notes.md` so a QNX developer can audit it.
- `examples/qemu-x86_64.build` — a buildfile in the QNX 8.0 layout (`startup-x86_64`, `procnto-smp-instr`, `devc-ser8250`, `io-pkt-v6-hc`, `[type=link] /dev/console = /dev/ser1`), the "this should pass" case.
- `examples/broken-gateway.build` — the same structure with eleven mistakes across all three families, including a mount that races its storage driver.

## How we built it

- `ifsdoctor/model.py` — neutral data structures (`Section`, `Entry`, `Attributes`, `Command`, `Issue`, `Fix`, `Report`) so the rules do not touch text, plus the source lines so a fix can edit the real file instead of re-serialising it.
- `ifsdoctor/parser.py` — a line-based parser that never raises: anything it cannot read becomes an `E001` finding with a line number instead of silently changing the meaning of the file.
- `ifsdoctor/rules.py` / `boot.py` — the checks, the capability analysis and the image simulation, each written so a reader can follow the reasoning from the buildfile alone.
- `ifsdoctor/fixes.py` — edit application and unified diff. Applying a fix twice is a no-op; that is a test, not a hope.
- `ifsdoctor/report.py` — the self-contained HTML report. Every user-controlled string is HTML-escaped; there is a test with `<script>` in a path.
- `ifsdoctor/cli.py` — text, JSON, tree and timeline output, `--html`, `--diff`, `--fix`, `--fix-all`, `--in-place`, `--root`, `--no-script-check`, `--no-boot-check`, exit codes.
- `tools/make_demo.py` — renders `docs/demo.mp4` from real runs: every frame is the actual stdout of an actual command, including colours and exit codes. Nothing in the video is hand-written output.

## Build and run instructions

- **Analyzes:** buildfiles for QNX Neutrino 8.0 (`QNX SDP 8.0`), the `.bootstrap` / `[+script]` syntax consumed by `mkifs`.
- **Runs on:** any host with Python 3.9+; developed and tested on Linux x86_64 with Python 3.12, and in CI on 3.10–3.12.
- **Target:** none. No QNX target hardware, no QEMU image and no QNX toolchain is used or required — this is a host tool in the "Developer Tooling & Host Tools" sense: it reviews the input to `mkifs`, it does not build an image.
- **Toolchain:** CPython only. Pillow and ffmpeg are needed only for the optional demo renderer.

```
git clone https://github.com/kim006z/qnx-ifsdoctor && cd qnx-ifsdoctor
python3 -m pip install -e .
ifsdoctor examples/qemu-x86_64.build --root examples/root --tree   # exit 0
ifsdoctor examples/broken-gateway.build --root examples/root -v    # exit 2
ifsdoctor examples/broken-gateway.build --root examples/root --html report.html
python3 -m unittest discover -s tests                              # 105 tests
```

In CI, `ifsdoctor images/gateway.build --root . --quiet` fails the step when a buildfile would produce a broken image — and the repository's own workflow asserts that the broken fixture still fails with the finding it is supposed to produce.

## Challenges we ran into

- **The kernel line is not the first token.** `PATH=/proc/boot procnto-smp-instr` means the program is `procnto-smp-instr`, not `PATH=...`. My first version reported "no procnto" on a perfectly good buildfile; the fix was to skip leading `VAR=value` assignments when reading a command.
- **A `waitfor` does not create the node.** My first boot analyser registered `waitfor /dev/hd0t179` as a provider of `/dev/hd0t179`, which made `W107` ("nothing creates this node") impossible to ever fire. The test that caught it is now the regression guard: a `waitfor` only consumes.
- **Fixes that look safe are not always safe.** Deleting a duplicate entry is safe because `mkifs` keeps the last one anyway. Adding `libc.so` is not: it changes what the image contains, and a statically linked image did not need it. The `Fix` dataclass carries a `safe` flag for exactly this reason, and `--fix` without `--fix-all` refuses the second kind.
- **Escaping is a security property, not a formatting one.** A buildfile is untrusted input: it can contain `<script>` in a path. The HTML report has no JavaScript and escapes every interpolated value, and there is a test that keeps it that way.
- **Timings could have been a lie.** Rather than invent a boot profiler, the timeline labels every number as an estimate from the step type, and the report footer says so. The order is the claim; the milliseconds are a reading aid.

## Accomplishments that we're proud of

- **The boot analysis is a real QNX model, not a lint rule with a QNX label.** `devb-*` with `automount=hd0t179:/:qnx6` provides storage *and* a device node; `io-sock -d e1000` provides an interface while `io-sock -m phy` does not; `mount` consumes storage. The table is short enough to audit and specific enough to catch the failures that actually happen.
- **A fix you can read before you run it.** `--diff` prints the patch; `--fix` never overwrites without `--in-place`, and `--in-place` keeps a `.bak`.
- **A report a colleague can open without your machine.** One HTML file, no JS, no fonts, no network, with the dependency graph in it.
- **105 tests with no third-party dependency**, including the negative cases: the clean example must stay silent, the broken one must keep failing with the same findings, and a hostile path must not escape the report.

## What we learned

Static analysis of a build system is mostly a modelling problem: the value is not in the number of rules but in whether the model of the thing (a driver publishes a node; a mount consumes one) is right. Once that model existed, half the rules wrote themselves — and the other half turned out to be about being honest when the model does not know, which is why the tool says "nothing in this image creates it" instead of "this is wrong".

The other lesson is that a linter is a product: an exit code, a diff, a report, and a hook decide whether anyone runs it a second time.

## What's next for ifsdoctor

- A vendor-extensible capability table (`ifsdoctor.toml`) so a BSP can declare that `devnp-foo` provides an interface.
- Following `mkifs` include files.
- Reading a `mkifs -vv` log to replace the estimated timeline with real boot timings when one is available.
- A rule for "this program is added without its `lib` dependency set" — it needs the binary, which means reading `/proc/boot` with `--root` and parsing ELF.

## What I tested

105 unit tests across five files, run with `python3 -m unittest discover -s tests`: parser (18), image rules and CLI shape (45), boot classification/order/graph/timeline (29), fixes and diff application (20), HTML report structure and escaping (14). Then a manual pass on both examples in the deployed tree, including `--diff`, `--fix`, `--in-place`, `--html`, `--json`, `--boot`, and the exit codes — the screenshots and the demo video are from those runs.
