"""Runs INSIDE Unreal (see test_unreal_engine.py): compares a level made by import_map.py with the package it came from.

ASSET_FORGE_CHECK names a JSON file: {"package": folder, "name": map, "heights": [[x, y, z] cm], "open": [[x, y]],
"edge": {"inside": [[x, y, z]], "outside": [[x, y]], "walls": [[x0, y0, x1, y1, z]], "bottom": [[x, y]]}} (edge: maps with an
outline or a body; walls are traced from the first point to the second, bottom from below); the answer replaces it: {"failures": [...], "facts": {...}}.
"""
import collections
import json
import math
import os
import traceback

import unreal

PATH = os.environ["ASSET_FORGE_CHECK"]
with open(PATH, encoding="utf-8") as f:
    job = json.load(f)
with open(os.path.join(job["package"], job["name"] + ".mapdata.json"), encoding="utf-8") as f:
    data = json.load(f)
failures, facts = [], {}
LEVEL = "/Game/AssetForgeMaps/{0}/{0}".format(job["name"])
VR = data["target"] == "vr"


def expect(ok, text):
    if not ok:
        failures.append(text)


def near(a, b, tol):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def xyz(v):
    return (v.x, v.y, v.z)


def ground(world, x, y, land, others):
    hit = unreal.SystemLibrary.line_trace_single(world, unreal.Vector(x, y, data["top_cm"] + 10000), unreal.Vector(x, y, -20000),
                                                 unreal.TraceTypeQuery.ECC_CAMERA, True, others, unreal.DrawDebugTrace.NONE, True)
    return hit.to_tuple()[4].z if hit and hit.to_tuple()[9] == land else None


