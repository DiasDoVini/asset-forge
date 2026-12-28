"""Rule-based scatter: Poisson-disk candidates filtered by regions, materials, height, slope, distance to paths and
placed objects, then thinned to the rule's density. Deterministic for a given document."""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from .doc import MapDoc, ScatterRule
from .geometry import Grid, path_points
from .kinds import kind
from .noise import poisson_disk
from .terrain import slope_degrees
from .volumes import Volumes, keep_clear


@dataclass
class Instance:
    rule: str
    kind: str
    asset: str | None
    x: float
    y: float
    rotation: float
    scale: float
    radius: float
    on: str | None = None          # island it stands on, None = the ground

    def to_dict(self) -> dict:
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def _path_heading(doc: MapDoc, keys: list[str], x: float, y: float) -> float | None:
    """Heading (degrees) of the nearest matching path segment at (x, y)."""
    best, heading = 1e18, None
    for p in doc.paths:
        if keys and p.id not in keys and p.kind not in keys:
            continue
        pts = np.asarray(path_points(p), np.float64)
        if len(pts) < 2:
            continue
        a, b = pts[:-1], pts[1:]
        ab = b - a
        t = np.clip(((x - a[:, 0]) * ab[:, 0] + (y - a[:, 1]) * ab[:, 1]) / np.maximum((ab ** 2).sum(1), 1e-9), 0, 1)
        q = a + ab * t[:, None]
        d = (q[:, 0] - x) ** 2 + (q[:, 1] - y) ** 2
        i = int(np.argmin(d))
        if d[i] < best:
            best, heading = float(d[i]), float(np.degrees(np.arctan2(ab[i, 1], ab[i, 0])))
    return heading


def rule_mask(doc: MapDoc, rule: ScatterRule, hm: np.ndarray, g: Grid, dom: np.ndarray | None,
              water: np.ndarray | None) -> np.ndarray:
    """Boolean grid of where the rule may place instances."""
    m = np.ones(g.shape, bool)
    if rule.regions:
        inside = np.zeros(g.shape, bool)
        for r in doc.regions_matching(rule.regions):
            inside |= g.region_hard(r)
        m &= inside
    for r in doc.regions_matching(rule.exclude_regions + ["exclusion"]):
        m &= ~g.region_hard(r)
    if rule.materials and dom is not None and doc.materials:
        ids = [i for i, mat in enumerate(doc.materials) if mat.id in rule.materials]
        m &= np.isin(dom, ids)
    if rule.height_min is not None:
        m &= hm >= rule.height_min
    if rule.height_max is not None:
        m &= hm <= rule.height_max
    if rule.slope_max is not None:
        m &= slope_degrees(hm, g, doc.terrain.height_scale) <= rule.slope_max
    if rule.avoid_water and water is not None:
        m &= water < 0.2
    walkable = [p for p in doc.paths if len(p.points) >= 2 and p.kind in ("lane", "road", "trail")]
    if rule.path_distance_min is not None or rule.path_distance_max is not None:
        keys = rule.paths
        dist = np.full(g.shape, np.inf, np.float32)
        for p in doc.paths:
            if len(p.points) < 2:
                continue
            if keys and p.id not in keys and p.kind not in keys:
                continue
            if not keys and p.kind in ("river", "stream"):
                continue
            river = g.water.edge.get(p.id) if g.water is not None else None
            dist = np.minimum(dist, river if river is not None else g.path_distance(p) - p.width / 2)
        if rule.path_distance_min is not None:
            m &= dist >= rule.path_distance_min
        if rule.path_distance_max is not None:
            m &= dist <= rule.path_distance_max
    for p in walkable:  # never on walkable ground
        m &= g.path_distance(p) > p.width / 2 + 0.3
    if g.outside is not None:                # a trunk's width away from the edge
        m &= g.edge >= max(0.5, g.cell)
    return m & ~keep_clear(doc, g)


