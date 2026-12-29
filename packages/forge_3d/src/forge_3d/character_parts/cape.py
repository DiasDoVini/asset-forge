"""Capes, made to measure: a sheet pinned across the shoulders that falls over this body (cloth simulation in Blender,
a plain drape without it). Generated capes come out as thick, frozen slabs; this one is thin, clean and has regular
columns for its bones."""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Callable

import numpy as np
import trimesh
from PIL import Image
from scipy.ndimage import gaussian_filter1d

from .. import blender
from ..geometry.pbr import PBRMaps, with_maps

COLS, ROWS = 33, 41


def _rgb(color: str) -> tuple[int, int, int]:
    c = color.strip().lstrip("#")
    if len(c) != 6:
        raise ValueError(f"color must be #rrggbb: {color}")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _collider(body: trimesh.Trimesh, joints: dict[str, np.ndarray]) -> trimesh.Trimesh:
    """Smooth stand-in for the body (hulls of the trunk and of the legs): plates and buckles would snag the cloth."""
    v = np.asarray(body.vertices)
    H = float(body.extents[1])
    wide = abs(joints["upperarm_l"][0] - joints["upperarm_r"][0]) / 2
    cx = joints["pelvis"][0]
    near = np.abs(v[:, 0] - cx) < wide * 1.02
    hips, knees = joints["pelvis"][1], joints["calf_l"][1]
    parts = [v[near & (v[:, 1] < joints["upperarm_l"][1] + 0.01 * H) & (v[:, 1] > hips - 0.12 * H)],
             v[near & (v[:, 1] < hips) & (v[:, 1] > knees - 0.06 * H)]]
    hulls = [trimesh.convex.convex_hull(p) for p in parts if len(p) > 20]
    out = trimesh.util.concatenate(hulls)
    return trimesh.Trimesh(*trimesh.remesh.subdivide_to_size(out.vertices, out.faces, 0.05 * H), process=False)


def _back(body: trimesh.Trimesh, x: np.ndarray, y: float, band: float) -> np.ndarray:
    """z of the back of the body at height y for each x."""
    v = np.asarray(body.vertices)
    near = v[np.abs(v[:, 1] - y) < band]
    if not len(near):
        return np.full(len(x), np.nan)
    return np.array([near[np.abs(near[:, 0] - a) < band * 1.5, 2].min(initial=np.inf) for a in x])


def make(body: trimesh.Trimesh, joints: dict[str, np.ndarray], *, length: float = 0.9, flare: float = 1.5,
         color: str = "#8a1f2b", trim: str | None = "#c9a24b", lining: str | None = None, seed: int = 0,
         on_log: Callable[[str], None] | None = None) -> trimesh.Trimesh:
    """``length``: share of the shoulder-to-floor distance. ``flare``: hem width relative to the shoulders."""
    H = float(body.extents[1])
    sl, sr, neck = joints["upperarm_l"], joints["upperarm_r"], joints["neck_01"]
    half = 0.9 * abs(sl[0] - sr[0]) / 2
    cx, y0 = float((sl[0] + sr[0]) / 2), float(neck[1])
    u = np.linspace(-1, 1, COLS)
    x = cx + u * half
    v = np.asarray(body.vertices)
    # top edge: over the shoulders, just above the clothes, a little behind the neck
    zc = float((sl[2] + sr[2]) / 2) - 0.012 * H
    top_y = np.array([v[(np.abs(v[:, 0] - a) < 0.02 * H) & (np.abs(v[:, 2] - zc) < 0.035 * H) & (v[:, 1] < y0 + 0.02 * H)
                        & (v[:, 1] > sl[1] - 0.06 * H), 1].max(initial=-np.inf) for a in x])
    top_y = np.where(np.isfinite(top_y), top_y, sl[1])
    top_y = gaussian_filter1d(np.minimum(top_y, y0 + 0.01 * H), 1.5) + 0.010 * H
    back = _back(body, x, float(sl[1]) - 0.03 * H, 0.02 * H)
    back = np.where(np.isfinite(back), back, zc - 0.06 * H)
    top_z = np.minimum(gaussian_filter1d(np.minimum(back, zc), 2.0), zc) * (1 - 0.55 * u**2) + 0.55 * u**2 * zc - 0.006 * H
    drop = length * (float(top_y.mean()) - float(body.bounds[0][1]))
    rng = np.random.default_rng(seed)
    phase = rng.uniform(0, 2 * np.pi)
    s = np.linspace(0, 1, ROWS)
    # the lowest the back reaches out behind at every height: the drape starts clear of it
    def behind(y: float) -> float:
        z = _back(body, x[6:-6], y, 0.02 * H)
        return float(z.min()) if len(z) and np.isfinite(z.min()) else np.nan

    reach = np.array([behind(float(top_y.mean()) - t * drop) if t < 0.98 else np.nan for t in s])
    reach = np.where(np.isfinite(reach), reach, np.nanmedian(reach[np.isfinite(reach)]))
    reach = np.minimum.accumulate(reach) - 0.02 * H
    grid = np.empty((ROWS, COLS, 3))
    for r, t in enumerate(s):
        w = 1 + (flare - 1) * t
        fold = 0.02 * H * np.sin(np.pi * 4.5 * u + phase) * min(1.0, 2.2 * t)
        ease = min(1.0, t / 0.12)
        grid[r, :, 0] = cx + u * half * w
        grid[r, :, 1] = top_y - t * drop
        grid[r, :, 2] = top_z * (1 - ease) + ease * np.minimum(top_z, reach[r] - 0.05 * H * t) + fold
    solid = _collider(body, joints)
    hv = np.asarray(solid.vertices)
    for r in range(1, ROWS):                          # start outside the collider, or the cloth is pushed through it
        near = hv[np.abs(hv[:, 1] - grid[r, :, 1].mean()) < 0.05 * H]
        if len(near):
            grid[r, :, 2] = np.minimum(grid[r, :, 2], near[:, 2].min() - (0.012 + 0.02 * r / ROWS) * H * min(1.0, r / 5))
    pinned = np.zeros((ROWS, COLS), bool)
    pinned[0] = True
    if blender.available():
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "in.npz", Path(tmp) / "out.npz"
            np.savez(src, vertices=grid.reshape(-1, 3), rows=ROWS, cols=COLS, pinned=pinned.ravel(),
                     body_vertices=hv, body_faces=np.asarray(solid.faces))
            blender.run("drape", {"input": str(src), "output": str(out), "distance": 0.006 * H}, on_log=on_log)
            with np.load(out) as data:
                settled = data["vertices"].reshape(ROWS, COLS, 3)
        if np.linalg.norm(settled - grid, axis=2).max() < 0.6 * H:
            grid = settled
        elif on_log:
            on_log("the simulated cape flew away: keeping the plain drape")
    elif on_log:
        on_log("Blender not found: the cape is a plain drape instead of a simulated one")
    return _sheet(grid, 0.004 * H, color, trim, lining or color)


