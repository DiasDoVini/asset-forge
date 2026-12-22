import json

import numpy as np
import pytest
from PIL import Image

from forge_map import doc as mdoc
from forge_map import tiles
from forge_map.build import build
from forge_map.engines import tiled
from forge_map.render import RenderOptions, render


def _doc(**extra) -> mdoc.MapDoc:
    base = {
        "name": "tiles_test", "size": [32, 32], "seed": 2,
        "terrain": {"resolution": 65, "generator": "flat"},
        "materials": [{"id": "grass", "preset": "grass"}, {"id": "sand", "preset": "sand"}],
    }
    base.update(extra)
    return mdoc.parse(base)


def _layer(grid: list[str], cell: float = 4.0) -> dict:
    return {"cell": cell, "grid": grid, "terrains": [
        {"id": "s", "name": "Sand", "material": "sand"},
        {"id": "w", "name": "Wet", "material": None, "color": "#204060"},
    ]}


# ---------------------------------------------------------------- document

def test_doc_without_tiles_still_parses():
    d = _doc()
    assert d.tiles is None
    again = mdoc.parse(json.loads(d.to_json()))
    assert again == d and again.tiles is None


def test_doc_round_trip_with_tiles():
    d = _doc(tiles=_layer(["ss..", "ss..", "....", "...w"]))
    again = mdoc.parse(json.loads(d.to_json()))
    assert again == d
    assert again.tiles.shape == (4, 4)
    assert again.tiles.terrain("s").material == "sand"
    assert again.tiles.layer == "regions"


def test_tile_terrain_id_must_be_one_char():
    with pytest.raises(Exception):
        _doc(tiles={"terrains": [{"id": "sand"}], "grid": []})
    with pytest.raises(Exception):
        _doc(tiles={"terrains": [{"id": "."}], "grid": []})


def test_unknown_fields_are_ignored():
    d = _doc(tiles={**_layer(["s"]), "future_field": 1})
    assert d.tiles.grid == ["s"]


# ---------------------------------------------------------------- auto-tiling

def test_corner_indices_single_cell():
    cells = np.array([[0, 0, 0], [0, 1, 0], [0, 0, 0]], bool)
    idx = tiles.corner_indices(cells)
    assert idx.shape == (4, 4)
    # the four display tiles around the cell each have one corner on it
    assert idx[1, 1] == tiles.SE
    assert idx[1, 2] == tiles.SW
    assert idx[2, 1] == tiles.NE
    assert idx[2, 2] == tiles.NW
    assert (idx > 0).sum() == 4


def test_corner_indices_block_and_border():
    cells = np.array([[1, 1, 0],
                      [1, 1, 0],
                      [0, 0, 0]], bool)
    idx = tiles.corner_indices(cells)
    full = tiles.NW | tiles.NE | tiles.SE | tiles.SW
    assert idx[1, 1] == full                         # between the four painted cells
    assert idx[0, 0] == full                         # border tiles repeat the border cells
    assert idx[1, 2] == tiles.NW | tiles.SW          # right edge of the block
    assert idx[2, 1] == tiles.NW | tiles.NE          # bottom edge
    assert idx[2, 2] == tiles.NW                     # outer corner
    assert idx[3, 3] == 0


def test_corner_indices_concave_corner():
    cells = np.array([[1, 1], [1, 0]], bool)
    idx = tiles.corner_indices(cells)
    assert idx[1, 1] == tiles.NW | tiles.NE | tiles.SW


def test_indices_per_terrain():
    d = _doc(tiles=_layer(["s.", ".w"]))
    ix = tiles.indices(d.tiles)
    assert set(ix) == {"s", "w"}
    assert ix["s"][1, 1] == tiles.NW and ix["w"][1, 1] == tiles.SE


def test_tile_masks_join_and_cover():
    px = 16
    full = tiles.tile_mask(15, px)
    assert full.min() > 0.99
    assert tiles.tile_mask(0, px).max() == 0
    # tiles sharing an edge agree along it: right column of "top half" (NW|NE) vs left column of the same tile
    top = tiles.tile_mask(tiles.NW | tiles.NE, px)
    assert np.allclose(top[:, 0], top[:, -1], atol=1e-6)
    assert top[0].mean() > 0.9 and top[-1].mean() < 0.1
    # a corner tile's edge matches the edge tile next to it
    corner = tiles.tile_mask(tiles.NW, px)
    edge = tiles.tile_mask(tiles.NW | tiles.SW, px)
    assert np.allclose(corner[0, :], tiles.tile_mask(tiles.SW, px)[-1, :], atol=1e-6)
    assert edge[:, 0].min() > 0.9


def test_coverage_on_points():
    layer = mdoc.TileLayer(cell=2.0, grid=["ss..", "ss..", "....", "...."],
                           terrains=[mdoc.TileTerrain(id="s", material="sand")])
    xs = np.array([0.5, 2.0, 3.0, 4.0, 5.0, 7.5, 9.0])
    ys = np.array([1.0])
    c = tiles.coverage(layer, "s", xs, ys)[0]
    assert c[0] > 0.99 and c[1] > 0.99 and c[2] > 0.99     # inside the block
    assert c[3] == pytest.approx(0.5, abs=0.01)             # on the block's right edge (x = 4 m)
    assert c[4] == 0 and c[5] == 0                          # outside
    assert c[6] == 0                                        # beyond the grid


