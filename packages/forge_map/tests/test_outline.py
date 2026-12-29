"""Maps of any shape: outline, body, cut meshes, water at the edge, layouts that fit, and drawings read from files."""
from __future__ import annotations

import time

import numpy as np
import pytest

from forge_map import body, mesh, nav, outline
from forge_map.build import build
from forge_map.doc import MapDoc, MapObject, MapPath, Material, ScatterItem, ScatterRule, parse
from forge_map.outline import Body, Outline, Ring
from forge_map.render import RenderOptions, render
from forge_map.validate import validate


def flat(shape: Outline | None, size=(100, 100), kind: str | None = "block", res: int = 129, **body_kw) -> MapDoc:
    d = MapDoc(size=size, outline=shape, body=Body(kind=kind, **body_kw) if kind else None,
               materials=[Material(id="grass", preset="grass"), Material(id="rock", preset="rock")])
    d.terrain.generator, d.terrain.relief, d.terrain.base = "flat", 0.0, 0.5
    d.terrain.height_scale, d.terrain.resolution = 10, res
    return d


def mesh_area(v: np.ndarray, f: np.ndarray) -> float:
    return float(np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1).sum() / 2)


SQUARE_RING = Ring(points=[(0, 0), (1, 0), (1, 1), (0, 1)])
SHAPES = {
    "circle": (Outline(shape="circle"), np.pi / 4),
    "triangle": (Outline(shape="triangle"), 0.5),
    "hexagon": (Outline(shape="polygon", sides=6), 0.75),
    "ring": (Outline(shape="ring", hole=0.5), np.pi / 4 * 0.75),
    "hole": (Outline(shape="custom", rings=[SQUARE_RING, Ring(points=[(.25, .25), (.75, .25), (.75, .75), (.25, .75)])]), 0.75),
}


@pytest.mark.parametrize("name", SHAPES)
def test_ground_is_cut_exactly_along_the_shape(name):
    shape, share = SHAPES[name]
    b = build(flat(shape), with_scatter=False)
    v, f, uv = mesh.terrain_arrays(b)
    assert mesh_area(v, f) == pytest.approx(share * 1e4, rel=0.005)
    assert outline.area(b.doc) == pytest.approx(share * 1e4, rel=0.01)
    assert outline.edge_distance(b.doc, v[:, 0], v[:, 2]).min() > -0.3
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    assert (n[:, 1] >= -1e-6).all()                    # still faces up
    assert uv.min() >= -1e-6 and uv.max() <= 1 + 1e-6


@pytest.mark.parametrize("kind", ["plate", "block", "floating"])
@pytest.mark.parametrize("name", ["circle", "hole", None])
def test_ground_and_body_close_a_solid(name, kind):
    b = build(flat(SHAPES[name][0] if name else None, kind=kind, thickness=20), with_scatter=False)
    grid = mesh.mesh_grid(b)
    v, f, _ = mesh.terrain_arrays(b)
    parts = [(v, f), *((p.vertices, p.faces) for p in b.volume_meshes(grid)[-1].parts)]
    # the volume by the divergence theorem is right only when nothing gapes and every side faces out
    volume = sum(float((np.cross(v[f[:, 0]], v[f[:, 1]]) * v[f[:, 2]]).sum()) / 6 for v, f in ((v.astype(np.float64), f) for v, f in parts))
    share = SHAPES[name][1] if name else 1
    if kind == "floating":
        assert 0.2 * share * 2e5 < volume < share * 2e5
    else:
        assert 0.97 * share * 2e5 < volume < 1.001 * share * 2e5            # the walls are dented in a little
    sides = sum(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]).sum(0) for v, f in ((v.astype(np.float64), f) for v, f in parts))
    assert np.abs(sides / 2).max() < 0.5                                    # m2: a closed surface adds up to nothing


