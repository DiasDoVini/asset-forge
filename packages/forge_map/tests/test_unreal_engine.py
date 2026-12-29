"""The Unreal package and its import, checked without the engine and, when one is installed, inside it.

The test in the engine takes a few minutes and needs a graphics card. It runs only when asked for:
    FORGE_UNREAL_TEST=1 pytest packages/forge_map/tests/test_unreal_engine.py
with an Unreal 5.9 or newer known to the Epic launcher, or FORGE_UNREAL_EDITOR naming its folder.
"""
import json
import os
from pathlib import Path

import numpy as np
import pytest
import trimesh
from forge_map.build import build
from forge_map.doc import Material, Region
from forge_core.bridge import unreal_find
from forge_map.engines import unreal, unreal_run
from forge_map.engines.common import Package, volumes_for
from forge_map.engines.unreal_models import Models, read_model
from forge_map.outline import Body, Outline, Ring, body_of, contains, edge_distance, lines
from forge_map.templates import TemplateParams, generate
from PIL import Image


HOLED = Outline(shape="custom", rings=[
    Ring(points=[(0.05, 0.3), (0.35, 0.0), (0.7, 0.12), (1.0, 0.4), (0.85, 0.95), (0.5, 0.8), (0.2, 1.0)]),
    Ring(points=[(0.45, 0.4), (0.62, 0.45), (0.55, 0.6), (0.4, 0.55)], hole=True)])
SHAPES = {"circle": ("moba", 300, Outline(shape="circle"), None),
          "custom": ("open_world", 300, HOLED, Body(kind="floating")),
          "ring": ("open_world", 300, Outline(shape="ring", hole=0.4), Body(kind="block", thickness=40)),
          "cube": ("blank", 60, None, Body(kind="block", thickness=60)),
          "cylinder": ("island", 200, Outline(shape="circle"), Body(kind="block", thickness=100))}


def job_for(root: Path, data: dict, doc=None) -> dict:
    """What unreal_check.py looks for: the ground of the heightmap, the open cells and, of a shaped map, its edge."""
    ls = data["landscape"]
    heights = (np.asarray(Image.open(root / "heightmap.png")).astype(float) - 32768) * ls["scale_z"] / 128 + ls["location_z_cm"]
    closed = np.ones(heights.shape, bool)
    for x0, y0, x1, y1 in ls["hole_rects"]:
        closed[max(0, y0 - 2):y1 + 3, max(0, x0 - 2):x1 + 3] = False
    grid = np.linspace(3, ls["resolution"] - 4, 20).astype(int)
    job = {"package": str(root), "name": data["name"],
           "heights": [[x * ls["scale_x"], y * ls["scale_y"], heights[y, x]] for x in grid for y in grid if closed[y, x]],
           "open": [[(x0 + x1) / 2 * ls["scale_x"], (y0 + y1) / 2 * ls["scale_y"]] for x0, y0, x1, y1 in ls["hole_rects"] if x1 > x0 and y1 > y0]}
    if doc is None:
        return job
    b = build(doc)
    edge: dict[str, list] = {"inside": [], "outside": [], "walls": [], "bottom": []}
    for ring in lines(doc):
        after = np.roll(ring, -1, 0)
        side = np.hypot(*(after - ring).T)
        for s in (np.arange(60) + 0.37) / 60 * side.sum():         # off the middle, where a corner may be
            i = int(np.searchsorted(np.cumsum(side), s))
            u = (after[i] - ring[i]) / side[i]
            p, n = ring[i] + u * (s - side[:i].sum()), np.array([-u[1], u[0]])
            if not contains(doc, *(p + n * 0.4)):
                n = -n
            q, o = p + n * 0.4, p - n * 0.4
            if edge_distance(doc, *q) < 0.3 or edge_distance(doc, *o) > -0.3:      # a sharp corner
                continue
            z = b.height_at(*q) * 100
            edge["inside"].append([*(q * 100), z])
            edge["outside"].append([*(o * 100)])
            if body_of(doc).kind != "none":
                edge["walls"].append([*(o * 100), *((p + n * 2) * 100), min(z, b.height_at(*p) * 100) - 40])
    if body_of(doc).kind != "none":
        W, H = doc.size
        edge["bottom"] = [[x * 100, y * 100] for x in np.linspace(0, W, 12) for y in np.linspace(0, H, 12) if contains(doc, x, y, 1)]
    return {**job, "edge": edge}


