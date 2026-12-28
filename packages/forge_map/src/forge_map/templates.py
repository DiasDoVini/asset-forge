"""Layout templates: each builds a complete, editable map document for a theme (themes.py).

- blank        flat ground in the theme's materials
- island       island with beach, forest and a ring road
- highlands    mountains, rock slopes, snow peaks and a winding road
- river_valley valley with a river, a road with a bridge, a village and forests
- town         plaza, street grid and buildings
- arena        round arena with walls, cover and spawn points
- moba         three-lane (or one/two-lane) MOBA: bases, cores, towers, inhibitors, jungle with camps, river,
               neutral objectives, artifacts and brush; point-symmetric so both teams get the same map
- moba_vr      (template_moba_vr.py) lanes at different heights, floating islands and tunnels, for a VR headset
- battle_royale (template_battle_royale.py) big island with named places, roads, loot and a shrinking safe zone
- racing, tower_defense, shooter, capture, dungeon (template_games.py), open_world (template_open_world.py)
- vr_arena, vr_waves, vr_climb, vr_hub (template_vr.py)
"""
from __future__ import annotations

import math
import re

from .doc import Layer, MapDoc, MapObject, MapPath, MaterialRule, Region, RiverSection, ScatterItem, Team, TerrainOp
from .fit import lay_out, reshape
from .geometry import catmull_rom, point_along
from .template_base import Template, TemplateParams, _base_doc, _ellipse, _rule, inland, level_pads
from .template_battle_royale import OPTIONS as BR_OPTIONS, battle_royale
from . import template_games as games, template_open_world as world, template_vr as vr
from .template_moba_vr import OPTIONS as VR_OPTIONS, moba_vr
from .outline import Outline, ring_area, simplify
from .themes import Theme, theme as get_theme
from .trace import contours


# ---------------------------------------------------------------- simple templates

def blank(p: TemplateParams, th: Theme) -> MapDoc:
    return _base_doc(p, th, "blank", ["ground", "ground2"], generator="flat", base=0.3, relief=0.2, height_scale=6)


