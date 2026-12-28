"""Layouts for VR: arena shooter, wave shooter, climbing and a social hub.

All of them stay comfortable in a headset: slopes are gentle, edges have rails or a wall, and teleport anchors a short
jump apart reach everywhere, for people who cannot use smooth movement (validate.vr checks it). `meta["vr"]` marks them;
`meta["game"]["play_area_m"]` is the free space they expect at home.
"""
from __future__ import annotations

import math

import numpy as np

from .doc import Bridge, Island, MapDoc, MaterialRule
from .kinds import kind
from .template_base import Option, TemplateParams, _base_doc, _rule
from .template_games import Plan, Share, oval, polar, two_teams
from .themes import Theme

PLAY_AREA = 2.0                                             # meters, side of the free space at home
MID = (0.5, 0.5)


def _anchors(k: Plan, points: list[Share], gap: float = 1.6, name: str = "Teleport") -> None:
    """Teleport anchors at the points that have room."""
    things = [(o.x, o.y, max(gap, kind(o.kind).radius * o.scale + 0.6 if kind(o.kind).blocks else 0))
              for o in k.d.objects if o.kind != "spawn"]
    n = 0
    for q in points:
        x, y = k.u(q)
        if all(math.hypot(x - ox, y - oy) > g for ox, oy, g in things):
            n += 1
            k.add(f"anchor-{n}", f"{name} {n}", "teleport_anchor", q, props={"play_area": PLAY_AREA})


def _rim(k: Plan, inner: float, height: float) -> None:
    """High ground all around, right outside the play space: a wall nobody has to be told about."""
    for r in (inner + 0.07, inner + 0.15, inner + 0.23):
        ring = oval(*MID, r, r, 40)
        k.level([*ring, ring[0]], k.S * 0.1, height, feather=1.5)


ARENA = (Option("center", "Center", {"tower": "Platform with ramps", "pit": "Sunken pit", "open": "Open ground"}),
         Option("teams", "Players", {"2": "Two teams", "ffa": "Everyone for themselves"}))


def vr_arena(p: TemplateParams, th: Theme) -> MapDoc:
    S = p.size
    center, players = (o.pick(p) for o in ARENA)
    hs = 10.0
    floor, high = 0.35, {"tower": 0.55, "pit": 0.17, "open": 0.35}[center]
    d = _base_doc(p, th, "vr_arena", ["plaza", "ground2", "rock", "pit", "road"], generator="flat", base=floor, relief=0.0, height_scale=hs)
    d.materials[1].rule = None
    d.materials[2].rule = MaterialRule(height_min=0.7, coverage=1.0)
    k = Plan(d)
    A, B = two_teams(d)
    _rim(k, 0.44, 0.9)
    if center != "open":
        k.region("center", "Center", "objective", oval(*MID, 0.11, 0.11, 20), height=high, feather=1.0, material="pit")
        run = abs(high - floor) * hs / math.tan(math.radians(15)) / S     # how long a ramp of 15 degrees is
        for i in range(4):
            q = [polar(MID, 45 + 90 * i, r) for r in (0.09, 0.11 + run)]
            k.level(q, 4.4, high, floor, feather=0.6)
            k.way(f"ramp-{i + 1}", f"Ramp {i + 1}", "trail", q, 3.4, "road", flatten=False, smooth=False)
    k.add("prize", th.name("artifact", "Relic"), "artifact", MID, props={"respawn_s": 60})
    if players == "2":
        for i in range(4):
            y = 0.5 + (i - 1.5) * 0.07
            k.add(f"spawn-a-{i + 1}", f"Player {i + 1}", "spawn", (0.12, y), scale=0.16, team=A, rotation=270)
            k.add(f"spawn-b-{i + 1}", f"Player {i + 1}", "spawn", (0.88, 1 - y), scale=0.16, team=B, rotation=90)
    else:
        for i in range(8):
            deg = 22.5 + 45 * i
            k.add(f"spawn-{i + 1}", f"Player {i + 1}", "spawn", polar(MID, deg, 0.38), scale=0.16, rotation=round((deg + 90) % 360, 1))
    # chest-high cover, the same for both sides: something to duck behind for real
    for i, (x, y) in enumerate(((0.24, 0.42), (0.22, 0.62), (0.3, 0.25), (0.33, 0.74), (0.34, 0.4), (0.42, 0.18), (0.45, 0.8), (0.3, 0.56))):
        for tag, q in (("a", (x, y)), ("b", (1 - x, 1 - y))):
            k.add(f"cover-{i + 1}-{tag}", "Cover", "crate", q, scale=1.3, rotation=(i * 40) % 90, layer="objects")
    for i, (q, rot) in enumerate((((0.5, 0.12), 0), ((0.5, 0.88), 180), ((0.2, 0.5), 270), ((0.8, 0.5), 90))):
        k.add(f"pickup-{i + 1}", "Weapons", "pickup", q, rotation=rot)
    _anchors(k, [*(polar(MID, a, r) for r, n in ((0.37, 16), (0.24, 10)) for a in np.arange(n) * 360 / n + 7), (0.5, 0.57), (0.5, 0.43)])
    d.scatter += [_rule("outside", th.items("forest"), 4, 3.5, p, height_min=0.8, slope_max=20)]
    d.meta.update({"vr": True, "game": {"type": "vr_arena", "players": 8, "play_area_m": PLAY_AREA}})
    return d


