"""Godot 4 package: `<name>.tscn` (terrain, water, assets and placeholders, lights, a NavigationRegion3D to bake) with
paths relative to the scene, plus a 16-bit raw heightmap for Terrain3D, RGBA splat maps and the nav.png overlay.

Copy the folder into the Godot project (anywhere under res://) and open the scene. Frame: Godot is Y-up and
right-handed: X = map x, Z = map y, Y = height; a clockwise yaw seen from above is a negative rotation around +Y.
"""
from __future__ import annotations

import json

import math
from pathlib import Path

import numpy as np
from PIL import Image

from ..build import Built
from .common import (NAV_AGENT_RADIUS, NAV_MAX_SLOPE, Package, Placement, collect_placements, color_rgb01, dump,
                     height16, new_package, summary, weights_at, write_common, write_nav, write_textures)

NAV_GROUP = "navigation_source"   # nodes (and their children) the NavigationMesh bake parses


def _f(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def transform(x: float, y: float, z: float, yaw_deg: float, scale: float = 1.0) -> str:
    """Transform3D text: rotation around +Y by -yaw (clockwise from above), uniform scale, origin."""
    a = math.radians(-yaw_deg)
    c, s = math.cos(a) * scale, math.sin(a) * scale
    rows = (c, 0.0, s, 0.0, scale, 0.0, -s, 0.0, c)
    return "Transform3D(" + ", ".join(_f(v) for v in (*rows, x, y, z)) + ")"


def _node_name(text: str, used: set[str]) -> str:
    base = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in text).strip("_") or "Node"
    name, i = base, 2
    while name in used:
        name, i = f"{base}_{i}", i + 1
    used.add(name)
    return name


class _Scene:
    def __init__(self) -> None:
        self.ext: list[str] = []
        self.sub: list[str] = []
        self.nodes: list[str] = []
        self._ext_ids: dict[tuple[str, str], str] = {}
        self._sub_ids: dict[str, str] = {}

    def ext_res(self, type_: str, path: str) -> str:
        key = (type_, path)
        if key not in self._ext_ids:
            rid = f"{len(self._ext_ids) + 1}_{''.join(ch for ch in Path(path).stem if ch.isalnum())[:24]}"
            self._ext_ids[key] = rid
            self.ext.append(f'[ext_resource type="{type_}" path="{path}" id="{rid}"]')
        return self._ext_ids[key]

    def sub_res(self, key: str, type_: str, props: dict[str, str]) -> str:
        if key not in self._sub_ids:
            rid = f"{type_}_{len(self._sub_ids) + 1}"
            self._sub_ids[key] = rid
            body = "\n".join(f"{k} = {v}" for k, v in props.items())
            self.sub.append(f'[sub_resource type="{type_}" id="{rid}"]\n{body}')
        return self._sub_ids[key]

    def node(self, name: str, parent: str | None, type_: str | None = None, instance: str | None = None,
             props: dict[str, str] | None = None, groups: list[str] | None = None) -> None:
        head = f'[node name="{name}"'
        if type_:
            head += f' type="{type_}"'
        if parent is not None:
            head += f' parent="{parent}"'
        if instance:
            head += f' instance=ExtResource("{instance}")'
        if groups:
            head += " groups=[" + ", ".join(f'"{g}"' for g in groups) + "]"
        head += "]"
        body = "\n".join(f"{k} = {v}" for k, v in (props or {}).items())
        self.nodes.append(head + ("\n" + body if body else ""))

    def text(self) -> str:
        steps = len(self.ext) + len(self.sub) + 1
        parts = [f"[gd_scene load_steps={steps} format=3]", *self.ext, *self.sub, *self.nodes]
        return "\n\n".join(parts) + "\n"


def _color(c: str, alpha: float = 1.0) -> str:
    r, g, b = color_rgb01(c)
    return f"Color({_f(r)}, {_f(g)}, {_f(b)}, {_f(alpha)})"


