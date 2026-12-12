"""Render a review as one self-contained HTML file.

The report is meant to be opened next to a terminal: it shows the boot order as
a timeline, the service dependencies as a graph, what the image is made of, and
every finding with the fix a reader could apply.  No external CSS, JS, fonts or
images — the file works from a USB stick on a machine with no network.
"""

from __future__ import annotations

import html
from typing import Dict, List, Optional, Tuple

from .model import Issue, Report

ROLE_LABEL = {
    "startup": "startup",
    "kernel": "kernel",
    "serial-driver": "serial driver",
    "storage-driver": "storage driver",
    "network-stack": "network stack",
    "dhcp": "dhcp",
    "network-app": "network app",
    "mount": "mount",
    "service": "service",
    "waitfor": "waitfor",
    "reopen": "reopen",
    "words": "script",
}

ROLE_COLOR = {
    "startup": "#c8a2c8",
    "kernel": "#b9a6e8",
    "serial-driver": "#7fb3d5",
    "storage-driver": "#6fbf9f",
    "network-stack": "#6fa8dc",
    "dhcp": "#d9a066",
    "network-app": "#e0b46a",
    "mount": "#d98a7a",
    "service": "#a8b8c8",
    "waitfor": "#8a8f98",
    "reopen": "#8a8f98",
    "words": "#6b7078",
}

SEVERITY_LABEL = {"error": "error", "warning": "warning", "info": "note"}
SEVERITY_COLOR = {"error": "#e5796a", "warning": "#e9b25f", "info": "#7aa9e5"}

ROLE_ORDER = [
    "startup", "kernel", "serial-driver", "storage-driver", "network-stack",
    "dhcp", "network-app", "mount", "service", "waitfor", "reopen",
]

#: Lanes keep the dependency graph readable: arrows mostly stay inside a lane
#: or step across to the next one, instead of swooping down the whole canvas.
LANES = [
    ("boot", {"startup", "kernel"}),
    ("drivers", {"serial-driver", "storage-driver"}),
    ("network", {"network-stack", "dhcp", "network-app"}),
    ("system", {"mount", "service", "waitfor", "reopen"}),
]


def _lane_of(role: str) -> int:
    for index, (_name, roles) in enumerate(LANES):
        if role in roles:
            return index
    return len(LANES) - 1


def _e(value: object) -> str:
    return html.escape(str(value), quote=True)


def _kib(value: int) -> str:
    if value >= 1024 * 1024:
        return f"{value / (1024 * 1024):.1f} MiB"
    if value >= 1024:
        return f"{value / 1024:.1f} KiB"
    return f"{value} B"


def _summary_cards(report: Report) -> str:
    cards = [
        ("errors", len(report.errors), "must fix before boot"),
        ("warnings", len(report.warnings), "likely boot failures"),
        ("notes", len(report.infos), "worth a look"),
        ("image entries", len(report.nodes), f"{_kib(report.total_bytes)} measured"),
    ]
    out = []
    for label, value, note in cards:
        out.append(
            f'<div class="card"><span class="card-label">{_e(label)}</span>'
            f'<span class="card-value">{_e(value)}</span>'
            f'<span class="card-note">{_e(note)}</span></div>'
        )
    return "".join(out)


def _timeline(report: Report) -> str:
    analysis = report.boot
    if analysis is None or not getattr(analysis, "steps", None):
        return '<p class="muted">No script section to time.</p>'
    steps = [s for s in analysis.steps if s.index >= 0]
    if not steps:
        return '<p class="muted">The script section has no commands.</p>'
    total = max(analysis.total_ms, 1)
    error_lines = {issue.line for issue in report.errors}
    rows = []
    for step in steps:
        width = max(0.8, step.estimate_ms / total * 100)
        left = max(0.0, (step.at_ms - step.estimate_ms) / total * 100)
        color = ROLE_COLOR.get(step.role, "#a8b8c8")
        bad = step.line in error_lines
        rows.append(
            f'<div class="tl-row">'
            f'<span class="tl-name" title="line {step.line}: {_e(step.text)}">{_e(step.program)}</span>'
            f'<span class="tl-track"><i class="tl-bar{" bad" if bad else ""}" style="left:{left:.2f}%;width:{width:.2f}%;'
            f'background:{color}"></i></span>'
            f'<span class="tl-ms">{step.at_ms} ms</span>'
            f'<span class="tl-role" style="color:{color}">{_e(ROLE_LABEL.get(step.role, step.role))}</span>'
            f'</div>'
        )
    return (
        f'<div class="timeline">{"".join(rows)}</div>'
        f'<p class="muted">Estimated from step types only ({analysis.total_ms} ms total). '
        f'Real hardware adds driver init and device discovery; the order is what matters here.</p>'
    )


