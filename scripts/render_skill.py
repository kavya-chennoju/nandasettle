"""Render SKILL.md as a tall PNG (dark theme) so ffmpeg can pan through it."""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SKILL = Path("/Users/kavche01/agent-escrow/SKILL.md")
OUT = Path("/tmp/nandasettle_video/skill.png")
FONT_PATH = "/System/Library/Fonts/Menlo.ttc"

WIDTH = 1920
BG = "#0f172a"
FG = "#e2e8f0"
HEADER_FG = "#38bdf8"
CODE_BG = "#1e293b"
FONT_SIZE = 20
LINE_H = 30
PAD_TOP = 140
PAD_LEFT = 80
PAD_RIGHT = 80
HEADER_HEIGHT = 100

font = ImageFont.truetype(FONT_PATH, FONT_SIZE)
header_font = ImageFont.truetype(FONT_PATH, 32)

text = SKILL.read_text().splitlines()
height = PAD_TOP + len(text) * LINE_H + 200

img = Image.new("RGB", (WIDTH, height), BG)
draw = ImageDraw.Draw(img)

# Fixed header banner
draw.rectangle([0, 0, WIDTH, HEADER_HEIGHT], fill="#020617")
draw.text(
    (WIDTH // 2, HEADER_HEIGHT // 2),
    "SKILL.md — the entire spec agents receive at runtime",
    fill=HEADER_FG,
    font=header_font,
    anchor="mm",
)

in_code = False
y = PAD_TOP
for line in text:
    stripped = line.rstrip()
    if stripped.startswith("```"):
        in_code = not in_code
        y += LINE_H
        continue
    color = FG
    if stripped.startswith("#"):
        color = HEADER_FG
    if in_code and stripped:
        draw.rectangle(
            [PAD_LEFT - 12, y - 3, WIDTH - PAD_RIGHT + 12, y + LINE_H - 3],
            fill=CODE_BG,
        )
    draw.text((PAD_LEFT, y), stripped, fill=color, font=font)
    y += LINE_H

OUT.parent.mkdir(parents=True, exist_ok=True)
img.save(OUT)
print(f"wrote {OUT}  {WIDTH}x{height}")