def _placeholder_mesh(sc: _Scene, p: Placement) -> str:
    mat = sc.sub_res(f"mat:{p.color}", "StandardMaterial3D",
                     {"albedo_color": _color(p.color), "roughness": "0.85"})
    w, h = max(p.width, 0.1), max(p.height, 0.1)
    key = f"mesh:{p.shape}:{w:.2f}:{h:.2f}:{p.color}"
    if p.shape == "box":
        return sc.sub_res(key, "BoxMesh", {"material": f'SubResource("{mat}")', "size": f"Vector3({_f(w)}, {_f(h)}, {_f(w)})"})
    if p.shape in ("cylinder", "cone"):
        top = "0.0" if p.shape == "cone" else _f(w / 2)
        return sc.sub_res(key, "CylinderMesh", {"material": f'SubResource("{mat}")', "top_radius": top,
                                                "bottom_radius": _f(w / 2), "height": _f(h)})
    return sc.sub_res(key, "SphereMesh", {"material": f'SubResource("{mat}")', "radius": _f(w / 2), "height": _f(h)})


def _collider(sc: _Scene, p: Placement, parent: str, scale: float, center_y: float) -> None:
    """StaticBody3D + CollisionShape3D sized from the kind (box for boxes, cylinder otherwise), so the navmesh bake
    carves the object. `scale` is the size factor not already applied by the parent's transform."""
    w, h = max(p.width, 0.1) * scale, max(p.height, 0.1) * scale
    if p.shape == "box":
        shape = sc.sub_res(f"shape:box:{w:.2f}:{h:.2f}", "BoxShape3D", {"size": f"Vector3({_f(w)}, {_f(h)}, {_f(w)})"})
    else:
        shape = sc.sub_res(f"shape:cyl:{w:.2f}:{h:.2f}", "CylinderShape3D", {"height": _f(h), "radius": _f(w / 2)})
    sc.node("Collider", parent, "StaticBody3D", props={"transform": transform(0, center_y, 0, 0, 1.0)})
    sc.node("Shape", f"{parent}/Collider", "CollisionShape3D", props={"shape": f'SubResource("{shape}")'})


def water_script(b) -> str:
    """Moves the texture of every river along its flow (tool script: also in the editor)."""
    from ..water import looks

    mats = looks(b.doc)
    speed = {f"{w.id}_{p.role}{i}": round((w.flow if p.role == "water" else max(3.0, w.flow * 4)) / mats[p.material].tiling, 4)
             for w in b.water_bodies() for i, p in enumerate(w.parts)}
    return WATER_GD.replace("__SPEEDS__", json.dumps(speed))


WATER_GD = """@tool
extends Node3D
## Scrolls the water of the rivers along their flow. Speeds are texture repeats per second, by mesh name.

const SPEEDS := __SPEEDS__

var _moving: Array = []


func _ready() -> void:
	for node in find_children("*", "MeshInstance3D", true, false):
		var speed := 0.0
		for key in SPEEDS:
			if String(node.name).begins_with(String(key).validate_node_name()):
				speed = SPEEDS[key]
		var mat = node.get_active_material(0)
		if speed > 0.0 and mat is BaseMaterial3D:
			mat = mat.duplicate()
			node.set_surface_override_material(0, mat)
			_moving.append([mat, speed])


func _process(delta: float) -> void:
	for m in _moving:
		m[0].uv1_offset.y = fposmod(m[0].uv1_offset.y - m[1] * delta, 1.0)
"""


