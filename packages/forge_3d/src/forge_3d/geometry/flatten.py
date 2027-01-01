"""Press a region of a model down to the surface around it: a backpack the generator invented, a stray bump, a logo in relief."""
from __future__ import annotations

import numpy as np
import trimesh
from PIL import Image
from scipy.interpolate import RBFInterpolator
from scipy.spatial import cKDTree

from .pbr import maps_of, with_maps
from .texture import dilate, rasterize_uv


def flatten(mesh: trimesh.Trimesh, center, size, out, inset: float = 0.0) -> tuple[trimesh.Trimesh, np.ndarray, dict]:
    """(model, faces that were pressed down, {depth of the tallest thing, vertices, whether it goes on outside the box}).

    ``center``/``size``: box around what has to go. ``out``: the direction it sticks out to. Inside the box, whatever rises above
    a smooth surface stretched over the surroundings is laid on it; ``inset``: that much deeper. What lies below is not touched."""
    center, size = np.asarray(center, dtype=np.float64), np.asarray(size, dtype=np.float64)
    d = np.asarray(out, dtype=np.float64)
    d /= np.linalg.norm(d)
    a = np.cross(d, [0.0, 1.0, 0.0] if abs(d[1]) < 0.9 else [1.0, 0.0, 0.0])
    a /= np.linalg.norm(a)
    b = np.cross(d, a)
    v = np.asarray(mesh.vertices, dtype=np.float64)
    rel = np.abs(v - center) / (size / 2)
    inside = (rel <= 1).all(axis=1)
    if not inside.any():
        raise ValueError("empty")
    plane, height = v @ np.stack([a, b], 1), v @ d
    near = ~inside & (rel <= 1.35).all(axis=1) & (np.asarray(mesh.vertex_normals) @ d > 0.25)
    base = np.nonzero(near)[0]
    if len(base) < 12:
        raise ValueError("no surroundings")
    if len(base) > 900:
        base = np.random.default_rng(0).permutation(base)[:900]
    span = float(np.ptp(plane[base], axis=0).max())
    for _ in range(3):                                      # straps and edges that also stick out must not lift the surface
        fit = RBFInterpolator(plane[base] / span, height[base], kernel="thin_plate_spline", smoothing=1e-3, degree=1)
        off = height[base] - fit(plane[base] / span)
        keep = off < max(2.5 * float(np.median(np.abs(off))), 0.01 * span)
        if keep.all() or keep.sum() < 12:
            break
        base = base[keep]
    edge = np.nonzero(~inside & (rel <= 1.15).all(axis=1))[0]     # the last centimeter of the thing, just outside the box
    tallest = float((height[inside] - fit(plane[inside] / span)).max())
    if len(edge) and tallest > 0:
        inside[edge[height[edge] - fit(plane[edge] / span) > 0.3 * tallest]] = True
    at = np.nonzero(inside)[0]
    over = height[at] - (fit(plane[at] / span) - inset)
    moved = np.zeros(len(v))
    moved[at] = np.maximum(over, 0)
    limit = 0.002 * float(np.linalg.norm(mesh.extents))
    f = np.asarray(mesh.faces)
    touched = moved[f].max(axis=1) > limit
    # sides and undersides end up inside the sheet that the outer faces make: only the outer ones stay
    hidden = (moved[f].min(axis=1) > limit) & (mesh.face_normals @ d < 0.05)
    rim = touched & ~inside[f].all(axis=1)
    out_there = np.unique(f[rim])
    out_there = out_there[~inside[out_there]]
    goes_on = bool(len(out_there)) and int((height[out_there] - fit(plane[out_there] / span) > 0.3 * moved.max()).sum()) > 3
    keep = ~hidden
    visual = trimesh.visual.TextureVisuals(uv=mesh.visual.uv, material=mesh.visual.material) if mesh.visual.kind == "texture" else None
    new = trimesh.Trimesh(v - moved[:, None] * d, f[keep], visual=visual, process=False)
    if mesh.visual.kind in ("vertex", "face"):
        colors = mesh.visual.face_colors[keep]
        new.visual = trimesh.visual.ColorVisuals(new, face_colors=colors)
    new.remove_unreferenced_vertices()
    return new, touched[keep], {"depth": float(moved.max()), "vertices": int((moved > limit).sum()), "goes_on": goes_on}


def repaint(mesh: trimesh.Trimesh, faces: np.ndarray, color: tuple[int, int, int] | None = None) -> trimesh.Trimesh:
    """Paint the faces that were pressed down in ``color`` (default: the most common one right around them), without relief from the
    old normal map."""
    maps = maps_of(mesh)
    if maps is None or getattr(mesh.visual, "uv", None) is None or not faces.any() or faces.all():
        return mesh
    c = mesh.triangles_center
    lo, hi = mesh.triangles[faces].min((0, 1)), mesh.triangles[faces].max((0, 1))
    room = 0.12 * float((hi - lo).max())
    facing = mesh.face_normals @ _mean(mesh.face_normals[faces] * mesh.area_faces[faces, None]) > 0.3
    around = ~faces & facing & ((c >= lo - room) & (c <= hi + room)).all(axis=1)
    if not around.any():
        around = ~faces
    done: dict = {}

    def patch(img: Image.Image, fill=None) -> Image.Image:
        if img.size not in done:
            done[img.size] = rasterize_uv(mesh, img.size)
        tri = done[img.size].tri
        px = np.array(img)
        old = (tri >= 0) & faces[tri]
        if fill is None:
            fill = _common(px[(tri >= 0) & around[tri]])
        px[old] = fill
        return Image.fromarray(dilate(px, tri >= 0), img.mode)

    maps.base = patch(maps.base.convert("RGBA"), (*color, 255) if color else None)
    maps.metallic = maps.metallic and patch(maps.metallic.convert("L"))
    maps.roughness = maps.roughness and patch(maps.roughness.convert("L"))
    maps.normal = maps.normal and patch(maps.normal.convert("RGB"), (128, 128, 255))
    return with_maps(mesh, maps)


def _mean(vectors: np.ndarray) -> np.ndarray:
    v = vectors.sum(0)
    return v / max(np.linalg.norm(v), 1e-12)


def _common(values: np.ndarray) -> np.ndarray:
    """The value most samples are close to."""
    x = values.reshape(len(values), -1).astype(np.float64)
    if not len(x):
        return np.full(values.shape[1:], 128)
    if len(x) > 4000:
        x = x[np.random.default_rng(0).permutation(len(x))[:4000]]
    near = cKDTree(x).query_ball_point(x, 30, return_length=True)
    best = np.median(x[np.linalg.norm(x - x[int(np.argmax(near))], axis=1) <= 30], axis=0)
    return best.reshape(values.shape[1:])
