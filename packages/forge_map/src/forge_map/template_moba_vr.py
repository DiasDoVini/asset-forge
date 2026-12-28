"""MOBA for VR: the fight is about height.

The teams face each other left and right and the map is mirrored between them, so each lane may have its own height:
the ridge lane climbs out of the base, the canyon lane goes down. Between them there is a center to fight over instead
of a middle lane (or with one, `lanes=3`): a floating island over a crater, a crater, a plateau or a temple. Jungles at
two levels, ramps, jump pads, bridges and tunnels link everything. Slopes stay walkable without discomfort in a
headset and passages are wide (see validate.vr).
"""
from __future__ import annotations

import math

from .doc import Bridge, Island, Layer, MapDoc, MapObject, MapPath, Region, Team, TerrainOp, Tunnel
from .geometry import catmull_rom, point_along
from .template_base import Option, TemplateParams, _base_doc, _ellipse, _rule
from .themes import Theme

OPTIONS = (
    Option("center", "Center", {"island": "Floating island over a crater", "crater": "Crater", "plateau": "Plateau",
                                "temple": "Temple"}),
    Option("islands", "Floating islands", {"yes": "Yes", "no": "No"}),
    Option("tunnels", "Tunnels", {"yes": "Yes", "no": "No"}),
)
BASE, RIDGE, CANYON, HIGH, LOW = 0.45, 0.72, 0.18, 0.56, 0.33          # heights, 0..1
CENTER = {"island": 0.27, "crater": 0.14, "plateau": 0.6, "temple": 0.5}