def _sheet(grid: np.ndarray, thickness: float, color: str, trim: str | None, lining: str) -> trimesh.Trimesh:
    """Two-sided cloth of some thickness from a grid of points, with its texture (outside and lining side by side)."""
    R, C = grid.shape[:2]
    n = np.cross(np.gradient(grid, axis=1), np.gradient(grid, axis=0))
    n /= np.maximum(np.linalg.norm(n, axis=2, keepdims=True), 1e-9)
    if n[..., 2].mean() > 0:
        n = -n                                        # outside faces away from the back
    outer, inner = grid + n * thickness / 2, grid - n * thickness / 2
    i = np.arange((R - 1) * C).reshape(R - 1, C)[:, :-1].ravel()
    tri = np.concatenate([np.column_stack([i, i + C, i + 1]), np.column_stack([i + 1, i + C, i + C + 1])])
    probe = outer.reshape(-1, 3)[tri]
    if (np.cross(probe[:, 1] - probe[:, 0], probe[:, 2] - probe[:, 0]) * n.reshape(-1, 3)[tri[:, 0]]).sum() < 0:
        tri = tri[:, ::-1]
    uu, vv = np.meshgrid(np.linspace(0, 1, C), np.linspace(1, 0, R))
    uv_o = np.column_stack([0.01 + uu.ravel() * 0.48, 0.01 + vv.ravel() * 0.98])
    uv_i = uv_o + [0.5, 0]
    idx = np.arange(R * C).reshape(R, C)
    loop = np.concatenate([idx[0], idx[1:, -1], idx[-1, -2::-1], idx[-2:0:-1, 0]])
    nxt = np.roll(loop, -1)
    N = R * C
    rim = np.concatenate([np.column_stack([loop, nxt, loop + N]), np.column_stack([nxt, nxt + N, loop + N])])
    verts = np.vstack([outer.reshape(-1, 3), inner.reshape(-1, 3)])
    a = verts[rim]
    outward = a.mean(1) - grid.reshape(-1, 3).mean(0)
    if (np.cross(a[:, 1] - a[:, 0], a[:, 2] - a[:, 0]) * outward).sum() < 0:
        rim = rim[:, ::-1]
    # the rim keeps the trim's color: its own vertices on the outside border
    M = 2 * N
    ring_v = np.vstack([verts, verts[rim.ravel()]])
    ring_uv = np.vstack([uv_o, uv_i, uv_o[rim.ravel() % N]])
    faces = np.vstack([tri, tri[:, ::-1] + N, np.arange(M, M + rim.size).reshape(-1, 3)])
    size = 1024
    img = np.empty((size, size, 3), np.float32)
    img[:, : size // 2], img[:, size // 2:] = _rgb(color), _rgb(lining)
    weave = np.random.default_rng(1).normal(0, 1, (size, size))
    weave = gaussian_filter1d(gaussian_filter1d(weave, 6, axis=0), 0.7, axis=1)
    img *= 1 + 0.05 * (weave / max(weave.std(), 1e-6))[..., None].clip(-2, 2)
    metal = np.zeros((size, size), np.uint8)
    rough = np.full((size, size), 205, np.uint8)
    if trim:
        yy, xx = np.mgrid[0:size, 0:size]
        half = size // 2
        lx = xx % half
        band = (lx < 0.045 * half + 0.01 * size) | (lx > half * 0.955 - 0.01 * size) | (yy > size * 0.972)
        img[band] = _rgb(trim)
        metal[band], rough[band] = 90, 110
    mesh = trimesh.Trimesh(ring_v, faces, process=False)
    mesh.visual = trimesh.visual.TextureVisuals(uv=ring_uv, material=trimesh.visual.material.PBRMaterial())
    maps = PBRMaps(Image.fromarray(img.clip(0, 255).astype(np.uint8)), Image.fromarray(metal), Image.fromarray(rough), None)
    out = with_maps(mesh, maps, name="cape")
    out.metadata["grid"] = [R, C]
    return out
