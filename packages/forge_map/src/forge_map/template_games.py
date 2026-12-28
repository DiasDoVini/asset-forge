"""Layouts for more kinds of games: racing, tower defense, tactical shooter, capture and dungeon.

Coordinates of the hand-made layouts are shares of the map (0..1), so they work at any size. What a game needs to know
beyond the objects (laps, waves, order of the rooms) goes to `meta["game"]`; validate_games checks each kind.
"""
from __future__ import annotations

import math

import numpy as np

from forge_core.i18n import tr

from .doc import Layer, MapDoc, MapObject, MapPath, Material, MaterialRule, Region, Team, TerrainOp
from .geometry import catmull_rom, point_along, tightest_bend
from .outline import edge_distance
from .template_base import Option, TemplateParams, _base_doc, _ellipse, _rule
from .themes import Theme

Share = tuple[float, float]


class Plan:
    """Adds things to a document whose places are shares of the map."""

    def __init__(self, d: MapDoc):
        self.d, self.S = d, d.size[0]
        d.layers.insert(0, Layer(id="gameplay", name="Gameplay"))

    def u(self, q: Share) -> tuple[float, float]:
        return round(q[0] * self.S, 2), round(q[1] * self.S, 2)

    def add(self, oid: str, name: str, kind: str, q: Share, **kw) -> MapObject:
        x, y = self.u(q)
        kw.setdefault("layer", "gameplay")
        o = MapObject(id=f"obj-{oid}", name=name, kind=kind, x=x, y=y, **kw)
        self.d.objects.append(o)
        return o

    def region(self, rid: str, name: str, kind: str, pts: list[Share], **kw) -> Region:
        r = Region(id=f"region-{rid}", name=name, kind=kind, polygon=[self.u(q) for q in pts], **kw)
        self.d.regions.append(r)
        return r

    def way(self, pid: str, name: str, kind: str, pts: list[Share], width: float, material: str, **kw) -> MapPath:
        p = MapPath(id=f"path-{pid}", name=name, kind=kind, points=[self.u(q) for q in pts], width=round(width, 2),
                    material=material, **kw)
        self.d.paths.append(p)
        return p

    def level(self, pts: list[Share], width: float, a: float, b: float | None = None, feather: float = 1.2) -> None:
        """Ground of one height (or a ramp to another) along a line."""
        self.d.terrain.ops.append(TerrainOp(type="ramp", points=[self.u(q) for q in pts], radius=round(width / 2, 2),
                                            strength=1.0, height_from=a, height_to=a if b is None else b, feather=feather))

    def room(self, q: Share, gap: float) -> bool:
        """No object of the plan is closer than `gap` meters."""
        x, y = self.u(q)
        return all(math.hypot(x - o.x, y - o.y) > gap for o in self.d.objects)


def two_teams(d: MapDoc) -> tuple[str, str]:
    if len(d.teams) < 2:
        d.teams = [Team(id="blue", name="Blue", color="#3b82f6"), Team(id="red", name="Red", color="#ef4444")]
    return d.teams[0].id, d.teams[1].id


def box(cx: float, cy: float, w: float, h: float) -> list[Share]:
    return [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2), (cx + w / 2, cy + h / 2), (cx - w / 2, cy + h / 2)]


def oval(cx: float, cy: float, rx: float, ry: float, n: int = 16) -> list[Share]:
    return [(x / 1000, y / 1000) for x, y in _ellipse(cx * 1000, cy * 1000, rx * 1000, ry * 1000, 0, n)]


def polar(c: Share, deg: float, r: float) -> Share:
    a = math.radians(deg)
    return c[0] + math.cos(a) * r, c[1] + math.sin(a) * r


def facing(heading: float) -> float:
    """Object rotation that looks along a heading of point_along."""
    return round((heading - 90) % 360, 1)


# ---------------------------------------------------------------- racing

RACING = (
    Option("surface", "Track surface", {"asphalt": "Paved", "dirt": "Dirt"}),
    Option("land", "Land", {"rolling": "Rolling", "flat": "Flat", "mountain": "Mountain"}),
)


