"""Meshes of a shaped map (see outline.py): the walls and the bottom, the sea and the rivers cut at the edge. The 3D view
and the engine packages use the same ones:

- `mesh.terrain_arrays`    the ground, cut along the outline (terrain.glb)
- `body_volume`            walls and bottom: part of `Built.volume_meshes`, so of volumes.glb
- `sea_body`, `trim_water` the sea, rivers and lakes: part of `Built.water_bodies`, so of water.glb
- `cells_outside`, `engine_meshes`   for engines whose terrain is a square grid: the cells to leave out, and the thin
                           strip of ground between them and the outline, with the walls and bottom that meet it
"""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np

from . import earth_cut
from .doc import MapDoc
from .geometry import resample
from .noise import fbm
from .outline import (Cut, body_of, border, compact, cut, distance, flat_faces, grid_faces, sampled, shaped, thickness_of)
from .volumes import Part, Volume, _normals, _rock_id
from .water import FALL_ID, WATER_ID, Body as WaterBody, looks

SEA_ID, BODY_ID = "_sea", "_body"
SEA_OPACITY = 0.82


def _chains(edges: np.ndarray) -> list[list[int]]:
    """Directed sides joined into lines of vertices."""
    nxt: dict[int, list[int]] = {}
    into: set[int] = set()
    for p, q in edges.tolist():
        nxt.setdefault(p, []).append(q)
        into.add(q)
    out = []
    starts = [p for p in nxt if p not in into]          # open lines first, from their start
    while nxt:
        start = starts.pop() if starts else next(iter(nxt))
        line = [start]
        while (to := nxt.get(line[-1])):
            q = to.pop()
            if not to:
                del nxt[line[-1]]
            line.append(q)
            if q == start:
                break
        out.append(line)
    return out


def _wall(xz: np.ndarray, top: np.ndarray, low: np.ndarray, edges: np.ndarray, material: str | None, role: str,
          tiling: float) -> Part | None:
    """A wall under the border of a surface. Texture: meters along the edge, and height, so layers of earth stay level."""
    v, nrm, uv, f = [], [], [], []
    at = 0
    for line in _chains(edges):
        p = xz[line]
        step = np.diff(p, axis=0)
        ln = np.hypot(*step.T)
        ok = np.r_[True, ln > 1e-6]                     # sides of no length have no direction
        if ok.sum() < 2:
            continue
        idx = np.asarray(line)[ok]
        p = xz[idx]
        step = np.diff(p, axis=0)
        ln = np.hypot(*step.T)
        run = np.r_[0, np.cumsum(ln)]
        out = np.stack([-step[:, 1], step[:, 0]], 1) / ln[:, None]      # away from the ground
        closed = line[0] == line[-1]
        before = np.vstack([out[-1:] if closed else out[:1], out[:-1]])
        after = np.vstack([out[1:], out[:1] if closed else out[-1:]])

        def corner(a: np.ndarray, b: np.ndarray) -> np.ndarray:
            """Smooth along a curve, sharp where it turns more than 30 degrees."""
            m = a + b
            soft = (a * b).sum(1) > 0.866
            return np.where(soft[:, None], m / np.maximum(np.hypot(*m.T), 1e-9)[:, None], a)

        for i, n2, s in ((idx[:-1], corner(out, before), run[:-1]), (idx[1:], corner(out, after), run[1:])):
            for h in (top, low):
                v.append(np.stack([xz[i, 0], h[i], xz[i, 1]], 1))
                nrm.append(np.stack([n2[:, 0], np.zeros(len(n2)), n2[:, 1]], 1))
                uv.append(np.stack([s, h[i]], 1) / tiling)
        m = len(idx) - 1
        o = at + np.arange(m)
        a, b, c, d = o, o + m, o + 2 * m, o + 3 * m         # start top, start low, end top, end low
        f += [np.stack([a, b, c], 1), np.stack([c, b, d], 1)]
        at += 4 * m
    if not v:
        return None
    vs, ns, fs = np.concatenate(v), np.concatenate(nrm), np.concatenate(f)
    turn = np.cross(vs[fs[:, 1]] - vs[fs[:, 0]], vs[fs[:, 2]] - vs[fs[:, 0]])
    keep = np.linalg.norm(turn, axis=1) > 1e-9
    fs, turn = fs[keep], turn[keep]
    if not len(fs):
        return None
    if (turn * ns[fs[:, 0]]).sum() < 0:
        fs = fs[:, ::-1]
    return Part(material, role, vs.astype(np.float32), ns.astype(np.float32), np.concatenate(uv).astype(np.float32),
                fs.astype(np.int32))


