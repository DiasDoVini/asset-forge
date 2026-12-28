import json
import struct

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from forge_map import asset_plan, fill
from forge_map import doc as mdoc
from forge_map.build import build
from forge_map.engines import godot, unity, unreal
from forge_map.geometry import Grid, catmull_rom, point_in_polygon, resample
from forge_map.noise import poisson_disk
from forge_map.render import RenderOptions, render
from forge_map.templates import TEMPLATES, TemplateParams, generate
from forge_map.validate import validate

SMALL = dict(resolution=129)


@pytest.fixture(scope="module")
def moba():
    d = generate("moba", TemplateParams(size=120, seed=3, theme="gothic_victorian", lanes=3, resolution=161))
    return d, build(d)


# ---------------------------------------------------------------- document and geometry

def test_doc_round_trip(moba):
    d, _ = moba
    again = mdoc.parse(json.loads(d.to_json()))
    assert again == d
    assert again.format == "asset-forge-map/1"
    with pytest.raises(Exception):
        mdoc.parse({"format": "asset-forge-map/1", "name": "x", "size": "big"})


def test_geometry_helpers():
    assert point_in_polygon(1, 1, [(0, 0), (2, 0), (2, 2), (0, 2)])
    assert not point_in_polygon(3, 1, [(0, 0), (2, 0), (2, 2), (0, 2)])
    pts = catmull_rom([(0, 0), (10, 0), (10, 10)], step=1.0)
    assert pts[0] == pytest.approx((0, 0)) and pts[-1] == pytest.approx((10, 10))
    a = np.arange(9, dtype=np.float32).reshape(3, 3)
    r = resample(a, 5, 5)
    assert r[0, 0] == 0 and r[-1, -1] == 8 and r[2, 2] == pytest.approx(4)


def test_poisson_disk_spacing_and_cache():
    pts = poisson_disk(50, 50, 3.0, seed=1)
    assert len(pts) > 100
    d = np.sqrt(((pts[:, None] - pts[None]) ** 2).sum(-1)) + np.eye(len(pts)) * 99
    assert d.min() >= 3.0 - 1e-6
    assert poisson_disk(50, 50, 3.0, seed=1) is pts          # cached
    assert not pts.flags.writeable


# ---------------------------------------------------------------- terrain, materials, scatter

def test_terrain_is_deterministic_and_paths_flatten(moba):
    d, b = moba
    b2 = build(d)
    assert np.array_equal(b.heights, b2.heights)
    assert len(b.instances) == len(b2.instances)
    assert b.weights.shape[0] == len(d.materials)
    np.testing.assert_allclose(b.weights.sum(0), 1, atol=1e-3)
    # a lane is walkable: low slope along it
    lane = next(p for p in d.paths if p.kind == "lane")
    g: Grid = b.grid
    near = g.path_distance(lane) < lane.width * 0.3
    from forge_map.terrain import slope_degrees

    assert float(np.percentile(slope_degrees(b.heights, g, d.terrain.height_scale)[near], 90)) < 20


def test_scatter_respects_rules(moba):
    d, b = moba
    assert b.instances
    walk = [p for p in d.paths if p.kind in ("lane", "road", "trail")]
    for inst in b.instances[::7]:
        for p in walk:
            assert b.grid.sample(b.grid.path_distance(p), inst.x, inst.y) >= p.width / 2 - 0.6, (inst.rule, p.id)
    lamps = [i for i in b.instances if i.kind == "lamp"]
    assert lamps, "along_path rule placed lamps"


def test_every_template_builds_and_renders():
    for tid in TEMPLATES:
        d = generate(tid, TemplateParams(size=80, seed=2, **SMALL))
        b = build(d)
        img = render(b, RenderOptions(size=256))
        assert img.size[0] == 256 and img.mode in ("RGB", "RGBA")
        assert np.asarray(img).std() > 3, tid


# ---------------------------------------------------------------- validators

def test_moba_template_passes_validation(moba):
    _, b = moba
    rep = validate(b)
    assert rep.ok, rep.to_markdown()
    s = rep.summary()
    assert s["lanes"] == 3 and s["cores"] == 2 and s["inhibitors"] == 6 and s["objectives"] == 2
    assert s["towers"] >= 18