def racing(p: TemplateParams, th: Theme) -> MapDoc:
    S = p.size
    surface, land = (o.pick(p) for o in RACING)
    relief, hs = {"flat": (0.15, 8.0), "rolling": (0.4, S * 0.07), "mountain": (0.65, S * 0.14)}[land]
    mat = "road" if surface == "asphalt" else "trail"
    d = _base_doc(p, th, "racing", ["ground", "ground2", "rock", mat, "plaza"], generator="hills", base=0.4,
                  relief=relief, feature_size=S / 2.5, height_scale=max(6.0, hs), erosion=6)
    if surface == "asphalt":
        d.materials[3] = Material(id="road", name="Asphalt", preset="asphalt", tiling=6, prompt="worn asphalt racing track surface")
    k = Plan(d)
    rng = np.random.default_rng(p.seed * 13 + 5)
    n = 11
    # a loop around the middle that comes closer and goes away: straights and bends, and it never crosses itself
    r = np.where(np.arange(n) % 2, rng.uniform(0.22, 0.33, n), rng.uniform(0.33, 0.41, n))
    a = (np.arange(n) + rng.uniform(-0.18, 0.18, n)) / n * 360
    r[:2], a[:2] = 0.4, (-20, 20)                           # the start straight
    w = max(8.0, min(14.0, S * 0.035))
    even = np.arange(n) / n * 360
    for _ in range(12):                                     # bends too tight to drive get rounder
        points = [polar((0.5, 0.5), t, q) for t, q in zip(a, r)]
        curve = [*catmull_rom([k.u(q) for q in points], step=1.0, closed=True)]
        if tightest_bend(curve) >= w * 1.1:
            break
        r = r * 0.7 + (np.roll(r, 1) + np.roll(r, -1)) * 0.15
        a = a * 0.85 + (even - 14) * 0.15
    k.way("track", "Track", "road", points, w, mat, closed=True)
    if math.dist(curve[0], curve[-1]) > 0.01:
        curve.append(curve[0])
    run = np.r_[0, np.cumsum(np.hypot(*np.diff(np.asarray(curve), axis=0).T))]
    total = float(run[-1])
    middle = np.mean([k.u(q) for q in points[:2]], axis=0)  # it starts in the middle of the straight
    t0 = float(run[int(np.argmin(np.hypot(*(np.asarray(curve) - middle).T)))] / total)

    def at(t: float, side: float = 0.0) -> tuple[Share, float]:
        (x, y), hd = point_along(curve, (t0 + t) % 1.0)
        b = math.radians(hd + 90)
        return ((x + math.cos(b) * side) / S, (y + math.sin(b) * side) / S), hd

    marks = 8
    for i in range(marks):
        q, hd = at(i / marks)
        k.add(f"checkpoint-{i}", "Start / finish" if i == 0 else f"Checkpoint {i}", "checkpoint", q, rotation=facing(hd),
              scale=round((w + 2) / 10, 3), props={"order": i, "finish": i == 0})
    for i in range(8):                                      # the grid stands behind the line
        q, hd = at(-(6 + i * 4.5) / total, w * (0.22 if i % 2 else -0.22))
        k.add(f"grid-{i + 1}", f"Grid {i + 1}", "vehicle", q, rotation=facing(hd), props={"grid": i + 1})
    for i, m in enumerate((-15, 0, 15)):                    # outside the loop
        q, hd = at(m / total, -(w / 2 + 11))
        k.add(f"stand-{i}", f"Stand {i + 1}", "building", q, rotation=facing(hd + 90), layer="objects")
    d.scatter += [
        _rule("barrier", th.items("fence") or th.items("lane_edge"), 60, 2.6, p, paths=["path-track"], path_distance_min=1.6,
              path_distance_max=2.4, align_to_path=True, object_distance_min=1),
        _rule("forest", th.items("forest"), 2.5, 4, p, path_distance_min=7, slope_max=32),
        _rule("open", th.items("open"), 0.4, 4, p, path_distance_min=5),
    ]
    d.meta["game"] = {"type": "racing", "laps": 3, "checkpoints": marks, "length_m": round(total)}
    return d


