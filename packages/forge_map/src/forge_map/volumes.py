"""Things a height field cannot hold: floating islands, bridges and tunnels.

`island_surface` turns an island into a small height grid of its own (top and underside), `tunnel_profile` finds the
floor of a tunnel under the ground, and `meshes` makes triangles of all of them, one part per material, in the glTF
frame (X = map x, Y = height, Z = map y, meters) for the 3D view and the engine packages.

A tunnel also changes the terrain (see terrain.py): the way down to each mouth is cut as an open trench, and the
terrain cells that would close the mouth are left out (`Grid.holes`). A stone portal covers the seam.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy import ndimage

from .doc import Bridge, Island, MapDoc, Point, Tunnel
from .geometry import Grid, catmull_rom, smoothstep
from .noise import fbm

CLEARANCE = 3.0      # meters between an island without an altitude and the highest ground under it
MAX_ISLAND_CELLS = 96
FALLBACK = {"top": "#5a8a3c", "rock": "#7d7a76", "wood": "#7a5434", "water": "#2b5d78",
            "fall": "#dfeefa"}     # colors of parts without a map material


def _run(pts: np.ndarray) -> np.ndarray:
    """Meters from the first point to each point of a line."""
    return np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]


def _nearest(line: np.ndarray, s: np.ndarray, x: float, y: float) -> tuple[float, float]:
    """(meters along, meters across) of the point of `line` closest to (x, y)."""
    a, ab = line[:-1], np.diff(line, axis=0)
    t = np.clip(((x - a[:, 0]) * ab[:, 0] + (y - a[:, 1]) * ab[:, 1]) / np.maximum((ab ** 2).sum(1), 1e-9), 0, 1)
    d = np.hypot(a[:, 0] + ab[:, 0] * t - x, a[:, 1] + ab[:, 1] * t - y)
    i = int(np.argmin(d))
    return float(s[i] + (s[i + 1] - s[i]) * t[i]), float(d[i])


# ---------------------------------------------------------------- islands

def outline(island: Island) -> np.ndarray:
    pts = [tuple(p) for p in island.polygon]
    if island.smooth and len(pts) >= 3:
        pts = catmull_rom(pts, closed=True, step=1.5)[:-1]
    return np.asarray(pts, np.float64).reshape(-1, 2)


def _resample_ring(ring: np.ndarray, step: float) -> np.ndarray:
    closed = np.vstack([ring, ring[:1]])
    run = _run(closed)
    t = np.linspace(0, run[-1], max(8, int(round(run[-1] / step))), endpoint=False)
    return np.stack([np.interp(t, run, closed[:, 0]), np.interp(t, run, closed[:, 1])], 1)


def inside(ring: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Which points lie in the polygon (even-odd rule)."""
    x, y = np.asarray(x, np.float64), np.asarray(y, np.float64)
    out = np.zeros(x.shape, bool)
    for (x1, y1), (x2, y2) in zip(ring, np.roll(ring, -1, 0)):
        cross = (y1 > y) != (y2 > y)
        if cross.any():
            out ^= cross & (x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1)
    return out


@dataclass
class IslandSurface:
    island: Island
    ring: np.ndarray               # outline, N×2 meters
    x0: float
    y0: float
    cell: float
    altitude: float
    top: np.ndarray                # meters, rows×cols from (x0, y0)
    bottom: np.ndarray
    edge: np.ndarray               # meters to the outline, 0 outside

    def sample(self, arr: np.ndarray, x, y) -> np.ndarray:
        c = (np.atleast_1d(np.asarray(x, np.float64)) - self.x0) / self.cell
        r = (np.atleast_1d(np.asarray(y, np.float64)) - self.y0) / self.cell
        return ndimage.map_coordinates(arr, [r, c], order=1, mode="nearest")

    def height(self, x: float, y: float) -> float:
        return float(self.sample(self.top, x, y)[0])

    def edge_distance(self, x: float, y: float) -> float:
        return float(self.sample(self.edge, x, y)[0])

    def contains(self, x: float, y: float) -> bool:
        return bool(inside(self.ring, np.array([x]), np.array([y]))[0])


