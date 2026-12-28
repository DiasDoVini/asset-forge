"""Open world: a peak, a river that falls twice on its way to the edge, a cave, and places to find, for survival,
exploration or extraction games. The terrain comes first; the river takes the low ground, places go where it is dry and
even, and roads follow the easiest way between them (the helpers are the battle royale's)."""
from __future__ import annotations

import math

import numpy as np

from forge_core.i18n import tr

from .doc import MapDoc, MapPath, MaterialRule, RiverSection, TerrainOp, Tunnel
from .template_base import Option, TemplateParams, _base_doc, _rule, inland
from .template_battle_royale import _dense, _route, _spots
from .template_games import Plan, oval
from .themes import Theme

OPTIONS = (
    Option("goal", "Goal", {"survival": "Survival and exploration", "extraction": "Extraction (leave with the loot)"}),
    Option("river", "River with waterfalls", {"yes": "Yes", "no": "No"}),
)
# key, default name, radius (share of the map), buildings, what is there
PLACES = [("village", "Village", 0.05, 7, "town"), ("ruins", "Ruins", 0.045, 0, "ruins"), ("mine", "Mine", 0.035, 2, "ore"),
          ("camp", "Bandit camp", 0.035, 1, "enemies"), ("farm", "Farm", 0.04, 3, "town"), ("shrine", "Shrine", 0.03, 0, "relic"),
          ("outpost", "Outpost", 0.032, 3, "enemies")]