# ---------------------------------------------------------------- tower defense

TOWER_DEFENSE = (Option("paths", "Enemy paths", {"1": "One", "2": "Two that join"}),)


def tower_defense(p: TemplateParams, th: Theme) -> MapDoc:
    S = p.size
    two = TOWER_DEFENSE[0].pick(p) == "2"
    d = _base_doc(p, th, "tower_defense", ["ground", "ground2", "rock", "lane", "plaza"], generator="hills", base=0.42,
                  relief=0.22, feature_size=S / 4, height_scale=max(6.0, S * 0.08))
    k = Plan(d)
    rng = np.random.default_rng(p.seed * 17 + 3)

    def j(v: float) -> float:
        return round(v + float(rng.uniform(-0.02, 0.02)), 4)

    w = max(4.0, S * 0.05)
    end = [(0.55, j(0.62)), (0.7, 0.62), (0.78, 0.5), (0.88, 0.5)]
    if two:
        ways = [[(0.04, j(0.2)), (0.24, j(0.2)), (0.3, j(0.36)), (0.16, 0.46), (0.22, 0.6), (0.4, 0.62), *end],
                [(0.6, 0.04), (j(0.62), 0.2), (j(0.82), 0.24), (0.78, 0.36), (0.56, 0.38), (0.48, 0.5), *end]]
    else:
        ways = [[(0.04, j(0.16)), (0.3, j(0.14)), (0.7, j(0.16)), (j(0.82), 0.24), (0.7, j(0.33)), (0.3, j(0.34)),
                 (0.16, j(0.42)), (0.18, j(0.6)), (0.32, j(0.8)), (0.44, 0.76), *end]]
    lines = []
    for i, pts in enumerate(ways):
        q = k.way(f"lane-{i + 1}", f"Enemy path {i + 1}", "lane", pts, w, "lane")
        lines.append(np.asarray(catmull_rom(q.points, step=1.0)))
        k.add(f"enemy-{i + 1}", f"Enemy spawn {i + 1}", "enemy_spawn", pts[0], props={"path": q.id})
    k.region("base", th.name("base", "Base"), "base", oval(0.9, 0.5, 0.075, 0.1), material="plaza", height=0.45, feather=S * 0.03)
    k.add("core", th.name("core", "Core"), "core", (0.92, 0.5), scale=0.8, team=two_teams(d)[0], rotation=90)
    every = np.concatenate(lines)
    n = 0
    for line in lines:                                      # both sides of the path, one tower apart
        for i in range(5, len(line) - 5, 3):
            dx, dy = line[i + 1] - line[i - 1]
            ln = math.hypot(dx, dy) or 1
            for side in (w / 2 + 3, -w / 2 - 3):
                x, y = line[i][0] - dy / ln * side, line[i][1] + dx / ln * side
                off = np.hypot(every[:, 0] - x, every[:, 1] - y)
                if S * 0.05 < x < S * 0.84 and S * 0.05 < y < S * 0.95 and off.min() > w / 2 + 2.4 and k.room((x / S, y / S), S * 0.075):
                    n += 1
                    k.add(f"build-{n}", f"Tower spot {n}", "build_spot", (x / S, y / S), props={"path_in_reach_m": int((off < 14).sum())})
    d.scatter += [
        _rule("forest", th.items("forest"), 3, 3.5, p, path_distance_min=6, object_distance_min=3, exclude_regions=["base"]),
        _rule("open", th.items("open"), 1, 3, p, path_distance_min=2, object_distance_min=2),
    ]
    d.meta["game"] = {"type": "tower_defense", "waves": 20, "paths": [q.id for q in d.paths if q.kind == "lane"]}
    return d


# ---------------------------------------------------------------- tactical shooter

SHOOTER = (
    Option("sites", "Sites", {"2": "Two (A and B)", "3": "Three (A, B and C)"}),
    Option("levels", "Heights", {"yes": "Middle and one site higher", "no": "All on one level"}),
)


