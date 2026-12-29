"""Unreal Engine 5 package: everything `import_map.py` needs to build the finished level in the editor, in one step.

- a 16-bit PNG heightmap at a recommended Landscape resolution, an 8-bit weightmap per material layer and the holes of
  the tunnels
- the 3D models as plain meshes with a shared material table (see unreal_models.py), and the water, islands, bridges
  and tunnels as meshes in place
- `<name>.mapdata.json`: placements, spawn points, triggers, light, navigation, in Unreal's frame
- `import_map.py` (unreal_script/import_map.py): runs in the editor or headless (see unreal_run.py)

Frame: Unreal is Z-up and left-handed, in centimeters: X = map x, Y = map y (Unreal's top view shows X right and
Y down, like the map), Z = height. A clockwise yaw seen from above is a positive yaw.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from ..body import GROUND, cells_outside
from ..build import Built
from ..kinds import kind
from ..lods import LEVELS, SCREEN_HEIGHTS
from ..materials import hex_rgb
from ..mesh import albedo
from ..outline import shaped
from .common import (NAV_AGENT_RADIUS, NAV_MAX_SLOPE, Package, collect_placements, dump, height16, holes_at, new_package,
                     png16, safe_name, sea_level, summary, volumes_for, weights_at, write_common, write_nav, write_textures)
from .unreal_models import Models, Prim, hex_linear

LANDSCAPE_SIZES = (127, 253, 505, 1009, 2017, 4033, 8129)
VR_QUAD = 0.4                      # meters: a headset does not need a finer terrain grid
VR_TEXTURE = 1024
MIN_WEIGHT = 0.04                  # fainter layers are dropped: each one costs samples in every component it touches
TRIGGERS = {"jump_pad", "portal", "heal", "checkpoint", "capture_point", "extraction", "flag"}
SMALL = {"flowers", "bush", "grave", "crate"}          # drawn up to a shorter distance when scattered
KILL_BELOW = 30.0                  # meters under the ground where a player who fell off the map is lost
SCRIPT = Path(__file__).parent / "unreal_script" / "import_map.py"


def resolution_for(n: int) -> int:
    """Smallest recommended Landscape resolution (Epic's table) that holds n samples."""
    return next((r for r in LANDSCAPE_SIZES if r >= n), LANDSCAPE_SIZES[-1])


def landscape_layout(res: int) -> dict[str, int]:
    """Components per side, sections per component and quads per section of a recommended resolution. Two sections per
    component make a quarter of the draw calls of one."""
    if (res - 1) % 126 == 0:
        return {"components": (res - 1) // 126, "sections": 2, "quads": 63}
    return {"components": (res - 1) // 254, "sections": 2, "quads": 127}


def landscape_settings(width_m: float, height_m: float, top_m: float, res: int) -> dict:
    """Import settings that map the heightmap 1:1 to meters. 16-bit 0..65535 covers -256..256 × ZScale/100 m;
    raising the actor by half the range puts pixel 0 at Z = 0."""
    z_scale = max(top_m, 0.01) * 100 / 512
    return {"resolution": res, "scale_x": round(width_m * 100 / (res - 1), 4), "scale_y": round(height_m * 100 / (res - 1), 4),
            "scale_z": round(z_scale, 4), "location_z_cm": round(256 * z_scale, 3), "height_range_m": round(top_m, 3)}


def rectangles(mask: np.ndarray) -> list[list[int]]:
    """The True cells of a mask as few rectangles [x0, y0, x1, y1] (ends included): rows of equal runs joined."""
    out: list[list[int]] = []
    growing: dict[tuple[int, int], list[int]] = {}
    for y in np.flatnonzero(mask.any(axis=1)):
        edges = np.flatnonzero(np.diff(np.concatenate([[0], mask[y].astype(np.int8), [0]])))
        rows = {}
        for x0, x1 in zip(edges[::2], edges[1::2] - 1):
            key = (int(x0), int(x1))
            box = growing.get(key)
            if box and box[3] == y - 1:
                box[3] = int(y)
            else:
                box = [key[0], int(y), key[1], int(y)]
                out.append(box)
            rows[key] = box
        growing = rows
    return out


def is_vr(b: Built) -> bool:
    return bool(b.doc.meta.get("vr")) or "vr" in (b.doc.template or "").split("_")


# ---------------------------------------------------------------- parts of the package

def _strong_weights(b: Built, res: int) -> np.ndarray:
    """Layer weights without the faint ones, summing to 1."""
    w = weights_at(b, res, res)
    if len(w):
        w = np.where(w < MIN_WEIGHT, 0, w)
        w = w / np.maximum(w.sum(0, keepdims=True), 1e-6)
    return w


def _layers(pkg: Package, textures: dict[str, dict[str, Any]], res: int) -> list[dict[str, Any]]:
    w, out = _strong_weights(pkg.built, res), []
    for i, m in enumerate(pkg.doc.materials):
        if w[i].max() < 1 / 255:                   # never seen: not worth a layer
            continue
        rel = f"weightmaps/{safe_name(m.id)}.png"
        pkg.add_image(rel, Image.fromarray((w[i] * 255 + 0.5).astype(np.uint8), "L"))
        out.append({"id": m.id, "name": m.name or m.id, "weightmap": rel, **textures.get(m.id, {})})
    return out


def _placed_mesh(models: Models, mid: str, part, key: str, **more: Any) -> dict[str, Any]:
    """A piece of the map itself (water, island, tunnel...) as a mesh around its own center."""
    v = np.asarray(part.vertices, np.float64)
    c = (v.min(0) + v.max(0)) / 2
    models.mesh(mid, [Prim(v - c, np.asarray(part.normals, np.float64), np.asarray(part.uv, np.float64),
                           np.asarray(part.faces, np.int64), key)], {"type": "triangles"} if more.get("collide") else None)
    return {"mesh": mid, "loc_cm": [round(float(x) * 100, 2) for x in (c[0], c[2], c[1])], **more}


def _holes(b: Built, res: int) -> np.ndarray | None:
    """The Landscape vertices to hide: the mouths of the tunnels, and what is not entirely inside the outline of the map.
    The engine cuts between a hidden vertex and the next, so the strip of ground along the outline is one cell wider
    (volumes_for with grow=1) and lies under that cut."""
    holes, cells = holes_at(b, res, edge=False), cells_outside(b.doc, res - 1, res - 1)
    if cells is None:
        return holes
    c = np.pad(cells, 1)
    touched = c[:-1, :-1] | c[:-1, 1:] | c[1:, :-1] | c[1:, 1:]
    return touched if holes is None else holes | touched


def _volumes(pkg: Package, models: Models, textures: dict[str, dict[str, Any]], res: int, texture_size: int) -> list[dict[str, Any]]:
    out = []
    for v in volumes_for(pkg.built, res, grow=1):
        for i, p in enumerate(v.parts):
            m, t = pkg.doc.material(p.material), textures.get(p.material or "")
            if p.material == GROUND:
                pkg.add_image("textures/ground.png", albedo(pkg.built, texture_size))
                key = models.material({"kind": "pbr", "color": [1, 1, 1, 1], "albedo": "textures/ground.png", "roughness": 0.9,
                                       "metallic": 0.0}, "ground")
            elif m is None or t is None:
                key = models.flat(p.color)
            else:
                key = models.material({"kind": "pbr", "color": [1, 1, 1, 1], "albedo": t["albedo"], "normal": t["normal"],
                                       "roughness": m.roughness, "metallic": 0.0}, safe_name(m.id))
            name = f"{safe_name(v.id)}_{p.role}{i}"
            out.append(_placed_mesh(models, name, p, key, label=f"{v.name or v.id} {p.role}", folder=v.layer, id=v.id,
                                    kind=v.kind, collide=True))
    return out


def _water_material(pkg: Package, models: Models, material_id: str, opacity: float, speed: float, texture_size: int,
                    repeats: float = 1.0) -> str:
    """`speed` in texture repeats per second along v, `repeats` of the texture per unit of uv."""
    from ..surface import material_maps
    from ..water import looks

    m = looks(pkg.doc)[material_id]
    stem = "textures/water_" + safe_name(material_id)
    if not (pkg.root / f"{stem}.png").exists():
        mm = material_maps(m, pkg.built.resolver.file, max_side=min(1024, texture_size), seed=pkg.doc.seed, directx=True)
        pkg.add_image(f"{stem}.png", mm.albedo)
        pkg.add_image(f"{stem}_normal.png", mm.normal)
    glow = 2.5 if m.preset == "lava" else 0.0
    return models.material({"kind": "water", "color": [1, 1, 1, 1], "albedo": f"{stem}.png", "normal": f"{stem}_normal.png",
                            "roughness": m.roughness, "opacity": round(opacity, 3), "speed": round(speed, 4),
                            "repeats": round(repeats, 4), "glow": glow, "blend": "opaque" if opacity >= 1 else "translucent"},
                           "water_" + safe_name(material_id))


def _waters(pkg: Package, models: Models, texture_size: int) -> list[dict[str, Any]]:
    from ..water import WATER_ID, looks

    mats, out = looks(pkg.doc), []
    for w in pkg.built.water_bodies():
        for i, p in enumerate(w.parts):
            flow = w.flow if p.role == "water" else max(3.0, w.flow * 4)
            if w.kind == "sea":
                flow = 0.02 * mats[p.material].tiling
            key = _water_material(pkg, models, p.material, w.opacity, flow / mats[p.material].tiling, texture_size)
            out.append(_placed_mesh(models, f"{safe_name(w.id)}_{p.role}{i}", p, key, label=f"{w.name or w.id} {p.role}",
                                    folder="water", id=w.id, kind=p.role, collide=False))
    if pkg.water_height is not None:                       # the sea reaches past the map, to the horizon
        W, H = pkg.doc.size
        reach = max(W, H)
        tile = mats[WATER_ID].tiling
        key = _water_material(pkg, models, WATER_ID, 0.95, 0.02, texture_size)
        x0, x1, y0, y1 = -reach, W + reach, -reach, H + reach
        v = np.array([[x0, 0, y0], [x1, 0, y0], [x0, 0, y1], [x1, 0, y1]], np.float64)
        c = np.array([(x0 + x1) / 2, 0, (y0 + y1) / 2])
        models.mesh("sea", [Prim(v - c, np.tile([0.0, 1, 0], (4, 1)), v[:, [0, 2]] / tile, np.array([[0, 2, 1], [1, 2, 3]]), key)])
        out.append({"mesh": "sea", "loc_cm": [round(c[0] * 100, 2), round(c[2] * 100, 2), round(pkg.water_height * 100, 2)],
                    "label": "Sea", "folder": "water", "id": "sea", "kind": "sea", "collide": False})
    return out


def _nav_blocks(b: Built, step: float = 2.0) -> list[dict[str, Any]]:
    """Boxes where agents cannot walk because of the water (the same cells as nav.png): {x, y, z, sx, sy, sz, yaw} in cm.
    Rivers get turned boxes along their course, lakes rows of boxes, the sea one box under its surface."""
    wet = b.water >= 0.5
    g, out = b.grid, []

    def box(x: float, y: float, z0: float, z1: float, sx: float, sy: float, yaw: float = 0.0) -> None:
        out.append({"x": round(x * 100, 1), "y": round(y * 100, 1), "z": round((z0 + z1) * 50, 1), "sx": round(sx * 100, 1),
                    "sy": round(sy * 100, 1), "sz": round((z1 - z0) * 100, 1), "yaw": round(yaw, 2)})

    for r in g.water.rivers.values():
        n = max(1, round(step / max(float(r.s[1]), 1e-6)))
        start = None
        idx = [*range(0, len(r.s), n)]
        if idx[-1] != len(r.s) - 1:
            idx.append(len(r.s) - 1)
        for i, j in zip(idx, idx[1:]):
            mid = (r.line[i] + r.line[j]) / 2
            row, col = min(g.rows - 1, round(mid[1] / g.dy)), min(g.cols - 1, round(mid[0] / g.dx))
            if 0 <= row and 0 <= col and wet[row, col]:
                d = r.line[j] - r.line[i]
                depth = float(max(r.depth[i], r.depth[j]))
                start = float(np.hypot(*d))
                box(mid[0], mid[1], float(min(r.level[i], r.level[j])) - depth - 0.5, float(max(r.level[i], r.level[j])) + 0.1,
                    start + 0.6, float(r.half[i] + r.half[j]), math.degrees(math.atan2(d[1], d[0])))
    for k in g.water.lakes.values():
        rows = max(1, math.ceil(k.mask.any(1).sum() / 48))
        bottom = k.level - k.region.depth - 1
        for r0 in range(0, g.rows, rows):
            run = k.mask[r0:r0 + rows].any(0)
            edge = np.flatnonzero(np.diff(np.r_[0, run.astype(np.int8), 0]))
            for a, z in edge.reshape(-1, 2):
                box((a + z - 1) / 2 * g.dx, (r0 + (rows - 1) / 2) * g.dy, bottom, k.level + 0.1, (z - a) * g.dx, rows * g.dy)
    if b.doc.terrain.water_level is not None and float(b.water.max()) >= 0.5:
        W, H = b.doc.size
        level = b.doc.terrain.water_level * b.doc.terrain.height_scale
        box(W / 2, H / 2, -10, level - 0.05, W, H)
    return out


def _light(b: Built) -> dict[str, Any]:
    """The map's look as an Unreal sun and sky."""
    look = b.doc.look
    az, alt = math.radians(look.sun_azimuth), max(15.0, min(80.0, look.sun_altitude))
    tint = hex_rgb(look.tint) / 255.0
    bright = float(look.ambient) * float(tint @ (0.2126, 0.7152, 0.0722))
    # the light travels away from the azimuth (clockwise from the map's top)
    yaw = math.degrees(math.atan2(math.cos(az), -math.sin(az)))
    return {"sun_yaw": round(yaw, 2), "sun_pitch": round(-alt, 2), "color": [round(float(c / max(tint.max(), 1e-3)), 4) for c in tint],
            "brightness": round(max(0.25, min(1.2, bright)), 3)}


def _marker(p) -> str | None:
    """What stands for the object in the game besides its model: a PlayerStart, a trigger volume or a target point."""
    if p.kind == "spawn":
        return "player_start"
    if p.kind in TRIGGERS:
        return "trigger"
    return "point" if kind(p.kind).category in ("spawn", "objective", "camp", "artifact") or p.kind in (
        "teleport_anchor", "build_spot", "pickup", "loot", "supply_drop") else None


def export(b: Built, out_dir: Path, topdown: Image.Image | None = None, include_scatter: bool = True,
           include_nav: bool = True, texture_size: int = 2048, include_lods: bool = True, target: str = "auto") -> list[Path]:
    """`target`: "desktop", "vr" (lighter terrain, textures and materials for a standalone headset) or "auto" (vr for the
    VR layouts)."""
    vr = target == "vr" or (target == "auto" and is_vr(b))
    if vr:
        texture_size = min(texture_size, VR_TEXTURE)
    pkg = new_package(b, out_dir, "unreal")
    write_common(pkg, topdown)
    collect_placements(pkg, include_scatter)
    textures = write_textures(pkg, "directx", texture_size)
    W, H = b.doc.size
    res = resolution_for(max(b.grid.shape))
    if vr:
        res = min(res, resolution_for(math.ceil(max(W, H) / VR_QUAD) + 1))
    h16, top = height16(b, res, res)
    pkg.add_image("heightmap.png", png16(h16))
    holes = _holes(b, res)
    if holes is not None:
        pkg.add_image("weightmaps/holes.png", Image.fromarray(holes.astype(np.uint8) * 255, "L"))
    layers = _layers(pkg, textures, res)
    ls = landscape_settings(W, H, top, res)
    nav = write_nav(pkg, topdown.size if topdown is not None else None) if include_nav else None

    sea = sea_level(b)
    models = Models(pkg)
    actors = _actors(pkg, models)
    volumes = _volumes(pkg, models, textures, res, texture_size)
    waters = _waters(pkg, models, texture_size)
    data = {"format": "asset-forge-unreal/2", "name": pkg.name, "target": "vr" if vr else "desktop",
            "landscape": {**ls, **landscape_layout(res), "holes": "weightmaps/holes.png" if holes is not None else None,
                          "hole_rects": rectangles(holes) if holes is not None else []},
            "layers": layers, "materials": models.materials, "meshes": models.meshes,
            "water_height_cm": None if sea is None else round(sea * 100, 2),
            "kill_z_cm": round((min(0.0, b.lowest_floor or 0.0) - KILL_BELOW) * 100, 2) if shaped(b.doc) else None,
            "volumes": volumes, "waters": waters, "has_holes": holes is not None,
            "size_cm": [W * 100, H * 100], "top_cm": round(top * 100, 2), "light": _light(b), "placements": actors,
            "zones": [{**z.model_dump(), "ue_x": z.x * 100, "ue_y": z.y * 100, "ue_z": round(b.height_at(z.x, z.y) * 100, 2)}
                      for z in b.doc.zones],
            "lods": [[r, s] for (r, *_), s in zip(LEVELS, SCREEN_HEIGHTS)] if include_lods else [],
            "nav": None if not include_nav else {"height_cm": round(_ceiling(b, top) * 100, 2), "agent_radius_cm": NAV_AGENT_RADIUS * 100,
                                                 "agent_max_slope": NAV_MAX_SLOPE, "blocked": _nav_blocks(b)}}
    pkg.add(f"{pkg.name}.mapdata.json", dump(data))
    pkg.add("import_map.py", SCRIPT.read_text(encoding="utf-8").replace("__NAME__", pkg.name))
    pkg.add("map_info.json", dump({**summary(pkg), "engine": "unreal", "target": data["target"], "landscape": ls, "navigation": nav}))
    pkg.add("README.md", README.format(name=pkg.name, **ls, w=W, h=H)
            + (README_NAV.format(radius=NAV_AGENT_RADIUS, slope=NAV_MAX_SLOPE) if include_nav else "") + (README_VR if vr else ""))
    return pkg.files


def _ceiling(b: Built, top: float) -> float:
    """Highest walkable ground: the terrain's or an island's."""
    return max([top, *(float(p.vertices[:, 1].max()) for v in b.volume_meshes() for p in v.parts)])


def _actors(pkg: Package, models: Models) -> list[dict[str, Any]]:
    kinds: dict[str, set[str]] = {}
    blocks: dict[str, bool] = {}
    first: dict[str, Any] = {}
    for p in pkg.placements:
        if p.asset:
            kinds.setdefault(p.asset, set()).add(p.kind)
            blocks[p.asset] = blocks.get(p.asset, False) or p.blocks
            first.setdefault(p.asset, p)
    made: dict[str, str | None] = {}
    for rel, p in sorted(first.items()):
        mid, path = Path(rel).stem, pkg.root / rel
        made[rel] = models.sprite(mid, path, p.width, p.height) if p.asset_kind == "image" else models.model(mid, path, kinds[rel], blocks[rel])
        path.unlink()                                  # the converted mesh and its textures replace it
        pkg.files.remove(path)
    if (pkg.root / "assets").is_dir() and not any((pkg.root / "assets").iterdir()):
        (pkg.root / "assets").rmdir()
    pkg.asset_files = {ref: models.meshes[mid]["file"] for ref, rel in pkg.asset_files.items() if (mid := made.get(rel))}
    out = []
    for i, p in enumerate(pkg.placements):
        d = p.to_dict()
        mid = made.get(p.asset or "")
        d.pop("lods")
        d.update(ue_x=round(p.x * 100, 2), ue_y=round(p.y * 100, 2), ue_z=round(p.h * 100, 2), mesh=mid,
                 asset=models.meshes[mid]["file"] if mid else None, small=p.kind in SMALL, scatter=i >= len(pkg.doc.objects),
                 marker=_marker(p))
        if mid is None:
            d["material"] = models.flat(p.color)
        out.append(d)
    return out


README = """# {name} — Unreal Engine 5

## Import

1. Open your project in Unreal Engine **5.9** or newer. If **Tools > Execute Python Script** is missing, enable the
   **Python Editor Script Plugin** (Edit > Plugins) and restart the editor.
2. **Tools > Execute Python Script** > `import_map.py`.

That builds and saves the level `/Game/AssetForgeMaps/{name}/{name}`: the Landscape with its painted layers, water,
models, collision, spawn points, triggers, sun, sky, and the navigation mesh. The Output Log (filter `Asset Forge`)
ends with what was made and anything that needs your attention. You are asked to save an unsaved level first.

Without opening the editor:

```
UnrealEditor-Cmd.exe "C:/path/MyGame.uproject" -ExecutePythonScript="C:/path/{name}_unreal/import_map.py" -unattended -RenderOffScreen
```

or `forge map unreal <this folder> --project C:/path/MyGame.uproject`, which finds the engine and prints the result.

**Importing again** after exporting a new version replaces what the script made (actors tagged `AssetForge`) and keeps
the actors you added to the level.

The options at the top of `import_map.py` turn parts off (nanite, lights, navigation, terrain as a mesh...).

## What is in the level

- **Objects** are static mesh actors in `{name}/<layer>`; scattered trees, rocks and plants are instanced, one actor
  per model. Objects without a model are colored shapes.
- **Tags** on every actor carry the map's data: `kind=tower`, `team=a`, `id=...` and the object's own properties
  (`target_cm=x,y,z` on jump pads and portals). In Blueprint: *Get All Actors with Tag*.
- **Spawns** are PlayerStarts (Player Start Tag = team), gameplay areas are trigger boxes, objectives, camps, enemy
  spawns and battle royale zones have a TargetPoint in `{name}/gameplay`.

## Landscape by hand

Only for engines before 5.9, where the script uses a terrain mesh instead. Landscape mode > Import from File >
`heightmap.png` ({resolution}×{resolution}, 16-bit), {w} × {h} m, heights 0..{height_range_m} m:

| Setting | Value |
|---|---|
| Location | X 0, Y 0, Z {location_z_cm} |
| Scale | X {scale_x}, Y {scale_y}, Z {scale_z} |

Location is the corner of the Landscape. Add one layer per file in `weightmaps/`; the textures (albedo + DirectX
normal) are in `textures/`. `weightmaps/holes.png` marks the mouths of the tunnels (visibility layer) and, on a map that is
not a square, everything outside its outline.

`terrain.glb`, `volumes.glb` and `water.glb` are the terrain, islands, bridges, tunnels and rivers for other tools.
"""

README_NAV = """
## Navigation

The script spawns a **NavMeshBoundsVolume** over the whole map, blocks the water with NavModifierVolumes and builds the
navmesh: press **P** in the viewport to see it. The map was checked for agents of {radius} m radius and slopes up to
{slope}°; the agent's size is a project setting (Project Settings > Navigation System). `nav.png` is the walkable
preview Asset Forge computed (green walkable, red blocked, blue water; row 0 = map top).
"""

README_VR = """
## VR

This package is for a headset: 1 unit = 1 cm at real scale, PlayerStarts on the floor, a coarser Landscape, 1024 px
textures, one texture per terrain layer, a single dynamic light, no Lumen, fog or real-time sky capture. The navmesh is
the teleport area of the VR Template. Recommended project settings (Config/DefaultEngine.ini), not changed by the script:

```
[/Script/Engine.RendererSettings]
r.ForwardShading=True
r.AntiAliasingMethod=3
r.MSAACount=4
vr.InstancedStereo=True
vr.MobileMultiView=True
r.MobileHDR=False
r.DynamicGlobalIlluminationMethod=0
r.ReflectionMethod=0
r.Shadow.Virtual.Enable=0
```
"""