def island_surface(island: Island, hm_m: np.ndarray, g: Grid, seed: int = 0) -> IslandSurface | None:
    """The island as a height grid. None when its outline has no area."""
    ring = outline(island)
    if len(ring) < 3:
        return None
    lo, hi = ring.min(0), ring.max(0)
    span = float(max(hi - lo))
    if min(hi - lo) < 0.5:
        return None
    cell = min(max(0.5, span / MAX_ISLAND_CELLS), span / 12)
    x0, y0 = lo - cell * 2
    cols, rows = (int(math.ceil((hi[i] - lo[i]) / cell)) + 5 for i in (0, 1))
    X, Y = np.meshgrid(x0 + np.arange(cols) * cell, y0 + np.arange(rows) * cell)
    mask = inside(ring, X, Y)
    edge = ndimage.distance_transform_edt(mask) * cell
    deep = max(float(edge.max()), cell)
    alt = island.altitude
    if alt is None:
        under = g.polygon_mask([tuple(p) for p in ring])
        highest = float(hm_m[under].max()) if under.any() else float(hm_m.max())
        alt = highest + island.thickness + CLEARANCE
    s = seed * 1009 + island.seed * 31 + 17
    n = fbm(mask.shape, max(3.0, span / cell / 4), s)
    top = alt + island.relief * (n - 0.35) * smoothstep(0.5, max(2.5, deep * 0.6), edge)
    # the underside hangs like a root: deeper toward the middle, broken by ridges
    ridges = fbm(mask.shape, max(3.0, span / cell / 5), s + 5, ridged=True)
    lip = min(1.2, island.thickness * 0.25)
    hang = (edge / deep) ** 0.75 * (1 - island.roughness * 0.75 * (1 - ridges))
    bottom = alt - lip - (island.thickness - lip) * hang / (float(hang.max()) or 1.0)
    return IslandSurface(island, ring, float(x0), float(y0), float(cell), float(alt), top.astype(np.float32),
                         np.minimum(bottom, top - 0.2).astype(np.float32), edge.astype(np.float32))


# ---------------------------------------------------------------- tunnels

@dataclass
class TunnelProfile:
    tunnel: Tunnel
    line: np.ndarray               # centerline, N×2 meters
    s: np.ndarray                  # meters along it
    floor: np.ndarray              # meters
    ground: np.ndarray             # natural terrain above, meters
    roof: tuple[float, float] | None     # stretch under a ceiling (meters along); None = it never gets deep enough

    @property
    def length(self) -> float:
        return float(self.s[-1])

    def nearest(self, x: float, y: float) -> tuple[float, float]:
        return _nearest(self.line, self.s, x, y)

    def height(self, x: float, y: float) -> float:
        return float(np.interp(self.nearest(x, y)[0], self.s, self.floor))

    def at(self, s) -> np.ndarray:
        """(x, y, floor) at meters `s`; past an end it goes on straight."""
        s = np.atleast_1d(np.asarray(s, np.float64))
        x, y = np.interp(s, self.s, self.line[:, 0]), np.interp(s, self.s, self.line[:, 1])
        for i, j, over in ((0, 1, s < 0), (-1, -2, s > self.length)):
            d = self.line[i] - self.line[j]
            d = d / max(np.linalg.norm(d), 1e-9)
            k = np.where(over, np.abs(s - self.s[i]), 0)
            x, y = x + d[0] * k, y + d[1] * k
        return np.stack([x, y, np.interp(s, self.s, self.floor)], -1)


def tunnel_line(t: Tunnel, step: float = 1.0) -> np.ndarray:
    pts = catmull_rom(t.points, step=step) if t.smooth else [tuple(p) for p in t.points]
    a = np.asarray(pts, np.float64).reshape(-1, 2)
    if len(a) < 2:
        return a
    a = a[np.r_[True, np.any(np.abs(np.diff(a, axis=0)) > 1e-6, axis=1)]]
    run = _run(a)
    if run[-1] < 1:
        return a[:1]
    u = np.linspace(0, run[-1], min(4000, max(2, int(round(run[-1] / step)) + 1)))
    return np.stack([np.interp(u, run, a[:, 0]), np.interp(u, run, a[:, 1])], 1)