WAVES = (Option("arc", "Enemies come from", {"front": "The front (180°)", "around": "All around (360°)"}),)


def vr_waves(p: TemplateParams, th: Theme) -> MapDoc:
    """The player holds a small platform, jumps between three stands on it and shoots what comes along the ways."""
    S = p.size
    around = WAVES[0].pick(p) == "around"
    d = _base_doc(p, th, "vr_waves", ["ground", "ground2", "rock", "lane", "plaza"], generator="hills", base=0.3, relief=0.1,
                  feature_size=S / 4, height_scale=12.0)
    k = Plan(d)
    A, _ = two_teams(d)
    home = MID if around else (0.5, 0.78)
    _rim(k, 0.45, 0.85)
    starts = [polar(MID, 60 * i + 30, 0.38) for i in range(6)] if around else [(0.16, 0.62), (0.3, 0.2), (0.7, 0.2), (0.84, 0.62)]
    for i, q in enumerate(starts):
        far = math.dist(q, home)
        deg = math.degrees(math.atan2(q[1] - home[1], q[0] - home[0]))
        half = polar(home, deg + (13 if i % 2 else -13), far * 0.6)
        lane = k.way(f"lane-{i + 1}", f"Enemy way {i + 1}", "lane", [q, half, polar(home, deg, 0.12)], 6.0, "lane")
        k.add(f"enemy-{i + 1}", f"Enemy spawn {i + 1}", "enemy_spawn", q, props={"path": lane.id})
        k.add(f"target-{i + 1}", f"Target {i + 1}", "target", polar(half, deg + (90 if i % 2 else -90), 5.5 / S), rotation=round((deg + 90) % 360, 1))
        k.add(f"barricade-{i + 1}", "Barricade", "fence", polar(home, deg + 22, 0.17), rotation=round((deg + 112) % 360, 1), scale=1.2, layer="objects")
    k.region("platform", "Platform", "base", oval(*home, 0.085, 0.085, 20), height=0.42, feather=0.8, material="plaza", team=A)
    k.add("core", th.name("core", "Core"), "core", (home[0], home[1] + 0.045), scale=0.3, team=A)
    k.add("spawn", "Player", "spawn", (home[0], home[1] - 0.035), scale=0.14, team=A, rotation=180)
    for i, x in enumerate((-0.026, 0.026)):
        k.add(f"pickup-{i + 1}", "Weapons", "pickup", (home[0] + x, home[1] - 0.06))
    _anchors(k, [(home[0], home[1] - 0.03), (home[0] - 0.052, home[1]), (home[0] + 0.052, home[1])], name="Stand")
    d.scatter += [_rule("outside", th.items("forest"), 3, 3.5, p, path_distance_min=3, height_min=0.6, slope_max=25),
                  _rule("open", th.items("open"), 0.8, 3, p, path_distance_min=1.5, exclude_regions=["base"], object_distance_min=2, height_max=0.4)]
    d.meta.update({"vr": True, "game": {"type": "vr_waves", "waves": 15, "arc": 360 if around else 180, "play_area_m": PLAY_AREA,
                                        "stationary": True}})
    return d