def main():
    assert unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).load_level(LEVEL), "no level " + LEVEL
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    every = unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()
    ours = [a for a in every if a.actor_has_tag("AssetForge")]
    tags = {a: [str(t) for t in a.tags] for a in ours}
    facts["classes"] = dict(collections.Counter(a.get_class().get_name() for a in ours))

    # objects: one actor each, where and as big as the map says
    singles = [p for p in data["placements"] if not p["scatter"]]
    meshes = {}
    for a in ours:
        if isinstance(a, unreal.StaticMeshActor):
            for t in tags[a]:
                if t.startswith("id="):
                    meshes.setdefault(t[3:], []).append(a)
    worst = 0.0
    for p in singles:
        a = next(iter(meshes.get(p["id"], [])), None)
        if a is None:
            failures.append("missing object " + p["id"])
            continue
        loc = xyz(a.get_actor_location())
        z = p["ue_z"] if p.get("mesh") else p["ue_z"] + max(p["height"], 0.1) * p["scale"] * 50
        d = max(abs(x - y) for x, y in zip(loc, (p["ue_x"], p["ue_y"], z)))
        worst = max(worst, d)
        expect(d < 1.0, "{} is {:.1f} cm off".format(p["id"], d))
        turn = (a.get_actor_rotation().yaw - p["yaw"]) % 360
        expect(min(turn, 360 - turn) < 0.5, "{} is turned {:.1f} degrees off".format(p["id"], turn))
        if p.get("mesh"):
            size = a.static_mesh_component.static_mesh.get_bounding_box()
            expected = data["meshes"][p["mesh"]]["size_cm"]
            got = xyz(size.max - size.min)
            expect(near(got, expected, 1.0 + 0.01 * max(expected)), "{} measures {} and not {} cm".format(p["mesh"], got, expected))
        blocked = a.static_mesh_component.get_collision_profile_name() == "BlockAll"
        expect(blocked == p["blocks"], "wrong collision on " + p["id"])
    facts["objects"], facts["worst_offset_cm"] = len(singles), round(worst, 3)

    # scatter: the same positions, as instances
    wanted = sorted((round(p["ue_x"]), round(p["ue_y"])) for p in data["placements"] if p["scatter"])
    found, no_flag = [], set()
    for a in ours:
        for c in a.get_components_by_class(unreal.InstancedStaticMeshComponent):
            for i in range(c.get_instance_count()):
                t = c.get_instance_transform(i, True)
                t = t[1] if isinstance(t, tuple) else t
                found.append((round(t.translation.x), round(t.translation.y)))
            for m in c.get_materials():
                base = m.get_base_material() if m else None
                if base is None or not unreal.MaterialEditingLibrary.has_material_usage(base, unreal.MaterialUsage.MATUSAGE_INSTANCED_STATIC_MESHES):
                    no_flag.add(str(m and m.get_name()))
    expect(len(found) == len(wanted) and all(near(a, b, 1) for a, b in zip(sorted(found), wanted)),
           "{} instances instead of {}, or in other places".format(len(found), len(wanted)))
    expect(not no_flag, "materials that cannot be instanced: {}".format(sorted(no_flag)))
    facts["instances"] = len(found)

    # materials: ours everywhere, none of the engine's grey defaults
    bad = set()
    for a in ours:
        for c in a.get_components_by_class(unreal.StaticMeshComponent):
            for m in c.get_materials():
                if m is None or not m.get_path_name().startswith("/Game/AssetForgeMaps/"):
                    bad.add("{}: {}".format(a.get_actor_label(), m and m.get_name()))
    expect(not bad, "default materials: {}".format(sorted(bad)[:5]))

    # terrain: heights by line trace, and open tunnels
    land = next((a for a in ours if "kind=terrain" in tags[a]), None)
    expect(land is not None, "no terrain")
    others = [a for a in every if a != land]
    worst, missed = 0.0, 0
    for x, y, z in job["heights"]:
        g = ground(world, x, y, land, others)
        if g is None:
            missed += 1
        else:
            worst = max(worst, abs(g - z))
    expect(missed == 0, "{} of {} traces fell through the ground".format(missed, len(job["heights"])))
    expect(worst < job.get("height_tolerance", 25.0), "the ground is up to {:.0f} cm off".format(worst))
    facts["heights"], facts["worst_height_cm"] = len(job["heights"]), round(worst, 2)
    closed = [p for p in job["open"] if ground(world, p[0], p[1], land, others) is not None]
    expect(not closed, "{} of {} tunnel mouths are closed".format(len(closed), len(job["open"])))
    facts["open"] = len(job["open"])

    if job.get("edge"):
        edge(world, every, tags, job["edge"])

    # gameplay
    count = collections.Counter(p["marker"] for p in data["placements"] if p.get("marker"))
    starts = [a for a in ours if isinstance(a, unreal.PlayerStart)]
    expect(len(starts) == max(1, count["player_start"]), "{} player starts".format(len(starts)))
    boxes = [a for a in ours if isinstance(a, unreal.TriggerBox)]
    expect(len(boxes) == count["trigger"], "{} triggers instead of {}".format(len(boxes), count["trigger"]))
    points = [a for a in ours if isinstance(a, unreal.TargetPoint)]
    expect(len(points) == count["point"] + len(data["zones"]), "{} target points".format(len(points)))
    facts["starts"], facts["triggers"], facts["points"] = len(starts), len(boxes), len(points)
    for a in starts:
        x, y, z = xyz(a.get_actor_location())
        hit = unreal.SystemLibrary.line_trace_single(world, unreal.Vector(x, y, z + 50), unreal.Vector(x, y, z - 1000), unreal.TraceTypeQuery.ECC_CAMERA,
                                                     False, [], unreal.DrawDebugTrace.NONE, True)
        above = z - hit.to_tuple()[4].z if hit else None
        expect(above is not None and (-30 < above < 30 if VR else 60 < above < 140), "{} is {} cm above the floor".format(a.get_actor_label(), above))

    budget(starts, land)

    # navigation: the bounds hold the map and starts are on the navmesh, connected to the places
    bounds = next((a for a in ours if "kind=nav_bounds" in tags[a]), None)
    expect(bounds is not None, "no navigation bounds")
    if bounds:
        origin, extent = bounds.get_actor_bounds(False)
        sx, sy = data["size_cm"]
        expect(near(xyz(extent)[:2], (sx / 2, sy / 2), 2) and near(xyz(origin)[:2], (sx / 2, sy / 2), 2), "navigation bounds {} {}".format(xyz(origin), xyz(extent)))
        nav = unreal.NavigationSystemV1

        def on_mesh(loc):
            r = nav.project_point_to_navigation(world, loc, None, None, unreal.Vector(200, 200, 300))
            return r[1] if isinstance(r, tuple) and r[0] else (r if isinstance(r, unreal.Vector) else None)

        at = [on_mesh(a.get_actor_location()) for a in starts]
        expect(all(at), "{} of {} player starts are off the navmesh".format(sum(1 for p in at if not p), len(at)))
        goals = [g for g in (on_mesh(a.get_actor_location()) for a in points + boxes + starts[1:]) if g]
        reached = 0
        if at and at[0]:
            for g in goals:
                path = nav.find_path_to_location_synchronously(world, at[0], g)
                reached += bool(path and path.is_valid() and not path.is_partial())
        facts["nav"] = {"starts": sum(1 for p in at if p), "places_on_mesh": len(goals), "of": len(points + boxes + starts[1:]), "reached": reached}
        on_water = [b for b in data["nav"]["blocked"] if on_mesh_exact(nav, world, b)]
        expect(not on_water, "{} of {} waters can be walked on".format(len(on_water), len(data["nav"]["blocked"])))


