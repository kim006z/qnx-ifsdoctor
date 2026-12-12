#!/usr/bin/env python3
"""Render the ifsdoctor demo video from real runs.

Every terminal frame is drawn from the actual stdout of an actual command
(colours and exit code included); the report frames are screenshots of the
generated HTML file. Nothing in the video is hand-written output.

    python3 tools/make_demo.py            # builds docs/frames + docs/demo.mp4
    python3 tools/make_demo.py --fast     # half the frames, for a quick look

Requires: Pillow, ffmpeg.
"""

from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
FRAMES = ROOT / "docs" / "frames"
VIDEO = ROOT / "docs" / "demo.mp4"
REPORT_TOP = ROOT / "docs" / "screenshots" / "report-top.png"
REPORT_FINDINGS = ROOT / "docs" / "screenshots" / "report-findings.png"

WIDTH, HEIGHT = 1280, 720
CAPTION_H = 46
MARGIN = 32
LINE_HEIGHT = 25
FONT_SIZE = 17
FPS = 30
MAX_COLUMNS = 100

BG = (16, 16, 20)
BAR = (28, 28, 34)
CAPTION_BG = (10, 11, 14)
FG = (232, 230, 226)
DIM = (150, 148, 144)
ACCENT = (233, 178, 95)
RED = (233, 122, 105)
YELLOW = (233, 190, 105)
BLUE = (122, 170, 233)
GREEN = (140, 200, 140)
WHITE = (255, 255, 255)

ANSI_MAP = {
    "31": RED, "33": YELLOW, "34": BLUE, "32": GREEN,
    "1": WHITE, "2": DIM,
}

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/freefont/FreeMono.ttf",
]
BOLD_CANDIDATES = [
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
]


def _load_font(candidates: List[str], size: int) -> ImageFont.FreeTypeFont:
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    raise SystemExit("no monospace font found")


FONT = _load_font(FONT_CANDIDATES, FONT_SIZE)
FONT_SMALL = _load_font(FONT_CANDIDATES, 15)
FONT_TITLE = _load_font(BOLD_CANDIDATES, 46)
FONT_SUB = _load_font(FONT_CANDIDATES, 19)
FONT_CAPTION = _load_font(BOLD_CANDIDATES, 16)


@dataclass
class Scene:
    kind: str                     # "run" | "title" | "image"
    command: Optional[List[str]] = None
    headline: str = ""
    subtitle: str = ""
    caption: str = ""
    image: Optional[pathlib.Path] = None
    pause_after: float = 1.2
    per_line: int = 4             # frames spent revealing each output line


def run(command: List[str]) -> Tuple[int, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)
    env["COLUMNS"] = "110"
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, env=env, timeout=180)
    return result.returncode, result.stdout + result.stderr


ANSI_RE = re.compile(r"\x1b\[([0-9;]*)m")


def parse_ansi(text: str) -> List[List[Tuple[str, Tuple[int, int, int]]]]:
    """Split text into lines of (chunk, colour) runs."""
    lines: List[List[Tuple[str, Tuple[int, int, int]]]] = [[]]
    current = FG
    position = 0
    for match in ANSI_RE.finditer(text):
        chunk = text[position:match.start()]
        if chunk:
            lines[-1].append((chunk, current))
        codes = [c for c in match.group(1).split(";") if c]
        if not codes or "0" in codes:
            current = FG
        else:
            current = ANSI_MAP.get(codes[-1], current)
        position = match.end()
    tail = text[position:]
    if tail:
        lines[-1].append((tail, current))

    out: List[List[Tuple[str, Tuple[int, int, int]]]] = [[]]
    for chunk, colour in lines[0]:
        parts = chunk.split("\n")
        for index, part in enumerate(parts):
            if index:
                out.append([])
            if part:
                out[-1].append((part, colour))
    return [wrapped for line in out for wrapped in wrap_line(line, MAX_COLUMNS)]


def _merge(chars: List[Tuple[str, Tuple[int, int, int]]]) -> List[Tuple[str, Tuple[int, int, int]]]:
    """Group consecutive characters of the same colour back into runs."""
    merged: List[Tuple[str, Tuple[int, int, int]]] = []
    for char, colour in chars:
        if merged and merged[-1][1] == colour:
            merged[-1] = (merged[-1][0] + char, colour)
        else:
            merged.append((char, colour))
    return merged


