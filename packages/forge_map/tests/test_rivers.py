"""Rivers dug into the ground: levels, stretches, waterfalls, what crosses them and what the exports carry."""
from __future__ import annotations

import base64

import numpy as np
import pytest

from forge_map import water
from forge_map.build import build
from forge_map.doc import MapDoc, MapPath, Material, Region, RiverSection, ScatterItem, ScatterRule, Terrain, TerrainOp
from forge_map.engines import godot, unity, unreal
from forge_map.terrain import evaluate
from forge_map.validate import validate


def valley(*paths: MapPath, relief: float = 0.25, regions=(), scatter=(), **terrain) -> MapDoc:
    return MapDoc(name="riv", size=(96, 96), seed=4, terrain=Terrain(**{"resolution": 193, "base": 0.55, "relief": relief, "height_scale": 16, "feature_size": 45, **terrain}),
                  materials=[Material(id="g", preset="grass"), Material(id="bed", preset="gravel"), Material(id="lava", preset="lava")],
                  paths=list(paths), regions=list(regions), scatter=list(scatter))


def river(**kw) -> MapPath:
    return MapPath(**{"id": "r", "kind": "river", "points": [(10, 5), (40, 30), (45, 60), (70, 92)], "width": 7, "carve": 2, "material": "bed", **kw})


@pytest.mark.parametrize("relief", [0.0, 0.25, 0.7])
def test_water_stays_below_the_ground_and_never_climbs(relief):
    d = valley(river(sections=[RiverSection(at=0.5, width=12, depth=3)]), relief=relief, base=0.4)
    before, _ = evaluate(d.model_copy(update={"paths": []}))
    hm, g = evaluate(d)
    r = g.water.rivers["r"]
    wet = ~np.isnan(g.water.surface) & (g.water.cover > 0.9)
    assert wet.any()
    assert (g.water.surface[wet] <= before[wet] * 16 + 0.05).all(), "never over the ground it was dug in"
    assert (np.diff(r.level) <= 1e-9).all()
    assert (hm[wet] * 16 < g.water.surface[wet] + 0.05).all(), "the bed is under the water"


def test_depth_and_sections():
    d = valley(river(carve=1.0, sections=[RiverSection(at=0.5, width=14, depth=3)]), relief=0.0)
    hm, g = evaluate(d)
    r = g.water.rivers["r"]
    q, h = len(r.s) // 4, len(r.s) * 3 // 4
    assert r.depth[q] == pytest.approx(1.0, abs=0.05) and r.depth[h] == pytest.approx(3.0, abs=0.05)
    assert r.half[q] == pytest.approx(3.5, abs=0.1) and r.half[h] == pytest.approx(7, abs=0.1)
    x, y = r.line[h]
    assert r.level[h] - float(g.sample(hm, x, y)) * 16 == pytest.approx(3.0, abs=0.4)


def test_a_drop_makes_a_waterfall_with_a_pool():
    d = valley(river(sections=[RiverSection(at=0.5, drop=4)]), relief=0.0)
    r = evaluate(d)[1].water.rivers["r"]
    assert len(r.falls) == 1 and r.fall(r.falls[0]).height == pytest.approx(4, abs=0.1)
    assert r.depth[r.falls[0]:r.falls[0] + 12].max() > 2.3


def test_steep_ground_makes_its_own_waterfall():
    d = valley(river(points=[(48, 2), (48, 94)]), relief=0.0, ops=[TerrainOp(type="ramp", points=[(0, 80), (96, 80)], radius=30, strength=1, height_from=0.2, height_to=0.2, feather=3)])
    r = evaluate(d)[1].water.rivers["r"]
    assert r.falls and max(r.fall(i).height for i in r.falls) > 2


def test_too_deep_for_the_map_is_reported():
    d = valley(river(carve=30), relief=0.0)
    b = build(d)
    assert b.grid.water.rivers["r"].missing > 5
    assert not next(c for c in validate(b).checks if c.id == "water_depth").ok


def test_a_tributary_falls_into_the_river():
    d = valley(river(sections=[RiverSection(at=0.3, drop=4)]), MapPath(id="t", kind="stream", points=[(90, 20), (65, 35), (43, 48)], width=3), relief=0.0)
    w = evaluate(d)[1].water
    t = w.rivers["t"]
    assert t.falls and t.level[-1] < t.level[0] - 2


def test_roads_cross_on_fords_unless_told_not_to():
    road = MapPath(id="l", kind="lane", points=[(2, 45), (94, 45)], width=6)
    depth = {}
    for fords in (True, False):
        hm, g = evaluate(valley(river(points=[(48, 2), (48, 94)], fords=fords), road, relief=0.0))
        depth[fords] = float(g.water.surface[90, 96] - hm[90, 96] * 16)
    assert depth[True] < 0.6 < 1.5 < depth[False]


def test_lake_and_stones():
    d = valley(river(sections=[RiverSection(at=0.5, drop=4)]), relief=0.0,
               regions=[Region(id="k", kind="water", polygon=[(10, 60), (25, 62), (28, 80), (8, 82)], depth=2, water_material="lava")],
               scatter=[ScatterRule(id="f", mode="falls", items=[ScatterItem(kind="rock")], density=12, min_distance=1.5, avoid_water=False)])
    b = build(d)
    fall = b.grid.water.falls[0]
    assert "k" in b.grid.water.lakes
    assert b.instances and all(np.hypot(i.x - fall.x, i.y - fall.y) < 20 for i in b.instances)


def test_meshes_and_exports(tmp_path):
    d = valley(river(sections=[RiverSection(at=0.5, drop=4)], water_material="lava"), relief=0.0)
    b = build(d)
    found = water.bodies(d, b.grid.water, b.grid)
    assert {p.role for x in found for p in x.parts} >= {"water", "fall"}
    for x in found:
        for p in x.parts:
            assert np.isfinite(p.vertices).all() and p.faces.max() < len(p.vertices)
    g = godot.export(b, tmp_path / "g", texture_size=64)
    u = unity.export(b, tmp_path / "u", texture_size=64)
    e = unreal.export(b, tmp_path / "e", texture_size=64)
    assert any(f.name.endswith("water.glb") for f in g) and any(f.name == "water_flow.gd" for f in g)
    assert any(f.name.endswith("water.json") for f in u) and any(f.name.endswith("water.glb") for f in e)
    dry = valley(relief=0.0)
    assert not any("water" in f.name.lower() for f in unity.export(build(dry), tmp_path / "d", texture_size=64))


def test_water_route(tmp_path):
    from fastapi.testclient import TestClient
    from forge_core.config import Settings
    from forge_core.server import create_app

    settings = Settings(projects_dir=tmp_path, comfy_url="http://127.0.0.1:1", host="127.0.0.1", port=0, web_dist=None)
    with TestClient(create_app(settings, isolate_jobs=False)) as c:
        c.post("/api/projects", json={"slug": "demo"})
        d = valley(river(sections=[RiverSection(at=0.5, drop=4)], water_material="lava"), relief=0.0)
        r = c.post("/api/projects/demo/map/water", json={"doc": d.model_dump(mode="json")}).json()
        assert r["rivers"][0]["falls"][0]["height"] == pytest.approx(4, abs=0.1)
        part = r["bodies"][0]["parts"][0]
        assert len(base64.b64decode(part["position"])) % 12 == 0 and part["material"] in r["materials"]
        assert c.get(r["materials"]["lava"]["albedo_url"]).headers["content-type"] == "image/png"
        assert len(base64.b64decode(r["level"]["data"])) == 4 * r["level"]["rows"] * r["level"]["cols"]