def shooter(p: TemplateParams, th: Theme) -> MapDoc:
    """Attack against defense on two or three sites. Everything between the routes is solid high ground."""
    S = p.size
    three, levels = SHOOTER[0].pick(p) == "3", SHOOTER[1].pick(p) == "yes"
    hs = max(8.0, S * 0.09)
    low = 0.2
    up = low + (1.8 / hs if levels else 0)
    d = _base_doc(p, th, "shooter", ["ground", "rock", "road", "plaza", "pit"], generator="flat", base=0.85,
                  relief=0.12, feature_size=S / 5, height_scale=hs)
    d.materials[1].rule = MaterialRule(slope_min=30, coverage=1.0)
    k = Plan(d)
    A, B = two_teams(d)
    rng = np.random.default_rng(p.seed * 19 + 7)

    def j(x: float, y: float, v: float = 0.018) -> Share:
        return round(x + float(rng.uniform(-v, v)), 4), round(y + float(rng.uniform(-v, v)), 4)

    att, dfn, mid = (0.5, 0.9), (0.5, 0.1), j(0.5, 0.52)
    sites = {"A": (j(0.18, 0.28), up), "B": (j(0.82, 0.28), low)}
    if three:
        sites["C"] = (j(0.5, 0.31, 0.01), low)
    main_w, side_w = max(6.0, S * 0.062), max(4.0, S * 0.042)
    a, b = sites["A"][0], sites["B"][0]
    routes: list[tuple[str, str, list[Share], float, float, float]] = [
        ("a-main", "A main", [att, j(0.24, 0.85), j(0.12, 0.7), j(0.14, 0.5), a], main_w, low, up),
        ("b-main", "B main", [att, j(0.76, 0.85), j(0.88, 0.68), j(0.86, 0.48), b], main_w, low, low),
        ("mid", "Middle", [att, j(0.5, 0.72), mid], main_w, low, up),
        ("mid-a", "A connector", [mid, j(0.34, 0.45), a], side_w, up, up),
        ("mid-b", "B connector", [mid, j(0.66, 0.45), b], side_w, up, low),
        ("def-a", "Defense to A", [dfn, j(0.3, 0.13), a], main_w, low, up),
        ("def-b", "Defense to B", [dfn, j(0.7, 0.13), b], main_w, low, low),
        ("def-mid", "Defense to middle", [dfn, sites["C"][0] if three else j(0.47, 0.3), mid], side_w, low, up),
    ]
    for rid, name, pts, w, h0, h1 in routes:
        line = catmull_rom([k.u(q) for q in pts], step=2.0)
        k.level([(x / S, y / S) for x, y in line], w + 1.5, h0, h1)
        k.way(rid, name, "road", pts, w, "road", flatten=False)
    k.region("attack", "Attackers' start", "base", box(*att, 0.24, 0.13), height=low, feather=1.2, material="ground", team=B)
    k.region("defense", "Defenders' start", "base", box(*dfn, 0.24, 0.12), height=low, feather=1.2, material="ground", team=A)
    k.region("mid", "Middle", "custom", oval(*mid, 0.075, 0.075, 12), height=up, feather=2.5, material="plaza")
    for key, (q, h) in sites.items():
        small = key == "C"
        k.region(f"site-{key.lower()}", f"Site {key}", "objective", box(*q, *((0.13, 0.11) if small else (0.19, 0.17))),
                 height=round(h, 4), feather=2.5 if small else 1.2, material="pit")
        k.add(f"site-{key.lower()}", f"Site {key}", "capture_point", q, scale=0.7, props={"site": key})
        for i, (dx, dy) in enumerate(((-0.06, -0.05), (0.06, 0.04), (0.055, -0.055), (-0.05, 0.05))[:2 if small else 4]):
            k.add(f"cover-{key.lower()}-{i}", f"Cover {key}{i + 1}", "crate", (q[0] + dx, q[1] + dy), scale=1.7, rotation=float(rng.integers(0, 90)))
    for i in range(5):
        x = 0.5 + (i - 2) * 0.035
        k.add(f"attack-{i}", f"Attacker {i + 1}", "spawn", (x, att[1] + 0.03), scale=0.15, team=B, rotation=180)
        k.add(f"defense-{i}", f"Defender {i + 1}", "spawn", (x, dfn[1] - 0.03), scale=0.15, team=A)
    # something to hide behind about every 12 m of the routes, on one side and then the other
    n = 0
    for _, _, pts, w, *_ in routes:
        line = catmull_rom([k.u(q) for q in pts], step=1.0)
        steps = max(1, int(len(line) / 12))
        for i in range(1, steps):
            (x, y), hd = point_along(line, i / steps)
            q = polar((x, y), hd + 90, (w / 2 - 1.1) * (1 if i % 2 else -1))
            q = q[0] / S, q[1] / S
            if k.room(q, 6):
                n += 1
                k.add(f"cover-{n}", f"Cover {n}", "crate", q, scale=1.4, rotation=facing(hd))
    d.scatter += [_rule("outside", th.items("forest"), 2.5, 4, p, height_min=0.7, slope_max=25, path_distance_min=3)]
    d.meta["game"] = {"type": "shooter", "attackers": B, "defenders": A, "round_seconds": 100, "sites": list(sites)}
    return d


