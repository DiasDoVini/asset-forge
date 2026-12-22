"""Terrain mesh (glTF binary): a height grid with UVs and the baked albedo (materials, no lighting) as its texture.

glTF frame (Y up, right-handed): X = map x, Y = height, Z = map y, in meters, origin at the map's top-left corner.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from .build import Built
from .geometry import resample


def terrain_arrays(b: Built, max_side: int = 257) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(vertices N×3, faces M×3, uv N×2) of the height grid, decimated to at most max_side samples per side."""
    rows, cols = b.grid.shape
    k = max(1, int(np.ceil((max(rows, cols) - 1) / (max_side - 1))))
    r2, c2 = (rows - 1) // k + 1, (cols - 1) // k + 1
    hm = resample(b.height_m, r2, c2)
    W, H = b.doc.size
    xs = np.linspace(0, W, c2, dtype=np.float32)
    zs = np.linspace(0, H, r2, dtype=np.float32)
    X, Z = np.meshgrid(xs, zs)
    verts = np.stack([X.ravel(), hm.ravel(), Z.ravel()], 1)
    uv = np.stack([X.ravel() / W, 1 - Z.ravel() / H], 1).astype(np.float32)
    idx = np.arange(r2 * c2).reshape(r2, c2)
    a, bb, c, d = idx[:-1, :-1], idx[:-1, 1:], idx[1:, :-1], idx[1:, 1:]
    # counter-clockwise seen from +Y (up)
    faces = np.concatenate([np.stack([a, c, bb], -1).reshape(-1, 3), np.stack([bb, c, d], -1).reshape(-1, 3)])
    return verts, faces, uv


def albedo(b: Built, size: int = 2048) -> Image.Image:
    from .render import terrain_image

    W, H = b.doc.size
    s = size / max(W, H)
    arr = terrain_image(b, max(8, round(W * s)), max(8, round(H * s)), lighting=False)
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def write_glb(b: Built, path: Path, texture: Image.Image | None = None, max_side: int = 257) -> Path:
    import trimesh
    from trimesh.visual.material import PBRMaterial

    v, f, uv = terrain_arrays(b, max_side)
    tex = texture or albedo(b, 2048)
    mat = PBRMaterial(name="terrain", baseColorTexture=tex, metallicFactor=0.0, roughnessFactor=0.9)
    mesh = trimesh.Trimesh(vertices=v, faces=f, visual=trimesh.visual.TextureVisuals(uv=uv, material=mat),
                           process=False)
    scene = trimesh.Scene()
    scene.add_geometry(mesh, node_name="Terrain", geom_name="Terrain")
    path = Path(path)
    path.write_bytes(scene.export(file_type="glb"))
    return path