def test_cube_and_cylinder_walls():
    cube = build(flat(None, (40, 40), thickness=40), with_scatter=False).volume_meshes()[-1]
    wall = cube.parts[0]
    assert np.ptp(wall.vertices[:, 1]) == pytest.approx(40)
    assert np.abs(wall.normals[:, [0, 2]]).max(1).min() > 0.8                                        # sharp corners
    round_ = build(flat(Outline(shape="circle"), (40, 40), thickness=40), with_scatter=False).volume_meshes()[-1].parts[0]
    away = round_.vertices[:, [0, 2]] - 20
    assert ((away / np.linalg.norm(away, axis=1, keepdims=True)) * round_.normals[:, [0, 2]]).sum(1).min() > 0.8


def test_old_documents_stay_the_same():
    d = parse({"format": "asset-forge-map/1", "name": "old", "size": [60, 60]})
    assert d.outline is None and d.body is None and not outline.shaped(d)
    b = build(d)
    assert b.volume_meshes() == [] and b.grid.outside is None
    assert render(b, RenderOptions(size=128)).mode == "RGB"
    assert "outline" not in {c.id for c in validate(b).checks}


def test_everything_stays_on_the_ground():
    d = flat(Outline(shape="triangle"), (120, 100))
    d.scatter = [ScatterRule(id="trees", items=[ScatterItem(kind="tree")], density=6, min_distance=2)]
    d.objects = [MapObject(id="in", kind="crate", x=60, y=80), MapObject(id="out", kind="crate", name="Lost", x=5, y=5)]
    b = build(d)
    assert len(b.instances) > 50
    assert outline.edge_distance(d, [i.x for i in b.instances], [i.y for i in b.instances]).min() > 0
    walk = nav.walkable(b)
    assert not walk[b.grid.edge < 0].any()
    assert nav.stats(b)["walkable_ratio"] == pytest.approx(walk.sum() / (b.grid.edge >= 0).sum(), abs=1e-3)
    im = np.asarray(render(b, RenderOptions(size=240)))
    assert im.shape[2] == 4 and im[5, 5, 3] == 0 and im[150, 120, 3] == 255
    assert np.asarray(nav.nav_image(b))[2, 2, 3] == 0
    rep = validate(b)
    bad = next(c for c in rep.checks if c.id == "outline")
    assert not bad.ok and "Lost" in bad.message and not rep.ok


def test_rivers_end_at_the_edge_and_fall():
    d = flat(Outline(shape="circle"), thickness=15)
    d.paths = [MapPath(id="r", kind="river", points=[(0, 50), (50, 50), (100, 50)], width=8)]
    b = build(d, with_scatter=False)
    river = next(w for w in b.water_bodies() if w.id == "r")
    water = [p for p in river.parts if p.role == "water"]
    assert min(outline.edge_distance(d, p.vertices[:, 0], p.vertices[:, 2]).min() for p in water) > -0.2
    falls = [p for p in river.parts if p.role == "fall"]
    assert falls and min(p.vertices[:, 1].min() for p in falls) < -9
    # the fall leans out of the map, not into it
    assert all(outline.edge_distance(d, p.vertices[:, 0], p.vertices[:, 2]).min() < -0.3 for p in falls)
    d.body.spill = False
    assert not any(p.role == "fall" for w in build(d, with_scatter=False).water_bodies() for p in w.parts)


def test_sea_is_cut_or_goes_on():
    d = flat(Outline(shape="circle"))
    d.terrain.water_level = 0.8                        # 3 m over the ground
    sea = build(d, with_scatter=False).water_bodies()[0]
    assert sea.kind == "sea" and len(sea.parts) == 2
    assert mesh_area(sea.parts[0].vertices, sea.parts[0].faces) == pytest.approx(np.pi * 2500, rel=0.01)
    assert mesh_area(sea.parts[1].vertices, sea.parts[1].faces) == pytest.approx(np.pi * 100 * 3, rel=0.02)
    d.body.around = "water"
    assert build(d, with_scatter=False).water_bodies()[0].parts[0].vertices[:, 0].max() > 150


