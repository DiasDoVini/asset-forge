"""Ramps, walls with height and the gameplay kinds (jump_pad, portal, heal)."""
import json

import numpy as np
import pytest

from forge_map.build import build
from forge_map.doc import MapDoc, Material, MapObject, MapPath, Region, ScatterItem, ScatterRule, Terrain, TerrainOp, parse
from forge_map.engines import godot, unity
from forge_map.engines.common import Package, collect_placements
from forge_map.render import RenderOptions, render
from forge_map.terrain import evaluate
from forge_map.validate import validate


def _doc(ops=(), **kw) -> MapDoc:
    # 100 m, one sample per half meter, 20 m between height 0 and 1, all ground at 4 m
    return MapDoc(size=(100, 100), terrain=Terrain(resolution=201, height_scale=20, generator="flat", base=0.2, relief=0,
                                                   ops=list(ops)), **kw)


def _at(doc: MapDoc):
    hm, g = evaluate(doc)
    return lambda x, y: g.sample(hm, x, y) * doc.terrain.height_scale


def test_ramp_is_a_straight_climb_with_square_ends():
    h = _at(_doc([TerrainOp(type="ramp", points=[(20, 50), (60, 50)], radius=4, height_from=0.2, height_to=0.6)]))
    assert [h(x, 50) for x in (20, 30, 40, 50, 60)] == pytest.approx([4, 6, 8, 10, 12], abs=0.05)
    assert h(40, 53.5) == pytest.approx(8, abs=0.05)                         # level across its whole width
    assert 4 < h(40, 54.5) < 8 and h(40, 56) == pytest.approx(4, abs=0.01)   # soft edge outside it
    assert h(62, 50) == pytest.approx(4, abs=0.01)                           # and nothing past the end


def test_ramp_without_heights_joins_the_ground():
    plateau = Region(polygon=[(60, 0), (100, 0), (100, 100), (60, 100)], height=0.5, feather=0)
    d = _doc([TerrainOp(type="ramp", points=[(30, 50), (62, 50)], radius=3)], regions=[plateau])
    h = _at(d)
    assert h(30, 50) == pytest.approx(4, abs=0.1) and h(46, 50) == pytest.approx(7, abs=0.1) and h(62, 50) == pytest.approx(10, abs=0.1)
    assert parse(d.to_json()) == d


def test_ramp_bends_and_ignores_no_length():
    h = _at(_doc([TerrainOp(type="ramp", points=[(20, 20), (60, 20), (60, 60)], radius=3, height_from=0.2, height_to=1.0),
                  TerrainOp(type="ramp", points=[(80, 80), (80, 80)], radius=3, height_to=1.0),
                  TerrainOp(type="ramp", points=[(80, 80)], radius=3, height_to=1.0)]))
    assert h(60, 20) == pytest.approx(12, abs=0.1) and h(60, 40) == pytest.approx(16, abs=0.1)
    assert h(80, 80) == pytest.approx(4, abs=0.01)


def test_ramps_and_walls_off_the_edge_are_cut_not_an_error():
    off = [TerrainOp(type="ramp", points=[(-50, -50), (-20, -20)], radius=3, height_to=1),
           TerrainOp(type="ramp", points=[(90, 50), (130, 50)], radius=3, height_from=0.2, height_to=0.6)]
    far = MapPath(kind="wall", points=[(150, 150), (190, 150)], width=2, height=5)
    h = _at(_doc(off, paths=[far, MapPath(kind="wall", points=[(10, 80), (10, 130)], width=2, height=5)]))
    assert h(100, 50) == pytest.approx(6, abs=0.05) and h(10, 99) == pytest.approx(9, abs=0.01) and h(1, 1) == pytest.approx(4, abs=0.01)


def test_strength_default_is_full_only_for_ramps():
    assert TerrainOp(type="ramp").strength == 1 and TerrainOp(type="ramp", strength=0.3).strength == 0.3
    assert TerrainOp(type="raise").strength == 0.5


def test_wall_height_raises_the_line():
    def wall(**kw):
        return MapPath(kind="wall", points=[(20, 50), (80, 50)], width=2, smooth=False, **kw)
    assert _at(_doc(paths=[wall()]))(50, 50) == pytest.approx(4, abs=0.01)   # as before without a height
    h = _at(_doc(paths=[wall(height=5)]))
    assert h(50, 50) == pytest.approx(9, abs=0.01) and h(50, 50.9) > 8 and h(50, 52) == pytest.approx(4, abs=0.01)
    cross = MapPath(kind="wall", points=[(50, 20), (50, 80)], width=2, smooth=False, height=3)
    road = MapPath(kind="road", points=[(50, 20), (50, 80)], width=6)
    h = _at(_doc(paths=[wall(height=5), cross, road]))
    assert h(50, 50) == pytest.approx(9, abs=0.05)                           # crossing walls do not add up; roads do not cut
    assert h(50, 30) == pytest.approx(7, abs=0.05)


