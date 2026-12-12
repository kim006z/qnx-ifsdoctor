#!/usr/bin/env python3
"""Draw the Devpost thumbnail (1200x900) for ifsdoctor.

The boot-order strip is drawn from the same data the tool prints for the broken
example (program, role, estimated cost), so the picture is of the real finding
rather than an illustration of one.

    python3 tools/make_thumbnail.py
"""

from __future__ import annotations

import pathlib
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ifsdoctor import boot, parser, rules  # noqa: E402

OUT = ROOT / "docs" / "thumbnail.png"
W, H = 1200, 900
BG = (15, 17, 21)
PANEL = (23, 26, 32)
INK = (232, 228, 220)
DIM = (154, 149, 140)
FAINT = (111, 106, 99)
AMBER = (233, 178, 95)
RED = (229, 121, 106)
GREEN = (111, 191, 159)
LINE = (42, 47, 57)

MONO = "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf"
MONO_BOLD = "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf"
SERIF_BOLD = "/usr/share/fonts/truetype/freefont/FreeSerifBold.ttf"
SANS = "/usr/share/fonts/truetype/freefont/FreeSans.ttf"

ROLE_COLOUR = {
    "serial-driver": (127, 179, 213),
    "storage-driver": (111, 191, 159),
    "network-stack": (111, 168, 220),
    "dhcp": (217, 160, 102),
    "mount": (217, 138, 122),
    "service": (168, 184, 200),
    "reopen": (138, 143, 152),
}


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def main() -> int:
    image = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(image)

    # badge + wordmark
    draw.text((64, 52), "QNX GLOBAL HACKATHON  ·  DEVELOPER TOOLING & HOST TOOLS", font=font(MONO, 16), fill=AMBER)
    draw.text((58, 82), "ifs", font=font(SERIF_BOLD, 104), fill=INK)
    width = draw.textlength("ifs", font=font(SERIF_BOLD, 104))
    draw.text((58 + width, 82), "doctor", font=font(SERIF_BOLD, 104), fill=AMBER)
    draw.text((66, 206), "static review of QNX 8.0 boot image buildfiles", font=font(SANS, 30), fill=DIM)

    # boot order panel
    build = parser.parse_file(str(ROOT / "examples" / "broken-gateway.build"))
    analysis = boot.analyse(build, image_entries=build.entries)
    steps = [step for step in analysis.steps if step.index >= 0]
    panel = [58, 268, W - 58, 686]
    draw.rounded_rectangle(panel, radius=16, fill=PANEL, outline=LINE, width=1)
    draw.text((86, 288), "BOOT ORDER  ·  what each step provides, what it needs first",
              font=font(MONO, 14), fill=FAINT)

    row_y = 330
    total = max(analysis.total_ms, 1)
    for step in steps:
        colour = ROLE_COLOUR.get(step.role, (168, 184, 200))
        bad = step.program in ("dhcpcd", "mount")
        draw.text((88, row_y - 8), f"{step.program:<14}", font=font(MONO_BOLD, 17), fill=RED if bad else INK)
        bar_x = 330
        bar_w = 470
        draw.rounded_rectangle([bar_x, row_y - 2, bar_x + bar_w, row_y + 10], radius=5, fill=(18, 21, 26))
        start = (step.at_ms - step.estimate_ms) / total
        width_px = max(8, step.estimate_ms / total * bar_w)
        draw.rounded_rectangle([bar_x + start * bar_w, row_y - 2, bar_x + start * bar_w + width_px, row_y + 10],
                               radius=5, fill=colour)
        if bad:
            draw.rounded_rectangle([bar_x + start * bar_w - 1, row_y - 3, bar_x + start * bar_w + width_px + 1, row_y + 11],
                                   radius=5, outline=RED, width=2)
        needs = ("needs " + step.requires[0]) if step.requires else ("provides " + step.provides[0] if step.provides else "")
        draw.text((830, row_y - 8), needs[:30], font=font(MONO, 14), fill=RED if bad else FAINT)
        row_y += 41

    # the two findings the picture is about
    draw.text((86, 636), "E102  dhcpcd runs before the network stack", font=font(MONO, 15), fill=RED)
    draw.text((86, 658), "W103  mount without waitfor /dev/hd0t179  →  + waitfor (safe fix)",
              font=font(MONO, 15), fill=AMBER)

    # footer chips
    chips = ["27 rules", "105 tests", "--diff / --fix", "--html report", "kim006z/qnx-ifsdoctor"]
    x = 58
    for chip in chips:
        w = draw.textlength(chip, font=font(MONO, 16)) + 30
        draw.rounded_rectangle([x, 716, x + w, 758], radius=21, outline=LINE, fill=PANEL)
        draw.text((x + 15, 726), chip, font=font(MONO, 16), fill=INK if "github" in chip else DIM)
        x += w + 10

    # bottom line
    draw.text((66, 786), "27 rules · no QNX runtime · exit codes for CI · a serial console is still the final word",
              font=font(SANS, 19), fill=FAINT)
    draw.text((66, 820), "ifsdoctor — reads the buildfile, orders the boot script, shows the patch.",
              font=font(SANS, 19), fill=DIM)

    image.save(OUT, quality=95)
    print(f"wrote {OUT} ({image.width}x{image.height})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