def package(tmp_path: Path, template: str, size: float = 96, target: str = "auto", edit=None, **params):
    doc = generate(template, TemplateParams(size=size, seed=3, **params))
    doc.name = f"check_{template}"
    if edit:
        edit(doc)
    unreal.export(build(doc), tmp_path, target=target)
    root = tmp_path / f"{doc.name}_unreal"
    return root, json.loads((root / f"{doc.name}.mapdata.json").read_text(encoding="utf-8"))


def test_rectangles_cover_the_mask_exactly():
    rng = np.random.default_rng(2)
    mask = rng.random((40, 50)) > 0.7
    mask[10:20, 5:30] = True
    again = np.zeros_like(mask)
    for x0, y0, x1, y1 in unreal.rectangles(mask):
        assert not again[y0:y1 + 1, x0:x1 + 1].any()
        again[y0:y1 + 1, x0:x1 + 1] = True
    assert (again == mask).all()
    assert unreal.rectangles(np.pad(np.ones((3, 4), bool), 2)) == [[2, 2, 5, 4]]


@pytest.mark.parametrize("res", unreal.LANDSCAPE_SIZES)
def test_landscape_layout_makes_the_resolution(res):
    c = unreal.landscape_layout(res)
    assert c["components"] * c["sections"] * c["quads"] + 1 == res


def test_package_is_complete(tmp_path):
    root, data = package(tmp_path, "open_world", 256)
    files = [m["file"] for m in data["meshes"].values()] + [layer[k] for layer in data["layers"] for k in ("weightmap", "albedo", "normal")]
    files += [m[k] for m in data["materials"].values() for k in ("albedo", "normal", "orm", "emissive") if m.get(k)]
    assert files and not [f for f in files if not (root / f).is_file()]
    for m in data["meshes"].values():
        assert set(m["materials"]) <= set(data["materials"])
    for p in data["placements"]:
        assert p["mesh"] in data["meshes"] if p.get("mesh") else p["material"] in data["materials"]
    assert "__NAME__" not in (root / "import_map.py").read_text(encoding="utf-8")


def test_weights_add_up(tmp_path):
    root, data = package(tmp_path, "island")
    total = sum(np.asarray(Image.open(root / layer["weightmap"])).astype(int) for layer in data["layers"])
    assert abs(total - 255).max() <= len(data["layers"])


def test_vr_target_is_lighter(tmp_path):
    root, auto = package(tmp_path / "a", "vr_arena", 60)
    _, desktop = package(tmp_path / "b", "vr_arena", 60, target="desktop")
    assert (auto["target"], desktop["target"]) == ("vr", "desktop")
    assert auto["landscape"]["resolution"] <= desktop["landscape"]["resolution"]
    assert "ForwardShading" in (root / "README.md").read_text(encoding="utf-8")
    assert any(p.get("marker") == "player_start" for p in auto["placements"])


def test_lava_is_solid_and_glows(tmp_path):
    def lava(doc):
        doc.materials.append(Material(id="lava", preset="lava"))
        doc.regions.append(Region(kind="water", polygon=[(20, 20), (40, 20), (40, 40), (20, 40)], water_material="lava", water_opacity=1))

    _, data = package(tmp_path, "blank", edit=lava)
    pool = data["waters"][0]
    m = data["materials"][data["meshes"][pool["mesh"]]["materials"][0]]
    assert m["kind"] == "water" and m["blend"] == "opaque" and m["glow"] > 1 and not pool["collide"]


def test_model_of_several_nodes_stays_whole(tmp_path):
    """glTF files often have one node per part: every part comes, where its node puts it."""
    s = trimesh.Scene()
    s.add_geometry(trimesh.creation.box((1, 1, 1)), node_name="base", transform=trimesh.transformations.translation_matrix((0, 0.5, 0)))
    s.add_geometry(trimesh.creation.box((1, 2, 1)), node_name="top", transform=trimesh.transformations.translation_matrix((0, 2, 0)))
    path = tmp_path / "tower.glb"
    path.write_bytes(s.export(file_type="glb"))
    prims = read_model(path, Models(Package(None, tmp_path, "check")))
    v = np.concatenate([p.positions for p in prims])
    assert v[:, 1].min() == pytest.approx(0) and v[:, 1].max() == pytest.approx(3)


