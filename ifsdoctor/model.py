"""Model objects for a parsed QNX buildfile.

A QNX boot image (IFS) is described by a *buildfile* that mkifs turns into
the image.  This module holds the neutral data structures that the parser
produces and that the rules and the CLI consume.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


@dataclass
class Attributes:
    """Attributes that appear in front of a buildfile entry or section."""

    raw: List[str] = field(default_factory=list)
    virtual: Optional[str] = None
    entry_type: Optional[str] = None      # "link" / "file" / None
    data: Optional[str] = None            # e.g. "copy"
    perms: Optional[str] = None
    uid: Optional[str] = None
    gid: Optional[str] = None
    ditto: bool = False
    script: bool = False                  # [+script]
    raw_script: bool = False              # [+rawscript]

    def as_dict(self) -> Dict[str, object]:
        return {
            "virtual": self.virtual,
            "type": self.entry_type,
            "data": self.data,
            "perms": self.perms,
            "uid": self.uid,
            "gid": self.gid,
            "ditto": self.ditto,
            "script": self.script,
            "raw_script": self.raw_script,
        }

    def to_buildfile(self) -> str:
        """Render the attributes back into buildfile syntax."""
        parts = [a for a in self.raw if a not in ("",)]
        return "[" + " ".join(parts) + "]" if parts else ""


@dataclass
class Entry:
    """A single file / link / directory entry inside a section."""

    dest: str
    src: Optional[str]
    line: int
    section: str
    attributes: Attributes = field(default_factory=Attributes)

    @property
    def is_link(self) -> bool:
        return self.attributes.entry_type == "link"

    @property
    def is_ditto(self) -> bool:
        return self.attributes.ditto

    def to_buildfile(self) -> str:
        prefix = self.attributes.to_buildfile()
        body = f"{self.dest} = {self.src}" if self.src and self.src != self.dest else self.dest
        return f"{prefix} {body}".strip()


@dataclass
class Section:
    """A named or unnamed section of a buildfile."""

    name: str
    kind: str                       # "bootstrap" | "script" | "list"
    line: int
    attributes: Attributes = field(default_factory=Attributes)
    entries: List[Entry] = field(default_factory=list)
    commands: List["Command"] = field(default_factory=list)

    @property
    def is_bootstrap(self) -> bool:
        return self.kind == "bootstrap"

    @property
    def is_script(self) -> bool:
        return self.kind == "script"


@dataclass
class Command:
    """One line of a script section."""

    text: str
    line: int
    section: str

    @property
    def program(self) -> Optional[str]:
        """The command word, if this line runs a program.

        Leading `VAR=value` assignments (`PATH=/proc/boot procnto-smp-instr`) are
        skipped, because that is how a buildfile passes the search path to the
        kernel line.
        """
        stripped = self.text.strip()
        if not stripped or stripped.startswith("#"):
            return None
        tokens = stripped.split()
        while tokens and "=" in tokens[0]:
            tokens.pop(0)
        if not tokens:
            return None
        word = tokens[0]
        if word.startswith("$") or word.startswith("#"):
            return None
        return word


@dataclass
class Buildfile:
    path: str
    sections: List[Section] = field(default_factory=list)
    errors: List["ParseIssue"] = field(default_factory=list)
    #: The source, line by line, so a fix can edit the real text instead of
    #: re-serialising the model and losing the author's formatting.
    lines: List[str] = field(default_factory=list)

    # ---- conveniences -------------------------------------------------
    @property
    def entries(self) -> List[Entry]:
        out: List[Entry] = []
        for section in self.sections:
            out.extend(section.entries)
        return out

    @property
    def bootstrap(self) -> Optional[Section]:
        for section in self.sections:
            if section.is_bootstrap:
                return section
        return None

    @property
    def scripts(self) -> List[Section]:
        return [s for s in self.sections if s.is_script]

    def section(self, name: str) -> Optional[Section]:
        for section in self.sections:
            if section.name == name:
                return section
        return None

    def image_paths(self) -> Dict[str, Entry]:
        """dest path -> entry, for everything the image would contain."""
        return {entry.dest: entry for entry in self.entries}


@dataclass
class ParseIssue:
    line: int
    message: str


@dataclass
class Edit:
    """One text edit a fix would make, anchored to a 1-based source line."""

    line: int
    action: str                      # replace | delete | insert_before | insert_after
    text: str = ""
    note: str = ""

    def as_dict(self) -> Dict[str, object]:
        return {"line": self.line, "action": self.action, "text": self.text, "note": self.note}


@dataclass
class Fix:
    """A proposed change to the buildfile for one issue."""

    summary: str
    edits: List[Edit] = field(default_factory=list)
    safe: bool = True                # safe = the meaning of the image is unchanged

    def as_dict(self) -> Dict[str, object]:
        return {
            "summary": self.summary,
            "safe": self.safe,
            "edits": [edit.as_dict() for edit in self.edits],
        }


@dataclass
class Issue:
    """A finding produced by a rule."""

    code: str
    severity: str                    # error | warning | info
    message: str
    line: int = 0
    hint: str = ""
    fix: Optional[Fix] = None
    category: str = "structure"      # structure | image | script | boot

    def as_dict(self) -> Dict[str, object]:
        payload: Dict[str, object] = {
            "code": self.code,
            "severity": self.severity,
            "category": self.category,
            "message": self.message,
            "line": self.line,
            "hint": self.hint,
        }
        if self.fix is not None:
            payload["fix"] = self.fix.as_dict()
        return payload


@dataclass
class ImageNode:
    """One row of the simulated image tree."""

    path: str
    kind: str                        # file | link | dir
    size: int = 0
    target: Optional[str] = None
    perms: Optional[str] = None
    line: int = 0

    def as_dict(self) -> Dict[str, object]:
        return {
            "path": self.path,
            "kind": self.kind,
            "size": self.size,
            "target": self.target,
            "perms": self.perms,
        }


@dataclass
class Report:
    buildfile: str
    issues: List[Issue] = field(default_factory=list)
    nodes: List[ImageNode] = field(default_factory=list)
    total_bytes: int = 0
    boot: Optional[object] = None    # boot.BootAnalysis, kept loose to avoid a cycle
    size_limit: int = 0
    generated_at: str = ""

    @property
    def errors(self) -> List[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> List[Issue]:
        return [i for i in self.issues if i.severity == "warning"]

    @property
    def infos(self) -> List[Issue]:
        return [i for i in self.issues if i.severity == "info"]

    def sorted_issues(self) -> List[Issue]:
        return sorted(self.issues, key=lambda i: (SEVERITY_ORDER.get(i.severity, 9), i.line, i.code))

    def exit_code(self) -> int:
        if self.errors:
            return 2
        if self.warnings:
            return 1
        return 0

    def as_dict(self) -> Dict[str, object]:
        return {
            "buildfile": self.buildfile,
            "summary": {
                "errors": len(self.errors),
                "warnings": len(self.warnings),
                "infos": len(self.infos),
                "image_bytes": self.total_bytes,
                "entries": len(self.nodes),
            },
            "issues": [i.as_dict() for i in self.sorted_issues()],
            "image": [n.as_dict() for n in self.nodes],
            "boot": self.boot.as_dict() if hasattr(self.boot, "as_dict") else None,
            "generated_at": self.generated_at,
        }
