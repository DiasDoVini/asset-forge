import json
import re

import numpy as np
import pytest
from PIL import Image

from forge_map import doc as mdoc
from forge_map import nav
from forge_map.build import build
from forge_map.engines import godot, unity, unreal
from forge_map.render import RenderOptions, render
from forge_map.templates import TemplateParams, generate
from forge_map.validate import validate


@pytest.fixture(scope="module")
def moba():
    d = generate("moba", TemplateParams(size=120, seed=3, theme="gothic_victorian", lanes=3, resolution=161))
    return d, build(d)


def _flat(**kw) -> mdoc.MapDoc:
    terrain = mdoc.Terrain(resolution=129, generator="flat", relief=0.0, height_scale=16.0, **kw.pop("terrain", {}))
    return mdoc.MapDoc(name="t", size=(64.0, 64.0), terrain=terrain, **kw)


def test_water_objects_and_walls_are_not_walkable():
    d = _flat(regions=[mdoc.Region(kind="water", polygon=[(4, 4), (16, 4), (16, 16), (4, 16)])],
              objects=[mdoc.MapObject(kind="rock", x=40, y=40, scale=2.0),       # blocks, radius 1.6 × 2
                       mdoc.MapObject(kind="bush", x=40, y=12)],                # does not block
              paths=[mdoc.MapPath(kind="wall", points=[(0, 56), (64, 56)], width=1.0, smooth=False)])
    b = build(d, with_scatter=False)
    g = b.grid
    w = nav.walkable(b, agent_radius=0.5)
    assert not w[nav.cell_of(g, 10, 10)]                         # water
    assert not w[nav.cell_of(g, 40, 40)]                         # rock
    assert not w[nav.cell_of(g, 40 + 3.4, 40)]                   # radius 3.2 inflated by the agent
    assert w[nav.cell_of(g, 40 + 4.5, 40)]
    assert w[nav.cell_of(g, 40, 12)]                             # bush
    assert not w[nav.cell_of(g, 30, 56)]                         # wall
    assert w[nav.cell_of(g, 30, 30)]
    # the wall cuts the strip below it from the rest
    labels, n = nav.components(w)
    assert n >= 2 and labels[nav.cell_of(g, 30, 60)] != labels[nav.cell_of(g, 30, 30)]
    st = nav.stats(b)
    assert 0.5 < st["walkable_ratio"] < 1 and st["components"] == n


def test_steep_slope_is_blocked():
    # a plateau region raised to the top with a short ramp: its edge is a cliff
    d = _flat(terrain={"base": 0.0}, regions=[mdoc.Region(kind="custom", height=1.0, feather=1.0,
                                                         polygon=[(24, 24), (40, 24), (40, 40), (24, 40)])])
    d.terrain.height_scale = 40.0
    b = build(d, with_scatter=False)
    ly = nav.layers(b, max_slope=35.0)
    assert ly["slope"].any()
    assert not nav.walkable(b)[nav.cell_of(b.grid, 24, 32)]      # the cliff
    assert nav.walkable(b)[nav.cell_of(b.grid, 32, 32)]          # flat top
    assert nav.walkable(b)[nav.cell_of(b.grid, 8, 8)]            # flat ground
    assert nav.walkable(b, max_slope=89.9)[nav.cell_of(b.grid, 24, 32)]


def test_moba_lanes_are_connected(moba):
    _, b = moba
    rep = validate(b)
    checks = {c.id: c for c in rep.checks}
    assert checks["nav.lanes"].ok, checks["nav.lanes"].message
    assert rep.ok and rep.summary()["errors"] == 0, rep.to_markdown()
    assert 0 < rep.stats["walkable_ratio"] < 1 and rep.stats["nav_components"] >= 1


def test_blocked_lane_fails_nav_lanes(moba):
    d, _ = moba
    cut = d.model_copy(deep=True)
    W, H = cut.size
    # a wall along the diagonal between the bases (bottom-left and top-right) cuts every lane
    cut.paths.append(mdoc.MapPath(kind="wall", points=[(0, 0), (W, H)], width=3.0, smooth=False))
    rep = validate(build(cut, with_scatter=False))
    checks = {c.id: c for c in rep.checks}
    assert not checks["nav.lanes"].ok and checks["nav.lanes"].level == "error"
    assert not rep.ok
    # the other check ids are still there
    assert {"bounds", "water", "overlaps", "paths_clear", "moba.teams"} <= set(checks)


