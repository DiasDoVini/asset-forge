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

from .. import body, outline
from ..build import Built
from ..earth_cut import CUT
from ..geometry import resample
from ..kinds import kind
from ..materials import hex_rgb, rgb_hex
from ..volumes import Volume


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
    lods: list[str] = field(default_factory=list)   # lighter copies of the mesh, finest first (see write_lods)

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


def write_textures(pkg: Package, normal: str = "opengl", size: int = 2048) -> dict[str, dict[str, Any]]:
    """textures/<material>_albedo.png and _normal.png for each material, up to `size` px (AI/picked textures keep
    their resolution up to it, procedural ones are made at 1024; a 2d.material normal map next to the texture is
    reused), and of the cut through the ground (`earth_cut.CUT`) when the walls of the map show it.
    Returns {material: {albedo, normal, ...}}."""
    from ..surface import material_maps

    out = {}
    cut_walls = any(p.material == CUT for v in pkg.built.volume_meshes() for p in v.parts)
    for m in [*pkg.doc.materials, *([pkg.doc.material(CUT)] if cut_walls else [])]:
        mm = material_maps(m, pkg.built.resolver.file, max_side=size, seed=pkg.doc.seed, directx=normal == "directx")
        a = f"textures/{safe_name(m.id)}_albedo.png"
        pkg.add_image(a, mm.albedo)
        n = f"textures/{safe_name(m.id)}_normal.png"
        pkg.add_image(n, mm.normal)
        out[m.id] = {"albedo": a, "normal": n, "tiling": m.tiling, "name": m.name or m.id,
                     "roughness": m.roughness, "size": mm.albedo.width}
    return out


def sea_level(b: Built) -> float | None:
    """Height of the sea (meters), or None without one."""
    if b.doc.terrain.water_level is None or float(b.water.max()) < 0.5:
        return None
    return b.doc.terrain.water_level * b.doc.terrain.height_scale


def water_height(b: Built) -> float | None:
    """Height of the plane the engine makes for the sea, or None without one. Rivers and lakes have surfaces of their own
    (water.glb), and so does the sea of a map with an outline or a body, which ends where the map does."""
    return None if outline.shaped(b.doc) else sea_level(b)


def volumes_for(b: Built, n: int, grow: int = 0) -> list[Volume]:
    """`Built.volume_meshes` for an engine whose terrain has n×n samples and the holes of `holes_at(b, n - 1)`: the walls
    of the map meet that terrain, and a strip of ground (material `body.GROUND`) closes the steps along the outline.
    `grow`: see `body.rim`."""
    if not outline.shaped(b.doc):
        return b.volume_meshes()
    return [*(v for v in b.volume_meshes() if v.id != body.BODY_ID), *body.engine_meshes(b, n, n, grow)]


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
        props = {kk: v for kk, v in o.props.items() if isinstance(v, (str, int, float, bool))}
        if o.target:  # flat values: engines keep only simple metadata. Map meters, like x and y in map.json
            props |= {"target_x": o.target[0], "target_y": o.target[1], "target_height":
                      round(b.target_height(*o.target, o.props.get("target_on")), 3)}
        out.append(Placement(o.id, o.name or k.title, o.kind, o.layer, o.x, o.y, b.height_at(o.x, o.y, o.on) + o.z,
                             o.rotation, o.scale, o.team, team_color(o.team, b.doc.look.colors.get(o.kind, k.color)),
                             rel, ak, shape=k.shape, width=r * 2, height=k.height, light=k.category == "light",
                             blocks=k.blocks, props=props))
    if include_scatter:
        for i, it in enumerate(b.instances):
            k = kind(it.kind)
            rel, ak = _copy_asset(pkg, it.asset) if it.asset else (None, None)
            out.append(Placement(f"{it.rule}-{i}", k.title, it.kind, "scatter", it.x, it.y,
                                 b.height_at(it.x, it.y, it.on),
                                 it.rotation, it.scale, None, b.doc.look.colors.get(it.kind, k.color), rel, ak,
                                 shape=k.shape, width=k.radius * 2, height=k.height, light=k.category == "light",
                                 blocks=k.blocks))
    pkg.placements = out
    return out