def wrap_line(line: List[Tuple[str, Tuple[int, int, int]]], columns: int) -> List[List[Tuple[str, Tuple[int, int, int]]]]:
    """Word-wrap one styled line, breaking at spaces when there is one."""
    chars = [(char, colour) for chunk, colour in line for char in chunk]
    rows: List[List[Tuple[str, Tuple[int, int, int]]]] = []
    while chars:
        if len(chars) <= columns:
            rows.append(_merge(chars))
            break
        window = chars[:columns]
        cut = None
        for index in range(len(window) - 1, 0, -1):
            if window[index][0] == " ":
                cut = index
                break
        if cut is None:
            cut = columns
        rows.append(_merge(chars[:cut]))
        rest = chars[cut:]
        while rest and rest[0][0] == " ":
            rest = rest[1:]
        chars = rest
    return rows or [[]]


def draw_chrome(draw: ImageDraw.ImageDraw, title: str) -> None:
    draw.rectangle([0, 0, WIDTH, 32], fill=BAR)
    for i, colour in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        draw.ellipse([16 + i * 22, 10, 28 + i * 22, 22], fill=colour)
    draw.text((WIDTH // 2 - 80, 8), title, font=FONT_SMALL, fill=DIM)


def draw_caption(draw: ImageDraw.ImageDraw, caption: str) -> None:
    if not caption:
        return
    top = HEIGHT - CAPTION_H
    draw.rectangle([0, top, WIDTH, HEIGHT], fill=CAPTION_BG)
    draw.rectangle([0, top, WIDTH, top + 1], fill=(42, 47, 57))
    draw.rectangle([0, top + 1, 4, HEIGHT], fill=ACCENT)
    draw.text((22, top + 14), caption, font=FONT_CAPTION, fill=(220, 214, 204))


def render_lines(lines: List[List[Tuple[str, Tuple[int, int, int]]]], scroll: int = 0,
                 caption: str = "") -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    draw_chrome(draw, "ifsdoctor — zsh")
    y = 32 + MARGIN
    limit = HEIGHT - CAPTION_H - 8
    for line in lines[scroll:]:
        if y > limit:
            break
        x = MARGIN
        for chunk, colour in line:
            draw.text((x, y), chunk, font=FONT, fill=colour)
            x += draw.textlength(chunk, font=FONT)
        y += LINE_HEIGHT
    draw_caption(draw, caption)
    return image


def render_command_line(command: str, caption: str = "") -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    draw_chrome(draw, "ifsdoctor — zsh")
    y = 32 + MARGIN
    draw.text((MARGIN, y), "~/ifsdoctor $", font=FONT, fill=GREEN)
    draw.text((MARGIN + draw.textlength("~/ifsdoctor $ ", font=FONT), y), command, font=FONT, fill=WHITE)
    draw_caption(draw, caption)
    return image


def render_title(headline: str, subtitle: str, caption: str = "") -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    draw_chrome(draw, "ifsdoctor")
    draw.text((MARGIN + 24, 196), headline, font=FONT_TITLE, fill=ACCENT)
    y = 272
    for line in subtitle.split("\n"):
        draw.text((MARGIN + 26, y), line, font=FONT_SUB, fill=DIM)
        y += 32
    draw_caption(draw, caption)
    return image


def render_image(path: pathlib.Path, caption: str = "", zoom: float = 1.0) -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    draw_chrome(draw, f"report.html — {path.name}")
    if path.exists():
        shot = Image.open(path).convert("RGB")
        box_w = WIDTH - 2 * 26
        box_h = HEIGHT - 32 - CAPTION_H - 20
        scale = min(box_w / shot.width, box_h / shot.height) * zoom
        shot = shot.resize((int(shot.width * scale), int(shot.height * scale)), Image.LANCZOS)
        x = (WIDTH - shot.width) // 2
        y = 32 + 10
        image.paste(shot, (x, y))
        draw.rectangle([x, y, x + shot.width, y + shot.height], outline=(44, 48, 56))
    else:
        draw.text((MARGIN, 120), f"missing screenshot: {path}", font=FONT, fill=RED)
    draw_caption(draw, caption)
    return image


def visible_lines() -> int:
    return max(1, (HEIGHT - CAPTION_H - 32 - 2 * MARGIN) // LINE_HEIGHT)


def main(argv: Optional[List[str]] = None) -> int:
    fast = "--fast" in (argv or sys.argv[1:])
    if FRAMES.exists():
        shutil.rmtree(FRAMES)
    FRAMES.mkdir(parents=True)

    py = sys.executable
    scenes = [
        Scene("title", headline="ifsdoctor", caption="QNX Global Hackathon · Developer Tooling & Host Tools",
              subtitle="Static review of QNX 8.0 boot image buildfiles.\n"
                       "The image, the boot order, and the services that depend on each other.\n\n"
                       "A host tool: Python only, no QNX runtime, no SDP.\n"
                       "Every terminal frame below is a real run.",
              pause_after=4.6),
        Scene("run", caption="A clean image: structure, contents, sizes — exit 0",
              command=[py, "-m", "ifsdoctor", "examples/qemu-x86_64.build",
                       "--root", "examples/root", "--tree", "--color", "always"],
              pause_after=5.5),
        Scene("run", caption="The broken fixture: every finding has a line, a reason and a fix",
              command=[py, "-m", "ifsdoctor", "examples/broken-gateway.build",
                       "--root", "examples/root", "-v", "--color", "always"],
              pause_after=2.0, per_line=3),
        Scene("run", caption="Boot order: what each step provides, and what it needs first",
              command=[py, "-m", "ifsdoctor", "examples/broken-gateway.build",
                       "--root", "examples/root", "--boot", "--no-color"],
              pause_after=6.5, per_line=2),
        Scene("run", caption="The patch, before you apply it — --diff, then --fix keeps a copy",
              command=[py, "-m", "ifsdoctor", "examples/broken-gateway.build",
                       "--root", "examples/root", "--diff", "--no-color"],
              pause_after=8.0, per_line=2),
        Scene("run", caption="--html writes one self-contained report: no JS, no network",
              command=["sh", "-c",
                       "python3 -u -m ifsdoctor examples/broken-gateway.build --root examples/root "
                       "--html /tmp/ifsdoctor-report.html --quiet; code=$?; "
                       "ls -l /tmp/ifsdoctor-report.html | awk '{print $5 \" bytes\"}'; "
                       "echo \"report written, analysis exit $code\"; exit $code"],
              pause_after=3.5),
        Scene("image", image=REPORT_TOP, caption="The report: boot timeline, then the service dependency graph",
              pause_after=6.5),
        Scene("image", image=REPORT_FINDINGS, caption="…and every finding with the edit it proposes",
              pause_after=6.5),
        Scene("run", caption="105 tests, standard library only",
              command=[py, "-m", "unittest", "discover", "-s", "tests"],
              pause_after=4.5),
        Scene("title", headline="github.com/kim006z/qnx-ifsdoctor",
              caption="ifsdoctor 0.4 · MIT · pip install -e . && ifsdoctor image.build",
              subtitle="27 rules: 16 on the image, 11 on boot order.\n"
                       "105 tests, a GitHub Actions workflow and a pre-commit hook.\n\n"
                       "Static analysis of the buildfile — a serial console is still the final word.",
              pause_after=5.0),
    ]

    frame_number = 0
    stride = 2 if fast else 1

    def save(image: Image.Image) -> None:
        nonlocal frame_number
        image.save(FRAMES / f"frame_{frame_number:05d}.png")
        frame_number += 1

    for scene in scenes:
        if scene.kind == "title":
            frame = render_title(scene.headline, scene.subtitle, scene.caption)
            for _ in range(int(scene.pause_after * FPS / stride)):
                save(frame)
            continue

        if scene.kind == "image":
            assert scene.image is not None
            frame = render_image(scene.image, scene.caption)
            for _ in range(int(scene.pause_after * FPS / stride)):
                save(frame)
            continue

        assert scene.command is not None
        if scene.command[0] == sys.executable:
            display = "python3 " + " ".join(scene.command[1:])
        elif scene.command[0] == "sh":
            display = scene.command[2]
        else:
            display = " ".join(scene.command)
        for index in range(8, len(display) + 1, 8):
            save(render_command_line(display[:index], scene.caption))
        for _ in range(8):
            save(render_command_line(display, scene.caption))

        code, output = run(scene.command)
        lines = parse_ansi(output)
        exit_line = [[(f"(exit {code})", GREEN if code == 0 else RED)]]
        room = visible_lines()

        if len(lines) <= room:
            shown: List[List[Tuple[str, Tuple[int, int, int]]]] = []
            for line in lines:
                shown.append(line)
                for _ in range(scene.per_line):
                    save(render_lines(shown, caption=scene.caption))
            finished = list(lines) + exit_line
            for _ in range(int(scene.pause_after * FPS / stride)):
                save(render_lines(finished, caption=scene.caption))
        else:
            # Long output: reveal from the top, then follow it down to the end.
            for count in range(1, len(lines) + 1):
                scroll = max(0, count - room)
                for _ in range(max(1, scene.per_line // 2)):
                    save(render_lines(lines[:count], scroll=scroll, caption=scene.caption))
            finished = list(lines) + exit_line
            scroll = max(0, len(finished) - room)
            for _ in range(int(scene.pause_after * FPS / stride)):
                save(render_lines(finished, scroll=scroll, caption=scene.caption))

    print(f"{frame_number} frames in {FRAMES}")

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("ffmpeg not found; frames only")
        return 0
    subprocess.run([
        ffmpeg, "-y", "-loglevel", "error", "-framerate", str(FPS),
        "-i", str(FRAMES / "frame_%05d.png"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-movflags", "+faststart",
        str(VIDEO),
    ], check=True)
    print(f"video: {VIDEO}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
