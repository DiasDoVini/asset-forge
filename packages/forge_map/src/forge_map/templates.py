"""Layout templates: each builds a complete, editable map document for a theme (themes.py).

- blank        flat ground in the theme's materials
- island       island with beach, forest and a ring road
- highlands    mountains, rock slopes, snow peaks and a winding road
- river_valley valley with a river, a road with a bridge, a village and forests
- town         plaza, street grid and buildings
- arena        round arena with walls, cover and spawn points
- moba         three-lane (or one/two-lane) MOBA: bases, cores, towers, inhibitors, jungle with camps, river,
               neutral objectives, artifacts and brush; point-symmetric so both teams get the same map
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

from .doc import (Layer, MapDoc, MapObject, MapPath, Material, MaterialRule, Region, ScatterRule, Team, Terrain,
                  TerrainOp)
from .geometry import catmull_rom, point_along
from .themes import Theme, theme as get_theme


@dataclass
class TemplateParams:
    size: float = 128.0
    seed: int = 1
    theme: str = "verdant_fantasy"
    lanes: int = 3                                      # moba: 1, 2 or 3
    resolution: int | None = None
    density: float = 1.0                                # multiplies every scatter density
    options: dict[str, Any] = field(default_factory=dict)


@dataclass
class Template:
    id: str
    title: str
    description: str
    build: Callable[[TemplateParams, Theme], MapDoc]
    default_size: float = 128.0

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "description": self.description, "default_size": self.default_size}


def _rule(name: str, items, density: float, min_distance: float, p: TemplateParams, **kw) -> ScatterRule:
    return ScatterRule(id=f"scatter-{name}", name=name, items=items, density=density * p.density,
                       min_distance=min_distance, **kw)


def _base_doc(p: TemplateParams, th: Theme, template: str, roles: list[str], **terrain: Any) -> MapDoc:
    res = p.resolution or (257 if p.size <= 96 else 385 if p.size <= 160 else 513)
    mats = [th.material(r) for r in roles]
    return MapDoc(name=template, size=(p.size, p.size), seed=p.seed, theme=th.prompt, theme_preset=th.id,
                  template=template, terrain=Terrain(resolution=res, **terrain), materials=mats,
                  look=th.look.model_copy(), teams=[t.model_copy() for t in th.teams])


def _ellipse(cx: float, cy: float, rx: float, ry: float, rot: float = 0.0, n: int = 14,
             jitter: float = 0.0, seed: int = 0) -> list[tuple[float, float]]:
    rng = np.random.default_rng(seed)
    out = []
    a0 = math.radians(rot)
    for i in range(n):
        a = i * 2 * math.pi / n
        k = 1 + (rng.uniform(-jitter, jitter) if jitter else 0)
        x, y = rx * math.cos(a) * k, ry * math.sin(a) * k
        out.append((round(cx + x * math.cos(a0) - y * math.sin(a0), 2), round(cy + x * math.sin(a0) + y * math.cos(a0), 2)))
    return out


# ---------------------------------------------------------------- simple templates

def blank(p: TemplateParams, th: Theme) -> MapDoc:
    return _base_doc(p, th, "blank", ["ground", "ground2"], generator="flat", base=0.3, relief=0.2, height_scale=6)


def island(p: TemplateParams, th: Theme) -> MapDoc:
    S = p.size
    d = _base_doc(p, th, "island", ["ground", "ground2", "sand", "rock", "road"], generator="island", base=0.5,
                  relief=0.5, feature_size=S / 3, height_scale=max(10, S / 8), water_level=0.16)
    d.materials[2].rule = MaterialRule(height_max=0.24, coverage=1.0, noise=0.25)
    ring = _ellipse(S / 2, S / 2, S * 0.24, S * 0.2, 10, 10, 0.12, p.seed)
    d.paths.append(MapPath(id="path-ring", name="Ring road", kind="road", points=ring, closed=True, width=5,
                           material="road"))
    d.scatter += [
        _rule("forest", th.items("forest"), 4, 3.5, p, height_min=0.3, path_distance_min=2),
        _rule("shore", th.items("riverbank"), 1.5, 2.5, p, height_max=0.3),
        _rule("open", th.items("open"), 0.6, 3.0, p),
    ]
    return d


def highlands(p: TemplateParams, th: Theme) -> MapDoc:
    S = p.size
    d = _base_doc(p, th, "highlands", ["ground", "ground2", "rock", "snow", "road"], generator="mountains",
                  base=0.35, relief=0.7, feature_size=S / 4, height_scale=max(20, S / 5), erosion=8)
    d.materials[3].rule = MaterialRule(height_min=0.72, coverage=1.0, noise=0.35)
    road = catmull_rom([(S * 0.05, S * 0.85), (S * 0.3, S * 0.7), (S * 0.45, S * 0.45), (S * 0.7, S * 0.35),
                        (S * 0.95, S * 0.12)], step=S / 12)
    d.paths.append(MapPath(id="path-road", name="Pass road", kind="road", points=road[::2] + [road[-1]], width=6,
                           material="road"))
    d.scatter += [
        _rule("forest", th.items("forest"), 3, 3.5, p, height_max=0.62, slope_max=30, path_distance_min=2),
        _rule("rocks", th.items("open"), 0.8, 4, p, slope_max=40),
    ]
    return d


def river_valley(p: TemplateParams, th: Theme) -> MapDoc:
    S = p.size
    d = _base_doc(p, th, "river_valley", ["ground", "ground2", "rock", "road", "plaza", "riverbed"],
                  generator="valley", base=0.2, relief=0.6, feature_size=S / 3, height_scale=max(12, S / 8))
    river = [(S * 0.5, 0), (S * 0.46, S * 0.3), (S * 0.55, S * 0.55), (S * 0.48, S * 0.8), (S * 0.52, S)]
    d.paths.append(MapPath(id="path-river", name="River", kind="river", points=river, width=max(6, S * 0.06),
                           material="riverbed", flatten=False, carve=2.0))
    d.paths.append(MapPath(id="path-road", name="Road", kind="road", points=[(0, S * 0.62), (S * 0.3, S * 0.6),
                           (S * 0.7, S * 0.66), (S, S * 0.6)], width=5, material="road"))
    village = Region(id="region-village", name="Village", kind="town", material="plaza", height=0.25,
                     polygon=_ellipse(S * 0.72, S * 0.72, S * 0.1, S * 0.08, 0, 10))
    d.regions.append(village)
    for i, (dx, dy) in enumerate(((-0.06, -0.03), (0.05, -0.04), (0.0, 0.05), (0.07, 0.03))):
        d.objects.append(MapObject(id=f"obj-house-{i}", name=f"House {i + 1}", kind="building",
                                   x=S * (0.72 + dx), y=S * (0.72 + dy), rotation=15 * i))
    d.scatter += [
        _rule("forest", th.items("forest"), 3.5, 3.5, p, exclude_regions=["town"], path_distance_min=2, slope_max=35),
        _rule("riverbank", th.items("riverbank"), 3, 2, p, paths=["river"], path_distance_max=3,
              path_distance_min=0),
        _rule("town", th.items("town"), 1.5, 2.5, p, regions=["town"]),
    ]
    return d


def town(p: TemplateParams, th: Theme) -> MapDoc:
    S = p.size
    d = _base_doc(p, th, "town", ["ground", "ground2", "road", "plaza"], generator="flat", base=0.3, relief=0.15,
                  height_scale=4)
    d.regions.append(Region(id="region-plaza", name="Plaza", kind="plaza", material="plaza",
                            polygon=[(S * 0.4, S * 0.4), (S * 0.6, S * 0.4), (S * 0.6, S * 0.6), (S * 0.4, S * 0.6)],
                            feather=1))
    n = 4
    for i in range(1, n):
        t = S * i / n
        d.paths.append(MapPath(id=f"path-ns-{i}", name=f"Street {i}", kind="road", points=[(t, 0), (t, S)], width=6,
                               material="road", smooth=False))
        d.paths.append(MapPath(id=f"path-ew-{i}", name=f"Avenue {i}", kind="road", points=[(0, t), (S, t)], width=6,
                               material="road", smooth=False))
    k = 0
    for i in range(n):
        for j in range(n):
            cx, cy = S * (i + 0.5) / n, S * (j + 0.5) / n
            if abs(cx - S / 2) < S * 0.13 and abs(cy - S / 2) < S * 0.13:
                d.objects.append(MapObject(id="obj-fountain", name="Fountain", kind="statue", x=cx, y=cy, scale=1.5))
                continue
            for dx, dy in ((-0.25, -0.25), (0.25, -0.25), (-0.25, 0.25), (0.25, 0.25)):
                k += 1
                d.objects.append(MapObject(id=f"obj-building-{k}", name=f"Building {k}", kind="building",
                                           x=cx + dx * S / n, y=cy + dy * S / n, scale=0.9))
    d.scatter += [_rule("street", th.items("lane_edge"), 2, 10, p, paths=["road"], path_distance_min=0.3,
                        path_distance_max=1.2, align_to_path=True, object_distance_min=1)]
    return d


def arena(p: TemplateParams, th: Theme) -> MapDoc:
    S = p.size
    d = _base_doc(p, th, "arena", ["ground", "plaza", "ground2"], generator="hills", base=0.5, relief=0.25,
                  height_scale=8)
    ring = _ellipse(S / 2, S / 2, S * 0.4, S * 0.4, 0, 24)
    d.regions.append(Region(id="region-arena", name="Arena floor", kind="plaza", material="plaza", polygon=ring,
                            height=0.35, feather=3))
    d.paths.append(MapPath(id="path-wall", name="Arena wall", kind="wall", points=_ellipse(S / 2, S / 2, S * 0.42,
                           S * 0.42, 0, 32), closed=True, width=1.5, flatten=False))
    for i in range(4):
        a = math.radians(45 + 90 * i)
        d.objects.append(MapObject(id=f"obj-spawn-{i}", name=f"Spawn {i + 1}", kind="spawn",
                                   x=S / 2 + math.cos(a) * S * 0.3, y=S / 2 + math.sin(a) * S * 0.3, radius=4))
    for i in range(6):
        a = math.radians(60 * i)
        d.objects.append(MapObject(id=f"obj-cover-{i}", name=f"Cover {i + 1}", kind="ruin",
                                   x=S / 2 + math.cos(a) * S * 0.16, y=S / 2 + math.sin(a) * S * 0.16, rotation=60 * i))
    d.objects.append(MapObject(id="obj-center", name=th.name("artifact", "Artifact"), kind="artifact", x=S / 2, y=S / 2))
    d.scatter += [_rule("outside", th.items("forest"), 3, 3.5, p, exclude_regions=["plaza"])]
    return d


# ---------------------------------------------------------------- MOBA

def _mirror(pt: tuple[float, float], S: float) -> tuple[float, float]:
    """Point symmetry through the map center: team A's layout becomes team B's."""
    return round(S - pt[0], 2), round(S - pt[1], 2)


def moba(p: TemplateParams, th: Theme) -> MapDoc:
    S = p.size
    lanes_n = max(1, min(3, p.lanes))
    d = _base_doc(p, th, "moba", ["ground", "ground2", "jungle", "rock", "plaza", "lane", "trail", "pit",
                                  "riverbed"], generator="hills", base=0.38, relief=0.14, feature_size=S / 5,
                  height_scale=max(6, S / 20))
    d.name = "moba"
    d.layers.insert(0, Layer(id="gameplay", name="Gameplay"))
    if len(d.teams) < 2:
        d.teams = [Team(id="blue", name="Blue", color="#3b82f6"), Team(id="red", name="Red", color="#ef4444")]
    A, B = d.teams[0].id, d.teams[1].id
    u = lambda x, y: (round(x * S, 2), round(y * S, 2))  # noqa: E731

    def both(obj: MapObject) -> list[MapObject]:
        """The object for team A and its mirrored twin for team B."""
        mx, my = _mirror((obj.x, obj.y), S)
        tid = re.sub(r"-a(?=-|$)", "-b", obj.id, count=1)
        twin = obj.model_copy(update={"id": tid if tid != obj.id else obj.id + "-b", "x": mx, "y": my, "rotation": (obj.rotation + 180) % 360,
                                      "team": B if obj.team == A else obj.team})
        return [obj, twin]

    # ---- river first (lanes cross it on fords/bridges)
    river = MapPath(id="path-river", name=th.name("river", "River"), kind="river", material="riverbed",
                    points=[u(0.12, 0.12), u(0.22, 0.25), u(0.36, 0.37), u(0.5, 0.5), u(0.64, 0.63), u(0.78, 0.75),
                            u(0.88, 0.88)], width=S * 0.07, flatten=False, carve=max(1.2, S / 100))
    d.paths.append(river)

    # ---- lanes: from team A's core (bottom-left) to team B's core (top-right)
    lane_pts = {
        "top": [u(0.13, 0.8), u(0.1, 0.58), u(0.1, 0.25), u(0.14, 0.14), u(0.25, 0.1), u(0.58, 0.1), u(0.8, 0.13)],
        "mid": [u(0.17, 0.83), u(0.33, 0.66), u(0.5, 0.5), u(0.67, 0.34), u(0.83, 0.17)],
        "bot": [u(0.2, 0.87), u(0.42, 0.9), u(0.75, 0.9), u(0.86, 0.86), u(0.9, 0.75), u(0.9, 0.42), u(0.87, 0.2)],
    }
    chosen = {1: ["mid"], 2: ["top", "bot"], 3: ["top", "mid", "bot"]}[lanes_n]
    lane_w = max(6.0, S * 0.055)
    lanes = {}
    for name in chosen:
        lp = MapPath(id=f"path-lane-{name}", name=th.name(f"lane_{name}", f"{name.capitalize()} lane"), kind="lane",
                     points=lane_pts[name], width=lane_w, material="lane")
        d.paths.append(lp)
        lanes[name] = lp

    # ---- bases (raised plazas) for both teams
    base_a = [u(0.0, 0.69), u(0.17, 0.69), u(0.31, 0.83), u(0.31, 1.0), u(0.0, 1.0)]
    d.regions.append(Region(id="region-base-a", name=th.name("base", "Base") + " — " + d.teams[0].name, kind="base",
                            polygon=base_a, material="plaza", height=0.46, feather=6, team=A))
    d.regions.append(Region(id="region-base-b", name=th.name("base", "Base") + " — " + d.teams[1].name, kind="base",
                            polygon=[_mirror(q, S) for q in base_a], material="plaza", height=0.46, feather=6, team=B))

    # ---- jungle quadrants (team A side; team B gets the mirror)
    jungles_a = {
        "west": [u(0.14, 0.21), u(0.14, 0.66), u(0.25, 0.66), u(0.43, 0.5)],
        "south": [u(0.33, 0.75), u(0.5, 0.57), u(0.79, 0.86), u(0.33, 0.86)],
    }
    if "top" not in lanes:
        jungles_a["west"] = [u(0.04, 0.12), u(0.04, 0.66), u(0.25, 0.66), u(0.43, 0.5)]
    if "bot" not in lanes:
        jungles_a["south"] = [u(0.33, 0.75), u(0.5, 0.57), u(0.88, 0.96), u(0.33, 0.96)]
    for side, poly in jungles_a.items():
        d.regions.append(Region(id=f"region-jungle-a-{side}", name=f"Jungle {side} — {d.teams[0].name}",
                                kind="jungle", polygon=poly, material="jungle", feather=5, team=A))
        d.regions.append(Region(id=f"region-jungle-b-{side}", name=f"Jungle {side} — {d.teams[1].name}",
                                kind="jungle", polygon=[_mirror(q, S) for q in poly], material="jungle", feather=5,
                                team=B))

    # ---- core, nexus towers, spawn, shop
    core = MapObject(id="obj-core-a", name=th.name("core", "Core"), kind="core", x=S * 0.12, y=S * 0.88, team=A,
                     layer="gameplay", rotation=-45)
    objs = both(core)
    for i, (dx, dy) in enumerate(((0.05, -0.015), (0.015, -0.05))):
        objs += both(MapObject(id=f"obj-nexus-tower-a-{i}", name=th.name("tower", "Tower") + " (nexus)", kind="tower",
                               x=round(core.x + dx * S, 2), y=round(core.y + dy * S, 2), team=A, layer="gameplay",
                               props={"tier": "nexus"}))
    objs += both(MapObject(id="obj-spawn-a", name=th.name("spawn", "Spawn"), kind="spawn", x=S * 0.045, y=S * 0.955,
                           radius=S * 0.035, team=A, layer="gameplay"))
    objs += both(MapObject(id="obj-shop-a", name=th.name("shop", "Shop"), kind="shop", x=S * 0.03, y=S * 0.89,
                           team=A, layer="gameplay"))

    # ---- towers and inhibitors along every lane (fractions of the lane from team A's end)
    tiers = [("inhibitor", 0.11), ("inner", 0.24), ("outer", 0.37)] if lanes_n > 1 else \
        [("inhibitor", 0.13), ("inner", 0.27), ("outer", 0.4)]
    for name, lp in lanes.items():
        pts = catmull_rom(lp.points, step=1.0)
        (ix, iy), hd = point_along(pts, 0.045)
        objs += both(MapObject(id=f"obj-inhib-a-{name}", name=th.name("inhibitor", "Inhibitor") + f" ({name})",
                               kind="inhibitor", x=round(ix, 2), y=round(iy, 2), rotation=round(hd, 1), team=A,
                               layer="gameplay", props={"lane": name}))
        for tier, t in tiers:
            (tx, ty), hd = point_along(pts, t)
            a = math.radians(hd + 90)
            off = lp.width * 0.5 + 2.5
            objs += both(MapObject(id=f"obj-tower-a-{name}-{tier}", name=th.name("tower", "Tower") + f" ({name}, {tier})",
                                   kind="tower", x=round(tx + math.cos(a) * off, 2), y=round(ty + math.sin(a) * off, 2),
                                   team=A, layer="gameplay", props={"lane": name, "tier": tier}))

    # ---- jungle camps (team-side, neutral monsters)
    camps_a = [("buff_a", "buff_camp", 0.24, 0.47, 1), ("camp_1", "camp", 0.19, 0.33, 3),
               ("camp_2", "camp", 0.22, 0.6, 2), ("buff_b", "buff_camp", 0.53, 0.73, 1),
               ("camp_3", "camp", 0.42, 0.8, 4), ("camp_4", "camp", 0.66, 0.81, 2)]
    buff_colors = {"buff_a": "#60a5fa", "buff_b": "#ef4444"}
    for key, k, x, y, monsters in camps_a:
        objs += both(MapObject(id=f"obj-camp-a-{key}", name=th.name(key, "Camp"), kind=k, x=S * x, y=S * y,
                               layer="gameplay", props={"monsters": monsters, "color": buff_colors.get(key),
                                                        "camp": key, "side": "a"}))
    # trails through each jungle
    trail_a = {
        "west": [u(0.1, 0.4), u(0.19, 0.33), u(0.24, 0.47), u(0.22, 0.6), u(0.3, 0.6), u(0.38, 0.47)],
        "south": [u(0.33, 0.8), u(0.42, 0.8), u(0.53, 0.73), u(0.66, 0.81), u(0.62, 0.66)],
    }
    for side, pts in trail_a.items():
        for tag, pp in (("a", pts), ("b", [_mirror(q, S) for q in pts])):
            d.paths.append(MapPath(id=f"path-trail-{tag}-{side}", name=f"Jungle trail {side}", kind="trail",
                                   points=pp, width=max(3.0, S * 0.022), material="trail"))

    # ---- neutral objectives in river pits (one per side of the mid lane), river spirits
    for key, x, y, color in (("objective_a", 0.3, 0.25, "#c084fc"), ("objective_b", 0.7, 0.75, "#f97316")):
        cx, cy = S * x, S * y
        objs.append(MapObject(id=f"obj-{key}", name=th.name(key, "Objective"), kind="objective", x=cx, y=cy,
                              radius=S * 0.03, layer="gameplay", props={"color": color, "objective": key}))
        d.regions.append(Region(id=f"region-pit-{key}", name=th.name(key, "Objective") + " pit", kind="objective",
                                polygon=_ellipse(cx, cy, S * 0.055, S * 0.05, 45, 18), material="pit", height=0.3,
                                feather=3))
        open_dir = 45 if key == "objective_a" else 225   # the pit opens toward the river
        ring = [(cx + math.cos(math.radians(a)) * S * 0.06, cy + math.sin(math.radians(a)) * S * 0.06)
                for a in range(open_dir + 50, open_dir + 311, 15)]
        d.paths.append(MapPath(id=f"path-pit-wall-{key}", name="Pit wall", kind="wall", points=ring, width=1.4,
                               flatten=False))
    objs.append(MapObject(id="obj-river-spirit-a", name=th.name("river_spirit", "River spirit"), kind="river_spirit",
                          x=S * 0.39, y=S * 0.395, layer="gameplay"))
    objs.append(MapObject(id="obj-river-spirit-b", name=th.name("river_spirit", "River spirit"), kind="river_spirit",
                          x=S * 0.61, y=S * 0.605, layer="gameplay"))

    # ---- artifacts / relics (one per jungle) and vision spots in the brush
    for i, (x, y) in enumerate(((0.31, 0.53), (0.47, 0.7))):
        objs += both(MapObject(id=f"obj-artifact-a-{i}", name=th.name("artifact", "Artifact"), kind="artifact",
                               x=S * x, y=S * y, layer="gameplay", props={"color": "#fde047"}))

    # ---- brush patches next to the lanes
    k = 0
    for name, lp in lanes.items():
        pts = catmull_rom(lp.points, step=1.0)
        for t, side in ((0.3, 1), (0.42, -1)):
            (bx, by), hd = point_along(pts, t)
            a = math.radians(hd + 90 * side)
            off = lp.width * 0.5 + S * 0.035
            cx, cy = bx + math.cos(a) * off, by + math.sin(a) * off
            k += 1
            poly = _ellipse(cx, cy, S * 0.03, S * 0.014, hd, 12, 0.15, p.seed + k)
            d.regions.append(Region(id=f"region-brush-a-{k}", name="Brush", kind="brush", polygon=poly, feather=1))
            d.regions.append(Region(id=f"region-brush-b-{k}", name="Brush", kind="brush",
                                    polygon=[_mirror(q, S) for q in poly], feather=1))
            objs += both(MapObject(id=f"obj-ward-a-{k}", name=th.name("ward_spot", "Vision spot"), kind="ward_spot",
                                   x=round(cx, 2), y=round(cy, 2), layer="gameplay"))
    d.objects = objs

    # ---- terrain accents: a raised rim around the map
    rim = [u(0.01, 0.6), u(0.01, 0.01), u(0.6, 0.01)]
    d.terrain.ops.append(TerrainOp(type="raise", points=rim, radius=S * 0.05, strength=0.6))
    d.terrain.ops.append(TerrainOp(type="raise", points=[_mirror(q, S) for q in rim], radius=S * 0.05, strength=0.6))

    # ---- scatter: jungle walls of trees, graves, landmarks; lamps on lanes; river banks; base decor; brush
    d.scatter += [
        _rule("jungle trees", th.items("jungle"), 9, max(2.4, S * 0.016), p, regions=["jungle"],
              path_distance_min=1.0, object_distance_min=1.2),
        _rule("jungle decor", th.items("jungle_decor"), 1.6, 1.8, p, regions=["jungle"], path_distance_min=0.6,
              object_distance_min=1.0),
        _rule("jungle landmarks", th.items("jungle_landmark"), 0.15, 10, p, regions=["jungle"],
              path_distance_min=3, object_distance_min=6),
        _rule("outer woods", th.items("forest"), 7.0, max(2.6, S * 0.018), p,
              exclude_regions=["base", "jungle", "objective", "brush"], path_distance_min=2.5,
              object_distance_min=2),
        _rule("lane lamps", th.items("lane_edge"), 1.0, max(9.0, S * 0.07), p, paths=["lane"], mode="along_path",
              path_distance_max=1.0, align_to_path=True, object_distance_min=2.0, exclude_regions=["base"]),
        _rule("river banks", th.items("riverbank"), 3.0, 2.2, p, paths=["river"], path_distance_min=-1.0,
              path_distance_max=2.5, object_distance_min=3, exclude_regions=["objective"]),
        _rule("base decor", th.items("base_decor"), 0.6, 6.0, p, regions=["base"], object_distance_min=4,
              path_distance_min=1.5),
        _rule("brush", th.items("brush"), 40, 1.3, p, regions=["brush"], object_distance_min=0.5),
    ]
    d.meta.update({"lanes": list(lanes), "symmetry": "point", "teams": [A, B]})
    return d


TEMPLATES: dict[str, Template] = {t.id: t for t in [
    Template("blank", "Blank", "Flat ground in the theme's materials, ready to paint.", blank),
    Template("island", "Island", "Island with beach, forest and a ring road.", island, 160),
    Template("highlands", "Highlands", "Mountains, rock slopes, snowy peaks and a winding pass road.", highlands, 192),
    Template("river_valley", "River valley", "Valley with a river, a road, a village and forests.", river_valley, 160),
    Template("town", "Town", "A plaza, a street grid and buildings.", town, 128),
    Template("arena", "Arena", "Round arena with walls, cover and four spawn points.", arena, 96),
    Template("moba", "MOBA (three lanes)", "Two bases with cores, towers and inhibitors, three lanes, a river with "
             "neutral objectives, four jungle quadrants with camps, artifacts and brush. Point-symmetric.", moba, 160),
]}


def generate(template: str, params: TemplateParams | None = None) -> MapDoc:
    t = TEMPLATES.get(template)
    if t is None:
        raise KeyError(f"unknown map template: {template}. Available: {sorted(TEMPLATES)}")
    p = params or TemplateParams()
    th = get_theme(p.theme)
    doc = t.build(p, th)
    doc.name = template
    doc.terrain.noise = "gradient"
    return doc
