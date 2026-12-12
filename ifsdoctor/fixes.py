"""Apply the fixes that rules propose, and show the patch first.

`--diff` prints a unified diff between the buildfile and the repaired version;
`--fix` writes `<buildfile>.fixed`.  Neither overwrites anything unless
`--in-place` is asked for, and even then a `.bak` copy is kept.

Only edits that rules marked safe are applied by default: a safe fix cannot
change what the image contains (a duplicate entry, a mode written as `644`
instead of `0644`, a symlink target that needed to be absolute, a missing
`waitfor`).  Fixes that add files or reorder services are offered with
`--fix-all`, because only the author knows whether that is what they meant.
"""

from __future__ import annotations

import difflib
from typing import Dict, List, Optional, Tuple

from .model import Fix, Issue


def collect(issues: List[Issue], include_unsafe: bool = False) -> List[Issue]:
    """Issues that carry a fix, in report order."""
    out: List[Issue] = []
    for issue in issues:
        if issue.fix is None or not issue.fix.edits:
            continue
        if not include_unsafe and not issue.fix.safe:
            continue
        out.append(issue)
    return out


def apply(source: str, issues: List[Issue], include_unsafe: bool = False) -> Tuple[str, List[Issue]]:
    """Return (repaired source, issues whose fix was applied)."""
    chosen = collect(issues, include_unsafe=include_unsafe)
    if not chosen:
        return source, []
    lines = source.splitlines()
    total = len(lines)
    replace: Dict[int, str] = {}
    delete: Dict[int, bool] = {}
    before: Dict[int, List[str]] = {}
    after: Dict[int, List[str]] = {}
    applied: List[Issue] = []
    seen_edits = set()

    for issue in chosen:
        fix = issue.fix
        assert fix is not None
        fits = True
        for edit in fix.edits:
            if edit.line < 1 or edit.line > total + 1:
                fits = False
                break
        if not fits:
            continue
        for edit in fix.edits:
            key = (edit.line, edit.action, edit.text)
            if key in seen_edits:
                continue
            seen_edits.add(key)
            if edit.action == "replace":
                replace[edit.line] = edit.text
            elif edit.action == "delete":
                delete[edit.line] = True
            elif edit.action == "insert_before":
                before.setdefault(edit.line, []).append(edit.text)
            elif edit.action == "insert_after":
                after.setdefault(edit.line, []).append(edit.text)
        applied.append(issue)

    out: List[str] = []
    for number in range(1, total + 1):
        for text in before.get(number, []):
            out.append(text)
        if number in replace:
            out.append(replace[number])
        elif number in delete:
            pass
        else:
            out.append(lines[number - 1])
        for text in after.get(number, []):
            out.append(text)
    for text in after.get(total + 1, []):
        out.append(text)
    return "\n".join(out) + ("\n" if source.endswith("\n") else ""), applied


def unified_diff(before: str, after: str, path: str, context: int = 2) -> str:
    """A patch a person can read, with the file name it applies to."""
    if before == after:
        return ""
    diff = difflib.unified_diff(
        before.splitlines(),
        after.splitlines(),
        fromfile=path,
        tofile=path + " (fixed)",
        lineterm="",
        n=context,
    )
    return "\n".join(diff) + "\n"


def summarise(applied: List[Issue]) -> str:
    if not applied:
        return "no automatic fixes available"
    codes = sorted({issue.code for issue in applied})
    return f"{len(applied)} fix(es) applied for {', '.join(codes)}"
