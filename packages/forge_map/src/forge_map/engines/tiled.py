"""Tiled JSON map (.tmj) for 2D games: the top-down render as an image layer, the tile layer of the document as one
auto-tiled tile layer per terrain (with a generated 16-tile corner tileset and a Wang set, so it stays editable with
Tiled's terrain brush), and object layers for objects, scatter, regions (polygons) and paths (polylines). Opens in
Tiled and loads in Godot/Unity 2D through their Tiled importers.

With a tile layer, the map's tiles are the document's cells (`tiles.cell` meters) and the tile layers are the
"dual grid" of the cells: one tile more per side, offset by half a tile up and left (see tiles.py)."""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from ..build import Built
from ..geometry import path_points
from ..kinds import kind
from ..outline import lines
from ..tiles import TILE_COUNT, TILESET_COLUMNS, char_grid, corner_indices, terrain_color, tileset_image, used_terrains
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
    shape = []
    if b.grid.outside is not None:              # the ground ends here, the picture is transparent past it
        shape = [obj("outline", "outline", 0, 0,
                     polygon=[{"x": round(float(x) * ppm, 2), "y": round(float(y) * ppm, 2)} for x, y in r])
                 for r in lines(doc)]
    paths = [obj(p.name or p.kind, p.kind, 0, 0, polyline=[{"x": round(x * ppm, 2), "y": round(y * ppm, 2)}
                                                          for x, y in path_points(p)],
                 properties=props(width=float(p.width), material=p.material, team=p.team)) for p in doc.paths
             if len(p.points) >= 2]
    width, height = max(1, round(W * ppm / tile_size)), max(1, round(H * ppm / tile_size))
    tile_layers: list[dict] = []
    tilesets: list[dict] = []
    terrains = used_terrains(doc.tiles)
    if doc.tiles is not None and terrains:
        layer = doc.tiles
        tile_size = max(1, round(layer.cell * ppm))
        chars = char_grid(layer)
        rows, cols = chars.shape
        width, height = cols + 1, rows + 1
        for k, t in enumerate(terrains):
            firstgid = 1 + k * TILE_COUNT
            m = doc.material(t.material)
            sheet = tileset_image(b.texture(m.id) if m else None, terrain_color(doc, t), tile_size)
            image = f"tilesets/terrain_{k}.png"
            pkg.add_image(image, sheet)
            label = t.name or (m.name if m and m.name else None) or t.material or t.id
            idx = corner_indices(chars == t.id)
            data = [int(firstgid + i) if i else 0 for i in idx.reshape(-1)]
            tile_layers.append({"name": f"tiles: {label}", "type": "tilelayer", "width": width, "height": height,
                                "data": data, "opacity": 1, "visible": True, "x": 0, "y": 0,
                                "offsetx": -tile_size / 2, "offsety": -tile_size / 2,
                                "properties": props(terrain=t.id, material=t.material)})
            # wangid order: top, top-right, right, bottom-right, bottom, bottom-left, left, top-left (corners only)
            wangtiles = [{"tileid": i, "wangid": [0, int(bool(i & 2)), 0, int(bool(i & 4)), 0, int(bool(i & 8)), 0,
                                                  int(bool(i & 1))]} for i in range(1, TILE_COUNT)]
            color = "#{:02x}{:02x}{:02x}".format(*(int(c) for c in terrain_color(doc, t)[:3]))
            tilesets.append({"firstgid": firstgid, "name": label, "image": image, "imagewidth": tile_size * 4,
                             "imageheight": tile_size * 4, "tilewidth": tile_size, "tileheight": tile_size,
                             "tilecount": TILE_COUNT, "columns": TILESET_COLUMNS, "margin": 0, "spacing": 0,
                             "wangsets": [{"name": label, "type": "corner", "tile": 15,
                                           "colors": [{"name": label, "color": color, "tile": 15, "probability": 1}],
                                           "wangtiles": wangtiles}]})
    layers = [
        {"name": "terrain", "type": "imagelayer", "image": "topdown.png", "opacity": 1, "visible": True,
         "x": 0, "y": 0},
        *tile_layers,
        *([{"name": "outline", "type": "objectgroup", "objects": shape, "opacity": 1, "visible": True, "x": 0, "y": 0}]
          if shape else []),
        {"name": "regions", "type": "objectgroup", "objects": regions, "opacity": 1, "visible": True,
         "x": 0, "y": 0},
        {"name": "paths", "type": "objectgroup", "objects": paths, "opacity": 1, "visible": True, "x": 0, "y": 0},
        {"name": "scatter", "type": "objectgroup", "objects": scatter, "opacity": 1, "visible": True,
         "x": 0, "y": 0},
        {"name": "objects", "type": "objectgroup", "objects": objects, "opacity": 1, "visible": True,
         "x": 0, "y": 0},
    ]
    layers = [{"id": i, **la} for i, la in enumerate(layers, 1)]
    tmj = {"type": "map", "version": "1.10", "tiledversion": "1.11.0", "orientation": "orthogonal",
           "renderorder": "right-down", "infinite": False, "tilewidth": tile_size, "tileheight": tile_size,
           "width": width, "height": height,
           "nextlayerid": len(layers) + 1, "nextobjectid": nid, "layers": layers, "tilesets": tilesets,
           "properties": props(meters_per_pixel=round(1 / ppm, 5), source="asset-forge-map")}
    pkg.add(f"{pkg.name}.tmj", dump(tmj))
    return pkg.files