# ---------------------------------------------------------------- capture the flag / domination

CAPTURE = (
    Option("mode", "Mode", {"flag": "Capture the flag", "points": "Hold three points"}),
    Option("center", "Center", {"hill": "Hill", "river": "River with fords"}),
)


def capture(p: TemplateParams, th: Theme) -> MapDoc:
    S = p.size
    mode, center = (o.pick(p) for o in CAPTURE)
    d = _base_doc(p, th, "capture", ["ground", "ground2", "rock", "road", "trail", "plaza", "riverbed"], generator="hills",
                  base=0.4, relief=0.3, feature_size=S / 5, height_scale=max(8.0, S * 0.09), symmetry="point")
    k = Plan(d)
    A, B = two_teams(d)

    def both(oid: str, name: str, kind: str, q: Share, team: bool = False, rotation: float = 0.0, **kw) -> None:
        for tag, m in (("a", False), ("b", True)):
            k.add(f"{oid}-{tag}", name, kind, (1 - q[0], 1 - q[1]) if m else q, team=(B if m else A) if team else None,
                  rotation=(rotation + 180) % 360 if m else rotation, **kw)

    for tag, team, c in (("a", A, 0.12), ("b", B, 0.88)):
        k.region(f"base-{tag}", th.name("base", "Base"), "base", oval(c, 0.5, 0.09, 0.13), team=team, material="plaza", height=0.5, feather=S * 0.04)
    both("spawn", th.name("spawn", "Spawn"), "spawn", (0.07, 0.5), team=True, scale=0.7, rotation=270)
    lanes = {"north": [(0.12, 0.5), (0.2, 0.28), (0.36, 0.17), (0.5, 0.18), (0.65, 0.2), (0.82, 0.3), (0.88, 0.5)],
             "middle": [(0.12, 0.5), (0.32, 0.53), (0.5, 0.5), (0.68, 0.47), (0.88, 0.5)]}
    lanes["south"] = [(1 - x, 1 - y) for x, y in lanes["north"]]
    for key, pts in lanes.items():
        mat = "road" if key == "middle" else "trail"
        k.way(f"lane-{key}", f"Way ({key})", mat, pts, max(5.0, S * 0.045), mat)
    if center == "river":
        river = [(0.46, 0.0), (0.54, 0.3), (0.5, 0.5), (0.46, 0.7), (0.54, 1.0)]
        d.paths.insert(0, MapPath(id="path-river", name="River", kind="river", material="riverbed", flatten=False, carve=1.2,
                                  width=max(6.0, S * 0.06), points=[k.u(q) for q in river]))
    else:
        k.region("hill", "Hill", "objective", oval(0.5, 0.5, 0.07, 0.07), height=0.68, feather=S * 0.09, material="plaza")
    if mode == "flag":
        both("flag", "Flag", "flag", (0.13, 0.5), team=True)
    else:
        for key, q in (("north", (0.5, 0.18)), ("center", (0.5, 0.5)), ("south", (0.5, 0.82))):
            k.add(f"point-{key}", f"Point ({key})", "capture_point", q, props={"point": key})
    for i, (x, y) in enumerate(((0.26, 0.4), (0.33, 0.27), (0.4, 0.44), (0.42, 0.29), (0.34, 0.62), (0.25, 0.68), (0.4, 0.7))):
        both(f"cover-{i}", "Cover", ("ruin", "crate", "cliff")[i % 3], (x, y), rotation=(i * 53) % 360, scale=0.8 if i % 3 == 0 else 1.2, layer="objects")
    both("heal", th.name("heal", "Healing fountain"), "heal", (0.31, 0.76))
    both("pickup", "Pickup", "pickup", (0.36, 0.36))
    d.scatter += [
        _rule("forest", th.items("forest"), 2, 4, p, path_distance_min=3, exclude_regions=["base", "objective"], slope_max=32),
        _rule("open", th.items("open"), 0.6, 3, p, path_distance_min=1, exclude_regions=["base"]),
    ]
    d.meta["game"] = {"type": "capture", "mode": mode, "score": 3 if mode == "flag" else 1000}
    d.meta["symmetry"] = "point"
    return d