def test_outline_hides_the_landscape_and_the_strip_covers_the_cut(tmp_path):
    doc = generate("blank", TemplateParams(size=60, outline=Outline(shape="circle"), body=Body(kind="block", thickness=60)))
    b = build(doc)
    root, data = package(tmp_path, "blank", 60, outline=doc.outline, body=doc.body)
    n = data["landscape"]["resolution"]
    hidden = np.asarray(Image.open(root / "weightmaps" / "holes.png")) > 0
    at = np.linspace(0, 60, n)
    x, y = np.meshgrid(at, at)
    outside = np.hypot(x - 30, y - 30) > 30
    assert hidden[outside].all() and hidden.shape == (n, n)
    kinds = {v["kind"] for v in data["volumes"]}
    assert kinds == {"edge", "body"} and all(v["collide"] for v in data["volumes"])
    strip = next(v for v in volumes_for(b, n, grow=1) if v.kind == "edge").parts[0].vertices
    cell = 60 / (n - 1)
    r = np.hypot(strip[:, 0] - 30, strip[:, 2] - 30)
    assert r.max() < 30.01 and r.min() < 30 - 1.5 * cell                     # to the outline, and under the first shown cells
    shown = np.hypot(x - 30, y - 30)[~hidden]
    assert shown.max() < 30 and shown.max() > r.min()
    assert data["kill_z_cm"] < 0 and (root / "textures" / "ground.png").is_file()