def build_scene(pkg: Package, include_lights: bool = True, include_nav: bool = True) -> str:
    doc = pkg.doc
    W, H = doc.size
    sc = _Scene()
    root = "Map"
    sc.node(root, None, "Node3D")
    nav_groups = [NAV_GROUP] if include_nav else None
    terrain = sc.ext_res("PackedScene", "terrain.glb")
    sc.node("Terrain", ".", instance=terrain, groups=nav_groups)
    if pkg.built.volume_meshes():
        sc.node("IslandsAndTunnels", ".", instance=sc.ext_res("PackedScene", "volumes.glb"), groups=nav_groups)
    if include_nav:
        # parsed: mesh instances and static colliders of the nodes in NAV_GROUP (terrain and object layers, not the
        # water plane); bake it in the editor (select Navigation > Bake NavigationMesh)
        navmesh = sc.sub_res("navmesh", "NavigationMesh", {
            "geometry_parsed_geometry_type": "2", "geometry_source_geometry_mode": "1",
            "geometry_source_group_name": f'&"{NAV_GROUP}"', "agent_radius": _f(NAV_AGENT_RADIUS),
            "agent_max_slope": _f(NAV_MAX_SLOPE)})
        sc.node("Navigation", ".", "NavigationRegion3D", props={"navigation_mesh": f'SubResource("{navmesh}")'})
    if pkg.water_height is not None:
        wmat = sc.sub_res("water", "StandardMaterial3D", {"transparency": "1", "albedo_color": _color(doc.look.water_color, 0.82),
                                                          "roughness": "0.05", "metallic_specular": "0.8"})
        plane = sc.sub_res("water_plane", "PlaneMesh", {"material": f'SubResource("{wmat}")',
                                                        "size": f"Vector2({_f(W)}, {_f(H)})"})
        sc.node("Water", ".", "MeshInstance3D", props={"transform": transform(W / 2, pkg.water_height, H / 2, 0),
                                                       "mesh": f'SubResource("{plane}")'})
    if (pkg.root / "water.glb").exists():
        sc.node("RiversAndLakes", ".", instance=sc.ext_res("PackedScene", "water.glb"), props={
            "script": f'ExtResource("{sc.ext_res("Script", "water_flow.gd")}")'})
    groups: dict[str, set[str]] = {}
    for p in pkg.placements:
        group = p.layer or "objects"
        if group not in groups:
            groups[group] = set()
            sc.node(_node_name(group.capitalize(), set()), ".", "Node3D", groups=nav_groups)
        gname = _node_name(group.capitalize(), set())
        name = _node_name(p.name if p.layer != "scatter" else p.kind, groups[group])
        meta = {"metadata/kind": json.dumps(p.kind)}
        if p.team:
            meta["metadata/team"] = json.dumps(p.team)
        if "target_x" in p.props:
            meta["metadata/target"] = f"Vector3({p.props['target_x']:g}, {p.props['target_height']:g}, {p.props['target_y']:g})"
        if p.asset and p.asset_kind == "mesh":
            sc.node(name, gname, instance=sc.ext_res("PackedScene", p.asset),
                    props={"transform": transform(p.x, p.h, p.y, p.yaw, p.scale), **meta})
            if include_nav and p.blocks:
                _collider(sc, p, f"{gname}/{name}", 1.0, p.height / 2)
        elif p.asset and p.asset_kind == "image":
            tex = sc.ext_res("Texture2D", p.asset)
            try:
                tw = Image.open(pkg.root / p.asset).width
            except OSError:
                tw = 512
            sc.node(name, gname, "Sprite3D", props={
                "transform": transform(p.x, p.h + p.height * p.scale / 2, p.y, 0, 1.0),
                "billboard": "2", "pixel_size": _f(p.width * p.scale / max(tw, 1)), "texture": f'ExtResource("{tex}")',
                "alpha_cut": "1", **meta})
            if include_nav and p.blocks:
                _collider(sc, p, f"{gname}/{name}", p.scale, 0.0)
        else:
            mesh = _placeholder_mesh(sc, p)
            sc.node(name, gname, "MeshInstance3D", props={
                "transform": transform(p.x, p.h + p.height * p.scale / 2, p.y, p.yaw, p.scale),
                "mesh": f'SubResource("{mesh}")', **meta})
            if include_nav and p.blocks:
                _collider(sc, p, f"{gname}/{name}", 1.0, 0.0)
        if include_lights and p.light:
            col = "#ffc46e" if p.kind == "lamp" else "#ff7a2a"
            sc.node("Light", f"{gname}/{name}", "OmniLight3D", props={
                "transform": transform(0, p.height * (0.5 if not p.asset else 1.0), 0, 0, 1.0 / max(p.scale, 1e-3)),
                "light_color": _color(col), "light_energy": "1.6", "omni_range": "9.0", "shadow_enabled": "false"})
    return sc.text()


