"""Puts maps and shapes together: moves a document inside its rectangle, changes the shape of an existing map, and lays out
a template on a map of any shape.

A layout template works on a square. There are two ways to give it a shape:

- templates that look at the terrain first (`Template.outline`: battle royale, open world, dungeon, blank, island) get the
  shape and spread over it;
- the others have a drawn layout. The largest square whose roads, objects and bases all fall on the ground is looked for,
  and the layout goes there, at a size that is still playable; when there is none, `DoesNotFit` says what size would do.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Literal

import numpy as np

from forge_core.i18n import tr

from . import outline as ol
from .doc import MapDoc, Material, TileLayer
from .geometry import path_points
from .kinds import kind
from .outline import Body, Outline, Ring

if TYPE_CHECKING:
    from .template_base import Template, TemplateParams
    from .themes import Theme

Keep = Literal["place", "stretch"]
WAYS = ("lane", "road", "trail")


class DoesNotFit(ValueError):
    pass


# ---------------------------------------------------------------- moving a document

def move(doc: MapDoc, size: tuple[float, float], scale: tuple[float, float] = (1.0, 1.0),
         shift: tuple[float, float] = (0.0, 0.0)) -> MapDoc:
    """The document on a rectangle of `size` meters, with everything on it at p * scale + shift. The generated hills come
    along: their frame is kept in `terrain.canvas`."""
    d = doc.model_copy(deep=True)
    (kx, ky), (ox, oy) = scale, shift
    k = math.sqrt(kx * ky)

    def at(x: float, y: float) -> tuple[float, float]:
        return round(x * kx + ox, 3), round(y * ky + oy, 3)

    W, H = d.size
    x0, y0, cw, ch = d.terrain.canvas or (0.0, 0.0, W, H)
    whole = shift == (0.0, 0.0) and abs(W * kx - size[0]) < 1e-6 and abs(H * ky - size[1]) < 1e-6 and not d.terrain.canvas
    d.terrain.canvas = None if whole else (*at(x0, y0), cw * kx, ch * ky)
    d.terrain.feature_size *= k
    for op in d.terrain.ops:
        op.points = [at(*q) for q in op.points]
        op.radius = min(16384.0, op.radius * k)
        if op.feather is not None:
            op.feather *= k
    for s in d.paint:
        s.points = [at(*q) for q in s.points]
        s.radius = min(16384.0, s.radius * k)
    for item in (*d.paths, *d.bridges, *d.tunnels):
        item.points = [at(*q) for q in item.points]
    for item in (*d.regions, *d.islands):
        item.polygon = [at(*q) for q in item.polygon]
    for o in d.objects:
        o.x, o.y = at(o.x, o.y)
        if o.target:
            o.props = {**o.props, "target": list(at(*o.target))}
    for z in d.zones:
        z.x, z.y = at(z.x, z.y)
        z.radius = min(16384.0, z.radius * k)
    if d.tiles is not None and d.tiles.grid:
        d.tiles = _tiles(d.tiles, size, scale, shift)
    # as many meters per height sample as before
    if (kx, ky) == (1.0, 1.0):
        cell = max(W, H) / (d.terrain.resolution - 1)
        d.terrain.resolution = int(np.clip(round(max(size) / cell) + 1, 33, 2049))
    d.size = (float(size[0]), float(size[1]))
    return d


def _tiles(t: TileLayer, size: tuple[float, float], scale: tuple[float, float], shift: tuple[float, float]) -> TileLayer:
    rows, cols = max(1, math.ceil(size[1] / t.cell - 1e-6)), max(1, math.ceil(size[0] / t.cell - 1e-6))

    def old(r: int, c: int) -> str:
        x = ((c + 0.5) * t.cell - shift[0]) / scale[0] / t.cell
        y = ((r + 0.5) * t.cell - shift[1]) / scale[1] / t.cell
        return t.grid[int(y)][int(x)] if 0 <= y < len(t.grid) and 0 <= x < len(t.grid[int(y)]) else "."

    return t.model_copy(update={"grid": ["".join(old(r, c) for c in range(cols)) for r in range(rows)]})


# ---------------------------------------------------------------- the shape of an existing map

def side_material(doc: MapDoc, wanted: str | None) -> str | None:
    """Material id for the walls: one of the map, or a preset (bricks, strata...), which is added to the map."""
    from .materials import PRESETS

    if not wanted or doc.material(wanted):
        return wanted or None
    if wanted not in PRESETS:
        raise ValueError(tr("unknown material: {material}", material=wanted))
    mid = f"side_{wanted}"
    if doc.material(mid) is None:
        doc.materials.append(Material(id=mid, name=PRESETS[wanted].title, preset=wanted, tiling=8))
    return mid


def reshape(doc: MapDoc, shape: Outline | None = None, body: Body | None = None, size: tuple[float, float] | None = None,
            keep: Keep = "place") -> MapDoc:
    """The map with another outline, body or size (None = as it is). `keep`: on a new size everything stays where it is,
    around the middle ("place"), or is stretched with the map ("stretch")."""
    d = doc
    if size is not None and tuple(size) != tuple(doc.size):
        (W, H), (w, h) = doc.size, size
        d = move(d, size, (w / W, h / H)) if keep == "stretch" else move(d, size, shift=((w - W) / 2, (h - H) / 2))
    d = d.model_copy(deep=True)
    if shape is not None:
        d.outline = shape
    if body is not None:
        b = body.model_copy()
        b.material, b.bottom_material = side_material(d, b.material), side_material(d, b.bottom_material)
        d.body = b
        if b.around == "water" and d.terrain.water_level is None:
            d.terrain.water_level = shore_level(d)
    return MapDoc.model_validate(d.model_dump())


def shore_level(doc: MapDoc) -> float:
    """A sea level (0..1) just under the lowest point of the edge."""
    from .terrain import evaluate

    hm, g = evaluate(doc)
    near = np.abs(g.edge) < g.cell * 1.5
    return round(float(np.clip(hm[near].min() * 0.9 if near.any() else 0.0, 0.0, 1.0)), 4)


# ---------------------------------------------------------------- templates

def _framed(shape: Outline, size: tuple[float, float], S: float) -> tuple[Outline, tuple[float, float]]:
    """(the shape on the square of S meters, in the middle; where its rectangle starts)."""
    W, H = size
    ox, oy = (S - W) / 2, (S - H) / 2
    if ox == 0 and oy == 0:
        return shape, (0.0, 0.0)
    rings = [Ring(points=[((x * W + ox) / S, (y * H + oy) / S) for x, y in r]) for r in ol.shares(shape, 512)]
    return Outline(shape="custom", rings=rings), (ox, oy)


def _must_fit(d: MapDoc) -> np.ndarray:
    """(x, y, radius) of what has to stand on the ground: objects, ways, bases, tunnels."""
    out = [(o.x, o.y, (o.radius or kind(o.kind).radius) * o.scale) for o in d.objects if not o.on]
    out += [(*o.target, 1.0) for o in d.objects if o.target]
    lines = [(path_points(p), p.width / 2) for p in d.paths if p.kind in WAYS and len(p.points) >= 2]
    lines += [([*r.polygon, r.polygon[0]], 0.0) for r in d.regions if r.kind in ("base", "plaza", "objective") and len(r.polygon) >= 3]
    lines += [(t.points, t.width / 2 + 2) for t in d.tunnels]
    lines += [([*i.polygon, i.polygon[0]], 0.0) for i in d.islands if len(i.polygon) >= 3]
    for pts, r in lines:
        a = np.asarray(pts, np.float64)
        run = np.r_[0, np.cumsum(np.hypot(*np.diff(a, axis=0).T))]
        at = np.linspace(0, run[-1], max(2, int(run[-1] / max(1.0, d.size[0] / 100)) + 2))
        out += zip(np.interp(at, run, a[:, 0]), np.interp(at, run, a[:, 1]), np.full(len(at), r))
    return np.asarray(out, np.float64).reshape(-1, 3)


def _thin(q: np.ndarray) -> np.ndarray:
    """The largest circle of each 1/60 of the square."""
    q = q[np.argsort(-q[:, 2])]
    _, first = np.unique(np.floor(q[:, :2] * 60).astype(int), axis=0, return_index=True)
    return q[first]


def largest_square(d: MapDoc, q: np.ndarray, most: float) -> tuple[float, tuple[float, float]]:
    """(side, middle) of the largest square whose points `q` (x, y from its middle, radius: shares of the side) are all on
    the ground of `d`."""
    dist = ol._coarse(d, 257)
    W, H = d.size
    rows, cols = dist.shape
    step = max(1, max(rows, cols) // 40)
    yy, xx = np.mgrid[0:rows:step, 0:cols:step]
    centers = np.stack([xx.ravel() / (cols - 1) * W, yy.ravel() / (rows - 1) * H], 1)
    centers = np.vstack([[W / 2, H / 2], centers])

    def fits(s: float, c: np.ndarray) -> np.ndarray:
        p = c[:, None] + q[None, :, :2] * s
        room = ol.sampled(dist, d.size, p[..., 0].ravel(), p[..., 1].ravel()).reshape(len(c), -1)
        return (room - q[None, :, 2] * s).min(1)

    lo, hi, best = 0.0, most, centers[0]
    if len(q) == 0 or fits(most, centers[:1])[0] >= 0:
        return most, (float(best[0]), float(best[1]))
    for _ in range(12):
        s = (lo + hi) / 2
        room = fits(s, centers)
        # where it fits, the closest to the middle of the map; else where the least is missing
        away = np.hypot(*(centers - centers[0]).T)
        i = int(np.argmin(np.where(room >= 0, away, np.inf))) if (room >= 0).any() else int(np.argmax(room))
        if room[i] >= 0:
            lo, best = s, centers[i]
            continue
        # the exact middle lies between the centers tried: look closer around the best one
        near = centers[i] + np.stack(np.meshgrid(*[np.linspace(-1, 1, 9) * step * W / (cols - 1)] * 2), -1).reshape(-1, 2)
        fine = fits(s, near)
        j = int(np.argmax(fine))
        if fine[j] >= 0:
            lo, best = s, near[j]
        else:
            hi = s
    return lo, (float(best[0]), float(best[1]))


def _run_out(d: MapDoc, start: tuple[float, float], side: float) -> None:
    """Rivers that ended at the border of the layout go straight on until they leave the map."""
    x0, y0 = start
    reach = math.hypot(*d.size)
    for p in d.paths:
        if p.kind not in ("river", "stream") or len(p.points) < 2:
            continue
        for end, before in ((0, 1), (-1, -2)):
            (x, y), (px, py) = p.points[end], p.points[before]
            if min(x - x0, y - y0, x0 + side - x, y0 + side - y) > side * 0.03 or not ol.contains(d, x, y, -0.5):
                continue
            ln = max(1e-6, math.hypot(x - px, y - py))
            ux, uy = (x - px) / ln, (y - py) / ln
            t = np.arange(1.0, reach, 1.0)
            off = np.flatnonzero(ol.edge_distance(d, x + ux * t, y + uy * t) < -p.width)
            far = float(t[off[0]]) if len(off) else reach
            q = (round(x + ux * far, 2), round(y + uy * far, 2))
            p.points = [q, *p.points] if end == 0 else [*p.points, q]


def lay_out(t: "Template", p: "TemplateParams", th: "Theme", size: tuple[float, float], shape: Outline) -> MapDoc:
    """The template on a map of `size` meters with that outline."""
    from dataclasses import replace

    W, H = size
    S = max(W, H)
    probe = MapDoc.model_construct(size=(W, H), outline=shape)
    if ol.area(probe) <= 0:
        raise DoesNotFit(tr("the shape has no ground to stand on"))
    if t.outline:
        framed, (ox, oy) = _framed(shape, size, S)
        d = t.build(replace(p, size=S, outline=framed), th)
        d.outline = None
        d = move(d, size, shift=(-ox, -oy)) if (ox, oy) != (0, 0) else d
        d.outline = shape
        return d
    first = t.build(replace(p, size=S, outline=None), th)
    q = _must_fit(first)
    q = _thin((q - [S / 2, S / 2, 0]) / S) if len(q) else q
    side, mid = largest_square(probe, q, S)
    for _ in range(10):
        # what is measured in meters (a tower, a lane) takes more room in a smaller layout: look again at that size
        side = math.floor(side * 2) / 2
        if side < t.min_size:
            need = math.ceil(max(W, H) * t.min_size / max(side, max(W, H) * 0.02) * 1.05)
            raise DoesNotFit(tr("{template} does not fit this shape: it needs a square of about {need} m inside, and the largest "
                                "one here has {side} m. Try a size of {size} m, or a layout that follows the shape: "
                                "{others}", template=tr(t.title), need=round(t.min_size), side=round(side), size=need,
                                others=", ".join(_followers())))
        d = t.build(replace(p, size=side, outline=None), th)
        got = _must_fit(d)
        got = (got - [side / 2, side / 2, 0]) / side if len(got) else got
        room, at = largest_square(probe, _thin(got) if len(got) else got, S)
        if room >= side - 0.5:
            mid = at
            break
        side = min(side * 0.98, room)
    else:
        raise DoesNotFit(tr("{template} does not fit this shape", template=tr(t.title)))
    # the largest square is found at its largest size; at this one the same middle has room to spare
    start = (round(mid[0] - side / 2, 2), round(mid[1] - side / 2, 2))
    d = move(d, size, shift=start)
    d.outline = shape
    _run_out(d, start, side)
    d.meta["layout"] = {"x": start[0], "y": start[1], "size": side}
    return d


def _followers() -> list[str]:
    from .templates import TEMPLATES

    return [tr(t.title) for t in TEMPLATES.values() if t.outline]


def drop_outside(doc: MapDoc) -> MapDoc:
    """The map without what stands outside its outline: objects and tunnels go away, lanes, roads and trails keep their
    longest stretch on the ground."""
    d = doc.model_copy(deep=True)
    floating = {i.id for i in [*d.islands, *d.bridges]}
    d.tunnels = [t for t in d.tunnels if ol.edge_distance(d, *np.asarray(t.points, np.float64).reshape(-1, 2).T).min() >= 0]
    gone = {t.id for t in doc.tunnels} - {t.id for t in d.tunnels}
    d.objects = [o for o in d.objects if o.on in floating or (o.on not in gone and ol.contains(d, o.x, o.y))]
    ways = []
    for p in d.paths:
        if p.kind not in WAYS or len(p.points) < 2:
            ways.append(p)
            continue
        line = np.asarray(path_points(p), np.float64)
        room = ol.edge_distance(d, line[:, 0], line[:, 1])
        if room.min() >= -0.05:
            ways.append(p)
            continue
        on = np.r_[False, room >= min(p.width / 2, 2.0), False].astype(np.int8)
        starts, ends = np.flatnonzero(np.diff(on) == 1), np.flatnonzero(np.diff(on) == -1)
        if not len(starts):
            continue
        k = int(np.argmax(ends - starts))
        run = line[starts[k]:ends[k]]
        if len(run) < 2 or np.hypot(*np.diff(run, axis=0).T).sum() < p.width:
            continue
        keep = ol.simplify_line(run, 0.4)
        ways.append(p.model_copy(update={"points": [(round(float(x), 2), round(float(y), 2)) for x, y in keep], "closed": False}))
    d.paths = ways
    return d


def info(doc: MapDoc) -> dict[str, Any]:
    return {**ol.stats(doc), "outside": ol.left_out(doc)}