def _on_islands(doc: MapDoc, rule: ScatterRule, v: Volumes, seed: int, rng: np.random.Generator,
                limit: int) -> list[Instance]:
    """Instances of a rule on the tops of floating islands, clear of the edge, of objects and of bridge ends."""
    out: list[Instance] = []
    for iid, s in v.islands.items():
        if iid not in rule.on and "islands" not in rule.on:
            continue
        lo = s.ring.min(0)
        size = s.ring.max(0) - lo
        pts = poisson_disk(float(size[0]), float(size[1]), rule.min_distance, seed + sum(map(ord, iid)))
        if not len(pts):
            continue
        pts = pts + lo
        natural = 0.7 / (rule.min_distance ** 2) * 100
        pts = pts[rng.random(len(pts)) < min(1.0, rule.density / natural)]
        room = s.sample(s.edge, pts[:, 0], pts[:, 1]) if len(pts) else np.zeros(0)
        busy = [(o.x, o.y, (o.radius or kind(o.kind).radius) * o.scale) for o in doc.objects if o.on == iid]
        busy += [(o.target[0], o.target[1], 1.5) for o in doc.objects if o.target]
        for d in v.bridges.values():
            busy += [(d.line[e][0], d.line[e][1], d.bridge.width) for e, end in ((0, d.ends[0]), (-1, d.ends[1]))
                     if end == iid]
        weights = np.array([it.weight for it in rule.items], np.float64)
        picks = rng.choice(len(rule.items), size=len(pts), p=weights / weights.sum())
        for (x, y), space, pi in zip(pts, room, picks):
            it = rule.items[int(pi)]
            sc = float(rng.uniform(min(it.scale_min, it.scale_max), max(it.scale_min, it.scale_max)))
            rad = (it.radius or kind(it.kind).radius) * sc
            if space < max(0.6, rad * 0.6) or any(
                    (x - bx) ** 2 + (y - by) ** 2 < (br + rad + rule.object_distance_min) ** 2 for bx, by, br in busy):
                continue
            out.append(Instance(rule.id, it.kind, it.asset, float(x), float(y), float(rng.uniform(0, 360)), sc, rad, iid))
            if len(out) >= limit:
                return out
    return out


MAX_ALONG_PATH = 50_000


def _along_path(doc: MapDoc, rule: ScatterRule, rng: np.random.Generator) -> list[tuple[float, float, float]]:
    """(x, y, heading) on both sides of the matching paths, every min_distance meters."""
    from .geometry import catmull_rom

    out = []
    offset = rule.path_distance_max if rule.path_distance_max is not None else 1.0
    for p in doc.paths:
        if len(p.points) < 2:
            continue
        if rule.paths and p.id not in rule.paths and p.kind not in rule.paths:
            continue
        if not rule.paths and p.kind in ("river", "stream"):
            continue
        pts = np.asarray(catmull_rom(p.points, p.closed, step=0.5) if p.smooth else p.points, np.float64)
        seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
        cum = np.concatenate([[0], np.cumsum(seg)])
        total = cum[-1]
        start = rng.uniform(0, rule.min_distance)
        for side in (1, -1):
            s = start + (rule.min_distance / 2 if side < 0 else 0)
            while s < total and len(out) < MAX_ALONG_PATH:
                i = min(int(np.searchsorted(cum, s, side="right")) - 1, len(seg) - 1)
                u = (s - cum[i]) / max(seg[i], 1e-9)
                q = pts[i] + (pts[i + 1] - pts[i]) * u
                dvec = pts[i + 1] - pts[i]
                hd = float(np.degrees(np.arctan2(dvec[1], dvec[0])))
                nrm = np.array([-dvec[1], dvec[0]]) / max(np.linalg.norm(dvec), 1e-9) * side
                c = q + nrm * (p.width / 2 + offset)
                out.append((float(c[0]), float(c[1]), hd))
                s += rule.min_distance * rng.uniform(0.9, 1.1)
    return out


