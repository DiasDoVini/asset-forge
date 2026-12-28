"""Battle royale: a big island to land on, search and cross while the safe zone closes.

The terrain comes first; places (towns, a harbor, a fortress...) go where the ground is dry and even, roads follow the
easiest way between them, and everything a round needs goes on top: landing points, loot in and around the buildings,
vehicles by the road, supply drops, a tunnel through the mountain, floating islands and the circles of the safe zone.
"""
from __future__ import annotations

import heapq
import math

import numpy as np

from forge_core.i18n import tr

from .doc import Island, Layer, MapDoc, MapObject, MapPath, MaterialRule, Region, TerrainOp, Tunnel, Zone
from .geometry import catmull_rom
from .template_base import Option, TemplateParams, _base_doc, _ellipse, _rule, inland
from .themes import Theme

OPTIONS = (
    Option("land", "Land", {"island": "Island in the sea", "inland": "Inland, cliffs all around"}),
    Option("pois", "Places", {"9": "9", "6": "6", "12": "12"}),
    Option("islands", "Floating islands", {"yes": "Yes", "no": "No"}),
    Option("tunnels", "Tunnels", {"yes": "Yes", "no": "No"}),
)
# key, default name, radius (share of the map), buildings, what stands between them
PLACES = [("town", "Old Town", 0.062, 12), ("fortress", "Fortress", 0.05, 5), ("harbor", "Harbor", 0.05, 7),
          ("market", "Market", 0.045, 8), ("ruins", "Ruins", 0.045, 0), ("village", "Village", 0.042, 6),
          ("camp", "Camp", 0.034, 2), ("works", "Works", 0.05, 6), ("farm", "Farm", 0.044, 4),
          ("sanctuary", "Sanctuary", 0.04, 2), ("outpost", "Outpost", 0.032, 3), ("hamlet", "Hamlet", 0.036, 5)]


