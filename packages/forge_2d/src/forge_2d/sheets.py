"""Contact sheets: several pictures side by side, each with its label, to choose between options."""
from __future__ import annotations

import math

from PIL import Image, ImageDraw, ImageFont

INK = {"light": ((244, 245, 247), (24, 26, 32), (214, 217, 223)), "dark": ((24, 25, 29), (236, 237, 240), (58, 61, 69))}


def font(size: int):
    return ImageFont.load_default(size)


def _fit(text: str, f, width: int) -> str:
    if f.getlength(text) <= width:
        return text
    while text and f.getlength(text + "…") > width:
        text = text[:-1]
    return text + "…"


def sheet(tiles: list[tuple[str, Image.Image]], columns: int = 0, cell: int = 512, theme: str = "light", number: bool = False) -> Image.Image:
    """Grid of equal cells; each picture is scaled to fit its cell and never enlarged more than needed."""
    back, ink, line = INK[theme]
    n = len(tiles)
    columns = min(n, columns or math.ceil(math.sqrt(n)) if n > 3 or columns else n)
    rows = math.ceil(n / columns)
    f = font(max(13, round(cell / 24)))
    bar, gap = round(f.size * 1.9), max(6, cell // 48)
    out = Image.new("RGB", (columns * (cell + gap) + gap, rows * (cell + bar + gap) + gap), back)
    draw = ImageDraw.Draw(out)
    for i, (label, img) in enumerate(tiles):
        x, y = gap + i % columns * (cell + gap), gap + i // columns * (cell + bar + gap)
        text = f"{i + 1}. {label}" if number else label
        draw.text((x + 2, y + (bar - f.size) / 2 - 1), _fit(text, f, cell - 4), fill=ink, font=f)
        rgba = img.convert("RGBA")
        k = min(cell / rgba.width, cell / rgba.height)
        exact = k >= 2 and max(rgba.size) <= 256               # pixel art: whole steps, no smoothing
        k = math.floor(k) if exact else k
        size = (max(1, round(rgba.width * k)), max(1, round(rgba.height * k)))
        rgba = rgba.resize(size, Image.Resampling.NEAREST if exact else Image.Resampling.LANCZOS)
        box = (x, y + bar, x + cell, y + bar + cell)
        draw.rectangle((box[0] - 1, box[1] - 1, box[2], box[3]), outline=line)
        out.paste(rgba, (x + (cell - size[0]) // 2, y + bar + (cell - size[1]) // 2), rgba)
    return out