# ---------------------------------------------------------------- dungeon

DUNGEON = (Option("rooms", "Rooms", {"10": "10", "6": "6", "15": "15"}),)


def _cells(d: MapDoc, want: int) -> tuple[int, float, set[tuple[int, int]], tuple[int, int]]:
    """(cells per side, their size, those that lie on the ground and hang together, the one to start from) of a dungeon on
    a map with an outline: the largest cells of which there are enough."""
    from scipy import ndimage

    S = d.size[0]
    for side in range(2, 13):
        cell = 0.92 / side
        if cell * S < 14:
            break
        at = (0.04 + (np.arange(side)[:, None] + np.linspace(0.04, 0.96, 9)) * cell) * S       # 9×9 points of each cell
        xx, yy = np.meshgrid(at.ravel(), at.ravel())
        ok = (edge_distance(d, xx.ravel(), yy.ravel()).reshape(side, 9, side, 9) > 0.8).all((1, 3))
        labels, n = ndimage.label(ok)
        if not n:
            continue
        big = int(np.argmax(np.bincount(labels.ravel())[1:])) + 1
        cells = [(int(x), int(y)) for y, x in np.argwhere(labels == big)]
        if len(cells) >= want:
            return side, cell, set(cells), cells[0]
    raise ValueError(tr("a dungeon of {n} rooms does not fit this shape at {size} m: make it bigger, or ask for fewer rooms",
                        n=want, size=round(S)))