def test_walls_show_the_cut_of_the_ground(tmp_path):
    """Topsoil at the surface: the first row of the picture is the top of the wall, and it is not a layer of the Landscape."""
    _, data = package(tmp_path, "blank", 60, body=Body(kind="block", thickness=60))
    wall = next(v for v in data["volumes"] if v["kind"] == "body")
    look = data["materials"][data["meshes"][wall["mesh"]]["materials"][0]]
    assert "earth_cut" in look["albedo"] and "earth_cut" in look["normal"]
    assert not any("earth_cut" in layer["id"] for layer in data["layers"])
    part = next(p for v in volumes_for(build(generate("blank", TemplateParams(size=60, body=Body(kind="block", thickness=60)))),
                                       data["landscape"]["resolution"], grow=1) for p in v.parts if p.material == "_earth_cut")
    y, v = part.vertices[:, 1], part.uv[:, 1]
    assert v[y > y.max() - 0.1].max() < 0.1 and v[y < y.min() + 0.1].min() > 0.8
    picture = np.asarray(Image.open(tmp_path / f"{data['name']}_unreal" / look["albedo"]).convert("L")).astype(float)
    assert picture[: len(picture) // 20].mean() < picture[len(picture) // 5: len(picture) // 2].mean()      # dark topsoil


def fake_engine(root: Path, minor: int) -> Path:
    exe = root / "Engine" / "Binaries" / "Win64" / "UnrealEditor-Cmd.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    (root / "Engine" / "Build").mkdir()
    (root / "Engine" / "Build" / "Build.version").write_text(json.dumps({"MajorVersion": 5, "MinorVersion": minor}))
    return exe


def test_finds_engines(tmp_path, monkeypatch):
    monkeypatch.delenv(unreal_run.ENV, raising=False)
    old, new, own = (fake_engine(tmp_path / n, m) for n, m in (("UE_5.4", 4), ("UE_5.10", 10), ("custom", 6)))
    known = [unreal_find.read_engine(tmp_path / n, "launcher") for n in ("UE_5.10", "UE_5.4")]
    monkeypatch.setattr(unreal_find, "engines", lambda: known)
    assert [e["cmd"] for e in unreal_run.engines()] == [str(new), str(old)]

    project = tmp_path / "Game.uproject"
    project.write_text('{"EngineAssociation": "5.4"}')
    assert unreal_run.engine_for(project) == old                 # the version of the project, not the newest
    project.write_text('{"EngineAssociation": "5.7"}')
    with pytest.raises(FileNotFoundError):
        unreal_run.engine_for(project)                           # another version would convert it
    project.write_text("{}")
    assert unreal_run.engine_for(project) == new

    monkeypatch.setenv(unreal_run.ENV, str(tmp_path / "custom"))
    assert unreal_run.engines()[0] == {"version": (5, 6), "cmd": str(own)}
    assert unreal_run.engine_for(project) == own


def test_runner_reads_the_report(tmp_path, monkeypatch):
    root, _ = package(tmp_path, "blank", 40)
    exe = fake_engine(tmp_path / "ue", 9)
    monkeypatch.setattr(unreal_find, "editor_command_lines", list)
    project = tmp_path / "Game"
    with pytest.raises(FileNotFoundError):
        unreal_run.import_package(root, project, engine=str(exe))
    project.mkdir()
    (project / "Game.uproject").write_text("{}")
    seen = {}

    def run(args, env, **_):
        seen["args"] = args
        Path(env["ASSET_FORGE_REPORT"]).write_text(json.dumps({"ok": True}))

    monkeypatch.setattr(unreal_run.subprocess, "run", run)
    assert unreal_run.import_package(root, project, engine=str(exe)) == {"ok": True}
    assert seen["args"][0] == str(exe) and any(a.startswith("-ExecutePythonScript=") for a in seen["args"])
    monkeypatch.setattr(unreal_run.subprocess, "run", lambda *a, **k: None)
    with pytest.raises(RuntimeError):
        unreal_run.import_package(root, project, engine=str(exe))
    with pytest.raises(FileNotFoundError):
        unreal_run.import_package(tmp_path, project, engine=str(exe))
    monkeypatch.setattr(unreal_find, "editor_command_lines", lambda: [f'UnrealEditor.exe "{project / "Game.uproject"}"'])
    with pytest.raises(RuntimeError, match="open in Unreal"):
        unreal_run.import_package(root, project, engine=str(exe))


# ---------------------------------------------------------------- in the engine

def installed() -> str | None:
    if not os.environ.get("FORGE_UNREAL_TEST"):
        return None
    return next((e["cmd"] for e in unreal_run.engines() if e["version"] >= (5, 9)), None)


@pytest.mark.skipif(installed() is None, reason="set FORGE_UNREAL_TEST=1 with Unreal 5.9 or newer installed")
@pytest.mark.parametrize("template,size", [("open_world", 256), ("moba", 120), ("dungeon", 96), ("vr_arena", 48)])
def test_level_matches_the_map(tmp_path, template, size):
    root, data = package(tmp_path, template, size)
    project = tmp_path / "Check"
    project.mkdir()
    (project / "Check.uproject").write_text('{"FileVersion": 3}')
    report = unreal_run.import_package(root, project)
    assert report["ok"], report["errors"]

    check(tmp_path, project, job_for(root, data))


@pytest.mark.skipif(installed() is None, reason="set FORGE_UNREAL_TEST=1 with Unreal 5.9 or newer installed")
@pytest.mark.parametrize("shape", list(SHAPES))
def test_shaped_level_ends_at_the_outline(tmp_path, shape):
    template, size, outline, body = SHAPES[shape]
    docs = []
    root, data = package(tmp_path, template, size, edit=docs.append, outline=outline, body=body)
    project = tmp_path / "Check"
    project.mkdir()
    (project / "Check.uproject").write_text('{"FileVersion": 3}')
    report = unreal_run.import_package(root, project)
    assert report["ok"], report["errors"]
    check(tmp_path, project, job_for(root, data, docs[0]))


def check(tmp_path, project, job_data):
    job = tmp_path / "check.json"
    job.write_text(json.dumps(job_data, default=float))
    log = unreal_run.run_script(Path(__file__).with_name("unreal_check.py"), project / "Check.uproject", installed(), env={"ASSET_FORGE_CHECK": str(job)})
    answer = json.loads(job.read_text())
    assert "failures" in answer, "the engine closed early: " + log[-3000:]
    assert answer["failures"] == []