def edge(world, every, tags, want):
    """The ground goes to the outline and ends there, and the walls and the bottom stop what hits them."""
    solid = {a: next((t[5:] for t in tags.get(a, []) if t in ("kind=terrain", "kind=edge", "kind=body")), None) for a in every}
    others = [a for a, k in solid.items() if k is None]

    def trace(a, b):
        hit = unreal.SystemLibrary.line_trace_single(world, unreal.Vector(*a), unreal.Vector(*b), unreal.TraceTypeQuery.ECC_CAMERA, True,
                                                     others, unreal.DrawDebugTrace.NONE, True)
        hit = hit.to_tuple() if hit else None
        return (solid.get(hit[9]), xyz(hit[4]), xyz(hit[7])) if hit else (None, None, None)

    top, low = data["top_cm"] + 10000, -1000000
    gaps, worst = 0, 0.0
    for x, y, z in want["inside"]:
        kind, at, _ = trace((x, y, top), (x, y, low))
        if kind not in ("terrain", "edge"):
            gaps += 1
        else:
            worst = max(worst, abs(at[2] - z))
    expect(gaps == 0, "{} of {} places at the edge have no ground".format(gaps, len(want["inside"])))
    expect(worst < job.get("height_tolerance", 25.0), "the ground at the edge is up to {:.0f} cm off".format(worst))
    past = sum(1 for x, y in want["outside"] if trace((x, y, top), (x, y, low))[0] is not None)
    expect(past == 0, "{} of {} places past the edge are solid".format(past, len(want["outside"])))
    walls = [trace((x0, y0, z), (x1, y1, z)) for x0, y0, x1, y1, z in want["walls"]]
    soft = sum(1 for kind, _, _ in walls if kind != "body")
    expect(soft == 0, "{} of {} walls let things through".format(soft, len(walls)))
    inward = sum(1 for (x0, y0, x1, y1, _), (_, _, n) in zip(want["walls"], walls) if n and n[0] * (x1 - x0) + n[1] * (y1 - y0) >= 0)
    expect(inward == 0, "{} of {} walls face inward".format(inward, len(walls)))
    thin = sum(1 for x, y in want["bottom"] if trace((x, y, low), (x, y, top))[0] != "body")
    expect(thin == 0, "{} of {} places of the bottom let things through".format(thin, len(want["bottom"])))
    facts["edge"] = {**{k: len(v) for k, v in want.items()}, "worst_cm": round(worst, 2)}


