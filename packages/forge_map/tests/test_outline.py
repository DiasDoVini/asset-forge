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
        assert volume == pytest.approx(share * 1e4 * 20, rel=0.01)


def test_cube_and_cylinder_walls():
    cube = build(flat(None, (40, 40), thickness=40), with_scatter=False).volume_meshes()[-1]
    wall = cube.parts[0]
    assert np.ptp(wall.vertices[:, 1]) == pytest.approx(40)
    assert set(map(tuple, np.abs(np.round(wall.normals, 3)).tolist())) == {(1, 0, 0), (0, 0, 1)}      # sharp corners
    round_ = build(flat(Outline(shape="circle"), (40, 40), thickness=40), with_scatter=False).volume_meshes()[-1].parts[0]
    away = round_.vertices[:, [0, 2]] - 20
    assert ((away / np.linalg.norm(away, axis=1, keepdims=True)) * round_.normals[:, [0, 2]]).sum(1).min() > 0.95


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