def tunnel_profile(t: Tunnel, hm_m: np.ndarray, g: Grid) -> TunnelProfile | None:
    """The highest floor that keeps `cover` over the ceiling and climbs at most `max_slope`, starting at the ground on
    both mouths. None when the tunnel has no length."""
    line = tunnel_line(t)
    if len(line) < 2:
        return None
    s = _run(line)
    ground = ndimage.map_coordinates(hm_m, [np.clip(line[:, 1] / g.dy, 0, g.rows - 1),
                                            np.clip(line[:, 0] / g.dx, 0, g.cols - 1)], order=1).astype(np.float64)
    k = math.tan(math.radians(t.max_slope))
    # the lowest ground around counts, not only the one right over the centerline
    low = ndimage.minimum_filter1d(ground, max(1, int(round(t.width / 2))) * 2 + 1, mode="nearest")
    straight = np.interp(s, [0, s[-1]], [ground[0], ground[-1]])
    limit = np.minimum(straight, low - t.height - t.cover)
    # the highest line under `limit` with that slope, looking back and looking ahead
    back = np.minimum.accumulate(limit - k * s) + k * s
    ahead = np.minimum.accumulate((limit + k * s)[::-1])[::-1] - k * s
    floor = np.maximum.reduce([np.minimum(back, ahead), ground[0] - k * s, ground[-1] - k * (s[-1] - s)])
    covered = np.nonzero(ground - floor >= t.height + t.cover * 0.5)[0]
    roof = (float(s[covered[0]]), float(s[covered[-1]])) if len(covered) >= 2 else None
    return TunnelProfile(t, line, s, floor, ground, roof)


def keep_clear(doc: MapDoc, g: Grid, margin: float = 1.5) -> np.ndarray:
    """Ground that scatter leaves free: the open ways of the tunnels, their portals and the bridge ends."""
    m = np.zeros(g.shape, bool)
    for p in g.tunnels.values():
        band = g.band([tuple(q) for q in p.line], p.tunnel.width / 2 + g.cell * 1.5, margin)
        if band is None:
            continue
        box, out, frac = band
        s0, s1 = p.roof or (math.inf, math.inf)
        pad = g.cell * 2 + margin
        m[box] |= (out <= margin) & ((frac * p.length < s0 + pad) | (frac * p.length > s1 - pad))
    X, Y = g.coords if doc.bridges else (None, None)
    for b in doc.bridges:
        for x, y in (b.points[0], b.points[-1]) if len(b.points) >= 2 else ():
            m |= np.hypot(X - x, Y - y) < b.width / 2 + margin
    return m


def _quad_any(a: np.ndarray) -> np.ndarray:
    return a[:-1, :-1] | a[:-1, 1:] | a[1:, :-1] | a[1:, 1:]


def carve(p: TunnelProfile, hm_m: np.ndarray, g: Grid) -> tuple[np.ndarray, np.ndarray]:
    """(terrain with the open ways down, terrain cells to leave out). A tunnel that never gets under a ceiling is one
    long trench."""
    holes = np.zeros((g.rows - 1, g.cols - 1), bool)
    band = g.band([tuple(q) for q in p.line], p.tunnel.width / 2, g.cell * 2, square=True)
    if band is None:
        return hm_m, holes
    box, out, frac = band
    along = frac * p.length
    s0, s1 = p.roof or (math.inf, math.inf)
    open_ = (along < s0) | (along > s1)
    m = np.where(open_, 1 - smoothstep(0, g.cell, out), 0)
    hm = hm_m.copy()
    hm[box] = hm[box] * (1 - m) + np.interp(along, p.s, p.floor) * m
    if p.roof:
        cut = open_ & (out <= g.cell * 0.5)
        # samples right behind the mouth keep the natural ground: a cell between both would close the passage
        kept = ~open_ & (out <= g.cell * 1.5) & ((along - s0 < g.cell * 2.5) | (s1 - along < g.cell * 2.5))
        h = _quad_any(cut) & _quad_any(kept)
        r0, c0 = box[0].start, box[1].start
        holes[r0:r0 + h.shape[0], c0:c0 + h.shape[1]] |= h
    return hm, holes


# ---------------------------------------------------------------- bridges

@dataclass
class BridgeDeck:
    bridge: Bridge
    line: np.ndarray               # N×3 (x, y, deck height)
    ends: tuple[str | None, str | None]     # island ids, None = the ground

    def height(self, x: float, y: float) -> float:
        s = _run(self.line[:, :2])
        return float(np.interp(_nearest(self.line[:, :2], s, x, y)[0], s, self.line[:, 2]))

    @property
    def slope(self) -> float:
        """Steepest stretch, in degrees."""
        d = np.diff(self.line, axis=0)
        return float(np.degrees(np.arctan2(np.abs(d[:, 2]), np.maximum(np.hypot(d[:, 0], d[:, 1]), 1e-6))).max(initial=0))


