"""HD terrain surface: splat maps (per-material weights, 4 materials per RGBA image) and per-material seamless
albedo + normal maps, for the 3D view and the engine exports. Each material keeps its own texture at full
resolution and repeats every `tiling` meters, instead of being baked once into a single map-wide albedo.

A material texture comes from, in order: its `texture` (an image asset or `file:` in the map folder; when the image
sits next to a `normal.png`, as the output of 2d.material does, that normal map is used) or its procedural preset.
Normal maps are written in the OpenGL convention (+Y up: Godot, three.js); `directx=True` flips green (Unreal).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image

from .doc import MapDoc, Material
from .materials import procedural_texture

PROCEDURAL_SIZE = 1024
MAX_SIZE = 2048
SPLAT_MAX = 2048


def splat_images(w: np.ndarray, max_side: int = SPLAT_MAX) -> list[Image.Image]:
    """(materials, rows, cols) weights → RGBA images, 4 materials each (materials order). Every pixel sums to 255
    over all images (the rounding remainder goes to the largest weight)."""
    n, rows, cols = w.shape
    if n == 0:
        return []
    w = w.astype(np.float32)
    if max(rows, cols) > max_side:
        k = max_side / max(rows, cols)
        size = (max(1, round(cols * k)), max(1, round(rows * k)))
        w = np.stack([np.asarray(Image.fromarray(c).resize(size, Image.BILINEAR)) for c in w])
    w = np.clip(w, 0, None)
    w = w / np.maximum(w.sum(0, keepdims=True), 1e-6)
    q = np.floor(w * 255).astype(np.int32)
    rest = 255 - q.sum(0)
    top = np.argmax(w, 0)
    np.put_along_axis(q, top[None], np.take_along_axis(q, top[None], 0) + rest[None], 0)
    out = []
    for i in range(-(-n // 4)):
        page = np.zeros((4, *q.shape[1:]), np.uint8)
        part = q[i * 4:(i + 1) * 4]
        page[:len(part)] = part.astype(np.uint8)
        out.append(Image.fromarray(np.ascontiguousarray(np.moveaxis(page, 0, -1)), "RGBA"))
    return out


def splat_slot(index: int) -> tuple[int, int]:
    """(image index, channel 0..3) of the material at `index`."""
    return index // 4, index % 4


def normal_from_albedo(img: Image.Image, strength: float = 3.0, blur: float = 1.0, directx: bool = False) -> Image.Image:
    """Tangent-space normal map from the luminance, with wrap-around differences (tileable in, tileable out)."""
    from scipy import ndimage

    a = np.asarray(img.convert("L"), np.float32) / 255.0
    if blur > 0:
        a = ndimage.gaussian_filter(a, blur, mode="wrap")
    k = strength * a.shape[1] / 1024.0          # same look at any resolution
    dx = (np.roll(a, -1, 1) - np.roll(a, 1, 1)) * 0.5 * k
    dy = (np.roll(a, -1, 0) - np.roll(a, 1, 0)) * 0.5 * k
    nx, ny, nz = -dx, dy, np.ones_like(a)       # image rows go down; OpenGL green points up
    if directx:
        ny = -ny
    ln = np.sqrt(nx * nx + ny * ny + nz * nz)
    n = np.stack([nx / ln, ny / ln, nz / ln], -1)
    return Image.fromarray(np.clip((n * 0.5 + 0.5) * 255 + 0.5, 0, 255).astype(np.uint8), "RGB")


def flip_green(img: Image.Image) -> Image.Image:
    a = np.asarray(img.convert("RGB")).copy()
    a[..., 1] = 255 - a[..., 1]
    return Image.fromarray(a, "RGB")


@dataclass
class MaterialMaps:
    material: Material
    albedo: Image.Image
    normal: Image.Image
    source: str            # "asset" | "file" | "procedural"


def _fit(img: Image.Image, max_side: int) -> Image.Image:
    if max(img.size) <= max_side:
        return img
    k = max_side / max(img.size)
    return img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS)


def material_maps(m: Material, resolve: Callable[[str], Path | None] | None = None, *, max_side: int = MAX_SIZE,
                  procedural_size: int = PROCEDURAL_SIZE, seed: int = 0, directx: bool = False) -> MaterialMaps:
    path = resolve(m.texture) if (m.texture and resolve) else None
    if path is not None and path.exists():
        try:
            albedo = _fit(Image.open(path).convert("RGB"), max_side)
            normal = None
            side = path.with_name("normal.png")
            if side.exists() and side != path:
                normal = Image.open(side).convert("RGB").resize(albedo.size, Image.LANCZOS)
                if directx:          # 2d.material writes OpenGL by default
                    normal = flip_green(normal)
            if normal is None:
                normal = normal_from_albedo(albedo, directx=directx)
            return MaterialMaps(m, albedo, normal, "file" if m.texture.startswith("file:") else "asset")
        except OSError:
            pass
    albedo = procedural_texture(m, min(procedural_size, max_side), seed)
    return MaterialMaps(m, albedo, normal_from_albedo(albedo, 2.0, directx=directx), "procedural")


def describe(doc: MapDoc, sizes: dict[str, tuple[int, int]] | None = None, sources: dict[str, str] | None = None,
             prefix: str = "materials/") -> list[dict]:
    from .engines.common import safe_name

    out = []
    for i, m in enumerate(doc.materials):
        base = safe_name(m.id)
        img, ch = splat_slot(i)
        d = {"id": m.id, "name": m.name or m.id, "tiling": m.tiling, "roughness": m.roughness,
             "albedo": f"{prefix}{base}.png", "normal": f"{prefix}{base}_n.png", "splat": [img, ch]}
        if sizes and m.id in sizes:
            d["size"] = list(sizes[m.id])
        if sources and m.id in sources:
            d["source"] = sources[m.id]
        out.append(d)
    return out


def write(doc: MapDoc, w: np.ndarray, out: Path, resolve: Callable[[str], Path | None] | None = None,
          *, max_side: int = MAX_SIZE) -> dict:
    """Writes splat_<i>.png and materials/<id>.png + <id>_n.png under `out`; returns the `surface` description
    (paths relative to `out`)."""
    from .engines.common import safe_name

    names = []
    for i, im in enumerate(splat_images(w)):
        im.save(out / f"splat_{i}.png")
        names.append(f"splat_{i}.png")
    mdir = out / "materials"
    mdir.mkdir(exist_ok=True)
    sizes, sources = {}, {}
    for m in doc.materials:
        mm = material_maps(m, resolve, max_side=max_side, seed=doc.seed)
        base = safe_name(m.id)
        mm.albedo.save(mdir / f"{base}.png")
        mm.normal.save(mdir / f"{base}_n.png")
        sizes[m.id], sources[m.id] = mm.albedo.size, mm.source
    return {"splat": names, "materials": describe(doc, sizes, sources)}