NATURAL = {"rock", "dirt", "mud", "sand", "gravel", "moss", "snow", "ice"}


def _pick(doc: MapDoc, mid: str | None, height: float) -> tuple[str | None, float]:
    """(material, meters per repeat) for a side `height` meters tall. Rock and earth get bigger with it; bricks do not."""
    m = doc.material(mid)
    if earth_cut.is_cut(m):                                 # layers make no sense seen from below
        m = doc.material(_rock_id(doc))
    if m is None:
        return None, 4.0
    return m.id, max(m.tiling, min(30.0, height * 0.6)) if m.preset in NATURAL else m.tiling


def bottom_heights(doc: MapDoc, hm_m: np.ndarray, d: np.ndarray, floors: float | None = None) -> np.ndarray:
    """Meters of the underside of the body at every sample. `floors`: the lowest tunnel floor, which must stay inside."""
    b, t = body_of(doc), thickness_of(doc)
    if b.kind == "plate":
        return hm_m - t
    inside = d >= 0
    cell = max(doc.size) / max(1, max(d.shape) - 1)
    rim_ = inside & (d < cell * 1.5)
    level = float(hm_m[rim_].mean()) if rim_.any() else 0.0
    if b.kind == "block":
        low = float(hm_m[inside].min()) if inside.any() else 0.0
        if floors is not None:
            low = min(low, floors)
        return np.full(d.shape, min(level - t, low - 0.5), np.float32)
    # a root that hangs from the edge: deeper toward the middle, broken by ridges
    deep = max(float(d.max()), cell)
    ridges = fbm(d.shape, max(4.0, max(d.shape) / 9), doc.seed * 1009 + 71, ridged=True)
    lip = min(1.5, t * 0.15)
    hang = (np.clip(d, 0, None) / deep) ** 0.7 * (0.55 + 0.45 * ridges)
    out = level - lip - (t - lip) * hang / max(float(hang.max()), 1e-6)
    return np.minimum(out, hm_m - lip).astype(np.float32)


def surface_cut(hm_m: np.ndarray, d: np.ndarray, keep: np.ndarray | None = None) -> Cut:
    """The triangles of the ground, cut along the outline."""
    return cut(grid_faces(*hm_m.shape, keep), d)


def _plan(doc: MapDoc, rows: int, cols: int) -> np.ndarray:
    """(x, y) meters of every sample, row by row."""
    yy, xx = np.divmod(np.arange(rows * cols), cols)
    return np.stack([xx * (doc.size[0] / (cols - 1)), yy * (doc.size[1] / (rows - 1))], 1)