CLIMB = (Option("height", "Height", {"normal": "24 m", "short": "12 m", "tall": "36 m"}),
         Option("islands", "Floating islands", {"yes": "Yes", "no": "No"}))
STEP = 4.0                                                  # meters between ledges: the height of a climbing wall
TURN = 100                                                  # degrees around the mountain from one wall to the next


def vr_climb(p: TemplateParams, th: Theme) -> MapDoc:
    """A mountain in steps: a climbing wall takes you to the next ledge, where a checkpoint waits."""
    S = p.size
    floors = {"short": 3, "normal": 6, "tall": 9}[CLIMB[0].pick(p)]
    ground = 0.1
    hs = round(floors * STEP / 0.8, 2)
    d = _base_doc(p, th, "vr_climb", ["ground", "ground2", "rock", "plaza", "trail", "snow"], generator="hills", base=ground,
                  relief=0.03, feature_size=S / 4, height_scale=hs)
    d.materials[5].rule = MaterialRule(height_min=0.84, slope_max=30, coverage=0.9, noise=0.3)
    k = Plan(d)
    c = (0.5, 0.46)
    ledge = max(0.32 / floors, 5.2 / S)                     # how wide each ledge is, in shares
    radius = [min(0.42, ledge * floors + 0.05) - i * ledge for i in range(floors)]
    anchors: list[Share] = [(0.5, 0.93), (0.44, 0.9), (0.56, 0.9)]
    for i, r in enumerate(radius):
        k.region(f"ledge-{i + 1}", f"Ledge {i + 1}", "custom", oval(*c, r, r, 36), height=round(ground + (i + 1) * STEP / hs, 4),
                 feather=0.6, material="plaza" if i % 2 else "ground")
        deg = 90 + TURN * i
        k.add(f"wall-{i + 1}", f"Climbing wall {i + 1}", "climb_wall", polar(c, deg, r + 0.9 / S), rotation=round((deg - 90) % 360, 1),
              props={"ledge": i + 1, "height": STEP})
        if i == floors - 1:
            anchors += [polar(c, deg + 15, v) for v in np.arange(r - 2 / S, 0.01, -5 / S)]
            break
        mid = r - ledge / 2
        k.add(f"checkpoint-{i + 1}", f"Checkpoint {i + 1}", "flag", polar(c, deg - math.degrees(3 / S / mid), mid), scale=0.5, props={"order": i + 1})
        step = math.degrees(6.5 / S / mid)                  # anchors along the ledge, to the next wall
        anchors += [polar(c, deg + a, mid) for a in np.linspace(0, TURN, max(2, math.ceil(TURN / step) + 1))]
    k.add("goal", "Summit", "artifact", c, props={"goal": True})
    k.add("spawn", "Start", "spawn", (0.5, 0.93), scale=0.4, rotation=180)
    k.way("approach", "Way to the wall", "trail", [(0.5, 0.95), (0.5, 0.9), (0.5, c[1] + radius[0] + 3 / S)], 4.0, "trail", flatten=False)
    if CLIMB[1].pick(p) == "yes":                           # a bonus: bridges from the summit
        for i, q in enumerate(((0.16, 0.13), (0.84, 0.13))):
            deg = math.degrees(math.atan2(q[1] - c[1], q[0] - c[0]))
            d.islands.append(Island(id=f"island-{i + 1}", name=f"Lookout {i + 1}", polygon=[k.u(v) for v in oval(*q, 0.07, 0.07, 10)],
                                    altitude=round(ground * hs + floors * STEP + 0.5, 2), thickness=6, relief=0.0))
            d.bridges.append(Bridge(id=f"bridge-{i + 1}", name=f"Bridge {i + 1}", width=2.6, sag=0.5,
                                    points=[k.u(polar(c, deg, radius[-1] - 1.2 / S)), k.u(polar(q, deg + 180, 0.05))]))
            k.add(f"relic-{i + 1}", th.name("artifact", "Relic"), "artifact", q, on=f"island-{i + 1}")
    _anchors(k, anchors, 1.2)
    low = {"height_max": 0.2, "slope_max": 20, "exclude_regions": ["custom"]}
    d.scatter += [_rule("forest", th.items("forest"), 3, 4, p, path_distance_min=3, object_distance_min=5, **low),
                  _rule("open", th.items("open"), 0.8, 3.5, p, path_distance_min=2, object_distance_min=4, **low)]
    d.meta.update({"vr": True, "game": {"type": "vr_climb", "ledges": floors, "climb_m": floors * STEP, "play_area_m": PLAY_AREA}})
    return d


