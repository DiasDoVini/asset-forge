"""Rivers, waterfalls and lakes: how the water lies in the terrain, the bed dug for it, and its meshes.

Water never stands above its banks: the surface of a river follows the lowest ground across it, `bank` meters under it,
and only goes down along the flow. Where the ground falls steeply, or a section asks for a `drop`, the surface steps
down in one place and that is a waterfall. The bed lies `carve` meters (the section's `depth`) under the surface.

A river flows from its higher end to its lower one; on level ground, from its first point to its last.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy import ndimage

from .doc import MapDoc, MapPath, Material, Region
from .geometry import Grid, path_points
from .volumes import Part, _facing, _normals, _strip

RIVERS = ("river", "stream")
DEFAULT_DEPTH = {"river": 1.5, "stream": 0.6}
MIN_FALL = 0.5                     # meters; smaller steps are just rapids
FALL_SLOPE = 1.0                   # meters down per meter along: steeper water falls
SEA_GAP = 0.03                     # a river reaching the sea ends just under it
FORD_DEPTH = 0.2
WATER_ID, FALL_ID = "_water", "_fall"


@dataclass
class Fall:
    x: float
    y: float
    dx: float                      # flow direction (unit)
    dy: float
    width: float
    top: float                     # meters
    bottom: float

    @property
    def height(self) -> float:
        return self.top - self.bottom


@dataclass
class River:
    path: MapPath
    line: np.ndarray               # n×2 meters, going downstream
    s: np.ndarray                  # meters along
    half: np.ndarray
    depth: np.ndarray
    level: np.ndarray              # meters, never rises
    falls: list[int]               # sample where the lower water begins
    missing: float                 # meters of depth or drop that do not fit above the lowest point of the map
    reversed: bool

    def fall(self, i: int) -> Fall:
        d = self.line[i] - self.line[i - 1]
        d = d / max(float(np.linalg.norm(d)), 1e-9)
        return Fall(float(self.line[i][0]), float(self.line[i][1]), float(d[0]), float(d[1]),
                    float(self.half[i - 1] * 2), float(self.level[i - 1]), float(self.level[i]))


@dataclass
class Lake:
    region: Region
    level: float
    mask: np.ndarray
    missing: float


@dataclass
class Water:
    """The water of a map. `surface` is NaN where there is none; the sea (`terrain.water_level`) is not in it."""

    surface: np.ndarray
    cover: np.ndarray              # 0..1, soft at the shore
    rivers: dict[str, River] = field(default_factory=dict)
    lakes: dict[str, Lake] = field(default_factory=dict)
    edge: dict[str, np.ndarray] = field(default_factory=dict)      # path id -> meters outside the river (< 0 inside)

    @property
    def falls(self) -> list[Fall]:
        return [r.fall(i) for r in self.rivers.values() for i in r.falls]


def _sample(a: np.ndarray, g: Grid, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    return ndimage.map_coordinates(a, [np.clip(y / g.dy, 0, g.rows - 1), np.clip(x / g.dx, 0, g.cols - 1)], order=1)


def _resample(pts: np.ndarray, step: float) -> tuple[np.ndarray, np.ndarray]:
    pts = pts[np.r_[True, np.any(np.diff(pts, axis=0) != 0, axis=1)]]
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    n = int(np.clip(np.ceil(s[-1] / step), 2, 4000)) + 1
    t = np.linspace(0, s[-1], n)
    return np.stack([np.interp(t, s, pts[:, 0]), np.interp(t, s, pts[:, 1])], 1), t


def _sides(line: np.ndarray) -> np.ndarray:
    d = np.gradient(line, axis=0)
    d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-9)
    return np.stack([-d[:, 1], d[:, 0]], 1)


def river_profile(p: MapPath, hm_m: np.ndarray, g: Grid, sea: float | None = None,
                  above: np.ndarray | None = None) -> River | None:
    """Width, depth and water level along a river. `above`: the water already there (a tributary falls into it)."""
    raw = np.asarray(path_points(p), np.float64).reshape(-1, 2)
    if len(raw) < 2 or not np.any(raw != raw[0]):
        return None
    line, s = _resample(raw, float(np.clip(g.cell, 0.5, 2.0)))
    n, length = len(line), float(s[-1])
    if length <= 0:
        return None
    step = s[1]
    at = s / length
    base_depth = p.carve or DEFAULT_DEPTH.get(p.kind, 1.5)
    half, depth = np.full(n, p.width / 2), np.full(n, base_depth)
    drops: list[tuple[int, float]] = []
    for sec in sorted(p.sections, key=lambda q: q.at):
        i = int(np.searchsorted(at, sec.at))
        if sec.width is not None:
            half[i:] = sec.width / 2
        else:
            half[i:] = p.width / 2
        depth[i:] = sec.depth if sec.depth is not None else base_depth
        if sec.drop > 0:
            drops.append((i, sec.drop))
    blend = max(1.0, p.width * 0.35 / step)
    half = ndimage.gaussian_filter1d(half, blend, mode="nearest")
    depth = ndimage.gaussian_filter1d(depth, blend, mode="nearest")

    side = _sides(line)
    ground = np.stack([_sample(hm_m, g, *(line + side * (half * k)[:, None]).T) for k in (-1, -0.5, 0, 0.5, 1)]).min(0)
    want = ground - p.bank
    if above is not None:
        c = np.clip(np.round(line / [g.dx, g.dy]).astype(int), 0, [g.cols - 1, g.rows - 1])
        other = above[c[:, 1], c[:, 0]]
        want = np.where(np.isnan(other), want, np.minimum(want, other))
    k = max(1, n // 10)
    ends = [float(want[i]) if above is not None and not np.isnan(other[i]) else float(want[part].mean())
            for i, part in ((0, slice(k)), (-1, slice(-k, None)))]
    flip = ends[1] - ends[0] > 0.25
    if flip:
        line, half, depth, want = line[::-1], half[::-1], depth[::-1], want[::-1]
        drops = [(n - i, d) for i, d in drops]
    level = np.minimum.accumulate(want)
    # steep water gathers into one fall at the top of the slope
    falls: list[int] = []
    steep = -np.diff(level) > FALL_SLOPE * step
    i = 0
    while i < n - 1:
        if not steep[i]:
            i += 1
            continue
        j = i
        while j < n - 1 and steep[j]:
            j += 1
        if level[i] - level[j] >= MIN_FALL:
            level[i + 1:j + 1] = level[j]
            falls.append(i + 1)
        i = j
    for i, drop in sorted(drops):
        i = int(np.clip(i, 1, n - 1))
        near = [f for f in falls if abs(f - i) * step <= max(3.0, p.width)]
        i = near[0] if near else i           # a cliff there already is the fall
        level[i:] = np.minimum(level[i:], level[i - 1] - drop)
        if not near:
            falls.append(i)
    ideal = level - depth
    floor = 0.05
    missing = max(0.0, floor - float(ideal.min()))
    level = np.maximum(level, floor + 0.1)
    if sea is not None:
        level = np.maximum(level, sea - SEA_GAP)
    level = np.minimum.accumulate(level)
    depth = np.minimum(depth, level - floor)
    falls = sorted({f for f in falls if level[f - 1] - level[f] >= MIN_FALL * 0.5})
    for f in falls:                          # a pool where the water lands
        j = min(n, f + max(2, int(half[f] * 2.5 / step)))
        pool = 1 + 0.6 * np.sin(np.linspace(0.25, 1, j - f) * np.pi)
        depth[f:j] = np.minimum(depth[f:j] * pool, level[f:j] - floor)
    return River(p, line.copy(), s, half.copy(), depth.copy(), level, falls, round(missing, 3), flip)


def _dig_river(r: River, hm_m: np.ndarray, g: Grid, w: Water) -> None:
    side = _sides(r.line)
    top = np.stack([_sample(hm_m, g, *(r.line + side * (np.sign(k) * r.half + k)[:, None]).T)
                    for k in (-9, -5, -2, 0, 2, 5, 9)]).max(0)
    rise = float(np.clip((top - r.level).max() + 2, 1, 80))
    reach = float(r.half.max()) + 1.5 + rise / 2.5
    band = g.band([tuple(q) for q in r.line], 0.0, reach)
    if band is None:
        return
    box, dist, frac = band
    s = frac * r.s[-1]
    i = np.clip(np.round(s / r.s[1]).astype(int), 0, len(r.s) - 1)
    half, level = np.interp(s, r.s, r.half), r.level[i]
    depth = r.depth[i]
    out = dist - half
    bed = level - depth * (1 - np.clip(dist / np.maximum(half, 1e-6), 0, 1) ** 3)
    bank = level + np.where(out < 1.5, out * 0.5, 0.75 + (out - 1.5) * 2.5)
    hm_m[box] = np.minimum(hm_m[box], np.where(out <= 0, bed, bank))
    inside = out <= 0
    surf = w.surface[box]
    surf[inside] = np.fmin(surf[inside], level[inside])
    w.cover[box] = np.maximum(w.cover[box], np.clip(0.5 - out / g.cell, 0, 1))
    edge = np.full(g.shape, np.inf, np.float32)
    edge[box] = out
    w.edge[r.path.id] = edge


def _dig_lake(r: Region, hm_m: np.ndarray, g: Grid, w: Water, sea: float | None) -> None:
    mask = g.region_hard(r)
    if not mask.any():
        return
    ring = ndimage.binary_dilation(mask, iterations=1) & ~mask
    shore = float(hm_m[ring].min()) if ring.any() else float(hm_m[mask].max())
    ideal = shore - r.bank
    level = max(ideal, 0.15)
    if sea is not None:
        level = max(level, sea - SEA_GAP)
    depth = min(r.depth, level - 0.05)
    cell = (g.dy, g.dx)
    inside = ndimage.distance_transform_edt(mask, sampling=cell)
    outside = ndimage.distance_transform_edt(~mask, sampling=cell)
    t = np.clip(inside / max(1.0, depth * 1.5), 0, 1)
    bed = level - depth * t * t * (3 - 2 * t)
    near = outside < r.bank * 2 + 1.5
    hm_m[mask] = np.minimum(hm_m, bed)[mask]
    rim = near & ~mask
    hm_m[rim] = np.minimum(hm_m, level + outside * 0.5)[rim]
    w.surface[mask] = np.fmin(w.surface[mask], level)
    w.cover[:] = np.maximum(w.cover, np.where(mask, 1.0, np.clip(1 - outside / g.cell, 0, 1) * 0.5))
    w.lakes[r.id] = Lake(r, level, mask, round(max(0.0, r.depth - (ideal - 0.05)), 3))


def dig(doc: MapDoc, hm: np.ndarray, g: Grid) -> tuple[np.ndarray, Water]:
    """The terrain (0..1) with the beds of its rivers and lakes, and their water."""
    w = Water(np.full(g.shape, np.nan, np.float32), np.zeros(g.shape, np.float32))
    lakes = [r for r in doc.regions if r.kind == "water" and len(r.polygon) >= 3]
    rivers = [p for p in doc.paths if p.kind in RIVERS and len(p.points) >= 2]
    if not lakes and not rivers:
        return hm, w
    scale = max(doc.terrain.height_scale, 1e-3)
    sea = None if doc.terrain.water_level is None else doc.terrain.water_level * scale
    dry = hm * scale
    out = dry.copy()
    for r in lakes:
        _dig_lake(r, out, g, w, sea)
    for p in rivers:
        r = river_profile(p, dry, g, sea, w.surface)
        if r is not None:
            w.rivers[p.id] = r
            _dig_river(r, out, g, w)
    return np.clip(out / scale, 0, 1).astype(np.float32), w


# ---------------------------------------------------------------- looks

def looks(doc: MapDoc) -> dict[str, Material]:
    """The materials the water uses, by id: the map's own and the two built in (still or running water, and falls)."""
    out = {m.id: m for m in doc.materials}
    out.setdefault(WATER_ID, Material(id=WATER_ID, name="Water", preset="water", color=doc.look.water_color, tiling=6,
                                      roughness=0.08))
    out.setdefault(FALL_ID, Material(id=FALL_ID, name="Waterfall", preset="waterfall", tiling=3, roughness=0.3))
    return out