def test_thin_and_diagonal_walls_have_an_even_top():
    d = _doc(paths=[MapPath(kind="wall", points=[(20, 20), (80, 57)], width=0.2, smooth=False, height=5)])
    h = _at(d)
    tops = [h(20 + 60 * t, 20 + 37 * t) for t in np.linspace(0.02, 0.98, 200)]
    assert min(tops) > 8.5 and max(tops) <= 9.01
    assert h(50, 41) < 4.01


def test_validators():
    def checks(d):
        return {c.id: c.ok for c in validate(build(d)).checks}
    pad = dict(kind="jump_pad", x=20, y=20)
    assert "jump_pads" not in checks(_doc())
    assert checks(_doc(objects=[MapObject(**pad, props={"target": [70, 70]})]))["jump_pads"]
    for bad in ({}, {"target": "x"}, {"target": [1]}, {"target": [500, 0]}, {"target": [None, 1]}, {"target": [float("nan"), 1]}):
        assert not checks(_doc(objects=[MapObject(**pad, props=bad)]))["jump_pads"], bad
    line = dict(kind="wall", points=[(20, 50), (80, 50)], width=2)
    assert checks(_doc(paths=[MapPath(**line, height=5)]))["wall_height"]
    assert not checks(_doc(paths=[MapPath(**line, height=30)]))["wall_height"]


def test_jump_arc_and_icons_in_the_render():
    def pic(**kw):
        return np.asarray(render(build(_doc(**kw)), RenderOptions(size=400, labels=False)), np.int16)
    pad = MapObject(id="p", kind="jump_pad", x=20, y=50)
    aimed = pad.model_copy(update={"props": {"target": [80, 50]}})
    diff = np.abs(pic(objects=[aimed]) - pic(objects=[pad])).max(-1) > 40
    ys, xs = np.nonzero(diff[:, 120:280])                                    # between the two ends
    assert len(xs) and ys.max() < 200                                        # bends to one side
    cols = diff[:, 120:280].any(0)
    assert np.count_nonzero(np.diff(cols.astype(int))) >= 4                  # dashed
    empty = pic()
    for k in ("jump_pad", "portal", "heal"):
        assert (np.abs(pic(objects=[MapObject(kind=k, x=50, y=50)]) - empty).max(-1) > 40).any(), k


def test_exports_carry_the_target(tmp_path):
    b = build(_doc(objects=[MapObject(kind="jump_pad", x=20, y=20, props={"target": [70, 60], "force": 3})]))
    files = unity.export(b, tmp_path / "u", include_nav=False, texture_size=256)
    text = next(f for f in files if f.name.endswith(".mapdata.json")).read_text(encoding="utf-8")
    assert '"target_x"' in text and "70" in text
    assert json.loads(next(f for f in files if f.name == "map.json").read_text(encoding="utf-8"))["objects"][0]["props"]["target"] == [70, 60]
    tscn = next(f for f in godot.export(b, tmp_path / "g", include_nav=False, texture_size=256) if f.suffix == ".tscn")
    assert "metadata/target = Vector3(70, 4, 60)" in tscn.read_text(encoding="utf-8")


def test_placements_keep_size_light_and_blocking(tmp_path):
    d = _doc(objects=[MapObject(id="t", kind="tower", x=20, y=20, props={"lane": "mid"}), MapObject(id="l", kind="lamp", x=40, y=20)])
    d.scatter = [ScatterRule(items=[ScatterItem(kind="lamp")], min_distance=20)]
    tower, lamp, *scattered = collect_placements(Package(build(d), tmp_path, "m"))
    assert (tower.shape, tower.width, tower.height, tower.light, tower.blocks) == ("cylinder", 4.4, 9.0, False, True)
    assert tower.props == {"lane": "mid"} and tower.lods == []
    assert scattered
    for p in (lamp, *scattered):
        assert (p.shape, p.width, p.height, p.light, p.blocks, p.lods) == ("cylinder", 0.8, 4.0, True, True, [])


def test_raised_walls_are_painted_and_lit():
    mats = [Material(id="grass", preset="grass", color="#30a030"), Material(id="rock", preset="rock", color="#c0c0c0"),
            Material(id="brick", preset="cobblestone", color="#c03030")]

    def wall(**kw):
        d = _doc(paths=[MapPath(kind="wall", points=[(20, 50), (80, 50)], width=2, smooth=False, **kw)], materials=mats)
        b = build(d)
        return b, np.asarray(render(b, RenderOptions(size=400)), np.int16)

    b, pic = wall(height=5)
    assert b.dominant[100, 100] == 1 and b.dominant[98, 100] == 1 and b.dominant[90, 100] == 0  # top, side, ground
    assert pic[199:202, 150:250].mean() > 90                                                    # not a dark strip
    side = pic[190:211, 150:250].mean((1, 2))
    assert abs(side[:10].max() - side[11:].max()) > 5                                           # one side takes the light
    assert wall(height=5, material="brick")[0].dominant[100, 100] == 2
    flat, pic = wall()
    assert flat.dominant[100, 100] == 0 and pic[199:202, 150:250].mean() < 80                   # drawn only, as before
