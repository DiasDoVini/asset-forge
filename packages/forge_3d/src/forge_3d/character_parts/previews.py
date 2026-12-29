"""Pictures of a character: Blender studio renders, put into sheets."""
from __future__ import annotations

import tempfile
from pathlib import Path

from forge_core import Context
from PIL import Image, ImageDraw

from .. import blender


def render_shots(ctx: Context, model: Path, shots: list[dict], samples: int = 24) -> list[Image.Image] | None:
    """One picture per shot (see blender_scripts/render.py); None, with a note in the log, without Blender."""
    if not blender.available():
        ctx.log("Blender not found: no studio previews (install Blender 4.2 or newer to get them)")
        return None
    with tempfile.TemporaryDirectory() as tmp:
        jobs = [{**s, "output": str(Path(tmp) / f"{i}.png")} for i, s in enumerate(shots)]
        # on the CPU: the GPU may be busy generating, and these are small
        try:
            blender.run("render", {"input": str(model), "shots": jobs, "samples": samples, "gpu": False}, on_log=None, cancel=ctx._cancel)
        except blender.BlenderError as e:
            ctx.check_cancelled()
            ctx.log(f"previews failed: {e}")
            return None
        return [Image.open(j["output"]).convert("RGB") for j in jobs]


def strip(images: list[Image.Image], columns: int | None = None, labels: list[str] | None = None) -> Image.Image:
    columns = columns or len(images)
    h = max(i.height for i in images)
    rows = [images[i:i + columns] for i in range(0, len(images), columns)]
    out = Image.new("RGB", (max(sum(i.width for i in r) for r in rows), h * len(rows)), (232, 233, 236))
    draw = ImageDraw.Draw(out)
    n = 0
    for y, row in enumerate(rows):
        x = 0
        for im in row:
            out.paste(im, (x, y * h))
            if labels:
                draw.text((x + 10, y * h + 8), labels[n], fill=(40, 42, 48))
            x += im.width
            n += 1
    return out
