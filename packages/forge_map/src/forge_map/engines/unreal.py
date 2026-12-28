"""Unreal Engine 5 package: a 16-bit PNG heightmap at a recommended Landscape resolution with the exact import
settings, one 8-bit weightmap per material layer, layer textures, placements and an editor Python script that imports
the assets (glTF through Interchange) and spawns actors, placeholders, point lights and a NavMeshBoundsVolume over the
map.

Frame: Unreal is Z-up and left-handed, in centimeters: X = map x, Y = map y (Unreal's top view shows X right and
Y down, like the map), Z = height. A clockwise yaw seen from above is a positive yaw.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from ..build import Built
from ..lods import LEVELS, SCREEN_HEIGHTS
from .common import (NAV_AGENT_RADIUS, NAV_MAX_SLOPE, collect_placements, dump, height16, holes_at, new_package, png16,
                     safe_name, summary, weights_at, write_common, write_nav, write_textures)

LANDSCAPE_SIZES = (127, 253, 505, 1009, 2017, 4033, 8129)


def resolution_for(n: int) -> int:
    """Smallest recommended Landscape resolution (Epic's table) that holds n samples."""
    return next((r for r in LANDSCAPE_SIZES if r >= n), LANDSCAPE_SIZES[-1])


def landscape_settings(width_m: float, height_m: float, top_m: float, res: int) -> dict:
    """Import settings that map the heightmap 1:1 to meters. 16-bit 0..65535 covers -256..256 × ZScale/100 m;
    raising the actor by half the range puts pixel 0 at Z = 0."""
    z_scale = max(top_m, 0.01) * 100 / 512
    return {"resolution": res, "scale_x": round(width_m * 100 / (res - 1), 4), "scale_y": round(height_m * 100 / (res - 1), 4),
            "scale_z": round(z_scale, 4), "location_z_cm": round(256 * z_scale, 3), "height_range_m": round(top_m, 3)}


def export(b: Built, out_dir: Path, topdown: Image.Image | None = None, include_scatter: bool = True,
           include_nav: bool = True, texture_size: int = 2048, include_lods: bool = True) -> list[Path]:
    pkg = new_package(b, out_dir, "unreal")
    write_common(pkg, topdown)
    collect_placements(pkg, include_scatter)
    textures = write_textures(pkg, "directx", texture_size)
    W, H = b.doc.size
    res = resolution_for(max(b.grid.shape))
    h16, top = height16(b, res, res)
    pkg.add_image("heightmap.png", png16(h16))
    holes = holes_at(b, res)
    if holes is not None:
        pkg.add_image("weightmaps/holes.png", Image.fromarray(holes.astype(np.uint8) * 255, "L"))
    w = weights_at(b, res, res)
    layers = []
    for i, m in enumerate(b.doc.materials):
        rel = f"weightmaps/{safe_name(m.id)}.png"
        pkg.add_image(rel, Image.fromarray((w[i] * 255 + 0.5).astype(np.uint8), "L"))
        layers.append({"id": m.id, "name": m.name or m.id, "weightmap": rel, **textures.get(m.id, {})})
    ls = landscape_settings(W, H, top, res)
    nav = write_nav(pkg, topdown.size if topdown is not None else None) if include_nav else None
    actors = []
    for p in pkg.placements:
        d = p.to_dict()
        d.update(ue_x=round(p.x * 100, 2), ue_y=round(p.y * 100, 2), ue_z=round(p.h * 100, 2))
        actors.append(d)
    data = {"name": pkg.name, "landscape": ls, "layers": layers, "water_height_cm":
            None if pkg.water_height is None else round(pkg.water_height * 100, 2),
            "volumes": [v.id for v in b.volume_meshes()], "waters": [w.id for w in b.water_bodies()], "has_holes": holes is not None,
            "size_cm": [W * 100, H * 100], "water_color": b.doc.look.water_color, "placements": actors,
            "lods": [[r, s] for (r, *_), s in zip(LEVELS, SCREEN_HEIGHTS)] if include_lods else [],
            "nav": None if not include_nav else {"height_cm": round(top * 100, 2), "agent_radius_cm": NAV_AGENT_RADIUS * 100,
                                                 "agent_max_slope": NAV_MAX_SLOPE}}
    pkg.add(f"{pkg.name}.mapdata.json", dump(data))
    script = SCRIPT.replace("__NAME__", pkg.name)
    if b.grid.outside is not None:              # a Landscape is always square: the terrain mesh ends at the outline
        script = script.replace("SPAWN_TERRAIN_MESH = False", "SPAWN_TERRAIN_MESH = True")
    pkg.add("import_map.py", script)
    pkg.add("map_info.json", dump({**summary(pkg), "engine": "unreal", "landscape": ls, "navigation": nav}))
    pkg.add("README.md", README.format(name=pkg.name, **ls, w=W, h=H)
            + (README_NAV.format(radius=NAV_AGENT_RADIUS, slope=NAV_MAX_SLOPE) if include_nav else ""))
    return pkg.files


README = """# {name} — Unreal Engine 5

## 1. Landscape

Landscape mode > Import from File > `heightmap.png` ({resolution}×{resolution}, 16-bit). Use these settings so the
landscape matches the map 1:1 in meters ({w} × {h} m, heights 0..{height_range_m} m):

| Setting | Value |
|---|---|
| Location | X 0, Y 0, Z {location_z_cm} |
| Scale | X {scale_x}, Y {scale_y}, Z {scale_z} |

Add one layer per file in `weightmaps/` (Layer Info: weight-blended) and import each weightmap into its layer. The
layer textures (albedo + DirectX normal) are in `textures/`.

When the map has tunnels, `weightmaps/holes.png` marks their mouths: paint it into the Landscape's visibility layer
(Sculpt > Visibility; the landscape material needs a Landscape Visibility Mask node), or skip the Landscape and set
`SPAWN_TERRAIN_MESH = True` in the script, which places a terrain mesh that already has the openings.

A map with a shape of its own (a circle, an island, a country...) does not need the Landscape: the script places the
terrain mesh, which ends at the outline, with the walls and the bottom of the map. If you import the Landscape anyway,
`holes.png` also marks what is outside, in whole squares.

## 2. Objects

Enable the **Python Editor Script Plugin**, then Tools > Execute Python Script > `import_map.py`. It imports the glTF
assets in `assets/` and `terrain.glb` into `/Game/AssetForgeMaps/{name}`, then spawns every object (World Outliner
folder `{name}/<layer>`), colored placeholders for objects without an asset, point lights on lamps and fires, and a
water plane. Floating islands, bridges and tunnels (`volumes.glb`) are placed as static meshes that collide with
their own triangles. `YAW_OFFSET` at the top of the script turns every model if they face the wrong way.
"""

README_NAV = """
## 3. Navigation

The script also spawns a **NavMeshBoundsVolume** covering the whole map and its height range, sets the RecastNavMesh
agent to {radius} m radius and {slope}° max slope (when the property is available) and marks blocking objects as
affecting navigation. The navmesh builds from the Landscape (step 1) and the colliders of the spawned actors: press
**P** in the viewport to see it, or Build > Build Paths. Imported glTF assets need collision (for example, Auto
Generate Collision on import) to carve it. `nav.png` is the walkable preview Asset Forge computed (green walkable, red
blocked, blue water; row 0 = map top).
"""

SCRIPT = r'''"""Generated by Asset Forge (map exporter): run in the Unreal Editor (Tools > Execute Python Script)."""
import json
import os

import unreal

NAME = "__NAME__"
HERE = os.path.dirname(os.path.abspath(__file__))
DEST = "/Game/AssetForgeMaps/" + NAME
YAW_OFFSET = 0.0            # degrees added to every object's yaw
SPAWN_TERRAIN_MESH = False  # True: also place terrain.glb as a static mesh (when not using a Landscape)
SHAPES = {"box": "/Engine/BasicShapes/Cube.Cube", "cylinder": "/Engine/BasicShapes/Cylinder.Cylinder",
          "cone": "/Engine/BasicShapes/Cone.Cone", "sphere": "/Engine/BasicShapes/Sphere.Sphere"}

data = json.load(open(os.path.join(HERE, NAME + ".mapdata.json"), encoding="utf-8"))
NAV = bool(data.get("nav"))  # spawn a NavMeshBoundsVolume and mark blocking objects (exported with include_nav)
actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
tools = unreal.AssetToolsHelpers.get_asset_tools()


def import_files(paths):
    tasks = []
    for p in paths:
        t = unreal.AssetImportTask()
        t.filename = os.path.join(HERE, p)
        t.destination_path = DEST + "/" + os.path.dirname(p).replace("\\", "/")
        t.automated = True
        t.save = True
        t.replace_existing = True
        tasks.append(t)
    tools.import_asset_tasks(tasks)
    out = {}
    for p, t in zip(paths, tasks):
        objs = [unreal.load_asset(o) for o in t.imported_object_paths]
        mesh = next((o for o in objs if isinstance(o, unreal.StaticMesh)), None)
        out[p] = mesh or next((o for o in objs if isinstance(o, unreal.Blueprint)), None) or (objs[0] if objs else None)
    return out


def import_meshes(path):
    """Every static mesh of a glTF scene, set to collide with its own triangles (islands, bridges, tunnels, terrain)."""
    t = unreal.AssetImportTask()
    t.filename = os.path.join(HERE, path)
    t.destination_path = DEST + "/" + os.path.splitext(path)[0]
    t.automated = True
    t.save = True
    t.replace_existing = True
    tools.import_asset_tasks([t])
    meshes = [m for m in (unreal.load_asset(o) for o in t.imported_object_paths) if isinstance(m, unreal.StaticMesh)]
    for m in meshes:
        try:
            m.get_editor_property("body_setup").set_editor_property(
                "collision_trace_flag", unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE)
            unreal.EditorAssetLibrary.save_loaded_asset(m)
        except Exception as e:
            unreal.log_warning("Asset Forge: no mesh collision for {}: {}".format(m.get_name(), e))
    return meshes


def spawn_meshes(path, folder):
    for m in import_meshes(path):
        a = actors.spawn_actor_from_object(m, unreal.Vector(0, 0, 0), unreal.Rotator())
        a.set_actor_label(m.get_name())
        a.set_folder_path(NAME + "/" + folder)


def build_lods(mesh):
    """LOD1 and LOD2 reduced by the engine from the imported model (share of the triangles, screen size)."""
    if not data.get("lods") or not isinstance(mesh, unreal.StaticMesh):
        return
    try:
        levels = [(1.0, 1.0)] + [tuple(x) for x in data["lods"]]
        options = unreal.StaticMeshReductionOptions()
        options.auto_compute_lod_screen_size = False
        options.reduction_settings = [unreal.StaticMeshReductionSettings(percent_triangles=t, screen_size=s) for t, s in levels]
        unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem).set_lods(mesh, options)
        unreal.EditorAssetLibrary.save_loaded_asset(mesh)
    except Exception as e:
        unreal.log_warning("Asset Forge: no LODs for {}: {}".format(mesh.get_name(), e))


_materials = {}


def material_for(hex_color, opacity=1.0):
    key = hex_color + str(opacity)
    if key in _materials:
        return _materials[key]
    h = hex_color.lstrip("#")
    color = unreal.LinearColor(int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0, opacity)
    name = "MI_" + h + ("_water" if opacity < 1 else "")
    mi = tools.create_asset(name, DEST + "/Materials", unreal.MaterialInstanceConstant,
                            unreal.MaterialInstanceConstantFactoryNew())
    unreal.MaterialEditingLibrary.set_material_instance_parent(mi, unreal.load_asset("/Engine/BasicShapes/BasicShapeMaterial"))
    unreal.MaterialEditingLibrary.set_material_instance_vector_parameter_value(mi, "Color", color)
    _materials[key] = mi
    return mi


def spawn_nav_bounds():
    """A NavMeshBoundsVolume over the map and its height range (its default brush is a 200 cm cube)."""
    sx, sy = data["size_cm"]
    top = data["nav"]["height_cm"]
    margin = 500.0
    vol = actors.spawn_actor_from_class(unreal.NavMeshBoundsVolume,
                                        unreal.Vector(sx / 2, sy / 2, top / 2), unreal.Rotator())
    vol.set_actor_scale3d(unreal.Vector((sx + margin) / 200.0, (sy + margin) / 200.0, (top + 2 * margin) / 200.0))
    vol.set_actor_label("NavMeshBounds")
    vol.set_folder_path(NAME)
    # the RecastNavMesh actor appears once the level has a bounds volume; when it is not there yet, set the agent
    # in Project Settings > Navigation Mesh
    try:
        for recast in actors.get_all_level_actors():
            if isinstance(recast, unreal.RecastNavMesh):
                recast.set_editor_property("agent_radius", data["nav"]["agent_radius_cm"])
                recast.set_editor_property("agent_max_slope", data["nav"]["agent_max_slope"])
    except Exception:
        pass


def main():
    pl = data["placements"]
    files = sorted({p["asset"] for p in pl if p.get("asset") and p.get("asset_kind") == "mesh"})
    imported = import_files(files) if files else {}
    for mesh in imported.values():
        build_lods(mesh)
    shapes = {k: unreal.load_asset(v) for k, v in SHAPES.items()}
    with unreal.ScopedSlowTask(len(pl), "Spawning " + NAME) as task:
        task.make_dialog(True)
        for p in pl:
            if task.should_cancel():
                break
            task.enter_progress_frame(1)
            loc = unreal.Vector(p["ue_x"], p["ue_y"], p["ue_z"])
            rot = unreal.Rotator(0.0, 0.0, p["yaw"] + YAW_OFFSET)
            asset = imported.get(p.get("asset")) if p.get("asset") else None
            if asset is not None:
                actor = actors.spawn_actor_from_object(asset, loc, rot)
                actor.set_actor_scale3d(unreal.Vector(p["scale"], p["scale"], p["scale"]))
            else:
                w, h = max(p["width"], 0.1), max(p["height"], 0.1)
                loc.z += h * p["scale"] * 50.0
                actor = actors.spawn_actor_from_object(shapes.get(p["shape"], shapes["box"]), loc, rot)
                actor.set_actor_scale3d(unreal.Vector(w * p["scale"], w * p["scale"], h * p["scale"]))
                try:
                    actor.static_mesh_component.set_material(0, material_for(p["color"]))
                except Exception:
                    pass
            actor.set_actor_label(p["name"])
            if NAV and p.get("blocks"):
                try:
                    actor.static_mesh_component.set_can_ever_affect_navigation(True)
                except Exception:
                    pass
            actor.set_folder_path(NAME + "/" + (p.get("layer") or "objects"))
            if p.get("light"):
                light = actors.spawn_actor_from_class(unreal.PointLight, unreal.Vector(p["ue_x"], p["ue_y"],
                                                      p["ue_z"] + p["height"] * p["scale"] * 100.0))
                comp = light.point_light_component
                comp.set_light_color(unreal.LinearColor(1.0, 0.77, 0.43, 1.0) if p["kind"] == "lamp"
                                     else unreal.LinearColor(1.0, 0.48, 0.16, 1.0))
                comp.set_intensity(1500.0)
                comp.set_attenuation_radius(900.0)
                light.set_folder_path(NAME + "/lights")
    if data.get("water_height_cm") is not None:
        sx, sy = data["size_cm"]
        plane = actors.spawn_actor_from_object(unreal.load_asset("/Engine/BasicShapes/Plane.Plane"),
                                               unreal.Vector(sx / 2, sy / 2, data["water_height_cm"]), unreal.Rotator())
        plane.set_actor_scale3d(unreal.Vector(sx / 100.0, sy / 100.0, 1.0))
        plane.set_actor_label("Water")
        plane.set_folder_path(NAME)
        try:
            plane.static_mesh_component.set_material(0, material_for(data["water_color"], 0.8))
        except Exception:
            pass
    if data.get("waters"):
        spawn_meshes("water.glb", "water")
    if NAV:
        spawn_nav_bounds()
    if data.get("volumes"):
        spawn_meshes("volumes.glb", "islands_tunnels")
    if SPAWN_TERRAIN_MESH:
        spawn_meshes("terrain.glb", "terrain")
    elif data.get("has_holes"):
        unreal.log_warning("Asset Forge: paint weightmaps/holes.png into the Landscape visibility layer to open the "
                           "tunnels, or set SPAWN_TERRAIN_MESH = True")
    unreal.log("Asset Forge: spawned {} objects of {}".format(len(pl), NAME))


main()
'''
