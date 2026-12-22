"""Godot 4 package: `<name>.tscn` (terrain, water, assets and placeholders, lights) with paths relative to the scene,
plus a 16-bit raw heightmap for Terrain3D and RGBA splat maps.

Copy the folder into the Godot project (anywhere under res://) and open the scene. Frame: Godot is Y-up and
right-handed: X = map x, Z = map y, Y = height; a clockwise yaw seen from above is a negative rotation around +Y.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image

from ..build import Built
from .common import (Package, Placement, collect_placements, color_rgb01, dump, height16, new_package, summary,
                     weights_at, write_common, write_textures)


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
             props: dict[str, str] | None = None) -> None:
        head = f'[node name="{name}"'
        if type_:
            head += f' type="{type_}"'
        if parent is not None:
            head += f' parent="{parent}"'
        if instance:
            head += f' instance=ExtResource("{instance}")'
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


def build_scene(pkg: Package, include_lights: bool = True) -> str:
    doc = pkg.doc
    W, H = doc.size
    sc = _Scene()
    root = "Map"
    sc.node(root, None, "Node3D")
    terrain = sc.ext_res("PackedScene", "terrain.glb")
    sc.node("Terrain", ".", instance=terrain)
    if pkg.water_height is not None:
        wmat = sc.sub_res("water", "StandardMaterial3D", {"transparency": "1", "albedo_color": _color(doc.look.water_color, 0.82),
                                                          "roughness": "0.05", "metallic_specular": "0.8"})
        plane = sc.sub_res("water_plane", "PlaneMesh", {"material": f'SubResource("{wmat}")',
                                                        "size": f"Vector2({_f(W)}, {_f(H)})"})
        sc.node("Water", ".", "MeshInstance3D", props={"transform": transform(W / 2, pkg.water_height, H / 2, 0),
                                                       "mesh": f'SubResource("{plane}")'})
    groups: dict[str, set[str]] = {}
    for p in pkg.placements:
        group = p.layer or "objects"
        if group not in groups:
            groups[group] = set()
            sc.node(_node_name(group.capitalize(), set()), ".", "Node3D")
        gname = _node_name(group.capitalize(), set())
        name = _node_name(p.name if p.layer != "scatter" else p.kind, groups[group])
        meta = {"metadata/kind": f'"{p.kind}"'}
        if p.team:
            meta["metadata/team"] = f'"{p.team}"'
        if p.asset and p.asset_kind == "mesh":
            sc.node(name, gname, instance=sc.ext_res("PackedScene", p.asset),
                    props={"transform": transform(p.x, p.h, p.y, p.yaw, p.scale), **meta})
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
        else:
            mesh = _placeholder_mesh(sc, p)
            sc.node(name, gname, "MeshInstance3D", props={
                "transform": transform(p.x, p.h + p.height * p.scale / 2, p.y, p.yaw, p.scale),
                "mesh": f'SubResource("{mesh}")', **meta})
        if include_lights and p.light:
            col = "#ffc46e" if p.kind == "lamp" else "#ff7a2a"
            sc.node("Light", f"{gname}/{name}", "OmniLight3D", props={
                "transform": transform(0, p.height * (0.5 if not p.asset else 1.0), 0, 0, 1.0 / max(p.scale, 1e-3)),
                "light_color": _color(col), "light_energy": "1.6", "omni_range": "9.0", "shadow_enabled": "false"})
    return sc.text()


def export(b: Built, out_dir: Path, topdown: Image.Image | None = None, include_scatter: bool = True,
           include_lights: bool = True) -> list[Path]:
    pkg = new_package(b, out_dir, "godot")
    write_common(pkg, topdown)
    collect_placements(pkg, include_scatter)
    textures = write_textures(pkg, "opengl")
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
    pkg.add(f"{pkg.name}.tscn", build_scene(pkg, include_lights))
    pkg.add("placements.json", dump([p.to_dict() for p in pkg.placements]))
    info = {**summary(pkg), "engine": "godot",
            "terrain3d": {"heightmap": "heightmap.r16", "width": cols, "height": rows, "format": "uint16 little-endian",
                          "height_range_m": round(top, 3),
                          "meters_per_pixel": round(b.grid.dx, 4)},
            "splat_maps": splats, "textures": textures}
    pkg.add("map_info.json", dump(info))
    pkg.add("README.md", README.format(name=pkg.name, w=b.doc.size[0], h=b.doc.size[1], top=round(top, 2),
                                       cols=cols, rows=rows, mpp=round(b.grid.dx, 4)))
    return pkg.files


README = """# {name} — Godot 4

1. Copy this folder anywhere into your Godot project (for example `res://maps/{name}/`).
2. Open `{name}.tscn`. Godot imports `terrain.glb` and the assets in `assets/` on the first scan.
3. The scene holds the terrain mesh, a water plane, every object and scatter instance (grouped by layer) and an
   OmniLight3D on each lamp and fire. Objects without an asset are colored placeholders: replace them by dragging a
   scene onto the node (keep the transform). Metadata `kind` and `team` are set on every node.

Map size: {w} × {h} m, heights 0..{top} m. +X = map right, +Z = map down, +Y = up.

## Terrain3D (optional)

`heightmap.r16` is {cols}×{rows}, 16-bit little-endian, 0..65535 = 0..{top} m, {mpp} m per pixel. In Terrain3D's
importer, use it with `height_offset = 0` and scale `{top}`. `splat_N.png` hold the material weights (RGBA = four
materials each, listed in `map_info.json`), and `textures/` the albedo and normal (OpenGL) maps.
"""