def test_square_terrains_leave_out_the_rest():
    d = flat(Outline(shape="circle"))
    hm = np.full((101, 101), 5.0, np.float32)
    out = body.cells_outside(d, 100, 100)
    v, f, _ = body.rim(d, hm)
    assert (~out).sum() + mesh_area(v, f) == pytest.approx(np.pi * 2500, rel=0.003)
    assert body.cells_outside(flat(None), 100, 100) is None and body.rim(flat(None), hm) is None


def coast(n: int, seed: int = 3) -> list[tuple[float, float]]:
    """A country-like coast with many points."""
    rng = np.random.default_rng(seed)
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    r = 0.34 + sum(rng.uniform(-1, 1) * 0.1 / k * np.cos(k * a + rng.uniform(0, 6)) for k in range(2, 60))
    return [(float(0.5 + q * np.cos(t)), float(0.5 + q * np.sin(t))) for q, t in zip(r, a)]


def test_ten_thousand_points_are_quick():
    d = flat(Outline(shape="custom", rings=[Ring(points=coast(10_000))]), (1000, 1000), res=1025)
    t = time.perf_counter()
    outline.distance(d, 1025, 1025)
    assert time.perf_counter() - t < 6
    t = time.perf_counter()
    d.terrain.base = 0.4                               # another edit does not compute the shape again
    outline.distance(d, 1025, 1025)
    assert time.perf_counter() - t < 0.1


def test_simplify_keeps_the_shape():
    ring = np.asarray(coast(4000))
    few = outline.simplify(ring, 0.002)
    assert len(few) < 400
    assert outline.ring_area(few) == pytest.approx(outline.ring_area(ring), rel=0.02)


# ---------------------------------------------------------------- layouts on shapes

@pytest.mark.parametrize("template", ["moba", "dungeon", "vr_arena", "town", "island", "river_valley"])
@pytest.mark.parametrize("shape", ["circle", "triangle", "country", "wide"])
def test_layouts_fit_the_shape(template, shape):
    from forge_map.templates import TEMPLATES, TemplateParams, generate

    o = {"circle": Outline(shape="circle"), "triangle": Outline(shape="triangle"), "wide": None,
         "country": Outline(shape="custom", rings=[Ring(points=coast(300))])}[shape]
    size = TEMPLATES[template].default_size * 1.7
    d = generate(template, TemplateParams(size=size, length=size * 0.6 if shape == "wide" else None, outline=o, body=Body()))
    assert d.size == (size, size * 0.6 if shape == "wide" else size)
    assert not outline.left_out(d)
    rep = validate(build(d, with_scatter=False))
    assert next(c for c in rep.checks if c.id == "bounds").ok
    assert rep.ok, [c.message for c in rep.checks if not c.ok and c.level == "error"]


def test_a_layout_that_cannot_fit_says_what_would():
    from forge_map.fit import DoesNotFit
    from forge_map.templates import TemplateParams, generate

    with pytest.raises(DoesNotFit) as e:
        generate("moba", TemplateParams(size=160, outline=Outline(shape="ring", hole=0.7)))
    assert "160" not in str(e.value) and "m" in str(e.value)


def test_symmetric_hills_follow_the_layout():
    from forge_map.templates import TemplateParams, generate

    d = generate("moba", TemplateParams(size=300, outline=Outline(shape="triangle")))
    x, y, w, h = d.terrain.canvas
    b = build(d, with_scatter=False)
    for u, v in ((0.3, 0.4), (0.2, 0.55), (0.6, 0.7)):
        assert b.height_at(x + u * w, y + v * h) == pytest.approx(b.height_at(x + (1 - u) * w, y + (1 - v) * h), abs=0.4)


