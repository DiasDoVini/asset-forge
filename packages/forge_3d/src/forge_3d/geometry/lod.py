"""Levels of detail: a decimated copy of a model with its look re-baked into a small texture.

Generated meshes have hundreds of UV charts, so decimating them with their UVs either opens the seams or stops early.
Here the geometry is welded and decimated without UVs, unwrapped again, and base color, metallic and roughness are
copied from the nearest point of the original surface.

Run as a module, it works in its own process: a crash in the native mesh code cannot take the caller down.
  python -m forge_3d.geometry.lod source.glb out_lod1.glb:2400:512 out_lod2.glb:500:256
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image
from scipy.spatial import cKDTree

from .bridge import weld
from .io import load_mesh, save_mesh
from .pbr import DEFAULT_METALLIC, DEFAULT_ROUGHNESS, PBRMaps, maps_of, with_maps
from .simplify import simplify
from .texture import DEFAULT_GRAY, dilate, rasterize_uv, texel_points, unwrap

SAMPLES = 400_000


class SurfaceLook:
    """Points spread over a mesh surface with its color, metallic and roughness."""

    def __init__(self, mesh: trimesh.Trimesh, samples: int = SAMPLES):
        pts, face = trimesh.sample.sample_surface(mesh, samples, seed=0)
        bary = trimesh.triangles.points_to_barycentric(mesh.triangles[face], pts)
        corners = mesh.faces[face]
        maps = maps_of(mesh)
        self.rgba = np.tile(np.asarray(DEFAULT_GRAY, dtype=np.uint8), (len(pts), 1))
        self.mr: np.ndarray | None = None
        if maps is not None:
            uv = np.einsum("nk,nkd->nd", bary, np.asarray(mesh.visual.uv)[corners])
            self.rgba = trimesh.visual.color.uv_to_color(uv, maps.base)
            m = maps.metallic or Image.new("L", (1, 1), round(DEFAULT_METALLIC * 255))
            r = maps.roughness or Image.new("L", (1, 1), round(DEFAULT_ROUGHNESS * 255))
            self.mr = np.stack([trimesh.visual.color.uv_to_color(uv, i.convert("RGBA"))[:, 0] for i in (m, r)], 1)
        elif mesh.visual.kind == "vertex":
            vc = np.asarray(mesh.visual.vertex_colors, dtype=np.float64)
            self.rgba = np.clip(np.einsum("nk,nkc->nc", bary, vc[corners]), 0, 255).astype(np.uint8)
        elif mesh.visual.kind == "face":
            self.rgba = np.asarray(mesh.visual.face_colors)[face]
        self.normals = mesh.face_normals[face]
        self.points = pts
        self.tree = cKDTree(pts)

    def at(self, pts: np.ndarray, normals: np.ndarray, k: int = 8) -> tuple[np.ndarray, np.ndarray | None]:
        """Average look of the closest samples that face the same way (thin walls keep their own side)."""
        dist, idx = self.tree.query(pts, k=k, workers=-1)
        facing = np.einsum("nkd,nd->nk", self.normals[idx], normals) > 0.0
        facing[~facing.any(1)] = True
        w = facing / np.maximum(dist, 1e-6)
        w /= w.sum(1, keepdims=True)
        rgba = np.einsum("nk,nkc->nc", w, self.rgba[idx].astype(np.float64))
        mr = None if self.mr is None else np.einsum("nk,nkc->nc", w, self.mr[idx].astype(np.float64))
        return rgba, mr


def make_lod(mesh: trimesh.Trimesh, faces: int, texture: int, look: SurfaceLook | None = None) -> trimesh.Trimesh:
    """``mesh`` reduced to about ``faces`` triangles, with a ``texture`` px atlas."""
    look = look or SurfaceLook(mesh)
    pos, tri, _ = weld(mesh)
    low = simplify(trimesh.Trimesh(pos, tri, process=False), target_faces=faces, preserve_uv=False,
                   preserve_boundary=False, planar=False, quality=0.3)
    low.update_faces(low.nondegenerate_faces())
    low.remove_unreferenced_vertices()
    if not len(low.faces):
        raise ValueError("nothing left after the reduction")
    un = unwrap(low, texture, padding=2)
    texels = rasterize_uv(un.mesh, un.size)
    rows, cols, pts, normals = texel_points(un.mesh, texels)
    w, h = un.size
    rgba, mr = look.at(pts, normals)
    base = np.zeros((h, w, 4), dtype=np.uint8)
    base[rows, cols] = np.clip(rgba, 0, 255).astype(np.uint8)
    base[..., 3] = 255
    maps = PBRMaps(Image.fromarray(dilate(base, texels.mask), "RGBA").convert("RGB"), None, None, None)
    if mr is not None:
        out = np.zeros((h, w, 2), dtype=np.uint8)
        out[rows, cols] = np.clip(mr, 0, 255).astype(np.uint8)
        out = dilate(out, texels.mask)
        maps.metallic, maps.roughness = Image.fromarray(out[..., 0], "L"), Image.fromarray(out[..., 1], "L")
    return with_maps(un.mesh, maps, name="lod")


def main(argv: list[str]) -> int:
    src, *targets = argv
    mesh = load_mesh(src)
    look = SurfaceLook(mesh)
    for t in targets:
        path, faces, texture = t.rsplit(":", 2)
        out = Path(path)
        tmp = out.with_name(f"{out.stem}.{os.getpid()}.tmp.glb")
        save_mesh(make_lod(mesh, int(faces), int(texture), look), tmp)
        os.replace(tmp, out)  # readers never see a half-written file
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