HUB = (Option("portals", "Portals to games", {"6": "6", "4": "4", "8": "8"}), Option("water", "Pond", {"yes": "Yes", "no": "No"}))


def vr_hub(p: TemplateParams, th: Theme) -> MapDoc:
    """Where people meet before and after a game: plaza, stage, shop, a shooting range and portals."""
    S = p.size
    n, water = int(HUB[0].pick(p)), HUB[1].pick(p) == "yes"
    floor = 0.35
    d = _base_doc(p, th, "vr_hub", ["ground", "ground2", "rock", "plaza", "road", "riverbed"], generator="hills", base=floor, relief=0.12,
                  feature_size=S / 4, height_scale=10.0)
    k = Plan(d)
    _rim(k, 0.45, 0.8)
    k.region("plaza", "Plaza", "plaza", oval(*MID, 0.2, 0.2, 24), height=floor, feather=4, material="plaza")
    angles = [180 + 180 / (n - 1) * i for i in range(n)]    # half a circle at the back, all in sight on arrival
    for i, deg in enumerate(angles):
        k.way(f"way-{i + 1}", f"Way {i + 1}", "trail", [polar(MID, deg, 0.17), polar(MID, deg, 0.36)], 3.5, "road", smooth=False)
        k.add(f"portal-{i + 1}", f"Portal {i + 1}", "portal", polar(MID, deg, 0.36), scale=0.9, rotation=round((deg + 90) % 360, 1),
              props={"scene": f"game_{i + 1}"})
    k.add("spawn", "Arrival", "spawn", (0.5, 0.64), scale=0.4, rotation=180)
    k.region("stage", "Stage", "custom", oval(0.5, 0.4, 0.07, 0.04, 16), height=round(floor + 0.05, 3), feather=2, material="road")
    k.add("shop", th.name("shop", "Shop"), "shop", (0.36, 0.6), rotation=300)
    k.add("mirror", "Mirror", "statue", (0.62, 0.6), layer="objects")
    k.region("range", "Shooting range", "custom", oval(0.8, 0.68, 0.07, 0.09, 14), height=floor, feather=2, material="ground2")
    k.way("way-range", "Way to the range", "trail", [(0.66, 0.6), (0.77, 0.65)], 3.0, "road", smooth=False)
    for i in range(3):
        k.add(f"target-{i + 1}", f"Target {i + 1}", "target", (0.77 + i * 0.03, 0.75), rotation=180)
    k.add("pickup", "Practice weapons", "pickup", (0.82, 0.63))
    if water:
        k.region("pond", "Pond", "water", oval(0.24, 0.76, 0.07, 0.05, 14), material="riverbed", depth=0.6, bank=0.25, feather=2)
    for i in range(8):
        k.add(f"lamp-{i + 1}", "Lamp", "lamp", polar(MID, 45 * i + 22.5, 0.195), layer="objects")
    _anchors(k, [MID, *(polar(MID, 45 * i, 0.13) for i in range(8)), *(polar(MID, a, 0.26) for a in angles), (0.71, 0.63), (0.79, 0.63)])
    d.scatter += [_rule("garden", th.items("open"), 1.2, 3, p, path_distance_min=1.5, object_distance_min=2.5, height_max=0.5,
                        exclude_regions=["plaza", "custom"]),
                  _rule("outside", th.items("forest"), 4, 3.5, p, height_min=0.7, slope_max=25)]
    d.meta.update({"vr": True, "game": {"type": "vr_hub", "portals": n, "play_area_m": PLAY_AREA}})
    return d