@dataclass
class Volumes:
    islands: dict[str, IslandSurface] = field(default_factory=dict)
    bridges: dict[str, BridgeDeck] = field(default_factory=dict)
    tunnels: dict[str, TunnelProfile] = field(default_factory=dict)

    def surface(self, vid: str | None) -> IslandSurface | BridgeDeck | TunnelProfile | None:
        """What an object with `on` = vid stands on (has a `height(x, y)`), or None for the ground."""
        return self.islands.get(vid) or self.bridges.get(vid) or self.tunnels.get(vid) if vid else None

    def island_at(self, x: float, y: float, reach: float = 0.0) -> IslandSurface | None:
        """The highest island over (x, y), or within `reach` meters of it."""
        best = None
        for s in self.islands.values():
            hit = s.contains(x, y) or (reach > 0 and float(np.hypot(s.ring[:, 0] - x, s.ring[:, 1] - y).min()) <= reach)
            if hit and (best is None or s.altitude > best.altitude):
                best = s
        return best


def _deck(b: Bridge, v: Volumes, hm_m: np.ndarray, g: Grid) -> BridgeDeck | None:
    pts = np.asarray(b.points, np.float64).reshape(-1, 2)
    if len(pts) < 2 or np.linalg.norm(pts[0] - pts[-1]) < 0.5:
        return None
    reach = max(3.0, b.width)
    ends, heights = [], []
    for i, prev in ((0, 1), (-1, -2)):
        s = v.island_at(*pts[i], reach=reach)
        if s is None:
            ends.append(None)
            heights.append(g.sample(hm_m, *pts[i]))
            continue
        # an end next to the edge moves a little onto the island, so the deck rests on it
        into = pts[i] - pts[prev]
        into = into / max(np.linalg.norm(into), 1e-9)
        rest = min(1.0, float(s.edge.max()) * 0.5)
        for step in np.arange(0, reach + 2, 0.5):
            q = pts[i] + into * step
            if s.edge_distance(*q) >= rest:
                pts[i] = q
                break
        ends.append(s.island.id)
        heights.append(s.height(*pts[i]))
    run = _run(pts)
    u = np.linspace(0, run[-1], min(2000, max(2, int(run[-1] / 1.5) + 1)))
    t = u / run[-1]
    z = heights[0] + (heights[1] - heights[0]) * t - b.sag * 4 * t * (1 - t) + 0.05
    return BridgeDeck(b, np.stack([np.interp(u, run, pts[:, 0]), np.interp(u, run, pts[:, 1]), z], 1),
                      (ends[0], ends[1]))


def evaluate(doc: MapDoc, hm: np.ndarray, g: Grid) -> Volumes:
    """Surfaces of the islands, bridges and tunnels of a document. `hm`, `g` = what terrain.evaluate returned."""
    v = Volumes(tunnels=dict(g.tunnels))
    if not (doc.islands or doc.bridges):
        return v
    hm_m = hm * doc.terrain.height_scale
    for i in doc.islands:
        s = island_surface(i, hm_m, g, doc.seed)
        if s is not None:
            v.islands[i.id] = s
    for b in doc.bridges:
        d = _deck(b, v, hm_m, g)
        if d is not None:
            v.bridges[b.id] = d
    return v


# ---------------------------------------------------------------- meshes

@dataclass
class Part:
    """Triangles of one material. `material` is a map material id; `color` stands in when there is none."""

    material: str | None
    role: str                      # "top" | "rock" | "wood" | "water" | "fall"
    vertices: np.ndarray           # N×3 float32
    normals: np.ndarray
    uv: np.ndarray                 # N×2, in repeats of the texture
    faces: np.ndarray              # M×3 int32, counter-clockwise seen from outside

    @property
    def color(self) -> str:
        return FALLBACK[self.role]


@dataclass
class Volume:
    id: str
    name: str
    kind: str                      # "island" | "bridge" | "tunnel"
    layer: str
    parts: list[Part] = field(default_factory=list)