def _graph(report: Report) -> str:
    analysis = report.boot
    if analysis is None:
        return '<p class="muted">No boot script to draw.</p>'
    steps = [s for s in analysis.steps if s.index >= 0 and s.role != "words"]
    if not steps:
        return '<p class="muted">Nothing to draw: the script has no services.</p>'

    lanes_used = sorted({_lane_of(step.role) for step in steps})
    width = max(820, 220 + len(steps) * 132)
    height = 46 + len(lanes_used) * 74
    row_of = {lane: index for index, lane in enumerate(lanes_used)}
    pos: Dict[int, Tuple[float, float]] = {}
    for index, step in enumerate(steps):
        x = 160 + index * ((width - 240) / max(1, len(steps) - 1))
        y = 46 + row_of[_lane_of(step.role)] * 74
        pos[step.index] = (x, y)

    error_lines = {issue.line for issue in report.errors}
    parts = [
        f'<svg viewBox="0 0 {width} {height}" class="graph" role="img" '
        f'aria-label="Service dependency graph for {_e(report.buildfile)}">',
        '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
        'orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#8f8a82"/></marker></defs>',
    ]
    for lane in lanes_used:
        y = 46 + row_of[lane] * 74
        parts.append(f'<text x="12" y="{y + 4}" class="role">{_e(LANES[lane][0])}</text>')

    for step in steps:
        for provider in step.depends_on:
            if provider not in pos:
                continue
            x1, y1 = pos[provider]
            x2, y2 = pos[step.index]
            mid = (x1 + x2) / 2
            parts.append(
                f'<path d="M {x1 + 52} {y1} C {mid} {y1}, {mid} {y2}, {x2 - 52} {y2}" '
                f'fill="none" stroke="#8f8a82" stroke-opacity="0.55" stroke-width="1.3" '
                f'marker-end="url(#arrow)"/>'
            )

    for step in steps:
        x, y = pos[step.index]
        color = ROLE_COLOR.get(step.role, "#a8b8c8")
        bad = step.line in error_lines
        stroke = SEVERITY_COLOR["error"] if bad else color
        label = step.program if len(step.program) <= 16 else step.program[:15] + "…"
        parts.append(
            f'<g><rect x="{x - 52}" y="{y - 15}" width="104" height="30" rx="8" '
            f'fill="#1d2027" stroke="{stroke}" stroke-width="{2 if bad else 1.1}"/>'
            f'<text x="{x}" y="{y + 4}" class="node">{_e(label)}</text>'
            f'<text x="{x}" y="{y + 26}" class="line">L{step.line}</text></g>'
        )
    parts.append("</svg>")
    return "".join(parts) + (
        '<p class="muted">An arrow means the step consumes something an earlier step provides '
        '(a device node, the network stack). A red outline marks a step the rules found broken.</p>'
    )