def test_godot_scene_has_navigation(moba, tmp_path):
    _, b = moba
    files = godot.export(b, tmp_path, render(b, RenderOptions(size=256)))
    root = tmp_path / f"{b.doc.name}_godot"
    tscn = next(root.glob("*.tscn")).read_text(encoding="utf-8")
    assert 'type="NavigationRegion3D"' in tscn and '[sub_resource type="NavigationMesh"' in tscn
    assert "agent_radius = 0.5" in tscn and "agent_max_slope = 35" in tscn
    assert 'groups=["navigation_source"]' in tscn
    assert tscn.count('type="StaticBody3D"') == tscn.count('type="CollisionShape3D"') > 0
    first = tscn.splitlines()[0]
    assert f"load_steps={tscn.count('[ext_resource') + tscn.count('[sub_resource') + 1}" in first
    # every node's parent exists
    names = {"."}
    for m in re.finditer(r'\[node name="([^"]+)"(?: type="[^"]+")?(?: parent="([^"]+)")?', tscn):
        name, parent = m[1], m[2]
        if parent is None:
            continue
        assert parent in names, parent
        names.add(name if parent == "." else f"{parent}/{name}")
    assert (root / "nav.png") in files and "Bake" in (root / "README.md").read_text(encoding="utf-8")
    off = tmp_path / "off"
    godot.export(b, off, include_nav=False)
    tscn_off = next((off / f"{b.doc.name}_godot").glob("*.tscn")).read_text(encoding="utf-8")
    assert "NavigationRegion3D" not in tscn_off and "StaticBody3D" not in tscn_off


def test_unity_script_has_guarded_navmesh_surface(moba, tmp_path):
    _, b = moba
    files = unity.export(b, tmp_path, render(b, RenderOptions(size=256)))
    root = tmp_path / f"{b.doc.name}_unity"
    cs = next((root / "Editor").glob("*.cs")).read_text(encoding="utf-8")
    assert "#pragma warning disable 0649" in cs and cs.count("{") == cs.count("}")
    assert "NavMeshSurface" in cs and "using Unity.AI.Navigation" not in cs
    assert 'System.Type.GetType("Unity.AI.Navigation.NavMeshSurface, Unity.AI.Navigation")' in cs
    assert "NavMeshObstacle" in cs and "carving = true" in cs
    data = json.loads(next(root.glob("*.mapdata.json")).read_text(encoding="utf-8"))
    assert data["include_nav"] is True
    assert any(p["blocks"] for p in data["placements"]) and not all(p["blocks"] for p in data["placements"])
    assert (root / "nav.png") in files


def test_unreal_script_spawns_nav_bounds(moba, tmp_path):
    _, b = moba
    files = unreal.export(b, tmp_path, render(b, RenderOptions(size=256)))
    root = tmp_path / f"{b.doc.name}_unreal"
    script = (root / "import_map.py").read_text(encoding="utf-8")
    compile(script, "import_map.py", "exec")
    assert "NavMeshBoundsVolume" in script
    data = json.loads(next(root.glob("*.mapdata.json")).read_text(encoding="utf-8"))
    assert data["nav"]["height_cm"] > 0
    assert (root / "nav.png") in files


def test_nav_png_in_pipeline_outputs(tmp_path):
    from forge_core.project import ProjectRegistry
    from forge_core.runner import run_pipeline

    p = ProjectRegistry(tmp_path).create("demo", name="Demo")
    av = run_pipeline(p, "map.generate", {"template": "moba", "size": 100, "resolution": 129, "render_size": 256})
    f = next(f for f in av.files if f.path == "nav.png")
    assert f.role == "part"
    nav_meta = av.extra["map"]["nav"]
    assert 0 < nav_meta["walkable_ratio"] < 1 and nav_meta["components"] >= 1
    im = Image.open(p.store.file_path(av, f))
    top = Image.open(p.store.file_path(av, next(x for x in av.files if x.path == "topdown.png")))
    assert im.mode == "RGBA" and im.size == top.size
    alpha = np.asarray(im)[..., 3]
    assert 0 < alpha.min() and alpha.max() < 255                 # semi-transparent everywhere
    assert av.extra["validation"]["errors"] == 0
