"""What every engine package shares: the baked map (heights, splat maps, textures, terrain mesh), the asset copies and
a neutral list of placements. Each engine module converts placements to its own frame and writes its importer.

Neutral frame: meters, x right, y down (map plane), `h` = height above the lowest point, `yaw` = degrees clockwise
seen from above with 0 = the asset's forward (+Z in glTF) pointing to map +y.
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from ..build import Built
from ..geometry import resample
from ..kinds import kind
from ..materials import hex_rgb, rgb_hex


NAV_AGENT_RADIUS = 0.5   # meters
NAV_MAX_SLOPE = 35.0     # degrees


def safe_name(text: str, fallback: str = "map") -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", text).strip("_")
    return s or fallback


@dataclass
class Placement:
    id: str
    name: str
    kind: str
    layer: str
    x: float
    y: float
    h: float
    yaw: float
    scale: float
    team: str | None = None
    color: str = "#a3a3a3"
    asset: str | None = None        # path inside the package (assets/...)
    asset_kind: str | None = None   # "mesh" | "image"
    shape: str = "box"
    width: float = 1.0              # placeholder diameter (m)
    height: float = 1.0             # placeholder height (m)
    light: bool = False
    blocks: bool = False            # blocks movement: engines add a collider / nav obstacle (see nav.py)
    props: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = {k: v for k, v in self.__dict__.items()}
        for k in ("x", "y", "h", "yaw", "scale", "width", "height"):
            d[k] = round(float(d[k]), 3)
        return d


@dataclass
class Package:
    built: Built
    root: Path
    name: str
    files: list[Path] = field(default_factory=list)
    placements: list[Placement] = field(default_factory=list)
    asset_files: dict[str, str] = field(default_factory=dict)   # ref -> relative path
    water_height: float | None = None

    def add(self, rel: str, data: bytes | str | None = None, src: Path | None = None) -> Path:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if src is not None:
            shutil.copyfile(src, p)
        elif isinstance(data, str):
            p.write_text(data, encoding="utf-8", newline="\n")
        elif data is not None:
            p.write_bytes(data)
        if p not in self.files:
            self.files.append(p)
        return p

    def add_image(self, rel: str, im: Image.Image) -> Path:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        im.save(p)
        if p not in self.files:
            self.files.append(p)
        return p

    @property
    def doc(self):
        return self.built.doc


def new_package(b: Built, out_dir: Path, engine: str) -> Package:
    name = safe_name(b.doc.name)
    root = Path(out_dir) / f"{name}_{engine}"
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    return Package(b, root, name)


# ---------------------------------------------------------------- baked data

def heights_at(b: Built, rows: int, cols: int) -> np.ndarray:
    """Heights in meters resampled to (rows, cols), corners aligned with the map corners (row 0 = map top)."""
    return resample(b.height_m, rows, cols)


def height16(b: Built, rows: int, cols: int) -> tuple[np.ndarray, float]:
    """uint16 heights (0 = lowest = 0 m, 65535 = max) and the max height in meters."""
    hm = heights_at(b, rows, cols)
    top = float(max(hm.max(), 1e-3))
    return np.clip(np.round(hm / top * 65535), 0, 65535).astype(np.uint16), top


def png16(arr: np.ndarray) -> Image.Image:
    a = np.ascontiguousarray(arr, dtype="<u2")
    return Image.frombytes("I;16", (a.shape[1], a.shape[0]), a.tobytes())


def weights_at(b: Built, rows: int, cols: int) -> np.ndarray:
    w = np.stack([resample(x, rows, cols) for x in b.weights]) if len(b.weights) else np.zeros((0, rows, cols))
    s = w.sum(0, keepdims=True)
    return w / np.maximum(s, 1e-6)


def write_textures(pkg: Package, normal: str = "opengl", size: int = 512) -> dict[str, dict[str, Any]]:
    """textures/<material>_albedo.png and _normal.png for each material. Returns {material: {albedo, normal, ...}}."""
    from forge_2d.surface import height_from_albedo, normal_from_height

    out = {}
    for m in pkg.doc.materials:
        tex = pkg.built.texture(m.id).convert("RGB")
        if tex.width != size:
            tex = tex.resize((size, size), Image.LANCZOS)
        a = f"textures/{safe_name(m.id)}_albedo.png"
        pkg.add_image(a, tex)
        h = height_from_albedo(tex.convert("RGBA"), 1.0, wrap=True)
        nm = Image.fromarray(normal_from_height(h, 4.0, wrap=True, directx=normal == "directx"), "RGB")
        n = f"textures/{safe_name(m.id)}_normal.png"
        pkg.add_image(n, nm)
        out[m.id] = {"albedo": a, "normal": n, "tiling": m.tiling, "name": m.name or m.id,
                     "roughness": m.roughness}
    return out


def water_height(b: Built) -> float | None:
    """A single water plane height (meters) that fills rivers and lakes, or None without water."""
    if float(b.water.max()) < 0.5:
        return None
    if b.doc.terrain.water_level is not None:
        return b.doc.terrain.water_level * b.doc.terrain.height_scale
    under = b.height_m[b.water > 0.5]
    return float(np.percentile(under, 85)) + 0.15


# ---------------------------------------------------------------- placements

def _copy_asset(pkg: Package, ref: str) -> tuple[str | None, str | None]:
    if ref in pkg.asset_files:
        rel = pkg.asset_files[ref]
        return rel, ("mesh" if rel.endswith((".glb", ".gltf")) else "image")
    a = pkg.built.resolver.resolve(ref)
    if a is None:
        return None, None
    src = a.mesh or a.image
    if src is None:
        return None, None
    base = safe_name(f"{a.project}_{a.slug}_v{a.version:03d}")
    rel = f"assets/{base}{src.suffix.lower()}"
    pkg.add(rel, src=src)
    pkg.asset_files[ref] = rel
    return rel, ("mesh" if a.mesh else "image")


def collect_placements(pkg: Package, include_scatter: bool = True) -> list[Placement]:
    b = pkg.built
    out: list[Placement] = []

    def team_color(team: str | None, default: str) -> str:
        t = b.doc.team(team)
        return t.color if t else default

    for o in b.doc.objects:
        k = kind(o.kind)
        rel, ak = _copy_asset(pkg, o.asset) if o.asset else (None, None)
        r = (o.radius or k.radius)
        out.append(Placement(o.id, o.name or k.title, o.kind, o.layer, o.x, o.y, b.height_at(o.x, o.y) + o.z,
                             o.rotation, o.scale, o.team, team_color(o.team, b.doc.look.colors.get(o.kind, k.color)),
                             rel, ak, k.shape, r * 2, k.height, k.category == "light", k.blocks,
                             {kk: v for kk, v in o.props.items() if isinstance(v, (str, int, float, bool))}))
    if include_scatter:
        for i, it in enumerate(b.instances):
            k = kind(it.kind)
            rel, ak = _copy_asset(pkg, it.asset) if it.asset else (None, None)
            out.append(Placement(f"{it.rule}-{i}", k.title, it.kind, "scatter", it.x, it.y, b.height_at(it.x, it.y),
                                 it.rotation, it.scale, None, b.doc.look.colors.get(it.kind, k.color), rel, ak,
                                 k.shape, k.radius * 2, k.height, k.category == "light", k.blocks))
    pkg.placements = out
    return out


def write_common(pkg: Package, topdown: Image.Image | None = None) -> None:
    """map.json, the top-down picture and the terrain mesh, in every package."""
    from ..mesh import write_glb

    pkg.add("map.json", pkg.doc.to_json())
    if topdown is not None:
        pkg.add_image("topdown.png", topdown)
    write_glb(pkg.built, pkg.root / "terrain.glb")
    pkg.files.append(pkg.root / "terrain.glb")
    pkg.water_height = water_height(pkg.built)


def write_nav(pkg: Package, size: tuple[int, int] | None = None) -> dict[str, Any]:
    """nav.png (the navigation overlay, see nav.py) and the agent settings the engine bakes with."""
    from .. import nav

    pkg.add_image("nav.png", nav.nav_image(pkg.built, size, NAV_AGENT_RADIUS, NAV_MAX_SLOPE))
    return {"overlay": "nav.png", "agent_radius_m": NAV_AGENT_RADIUS, "max_slope_deg": NAV_MAX_SLOPE,
            **nav.stats(pkg.built, nav.walkable(pkg.built, NAV_AGENT_RADIUS, NAV_MAX_SLOPE))}


def color_rgb01(c: str) -> tuple[float, float, float]:
    r, g, b = hex_rgb(c) / 255.0
    return float(r), float(g), float(b)


def summary(pkg: Package) -> dict[str, Any]:
    W, H = pkg.doc.size
    return {"name": pkg.name, "size_m": [W, H], "max_height_m": round(float(pkg.built.height_m.max()), 3),
            "water_height_m": None if pkg.water_height is None else round(pkg.water_height, 3),
            "objects": len(pkg.doc.objects), "scatter": len(pkg.built.instances),
            "assets": sorted(set(pkg.asset_files.values())),
            "teams": [{"id": t.id, "name": t.name, "color": t.color} for t in pkg.doc.teams],
            "materials": [{"id": m.id, "name": m.name or m.id} for m in pkg.doc.materials]}


def dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1)


__all__ = ["Package", "Placement", "collect_placements", "color_rgb01", "dump", "height16", "heights_at",
           "new_package", "png16", "rgb_hex", "safe_name", "summary", "water_height", "weights_at",
           "write_common", "write_nav", "write_textures", "NAV_AGENT_RADIUS", "NAV_MAX_SLOPE"]