def _composition(report: Report) -> str:
    files = [node for node in report.nodes if node.kind == "file"]
    if not files:
        return '<p class="muted">No file sizes measured.</p>'
    groups = {"libraries": 0, "programs": 0, "config & data": 0}
    for node in files:
        base = node.path.rsplit("/", 1)[-1]
        if ".so" in base or base.startswith("lib"):
            groups["libraries"] += node.size
        elif node.path.startswith("/proc/boot/"):
            groups["programs"] += node.size
        else:
            groups["config & data"] += node.size
    total = max(sum(groups.values()), 1)
    rows = []
    colors = {"libraries": "#6fa8dc", "programs": "#6fbf9f", "config & data": "#d9a066"}
    for label, size in groups.items():
        share = size / total * 100
        rows.append(
            f'<div class="comp-row"><span>{_e(label)}</span>'
            f'<span class="comp-track"><i style="width:{share:.1f}%;background:{colors[label]}"></i></span>'
            f'<span class="comp-size">{_kib(size)}</span></div>'
        )
    biggest = sorted(files, key=lambda node: node.size, reverse=True)[:6]
    table = "".join(
        f"<tr><td><code>{_e(node.path)}</code></td><td class=\"num\">{_e(_kib(node.size))}</td></tr>"
        for node in biggest
    )
    return (
        f'<div class="composition">{"".join(rows)}</div>'
        f'<table class="plain"><thead><tr><th>largest entries</th><th class="num">size</th></tr></thead>'
        f'<tbody>{table}</tbody></table>'
    )


def _issue(issue: Issue) -> str:
    color = SEVERITY_COLOR.get(issue.severity, "#a8b8c8")
    where = f"line {issue.line}" if issue.line else "file"
    fix = ""
    if issue.fix is not None:
        edits = "".join(
            f'<li><code>{_e(edit.action.replace("_", " "))}</code> line {edit.line}'
            + (f': <code>{_e(edit.text)}</code>' if edit.text else "")
            + (f' <span class="muted">— {_e(edit.note)}</span>' if edit.note else "")
            + "</li>"
            for edit in issue.fix.edits
        )
        safe = "safe" if issue.fix.safe else "needs review"
        fix = (
            f'<details class="fix"><summary>fix: {_e(issue.fix.summary)} '
            f'<span class="tag {"ok" if issue.fix.safe else "warn"}">{_e(safe)}</span></summary>'
            f"<ul>{edits}</ul></details>"
        )
    return (
        f'<article class="issue sev-{_e(issue.severity)}">'
        f'<header><span class="badge" style="border-color:{color};color:{color}">{_e(issue.code)}</span>'
        f'<span class="sev" style="color:{color}">{_e(SEVERITY_LABEL.get(issue.severity, issue.severity))}</span>'
        f'<span class="where">{_e(where)}</span>'
        f'<span class="cat">{_e(issue.category)}</span></header>'
        f'<p class="msg">{_e(issue.message)}</p>'
        + (f'<p class="hint">{_e(issue.hint)}</p>' if issue.hint else "")
        + fix
        + "</article>"
    )


