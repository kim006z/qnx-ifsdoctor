#!/usr/bin/env python3
"""Render a terminal screencast of a real ifsdoctor session.

Every frame is drawn from the actual stdout of a real run (ANSI colours
included); nothing in the video is hand-written output. Scenes are described in
SCENES, each one a real command with real arguments.

    python3 tools/make_demo.py                # builds docs/frames + docs/demo.mp4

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
from typing import List, Tuple

from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
FRAMES = ROOT / "docs" / "frames"
VIDEO = ROOT / "docs" / "demo.mp4"

WIDTH, HEIGHT = 1280, 720
MARGIN = 36
LINE_HEIGHT = 27
FONT_SIZE = 19
FPS = 30

BG = (16, 16, 20)
BAR = (28, 28, 34)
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
FONT_SMALL = _load_font(FONT_CANDIDATES, 16)
FONT_TITLE = _load_font(BOLD_CANDIDATES, 40)
FONT_SUB = _load_font(FONT_CANDIDATES, 20)


@dataclass
class Scene:
    kind: str                 # "run" | "title"
    command: List[str] = None
    headline: str = ""
    subtitle: str = ""
    pause_after: float = 1.2
    per_line: int = 4         # frames spent revealing each output line


def run(command: List[str]) -> Tuple[int, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)
    env["COLUMNS"] = "110"
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, env=env, timeout=120)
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
    # real line breaks, then wrap wide lines so nothing is clipped
    out: List[List[Tuple[str, Tuple[int, int, int]]]] = [[]]
    for chunk, colour in lines[0]:
        parts = chunk.split("\n")
        for index, part in enumerate(parts):
            if index:
                out.append([])
            if part:
                out[-1].append((part, colour))
    return [wrapped for line in out for wrapped in wrap_line(line, MAX_COLUMNS)]


MAX_COLUMNS = 96


def wrap_line(line: List[Tuple[str, Tuple[int, int, int]]], columns: int) -> List[List[Tuple[str, Tuple[int, int, int]]]]:
    """Re-flow one styled line into several lines of at most `columns` characters."""
    rows: List[List[Tuple[str, Tuple[int, int, int]]]] = [[]]
    used = 0
    for chunk, colour in line:
        remaining = chunk
        while remaining:
            space = columns - used
            if space <= 0:
                rows.append([("  ", DIM)])
                used = 2
                continue
            piece, remaining = remaining[:space], remaining[space:]
            rows[-1].append((piece, colour))
            used += len(piece)
    return rows


def draw_chrome(draw: ImageDraw.ImageDraw, title: str) -> None:
    draw.rectangle([0, 0, WIDTH, 34], fill=BAR)
    for i, colour in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        draw.ellipse([16 + i * 22, 11, 28 + i * 22, 23], fill=colour)
    draw.text((WIDTH // 2 - 90, 9), title, font=FONT_SMALL, fill=DIM)


def render_lines(lines: List[List[Tuple[str, Tuple[int, int, int]]]], scroll: int = 0) -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    draw_chrome(draw, "ifsdoctor — zsh")
    y = 34 + MARGIN
    for line in lines[scroll:]:
        if y > HEIGHT - MARGIN:
            break
        x = MARGIN
        for chunk, colour in line:
            draw.text((x, y), chunk, font=FONT, fill=colour)
            x += draw.textlength(chunk, font=FONT)
        y += LINE_HEIGHT
    return image


def render_command_line(command: str) -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    draw_chrome(draw, "ifsdoctor — zsh")
    y = 34 + MARGIN
    draw.text((MARGIN, y), "~/ifsdoctor $", font=FONT, fill=GREEN)
    draw.text((MARGIN + draw.textlength("~/ifsdoctor $ ", font=FONT), y), command, font=FONT, fill=WHITE)
    return image


def render_title(headline: str, subtitle: str) -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    draw_chrome(draw, "ifsdoctor")
    draw.text((MARGIN + 20, 220), headline, font=FONT_TITLE, fill=ACCENT)
    y = 290
    for line in subtitle.split("\n"):
        draw.text((MARGIN + 22, y), line, font=FONT_SUB, fill=DIM)
        y += 32
    return image


def main() -> int:
    if FRAMES.exists():
        shutil.rmtree(FRAMES)
    FRAMES.mkdir(parents=True)

    scenes = [
        Scene("title", headline="ifsdoctor",
              subtitle="Static review of QNX 8.0 boot image buildfiles.\nA host tool: no QNX runtime needed, no SDP install, runs in CI.\n\nEvery frame below is a real run.", pause_after=3.2),
        Scene("run", command=[sys.executable, "-m", "ifsdoctor", "examples/qemu-x86_64.build",
                              "--root", "examples/root", "--tree", "--color", "always"], pause_after=6.0),
        Scene("run", command=[sys.executable, "-m", "ifsdoctor", "examples/broken-gateway.build",
                              "--root", "examples/root", "-v", "--color", "always"], pause_after=7.5),
        Scene("run", command=["sh", "-c",
                              "python3 -m ifsdoctor examples/broken-gateway.build --root examples/root --json | head -16"],
              pause_after=5.5, per_line=5),
        Scene("run", command=[sys.executable, "-m", "unittest", "discover", "-s", "tests"], pause_after=4.5),
        Scene("title", headline="github.com/kim006z/qnx-ifsdoctor",
              subtitle="Developer Tooling & Host Tools track · QNX Global Hackathon\n\nEvery rule reads the buildfile; every test runs the rules.", pause_after=4.0),
    ]

    frame_number = 0
    for scene in scenes:
        if scene.kind == "title":
            frame = render_title(scene.headline, scene.subtitle)
            for _ in range(int(scene.pause_after * FPS)):
                frame.save(FRAMES / f"frame_{frame_number:05d}.png")
                frame_number += 1
            continue

        display = " ".join(scene.command[1:])
        typed = render_command_line("")
        for index in range(6, len(display) + 1, 6):
            image = render_command_line(display[:index])
            image.save(FRAMES / f"frame_{frame_number:05d}.png")
            frame_number += 1
        for _ in range(6):
            typed = render_command_line(display)
            typed.save(FRAMES / f"frame_{frame_number:05d}.png")
            frame_number += 1

        code, output = run(scene.command)
        lines = parse_ansi(output)
        exit_line = [[(f"(exit {code})", GREEN if code == 0 else RED)]]
        visible: List[List[Tuple[str, Tuple[int, int, int]]]] = []
        for line in lines:
            visible.append(line)
            for _ in range(scene.per_line):
                render_lines(list(visible)).save(FRAMES / f"frame_{frame_number:05d}.png")
                frame_number += 1
        finished = list(lines) + exit_line
        for _ in range(int(scene.pause_after * FPS)):
            render_lines(finished).save(FRAMES / f"frame_{frame_number:05d}.png")
            frame_number += 1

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
