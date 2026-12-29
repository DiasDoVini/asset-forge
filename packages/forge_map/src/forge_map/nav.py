"""Navigation layer of a map: which cells of the build grid an agent can walk on, the connected walkable regions and
the overlay picture (nav.png).

A cell is blocked by water, by a blocking object (kind `blocks`, footprint radius times scale, inflated by the agent
radius), by a slope steeper than `max_slope` degrees or by a wall/fence path (its width plus the agent radius).
Engine exports bake their own navigation meshes; this layer is the engine-neutral preview and the validators' input.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np
from PIL import Image
from scipy import ndimage

from .build import Built
from .geometry import Grid, path_points
from .kinds import kind
from .terrain import slope_degrees

BLOCKING_PATHS = ("wall", "fence")

# RGBA colors of nav.png (semi-transparent, meant to be drawn over topdown.png)
WALKABLE_RGBA = (64, 200, 96, 90)
BLOCKED_RGBA = (225, 60, 60, 170)
WATER_RGBA = (60, 140, 235, 170)


def blockers(b: Built, include_scatter: bool = True) -> list[tuple[float, float, float]]:
    """(x, y, radius in meters) of every blocking object, and of blocking scatter instances."""
    out = []
    for o in b.doc.objects:
        k = kind(o.kind)
        if k.blocks and not o.on:
            out.append((o.x, o.y, (o.radius or k.radius) * o.scale))
    if include_scatter:
        for it in b.instances:
            k = kind(it.kind)
            if k.blocks and not it.on:
                out.append((it.x, it.y, k.radius * it.scale))
    return out


def _stamp_disks(g: Grid, disks: list[tuple[float, float, float]], mask: np.ndarray) -> None:
    for x, y, r in disks:
        if r <= 0:
            continue
        c0, c1 = max(0, int(np.floor((x - r) / g.dx))), min(g.cols - 1, int(np.ceil((x + r) / g.dx)))
        r0, r1 = max(0, int(np.floor((y - r) / g.dy))), min(g.rows - 1, int(np.ceil((y + r) / g.dy)))
        if c0 > c1 or r0 > r1:
            continue
        xs = np.arange(c0, c1 + 1) * g.dx - x
        ys = np.arange(r0, r1 + 1) * g.dy - y
        mask[r0:r1 + 1, c0:c1 + 1] |= (xs[None, :] ** 2 + ys[:, None] ** 2) <= r * r


def layers(b: Built, agent_radius: float = 0.5, max_slope: float = 35.0,
           include_scatter: bool = True) -> dict[str, np.ndarray]:
    """Boolean masks on the build grid: water, objects, slope, walls, outside (the outline of the map), and walkable
    (none of them)."""
    key = ("nav", round(agent_radius, 4), round(max_slope, 4), include_scatter)
    cache = b.__dict__.setdefault("_nav_cache", {})
    if key in cache:
        return cache[key]
    g = b.grid
    water = b.water >= 0.5
    slope = slope_degrees(b.heights, g, b.doc.terrain.height_scale) > max_slope
    objects = np.zeros(g.shape, bool)
    _stamp_disks(g, [(x, y, r + agent_radius) for x, y, r in blockers(b, include_scatter)], objects)
    walls = np.zeros(g.shape, bool)
    for p in b.doc.paths:
        if p.kind in BLOCKING_PATHS and len(p.points) >= 2:
            band = g.band(path_points(p), p.width / 2 + agent_radius, 0)
            if band is not None:
                box, outside, _ = band
                walls[box] |= outside <= 0
    outside = np.zeros(g.shape, bool) if g.outside is None else g.edge < agent_radius * 0.5
    out = {"water": water, "objects": objects, "slope": slope, "walls": walls, "outside": outside,
           "walkable": ~(water | objects | slope | walls | outside)}
    cache[key] = out
    return out


def walkable(b: Built, agent_radius: float = 0.5, max_slope: float = 35.0, include_scatter: bool = True) -> np.ndarray:
    """True where an agent of `agent_radius` meters can stand (rows×cols of the build grid)."""
    return layers(b, agent_radius, max_slope, include_scatter)["walkable"]


def components(mask: np.ndarray) -> tuple[np.ndarray, int]:
    """Connected walkable regions (4-neighborhood): (labels, count); label 0 = not walkable."""
    labels, n = ndimage.label(mask)
    return labels, int(n)


def cell_of(g: Grid, x: float, y: float) -> tuple[int, int]:
    """(row, col) of the grid sample nearest to (x, y) meters."""
    return (min(g.rows - 1, max(0, round(y / g.dy))), min(g.cols - 1, max(0, round(x / g.dx))))


def path_end_label(b: Built, labels: np.ndarray, path, from_end: bool, reach: float = 0.25) -> int:
    """Component label of a path end, sampled slightly inside the path: the first walkable sample walking from the end
    toward the middle, within `reach` of the path length (an end can sit under a core or a spawn platform)."""
    pts = path_points(path)
    if from_end:
        pts = pts[::-1]
    a = np.asarray(pts, np.float64)
    if len(a) == 0:
        return 0
    seg = np.linalg.norm(np.diff(a, axis=0), axis=1) if len(a) > 1 else np.zeros(0)
    limit = max(seg.sum() * reach, b.grid.cell * 2)
    step = max(b.grid.cell * 0.5, 0.25)
    walked = 0.0
    for i in range(len(a)):
        lab = labels[cell_of(b.grid, *a[i])]
        if lab:
            return int(lab)
        if i == len(a) - 1:
            break
        n = max(1, int(np.ceil(seg[i] / step)))
        for t in np.linspace(0, 1, n, endpoint=False)[1:]:
            p = a[i] + (a[i + 1] - a[i]) * t
            if walked + seg[i] * t > limit:
                return 0
            lab = labels[cell_of(b.grid, *p)]
            if lab:
                return int(lab)
        walked += seg[i]
        if walked > limit:
            return 0
    return 0


def ground_label(b: Built, labels: np.ndarray, x: float, y: float, reach: float = 4.0) -> int:
    """Component of the walkable sample closest to (x, y), at most `reach` meters away (0 = none)."""
    g = b.grid
    r, c = cell_of(g, x, y)
    kr, kc = int(np.ceil(reach / g.dy)), int(np.ceil(reach / g.dx))
    r0, c0 = max(0, r - kr), max(0, c - kc)
    win = labels[r0:r + kr + 1, c0:c + kc + 1]
    rr, cc = np.nonzero(win)
    if not len(rr):
        return 0
    d = np.hypot((rr + r0) * g.dy - y, (cc + c0) * g.dx - x)
    i = int(np.argmin(d))
    return int(win[rr[i], cc[i]]) if d[i] <= reach + g.cell else 0


def links(b: Built, labels: np.ndarray) -> list[tuple[Any, Any, str]]:
    """(from, to, id) of every way that leaves the ground: bridges, tunnels, jump pads, portals and climbing walls. A place is a
    walkable ground component (int, 0 = blocked) or an island id."""
    v = b.volumes

    def place(x: float, y: float, on: str | None) -> Any:
        if on in v.islands:
            return on
        if on in v.tunnels:
            return ground_label(b, labels, *v.tunnels[on].line[0])
        return ground_label(b, labels, x, y)

    out: list[tuple[Any, Any, str]] = []
    for bid, d in v.bridges.items():
        if d.slope <= 40:
            p, q = place(*d.line[0][:2], d.ends[0]), place(*d.line[-1][:2], d.ends[1])
            out += [(p, q, bid), (q, p, bid)]
    for tid, t in v.tunnels.items():
        p, q = (ground_label(b, labels, *t.line[i]) for i in (0, -1))
        out += [(p, q, tid), (q, p, tid)]
    for o in b.doc.objects:
        if o.kind in ("jump_pad", "portal") and o.target:
            land = v.island_at(*o.target)
            on = o.props.get("target_on") or (land.island.id if land else None)
            out.append((place(o.x, o.y, o.on), place(*o.target, on), o.id))
        elif o.kind == "climb_wall":                        # from its front to the ledge behind it, and down again
            a = math.radians(o.rotation + 90)
            foot, top = ((o.x + math.cos(a) * s * o.scale, o.y + math.sin(a) * s * o.scale) for s in (2.8, -3.2))
            p, q = place(*foot, None), place(*top, None)
            out += [(p, q, o.id), (q, p, o.id)]
    return [e for e in out if e[0] and e[1]]


def reachable(b: Built, start: Any | None = None) -> set:
    """Every ground component and island a hero can get to from `start` (default: the largest component)."""
    labels, n = components(walkable(b))
    if start is None:
        start = int(np.argmax(np.bincount(labels.ravel())[1:])) + 1 if n else 0
    seen, todo = {start}, [start]
    ways = links(b, labels)
    while todo:
        at = todo.pop()
        for p, q, _ in ways:
            if p == at and q not in seen:
                seen.add(q)
                todo.append(q)
    return seen


def walkable_ratio(b: Built, mask: np.ndarray) -> float:
    """Share of the ground (what lies inside the outline) that can be walked."""
    out = b.grid.outside
    return round(float(mask.mean() if out is None else mask.sum() / max(1, int((~out).sum()))), 4)


def stats(b: Built, mask: np.ndarray | None = None) -> dict[str, Any]:
    """{walkable_ratio, components} for extra.map.nav."""
    m = walkable(b) if mask is None else mask
    _, n = components(m)
    return {"walkable_ratio": walkable_ratio(b, m), "components": n}


def nav_image(b: Built, size: tuple[int, int] | None = None, agent_radius: float = 0.5,
              max_slope: float = 35.0) -> Image.Image:
    """RGBA overlay: walkable green, blocked red, water blue (row 0 = map top, like topdown.png)."""
    ly = layers(b, agent_radius, max_slope)
    rgba = np.zeros((*b.grid.shape, 4), np.uint8)
    rgba[ly["walkable"]] = WALKABLE_RGBA
    rgba[~ly["walkable"]] = BLOCKED_RGBA
    rgba[ly["water"]] = WATER_RGBA
    if b.grid.outside is not None:
        rgba[b.grid.outside] = 0
    im = Image.fromarray(rgba, "RGBA")
    if size is not None and im.size != tuple(size):
        im = im.resize(tuple(size), Image.NEAREST)
    return im


__all__ = ["BLOCKING_PATHS", "blockers", "cell_of", "components", "ground_label", "layers", "links", "nav_image", "path_end_label",
           "reachable", "stats",
           "walkable", "walkable_ratio"]