# ---------------------------------------------------------------- build, splat, render

@pytest.fixture(scope="module")
def tiled_map():
    grid = ["........", ".ssss...", ".ssss...", ".ssss...", ".ssss...", "......ww", "......ww", "......ww"]
    d = _doc(tiles=_layer(grid))
    return d, build(d)


def test_splat_includes_tile_cells(tiled_map):
    d, b = tiled_map
    sand = [m.id for m in d.materials].index("sand")
    # center of the sand block: x, y = 4 cells * 4 m / 2 + 4 m = 12 m
    r, c = round(12 / b.grid.dy), round(12 / b.grid.dx)
    assert b.weights[sand, r, c] > 0.95
    assert b.dominant[r, c] == sand
    # far from the block, grass stays
    r2, c2 = round(28 / b.grid.dy), round(2 / b.grid.dx)
    assert b.weights[0, r2, c2] > 0.95
    assert np.allclose(b.weights.sum(0), 1, atol=1e-4)
    # the same doc without tiles has no sand
    plain = build(_doc())
    assert plain.weights[sand].max() < 1e-3


def test_paths_cover_tiles(tiled_map):
    d, _ = tiled_map
    d2 = d.model_copy(deep=True)
    d2.paths.append(mdoc.MapPath(kind="road", points=[(0, 12), (32, 12)], width=4, material="grass", flatten=False))
    b2 = build(d2)
    sand = [m.id for m in d2.materials].index("sand")
    r, c = round(12 / b2.grid.dy), round(12 / b2.grid.dx)
    assert b2.weights[sand, r, c] < 0.2


def test_render_with_tiles(tiled_map):
    d, b = tiled_map
    im = render(b, RenderOptions(size=256))
    assert im.size == (256, 256)
    a = np.asarray(im, np.float32)
    # the flat-color terrain (bottom right) is bluish
    patch = a[int(26 / 32 * 256), int(28 / 32 * 256)]
    assert patch[2] > patch[0]
    # empty and missing layers render too
    render(build(_doc(tiles={"terrains": [], "grid": []})), RenderOptions(size=64))
    render(build(_doc(tiles=_layer([]))), RenderOptions(size=64))


def test_tileset_image():
    im = tiles.tileset_image(None, np.array([200, 100, 50], np.float32), 8)
    assert im.size == (32, 32) and im.mode == "RGBA"
    a = np.asarray(im)
    assert a[:8, :8, 3].max() == 0                   # tile 0 is empty
    assert a[24:, 24:, 3].min() == 255                # tile 15 is full
    tex = Image.new("RGB", (64, 64), (10, 200, 10))
    assert np.asarray(tiles.tileset_image(tex, np.zeros(3), 8))[30, 30, 1] == 200


# ---------------------------------------------------------------- Tiled export

def test_tiled_export_tile_layer(tiled_map, tmp_path):
    d, b = tiled_map
    files = tiled.export(b, tmp_path, render(b, RenderOptions(size=128)))
    tmj = json.loads(next(f for f in files if f.suffix == ".tmj").read_text(encoding="utf-8"))
    layers = [la for la in tmj["layers"] if la["type"] == "tilelayer"]
    assert len(layers) == 2
    assert [la["type"] for la in tmj["layers"]][0] == "imagelayer"
    assert {la["name"] for la in tmj["layers"] if la["type"] == "objectgroup"} == {"regions", "paths", "scatter", "objects"}
    assert len({la["id"] for la in tmj["layers"]}) == len(tmj["layers"])
    rows, cols = d.tiles.shape
    assert (tmj["width"], tmj["height"]) == (cols + 1, rows + 1)
    assert tmj["tilewidth"] == round(d.tiles.cell * 16)
    gids = set()
    for la in layers:
        assert la["width"] == tmj["width"] and la["height"] == tmj["height"]
        assert len(la["data"]) == la["width"] * la["height"]
        gids |= {g for g in la["data"] if g}
    assert len(tmj["tilesets"]) == 2
    for ts in tmj["tilesets"]:
        assert ts["tilecount"] == 16 and ts["columns"] == 4
        assert (tmp_path / f"{d.name}_tiled" / ts["image"]).exists()
        assert ts["wangsets"][0]["type"] == "corner"
        with Image.open(tmp_path / f"{d.name}_tiled" / ts["image"]) as im:
            assert im.size == (ts["imagewidth"], ts["imageheight"])
    lo, hi = min(ts["firstgid"] for ts in tmj["tilesets"]), max(ts["firstgid"] + 15 for ts in tmj["tilesets"])
    assert all(lo <= g <= hi for g in gids)
    # the full interior tile of the sand block is used
    first = tmj["tilesets"][0]["firstgid"]
    assert first + 15 in layers[0]["data"]


def test_tiled_export_without_tiles(tmp_path):
    d = _doc()
    b = build(d)
    files = tiled.export(b, tmp_path, render(b, RenderOptions(size=64)))
    tmj = json.loads(next(f for f in files if f.suffix == ".tmj").read_text(encoding="utf-8"))
    assert tmj["tilesets"] == []
    assert not any(la["type"] == "tilelayer" for la in tmj["layers"])
    assert [la["id"] for la in tmj["layers"]] == [1, 2, 3, 4, 5]