def moba_vr(p: TemplateParams, th: Theme) -> MapDoc:
    S = p.size
    center, islands, tunnels = (o.pick(p) for o in OPTIONS)
    hs = max(16.0, S * 0.2)
    d = _base_doc(p, th, "moba_vr", ["ground", "ground2", "jungle", "rock", "plaza", "lane", "trail", "pit"],
                  generator="hills", base=0.45, relief=0.34, feature_size=S / 6, height_scale=hs, symmetry="mirror_x")
    d.layers.insert(0, Layer(id="gameplay", name="Gameplay"))
    if len(d.teams) < 2:
        d.teams = [Team(id="blue", name="Blue", color="#3b82f6"), Team(id="red", name="Red", color="#ef4444")]
    A, B = d.teams[0].id, d.teams[1].id
    objs: list[MapObject] = []

    def u(x: float, y: float) -> tuple[float, float]:
        return round(x * S, 2), round(y * S, 2)

    def flip(q: tuple[float, float]) -> tuple[float, float]:
        return round(S - q[0], 2), q[1]

    def both(oid: str, name: str, kind: str, x: float, y: float, team: bool = False, **kw) -> None:
        """An object of team A's side and its mirrored twin (x, y in shares of the map)."""
        rot = kw.pop("rotation", 0.0)
        target = kw.pop("target", None)
        props = kw.pop("props", {})
        for tag, m in (("a", False), ("b", True)):
            q = flip(u(x, y)) if m else u(x, y)
            pr = dict(props)
            if target:
                pr["target"] = list(flip(u(*target)) if m else u(*target))
            objs.append(MapObject(id=f"obj-{oid}-{tag}", name=name, kind=kind, x=q[0], y=q[1], layer="gameplay",
                                  rotation=(360 - rot) % 360 if m else rot, team=(B if m else A) if team else None,
                                  props=pr, **kw))

    def ops(kind: str, pts: list[tuple[float, float]], radius: float, strength: float = 1.0, **kw) -> None:
        d.terrain.ops += [TerrainOp(type=kind, points=q, radius=radius * S, strength=strength, **kw)
                          for q in ([u(*v) for v in pts], [flip(u(*v)) for v in pts])]

    def region(rid: str, name: str, kind: str, pts: list[tuple[float, float]], team: bool = True, **kw) -> None:
        for tag, m in (("a", False), ("b", True)):
            d.regions.append(Region(id=f"region-{rid}-{tag}", name=name, kind=kind, team=(B if m else A) if team else None,
                                    polygon=[flip(u(*v)) if m else u(*v) for v in pts], **kw))

    # ---- levels: a high side (top), a low side (bottom), jungles between them and the center
    def oval(cx: float, cy: float, rx: float, ry: float, n: int = 16, jitter: float = 0.0) -> list[tuple[float, float]]:
        return [(x / 100, y / 100) for x, y in _ellipse(cx * 100, cy * 100, rx * 100, ry * 100, 0, n, jitter, p.seed)]

    region("base", th.name("base", "Base"), "base", oval(0.095, 0.5, 0.085, 0.13), material="plaza", height=BASE,
           feather=S * 0.035)
    region("jungle-high", "High jungle", "jungle", [(0.21, 0.42), (0.3, 0.29), (0.42, 0.25), (0.5, 0.25), (0.5, 0.37),
           (0.4, 0.44), (0.3, 0.46)], material="jungle", height=HIGH, feather=S * 0.05)
    region("jungle-low", "Low jungle", "jungle", [(0.21, 0.58), (0.3, 0.71), (0.42, 0.75), (0.5, 0.75), (0.5, 0.63),
           (0.4, 0.56), (0.3, 0.54)], material="jungle", height=LOW, feather=S * 0.05)
    d.regions.append(Region(id="region-center", name=th.name("objective_a", "Center"), kind="objective", material="pit",
                            polygon=_ellipse(S / 2, S / 2, S * 0.095, S * 0.09, 0, 20), height=CENTER[center],
                            feather=S * 0.07))
    ops("flatten", [(0.31, 0.19), (0.42, 0.16), (0.5, 0.15)], 0.13, height=RIDGE)
    ops("flatten", [(0.31, 0.81), (0.42, 0.84), (0.5, 0.85)], 0.13, height=CANYON)
    ops("ramp", [(0.165, 0.37), (0.31, 0.19)], 0.034, height_from=BASE, height_to=RIDGE)
    ops("ramp", [(0.165, 0.63), (0.31, 0.81)], 0.034, height_from=BASE, height_to=CANYON)
    # cliffs close the edges of the map
    ops("raise", [(0.5, 0.0), (0.12, 0.02), (0.0, 0.2), (0.0, 0.8), (0.12, 0.98), (0.5, 1.0)], 0.06)
    # the rim and the soft edge of the base would leave the spawn on a slope
    ops("ramp", [(0.012, 0.5), (0.13, 0.5)], 0.05, height_from=BASE, height_to=BASE, feather=S * 0.03)

    # ---- lanes
    half = {"high": [(0.125, 0.45), (0.165, 0.37), (0.225, 0.285), (0.31, 0.19), (0.41, 0.16), (0.5, 0.15)],
            "low": [(0.125, 0.55), (0.165, 0.63), (0.225, 0.715), (0.31, 0.81), (0.41, 0.84), (0.5, 0.85)]}
    names = {"high": "Ridge lane", "low": "Canyon lane", "mid": "Middle lane"}
    if (p.lanes or 2) >= 3:
        half["mid"] = [(0.14, 0.5), (0.25, 0.5), (0.38, 0.5), (0.5, 0.5)]
        ops("ramp", [(0.17, 0.5), (0.4, 0.5)], 0.034, height_from=BASE, height_to=CENTER[center])
    lane_w = max(8.0, S * 0.05)
    # attack from both sides of the lane: towers stand on the side of the map's edge
    for key, pts in half.items():
        line = [u(*q) for q in pts]
        full = line + [flip(q) for q in line[-2::-1]]
        lane = MapPath(id=f"path-lane-{key}", name=th.name(f"lane_{key}", names[key]), kind="lane", points=full,
                       width=lane_w, material="lane")
        d.paths.append(lane)
        curve = catmull_rom(full, step=1.0)
        side = 1 if key == "low" else -1
        for tier, t in (("inhibitor", 0.07), ("inner", 0.21), ("outer", 0.35)):
            (x, y), hd = point_along(curve, t)
            a = math.radians(hd + 90 * side)
            off = 0.0 if tier == "inhibitor" else lane_w / 2 + 2.6
            k = "inhibitor" if tier == "inhibitor" else "tower"
            both(f"{k}-{key}-{tier}", th.name(k, k.capitalize()) + f" ({key})", k, (x + math.cos(a) * off) / S,
                 (y + math.sin(a) * off) / S, team=True, rotation=round(hd, 1), props={"lane": key, "tier": tier})
        # the tower that guards the way into the base
        (x, y), hd = point_along(curve, 0.125)
        a = math.radians(hd + 90 * side)
        both(f"tower-{key}-base", th.name("tower", "Tower") + f" ({key}, base)", "tower",
             (x + math.cos(a) * (lane_w / 2 + 2.6)) / S, (y + math.sin(a) * (lane_w / 2 + 2.6)) / S, team=True,
             props={"lane": key, "tier": "base"})

    # ---- bases
    both("core", th.name("core", "Core"), "core", 0.085, 0.5, team=True, rotation=270)
    both("spawn", th.name("spawn", "Spawn"), "spawn", 0.038, 0.5, team=True, radius=S * 0.022, rotation=270)
    both("shop", th.name("shop", "Shop"), "shop", 0.05, 0.435, team=True, rotation=270)

    # ---- trails: both jungles, up to the ridge, down to the canyon and into the center
    trails = {
        "high": [(0.215, 0.3), (0.28, 0.36), (0.37, 0.34), (0.42, 0.41), (0.5, 0.5)],
        "low": [(0.215, 0.7), (0.28, 0.64), (0.37, 0.66), (0.42, 0.59), (0.5, 0.5)],
        "cross": [(0.28, 0.36), (0.265, 0.5), (0.28, 0.64)],
        "climb": [(0.37, 0.34), (0.42, 0.26), (0.43, 0.17)],
        "descent": [(0.37, 0.66), (0.42, 0.74), (0.43, 0.83)],
    }
    for key, pts in trails.items():
        for tag, m in (("a", False), ("b", True)):
            d.paths.append(MapPath(id=f"path-trail-{key}-{tag}", name=f"Trail ({key})", kind="trail", material="trail",
                                   points=[flip(u(*q)) if m else u(*q) for q in pts], width=max(4.0, S * 0.024)))

    # ---- neutral content
    for key, kind, x, y, n in (("camp_1", "camp", 0.265, 0.405, 3), ("buff_a", "buff_camp", 0.445, 0.305, 1),
                               ("camp_2", "camp", 0.265, 0.595, 2), ("buff_b", "buff_camp", 0.445, 0.695, 1)):
        both(f"camp-{key}", th.name(key, "Camp"), kind, x, y, props={"monsters": n, "camp": key})
    objs.append(MapObject(id="obj-objective-a", name=th.name("objective_a", "Objective"), kind="objective", x=S / 2,
                          y=S / 2, radius=S * 0.028, layer="gameplay", props={"objective": "objective_a"}))
    second = u(0.5, 0.5) if center == "island" else u(0.5, 0.29)
    objs.append(MapObject(id="obj-objective-b", name=th.name("objective_b", "Objective"), kind="objective", x=second[0],
                          y=second[1], radius=S * 0.022, layer="gameplay", props={"objective": "objective_b"},
                          on="island-center" if center == "island" else None))
    both("heal", th.name("heal", "Healing fountain"), "heal", 0.33, 0.5)
    both("artifact-low", th.name("artifact", "Artifact"), "artifact", 0.31, 0.735)
    for i, (x, y) in enumerate(((0.295, 0.275), (0.465, 0.775), (0.41, 0.375))):
        both(f"ward-{i}", th.name("ward_spot", "Vision spot"), "ward_spot", x, y)
        region(f"brush-{i}", "Brush", "brush", oval(x, y, 0.025, 0.014, 10, 0.15), team=False, feather=1)

    # ---- the sky: a center island at the height of the ridge and one lookout per team
    if center == "island":
        d.islands.append(Island(id="island-center", name=th.name("island_center", "Sky arena"), material="plaza",
                                polygon=_ellipse(S / 2, S / 2, S * 0.08, S * 0.075, 0, 12, 0.08, p.seed), relief=0.2,
                                altitude=round(hs * (RIDGE + 0.03), 1), thickness=max(5, S * 0.04), seed=p.seed))
        d.bridges.append(Bridge(id="bridge-ridge", name="Sky bridge", points=[u(0.5, 0.195), u(0.5, 0.435)],
                                width=max(4.0, S * 0.022), sag=0.8))
        both("pad-center", th.name("jump_pad", "Jump pad"), "jump_pad", 0.4, 0.62, target=(0.455, 0.52))
    if islands == "yes":
        for tag, m in (("a", False), ("b", True)):
            ring = _ellipse(S * 0.3, S * 0.5, S * 0.042, S * 0.05, 0, 11, 0.12, p.seed + 3)
            d.islands.append(Island(id=f"island-lookout-{tag}", name=th.name("island_side", "Lookout"), seed=p.seed + 3,
                                    polygon=[flip(q) for q in ring] if m else ring, altitude=round(hs * 0.92, 1),
                                    thickness=max(4, S * 0.03)))
        both("artifact-sky", th.name("artifact", "Artifact"), "artifact", 0.3, 0.47)
        for o in objs[-2:]:
            o.on = f"island-lookout-{o.id[-1]}"
        both("pad-lookout", th.name("jump_pad", "Jump pad"), "jump_pad", 0.235, 0.545, target=(0.3, 0.52))
    if tunnels == "yes" and "mid" in half:      # the middle lane leaves room for one, from the canyon to the center
        d.tunnels.append(Tunnel(id="tunnel-center", name="Tunnel", points=[u(0.5, 0.815), u(0.5, 0.7), u(0.5, 0.555)],
                                width=max(5.0, S * 0.028), height=4.5, max_slope=25))
    elif tunnels == "yes":
        for tag, m in (("a", False), ("b", True)):
            pts = [u(0.365, 0.8), u(0.345, 0.66), u(0.335, 0.52), u(0.335, 0.345)]
            d.tunnels.append(Tunnel(id=f"tunnel-{tag}", name="Tunnel", points=[flip(q) for q in pts] if m else pts,
                                    width=max(5.0, S * 0.028), height=4.5))
    # soften what is left of the bumps on the ways down to the center
    ops("smooth", [(0.38, 0.35), (0.42, 0.41), (0.46, 0.46)], 0.07)
    ops("smooth", [(0.38, 0.65), (0.42, 0.59), (0.46, 0.54)], 0.07)
    d.objects = objs

    # ---- scatter: jungles, cliffs and lamps; islands get a few plants of their own
    d.scatter += [
        _rule("jungle trees", th.items("jungle"), 5, max(3.0, S * 0.018), p, regions=["jungle"], path_distance_min=1.5,
              object_distance_min=1.5, slope_max=38),
        _rule("jungle decor", th.items("jungle_decor"), 1.0, 2.2, p, regions=["jungle"], path_distance_min=0.8,
              object_distance_min=1.0),
        _rule("jungle landmarks", th.items("jungle_landmark"), 0.12, 12, p, regions=["jungle"], path_distance_min=3,
              object_distance_min=5, slope_max=25),
        _rule("outer woods", th.items("forest"), 3.5, max(3.2, S * 0.02), p, slope_max=36,
              exclude_regions=["base", "jungle", "objective", "brush"], path_distance_min=2.5, object_distance_min=2),
        _rule("lane lamps", th.items("lane_edge"), 1.0, max(10.0, S * 0.07), p, paths=["lane"], mode="along_path",
              path_distance_max=1.0, align_to_path=True, object_distance_min=2.5, exclude_regions=["base"]),
        _rule("base decor", th.items("base_decor"), 0.5, 7.0, p, regions=["base"], object_distance_min=4,
              path_distance_min=1.5),
        _rule("brush", th.items("brush"), 40, 1.3, p, regions=["brush"], object_distance_min=0.5),
    ]
    if d.islands:
        d.scatter.append(_rule("island plants", th.items("brush") + th.items("open"), 3, 2.4, p, on=["islands"],
                               object_distance_min=1.5))
    d.meta.update({"lanes": list(half), "symmetry": "mirror_x", "teams": [A, B], "vr": True})
    d.add_volume_layers()
    return d
