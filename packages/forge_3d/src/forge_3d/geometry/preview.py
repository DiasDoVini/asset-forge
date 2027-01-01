"""The picture kept with every 3D asset: front, left side, top and an angle, all at one scale, with the axes drawn from the
origin, so where a model points and where its pivot is can be seen without opening it."""
from __future__ import annotations

import numpy as np
import trimesh
from PIL import Image, ImageDraw

from .render import _camera, _preview_mesh, contact_sheet, render_view

AXES = (("X", (214, 58, 58), (1, 0, 0)), ("Y", (58, 158, 66), (0, 1, 0)), ("Z", (52, 100, 222), (0, 0, 1)))
VIEWS = (("front", 0.0, 0.0), ("left side", 90.0, 0.0), ("top", 0.0, 89.9), ("angle", 35.0, 22.0))


def with_axes(img: Image.Image, mesh: trimesh.Trimesh, yaw: float, pitch: float) -> Image.Image:
    size = img.width
    view = _camera(mesh, yaw, pitch, size)
    length = 0.3 * float(mesh.extents.max())
    tips = np.array([[0, 0, 0], *[np.array(d) * length for _, _, d in AXES]], dtype=np.float64)
    xy, depth = view.project(tips)
    draw = ImageDraw.Draw(img)
    ox, oy = xy[0]
    if not (-size < ox < 2 * size and -size < oy < 2 * size):
        draw.text((8, size - 18), "origin is outside the picture", fill=(190, 40, 40))
        return img
    for i in np.argsort(-depth[1:]):
        name, color, _ = AXES[i]
        x, y = xy[i + 1]
        if np.hypot(x - ox, y - oy) < 6:          # seen from its end
            continue
        draw.line([(ox, oy), (x, y)], fill=(255, 255, 255), width=5)
        draw.line([(ox, oy), (x, y)], fill=color, width=3)
        k = 1 + 12 / max(np.hypot(x - ox, y - oy), 1)
        draw.text((ox + (x - ox) * k - 3, oy + (y - oy) * k - 6), name, fill=color, stroke_width=2, stroke_fill=(255, 255, 255))
    draw.ellipse([ox - 4, oy - 4, ox + 4, oy + 4], fill=(20, 20, 24), outline=(255, 255, 255))
    return img


def preview_sheet(mesh: trimesh.Trimesh, size: int = 384, unit: str = "m") -> Image.Image:
    low = _preview_mesh(mesh, 60_000)
    w, h, d = (float(x) for x in mesh.extents)
    tiles = []
    for label, yaw, pitch in VIEWS:
        if label == "angle":
            label += f"   {w:.3g} x {h:.3g} x {d:.3g} {unit} (X, Y up, Z front)"
        tiles.append((label, with_axes(render_view(low, yaw, pitch, size), low, yaw, pitch)))
    return contact_sheet(tiles, columns=2)