def test_validator_catches_broken_moba(moba):
    d, _ = moba
    broken = d.model_copy(deep=True)
    core = next(o for o in broken.objects if o.kind == "core")
    broken.objects.remove(core)
    lane = next(p for p in broken.paths if p.kind == "lane")
    lane.points = lane.points[: len(lane.points) // 2]         # no longer reaches the other base
    rep = validate(build(broken, with_scatter=False))
    assert not rep.ok
    failed = {c.id for c in rep.checks if c.level == "error" and not c.ok}
    assert any("core" in f for f in failed) and any("link" in f or "lane" in f for f in failed)


# ---------------------------------------------------------------- fill from prompt

@pytest.mark.parametrize("prompt", [
    "dense dead forest in the jungle, gas lamps along the roads, graves near the river, night",
    "floresta morta densa na selva, lampiões ao longo das estradas, túmulos perto do rio, noite",
])
def test_fill_keywords_english_and_portuguese(moba, prompt):
    d, _ = moba
    fp = fill.keyword_plan(prompt, d)
    kinds = {it.kind for r in fp.rules for it in r.items}
    assert {"dead_tree", "lamp", "grave"} <= kinds
    lamp_rule = next(r for r in fp.rules if any(it.kind == "lamp" for it in r.items))
    assert lamp_rule.mode == "along_path"
    dead = next(r for r in fp.rules if any(it.kind == "dead_tree" for it in r.items))
    assert dead.regions, "placed in the jungle regions"
    assert fp.look and fp.look.get("ambient", 1) < 0.9           # night
    out = fill.apply(d, fp)
    assert len(out.scatter) == len(d.scatter) + len(fp.rules)
    assert len(fill.apply(d, fp, replace=True).scatter) == len(fp.rules)


def test_fill_without_matches_is_empty(moba):
    d, _ = moba
    assert not fill.keyword_plan("xyzzy plugh", d).rules


# ---------------------------------------------------------------- asset plan

def test_asset_plan_masters_and_team_edits(moba):
    d, _ = moba
    jobs = asset_plan.plan(d, target="2d", kinds=["tower", "tree"])
    by_id = {j["id"]: j for j in jobs}
    master = by_id["tower:" + d.teams[0].id]
    variant = by_id["tower:" + d.teams[1].id]
    assert master["pipeline"] == "2d.text2d" and master["params"]["raw_prompt"] is True
    assert master["params"]["prompt"].index("exactly one") > 0
    assert variant["pipeline"] == "2d.edit" and variant["depends_on"] == master["id"]
    assert "Change only" in variant["params"]["instruction"]
    assert by_id["tree"]["team"] is None
    souls = asset_plan.plan(d, souls=True, target="2d", kinds=["tree"])
    assert souls[0]["pipeline"] == "2d.soul" and "raw_prompt" not in souls[0]["params"]
    assert asset_plan.plan(d, target="3d", kinds=["core"])[0]["pipeline"] == "3d.text_to_3d"


def test_asset_link_per_team(moba):
    d, _ = moba
    a, b = d.teams[0].id, d.teams[1].id
    out, n = asset_plan.link(d, {f"tower:{a}": "blue-tower", "tower": "other-proj:red-tower@v002", "tree": "oak"})
    towers = [o for o in out.objects if o.kind == "tower"]
    assert {o.asset for o in towers if o.team == a} == {"blue-tower"}
    assert {o.asset for o in towers if o.team == b} == {"other-proj:red-tower@v002"}
    assert n > len(towers)
    assert not any(o.asset for o in d.objects if o.kind == "tower")   # original untouched


# ---------------------------------------------------------------- engine exports

def test_godot_scene(moba, tmp_path):
    _, b = moba
    files = godot.export(b, tmp_path, render(b, RenderOptions(size=256)))
    root = tmp_path / f"{b.doc.name}_godot"
    tscn = next(root.glob("*.tscn")).read_text(encoding="utf-8")
    assert tscn.startswith("[gd_scene load_steps=") and "format=3" in tscn.splitlines()[0]
    n_ext = tscn.count("[ext_resource")
    n_sub = tscn.count("[sub_resource")
    assert f"load_steps={n_ext + n_sub + 1}" in tscn.splitlines()[0]
    assert tscn.count('[node name="') > 60 and 'parent="."' in tscn
    rows, cols = b.grid.shape
    assert (root / "heightmap.r16").stat().st_size == rows * cols * 2
    assert all(p.exists() for p in files)


def test_godot_transform_yaw():
    t = godot.transform(1, 2, 3, 90, 1.0)
    vals = [float(v) for v in t[t.index("(") + 1:-1].split(",")]
    basis, origin = np.array(vals[:9]).reshape(3, 3), vals[9:]
    assert origin == [1, 2, 3]
    # 90° clockwise seen from above: +Z (map +y, "forward") turns toward -X (map -x)
    assert basis @ np.array([0, 0, 1]) == pytest.approx([-1, 0, 0], abs=1e-6)


def test_unity_package(moba, tmp_path):
    _, b = moba
    unity.export(b, tmp_path)
    root = tmp_path / f"{b.doc.name}_unity"
    data = json.loads(next(root.glob("*.mapdata.json")).read_text(encoding="utf-8"))
    res = data["heightmap_resolution"]
    assert res in (33, 65, 129, 257, 513, 1025, 2049, 4097)
    assert (root / "heightmap.raw").stat().st_size == res * res * 2
    assert data["alphamap_resolution"] == res - 1
    cs = next((root / "Editor").glob("*.cs")).read_text(encoding="utf-8")
    assert "#if UNITY_EDITOR" in cs and "[MenuItem(" in cs and "public static void Import()" in cs
    assert cs.count("{") == cs.count("}")
    assert data["placements"] and {"ux", "uy", "uz", "yaw"} <= set(data["placements"][0])


def test_unreal_package(moba, tmp_path):
    _, b = moba
    unreal.export(b, tmp_path)
    root = tmp_path / f"{b.doc.name}_unreal"
    hm = Image.open(root / "heightmap.png")
    assert hm.mode.startswith("I;16") or hm.mode == "I"
    assert hm.size[0] in unreal.LANDSCAPE_SIZES and hm.size[0] == hm.size[1]
    info = json.loads((root / "map_info.json").read_text(encoding="utf-8"))
    s = info["landscape"]
    W = b.doc.size[0]
    assert s["resolution"] == hm.size[0]
    assert s["scale_x"] == pytest.approx(W * 100 / (hm.size[0] - 1), rel=1e-3)
    compile(next(root.glob("*.py")).read_text(encoding="utf-8"), "import_map.py", "exec")
    assert len(list((root / "weightmaps").glob("*.png"))) == len(b.doc.materials)


def test_unreal_landscape_math():
    s = unreal.landscape_settings(100, 100, 25.6, 1009)
    assert s["scale_z"] == pytest.approx(25.6 * 100 / 512)
    assert s["location_z_cm"] == pytest.approx(256 * s["scale_z"])
    assert s["scale_x"] == pytest.approx(100 * 100 / 1008, abs=1e-3)
    assert unreal.resolution_for(300) in unreal.LANDSCAPE_SIZES


def test_png16_round_trip(tmp_path):
    from forge_map.engines.common import png16

    a = (np.arange(12, dtype=np.uint16).reshape(3, 4) * 5000)
    png16(a).save(tmp_path / "h.png")
    back = np.array(Image.open(tmp_path / "h.png"))
    assert back.shape == (3, 4) and int(back.max()) == 55000


def test_png_header_is_16_bit(tmp_path):
    from forge_map.engines.common import png16

    png16(np.zeros((4, 4), np.uint16)).save(tmp_path / "z.png")
    raw = (tmp_path / "z.png").read_bytes()
    assert raw[24] == 16                                         # IHDR bit depth
    assert struct.unpack(">I", raw[16:20])[0] == 4


# ---------------------------------------------------------------- pipelines, exporters and HTTP

@pytest.fixture()
def project(tmp_path):
    from forge_core.project import ProjectRegistry

    reg = ProjectRegistry(tmp_path)
    return reg.create("demo", name="Demo")


def test_pipelines_and_exporters(project, tmp_path):
    from forge_core.export import run_export
    from forge_core.runner import run_pipeline

    p = project
    av = run_pipeline(p, "map.generate", {"template": "arena", "theme": "arid_desert", "size": 60, "resolution": 97,
                                         "render_size": 512, "prompt": "rocks and ruins"})
    assert av.kind == "map" and "ok" in av.extra["validation"]
    names = {f.path for f in av.files}
    assert {"map.json", "topdown.png", "base.png", "heightmap.png", "terrain.glb", "report.md"} <= names
    filled = run_pipeline(p, "map.fill", {"input_asset": av.ref, "prompt": "lamps along the roads, fog"})
    assert filled.slug == av.slug and filled.version == av.version + 1
    with pytest.raises(Exception):
        run_pipeline(p, "map.fill", {"input_asset": av.ref, "prompt": "xyzzy"})
    doc = json.loads(p.store.file_path(filled, next(f for f in filled.files if f.path == "map.json"))
                     .read_text(encoding="utf-8"))
    doc["objects"][0]["x"] = 10.0
    saved = run_pipeline(p, "map.build", {"input_asset": filled.ref, "doc": doc, "render_size": 256})
    assert saved.version == filled.version + 1
    for ex in ("map.godot", "map.unity", "map.unreal", "map.tiled"):
        files = run_export(p, saved.ref, ex, {"topdown_size": 256} if ex != "map.tiled" else {}, tmp_path / ex)
        assert files and all(f.exists() for f in files)


def test_http_routes(tmp_path):
    from forge_core.config import Settings
    from forge_core.server import create_app

    settings = Settings(projects_dir=tmp_path, comfy_url="http://127.0.0.1:1", host="127.0.0.1", port=0, web_dist=None)
    with TestClient(create_app(settings, isolate_jobs=False)) as c:
        c.post("/api/projects", json={"slug": "demo"})
        cat = c.get("/api/map/catalog").json()
        assert {t["id"] for t in cat["templates"]} >= {"moba", "island"}
        assert any(t["id"] == "gothic_victorian" for t in cat["themes"])
        assert c.get("/api/map/material/cobblestone.png?size=64").headers["content-type"] == "image/png"
        assert c.get("/api/map/material/nope.png").status_code == 404
        doc = c.post("/api/projects/demo/map/template", json={"template": "island", "size": 64, "resolution": 97}
                     ).json()["doc"]
        ev = c.post("/api/projects/demo/map/evaluate", json={"doc": doc, "size": 256}).json()
        assert ev["image"].startswith("data:image/png;base64,") and "report" in ev
        assert c.post("/api/projects/demo/map/evaluate", json={"doc": {"size": "bad"}}).status_code == 422
        r = c.post("/api/projects/demo/map/heights.png", json={"doc": doc})
        assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
        fp = c.post("/api/projects/demo/map/fill-plan", json={"doc": doc, "prompt": "pedras e flores"}).json()
        assert fp["plan"]["rules"] and len(fp["doc"]["scatter"]) > len(doc["scatter"])
        ap = c.post("/api/projects/demo/map/asset-plan", json={"doc": fp["doc"]}).json()
        assert ap["jobs"] and ap["souls"] is False
        res = c.post("/api/projects/demo/map/resolve", json={"refs": ["missing", "other:missing"]}).json()
        assert res == {"missing": None, "other:missing": None}
        assert c.post("/api/projects/nope/map/template", json={}).status_code == 404


def test_catalog_titles_have_pt_br():
    """The catalog's titles/descriptions are data passed to tr() by the server; every one needs a translation."""
    import json
    from pathlib import Path

    import forge_map
    from forge_map import fill, kinds, materials, templates, themes

    cat = json.loads((Path(forge_map.__file__).parent / "locales" / "pt-BR.json").read_text(encoding="utf-8"))
    texts = [t.title for t in templates.TEMPLATES.values()] + [t.description for t in templates.TEMPLATES.values()]
    for o in (o for t in templates.TEMPLATES.values() for o in t.options):
        texts += [o.title] + [c for c in o.choices.values() if not c.isdigit()]
    texts += [t.describe()["title"] for t in themes.THEMES.values()] + [t.describe()["description"] for t in themes.THEMES.values()]
    texts += [k.title for k in kinds.KINDS.values()] + [p.title for p in materials.PRESETS.values()]
    texts += [p.title for p in fill.PRESETS.values()]
    missing = [t for t in texts if t and t not in cat]
    assert not missing, missing