def export(b: Built, out_dir: Path, topdown: Image.Image | None = None, include_scatter: bool = True,
           include_lights: bool = True, include_nav: bool = True, texture_size: int = 2048) -> list[Path]:
    pkg = new_package(b, out_dir, "godot")
    write_common(pkg, topdown, suffix="-col")     # Godot makes a trimesh StaticBody3D for nodes named so
    collect_placements(pkg, include_scatter)
    textures = write_textures(pkg, "opengl", texture_size)
    rows, cols = b.grid.shape
    h16, top = height16(b, rows, cols)
    pkg.add("heightmap.r16", h16.astype("<u2").tobytes())
    w = weights_at(b, rows, cols)
    splats = []
    for i in range(0, len(w), 4):
        chunk = np.zeros((4, rows, cols), np.float32)
        chunk[: len(w[i:i + 4])] = w[i:i + 4]
        im = Image.fromarray((np.moveaxis(chunk, 0, -1) * 255 + 0.5).astype(np.uint8), "RGBA")
        rel = f"splat_{i // 4}.png"
        pkg.add_image(rel, im)
        splats.append({"file": rel, "materials": [m.id for m in b.doc.materials[i:i + 4]]})
    nav = write_nav(pkg, topdown.size if topdown is not None else None) if include_nav else None
    if (pkg.root / "water.glb").exists():
        pkg.add("water_flow.gd", water_script(b))
    pkg.add(f"{pkg.name}.tscn", build_scene(pkg, include_lights, include_nav))
    pkg.add("placements.json", dump([p.to_dict() for p in pkg.placements]))
    info = {**summary(pkg), "engine": "godot",
            "terrain3d": {"heightmap": "heightmap.r16", "width": cols, "height": rows, "format": "uint16 little-endian",
                          "height_range_m": round(top, 3),
                          "meters_per_pixel": round(b.grid.dx, 4)},
            "splat_maps": splats, "textures": textures, "navigation": nav}
    pkg.add("map_info.json", dump(info))
    pkg.add("README.md", README.format(name=pkg.name, w=b.doc.size[0], h=b.doc.size[1], top=round(top, 2),
                                       cols=cols, rows=rows, mpp=round(b.grid.dx, 4))
            + (README_NAV.format(radius=NAV_AGENT_RADIUS, slope=NAV_MAX_SLOPE, group=NAV_GROUP) if include_nav else ""))
    return pkg.files


README = """# {name} — Godot 4

1. Copy this folder anywhere into your Godot project (for example `res://maps/{name}/`).
2. Open `{name}.tscn`. Godot imports `terrain.glb` and the assets in `assets/` on the first scan.
3. The scene holds the terrain mesh, a water plane, every object and scatter instance (grouped by layer) and an
   OmniLight3D on each lamp and fire. Objects without an asset are colored placeholders: replace them by dragging a
   scene onto the node (keep the transform). Metadata `kind` and `team` are set on every node. Godot makes the levels
   of detail of the models on import (Generate LODs, on by default).

Terrain, floating islands, bridges and tunnels (`volumes.glb`) come in with trimesh collision (their node names end in
`-col`). The tunnel mouths are real openings in `terrain.glb`; Terrain3D users punch them with its hole tool, or keep
the mesh.

Map size: {w} × {h} m, heights 0..{top} m. +X = map right, +Z = map down, +Y = up.

## Terrain3D (optional)

`heightmap.r16` is {cols}×{rows}, 16-bit little-endian, 0..65535 = 0..{top} m, {mpp} m per pixel. In Terrain3D's
importer, use it with `height_offset = 0` and scale `{top}`. `splat_N.png` hold the material weights (RGBA = four
materials each, listed in `map_info.json`), and `textures/` the albedo and normal (OpenGL) maps.
"""

README_NAV = """
## Navigation

The `Navigation` node is a NavigationRegion3D with a NavigationMesh set up for agents of {radius} m radius and slopes
up to {slope}°. It parses the mesh instances and static colliders of the nodes in the `{group}` group (the terrain
and the object layers; the water plane is left out). Bake it once: select `Navigation` and click **Bake
NavigationMesh** in the toolbar (or call `bake_navigation_mesh()` at runtime). Blocking objects carry a StaticBody3D
with a box or cylinder shape sized from their kind, so the bake carves them. Large maps bake faster with a bigger
`cell_size` (keep it equal to the navigation map's cell size in Project Settings).

`nav.png` is the walkable preview Asset Forge computed (green walkable, red blocked, blue water; row 0 = map top),
useful as a 2D collision map.
"""