def _at_falls(doc: MapDoc, rule: ScatterRule, g: Grid, rng: np.random.Generator) -> np.ndarray:
    """Points beside the lip of every waterfall and around the pool below it, leaving the middle to the water."""
    kinds = {p.id: p.kind for p in doc.paths}
    out = []
    for r in (g.water.rivers.values() if g.water is not None else ()):
        if rule.paths and r.path.id not in rule.paths and kinds.get(r.path.id) not in rule.paths:
            continue
        for i in r.falls:
            f = r.fall(i)
            half = f.width / 2
            n = max(4, int(round((f.width + 4) * rule.density / 10)))
            side = np.where(np.arange(n) % 2, 1, -1)
            across = side * rng.uniform(0.7, 1.15, n) * (half + 0.3)
            along = rng.uniform(-1.0, 1.5 + half * 0.6, n)
            out.append(np.stack([f.x + f.dx * along - f.dy * across, f.y + f.dy * along + f.dx * across], 1))
    return np.concatenate(out) if out else np.zeros((0, 2))


def scatter(doc: MapDoc, hm: np.ndarray, g: Grid, dom: np.ndarray | None = None,
            water: np.ndarray | None = None, limit: int = 50_000,
            volumes: Volumes | None = None) -> list[Instance]:
    out: list[Instance] = []
    w, h = doc.size
    blockers = [(o.x, o.y, (o.radius or kind(o.kind).radius) * o.scale) for o in doc.objects
                if not o.on]
    for ri, rule in enumerate(doc.scatter):
        if not rule.enabled or not rule.items or rule.density <= 0:
            continue
        seed = (doc.seed * 1_000_003 + rule.seed * 7919 + ri * 104_729) % (2 ** 31)
        rng = np.random.default_rng(seed)
        if rule.on:
            out += _on_islands(doc, rule, volumes, seed, rng, limit - len(out)) if volumes else []
            if len(out) >= limit:
                return out
            continue
        headings = None
        if rule.mode == "along_path":
            rows_ = _along_path(doc, rule, rng)
            pts = np.array([(x, y) for x, y, _ in rows_], np.float64).reshape(-1, 2)
            headings = np.array([hd for _, _, hd in rows_], np.float64)
            area_rule = rule.model_copy(update={"path_distance_min": None, "path_distance_max": None})
            mask = rule_mask(doc, area_rule, hm, g, dom, water)
        elif rule.mode == "falls":
            pts = _at_falls(doc, rule, g, rng)
            mask = rule_mask(doc, rule.model_copy(update={"path_distance_min": None, "path_distance_max": None,
                                                          "avoid_water": False}), hm, g, dom, water)
        else:
            pts = poisson_disk(w, h, rule.min_distance, seed)
            mask = rule_mask(doc, rule, hm, g, dom, water)
        if not len(pts):
            continue
        inside = (pts[:, 0] >= 0) & (pts[:, 0] <= w) & (pts[:, 1] >= 0) & (pts[:, 1] <= h)
        cols = np.clip(np.round(pts[:, 0] / g.dx).astype(int), 0, g.cols - 1)
        rows = np.clip(np.round(pts[:, 1] / g.dy).astype(int), 0, g.rows - 1)
        ok = inside & mask[rows, cols]
        if rule.mode == "area":
            # a Poisson-disk set holds ~0.7 / r² points per m²: keep the fraction that gives the asked density
            natural = 0.7 / (rule.min_distance ** 2) * 100
            ok &= rng.random(len(pts)) < min(1.0, rule.density / natural)
        pts = pts[ok]
        if headings is not None:
            headings = headings[ok]
        weights = np.array([it.weight for it in rule.items], np.float64)
        weights /= weights.sum()
        picks = rng.choice(len(rule.items), size=len(pts), p=weights)
        for n, ((x, y), pi) in enumerate(zip(pts, picks)):
            it = rule.items[int(pi)]
            sc = float(rng.uniform(min(it.scale_min, it.scale_max), max(it.scale_min, it.scale_max)))
            rad = (it.radius or kind(it.kind).radius) * sc
            if any((x - bx) ** 2 + (y - by) ** 2 < (br + rad + rule.object_distance_min) ** 2 for bx, by, br in blockers):
                continue
            rot = float(rng.uniform(0, 360))
            if headings is not None:
                rot = float(headings[n]) if rule.align_to_path else rot
            elif rule.align_to_path:
                hd = _path_heading(doc, rule.paths, float(x), float(y))
                if hd is not None:
                    rot = hd
            out.append(Instance(rule.id, it.kind, it.asset, float(x), float(y), rot, sc, rad))
            if len(out) >= limit:
                return out
    return out
