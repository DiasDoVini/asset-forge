"""The shape of a map: its outline seen from above and the body under the ground.

`Outline` says where the ground is: a circle, a triangle, a ring or a drawing made of closed lines (pieces and holes).
Its points are shares of the map's size (0..1), so changing the size scales the shape. `Body` says what is under the
ground: a thin plate, a solid block (a cube, or a cylinder under a circle), the root of a floating island, or nothing.

Everything goes through one array: `distance`, the meters from every sample of a height grid to the outline, positive
inside. The edge is the line where it is 0, and `cut` cuts any triangles along it, so the terrain, its walls, the sea and
the rivers all end at the same place. The meshes made from it are in `body.py`.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, field_validator
from scipy import ndimage

if TYPE_CHECKING:
    from .doc import MapDoc

Point = tuple[float, float]
MAX_RINGS = 400
MAX_RING_POINTS = 10_000

Shape = Literal["rectangle", "circle", "triangle", "polygon", "ring", "custom"]
SHAPES: dict[str, str] = {"rectangle": "Rectangle", "circle": "Circle", "triangle": "Triangle", "polygon": "Polygon",
                          "ring": "Ring", "custom": "Drawing"}
BodyKind = Literal["none", "plate", "block", "floating"]
BODIES: dict[str, str] = {"none": "Surface only", "plate": "Thin plate", "block": "Solid block", "floating": "Floating island"}


class Ring(BaseModel):
    """One closed line. A line inside another one is a hole, and one inside that hole is ground again."""

    model_config = ConfigDict(extra="ignore")
    points: list[Point] = Field(default_factory=list, max_length=MAX_RING_POINTS,
                                description="shares of the map's width and length (0..1)")
    smooth: bool = Field(False, description="curve through the points instead of straight sides")


class Outline(BaseModel):
    model_config = ConfigDict(extra="ignore")
    shape: Shape = "rectangle"
    sides: int = Field(6, ge=3, le=64, description="polygon: number of sides")
    angle: float = Field(0.0, description="triangle, polygon: degrees clockwise")
    hole: float = Field(0.5, ge=0.05, le=0.95, description="ring: size of the hole, as a share of the whole")
    rings: list[Ring] = Field(default_factory=list, max_length=MAX_RINGS, description="custom: pieces and holes")
    source: str = Field("", max_length=300, description="where a drawing came from (a file, an asset, a catalog entry)")

    @field_validator("rings")
    @classmethod
    def _finite(cls, v: list[Ring]) -> list[Ring]:
        if any(not (math.isfinite(x) and math.isfinite(y) and abs(x) < 100 and abs(y) < 100) for r in v for x, y in r.points):
            raise ValueError("outline points must be shares of the map size (0..1)")
        return v


class Body(BaseModel):
    """What is under the ground, and what is around the map."""

    model_config = ConfigDict(extra="ignore")
    kind: BodyKind = "block"
    thickness: float | None = Field(None, gt=0, le=16384, description="meters from the mean height of the edge down (plate: "
                                                                      "under the ground everywhere); empty = by size")
    material: str | None = Field(None, description="material id of the walls; empty = a cut of the ground: topsoil, earth, rock")
    bottom_material: str | None = Field(None, description="material id of the bottom; empty = like the walls (rock under a cut of the ground)")
    around: Literal["void", "water"] = Field("void", description="water: the sea goes on past the edge")
    spill: bool = Field(True, description="rivers fall off the edge as a waterfall")


# ---------------------------------------------------------------- lines

def shaped(doc: "MapDoc") -> bool:
    """The map is more than a plain rectangular sheet: it has an outline or a body."""
    return doc.outline is not None or doc.body is not None


def body_of(doc: "MapDoc") -> Body:
    return doc.body or Body(kind="none")


def thickness_of(doc: "MapDoc") -> float:
    b = body_of(doc)
    if b.thickness:
        return b.thickness
    side = min(doc.size)
    return {"plate": max(0.5, side * 0.01), "floating": max(4.0, side * 0.35)}.get(b.kind, max(3.0, side * 0.12))


def _unit(n: int, angle: float) -> np.ndarray:
    a = np.radians(np.arange(n) * 360 / n - 90 + angle)
    return np.stack([np.cos(a), np.sin(a)], 1)


def natural_ratio(o: Outline) -> float:
    """Width divided by length that keeps the shape regular (drawings: 1, they fill whatever size they are given)."""
    if o.shape not in ("triangle", "polygon"):
        return 1.0
    w, h = np.ptp(_unit(3 if o.shape == "triangle" else o.sides, o.angle), axis=0)
    return float(w / h)


def shares(o: Outline, points: int = 256) -> list[np.ndarray]:
    """The closed lines of an outline in shares of the map size, curves as many short sides."""
    if o.shape == "rectangle":
        return [np.array([(0, 0), (1, 0), (1, 1), (0, 1)], np.float64)]
    if o.shape in ("circle", "ring"):
        c = _unit(points, 0) / 2
        return [c + 0.5] if o.shape == "circle" else [c + 0.5, c * o.hole + 0.5]
    if o.shape in ("triangle", "polygon"):
        p = _unit(3 if o.shape == "triangle" else o.sides, o.angle)
        lo, hi = p.min(0), p.max(0)
        return [(p - lo) / (hi - lo)]              # fills the size given
    from .geometry import catmull_rom

    out = []
    for r in o.rings:
        a = np.asarray(r.points, np.float64).reshape(-1, 2)
        if r.smooth and len(a) >= 3:
            # the curve is stepped by meters: work on a map of 1000 of them
            span = max(1e-6, float(np.ptp(a, axis=0).max()))
            a = np.asarray(catmull_rom([tuple(q) for q in a * 1000], closed=True, step=max(1.0, span * 1000 / points)))[:-1] / 1000
        if len(a) >= 3:
            out.append(a)
    return out


def lines(doc: "MapDoc") -> list[np.ndarray]:
    """The closed lines of the map in meters. Even-odd: a line inside another one is a hole."""
    w, h = doc.size
    return [r * (w, h) for r in shares(doc.outline or Outline(), int(np.clip(math.pi * max(w, h), 128, 1440)))]


def simplify_line(line: np.ndarray, tolerance: float, fixed: tuple[int, ...] = ()) -> np.ndarray:
    """Douglas-Peucker: fewer points, none of the dropped ones farther than `tolerance`. `fixed`: points that stay."""
    c = np.asarray(line, np.float64)
    marks = sorted({0, len(c) - 1, *fixed})
    keep = np.zeros(len(c), bool)
    keep[marks] = True
    todo = list(zip(marks, marks[1:]))
    while todo:
        i, j = todo.pop()
        if j - i < 2:
            continue
        p, d = c[i + 1:j] - c[i], c[j] - c[i]
        t = np.clip((p @ d) / max(float(d @ d), 1e-18), 0, 1)
        dist = np.hypot(*(p - t[:, None] * d).T)
        k = int(np.argmax(dist))
        if dist[k] > tolerance:
            keep[i + 1 + k] = True
            todo += [(i, i + 1 + k), (i + 1 + k, j)]
    return c[keep]


def simplify(ring: np.ndarray, tolerance: float) -> np.ndarray:
    """`simplify_line` for a closed line, split at the point farthest from the first."""
    a = np.asarray(ring, np.float64)
    if len(a) <= 4 or tolerance <= 0:
        return a
    out = simplify_line(np.vstack([a, a[:1]]), tolerance, (int(np.argmax(np.hypot(*(a - a[0]).T))),))[:-1]
    return out if len(out) >= 3 else a


def ring_area(ring: np.ndarray) -> float:
    x, y = np.asarray(ring, np.float64).T
    return float(abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2)


# ---------------------------------------------------------------- distance to the outline

def raster(rings: list[np.ndarray], rows: int, cols: int, dx: float, dy: float) -> np.ndarray:
    """Which samples lie inside (even-odd). The cost grows with the rows each side crosses, not with sides × samples."""
    flips = np.zeros((rows, cols + 1), np.int32)
    for ring in rings:
        a = ring / (dx, dy)
        b = np.roll(a, -1, 0)
        up = a[:, 1] > b[:, 1]
        p, q = np.where(up[:, None], b, a), np.where(up[:, None], a, b)
        r0 = np.clip(np.ceil(p[:, 1]), 0, rows).astype(np.int64)       # rows with p.y <= y < q.y
        r1 = np.clip(np.ceil(q[:, 1]), 0, rows).astype(np.int64)
        n = np.maximum(r1 - r0, 0)
        if not n.sum():
            continue
        side = np.repeat(np.arange(len(a)), n)
        r = r0[side] + np.arange(len(side)) - np.repeat(np.cumsum(n) - n, n)
        t = (r - p[side, 1]) / (q[side, 1] - p[side, 1])
        c = np.clip(np.ceil(p[side, 0] + (q[side, 0] - p[side, 0]) * t), 0, cols).astype(np.int64)
        np.add.at(flips, (r, c), 1)
    return np.cumsum(flips, 1)[:, :cols] % 2 == 1


def _exact(rings: list[np.ndarray], x: np.ndarray, y: np.ndarray, step: float) -> np.ndarray:
    """Meters from points close to the outline to its nearest side."""
    from scipy.spatial import cKDTree

    samples, owner, starts, ends, before = [], [], [], [], []
    base = 0
    for ring in rings:
        nxt = np.roll(ring, -1, 0)
        n = np.maximum(1, np.ceil(np.hypot(*(nxt - ring).T) / step)).astype(np.int64)
        side = np.repeat(np.arange(len(ring)), n)
        t = (np.arange(len(side)) - np.repeat(np.cumsum(n) - n, n)) / n[side]
        samples.append(ring[side] + (nxt - ring)[side] * t[:, None])
        owner.append(side + base)
        starts.append(ring)
        ends.append(nxt)
        before.append(np.roll(np.arange(len(ring)), 1) + base)
        base += len(ring)
    a, b, prev = np.concatenate(starts), np.concatenate(ends), np.concatenate(before)
    pts, own = np.concatenate(samples), np.concatenate(owner)
    q = np.stack([x, y], 1)
    _, near = cKDTree(pts).query(q, k=min(3, len(pts)))
    best = np.full(len(q), np.inf)
    for near_k in near.reshape(len(q), -1).T:
        for s in (own[near_k], prev[own[near_k]]):
            ab, ap = b[s] - a[s], q - a[s]
            t = np.clip((ap * ab).sum(1) / np.maximum((ab ** 2).sum(1), 1e-18), 0, 1)
            best = np.minimum(best, np.hypot(*(ap - ab * t[:, None]).T))
    return best


@lru_cache(maxsize=24)
def _distance(key: str, size: Point, rows: int, cols: int) -> np.ndarray:
    from .doc import MapDoc

    w, h = size
    dx, dy = w / (cols - 1), h / (rows - 1)
    o = Outline.model_validate_json(key)
    x, y = np.linspace(0, w, cols), np.linspace(0, h, rows)[:, None]
    box = np.minimum(np.minimum(x, w - x), np.minimum(y, h - y)).astype(np.float32)
    if o.shape == "rectangle":
        out = box
    else:
        rings = lines(MapDoc.model_construct(size=size, outline=o))
        inside = raster(rings, rows, cols, dx, dy)
        if not inside.any():
            out = np.full((rows, cols), -max(w, h), np.float32)
        else:
            out = ndimage.distance_transform_edt(inside, sampling=(dy, dx)).astype(np.float32)
            if not inside.all():
                out -= ndimage.distance_transform_edt(~inside, sampling=(dy, dx)).astype(np.float32)
            cell = max(dx, dy)
            r, c = np.nonzero(np.abs(out) < cell * 3)
            d = _exact(rings, c * dx, r * dy, cell / 2)
            d[d < cell * 1e-3] = 0                 # on the line: the triangle is not cut into slivers
            out[r, c] = np.where(inside[r, c], d, -d)
            out = np.minimum(out, box)             # the rectangle ends the ground too
    out.setflags(write=False)
    return out


def distance(doc: "MapDoc", rows: int, cols: int) -> np.ndarray:
    """Meters from every sample to the outline (rows×cols, corners on the map's corners): positive inside, 0 on it."""
    o = doc.outline or Outline()
    plain = {"source": ""} if o.shape == "custom" else {"source": "", "rings": []}
    return _distance(o.model_copy(update=plain).model_dump_json(), tuple(doc.size), rows, cols)


def sampled(d: np.ndarray, size: Point, x, y) -> np.ndarray:
    """A `distance` array at any points (meters), beyond the rectangle too."""
    x, y = np.atleast_1d(np.asarray(x, np.float64)), np.atleast_1d(np.asarray(y, np.float64))
    W, H = size
    box = np.minimum(np.minimum(x, W - x), np.minimum(y, H - y))
    at = ndimage.map_coordinates(d, [y / H * (d.shape[0] - 1), x / W * (d.shape[1] - 1)], order=1, mode="nearest")
    return np.where(box < 0, np.minimum(at, box), at)


def _coarse(doc: "MapDoc", n: int = 513) -> np.ndarray:
    w, h = doc.size
    shape = (max(2, round((n - 1) * h / w) + 1), n) if w >= h else (n, max(2, round((n - 1) * w / h) + 1))
    return distance(doc, *shape)


def edge_distance(doc: "MapDoc", x, y) -> np.ndarray:
    """Meters from points to the outline, positive inside."""
    return sampled(_coarse(doc), doc.size, x, y)


def contains(doc: "MapDoc", x: float, y: float, margin: float = 0.0) -> bool:
    """The point is on the ground, at least `margin` meters from its edge."""
    return bool(edge_distance(doc, x, y)[0] >= margin)


def area(doc: "MapDoc") -> float:
    """Square meters of ground, without the holes."""
    if doc.outline is None or doc.outline.shape == "rectangle":
        return float(doc.size[0] * doc.size[1])
    d = _coarse(doc)
    cell = max(doc.size) / (max(d.shape) - 1)
    return float(np.trapezoid(np.trapezoid(np.clip(d / cell + 0.5, 0, 1), dx=1, axis=0), dx=1)
                 / ((d.shape[0] - 1) * (d.shape[1] - 1)) * doc.size[0] * doc.size[1])


def pieces(doc: "MapDoc") -> int:
    return int(ndimage.label(_coarse(doc, 257) >= 0)[1])


# ---------------------------------------------------------------- cutting triangles along the outline

@dataclass
class Cut:
    """Triangles cut along the outline. New vertices go after the old ones: the i-th is old[a[i]] * (1 - t[i]) +
    old[b[i]] * t[i]."""

    faces: np.ndarray              # M×3
    a: np.ndarray
    b: np.ndarray
    t: np.ndarray

    def extend(self, values: np.ndarray) -> np.ndarray:
        """A per-vertex array with the new vertices added."""
        v = np.asarray(values)
        t = self.t.reshape(-1, *([1] * (v.ndim - 1)))
        return np.concatenate([v, (v[self.a] * (1 - t) + v[self.b] * t).astype(v.dtype)])


def cut(faces: np.ndarray, d: np.ndarray) -> Cut:
    """Keeps what lies inside of triangles whose vertices are `d` meters from the outline."""
    faces = np.asarray(faces, np.int64)
    d = np.asarray(d, np.float64).ravel()
    n = len(d)
    into = d >= 0
    count = into[faces].sum(1)
    lo: list[np.ndarray] = []
    hi: list[np.ndarray] = []

    def turned(k: int, want: bool) -> np.ndarray:
        """The triangles with k corners inside, turned so that the odd one out comes first."""
        f = faces[count == k]
        first = np.argmax(into[f] == want, 1)
        return np.stack([f[np.arange(len(f)), (first + i) % 3] for i in range(3)], 1)

    def crossing(p: np.ndarray, q: np.ndarray) -> np.ndarray:
        """Provisional index of the vertex on the side p-q (sorted, so both triangles of a side share it)."""
        at = n + sum(len(v) for v in lo)
        lo.append(np.minimum(p, q))
        hi.append(np.maximum(p, q))
        return np.arange(at, at + len(p))

    one, two = turned(1, True), turned(2, False)
    e1, e2 = crossing(one[:, 0], one[:, 1]), crossing(one[:, 0], one[:, 2])
    parts = [np.stack([one[:, 0], e1, e2], 1)]
    e1, e2 = crossing(two[:, 0], two[:, 1]), crossing(two[:, 0], two[:, 2])
    parts += [np.stack([e1, two[:, 1], two[:, 2]], 1), np.stack([e1, two[:, 2], e2], 1)]
    f = np.concatenate(parts)
    a, b = np.concatenate(lo), np.concatenate(hi)
    if len(a):
        _, first, inv = np.unique(a * n + b, return_index=True, return_inverse=True)
        a, b = a[first], b[first]
        f = np.where(f >= n, n + inv.reshape(-1)[np.maximum(f - n, 0)], f)
    t = d[a] / np.where(d[a] == d[b], 1, d[a] - d[b])
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
    return Cut(np.concatenate([faces[count == 3], f]).astype(np.int64), a, b, np.clip(t, 0, 1))


def grid_faces(rows: int, cols: int, keep: np.ndarray | None = None) -> np.ndarray:
    """Two triangles per cell, counter-clockwise from above. `keep`: (rows-1)×(cols-1) cells to use."""
    i = np.arange(rows * cols).reshape(rows, cols)
    a, b, c, d = i[:-1, :-1], i[:-1, 1:], i[1:, :-1], i[1:, 1:]
    k = np.ones(a.shape, bool) if keep is None else keep
    return np.concatenate([np.stack([a, c, b], -1)[k], np.stack([b, c, d], -1)[k]])


def border(faces: np.ndarray) -> np.ndarray:
    """Sides that belong to one triangle only, in its direction (E×2)."""
    e = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    n = int(e.max(initial=0)) + 1
    return e[~np.isin(e[:, 0] * n + e[:, 1], e[:, 1] * n + e[:, 0])]


def compact(faces: np.ndarray, *arrays: np.ndarray) -> tuple[np.ndarray, ...]:
    """(faces, arrays) without the vertices no triangle uses."""
    used, inv = np.unique(faces, return_inverse=True)
    return (inv.reshape(-1, 3), *(a[used] for a in arrays))


def flat_faces(rows: int, cols: int, d: np.ndarray, only: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """(x, y in samples; faces) of a level surface inside the outline, with one quad per run of whole cells in a row."""
    inside = d >= 0
    full = inside[:-1, :-1] & inside[:-1, 1:] & inside[1:, :-1] & inside[1:, 1:]
    some = inside[:-1, :-1] | inside[:-1, 1:] | inside[1:, :-1] | inside[1:, 1:]
    if only is not None:
        full, some = full & only, some & only
    e = np.diff(np.pad(full, ((0, 0), (1, 1))).astype(np.int8), axis=1)
    r, c0 = np.nonzero(e == 1)
    _, c1 = np.nonzero(e == -1)
    quads = np.stack([np.stack(v, -1) for v in ((c0, r), (c1, r), (c0, r + 1), (c1, r + 1))], 1).reshape(-1, 2).astype(np.float64)
    o = np.arange(len(r))[:, None] * 4
    whole = np.concatenate([o + [0, 2, 1], o + [1, 2, 3]])
    k = cut(grid_faces(rows, cols, some & ~full), d)
    yy, xx = np.divmod(np.arange(rows * cols), cols)
    f, v = compact(k.faces, k.extend(np.stack([xx, yy], 1).astype(np.float64)))
    return np.concatenate([quads, v]), np.concatenate([whole, f + len(quads)])


# ---------------------------------------------------------------- what stands outside, numbers

def left_out(doc: "MapDoc") -> dict[str, list[str]]:
    """Names of what stands (partly) outside the outline: objects, paths that are walked on, tunnels. Rivers and walls
    are cut at the edge."""
    from .geometry import path_points

    out: dict[str, list[str]] = {}

    def add(kind: str, items: list[Any], points) -> None:
        for i in items:
            pts = np.asarray(points(i), np.float64).reshape(-1, 2)
            if len(pts) and edge_distance(doc, pts[:, 0], pts[:, 1]).min() < -0.05:
                out.setdefault(kind, []).append(i.name or i.id)

    floating = {i.id for i in [*doc.islands, *doc.bridges]}
    add("objects", [o for o in doc.objects if o.on not in floating], lambda o: [(o.x, o.y)])
    add("paths", [p for p in doc.paths if p.kind in ("lane", "road", "trail") and len(p.points) >= 2], path_points)
    add("tunnels", doc.tunnels, lambda t: t.points)
    return out


def stats(doc: "MapDoc") -> dict[str, Any]:
    o, b = doc.outline or Outline(), body_of(doc)
    return {"shape": o.shape, "area_m2": round(area(doc), 1), "pieces": pieces(doc), "body": b.kind,
            "thickness_m": None if b.kind == "none" else round(thickness_of(doc), 2), "around": b.around}


def described() -> dict[str, Any]:
    """Shapes and bodies for the catalog."""
    return {"shapes": [{"id": k, "title": v} for k, v in SHAPES.items()],
            "bodies": [{"id": k, "title": v} for k, v in BODIES.items()]}