def _route(cost: np.ndarray, a: tuple[int, int], b: tuple[int, int]) -> list[tuple[int, int]]:
    """Cheapest way between two cells (row, column) of a cost grid."""
    best = {a: 0.0}
    came: dict[tuple[int, int], tuple[int, int]] = {}
    todo = [(0.0, a)]
    while todo:
        c, at = heapq.heappop(todo)
        if at == b:
            break
        if c > best[at]:
            continue
        for dr, dc in ((0, 1), (1, 0), (0, -1), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            q = (at[0] + dr, at[1] + dc)
            if not (0 <= q[0] < cost.shape[0] and 0 <= q[1] < cost.shape[1]):
                continue
            n = c + (cost[at] + cost[q]) / 2 * math.hypot(dr, dc)
            if n < best.get(q, math.inf):
                best[q], came[q] = n, at
                heapq.heappush(todo, (n, q))
    out = [b]
    while out[-1] != a:
        out.append(came[out[-1]])
    return out[::-1]


def _spots(ok: np.ndarray, room: np.ndarray, n: int, gap: float, S: float, rng: np.random.Generator) -> list[tuple[float, float]]:
    """n places spread over the good ground: each next one is far from the others, with some chance in it."""
    rr, cc = np.nonzero(ok)
    pts = np.stack([(cc + 0.5) / ok.shape[1] * S, (rr + 0.5) / ok.shape[0] * S], 1)
    w = room[rr, cc]
    out: list[np.ndarray] = []
    far = np.full(len(pts), S * 0.3)
    while len(out) < n and len(pts):
        score = np.minimum(far, S * 0.3) * (0.75 + 0.25 * rng.random(len(pts))) * (0.5 + 0.5 * w)
        score[far < gap] = -1
        i = int(np.argmax(score))
        if score[i] < 0:
            break
        out.append(pts[i])
        far = np.minimum(far, np.hypot(*(pts - pts[i]).T))
    return [(float(x), float(y)) for x, y in out]


def _dense(points) -> np.ndarray:
    """The curve of a road as points at most 2 m apart (two points alone make a straight line)."""
    line = np.asarray(catmull_rom(points))
    run = np.r_[0, np.cumsum(np.hypot(*np.diff(line, axis=0).T))]
    at = np.linspace(0, run[-1], max(2, int(run[-1] / 2) + 2))
    return np.stack([np.interp(at, run, line[:, 0]), np.interp(at, run, line[:, 1])], 1)


def battle_royale(p: TemplateParams, th: Theme) -> MapDoc:
    from scipy import ndimage

    from .terrain import evaluate, slope_degrees

    S = p.size
    land, count, islands, tunnels = (o.pick(p) for o in OPTIONS)
    rng = np.random.default_rng(p.seed * 7 + 11)
    sea = land == "island"
    hs = max(24.0, S * 0.12)
    d = _base_doc(p, th, "battle_royale", ["ground", "ground2", "sand", "rock", "snow", "jungle", "plaza", "road",
                                           "trail"], generator="island" if sea else "hills", base=0.4 if sea else 0.36,
                  relief=0.5 if sea else 0.4, feature_size=S / 5, height_scale=hs, water_level=0.12 if sea else None,
                  erosion=4, noise="gradient")
    if p.resolution is None:
        d.terrain.resolution = 1025 if S > 640 else 769 if S > 384 else 513
    if sea:
        d.materials[2].rule = MaterialRule(height_max=0.17, coverage=1.0, noise=0.2)
    d.materials[4].rule = MaterialRule(height_min=0.74, coverage=1.0, noise=0.3)
    d.layers.insert(0, Layer(id="gameplay", name="Gameplay"))
    if not sea and p.outline is None:
        for r in (0.52, 0.6, 0.68, 0.76):               # high ground from the edge of the play area to the corners
            rim = _ellipse(S / 2, S / 2, S * r, S * r, 0, 32)
            d.terrain.ops.append(TerrainOp(type="flatten", points=[*rim, rim[0]], radius=S * 0.1, height=0.72))

    # ---- a mountain on one side of the center: the landmark, with the tunnel under it
    border, room = inland(d, 128)
    ang = rng.uniform(0, 2 * math.pi)
    mx, my = S / 2 + math.cos(ang) * S * 0.14, S / 2 + math.sin(ang) * S * 0.14
    if p.outline is not None:                       # where there is the most ground around, more or less
        mx, my = _spots(border > border.max() * 0.7, border / border.max(), 1, 0, S, rng)[0]
    R_ = S * room                                   # narrow shapes get smaller places, closer to each other
    d.terrain.ops += _ops_mountain(mx, my, R_)

    # ---- places on dry, even ground
    hm, g = evaluate(d)
    n = 128
    k = max(1, (g.rows - 1) // n)
    h = ndimage.uniform_filter(hm, k)[k // 2::k, k // 2::k][:n, :n] * hs
    slope = ndimage.uniform_filter(slope_degrees(hm, g, hs), k * 5)[k // 2::k, k // 2::k][:n, :n]
    m = h.shape[0]
    level = (d.terrain.water_level or -1) * hs
    dry = h > level + 1.2
    shore = ndimage.distance_transform_edt(dry) * S / m
    yy, xx = np.mgrid[0:m, 0:m]
    border = np.minimum.reduce([xx, yy, m - 1 - xx, m - 1 - yy]) * S / m if p.outline is None else inland(d, m)[0]
    if not sea and p.outline is None:                                     # the cliffs are out of bounds
        border = np.minimum(border, S * 0.45 - np.hypot(xx + 0.5 - m / 2, yy + 0.5 - m / 2) * S / m)
    ok = (shore > R_ * 0.045) & (border > R_ * (0.1 if sea and p.outline is None else 0.06)) & (np.hypot((xx + 0.5) * S / m - mx, (yy + 0.5) * S / m - my) > R_ * 0.11)
    spots = _spots(ok, np.clip(1 - slope / 30, 0, 1), int(count), R_ * 0.13, S, rng)
    if p.outline is not None and len(spots) < 3:
        raise ValueError(tr("this shape has no room for a battle royale at {size} m: make it bigger or wider", size=round(S)))
    # the harbor is the place closest to the sea, the fortress the highest one
    def cell(q: tuple[float, float]) -> tuple[int, int]:
        return min(m - 1, int(q[1] / S * m)), min(m - 1, int(q[0] / S * m))

    todo = list(PLACES[:len(spots)])
    pois: list[tuple[str, str, float, int, tuple[float, float]]] = []
    left = list(spots)
    for key, pick in (("harbor", lambda q: shore[cell(q)]), ("fortress", lambda q: -h[cell(q)])):
        place = next((t for t in todo if t[0] == key), None)
        if place and left and (sea or key != "harbor"):
            q = min(left, key=pick)
            left.remove(q)
            todo.remove(place)
            pois.append((*place, q))
    pois += [(*t, q) for t, q in zip(todo, left)]

    objs: list[MapObject] = []

    def add(oid: str, name: str, kind: str, x: float, y: float, **kw) -> MapObject:
        o = MapObject(id=f"obj-{oid}", name=name, kind=kind, x=round(x, 2), y=round(y, 2), layer="gameplay", **kw)
        objs.append(o)
        return o

    for i, (key, name, r, houses, (x, y)) in enumerate(pois):
        R = r * R_
        title = th.name(f"poi_{key}", name)
        d.regions.append(Region(id=f"region-poi-{key}", name=title, kind="town", material="plaza", feather=R * 0.45,
                                polygon=_ellipse(x, y, R, R * 0.85, float(rng.uniform(0, 180)), 14, 0.1, p.seed + i),
                                height=round(float(np.clip(h[cell((x, y))] / hs, (d.terrain.water_level or 0) + 0.05, 0.9)), 3)))
        add(f"landing-{key}", f"{title}: landing", "landing", x, y, props={"poi": key})
    # ---- roads: the shortest tree over all places, and a few more so there are loops
    cost = 1 + (slope / 9) ** 2 + np.where(dry, 0, 60) + np.where(border < R_ * 0.05, 40, 0) + np.where(border < 8, 1000, 0) * (p.outline is not None)
    pts = [q for *_, q in pois]
    pairs = sorted((math.dist(pts[i], pts[j]), i, j) for i in range(len(pts)) for j in range(i + 1, len(pts)))
    group = list(range(len(pts)))
    chosen, spare = [], []
    for w, i, j in pairs:
        if group[i] != group[j]:
            old = group[j]
            group = [group[i] if q == old else q for q in group]
            chosen.append((i, j))
        else:
            spare.append((i, j))
    chosen += spare[:max(1, len(pts) // 3)]
    road_w = 7.0 if S >= 400 else 5.0
    for i, j in chosen:
        way = _route(cost, cell(pts[i]), cell(pts[j]))
        line = [((c + 0.5) / m * S, (r + 0.5) / m * S) for r, c in way[3:-3:5]]
        line = [pts[i], *line, pts[j]]
        d.paths.append(MapPath(id=f"path-road-{pois[i][0]}-{pois[j][0]}", name=f"{pois[i][1]} - {pois[j][1]}", kind="road",
                               points=[(round(x, 1), round(y, 1)) for x, y in line], width=road_w, material="road"))
        cost = cost.copy()
        for r, c in way:                    # roads like to share their way
            cost[r, c] = min(cost[r, c], 0.6)
        x, y = line[len(line) // 2]
        if len(line) > 4 and all(math.hypot(x - o.x, y - o.y) > 14 for o in objs):
            nx, ny = line[len(line) // 2 + 1][0] - x, line[len(line) // 2 + 1][1] - y
            ln = max(1e-6, math.hypot(nx, ny))
            add(f"vehicle-{i}-{j}", "Vehicle", "vehicle", x - ny / ln * (road_w / 2 + 3), y + nx / ln * (road_w / 2 + 3),
                rotation=round(math.degrees(math.atan2(-nx, ny))) % 360)

    # ---- the tunnel through the mountain, along the lower side
    if tunnels == "yes":
        best = None
        for a in np.linspace(0, math.pi, 12, endpoint=False):
            e = [(mx + math.cos(a) * R_ * 0.12 * sg, my + math.sin(a) * R_ * 0.12 * sg) for sg in (-1, 1)]
            hh = [h[cell(q)] for q in e]
            if min(hh) > level + 2.5 and min(border[cell(q)] for q in e) > 0:
                score = max(hh) + 0.5 * abs(hh[0] - hh[1])
                if best is None or score < best[0]:
                    best = (score, e)
        if best:
            d.tunnels.append(Tunnel(id="tunnel-mountain", name="Mountain tunnel", width=9, height=6, cover=2,
                                    points=[(round(x, 1), round(y, 1)) for x, y in best[1]]))
            near = [min(range(len(pts)), key=lambda i: math.dist(pts[i], e)) for e in best[1]]
            for t, (e, i) in enumerate(zip(best[1], near)):
                way = _route(cost, cell(e), cell(pts[i]))
                line = [e] + [((c + 0.5) / m * S, (r + 0.5) / m * S) for r, c in way[4:-3:5]] + [pts[i]]
                d.paths.append(MapPath(id=f"path-tunnel-road-{t}", name="Tunnel road", kind="road", width=road_w,
                                       points=[(round(x, 1), round(y, 1)) for x, y in line], material="road"))

    # ---- buildings and loot, clear of the roads
    roads = [_dense(q.points) for q in d.paths]

    def off_road(px: float, py: float, rad: float) -> bool:
        return all(float(np.hypot(r[:, 0] - px, r[:, 1] - py).min()) > rad * 1.2 + road_w / 2 + 3.5 for r in roads)

    for key, name, r, houses, (x, y) in pois:
        R = r * R_
        title = th.name(f"poi_{key}", name)
        busy = [(x, y, 6.0)] + [(o.x, o.y, 3.0) for o in objs]

        def free(px: float, py: float, rad: float) -> bool:
            return off_road(px, py, rad) and all(math.hypot(px - bx, py - by) > rad + br for bx, by, br in busy)

        # buildings around the middle, in rings, facing it
        placed = 0
        for t in range(houses * 12):
            if placed >= houses:
                break
            a, q = rng.uniform(0, 2 * math.pi), R * rng.uniform(0.35, 0.82)
            bx, by = x + math.cos(a) * q, y + math.sin(a) * q
            sc = float(rng.uniform(0.8, 1.25))
            if not free(bx, by, 5 * sc + 2.5):
                continue
            busy.append((bx, by, 5 * sc))
            placed += 1
            add(f"{key}-house-{placed}", f"{title} {placed}", "building", bx, by, scale=round(sc, 2),
                rotation=round(math.degrees(a) + 90) % 360, props={"poi": key})
            # loot by the door
            lx, ly = bx - math.cos(a) * (5 * sc + 1.6), by - math.sin(a) * (5 * sc + 1.6)
            add(f"{key}-loot-{placed}", "Loot", "loot", lx, ly, props={"poi": key, "tier": int(rng.integers(1, 4))})
        if key in ("ruins", "sanctuary", "fortress"):
            for j in range(7):
                a = j / 7 * 2 * math.pi
                bx, by = x + math.cos(a) * R * 0.55, y + math.sin(a) * R * 0.5
                if free(bx, by, 4):
                    busy.append((bx, by, 3.5))
                    add(f"{key}-ruin-{j}", f"{title} {j + 1}", "ruin", bx, by, rotation=round(math.degrees(a)) % 360,
                        props={"poi": key})
        extra = max(3 if S < 400 else 0, 6 - placed)
        for j in range(extra * 40):
            if extra <= 0:
                break
            a, q = rng.uniform(0, 2 * math.pi), R * rng.uniform(0.15, 0.95)
            bx, by = x + math.cos(a) * q, y + math.sin(a) * q
            if free(bx, by, 1.5):
                busy.append((bx, by, 1.0))
                extra -= 1
                add(f"{key}-loot-x{extra}", "Loot", "loot", bx, by, props={"poi": key, "tier": int(rng.integers(1, 4))})

    # ---- forests in big patches, loot in the wild and supply drops
    centers = _spots(dry & (border > R_ * 0.06), np.ones_like(h), 9, S * 0.12, S, rng)
    for i, (x, y) in enumerate(centers):
        d.regions.insert(0, Region(id=f"region-forest-{i}", name="Forest", kind="forest", material="jungle", feather=S * 0.02,
                                polygon=_ellipse(x, y, S * rng.uniform(0.05, 0.085), S * rng.uniform(0.045, 0.07),
                                                 float(rng.uniform(0, 180)), 12, 0.18, p.seed + 40 + i)))
    wild = _spots(dry & (slope < 16) & (shore > R_ * 0.02) & (border > R_ * 0.05), np.ones_like(h), 24, S * 0.07, S, rng)
    away = [q for q in wild if all(math.dist(q, v) > S * 0.075 for v in pts)]
    for i, (x, y) in enumerate(away):
        if i < 3:
            add(f"drop-{i}", "Supply drop", "supply_drop", x, y, props={"tier": 4})
        else:
            add(f"wild-loot-{i}", "Loot", "loot", x, y, props={"tier": 1})

    # ---- floating islands: a good view and good loot, reached with jump pads
    if islands == "yes":
        clear = np.min([np.hypot((xx + 0.5) * S / m - x, (yy + 0.5) * S / m - y) for x, y in pts], axis=0) > R_ * 0.11
        sky = _spots(dry & clear & (border > R_ * 0.08), np.ones_like(h), 3, S * 0.25, S, rng)
        for i, (x, y) in enumerate(sky):
            iid = f"island-{i}"
            r = R_ * (0.045 - 0.008 * i)
            d.islands.append(Island(id=iid, name=f"Sky island {i + 1}", polygon=_ellipse(x, y, r, r * 0.8, 40 * i, 12, 0.15,
                                    p.seed + i), thickness=round(r * 0.9, 1), relief=1.2, seed=p.seed + i))
            for j in range(3):
                a = j * 2.1 + i
                o = add(f"sky-loot-{i}-{j}", "Loot", "loot", x + math.cos(a) * r * 0.45, y + math.sin(a) * r * 0.35,
                        props={"tier": 4})
                o.on = iid
            # jump pads around it, on even ground: the closest ring that has room
            ring: list[tuple[float, float]] = []
            for reach, steep in ((1.9, 14), (2.6, 14), (3.4, 14), (4.4, 14), (1.9, 28), (3.4, 28)):
                ring = [(x + math.cos(a) * r * reach, y + math.sin(a) * r * reach)
                        for a in np.linspace(0, 2 * math.pi, 16, endpoint=False)]
                ring = [q for q in ring if 0 < q[0] < S and 0 < q[1] < S and dry[cell(q)] and border[cell(q)] > 0
                        and slope[cell(q)] < steep and math.dist(q, (mx, my)) > R_ * 0.17
                        and all(math.hypot(q[0] - o.x, q[1] - o.y) > 8 for o in objs)]
                if ring:
                    break
            ring.sort(key=lambda q: slope[cell(q)])
            for j, q in enumerate(ring[:1] + [v for v in ring[1:] if math.dist(v, ring[0]) > r * 2][:1]):
                add(f"sky-pad-{i}-{j}", "Jump pad", "jump_pad", *q, props={"target": [round(x, 1), round(y, 1)],
                                                                          "target_on": iid})
    d.objects = objs

    # ---- the safe zone: each circle lies inside the one before, the last on dry ground
    zx, zy, zr = S / 2, S / 2, S * 0.48
    goal = pts[int(rng.integers(len(pts)))] if pts else (S / 2, S / 2)
    for i, (share, wait, shrink, dmg) in enumerate(((1, 120, 90, 1), (0.6, 90, 70, 2), (0.36, 75, 55, 4),
                                                   (0.19, 60, 45, 7), (0.08, 45, 40, 10), (0.03, 30, 30, 15))):
        r = S * 0.48 * share
        if i:
            free_r = max(0.0, zr - r) * 0.85
            gx, gy = goal[0] - zx, goal[1] - zy
            ln = max(1e-6, math.hypot(gx, gy))
            zx, zy = zx + gx / ln * min(ln, free_r), zy + gy / ln * min(ln, free_r)
        zr = r
        d.zones.append(Zone(x=round(zx, 1), y=round(zy, 1), radius=round(r, 1), wait=wait, shrink=shrink, damage=dmg))

    d.scatter += [
        _rule("forest", th.items("forest"), 1.6, 6.0, p, regions=["forest"], exclude_regions=["town"], path_distance_min=2.5,
              object_distance_min=3, slope_max=34),
        _rule("woods", th.items("forest"), 0.28, 12, p, exclude_regions=["town", "forest"], path_distance_min=3,
              object_distance_min=4, slope_max=30, height_max=0.72),
        _rule("rocks", th.items("jungle_landmark") + th.items("open"), 0.12, 16, p, exclude_regions=["town"],
              path_distance_min=3, object_distance_min=4),
        _rule("cover", th.items("riverbank"), 0.35, 10, p, exclude_regions=["town", "forest"], path_distance_min=1,
              object_distance_min=2, slope_max=30),
        _rule("town props", th.items("town"), 1.0, 7, p, regions=["town"], path_distance_min=1.0, object_distance_min=1.5),
    ]
    if d.islands:
        d.scatter.append(_rule("island plants", th.items("forest") + th.items("brush"), 1.6, 5, p, on=["islands"],
                               object_distance_min=2))
    d.meta.update({"pois": [k for k, *_ in pois], "teams": []})
    d.teams = []
    d.add_volume_layers()
    return d


def _ops_mountain(x: float, y: float, S: float) -> list[TerrainOp]:
    ridge = [(x - S * 0.03, y - S * 0.02), (x + S * 0.03, y + S * 0.025)]
    # wider and lower rings first: each adds 15% of the height range, on top of the natural hills
    return [TerrainOp(type="raise", points=ridge, radius=S * r, strength=1.0) for r in (0.17, 0.135, 0.1, 0.06)]