def open_world(p: TemplateParams, th: Theme) -> MapDoc:
    from scipy import ndimage

    from .terrain import evaluate, slope_degrees

    S = p.size
    goal, with_river = OPTIONS[0].pick(p), OPTIONS[1].pick(p) == "yes"
    rng = np.random.default_rng(p.seed * 23 + 9)
    hs = max(24.0, S * 0.13)
    d = _base_doc(p, th, "open_world", ["ground", "ground2", "jungle", "rock", "snow", "plaza", "road", "trail", "riverbed"],
                  generator="hills", base=0.36, relief=0.5, feature_size=S / 4, height_scale=hs, erosion=5, noise="gradient")
    if p.resolution is None:
        d.terrain.resolution = 1025 if S > 640 else 769 if S > 384 else 513
    d.materials[4].rule = MaterialRule(height_min=0.78, coverage=1.0, noise=0.3)
    k = Plan(d)
    ang = float(rng.uniform(0, 2 * math.pi))
    mx, my = 0.5 + math.cos(ang) * 0.3, 0.5 + math.sin(ang) * 0.3
    border, room = inland(d, 128)
    if p.outline is not None:
        mx, my = (v / S for v in _spots(border > border.max() * 0.6, border / border.max(), 1, 0, S, rng)[0])
    R_ = S * room                                           # narrow shapes get smaller places, closer to each other
    for r, h in ((0.17, 0.16), (0.11, 0.16), (0.06, 0.14)):
        d.terrain.ops.append(TerrainOp(type="raise", points=[k.u((mx, my))], radius=r * R_, strength=h))

    def survey() -> tuple[np.ndarray, np.ndarray]:
        hm, g = evaluate(d)
        step = max(1, (g.rows - 1) // 128)
        smooth = ndimage.uniform_filter(hm, step)[step // 2::step, step // 2::step][:128, :128] * hs
        slope = ndimage.uniform_filter(slope_degrees(hm, g, hs), step * 4)[step // 2::step, step // 2::step][:128, :128]
        return smooth, slope

    h, slope = survey()
    m = h.shape[0]

    def cell(q: tuple[float, float]) -> tuple[int, int]:
        return min(m - 1, max(0, int(q[1] / S * m))), min(m - 1, max(0, int(q[0] / S * m)))

    def metres(way) -> list[tuple[float, float]]:
        return [((c + 0.5) / m * S, (r + 0.5) / m * S) for r, c in way]

    yy, xx = np.mgrid[0:m, 0:m]
    border = np.minimum.reduce([xx, yy, m - 1 - xx, m - 1 - yy]) * S / m if p.outline is None else inland(d, m)[0]
    wet = np.zeros((m, m), bool)
    if with_river:
        # from the foot of the peak to the far side, along the low ground; it gets wider on its way
        source = (mx + (0.5 - mx) * 0.45, my + (0.5 - my) * 0.45)
        if p.outline is not None:                           # the middle of the map can be a hole
            gap = np.hypot((xx + 0.5) / m - source[0], (yy + 0.5) / m - source[1])
            r, c = np.unravel_index(int(np.argmin(np.where(border > border.max() * 0.5, gap, np.inf))), gap.shape)
            source = (c + 0.5) / m, (r + 0.5) / m
        away = np.hypot((xx + 0.5) / m - mx, (yy + 0.5) / m - my)
        far = (border == 0) & (np.hypot(xx / m - mx, yy / m - my) > 0.62)
        if p.outline is not None:                           # the ground at the edge, on the far side
            rim = np.abs(border) < S / m * 1.5
            far = rim & (away > away[rim].max() * 0.7)
        end = np.unravel_index(int(np.argmin(np.where(far, h, np.inf))), h.shape)
        shore = 0.0
        if p.outline is not None:                           # away from the edge until it leaves: around a hole, not along it
            shore = 25 * np.clip(1 - border / max(1.0, border.max() * 0.7), 0, 1) ** 2
        way = _route(1 + (h - h.min()) * 0.35 + slope * 0.05 + shore + np.where(border < 0, 500, 0), cell(k.u(source)), (int(end[0]), int(end[1])))
        line = metres(way)
        x, y = line[-1]                                     # out of the map, over the edge it is closest to
        out = min(((0.0, y), (S, y), (x, 0.0), (x, S)), key=lambda q: math.dist(q, (x, y)))
        if p.outline is not None:
            off = np.argwhere(border < -S * 0.03)
            r, c = min(off, key=lambda v: math.dist(((v[1] + 0.5) / m * S, (v[0] + 0.5) / m * S), (x, y))) if len(off) else way[-1]
            out = (c + 0.5) / m * S, (r + 0.5) / m * S
        w = max(5.0, S * 0.012)
        d.paths.append(MapPath(id="path-river", name="River", kind="river", width=round(w, 1), carve=1.2, bank=0.5,
                               points=[(round(a, 1), round(b, 1)) for a, b in (line[0], *line[4:-3:6], out)],
                               material="riverbed", flatten=False, flow=1.2,
                               sections=[RiverSection(at=0.22, width=round(w * 1.4, 1), depth=2.0, drop=5),
                                         RiverSection(at=0.55, width=round(w * 2.2, 1), depth=2.6, drop=3),
                                         RiverSection(at=0.7, width=round(w * 1.8, 1), depth=1.6)]))
        for r, c in way:
            wet[r, c] = True
        h, slope = survey()
    dry = ndimage.distance_transform_edt(~wet) * S / m if wet.any() else np.full((m, m), S)
    ok = (border > R_ * 0.09) & (dry > R_ * 0.055) & (np.hypot((xx + 0.5) / m - mx, (yy + 0.5) / m - my) > 0.13 * room)
    spots = _spots(ok, np.clip(1 - slope / 28, 0, 1), len(PLACES), R_ * 0.14, S, rng)
    if p.outline is not None and len(spots) < 3:
        raise ValueError(tr("this shape has no room for an open world at {size} m: make it bigger or wider", size=round(S)))
    pois = []
    for (key, name, r, houses, what), q in zip(PLACES, spots):
        r *= room
        title = th.name(f"poi_{key}", name)
        k.region(f"poi-{key}", title, "town", oval(q[0] / S, q[1] / S, r, r * 0.85, 14), material="plaza" if what == "town" else "ground2",
                 height=round(float(np.clip(h[cell(q)] / hs, 0.05, 0.95)), 3), feather=r * S * 0.5)
        pois.append((key, title, r, houses, what, q))

    # ---- roads: each place to the closest one already joined
    cost = 1 + (slope / 9) ** 2 + np.where(dry < S / m * 1.5, 25, 0) + np.where(border < R_ * 0.04, 40, 0) + np.where(border < 6, 1000, 0) * (p.outline is not None)
    joined = [0]
    while len(joined) < len(pois):
        i, j = min(((i, j) for i in joined for j in range(len(pois)) if j not in joined), key=lambda e: math.dist(pois[e[0]][5], pois[e[1]][5]))
        joined.append(j)
        line = [pois[i][5], *metres(_route(cost, cell(pois[i][5]), cell(pois[j][5]))[3:-3:5]), pois[j][5]]
        kind = "road" if i == 0 else "trail"
        d.paths.append(MapPath(id=f"path-road-{pois[i][0]}-{pois[j][0]}", name=f"{pois[i][1]} - {pois[j][1]}", kind=kind, material=kind,
                               points=[(round(x, 1), round(y, 1)) for x, y in line], width=5.0 if i == 0 else 3.5))
    roads = np.concatenate([_dense(q.points) for q in d.paths if q.kind != "river"])

    # ---- what stands in each place
    for key, title, r, houses, what, q in pois:
        placed: list[tuple[float, float]] = []

        def put(oid: str, name: str, kind: str, gap: float, lo: float = 0.15, hi: float = 0.75, clear: float = 4.0, **props) -> None:
            for _ in range(60):
                t, f = rng.uniform(0, 2 * math.pi), math.sqrt(rng.uniform(lo ** 2, hi ** 2)) * r * S
                at = q[0] + math.cos(t) * f, q[1] + math.sin(t) * f * 0.85
                if all(math.dist(at, o) >= gap for o in placed) and np.hypot(roads[:, 0] - at[0], roads[:, 1] - at[1]).min() >= clear:
                    placed.append(at)
                    k.add(f"{oid}-{key}-{len(placed)}", name, kind, (at[0] / S, at[1] / S), rotation=float(rng.integers(0, 360)), props={"poi": key, **props})
                    return

        for i in range(houses):
            put("building", f"{title} {i + 1}", "building", 13, 0.25, 0.95, 8)
        for i in range(6 if what == "ruins" else 0):
            put("ruin", "Ruin", "ruin", 8, 0.2, 0.9, 5)
        for i in range(7 if what == "ore" else 0):
            put("ore", "Ore", "ore", 7.5, 0.15, 0.95)
        for i in range({"enemies": 3, "ruins": 1, "ore": 1}.get(what, 0)):
            put("enemy", "Enemy camp", "camp", 8, group=i + 1)
        if what == "relic":
            put("relic", th.name("artifact", "Relic"), "artifact", 5, 0.3, 0.6)
        for i in range(3):
            put("loot", "Loot", "loot", 3, 0.1, 0.95, 3)
    start = pois[0]
    k.add("spawn", "Start", "spawn", (start[5][0] / S, start[5][1] / S), scale=0.6)
    if goal == "extraction":
        far_first = sorted(pois[1:], key=lambda q: -math.dist(q[5], start[5]))
        for i, (_, title, r, _, _, q) in enumerate(far_first[:3]):
            k.add(f"extraction-{i + 1}", f"Extraction ({title})", "extraction", (q[0] / S, q[1] / S), props={"seconds": 30})

    # ---- a cave through the mountain, where both ends are lowest
    best = None
    for t in np.linspace(0, math.pi, 12, endpoint=False):
        ends = [k.u((mx + math.cos(t) * 0.11 * room * s, my + math.sin(t) * 0.11 * room * s)) for s in (-1, 1)]
        if all(border[cell(q)] > 0 for q in ends) and all(S * 0.03 < v < S * 0.97 for q in ends for v in q) and all(dry[cell(q)] > 15 for q in ends):
            line = np.linspace(ends[0], ends[1], 24)        # no road may run into the open way down
            if np.hypot(line[:, None, 0] - roads[None, :, 0], line[:, None, 1] - roads[None, :, 1]).min() < 12:
                continue
            score = max(float(h[cell(q)]) for q in ends)
            if best is None or score < best[0]:
                best = (score, ends)
    if best:
        d.tunnels.append(Tunnel(id="tunnel-cave", name="Cave", points=[best[1][0], k.u((mx, my)), best[1][1]], width=5, height=4.5))

    keep = {"exclude_regions": ["town"], "object_distance_min": 3}
    stone = next((i for i in [*th.items("riverbank"), *th.items("open")] if i.kind == "rock"), th.items("open")[0].model_copy(update={"kind": "rock"}))
    d.scatter += [
        _rule("forest", th.items("jungle"), 1.4, 4.5, p, slope_max=33, height_max=0.72, path_distance_min=4, **keep),
        _rule("open", th.items("open"), 0.25, 5, p, slope_max=38, path_distance_min=2, **keep),
        _rule("ore", [stone.model_copy(update={"kind": "ore", "scale_min": 0.7, "scale_max": 1.2})], 0.03, 12, p,
              height_min=0.45, slope_max=36, path_distance_min=5, **keep),
    ]
    if with_river:
        d.scatter += [
            _rule("riverbank", th.items("riverbank"), 3, 2.5, p, paths=["river"], path_distance_min=0, path_distance_max=4),
            _rule("falls", [stone.model_copy(update={"scale_min": 0.8, "scale_max": 1.8})], 12, 1.8, p, mode="falls", avoid_water=False),
        ]
    d.meta["game"] = {"type": "open_world", "goal": goal}
    return d
