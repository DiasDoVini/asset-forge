"""Height field of a map: generator, erosion, leveled regions, sculpt ops, rivers and lakes (see
water.py), and paths (in this order), then walls.

Heights are normalized (0..1, times `terrain.height_scale` = meters). Paths go last so lanes and roads stay walkable
whatever was sculpted under them.
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage

from .doc import MapDoc, MapPath
from .geometry import Grid, path_points, smoothstep
from .noise import fbm, gradient_fbm
from .volumes import carve, tunnel_profile
from .water import FORD_DEPTH, RIVERS, dig


def _generator(doc: MapDoc, g: Grid) -> np.ndarray:
    t = doc.terrain
    period = max(2.0, t.feature_size / g.cell)
    seed = doc.seed
    noise = gradient_fbm if t.noise == "gradient" else fbm
    n = noise(g.shape, period, seed)
    X, Y = g.coords
    w, h = doc.size
    u, v = X / w, Y / h
    if t.generator == "flat":
        return np.full(g.shape, t.base, np.float32) + (n - 0.5) * t.relief * 0.08
    if t.generator == "hills":
        return t.base + (n - 0.5) * t.relief
    if t.generator == "mountains":
        r = noise(g.shape, period * 1.5, seed + 7, ridged=True)
        return t.base + (0.35 * n + 0.65 * r - 0.3) * t.relief * 1.4
    if t.generator == "island":
        d = np.sqrt(((u - 0.5) * 2) ** 2 + ((v - 0.5) * 2) ** 2)
        warp = (noise(g.shape, period * 2, seed + 3) - 0.5) * 0.35
        mask = 1 - smoothstep(0.55, 0.95, d + warp)
        return (t.base + (n - 0.3) * t.relief) * mask
    if t.generator == "valley":
        side = np.abs(u - 0.5 + (noise(g.shape, period * 3, seed + 5) - 0.5) * 0.25) * 2
        return t.base + side ** 1.6 * t.relief * (0.6 + 0.6 * n)
    if t.generator == "plateaus":
        steps = 4.0
        q = n * steps
        terr = (np.floor(q) + smoothstep(0.75, 1.0, q - np.floor(q))) / steps
        return t.base + (terr - 0.5) * t.relief
    return np.full(g.shape, t.base, np.float32)


def _ground(doc: MapDoc, g: Grid) -> np.ndarray:
    """The generated hills. Made for `terrain.canvas` when the map has one, and seen through the map's rectangle: past the
    canvas they go on mirrored. An island takes the outline of the map as its coast."""
    t = doc.terrain
    if t.generator == "island" and doc.outline is not None:
        plain = t.model_copy(update={"generator": "hills", "base": 0.5, "relief": 1.0})
        n = _ground(doc.model_copy(update={"terrain": plain}), g)
        wide = plain.model_copy(update={"feature_size": t.feature_size * 0.8})
        warp = _ground(doc.model_copy(update={"terrain": wide, "seed": doc.seed + 3}), g) - 0.5
        inland = np.clip(g.edge / max(float(g.edge.max()), 1e-6) + warp * 0.12, 0, 1)
        return (t.base + (n - 0.3) * t.relief) * smoothstep(0.02, 0.28, inland)
    if t.canvas is None:
        return _symmetric(_generator(doc, g), t.symmetry)
    x0, y0, w, h = t.canvas
    frame = doc.model_copy(update={"size": (w, h), "outline": None, "terrain": t.model_copy(update={"canvas": None})})
    fg = Grid(frame, tuple(int(np.clip(round(side / step) + 1, 2, 4097)) for side, step in ((h, g.dy), (w, g.dx))))
    made = _symmetric(_generator(frame, fg), t.symmetry)
    rr, cc = np.meshgrid((np.arange(g.rows) * g.dy - y0) / fg.dy, (np.arange(g.cols) * g.dx - x0) / fg.dx, indexing="ij")
    return ndimage.map_coordinates(made, [rr, cc], order=1, mode="mirror")


def _symmetric(hm: np.ndarray, how: str) -> np.ndarray:
    """The same hills on both sides: the average with the mirrored map, with the relief it had."""
    if how == "none":
        return hm
    out = (hm + (hm[::-1, ::-1] if how == "point" else hm[:, ::-1])) / 2
    mean = float(out.mean())
    return (out - mean) * (float(hm.std()) / max(float(out.std()), 1e-6)) + mean


def _erode(hm: np.ndarray, passes: int, talus: float) -> np.ndarray:
    """Thermal erosion: material slides to lower neighbors where the step exceeds `talus`."""
    h = hm.copy()
    for _ in range(passes):
        for dy, dx in ((0, 1), (1, 0), (0, -1), (-1, 0)):
            nb = np.roll(np.roll(h, dy, 0), dx, 1)
            diff = h - nb
            move = np.where(diff > talus, (diff - talus) * 0.25, 0)
            h -= move
            h += np.roll(np.roll(move, -dy, 0), -dx, 1)
    return h


def _profile(dist: np.ndarray, inner: float, outer: float) -> np.ndarray:
    """1 within `inner` meters, smooth falloff to 0 at `outer`."""
    return 1 - smoothstep(inner, max(outer, inner + 1e-3), dist)


def raised_walls(doc: MapDoc) -> list[MapPath]:
    return [p for p in doc.paths if p.kind == "wall" and p.height > 0 and len(p.points) >= 2]


def wall_band(p: MapPath, g: Grid, reach: float = 0.0):
    """Grid.band of a raised wall: at least one sample wide, or a thin wall would break up between samples."""
    return g.band(path_points(p), max(p.width / 2, g.cell * 0.75), g.cell + reach)


def evaluate(doc: MapDoc, grid: Grid | None = None) -> tuple[np.ndarray, Grid]:
    """Returns (heights 0..1 as float32 rows×cols, grid)."""
    g = grid or Grid(doc)
    t = doc.terrain
    hm = _ground(doc, g).astype(np.float32)
    if t.erosion:
        hm = _erode(hm, t.erosion, talus=2.0 / max(t.height_scale, 1e-3) * g.cell * 0.6)
    for r in doc.regions:
        if r.height is not None and len(r.polygon) >= 3:
            m = g.region_soft(r)
            hm = hm * (1 - m) + r.height * m
    for op in doc.terrain.ops:
        if not op.points:
            continue
        if op.type == "ramp":
            feather = op.radius * 0.25 if op.feather is None else op.feather
            band = g.band(op.points, op.radius, feather, square=True)
            if band is None:
                continue
            box, outside, t01 = band
            h0 = op.height_from if op.height_from is not None else g.sample(hm, *op.points[0])
            h1 = op.height_to if op.height_to is not None else g.sample(hm, *op.points[-1])
            m = _profile(outside, 0, feather) * op.strength
            hm[box] = hm[box] * (1 - m) + (h0 + (h1 - h0) * t01) * m
            continue
        d = g.stroke_distance(op.points)
        m = _profile(d, op.radius * 0.35, op.radius) * op.strength
        if op.type == "raise":
            hm = hm + m * 0.15
        elif op.type == "lower":
            hm = hm - m * 0.15
        elif op.type == "flatten":
            target = op.height if op.height is not None else g.sample(hm, *op.points[0])
            hm = hm * (1 - m) + target * m
        elif op.type == "smooth":
            blur = ndimage.gaussian_filter(hm, sigma=max(1.0, op.radius / g.cell / 2))
            hm = hm * (1 - m) + blur * m
    scale = max(t.height_scale, 1e-3)
    hm, g.water = dig(doc, np.clip(hm, 0, 1), g)
    wet = ~np.isnan(g.water.surface)
    gaps = [g.water.edge[p.id] < 1 for p in doc.paths if not p.fords and p.id in g.water.edge]
    for p in doc.paths:
        if len(p.points) < 2 or p.kind in RIVERS or (p.kind in ("wall", "fence") and p.carve <= 0):
            continue
        d = g.path_distance(p)
        half = p.width / 2
        if p.flatten and p.kind not in ("wall", "fence"):
            target = ndimage.gaussian_filter(hm, sigma=max(1.0, p.width * 1.5 / g.cell))
            m = _profile(d, half, half + max(3.0, p.width * 0.8))
            for gap in gaps:
                m = np.where(gap, 0, m)
            hm = hm * (1 - m) + target * m
            if wet.any():                    # fords: the road rises to just under the water
                ford = np.where(wet, g.water.surface - FORD_DEPTH, 0) / scale
                hm = np.where(wet & (m > 0), np.maximum(hm, hm * (1 - m) + ford * m), hm)
        if p.carve > 0:
            depth = p.carve / scale
            bowl = np.clip(1 - (d / (half + 1e-6)) ** 2, 0, 1)
            bank = _profile(d, half, half + max(2.0, p.width * 0.5))
            hm = hm - depth * np.maximum(bowl, bank * 0.35)
    # walls stand on the finished ground; where two of them meet, the higher one wins instead of adding up
    rise = np.zeros(g.shape, np.float32)
    for p in raised_walls(doc):
        band = wall_band(p, g)
        if band is None:
            continue
        box, outside, _ = band
        rise[box] = np.maximum(rise[box], _profile(outside, 0, g.cell) * (p.height / scale))
    hm = np.clip(hm + rise, 0, 1).astype(np.float32)
    # tunnels last: the way down to a mouth cuts through whatever is there
    g.tunnels, g.holes = {}, None
    for tunnel in doc.tunnels:
        prof = tunnel_profile(tunnel, hm * scale, g)
        if prof is None:
            continue
        g.tunnels[tunnel.id] = prof
        cut, holes = carve(prof, hm * scale, g)
        hm = np.clip(cut / scale, 0, 1).astype(np.float32)
        g.holes = holes if g.holes is None else g.holes | holes
    return hm, g


def slope_degrees(hm: np.ndarray, g: Grid, height_scale: float) -> np.ndarray:
    gy, gx = np.gradient(hm * height_scale, g.dy, g.dx)
    return np.degrees(np.arctan(np.hypot(gx, gy))).astype(np.float32)


def hillshade(hm: np.ndarray, dx: float, dy: float, height_scale: float, azimuth: float = 315.0,
              altitude: float = 45.0, exaggeration: float = 2.0) -> np.ndarray:
    """Lambert shading in [0,1] (light from the top-left by default)."""
    gy, gx = np.gradient(hm * height_scale * exaggeration, dy, dx)
    az, alt = np.radians(azimuth), np.radians(altitude)
    lx, ly, lz = np.cos(alt) * np.cos(az), -np.cos(alt) * np.sin(az), np.sin(alt)
    nx, ny, nz = -gx, -gy, np.ones_like(gx)
    norm = np.sqrt(nx * nx + ny * ny + nz * nz)
    return np.clip((nx * lx + ny * ly + nz * lz) / norm, 0, 1).astype(np.float32)


def water_mask(doc: MapDoc, hm: np.ndarray, g: Grid) -> np.ndarray:
    """Soft water coverage: below the water level, rivers/streams and water regions."""
    m = np.zeros(g.shape, np.float32)
    if doc.terrain.water_level is not None:
        m = np.maximum(m, smoothstep(doc.terrain.water_level + 0.004, doc.terrain.water_level - 0.004, hm))
    w = g.water if g.water is not None else dig(doc, hm, g)[1]
    cover = w.cover
    for p in doc.paths:  # lanes and roads cross water on fords
        if p.kind in ("lane", "road", "trail") and len(p.points) >= 2:
            dry = smoothstep(p.width / 2 - 0.5, p.width / 2 + 0.5, g.path_distance(p))
            for q in doc.paths:
                if not q.fords and q.id in w.edge:
                    dry = np.where(w.edge[q.id] < 1, 1, dry)
            cover = cover * dry
    m = np.maximum(m, cover)
    if g.outside is not None:
        m = np.where(g.outside, 0, m)
    return m
