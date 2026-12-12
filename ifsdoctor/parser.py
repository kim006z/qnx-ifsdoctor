"""A parser for the subset of QNX `mkifs` buildfile syntax that matters for
static review.

The supported subset is documented in `docs/format-notes.md`.  Anything the
parser does not understand becomes a parse issue instead of silently changing
the meaning of the file.
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from .model import Attributes, Buildfile, Command, Entry, ParseIssue, Section

ATTR_BLOCK = re.compile(r"^\s*((?:\[[^\]]*\]\s*)+)")
SECTION_OPEN = re.compile(r"^(?P<name>[A-Za-z_.][\w.\-]*)\s*=\s*\{\s*$")
SECTION_CLOSE = re.compile(r"^\s*\}\s*$")


def parse_attributes(block: str) -> Attributes:
    """Turn the raw `[...]` text of one or more attribute groups into Attributes."""
    attributes = Attributes()
    for group in re.findall(r"\[([^\]]*)\]", block):
        for token in group.split():
            token = token.strip()
            if not token:
                continue
            if token.startswith("+"):
                flag = token[1:].lower()
                if flag == "script":
                    attributes.script = True
                elif flag == "rawscript":
                    attributes.raw_script = True
                attributes.raw.append(token)
                continue
            key, _, value = token.partition("=")
            key = key.lower()
            if key == "virtual":
                attributes.virtual = value
            elif key == "type":
                attributes.entry_type = value.lower()
            elif key == "data":
                attributes.data = value.lower()
            elif key == "perms":
                attributes.perms = value
            elif key == "uid":
                attributes.uid = value
            elif key == "gid":
                attributes.gid = value
            elif key == "ditto":
                attributes.ditto = True
            attributes.raw.append(token)
    return attributes


def _split_attributes(line: str) -> Tuple[Attributes, str]:
    match = ATTR_BLOCK.match(line)
    if not match:
        return Attributes(), line.strip()
    return parse_attributes(match.group(1)), line[match.end():].strip()


def _parse_entry(rest: str, attributes: Attributes, line_no: int, section_name: str) -> Optional[Entry]:
    if not rest:
        return None
    if "=" in rest:
        dest, _, src = rest.partition("=")
        dest = dest.strip()
        src = src.strip()
        if not dest:
            return None
        return Entry(dest=dest, src=src or None, line=line_no, section=section_name, attributes=attributes)
    # A bare name lands in /proc/boot under its own name.
    name = rest.strip()
    dest = name if name.startswith("/") else "/proc/boot/" + name
    return Entry(dest=dest, src=name, line=line_no, section=section_name, attributes=attributes)


def parse(text: str, path: str = "<string>") -> Buildfile:
    """Parse buildfile text into a Buildfile.  Never raises."""
    build = Buildfile(path=path)
    build.lines = text.splitlines()
    current: Optional[Section] = None
    pending_attributes: Optional[Attributes] = None

    for index, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.rstrip("\n")
        stripped = line.strip()

        if not stripped or stripped.startswith("#"):
            continue

        if current is not None:
            if SECTION_CLOSE.match(stripped):
                current = None
                continue
            if current.is_script or current.is_bootstrap:
                current.commands.append(Command(text=stripped, line=index, section=current.name))
                continue
            attributes, rest = _split_attributes(stripped)
            entry = _parse_entry(rest, attributes, index, current.name)
            if entry is not None:
                current.entries.append(entry)
            elif rest:
                build.errors.append(ParseIssue(index, f"could not read entry: {stripped}"))
            continue

        attributes, rest = _split_attributes(stripped)

        section_match = SECTION_OPEN.match(rest)
        if section_match:
            name = section_match.group("name")
            kind = "bootstrap" if name.endswith("bootstrap") else ("script" if attributes.script or attributes.raw_script else "list")
            current = Section(name=name, kind=kind, line=index, attributes=attributes)
            build.sections.append(current)
            pending_attributes = None
            continue

        if stripped.startswith("{"):
            build.errors.append(ParseIssue(index, "a section opened without a name"))
            continue
        if SECTION_CLOSE.match(stripped):
            continue

        if not rest:
            # A stand-alone attribute line applies to the next entry.
            pending_attributes = attributes
            continue

        if pending_attributes is not None:
            merged = pending_attributes
            for token in attributes.raw:
                merged.raw.append(token)
            entry = _parse_entry(rest, merged, index, ".list")
            pending_attributes = None
        else:
            entry = _parse_entry(rest, attributes, index, ".list")

        if entry is None:
            if rest:
                build.errors.append(ParseIssue(index, f"could not read entry: {stripped}"))
            continue

        section = build.section(".list")
        if section is None:
            section = Section(name=".list", kind="list", line=index)
            build.sections.append(section)
        section.entries.append(entry)

    if current is not None:
        build.errors.append(ParseIssue(current.line, f"section {current.name} is never closed"))

    return build


def parse_file(path: str) -> Buildfile:
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return parse(handle.read(), path=path)