# ---------------------------------------------------------------- meshes

@dataclass
class Body:
    """One river or lake. Every part has its v coordinate growing along the flow: scrolling it moves the water."""

    id: str
    name: str
    kind: str                      # "river" | "lake"
    layer: str
    opacity: float
    flow: float                    # meters per second
    parts: list[Part]


def _part(material: str, role: str, v: np.ndarray, uv: np.ndarray, f: np.ndarray, up: bool = True) -> Part:
    v = v.astype(np.float32)
    if up:
        f = _facing(v, f, np.array([0.0, 1.0, 0.0]), len(f) // 2)
    return Part(material, role, v, _normals(v, f).astype(np.float32), uv.astype(np.float32), f.astype(np.int32))


def _river_body(r: River, g: Grid, mats: dict[str, Material]) -> Body:
    p = r.path
    mid = p.water_material if p.water_material in mats else WATER_ID
    fall_id = mid if mats[mid].preset == "lava" else FALL_ID
    tile, fall_tile = mats[mid].tiling, mats[fall_id].tiling
    side = _sides(r.line)
    k = np.linspace(-1, 1, 5)
    parts = []
    cuts = [0, *r.falls, len(r.s) - 1]
    for a, b in zip(cuts, cuts[1:]):
        idx = np.arange(a, b + 1)
        if len(idx) < 2:
            continue
        h = r.level[idx].copy()
        if b in r.falls:
            h[-1] = r.level[b - 1]             # reaches the lip
        w = r.half[idx] + 0.4
        xz = r.line[idx][:, None] + side[idx][:, None] * (w[:, None] * k)[..., None]
        v = np.stack([xz[..., 0], np.repeat(h[:, None], 5, 1), xz[..., 1]], -1).reshape(-1, 3)
        uv = np.stack([w[:, None] * k, np.repeat(r.s[idx][:, None], 5, 1)], -1).reshape(-1, 2) / tile
        f = np.concatenate([_strip(5, j * 5, (j + 1) * 5) for j in range(len(idx) - 1)])
        parts.append(_part(mid, "water", v, uv, f))
    for i in r.falls:
        fall = r.fall(i)
        out = np.array([fall.dx, fall.dy])
        across = np.array([-fall.dy, fall.dx])
        throw = g.cell * 0.9 + 0.3 * np.sqrt(fall.height)
        t = np.linspace(0, 1, 9)
        x = np.r_[t * throw, throw + min(1.5, 0.6 + fall.height * 0.2)]          # and a little foam where it lands
        y = np.r_[fall.top - fall.height * t ** 2 + 0.02, fall.bottom + 0.03]
        run = np.r_[0, np.cumsum(np.hypot(np.diff(x), np.diff(y)))]
        w = fall.width / 2 + 0.15
        xz = r.line[i] + x[:, None, None] * out + (w * k)[None, :, None] * across
        v = np.stack([xz[..., 0], np.repeat(y[:, None], 5, 1), xz[..., 1]], -1).reshape(-1, 3)
        uv = np.stack([np.repeat((w * k)[None], len(x), 0), np.repeat(run[:, None], 5, 1)], -1).reshape(-1, 2) / fall_tile
        f = np.concatenate([_strip(5, j * 5, (j + 1) * 5) for j in range(len(x) - 1)])
        parts.append(_part(fall_id, "fall", v, uv, f))
    return Body(p.id, p.name or p.id, "river", p.layer, p.water_opacity, p.flow, parts)


def _lake_body(k: Lake, g: Grid, mats: dict[str, Material]) -> Body:
    r = k.region
    mid = r.water_material if r.water_material in mats else WATER_ID
    m = ndimage.binary_dilation(k.mask)
    cells = m[:-1, :-1] | m[1:, :-1] | m[:-1, 1:] | m[1:, 1:]
    quads = []
    for row in np.flatnonzero(cells.any(1)):        # one quad per run of cells: the surface is flat
        edge = np.flatnonzero(np.diff(np.r_[0, cells[row].astype(np.int8), 0]))
        quads += [(row, a, b) for a, b in edge.reshape(-1, 2)]
    q = np.array(quads, np.float64)
    x0, x1, z0, z1 = q[:, 1] * g.dx, q[:, 2] * g.dx, q[:, 0] * g.dy, (q[:, 0] + 1) * g.dy
    y = np.full(len(q), k.level)
    v = np.stack([np.stack(c, -1) for c in ((x0, y, z0), (x1, y, z0), (x0, y, z1), (x1, y, z1))], 1).reshape(-1, 3)
    o = np.arange(len(q))[:, None] * 4
    f = np.concatenate([o + [0, 2, 1], o + [1, 2, 3]])
    return Body(r.id, r.name or r.id, "lake", r.layer, r.water_opacity, 0.15,
                [_part(mid, "water", v, v[:, [0, 2]] / mats[mid].tiling, f)])


def bodies(doc: MapDoc, w: Water, g: Grid) -> list[Body]:
    mats = looks(doc)
    return [_lake_body(k, g, mats) for k in w.lakes.values()] + [_river_body(r, g, mats) for r in w.rivers.values()]