def test_changing_shape_and_size_of_a_map():
    from forge_map.fit import reshape
    from forge_map.templates import TemplateParams, generate

    d = generate("moba", TemplateParams(size=120))
    before = build(d, with_scatter=False)
    round_ = reshape(d, Outline(shape="circle"), Body(kind="block", material="bricks"))
    assert round_.material(round_.body.material).preset == "bricks"
    assert "objects" in outline.left_out(round_)       # the bases stand in the corners
    big = reshape(round_, size=(200, 200))
    assert not outline.left_out(big) and big.objects[0].x == pytest.approx(d.objects[0].x + 40)
    after = build(big, with_scatter=False)
    assert after.height_at(100, 100) == pytest.approx(before.height_at(60, 60), abs=0.3)      # the hills came along
    wide = reshape(d, size=(240, 120), keep="stretch")
    assert wide.objects[0].x == pytest.approx(d.objects[0].x * 2, abs=0.01)
    assert reshape(d) == d
    sea = reshape(d, body=Body(around="water"))
    assert sea.terrain.water_level is not None


# ---------------------------------------------------------------- drawings

def test_silhouette_of_a_picture():
    from PIL import Image, ImageDraw

    from forge_map.trace import from_image

    im = Image.new("RGBA", (400, 300), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    dr.rectangle((40, 60, 239, 259), fill=(200, 40, 40, 255))
    dr.rectangle((100, 120, 159, 179), fill=(0, 0, 0, 0))
    dr.rectangle((300, 60, 359, 119), fill=(200, 40, 40, 255))
    t = from_image(im)
    assert (t.mode, t.pieces, t.holes) == ("alpha", 2, 0) and t.ratio == pytest.approx(320 / 200, rel=0.02)
    assert t.points < 60
    d = flat(t.outline, (320, 200))
    assert outline.area(d) == pytest.approx(200 * 200 + 60 * 60, rel=0.02)
    assert from_image(im, holes=True).holes == 1
    assert from_image(im, min_piece=0.2).pieces == 1
    white = Image.new("RGB", (400, 300), "white")      # a country drawn as a line on paper
    ImageDraw.Draw(white).ellipse((50, 50, 350, 250), outline="black", width=4)
    t = from_image(white)
    assert (t.mode, t.pieces, t.holes) == ("background", 1, 0) and t.ratio == pytest.approx(1.5, rel=0.02)
    assert from_image(white, holes=True).holes == 1
    with pytest.raises(ValueError):
        from_image(Image.new("RGB", (50, 50), "white"))


def test_svg_paths():
    from forge_map.trace import from_bytes, from_svg, path_rings

    r = path_rings("M10 10h20v20h-20z m5 5 l5,0 0,5z")
    assert len(r) == 2 and r[0].tolist() == [[10, 10], [30, 10], [30, 30], [10, 30]] and r[1][0].tolist() == [15, 15]
    circle = path_rings("M0 50A50 50 0 0150 0 50 50 0 01100 50 50 50 0 010 50z")[0]
    assert np.allclose(np.hypot(*(circle - 50).T), 50, atol=0.01)
    assert np.ptp(path_rings("M0 0C0 10 10 10 10 0S20-10 20 0T30 0Z")[0][:, 0]) == pytest.approx(30)
    svg = ('<svg xmlns="http://www.w3.org/2000/svg"><defs><rect width="999" height="999"/></defs><g transform="translate(5 5) scale(2)">'
           '<path fill-rule="evenodd" d="M0 0H40V20H0ZM10 5H20V15H10Z"/></g></svg>')
    t = from_svg(svg)
    assert (t.pieces, t.holes, t.ratio, t.points) == (1, 1, 2.0, 8)
    assert from_svg(svg, holes=False).holes == 0
    # neighbours become one country, and the sheet behind them is left out
    states = '<svg><rect width="100" height="100"/><path d="M10 10H50V60H10Z"/><path d="M50 10H90V60H50Z"/></svg>'
    t = from_bytes(states.encode())
    assert t.pieces == 1 and t.ratio == pytest.approx(1.6, rel=0.02)
    for bad in ("<svg>", "<svg></svg>", '<!DOCTYPE x [<!ENTITY a "b">]><svg/>'):
        with pytest.raises(ValueError):
            from_svg(bad)
    with pytest.raises(ValueError):
        from_bytes(b"nonsense")


def test_geojson_keeps_proportions():
    from forge_map.trace import from_geometry

    t = from_geometry({"type": "Polygon", "coordinates": [[[0, 55], [20, 55], [20, 65], [0, 65], [0, 55]]]})
    assert t.ratio == pytest.approx(1.0, rel=0.01)     # at 60° a degree of longitude is half as long
    assert t.outline.rings[0].points[0][1] == 1        # south is down
    two = {"type": "MultiPolygon", "coordinates": [[[[170, 0], [179, 0], [179, 9], [170, 9], [170, 0]]],
                                                   [[[-180, 0], [-175, 0], [-175, 5], [-180, 5], [-180, 0]]]]}
    assert from_geometry(two).ratio == pytest.approx(15 / 9, rel=0.02)


# ---------------------------------------------------------------- packages for the engines

def _package(tmp_path, engine, doc):
    import importlib

    from PIL import Image

    m = importlib.import_module(f"forge_map.engines.{engine}")
    b = build(doc, with_scatter=False)
    files = m.export(b, tmp_path, Image.new("RGBA", (64, 64)))
    return b, {f.relative_to(files[0].parent if engine != "x" else f).as_posix() if f.is_relative_to(files[0].parent) else f.name: f
               for f in files}


def _shaped_doc():
    from forge_map.templates import TemplateParams, generate

    return generate("river_valley", TemplateParams(size=300, outline=Outline(shape="circle"), resolution=129,
                                                   body=Body(kind="block", material="strata")))


def test_unity_package_ends_at_the_outline(tmp_path):
    import json

    d = _shaped_doc()
    b, files = _package(tmp_path, "unity", d)
    by = {f.name: f for f in files.values()}
    info = json.loads(next(f for n, f in by.items() if n.endswith("mapdata.json")).read_text(encoding="utf-8"))
    n = info["heightmap_resolution"]
    holes = np.frombuffer(by["holes.raw"].read_bytes(), np.uint8).reshape(n - 1, n - 1)
    assert not info["has_water"] and holes.mean() == pytest.approx(1 - np.pi / 4, abs=0.02)
    vols = json.loads(next(f for x, f in by.items() if x.endswith("volumes.json")).read_text(encoding="utf-8"))["volumes"]
    edge = next(v for v in vols if v["kind"] == "edge")
    assert edge["material"] == "_ground" and (tmp_path / f"{info['name']}_unity" / "textures/ground.png").exists()
    # the cells that stay and the strip together are the circle
    p = np.array(edge["positions"]).reshape(-1, 3)
    t = p[np.array(edge["indices"]).reshape(-1, 3)]
    a = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    assert (a[:, 1] > -1e-6).all()                       # faces up, in Unity's mirrored frame (clockwise)
    whole = np.abs(a[:, 1]).sum() / 2 + (holes == 0).sum() * (300 / (n - 1)) ** 2
    assert whole == pytest.approx(np.pi * 150 ** 2, rel=0.002)
    side = next(v for v in vols if v["kind"] == "body")
    walls, uv = np.array(side["positions"]).reshape(-1, 3), np.array(side["uvs"]).reshape(-1, 2)
    r = np.hypot(walls[:, 0] - 150, walls[:, 2] - 150)
    assert 147 < r.min() < r.max() < 150.2
    top = walls[:, 1] > walls[:, 1].max() - 1
    assert np.allclose(r[top], 150, atol=0.2)
    # Unity's textures start at the bottom: the topsoil is at v = 1. It is a texture of the walls, not a terrain layer
    assert side["material"] == "_earth_cut" and uv[top, 1].min() > 0.9 and uv[:, 1].min() >= 0
    assert (tmp_path / f"{info['name']}_unity" / "textures/earth_cut_albedo.png").exists()
    assert "_earth_cut" not in [la["id"] for la in info["layers"]]


@pytest.mark.parametrize("kind", ["plate", "floating"])
def test_walls_reach_the_coarser_underside(kind):
    """An engine terrain finer than 257 samples has an underside of its own grid: its edge and the walls' are the same line."""
    from forge_map.body import body_on
    from forge_map.outline import border

    d = _shaped_doc()
    d.body = Body(kind=kind)
    wall, under = body_on(build(d), 505, 505).parts
    low: dict[tuple, float] = {}
    ends = wall.vertices[np.unique(border(wall.faces))]                      # the rows in between are pushed in
    ends = ends[np.hypot(ends[:, 0] - 150, ends[:, 2] - 150) > 149.99]
    for x, y, z in ends:
        low[(round(float(x), 3), round(float(z), 3))] = min(float(y), low.get((round(float(x), 3), round(float(z), 3)), 1e9))
    at, h = np.array(list(low)), np.array(list(low.values()))
    turn = lambda p: np.arctan2(p[:, 1] - 150, p[:, 0] - 150)  # noqa: E731
    v = under.vertices[np.hypot(under.vertices[:, 0] - 150, under.vertices[:, 2] - 150) > 149.9]
    order = np.argsort(turn(at))
    found = np.interp(turn(v[:, [0, 2]]), turn(at)[order], h[order])
    assert len(v) > 300 and np.abs(found - v[:, 1]).max() < 0.15


@pytest.mark.parametrize("engine", ["godot", "unreal", "tiled"])
def test_other_packages_end_at_the_outline(tmp_path, engine):
    import json

    import trimesh

    d = _shaped_doc()
    _, files = _package(tmp_path, engine, d)
    by = {f.name: f for f in files.values()}
    if engine == "tiled":
        tmj = json.loads(next(f for n, f in by.items() if n.endswith(".tmj")).read_text(encoding="utf-8"))
        assert next(la for la in tmj["layers"] if la["name"] == "outline")["objects"][0]["polygon"]
        return
    ground = trimesh.load(by["terrain.glb"], force="scene").to_geometry().vertices
    assert np.hypot(ground[:, 0] - 150, ground[:, 2] - 150).max() < 150.2
    assert any("_body" in n for n in trimesh.load(by["volumes.glb"], force="scene").geometry)
    if engine == "unreal":
        data = json.loads(next(f for n, f in by.items() if n.endswith(".mapdata.json")).read_text(encoding="utf-8"))
        assert data["landscape"]["hole_rects"] and {"edge", "body"} <= {v["kind"] for v in data["volumes"]}
    info = json.loads(by["map_info.json"].read_text(encoding="utf-8"))
    assert info["shape"]["shape"] == "circle" and info["water_height_m"] is None


def test_map_shape_pipeline(tmp_path):
    from forge_map.shape_params import ShapeParams, body_from, outline_of, size_for

    o, ratio = outline_of(ShapeParams(rings=[[(0, 0), (400, 0), (400, 100), (0, 100)]]), None, None)
    assert o.shape == "custom" and size_for(200, None, ratio) == (200, 50)
    assert outline_of(ShapeParams(), None, None)[0] is None
    assert outline_of(ShapeParams(shape="polygon", sides=5), None, None)[0].sides == 5
    old = Body(kind="block", thickness=9)
    assert body_from(ShapeParams(side_material="bricks"), old) == old.model_copy(update={"material": "bricks"})
    assert body_from(ShapeParams(), old) is None
    for bad in ({"shape": "custom"}, {"outline_asset": "none"}, {"ready_outline": "BRA"}, {"rings": [[(0, 0), (1, 1), (2, 2)][:2]]}):
        with pytest.raises(ValueError):
            outline_of(ShapeParams(**bad), None, tmp_path)
