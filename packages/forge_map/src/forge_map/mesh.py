"""Terrain mesh (glTF binary): a height grid with UVs and the baked albedo (materials, no lighting) as its texture.

glTF frame (Y up, right-handed): X = map x, Y = height, Z = map y, in meters, origin at the map's top-left corner.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from . import outline
from .build import Built
from .geometry import resample
from .materials import hex_rgb


def mesh_grid(b: Built, max_side: int = 257) -> tuple[int, int]:
    """(rows, columns) of samples of the terrain mesh."""
    if b.grid.holes is not None:                # a coarser mesh would lose the narrow ways down to the tunnels
        max_side = max(max_side, 1025)
    rows, cols = b.grid.shape
    k = max(1, int(np.ceil((max(rows, cols) - 1) / (max_side - 1))))
    return (rows - 1) // k + 1, (cols - 1) // k + 1


def terrain_arrays(b: Built, max_side: int = 257) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(vertices N×3, faces M×3, uv N×2) of the height grid, decimated to at most max_side samples per side, cut along
    the outline of the map."""
    rows, cols = b.grid.shape
    k = max(1, int(np.ceil((max(rows, cols) - 1) / (max_side - 1))))
    r2, c2 = (rows - 1) // k + 1, (cols - 1) // k + 1
    hm = resample(b.height_m, r2, c2)
    W, H = b.doc.size
    xs = np.linspace(0, W, c2, dtype=np.float32)
    zs = np.linspace(0, H, r2, dtype=np.float32)
    X, Z = np.meshgrid(xs, zs)
    verts = np.stack([X.ravel(), hm.ravel(), Z.ravel()], 1)
    uv = np.stack([X.ravel() / W, 1 - Z.ravel() / H], 1).astype(np.float32)
    idx = np.arange(r2 * c2).reshape(r2, c2)
    a, bb, c, d = idx[:-1, :-1], idx[:-1, 1:], idx[1:, :-1], idx[1:, 1:]
    keep = np.ones((r2 - 1, c2 - 1), bool)
    if b.grid.holes is not None:                # the mouths of the tunnels stay open
        for r, c_ in zip(*np.nonzero(b.grid.holes)):
            keep[min(r // k, r2 - 2), min(c_ // k, c2 - 2)] = False
    # counter-clockwise seen from +Y (up)
    faces = np.concatenate([np.stack([a, c, bb], -1)[keep], np.stack([bb, c, d], -1)[keep]])
    if b.grid.outside is not None:
        cut = outline.cut(faces, outline.distance(b.doc, r2, c2))
        faces, verts, uv = outline.compact(cut.faces, cut.extend(verts), cut.extend(uv))
    return verts, faces, uv


def albedo(b: Built, size: int = 2048) -> Image.Image:
    from .render import terrain_image

    W, H = b.doc.size
    s = size / max(W, H)
    arr = terrain_image(b, max(8, round(W * s)), max(8, round(H * s)), lighting=False)
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def write_glb(b: Built, path: Path, texture: Image.Image | None = None, max_side: int = 257, suffix: str = "") -> Path:
    import trimesh
    from trimesh.visual.material import PBRMaterial

    if b.grid.holes is not None:                # a coarser mesh would lose the narrow ways down to the tunnels
        max_side = max(max_side, 1025)
    v, f, uv = terrain_arrays(b, max_side)
    tex = texture or albedo(b, 2048)
    mat = PBRMaterial(name="terrain", baseColorTexture=tex, metallicFactor=0.0, roughnessFactor=0.9)
    mesh = trimesh.Trimesh(vertices=v, faces=f, visual=trimesh.visual.TextureVisuals(uv=uv, material=mat),
                           process=False)
    scene = trimesh.Scene()
    scene.add_geometry(mesh, node_name="Terrain" + suffix, geom_name="Terrain" + suffix)
    path = Path(path)
    path.write_bytes(scene.export(file_type="glb"))
    return path


def write_water_glb(b: Built, path: Path, texture_size: int = 1024) -> Path | None:
    """Rivers, waterfalls and lakes as one glTF scene of see-through surfaces, a node per part. Texture coordinates
    run along the flow (v grows downstream). None when the map has none."""
    import trimesh
    from trimesh.visual.material import PBRMaterial

    from . import water
    from .surface import material_maps

    bodies = [w for w in b.water_bodies() if w.parts]
    if not bodies:
        return None
    looks = water.looks(b.doc)
    maps: dict[str, tuple] = {}
    mats: dict[tuple, PBRMaterial] = {}

    def material(mid: str, opacity: float) -> PBRMaterial:
        if mid not in maps:
            mm = material_maps(looks[mid], b.resolver.file, max_side=texture_size, seed=b.doc.seed)
            maps[mid] = mm.albedo, mm.normal
        key = mid, opacity
        if key not in mats:
            mats[key] = PBRMaterial(name=f"water_{mid.strip('_')}_{round(opacity * 100)}", baseColorTexture=maps[mid][0],
                                    normalTexture=maps[mid][1], baseColorFactor=[255, 255, 255, round(opacity * 255)],
                                    alphaMode="OPAQUE" if opacity >= 1 else "BLEND", doubleSided=True,
                                    metallicFactor=0.0, roughnessFactor=looks[mid].roughness)
        return mats[key]

    scene = trimesh.Scene()
    for w in bodies:
        for i, p in enumerate(w.parts):
            uv = np.stack([p.uv[:, 0], 1 - p.uv[:, 1]], 1)
            mesh = trimesh.Trimesh(vertices=p.vertices, faces=p.faces, vertex_normals=p.normals, process=False,
                                   visual=trimesh.visual.TextureVisuals(uv=uv, material=material(p.material, w.opacity)))
            name = f"{w.id}_{p.role}{i}"
            scene.add_geometry(mesh, node_name=name, geom_name=name)
    path = Path(path)
    path.write_bytes(scene.export(file_type="glb", include_normals=True))
    return path


def write_volumes_glb(b: Built, path: Path, texture_size: int = 1024, suffix: str = "", max_side: int = 257) -> Path | None:
    """Islands, bridges, tunnels and the walls of the map as one glTF scene, a node per part, textures shared. `suffix` goes at the end of
    every node name (Godot makes a collision shape for "-col"). None when the map has none."""
    import trimesh
    from trimesh.visual.material import PBRMaterial

    from .surface import material_maps

    vols = b.volume_meshes(mesh_grid(b, max_side))
    if not vols:
        return None
    mats: dict[str, PBRMaterial] = {}

    def material(part) -> PBRMaterial:
        key = part.material or part.role
        if key not in mats:
            m = b.doc.material(part.material)
            if m is None:
                rgb = hex_rgb(part.color).astype(int)
                mats[key] = PBRMaterial(name=key, baseColorFactor=[*(int(v) for v in rgb), 255], metallicFactor=0.0,
                                        roughnessFactor=0.9)
            else:
                mm = material_maps(m, b.resolver.file, max_side=texture_size, seed=b.doc.seed)
                mats[key] = PBRMaterial(name=key, baseColorTexture=mm.albedo, normalTexture=mm.normal,
                                        metallicFactor=0.0, roughnessFactor=m.roughness)
        return mats[key]

    scene = trimesh.Scene()
    for v in vols:
        for i, p in enumerate(v.parts):
            # trimesh stores v from the bottom, glTF from the top
            uv = np.stack([p.uv[:, 0], 1 - p.uv[:, 1]], 1)
            mesh = trimesh.Trimesh(vertices=p.vertices, faces=p.faces, vertex_normals=p.normals,
                                   visual=trimesh.visual.TextureVisuals(uv=uv, material=material(p)), process=False)
            name = f"{v.id}_{p.role}{i}{suffix}"
            scene.add_geometry(mesh, node_name=name, geom_name=name)
    path = Path(path)
    path.write_bytes(scene.export(file_type="glb", include_normals=True))
    return path
