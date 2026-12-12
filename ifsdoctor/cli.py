"""Command line interface for ifsdoctor."""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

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
    else:
        lines.append(f"  {_color('ok', GREEN, color)}    no issues found")

    lines.append("")
    lines.append(
        f"  {len(report.errors)} error(s), {len(report.warnings)} warning(s), "
        f"{len(report.infos)} info, {len(report.nodes)} image entr{'y' if len(report.nodes) == 1 else 'ies'}, "
        f"{report.total_bytes / 1024:.1f} KiB of data"
    )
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
                    "Useful before you spend a boot cycle finding the same problem on target.",
    )
    argument_parser.add_argument("buildfile", help="path to a mkifs buildfile")
    argument_parser.add_argument("--root", help="directory used to resolve `dest = src` sources")
    argument_parser.add_argument("--json", action="store_true", help="machine readable report on stdout")
    argument_parser.add_argument("--tree", action="store_true", help="print the simulated image tree")
    argument_parser.add_argument("--no-script-check", action="store_true", help="skip 'is this program in the image' checks")
    argument_parser.add_argument("--size-limit-mib", type=float, default=rules.DEFAULT_SIZE_LIMIT / (1024 * 1024),
                                 help="warn when image data grows past this many MiB")
    argument_parser.add_argument('--color', choices=('auto', 'always', 'never'), default='auto',
                                 help="colorize output (default: only on a terminal)")
    argument_parser.add_argument("--no-color", action="store_true", help="alias for --color never")
    argument_parser.add_argument("--quiet", action="store_true", help="only the exit code")
    argument_parser.add_argument("--verbose", "-v", action="store_true", help="show the suggested fix for each issue")
    return argument_parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    build = parser_module.parse_file(args.buildfile)
    report = rules.check(
        build,
        root=args.root,
        size_limit=int(args.size_limit_mib * 1024 * 1024),
        script_check=not args.no_script_check,
    )

    if args.json:
        json.dump(report.as_dict(), sys.stdout, indent=2)
        sys.stdout.write("\n")
        return report.exit_code()

    if args.quiet:
        return report.exit_code()

    if args.color == "never" or args.no_color:
        color = False
    elif args.color == "always":
        color = True
    else:
        color = sys.stdout.isatty()
    sys.stdout.write(render_text(report, color=color, verbose=args.verbose) + "\n")
    if args.tree:
        sys.stdout.write("\n" + render_tree(report, color=color) + "\n")
    return report.exit_code()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
