#!/usr/bin/env python3
"""Draw the catalog icon as a 64 px PNG: image tiles, half of them as vectors.

The left half is a grid of land-coloured tiles (the mosaics); the right half
is the same grid as dots (one embedding per chip). No third-party logo is
used. stac-js rejects SVG icons, hence PNG.

    python3 tools/icon.py
"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "catalog" / "_assets" / "icon.png"
S = 256  # drawn at 4x, saved at 64 px


def main() -> None:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=48, fill="#16313f")
    land = ["#5a7d3a", "#8a9a5b", "#b59b6b", "#3f6b4a"]
    step, pad, gap = 50, 28, 6
    for r in range(4):
        for c in range(4):
            x, y = pad + c * step, pad + r * step
            if c < 2:
                d.rectangle([x, y, x + step - gap, y + step - gap], fill=land[(r * 3 + c) % 4])
            else:
                cx, cy = x + (step - gap) / 2, y + (step - gap) / 2
                d.ellipse([cx - 11, cy - 11, cx + 11, cy + 11], fill="#f2c14e")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.resize((64, 64), Image.LANCZOS).save(OUT)
    print(OUT)


if __name__ == "__main__":
    main()