def _along(at: np.ndarray, xz: np.ndarray, h: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """Heights at the points `at`, read from the closest place of a border (`edges` between the points `xz`, heights `h`)."""
    a, s = xz[edges[:, 0]], xz[edges[:, 1]] - xz[edges[:, 0]]
    h0, h1 = h[edges[:, 0]], h[edges[:, 1]]
    out = np.empty(len(at))
    for i in range(0, len(at), 1024):
        q = at[i:i + 1024, None] - a[None]
        t = np.clip((q * s).sum(-1) / np.maximum((s * s).sum(1), 1e-12), 0, 1)
        k = ((q - t[..., None] * s) ** 2).sum(-1).argmin(1)
        t = t[np.arange(len(k)), k]
        out[i:i + 1024] = h0[k] * (1 - t) + h1[k] * t
    return out


def body_volume(doc: MapDoc, hm_m: np.ndarray, d: np.ndarray, floors: float | None = None,
                rough: tuple[np.ndarray, np.ndarray] | None = None) -> Volume | None:
    """Walls and bottom of the map, on the same grid as the ground so nothing gapes. None for a map without a body.
    `rough`: heights and distances of a coarser grid for the underside; the walls go down to its edge."""
    b = body_of(doc)
    if b.kind == "none" or not (d >= 0).any():
        return None
    rows, cols = d.shape
    k = surface_cut(hm_m, d)
    xz = k.extend(_plan(doc, rows, cols))
    top = k.extend(hm_m.ravel().astype(np.float64))
    under = bottom_heights(doc, hm_m, d, floors)
    low = np.minimum(k.extend(under.ravel().astype(np.float64)), top - 0.02)
    under_faces, under_xz, under_h = k.faces, xz, low
    if rough is not None and b.kind != "block":
        k2 = surface_cut(*rough)
        under_faces, under_xz = k2.faces, k2.extend(_plan(doc, *rough[1].shape))
        under_h = np.minimum(k2.extend(bottom_heights(doc, *rough, floors).ravel().astype(np.float64)),
                             k2.extend(rough[0].ravel().astype(np.float64)) - 0.02)
        rim_ = np.unique(border(k.faces))
        low[rim_] = np.minimum(_along(xz[rim_], under_xz, under_h, border(k2.faces)), top[rim_] - 0.02)
    tall = float((top - low).max())
    bottom = _pick(doc, b.bottom_material or b.material, max(tall, thickness_of(doc)))
    side = (earth_cut.CUT, None) if earth_cut.is_cut(doc.material(b.material)) else _pick(doc, b.material, tall)
    parts = [earth_cut.wall(xz, top, low, _chains(border(k.faces)), side[0], doc.seed, side[1], float(d.max()))]
    if b.kind == "block":
        v2, f = flat_faces(rows, cols, d)
        v2 = v2 * (doc.size[0] / (cols - 1), doc.size[1] / (rows - 1))
        v = np.stack([v2[:, 0], np.full(len(v2), float(under.flat[0])), v2[:, 1]], 1)
    else:
        f, p, h = compact(under_faces, under_xz, under_h)
        v = np.stack([p[:, 0], h, p[:, 1]], 1)
    f = f[:, ::-1]
    parts.append(Part(bottom[0], "rock", v.astype(np.float32), _normals(v, f).astype(np.float32),
                      (v[:, [0, 2]] / bottom[1]).astype(np.float32), f.astype(np.int32)))
    return Volume(BODY_ID, "Body", "body", "terrain", [p for p in parts if p is not None])


def sea_body(doc: MapDoc, hm_m: np.ndarray, d: np.ndarray) -> WaterBody | None:
    """The sea of a shaped map: cut at the edge with its side showing, or going on past it."""
    t = doc.terrain
    if t.water_level is None:
        return None
    level = t.water_level * t.height_scale
    tile = looks(doc)[WATER_ID].tiling
    W, H = doc.size

    def sheet(v2: np.ndarray, f: np.ndarray) -> Part:
        v = np.stack([v2[:, 0], np.full(len(v2), level), v2[:, 1]], 1)
        return Part(WATER_ID, "water", v.astype(np.float32), np.tile(np.float32([0, 1, 0]), (len(v), 1)),
                    (v2 / tile).astype(np.float32), f.astype(np.int32))

    if body_of(doc).around == "water":
        m = max(W, H)
        far = np.array([(-m, -m), (W + m, -m), (-m, H + m), (W + m, H + m)], np.float64)
        return WaterBody(SEA_ID, "Sea", "sea", "terrain", SEA_OPACITY, 0.0, [sheet(far, np.array([[0, 2, 1], [1, 2, 3]]))])
    rows, cols = d.shape
    wet = hm_m < level
    if not (wet & (d >= 0)).any():
        return None
    cells = wet[:-1, :-1] | wet[:-1, 1:] | wet[1:, :-1] | wet[1:, 1:]
    v2, f = flat_faces(rows, cols, d, cells)
    parts: list[Part] = [sheet(v2 * (W / (cols - 1), H / (rows - 1)), f)]
    # the side of the water, from the ground at the edge up to its surface
    k = surface_cut(hm_m, d, cells)
    ground = k.extend(hm_m.ravel().astype(np.float64))
    e = border(k.faces)
    if len(e):
        off = np.abs(k.extend(d.ravel().astype(np.float64)))
        e = e[(off[e].max(1) < W / (cols - 1) * 1e-2) & (ground[e].min(1) < level)]
    if len(e):
        side = _wall(k.extend(_plan(doc, rows, cols)), np.full(len(ground), level), np.minimum(ground, level), e, WATER_ID, "water", tile)
        parts += [side] if side is not None else []
    return WaterBody(SEA_ID, "Sea", "sea", "terrain", SEA_OPACITY, 0.0, parts)


def _spill(lip: np.ndarray, bottom: float, material: str, tile: float) -> Part | None:
    """The waterfall under a lip (N×3, across the river) at the edge of the map."""
    across = np.r_[0, np.cumsum(np.hypot(*np.diff(lip[:, [0, 2]], axis=0).T))]
    drop = float(lip[:, 1].mean()) - bottom
    step = lip[-1, [0, 2]] - lip[0, [0, 2]]
    if across[-1] < 0.3 or drop < 0.5 or np.hypot(*step) < 1e-6:
        return None
    way = np.array([-step[1], step[0]]) / np.hypot(*step)
    s = np.linspace(0, 1, 9)
    throw = min(3.0, 0.3 * math.sqrt(drop) + 0.2)
    v = (lip[None] + np.stack([way[0] * throw * s, -drop * s ** 2, way[1] * throw * s], 1)[:, None]).reshape(-1, 3)
    run = np.r_[0, np.cumsum(np.hypot(throw / 8, drop * np.diff(s ** 2)))]
    uv = np.stack(np.broadcast_arrays(across[None], run[:, None]), -1).reshape(-1, 2) / tile
    m = len(lip)
    q = (np.arange(8)[:, None] * m + np.arange(m - 1)).ravel()
    f = np.concatenate([np.stack([q, q + m, q + 1], 1), np.stack([q + 1, q + m, q + m + 1], 1)])
    return Part(material, "fall", v.astype(np.float32), np.tile(np.float32([way[0], 0, way[1]]), (len(v), 1)),
                uv.astype(np.float32), f.astype(np.int32))


def trim_water(doc: MapDoc, bodies: list[WaterBody], d: np.ndarray, bottom: float) -> list[WaterBody]:
    """Rivers and lakes cut at the outline. Where a river leaves the map it falls down to `bottom` (meters)."""
    b = body_of(doc)
    mats = looks(doc)
    if b.around == "water" and doc.terrain.water_level is not None:
        bottom = doc.terrain.water_level * doc.terrain.height_scale
    out = []
    for w in bodies:
        parts: list[Part] = []
        for p in w.parts:
            k = cut(p.faces, sampled(d, doc.size, p.vertices[:, 0], p.vertices[:, 2]))
            if not len(k.faces):
                continue
            v = k.extend(p.vertices.astype(np.float64))
            f, v1, n1, uv1 = compact(k.faces, v, k.extend(p.normals), k.extend(p.uv))
            parts.append(replace(p, vertices=v1.astype(np.float32), normals=n1, uv=uv1, faces=f.astype(np.int32)))
            if w.kind != "river" or p.role != "water" or not b.spill:
                continue
            fall = p.material if p.material in mats and mats[p.material].preset == "lava" else FALL_ID
            e = border(k.faces)
            for line in _chains(e[(e >= len(p.vertices)).all(1)]):      # sides made by the cut: the lip
                made = _spill(v[line], bottom, fall, mats[fall].tiling)
                parts += [made] if made is not None else []
        if parts:
            out.append(replace(w, parts=parts))
    return out


def water_bodies(doc: MapDoc, found: list[WaterBody], hm_m: np.ndarray, d: np.ndarray, floors: float | None = None) -> list[WaterBody]:
    """All the water of a shaped map. `found`: the rivers and lakes of `water.bodies`."""
    if not shaped(doc):
        return found
    inside = d >= 0
    level = float(hm_m[inside].min()) if inside.any() else 0.0
    if body_of(doc).kind == "none":
        bottom = level - max(4.0, min(doc.size) * 0.05)
    else:
        bottom = min(level, float(bottom_heights(doc, hm_m, d, floors)[inside].min()) if inside.any() else level) - 1.0
    sea = sea_body(doc, hm_m, d)
    return [*([sea] if sea else []), *trim_water(doc, found, d, bottom)]


# ---------------------------------------------------------------- square terrains of the engines

GROUND = "_ground"            # material of the edge strip: a picture of the whole ground (mesh.albedo)


def engine_meshes(b, rows: int, cols: int, grow: int = 0) -> list[Volume]:
    """What joins a square engine terrain of rows×cols samples, with `cells_outside` left open, to the outline: the strip
    of ground at the edge, and the walls and bottom of the body. Empty for a map that fills its rectangle without a body."""
    doc, hm = b.doc, resample(b.height_m, rows, cols)
    out = []
    if (r := rim(doc, hm, grow)) is not None:
        v, f, uv = r
        gy, gx = np.gradient(hm, doc.size[1] / (rows - 1), doc.size[0] / (cols - 1))
        n = np.stack([-sampled(gx, doc.size, v[:, 0], v[:, 2]), np.ones(len(v)), -sampled(gy, doc.size, v[:, 0], v[:, 2])], 1)
        n /= np.linalg.norm(n, axis=1, keepdims=True)
        out.append(Volume("_edge", "Edge of the ground", "edge", "terrain", [Part(GROUND, "top", v, n.astype(np.float32), uv, f)]))
    whole = body_on(b, rows, cols)
    return [*out, *([whole] if whole else [])]


def body_on(b, rows: int, cols: int) -> Volume | None:
    """Walls and bottom that join the ground drawn with rows×cols samples. The underside does not need the detail of the
    walls, which meet it at the edge all the same."""
    doc = b.doc
    k, rough = max(1, math.ceil((max(rows, cols) - 1) / 256)), None
    if k > 1:
        g = (rows - 1) // k + 1, (cols - 1) // k + 1
        rough = resample(b.height_m, *g), distance(doc, *g)
    return body_volume(doc, resample(b.height_m, rows, cols), distance(doc, rows, cols), b.lowest_floor, rough)


def cells_outside(doc: MapDoc, rows: int, cols: int) -> np.ndarray | None:
    """Of a grid of rows×cols cells over the map, those that are not entirely on the ground. None when all of them are."""
    if doc.outline is None or doc.outline.shape == "rectangle":
        return None
    i = distance(doc, rows + 1, cols + 1) >= 0
    out = ~(i[:-1, :-1] & i[:-1, 1:] & i[1:, :-1] & i[1:, 1:])
    return out if out.any() else None


def rim(doc: MapDoc, hm_m: np.ndarray, grow: int = 0) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """(vertices, faces, shares of the map as uv) of the ground in the cells the outline crosses. With `cells_outside` left
    out of a square terrain that has the samples of `hm_m`, it closes the steps between the terrain and the outline.
    `grow`: cells it goes on under the terrain, 1 cm lower, for an engine that does not cut exactly at the cells."""
    rows, cols = hm_m.shape
    out = cells_outside(doc, rows - 1, cols - 1)
    if out is None:
        return None
    if grow:
        c = np.pad(out, 1)
        touched = c[:-1, :-1] | c[:-1, 1:] | c[1:, :-1] | c[1:, 1:]             # the samples of the open cells
        hm_m = np.where(touched, hm_m, hm_m - 0.01)
        for _ in range(grow):
            c = np.pad(out, 1)
            out = c[1:-1, 1:-1] | c[:-2, 1:-1] | c[2:, 1:-1] | c[1:-1, :-2] | c[1:-1, 2:] | c[:-2, :-2] | c[:-2, 2:] | c[2:, :-2] | c[2:, 2:]
    k = surface_cut(hm_m, distance(doc, rows, cols), out)
    if not len(k.faces):
        return None
    f, p, h = compact(k.faces, k.extend(_plan(doc, rows, cols)), k.extend(hm_m.ravel().astype(np.float64)))
    return (np.stack([p[:, 0], h, p[:, 1]], 1).astype(np.float32), f.astype(np.int32), (p / doc.size).astype(np.float32))