def _normals(v: np.ndarray, f: np.ndarray) -> np.ndarray:
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    fn = np.cross(b - a, c - a)
    n = np.zeros_like(v)
    for i in range(3):
        np.add.at(n, f[:, i], fn)
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)


def box_part(material: str | None, role: str, v: np.ndarray, f: np.ndarray, tiling: float, flat: bool = False) -> Part:
    """A part textured from the three axes: every triangle takes the plane it faces the most, so nothing stretches.
    Shared edges keep their smooth normals unless `flat`."""
    v, f = np.asarray(v, np.float64), np.asarray(f, np.int64)
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    keep = np.linalg.norm(fn, axis=1) > 1e-9
    f, fn = f[keep], fn[keep]
    fn = fn / np.linalg.norm(fn, axis=1, keepdims=True)
    corner = v[f].reshape(-1, 3)
    normals = np.repeat(fn, 3, 0) if flat else _normals(v, f)[f].reshape(-1, 3)
    axis = np.repeat(np.argmax(np.abs(fn), 1), 3)
    uv = np.where((axis == 0)[:, None], corner[:, [2, 1]], np.where((axis == 1)[:, None], corner[:, [0, 2]],
                                                                    corner[:, [0, 1]])) / tiling
    key = np.concatenate([np.round(corner, 4), np.round(normals, 3), axis[:, None]], 1)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    return Part(material, role, corner[first].astype(np.float32), normals[first].astype(np.float32),
                uv[first].astype(np.float32), inv.reshape(-1, 3).astype(np.int32))


def _facing(v: np.ndarray, f: np.ndarray, way: np.ndarray, probe: int = 0) -> np.ndarray:
    """The faces, all turned so that face `probe` looks along `way`."""
    a, b, c = v[f[probe]]
    return f if np.dot(np.cross(b - a, c - a), way) > 0 else f[:, ::-1]


def _strip(n: int, a: int, b: int) -> np.ndarray:
    """Triangles between two rows of n vertices that start at a and b."""
    i = np.arange(n - 1)
    return np.concatenate([np.stack([a + i, a + i + 1, b + i], 1), np.stack([a + i + 1, b + i + 1, b + i], 1)])


UP = np.array([0.0, 1.0, 0.0])


