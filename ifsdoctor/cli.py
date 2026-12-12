"""Command line interface for ifsdoctor."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from typing import List, Optional

from . import __version__, boot, fixes, report as report_module
from . import parser as parser_module
from . import rules
from .model import Report

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
RED = "\033[31m"
YELLOW = "\033[33m"
BLUE = "\033[34m"
GREEN = "\033[32m"

SEVERITY_STYLE = {
    "error": (RED, "error"),
    "warning": (YELLOW, "warn "),
    "info": (BLUE, "info "),
}


def _color(text: str, code: str, enabled: bool) -> str:
    return f"{code}{text}{RESET}" if enabled else text


def render_text(report: Report, color: bool = True, verbose: bool = False) -> str:
    lines: List[str] = []
    name = report.buildfile
    lines.append(_color(f"ifsdoctor · {name}", BOLD, color))
    lines.append("")

    if report.issues:
        for issue in report.sorted_issues():
            style, label = SEVERITY_STYLE.get(issue.severity, (DIM, issue.severity))
            where = f"line {issue.line}" if issue.line else "file"
            lines.append(f"  {_color(label, style, color)} {issue.code}  {issue.message}  {_color('(' + where + ')', DIM, color)}")
            if verbose and issue.hint:
                lines.append(f"        {_color('→ ' + issue.hint, DIM, color)}")
            if verbose and issue.fix is not None:
                safety = "safe" if issue.fix.safe else "needs review"
                lines.append(f"        {_color('fix (' + safety + '): ' + issue.fix.summary, DIM, color)}")
    else:
        lines.append(f"  {_color('ok', GREEN, color)}    no issues found")

    lines.append("")
    lines.append(
        f"  {len(report.errors)} error(s), {len(report.warnings)} warning(s), "
        f"{len(report.infos)} info, {len(report.nodes)} image entr{'y' if len(report.nodes) == 1 else 'ies'}, "
        f"{report.total_bytes / 1024:.1f} KiB of data"
    )
    if report.boot is not None and getattr(report.boot, "steps", None):
        steps = [step for step in report.boot.steps if step.index >= 0]
        if steps:
            lines.append(f"  boot script: {len(steps)} steps, ~{report.boot.total_ms} ms estimated")
    return "\n".join(lines)


def render_tree(report: Report, color: bool = True) -> str:
    lines = [_color(f"simulated image · {report.buildfile}", BOLD, color), ""]
    width = max([len(n.path) for n in report.nodes] + [8])
    for node in sorted(report.nodes, key=lambda n: n.path):
        if node.kind == "link":
            detail = f"-> {node.target}"
        elif node.kind == "dir":
            detail = "directory"
        else:
            detail = f"{node.size:>8} B" if node.size else "     ?  B"
        lines.append(f"  {node.path.ljust(width)}  {_color(node.kind.ljust(5), DIM, color)} {detail}")
    lines.append("")
    lines.append(f"  total {report.total_bytes} bytes in {len(report.nodes)} entries")
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    argument_parser = argparse.ArgumentParser(
        prog="ifsdoctor",
        description="Static review of QNX boot image build files (mkifs buildfiles). "
                    "Checks the image, the boot-script order and service dependencies before "
                    "you spend a boot cycle finding the same problem on target.",
    )
    argument_parser.add_argument("buildfile", help="path to a mkifs buildfile")
    argument_parser.add_argument("--root", help="directory used to resolve `dest = src` sources")
    argument_parser.add_argument("--json", action="store_true", help="machine readable report on stdout")
    argument_parser.add_argument("--tree", action="store_true", help="print the simulated image tree")
    argument_parser.add_argument("--boot", action="store_true", help="print the boot order timeline")
    argument_parser.add_argument("--html", metavar="PATH", help="write a self-contained HTML report to PATH")
    argument_parser.add_argument("--diff", action="store_true", help="print a unified diff of the proposed fixes")
    argument_parser.add_argument("--fix", action="store_true", help="write the repaired buildfile to <file>.fixed")
    argument_parser.add_argument("--fix-all", action="store_true", help="include fixes that need a human decision")
    argument_parser.add_argument("--in-place", action="store_true", help="with --fix, rewrite the buildfile (keeps a .bak)")
    argument_parser.add_argument("--no-script-check", action="store_true", help="skip 'is this program in the image' checks")
    argument_parser.add_argument("--no-boot-check", action="store_true", help="skip boot order and dependency checks")
    argument_parser.add_argument("--size-limit-mib", type=float, default=rules.DEFAULT_SIZE_LIMIT / (1024 * 1024),
                                 help="warn when image data grows past this many MiB")
    argument_parser.add_argument('--color', choices=('auto', 'always', 'never'), default='auto',
                                 help="colorize output (default: only on a terminal)")
    argument_parser.add_argument("--no-color", action="store_true", help="alias for --color never")
    argument_parser.add_argument("--quiet", action="store_true", help="only the exit code")
    argument_parser.add_argument("--verbose", "-v", action="store_true", help="show the suggested fix for each issue")
    argument_parser.add_argument("--version", action="version", version=f"ifsdoctor {__version__}")
    return argument_parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    build = parser_module.parse_file(args.buildfile)
    report = rules.check(
        build,
        root=args.root,
        size_limit=int(args.size_limit_mib * 1024 * 1024),
        script_check=not args.no_script_check,
        boot_check=not args.no_boot_check,
    )

    color = False
    if args.color == "always":
        color = True
    elif args.color == "auto" and sys.stdout.isatty():
        color = True
    if args.no_color or args.color == "never":
        color = False

    wrote = []

    if args.diff or args.fix:
        source = pathlib.Path(args.buildfile).read_text(encoding="utf-8", errors="replace")
        repaired, applied = fixes.apply(source, report.issues, include_unsafe=args.fix_all)
        if args.diff:
            diff = fixes.unified_diff(source, repaired, args.buildfile)
            sys.stdout.write(diff if diff else "no automatic fixes available\n")
        if args.fix:
            if args.in_place:
                target = pathlib.Path(args.buildfile)
                backup = target.with_suffix(target.suffix + ".bak")
                backup.write_text(source, encoding="utf-8")
                target.write_text(repaired, encoding="utf-8")
                wrote.append(f"rewrote {target} ({fixes.summarise(applied)}); original kept as {backup.name}")
            else:
                target = pathlib.Path(args.buildfile + ".fixed")
                target.write_text(repaired, encoding="utf-8")
                wrote.append(f"wrote {target} ({fixes.summarise(applied)})")
        if args.diff and not args.html and not args.json:
            for line in wrote:
                sys.stderr.write(line + "\n")
            return report.exit_code()

    if args.html:
        path = pathlib.Path(args.html)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(report_module.render(report), encoding="utf-8")
        wrote.append(f"wrote {path} ({len(report.issues)} finding(s))")

    if args.json:
        payload = report.as_dict()
        payload["fixes"] = {
            "available": len(fixes.collect(report.issues)),
            "safe": len(fixes.collect(report.issues)),
            "all": len(fixes.collect(report.issues, include_unsafe=True)),
        }
        json.dump(payload, sys.stdout, indent=2)
        sys.stdout.write("\n")
        for line in wrote:
            sys.stderr.write(line + "\n")
        return report.exit_code()

    if args.quiet:
        for line in wrote:
            sys.stderr.write(line + "\n")
        return report.exit_code()

    sys.stdout.write(render_text(report, color=color, verbose=args.verbose) + "\n")
    if args.tree:
        sys.stdout.write("\n" + render_tree(report, color=color) + "\n")
    if args.boot and report.boot is not None:
        sys.stdout.write("\n" + boot.render_timeline(report.boot) + "\n")
    for line in wrote:
        sys.stdout.write("\n" + line + "\n")
    return report.exit_code()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
