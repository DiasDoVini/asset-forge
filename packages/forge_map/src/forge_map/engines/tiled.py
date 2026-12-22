"""Tiled JSON map (.tmj) for 2D games: the top-down render as an image layer and object layers for objects, scatter,
regions (polygons) and paths (polylines). Opens in Tiled and loads in Godot/Unity 2D through their Tiled importers."""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from ..build import Built
from ..geometry import path_points
from ..kinds import kind
from .common import dump, new_package


def export(b: Built, out_dir: Path, topdown: Image.Image, pixels_per_meter: float = 16.0,
           tile_size: int = 32) -> list[Path]:
    pkg = new_package(b, out_dir, "tiled")
    doc = b.doc
    W, H = doc.size
    ppm = pixels_per_meter
    img = topdown.resize((round(W * ppm), round(H * ppm)), Image.LANCZOS)
    pkg.add_image("topdown.png", img)
    pkg.add("map.json", doc.to_json())
    nid = 1

    def obj(name: str, type_: str, x: float, y: float, **extra) -> dict:
        nonlocal nid
        o = {"id": nid, "name": name, "type": type_, "x": round(x * ppm, 2), "y": round(y * ppm, 2), "width": 0,
             "height": 0, "rotation": 0, "visible": True, **extra}
        nid += 1
        return o

    def props(**kv) -> list[dict]:
        out = []
        for k, v in kv.items():
            if v is None:
                continue
            t = "bool" if isinstance(v, bool) else "float" if isinstance(v, float) else "int" if isinstance(v, int) else "string"
            out.append({"name": k, "type": t, "value": v})
        return out

    objects = []
    for o in doc.objects:
        r = (o.radius or kind(o.kind).radius) * o.scale
        objects.append(obj(o.name or o.kind, o.kind, o.x - r, o.y - r, width=round(2 * r * ppm, 2),
                           height=round(2 * r * ppm, 2), ellipse=True, rotation=round(o.rotation, 2),
                           properties=props(team=o.team, asset=o.asset, layer=o.layer, z=o.z, scale=o.scale)))
    scatter = [obj(it.kind, it.kind, it.x, it.y, point=True, rotation=round(it.rotation, 2),
                   properties=props(asset=it.asset, scale=round(it.scale, 3), rule=it.rule)) for it in b.instances]
    regions = [obj(r.name or r.kind, r.kind, 0, 0, polygon=[{"x": round(x * ppm, 2), "y": round(y * ppm, 2)}
                                                           for x, y in r.polygon],
                   properties=props(team=r.team, material=r.material)) for r in doc.regions if len(r.polygon) >= 3]
    paths = [obj(p.name or p.kind, p.kind, 0, 0, polyline=[{"x": round(x * ppm, 2), "y": round(y * ppm, 2)}
                                                          for x, y in path_points(p)],
                 properties=props(width=float(p.width), material=p.material, team=p.team)) for p in doc.paths
             if len(p.points) >= 2]
    layers = [
        {"id": 1, "name": "terrain", "type": "imagelayer", "image": "topdown.png", "opacity": 1, "visible": True,
         "x": 0, "y": 0},
        {"id": 2, "name": "regions", "type": "objectgroup", "objects": regions, "opacity": 1, "visible": True,
         "x": 0, "y": 0},
        {"id": 3, "name": "paths", "type": "objectgroup", "objects": paths, "opacity": 1, "visible": True, "x": 0, "y": 0},
        {"id": 4, "name": "scatter", "type": "objectgroup", "objects": scatter, "opacity": 1, "visible": True,
         "x": 0, "y": 0},
        {"id": 5, "name": "objects", "type": "objectgroup", "objects": objects, "opacity": 1, "visible": True,
         "x": 0, "y": 0},
    ]
    tmj = {"type": "map", "version": "1.10", "tiledversion": "1.11.0", "orientation": "orthogonal",
           "renderorder": "right-down", "infinite": False, "tilewidth": tile_size, "tileheight": tile_size,
           "width": max(1, round(W * ppm / tile_size)), "height": max(1, round(H * ppm / tile_size)),
           "nextlayerid": 6, "nextobjectid": nid, "layers": layers, "tilesets": [],
           "properties": props(meters_per_pixel=round(1 / ppm, 5), source="asset-forge-map")}
    pkg.add(f"{pkg.name}.tmj", dump(tmj))
    return pkg.files