def _island_parts(s: IslandSurface, top: tuple[str | None, float], side: tuple[str | None, float]) -> list[Part]:
    from scipy.spatial import Delaunay

    step = max(s.cell * 1.6, 0.8)
    ring = _resample_ring(s.ring, step)
    if (ring[:, 0] * np.roll(ring[:, 1], -1) - np.roll(ring[:, 0], -1) * ring[:, 1]).sum() < 0:
        ring = ring[::-1]
    X, Y = np.meshgrid(np.arange(s.x0, s.x0 + s.top.shape[1] * s.cell, step),
                       np.arange(s.y0, s.y0 + s.top.shape[0] * s.cell, step))
    X = X + (np.arange(X.shape[0]) % 2)[:, None] * step / 2      # staggered rows: rounder triangles
    X, Y = X.ravel(), Y.ravel()
    keep = inside(ring, X, Y) & (s.sample(s.edge, X, Y) > step * 0.6)
    pts = np.vstack([ring, np.stack([X[keep], Y[keep]], 1)])
    tri = Delaunay(pts).simplices
    c = pts[tri].mean(1)
    tri = tri[inside(ring, c[:, 0], c[:, 1])]
    a, b, d = pts[tri[:, 0]], pts[tri[:, 1]], pts[tri[:, 2]]
    turn = (b[:, 0] - a[:, 0]) * (d[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (d[:, 0] - a[:, 0])
    tri, turn = tri[np.abs(turn) > 1e-9], turn[np.abs(turn) > 1e-9]
    # y grows down on the map: counter-clockwise from above is a negative turn
    tri = np.where((turn > 0)[:, None], tri[:, ::-1], tri)
    vt = np.stack([pts[:, 0], s.sample(s.top, *pts.T), pts[:, 1]], 1)
    vb = np.stack([pts[:, 0], s.sample(s.bottom, *pts.T), pts[:, 1]], 1)
    n = len(ring)
    i = np.arange(n)
    j = (i + 1) % n
    vs = np.vstack([vt[:n], vb])
    rim = np.concatenate([np.stack([i, j, n + i], 1), np.stack([j, n + j, n + i], 1)])
    return [Part(top[0], "top", vt.astype(np.float32), _normals(vt, tri).astype(np.float32),
                 (pts / top[1]).astype(np.float32), tri.astype(np.int32)),
            box_part(side[0], "rock", vs, np.concatenate([rim, tri[:, ::-1] + n]), side[1])]


_BOX = np.array([[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1], [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]])
_BOX_QUADS = np.array([[0, 3, 2, 1], [4, 5, 6, 7], [0, 1, 5, 4], [2, 3, 7, 6], [1, 2, 6, 5], [0, 4, 7, 3]])
_BOX_FACES = np.concatenate([_BOX_QUADS[:, [0, 1, 2]], _BOX_QUADS[:, [0, 2, 3]]])


def _boxes(items: list[tuple[np.ndarray, ...]]) -> tuple[np.ndarray, np.ndarray]:
    """Boxes given as (center, three half axes)."""
    vs, fs = [], []
    for k, (c, a, b, d) in enumerate(items):
        vs.append(c + _BOX @ np.stack([a, b, d]))
        fs.append((_BOX_FACES if np.dot(np.cross(a, b), d) > 0 else _BOX_FACES[:, ::-1]) + k * 8)
    return np.concatenate(vs), np.concatenate(fs)


def _bridge_parts(d: BridgeDeck, wood: tuple[str | None, float]) -> list[Part]:
    p = d.line[:, [0, 2, 1]]                                   # to (x, height, y)
    half = d.bridge.width / 2
    boxes = []
    for i in range(len(p) - 1):
        a, b = p[i], p[i + 1]
        ln = max(float(np.linalg.norm(b - a)), 1e-9)
        u = (b - a) / ln
        side = np.array([-u[2], 0.0, u[0]])
        side = side / max(np.linalg.norm(side), 1e-9)
        up = np.cross(side, u)
        up = up if up[1] > 0 else -up
        c, along = (a + b) / 2, u * (ln / 2 + 0.02)
        boxes.append((c - up * 0.12, along, up * 0.12, side * half))
        if d.bridge.rails:
            for sg in (-1, 1):
                boxes.append((c + side * sg * (half - 0.08) + up, along, up * 0.05, side * 0.05))
                if i % 2 == 0:
                    boxes.append((a + side * sg * (half - 0.08) + UP * 0.5, np.array([0.06, 0, 0]), UP * 0.5,
                                  np.array([0, 0, 0.06])))
    return [box_part(wood[0], "wood", *_boxes(boxes), wood[1], flat=True)]


def _arch(width: float, height: float, n: int = 10) -> np.ndarray:
    """Outline of the opening, from the left foot over the top to the right foot: (across, up)."""
    spring = height * 0.5
    a = np.linspace(math.pi, 0, n + 1)
    arc = np.stack([np.cos(a) * width / 2, spring + np.sin(a) * (height - spring)], 1)
    return np.vstack([[-width / 2, 0], arc, [width / 2, 0]])


def _frames(p: TunnelProfile, s: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(floor points x/height/y, unit vectors across), both N×3, at meters `s`."""
    d = p.at(s + 0.5)[:, :2] - p.at(s - 0.5)[:, :2]
    d = d / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-9)
    return p.at(s)[:, [0, 2, 1]], np.stack([-d[:, 1], np.zeros(len(d)), d[:, 0]], 1)


def _tunnel_parts(p: TunnelProfile, hm_m: np.ndarray, g: Grid, floor: tuple[str | None, float],
                  wall: tuple[str | None, float]) -> list[Part]:
    if p.roof is None:
        return []
    t = p.tunnel
    s0, s1 = p.roof
    reach = max(g.cell * 1.6, 0.8)              # how far the portals go over the seam in the terrain
    a, b = max(s0 - reach, 0.0), min(s1 + reach, p.length)
    n = max(2, int((b - a) / 1.5) + 1)
    c, side = _frames(p, np.linspace(a, b, n))
    arch = _arch(t.width, t.height)
    m = len(arch)
    # one row of n vertices per arch point
    walls = np.concatenate([c + side * u + UP * h for u, h in arch])
    wf = np.concatenate([_strip(n, k * n, (k + 1) * n) for k in range(m - 1)])
    wf = _facing(walls, wf, c[0] + UP * t.height * 0.4 - walls[0])
    fl = np.concatenate([c - side * t.width / 2, c + side * t.width / 2]) + UP * 0.04
    parts = [box_part(floor[0], "rock", fl, _facing(fl, _strip(n, 0, n), UP), floor[1]),
             box_part(wall[0], "rock", walls, wf, wall[1])]
    near = _portal(p, a, min(s0 + reach, p.length), hm_m, g)
    far = _portal(p, b, max(s1 - reach, 0.0), hm_m, g)
    parts.append(box_part(wall[0], "rock", np.concatenate([near[0], far[0]]),
                          np.concatenate([near[1], far[1] + len(near[0])]), wall[1], flat=True))
    return parts


def _portal(p: TunnelProfile, front: float, back: float, hm_m: np.ndarray, g: Grid) -> tuple[np.ndarray, np.ndarray]:
    """A stone block around a mouth, open for the passage: front and back faces, top and sides."""
    t = p.tunnel
    c, side = _frames(p, np.array([front, back]))
    half = t.width / 2 + max(g.cell * 1.3, 0.6)
    W, H = g.doc.size
    spots = np.concatenate([c + side * k for k in (-half, 0, half)])
    ground = max(g.sample(hm_m, min(max(q[0], 0), W), min(max(q[2], 0), H)) for q in spots)
    top = max(float(c[:, 1].max()) + t.height + 0.4, ground + 0.3)
    arch = _arch(t.width, t.height)
    n = len(arch)
    vs, fs = [], []
    for k in (0, 1):
        # each point of the arch pairs with one on the block's outline, corners included
        frame = np.array([[-half, -1.0], [-half, top - c[k][1]], [half, top - c[k][1]], [half, -1.0]])
        run = _run(frame)
        at = np.linspace(0, run[-1], n)
        outer = np.stack([np.interp(at, run, frame[:, 0]), np.interp(at, run, frame[:, 1])], 1)
        for corner in (1, 2):
            outer[int(np.argmin(np.abs(at - run[corner])))] = frame[corner]
        ring = np.vstack([arch, outer])
        v = c[k] + side[k] * ring[:, :1] + UP * ring[:, 1:]
        vs.append(v)
        fs.append(_facing(v, _strip(n, 0, n), c[k] - c[1 - k]) + k * 2 * n)
    v = np.concatenate(vs)
    f = _strip(n, n, 3 * n)
    return v, np.concatenate([*fs, _facing(v, f, UP, n // 2)])


def _rock_id(doc: MapDoc) -> str | None:
    return next((m.id for m in doc.materials if m.id == "rock"),
                next((m.id for m in doc.materials if m.preset == "rock"), None))


def meshes(doc: MapDoc, v: Volumes, hm: np.ndarray, g: Grid) -> list[Volume]:
    """Meshes of every island, bridge and tunnel."""
    ids = {m.id: m for m in doc.materials}
    rock = _rock_id(doc)
    first = doc.materials[0].id if doc.materials else None
    wood = next((m.id for m in doc.materials if m.preset == "planks"), None)
    hm_m = hm * doc.terrain.height_scale

    def pick(mid: str | None, default: str | None, tiling: float = 4.0) -> tuple[str | None, float]:
        mid = mid if mid in ids else default
        return mid, ids[mid].tiling if mid in ids else tiling

    out = []
    for s in v.islands.values():
        i = s.island
        out.append(Volume(i.id, i.name or i.id, "island", i.layer,
                          _island_parts(s, pick(i.material, first), pick(i.side_material, rock))))
    for d in v.bridges.values():
        b = d.bridge
        out.append(Volume(b.id, b.name or b.id, "bridge", b.layer, _bridge_parts(d, pick(b.material, wood, 2.0))))
    for p in v.tunnels.values():
        t = p.tunnel
        wall = pick(t.wall_material, rock)
        parts = _tunnel_parts(p, hm_m, g, pick(t.material, wall[0]), wall)
        if parts:
            out.append(Volume(t.id, t.name or t.id, "tunnel", t.layer, parts))
    return out


def mouths(p: TunnelProfile) -> tuple[Point, Point]:
    return (float(p.line[0][0]), float(p.line[0][1])), (float(p.line[-1][0]), float(p.line[-1][1]))