def island(p: TemplateParams, th: Theme) -> MapDoc:
    S = p.size
    d = _base_doc(p, th, "island", ["ground", "ground2", "sand", "rock", "road"], generator="island", base=0.5,
                  relief=0.5, feature_size=S / 3, height_scale=max(10, S / 8), water_level=0.16)
    d.materials[2].rule = MaterialRule(height_max=0.24, coverage=1.0, noise=0.25)
    ring = _ellipse(S / 2, S / 2, S * 0.24, S * 0.2, 10, 10, 0.12, p.seed)
    if p.outline is not None:                       # around the island, at the same distance from the coast
        edge, _ = inland(d, 128)
        far = max(contours(edge, float(edge.max()) * 0.45), key=ring_area)
        ring = [(round(float(x + 0.5) * S / 128, 1), round(float(y + 0.5) * S / 128, 1)) for x, y in simplify(far, 2)]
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
                  generator="valley", base=0.3, relief=0.6, feature_size=S / 3, height_scale=max(12, S / 8))
    river = [(S * 0.5, 0), (S * 0.46, S * 0.3), (S * 0.55, S * 0.55), (S * 0.48, S * 0.8), (S * 0.52, S)]
    d.paths.append(MapPath(id="path-river", name="River", kind="river", points=river, width=max(6, S * 0.06),
                           material="riverbed", flatten=False, carve=1.2, bank=0.4, sections=[
                               RiverSection(at=0.3, depth=2.2, drop=round(max(2.0, S / 50), 1)),
                               RiverSection(at=0.7, width=round(max(8, S * 0.085), 1), depth=1.4)]))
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
        _rule("falls", [ScatterItem(kind="rock", scale_min=0.7, scale_max=1.5)], 12, 1.6, p, mode="falls", avoid_water=False),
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
    lanes_n = max(1, min(3, p.lanes or 3))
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
    Template("blank", "Blank", "Flat ground in the theme's materials, ready to paint.", blank, min_size=16, outline=True),
    Template("island", "Island", "Island with beach, forest and a ring road.", island, 160, outline=True),
    Template("highlands", "Highlands", "Mountains, rock slopes, snowy peaks and a winding pass road.", highlands, 192, min_size=48),
    Template("river_valley", "River valley", "Valley with a river, a road, a village and forests.", river_valley, 160, min_size=64),
    Template("town", "Town", "A plaza, a street grid and buildings.", town, 128, min_size=64),
    Template("arena", "Arena", "Round arena with walls, cover and four spawn points.", arena, 96, min_size=40),
    Template("moba", "MOBA (three lanes)", "Two bases with cores, towers and inhibitors, three lanes, a river with "
             "neutral objectives, four jungle quadrants with camps, artifacts and brush. Point-symmetric.", moba, 160, lanes=(3, 2, 1), min_size=90),
    Template("moba_vr", "MOBA for VR (vertical)", "Two lanes at very different heights, a ridge and a canyon, with a "
             "center to fight over instead of a middle lane. Floating islands, bridges, jump pads and tunnels link the "
             "levels; slopes and widths are kept comfortable for a headset. Mirrored left and right.", moba_vr, 200,
             lanes=(2, 3), options=VR_OPTIONS, min_size=140),
    Template("battle_royale", "Battle royale", "A big island with named places to land on, roads between them, "
             "loot, vehicles, forests, a mountain with a tunnel, floating islands and the circles of the shrinking safe "
             "zone.", battle_royale, 768, options=BR_OPTIONS, min_size=256, outline=True),
    Template("shooter", "Tactical shooter", "Attack against defense on two or three sites: main routes, a middle to "
             "fight over, connectors and cover, cut into solid ground. Defenders get to every site first.", games.shooter, 128,
             options=games.SHOOTER, min_size=80),
    Template("capture", "Capture the flag / domination", "Two bases, three ways between them and a hill or a river in the "
             "middle, the same for both teams. Flags to steal or three points to hold.", games.capture, 144, options=games.CAPTURE, min_size=90),
    Template("racing", "Racing track", "A closed track with a start grid, checkpoints in order, barriers and stands, on "
             "flat, rolling or mountain ground.", games.racing, 384, options=games.RACING, min_size=200),
    Template("tower_defense", "Tower defense", "Winding enemy paths to the core, with places to build towers along both "
             "sides.", games.tower_defense, 96, options=games.TOWER_DEFENSE, min_size=60),
    Template("dungeon", "Dungeon", "Rooms and corridors cut into rock: entrance, monsters, treasure at the dead ends and a "
             "boss room farthest away.", games.dungeon, 96, options=games.DUNGEON, min_size=56, outline=True),
    Template("open_world", "Open world", "A mountain with a cave, a river with waterfalls that gets wider on its way, forests, "
             "ore and places to explore, for survival or extraction games.", world.open_world, 512, options=world.OPTIONS, min_size=256, outline=True),
    Template("vr_arena", "Arena shooter for VR", "A small round arena with chest-high cover, weapons, a platform or a pit in "
             "the center and teleport anchors.", vr.vr_arena, 48, options=vr.ARENA, min_size=40),
    Template("vr_waves", "Wave shooter for VR", "The player holds a platform and hardly moves; enemies come along the ways "
             "from the front or from all around.", vr.vr_waves, 72, options=vr.WAVES, min_size=48),
    Template("vr_climb", "Climbing for VR", "A mountain in steps: climbing walls, ledges with checkpoints, a summit and "
             "lookout islands.", vr.vr_climb, 128, options=vr.CLIMB, min_size=90),
    Template("vr_hub", "Social hub for VR", "A plaza to meet in, with a stage, a shop, a shooting range, a pond and portals "
             "to the games.", vr.vr_hub, 72, options=vr.HUB, min_size=52),
]}


def generate(template: str, params: TemplateParams | None = None) -> MapDoc:
    t = TEMPLATES.get(template)
    if t is None:
        raise KeyError(f"unknown map template: {template}. Available: {sorted(TEMPLATES)}")
    p = params or TemplateParams()
    th = get_theme(p.theme)
    size = (p.size, p.length or p.size)
    if p.outline is None and size[0] == size[1]:
        doc = t.build(p, th)
    else:
        doc = lay_out(t, p, th, size, p.outline or Outline())
        if not t.outline:
            doc.outline = p.outline
    doc.name = template
    doc.terrain.noise = "gradient"
    level_pads(doc)
    # the validation adds the layers of islands and tunnels
    return reshape(MapDoc.model_validate(doc.model_dump()), body=p.body)