def on_mesh_exact(nav, world, b):
    r = nav.project_point_to_navigation(world, unreal.Vector(b["x"], b["y"], b["z"]), None, None, unreal.Vector(5, 5, b["sz"] / 2))
    return bool(r[0]) if isinstance(r, tuple) else r is not None


def budget(starts, land):
    """The heaviest look from the player starts (eye height, 8 directions, 100 degrees wide): draw calls and triangles,
    without occlusion, so an upper bound. The sun's shadow pass is counted apart (casters within its 40 m)."""
    editor = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
    half = math.radians(50)
    items = []                                    # (center, radius, cull distance, component id, mesh)
    lods = {}

    def lod_info(mesh):
        key = mesh.get_path_name()
        if key not in lods:
            sizes = list(editor.get_lod_screen_sizes(mesh)) or [1.0]
            lods[key] = [(s, mesh.get_num_triangles(i), mesh.get_num_sections(i)) for i, s in enumerate(sizes)]
        return key

    for a in unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors():
        if not a.actor_has_tag("AssetForge"):
            continue
        for c in a.get_components_by_class(unreal.StaticMeshComponent):
            if c.static_mesh is None:
                continue
            key, sphere = lod_info(c.static_mesh), c.static_mesh.get_bounds()
            if isinstance(c, unreal.InstancedStaticMeshComponent):
                cull = c.get_editor_property("instance_end_cull_distance") or 1e9
                for i in range(c.get_instance_count()):
                    t = c.get_instance_transform(i, True)
                    t = t[1] if isinstance(t, tuple) else t
                    items.append((t.transform_location(sphere.origin), sphere.sphere_radius * t.scale3d.x, cull, c.get_path_name(), key, c.cast_shadow))
            else:
                t = c.get_world_transform()
                items.append((t.transform_location(sphere.origin), sphere.sphere_radius * max(xyz(t.scale3d)), 1e9, c.get_path_name(), key, c.cast_shadow))
    n, size = data["landscape"]["components"], data["size_cm"][0]
    side, quads = size / n, data["landscape"]["quads"] * data["landscape"]["sections"]
    worst = {"draws": 0, "triangles": 0, "shadow_draws": 0}
    for s in starts:
        eye = s.get_actor_location() + unreal.Vector(0, 0, 160 if VR else 60)
        for step in range(8):
            yaw = math.radians(step * 45)
            draws, triangles, shadow = set(), 0, set()
            for center, radius, cull, who, key, casts in items:
                d = center - eye
                dist = max(d.length(), 1.0)
                if dist - radius > cull:
                    continue
                if casts and dist - radius < 4000:
                    shadow.add((who, 0))
                if dist > radius and abs((math.atan2(d.y, d.x) - yaw + math.pi) % (2 * math.pi) - math.pi) > half + math.asin(min(1, radius / dist)):
                    continue
                screen = radius / (dist * math.tan(half))
                info = lods[key]
                level = max((i for i, x in enumerate(info) if screen <= x[0]), default=0)
                draws.update((who, level, k) for k in range(info[level][2]))
                triangles += info[level][1]
            for cx in range(n):
                for cy in range(n):
                    dx, dy = (cx + 0.5) * side - eye.x, (cy + 0.5) * side - eye.y
                    dist, radius = math.hypot(dx, dy), side * 0.71
                    if dist > radius and abs((math.atan2(dy, dx) - yaw + math.pi) % (2 * math.pi) - math.pi) > half + math.asin(radius / dist):
                        continue
                    draws.add(("land", cx, cy))
                    triangles += 2 * (quads / 2 ** min(5, int(math.log2(max(dist / side, 1.0))))) ** 2
            if len(draws) > worst["draws"]:
                worst["draws"], worst["shadow_draws"] = len(draws), len(shadow)
            worst["triangles"] = max(worst["triangles"], int(triangles))
    worst["materials"] = len(data["materials"]) + 1
    facts["budget"] = worst


try:
    main()
except Exception:
    failures.append(traceback.format_exc())
with open(PATH, "w", encoding="utf-8") as f:
    json.dump({"failures": failures, "facts": facts}, f, indent=1)