def dungeon(p: TemplateParams, th: Theme) -> MapDoc:
    """Rooms and corridors cut into solid rock: entrance, monsters, treasure at the dead ends, the boss farthest away."""
    S = p.size
    want = int(DUNGEON[0].pick(p))
    floor = 0.15
    d = _base_doc(p, th, "dungeon", ["rock", "ground2", "plaza", "road", "pit"], generator="flat", base=0.9, relief=0.12,
                  feature_size=S / 4, height_scale=max(7.0, min(12.0, S * 0.07)))
    d.materials[0].rule = None
    d.materials[1].rule = MaterialRule(height_min=0.8, noise=0.5, coverage=0.7)
    k = Plan(d)
    rng = np.random.default_rng(p.seed * 29 + 1)
    side = 3 if want <= 6 else 4
    cell = 0.92 / side
    taken = {(x, y) for x in range(side) for y in range(side)}
    if p.outline is not None:
        side, cell, taken, first = _cells(d, want)
    order = [first if p.outline is not None else (int(rng.integers(side)), 0)]                  # grows from a cell of the top row, always next to a room
    links: list[tuple[int, int]] = []
    while len(order) < want:
        i = int(rng.integers(len(order)))
        dx, dy = ((1, 0), (-1, 0), (0, 1), (0, -1))[int(rng.integers(4))]
        q = (order[i][0] + dx, order[i][1] + dy)
        if q in taken and q not in order:
            links.append((i, len(order)))
            order.append(q)
    extra = [(i, j) for i in range(want) for j in range(i + 1, want)
             if abs(order[i][0] - order[j][0]) + abs(order[i][1] - order[j][1]) == 1 and (i, j) not in links]
    links += [extra[int(i)] for i in rng.permutation(len(extra))[:max(1, want // 5)]]       # a few loops
    near: dict[int, list[int]] = {i: [] for i in range(want)}
    for i, j in links:
        near[i].append(j)
        near[j].append(i)
    steps, todo = {0: 0}, [0]
    while todo:
        i = todo.pop(0)
        for j in near[i]:
            if j not in steps:
                steps[j] = steps[i] + 1
                todo.append(j)
    boss = max(steps, key=lambda i: (steps[i], -len(near[i])))
    middle = [(0.04 + (x + 0.5) * cell + float(rng.uniform(-0.05, 0.05)) * cell, 0.04 + (y + 0.5) * cell + float(rng.uniform(-0.05, 0.05)) * cell)
              for x, y in order]
    for i, j in links:
        a, b = middle[i], middle[j]
        if order[i][0] == order[j][0]:                      # leaves straight, steps aside halfway, arrives straight
            m = (a[1] + b[1]) / 2
            pts = [a, (a[0], m), (b[0], m), b]
        else:
            m = (a[0] + b[0]) / 2
            pts = [a, (m, a[1]), (m, b[1]), b]
        k.level(pts, 4.6, floor, feather=0.8)
        k.way(f"corridor-{i + 1}-{j + 1}", f"Corridor {i + 1}-{j + 1}", "trail", pts, 3.6, "road", smooth=False, flatten=False)
    rooms = []
    for i, c in enumerate(middle):
        w, h = (float(v) * cell for v in rng.uniform(0.5, 0.72, 2))
        role = "entrance" if i == 0 else "boss" if i == boss else "treasure" if len(near[i]) == 1 else "fight"
        if role == "boss":
            w = h = 0.76 * cell
        name = {"entrance": "Entrance", "boss": "Boss room", "treasure": "Treasure room"}.get(role, f"Room {i + 1}")
        k.region(f"room-{i + 1}", name, "objective" if role == "boss" else "custom", oval(*c, w / 2, h / 2, 18) if role == "boss" else box(*c, w, h),
                 height=floor, feather=0.8, material="pit" if role == "boss" else "plaza")
        rooms.append({"room": i + 1, "role": role, "steps": steps[i], "links": sorted(j + 1 for j in near[i])})
        f = 0.27 if role == "boss" else 0.36
        for n, (sx, sy) in enumerate(((-1, -1), (1, 1), (1, -1), (-1, 1))[:4 if role == "boss" else 2]):
            k.add(f"light-{i + 1}-{n}", "Brazier", "brazier", (c[0] + sx * w * f, c[1] + sy * h * f), layer="objects")
        if role == "entrance":
            k.add("spawn", "Entrance", "spawn", c, scale=0.35)
        elif role == "boss":
            k.add("boss", th.name("objective_a", "Boss"), "objective", c, scale=0.6, props={"room": i + 1})
        elif role == "treasure":
            k.add(f"loot-{i + 1}", "Treasure", "loot", c, scale=1.3, props={"room": i + 1})
        else:
            for n in range(1 + min(2, steps[i] // 2)):
                t = n * 2.1 + i
                k.add(f"enemy-{i + 1}-{n}", "Enemies", "enemy_spawn", (c[0] + math.cos(t) * w * 0.2, c[1] + math.sin(t) * h * 0.2),
                      scale=0.6, props={"room": i + 1, "level": steps[i]})
    d.scatter += [_rule("rubble", th.items("town") or th.items("open"), 1.2, 3, p, height_max=0.3, slope_max=12, path_distance_min=0.6,
                        object_distance_min=1.5)]
    d.look.ambient = min(d.look.ambient, 0.75)
    d.meta["game"] = {"type": "dungeon", "rooms": rooms, "boss_room": boss + 1}
    return d