def render(report: Report, subtitle: str = "static review of a QNX 8.0 boot image buildfile") -> str:
    """The whole report as one HTML document."""
    issues = report.sorted_issues()
    buildfile = report.buildfile.rsplit("/", 1)[-1]
    generated = report.generated_at or ""
    issue_html = "".join(_issue(issue) for issue in issues) or (
        '<p class="clean">No findings. The image is well formed and the boot order holds.</p>'
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ifsdoctor · {_e(buildfile)}</title>
<style>
  :root {{
    --bg: #0f1115; --panel: #16191f; --panel-2: #1b1f27; --line: #2a2f39;
    --ink: #e8e4dc; --dim: #9a958c; --faint: #6f6a63; --amber: #e9b25f;
    --mono: ui-monospace, "SF Mono", "Cascadia Mono", Menlo, Consolas, monospace;
    --serif: "Iowan Old Style", Palatino, Georgia, serif;
    --sans: ui-sans-serif, -apple-system, "Segoe UI", Roboto, Arial, sans-serif;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--bg); color: var(--ink); font-family: var(--sans);
         -webkit-font-smoothing: antialiased; }}
  .page {{ max-width: 1120px; margin: 0 auto; padding: 34px 26px 60px; }}
  header.head {{ display: flex; align-items: flex-end; gap: 18px; flex-wrap: wrap;
                 border-bottom: 1px solid var(--line); padding-bottom: 18px; }}
  header.head h1 {{ font-family: var(--serif); font-weight: 500; font-size: 2rem; margin: 0; letter-spacing: -0.01em; }}
  header.head h1 span {{ color: var(--amber); }}
  header.head .sub {{ color: var(--dim); font-size: 0.9rem; font-family: var(--serif); font-style: italic; }}
  header.head .stamp {{ margin-left: auto; font-family: var(--mono); font-size: 0.7rem; color: var(--faint); text-align: right; }}
  .cards {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin: 22px 0 30px; }}
  .card {{ background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 12px 14px; display: grid; gap: 2px; }}
  .card-label {{ font-family: var(--mono); font-size: 0.64rem; letter-spacing: 0.14em; text-transform: uppercase; color: var(--dim); }}
  .card-value {{ font-family: var(--mono); font-size: 1.6rem; }}
  .card-note {{ font-size: 0.72rem; color: var(--faint); }}
  section {{ margin: 34px 0; }}
  section > h2 {{ font-family: var(--serif); font-weight: 500; font-size: 1.16rem; margin: 0 0 4px; }}
  section > .lead {{ color: var(--dim); font-size: 0.86rem; margin: 0 0 14px; max-width: 70ch; line-height: 1.5; }}
  .muted {{ color: var(--faint); font-size: 0.8rem; }}
  .timeline {{ border: 1px solid var(--line); border-radius: 12px; background: var(--panel); padding: 10px 14px; }}
  .tl-row {{ display: grid; grid-template-columns: 160px 1fr 70px 110px; gap: 10px; align-items: center; padding: 4px 0; }}
  .tl-name {{ font-family: var(--mono); font-size: 0.76rem; color: var(--ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
  .tl-track {{ position: relative; height: 14px; background: #12151a; border: 1px solid #232830; border-radius: 6px; overflow: hidden; }}
  .tl-bar {{ position: absolute; top: 0; bottom: 0; border-radius: 4px; opacity: 0.85; }}
  .tl-bar.bad {{ box-shadow: inset 0 0 0 1.5px #e5796a; }}
  .tl-ms {{ font-family: var(--mono); font-size: 0.72rem; color: var(--dim); text-align: right; }}
  .tl-role {{ font-family: var(--mono); font-size: 0.66rem; letter-spacing: 0.06em; text-transform: uppercase; }}
  .graph {{ width: 100%; height: auto; border: 1px solid var(--line); border-radius: 12px; background: var(--panel); }}
  .graph .role {{ font-family: var(--mono); font-size: 10px; fill: var(--faint); letter-spacing: 0.1em; text-transform: uppercase; }}
  .graph .node {{ font-family: var(--mono); font-size: 11px; fill: var(--ink); text-anchor: middle; }}
  .graph .line {{ font-family: var(--mono); font-size: 8.5px; fill: var(--faint); text-anchor: middle; letter-spacing: 0.06em; }}
  .composition {{ display: grid; gap: 7px; margin-bottom: 14px; }}
  .comp-row {{ display: grid; grid-template-columns: 130px 1fr 80px; gap: 10px; align-items: center; font-size: 0.82rem; }}
  .comp-track {{ height: 10px; background: #12151a; border: 1px solid #232830; border-radius: 5px; overflow: hidden; }}
  .comp-track i {{ display: block; height: 100%; }}
  .comp-size {{ font-family: var(--mono); font-size: 0.74rem; color: var(--dim); text-align: right; }}
  table.plain {{ width: 100%; border-collapse: collapse; font-size: 0.82rem; }}
  table.plain th {{ text-align: left; font-family: var(--mono); font-size: 0.64rem; letter-spacing: 0.12em;
                    text-transform: uppercase; color: var(--faint); border-bottom: 1px solid var(--line); padding: 6px 4px; }}
  table.plain td {{ border-bottom: 1px solid #20242c; padding: 6px 4px; }}
  table.plain td.num {{ text-align: right; font-family: var(--mono); color: var(--dim); }}
  code {{ font-family: var(--mono); font-size: 0.92em; color: #d9c9a8; }}
  .issue {{ background: var(--panel); border: 1px solid var(--line); border-left-width: 3px; border-radius: 10px;
            padding: 12px 14px; margin-bottom: 9px; }}
  .issue.sev-error {{ border-left-color: #e5796a; }}
  .issue.sev-warning {{ border-left-color: #e9b25f; }}
  .issue.sev-info {{ border-left-color: #7aa9e5; }}
  .issue header {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
  .badge {{ font-family: var(--mono); font-size: 0.7rem; border: 1px solid; border-radius: 5px; padding: 1px 6px; }}
  .sev {{ font-family: var(--mono); font-size: 0.66rem; letter-spacing: 0.1em; text-transform: uppercase; }}
  .where, .cat {{ font-family: var(--mono); font-size: 0.66rem; color: var(--faint); }}
  .cat {{ margin-left: auto; letter-spacing: 0.1em; text-transform: uppercase; }}
  .msg {{ margin: 7px 0 4px; font-size: 0.92rem; line-height: 1.45; }}
  .hint {{ margin: 0; color: var(--dim); font-size: 0.82rem; line-height: 1.5; }}
  .fix {{ margin-top: 8px; border-top: 1px dashed #2a2f39; padding-top: 7px; }}
  .fix summary {{ cursor: pointer; font-family: var(--mono); font-size: 0.72rem; color: var(--amber); }}
  .fix ul {{ margin: 7px 0 0; padding-left: 18px; font-size: 0.78rem; color: var(--dim); }}
  .fix li {{ margin: 3px 0; }}
  .tag {{ font-size: 0.6rem; border-radius: 4px; padding: 1px 5px; margin-left: 5px; letter-spacing: 0.08em; text-transform: uppercase; }}
  .tag.ok {{ background: rgba(111,191,159,0.16); color: #6fbf9f; }}
  .tag.warn {{ background: rgba(233,178,95,0.14); color: var(--amber); }}
  .clean {{ background: rgba(111,191,159,0.08); border: 1px solid rgba(111,191,159,0.3); border-radius: 10px;
            padding: 16px; color: #9fd2b7; }}
  footer {{ margin-top: 40px; border-top: 1px solid var(--line); padding-top: 14px; color: var(--faint);
            font-size: 0.74rem; display: flex; gap: 16px; flex-wrap: wrap; }}
  @media (max-width: 720px) {{
    .cards {{ grid-template-columns: repeat(2, 1fr); }}
    .tl-row {{ grid-template-columns: 110px 1fr 54px; }}
    .tl-role {{ display: none; }}
  }}
</style>
</head>
<body>
<div class="page">
  <header class="head">
    <h1>ifs<span>doctor</span></h1>
    <span class="sub">{_e(subtitle)}</span>
    <span class="stamp">{_e(buildfile)}<br>{_e(generated)}</span>
  </header>

  <div class="cards">{_summary_cards(report)}</div>

  <section>
    <h2>Boot order</h2>
    <p class="lead">Every executable line of the script section, in the order mkifs runs it. The bar shows the
    estimated cost of the step; a red outline marks a step with an error finding.</p>
    {_timeline(report)}
  </section>

  <section>
    <h2>Service dependencies</h2>
    <p class="lead">What each step needs, and which earlier step provided it. This is the diagram to read when a
    board boots to a blank console: the first arrow that points nowhere is the failure.</p>
    {_graph(report)}
  </section>

  <section>
    <h2>What is in the image</h2>
    <p class="lead">Sizes measured from the files the buildfile pulls in with <code>--root</code>. Boot image
    size is a budget on most boards; the split usually matters more than the total.</p>
    {_composition(report)}
  </section>

  <section>
    <h2>Findings</h2>
    <p class="lead">{len(report.errors)} error(s), {len(report.warnings)} warning(s), {len(report.infos)} note(s),
    in the order they would bite.</p>
    {issue_html}
  </section>

  <footer>
    <span>ifsdoctor · static analysis of the buildfile only — nothing here was run on a QNX target.</span>
    <span>boot timings are estimates from step types.</span>
  </footer>
</div>
</body>
</html>
"""