def write_lods(pkg: Package) -> None:
    """assets/<model>_lod1.glb, _lod2.glb for the engines that do not make their own, listed on each placement."""
    from concurrent.futures import ThreadPoolExecutor

    from ..lods import ensure

    res = pkg.built.resolver
    if res is None or res.projects_dir is None:
        return
    refs = {rel: ref for ref, rel in pkg.asset_files.items() if rel.endswith(".glb")}  # one per file
    with ThreadPoolExecutor(3) as ex:
        made = dict(zip(refs, ex.map(lambda ref: ensure(res.resolve(ref), res.projects_dir), refs.values())))
    names = {}
    for rel, files in made.items():
        names[rel] = [f"{rel[:-4]}_lod{i}.glb" for i, _ in enumerate(files, 1)]
        for name, src in zip(names[rel], files):
            pkg.add(name, src=src)
    for p in pkg.placements:
        p.lods = list(names.get(p.asset or "", []))


def write_common(pkg: Package, topdown: Image.Image | None = None, suffix: str = "") -> None:
    """map.json, the top-down picture, the terrain mesh and, when the map has any, the islands, bridges and tunnels
    (volumes.glb), in every package. `suffix` ends the names of the mesh nodes."""
    from ..mesh import write_glb, write_volumes_glb, write_water_glb

    pkg.add("map.json", pkg.doc.to_json())
    if topdown is not None:
        pkg.add_image("topdown.png", topdown)
    write_glb(pkg.built, pkg.root / "terrain.glb", suffix=suffix)
    pkg.files.append(pkg.root / "terrain.glb")
    if (vols := write_volumes_glb(pkg.built, pkg.root / "volumes.glb", suffix=suffix)) is not None:
        pkg.files.append(vols)
    if (water := write_water_glb(pkg.built, pkg.root / "water.glb")) is not None:
        pkg.files.append(water)
    pkg.water_height = water_height(pkg.built)


def holes_at(b: Built, n: int, edge: bool = True) -> np.ndarray | None:
    """The terrain cells left out at the tunnel mouths and outside the outline of the map, on a grid of n×n cells (row 0 =
    map top): a cell is out when it touches one of them. None when there are none.
    `edge` = False leaves the outline out."""
    h, beyond = b.grid.holes, body.cells_outside(b.doc, n, n) if edge else None
    if h is None or not h.any():
        return beyond
    # exact shares: an edge that falls on a cell border does not reach into the next cell
    r0, c0 = (np.floor(np.arange(n) * k / n + 1e-6).astype(int) for k in h.shape)
    r1, c1 = (np.clip(np.ceil((np.arange(n) + 1) * k / n - 1e-6).astype(int) - 1, 0, k - 1) for k in h.shape)
    out = np.zeros((n, n), bool)
    for r in (r0, r1):
        for c in (c0, c1):
            out |= h[r][:, c]
    return out if beyond is None else out | beyond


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
            "rivers": len(pkg.built.grid.water.rivers), "waterfalls": len(pkg.built.grid.water.falls),
            "lakes": len(pkg.built.grid.water.lakes), "islands": len(pkg.built.volumes.islands), "bridges": len(pkg.built.volumes.bridges),
            "tunnels": len(pkg.built.volumes.tunnels),
            "shape": outline.stats(pkg.doc) if outline.shaped(pkg.doc) else None,
            "zones": [z.model_dump() for z in pkg.doc.zones],
            "objects": len(pkg.doc.objects), "scatter": len(pkg.built.instances),
            "assets": sorted(set(pkg.asset_files.values())),
            "teams": [{"id": t.id, "name": t.name, "color": t.color} for t in pkg.doc.teams],
            "materials": [{"id": m.id, "name": m.name or m.id} for m in pkg.doc.materials]}


def dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1)


__all__ = ["Package", "Placement", "collect_placements", "color_rgb01", "dump", "height16", "heights_at", "holes_at",
           "new_package", "png16", "rgb_hex", "safe_name", "sea_level", "summary", "volumes_for", "water_height", "weights_at",
           "write_common", "write_lods", "write_nav", "write_textures", "NAV_AGENT_RADIUS", "NAV_MAX_SLOPE"]
