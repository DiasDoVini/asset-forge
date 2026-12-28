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
from forge_map.engines import unreal, unreal_run
from forge_map.engines.common import Package
from forge_map.engines.unreal_models import Models, read_model
from forge_map.templates import TemplateParams, generate
from PIL import Image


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
    dat = tmp_path / "LauncherInstalled.dat"
    dat.write_text(json.dumps({"InstallationList": [
        {"AppName": "UE_5.4", "InstallLocation": str(tmp_path / "UE_5.4")}, {"AppName": "UE_5.10", "InstallLocation": str(tmp_path / "UE_5.10")},
        {"AppName": "SomeGame", "InstallLocation": str(tmp_path)}, {"AppName": "UE_5.3", "InstallLocation": str(tmp_path / "gone")}]}))
    assert [e["cmd"] for e in unreal_run.engines(dat)] == [str(new), str(old)]
    monkeypatch.setenv(unreal_run.ENV, str(tmp_path / "custom"))
    assert unreal_run.engines(dat)[0] == {"version": (5, 6), "cmd": str(own)}
    assert unreal_run.engines(tmp_path / "missing.dat") == [{"version": (5, 6), "cmd": str(own)}]


def test_runner_reads_the_report(tmp_path, monkeypatch):
    root, _ = package(tmp_path, "blank", 40)
    exe = fake_engine(tmp_path / "ue", 9)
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

    ls = data["landscape"]
    heights = (np.asarray(Image.open(root / "heightmap.png")).astype(float) - 32768) * ls["scale_z"] / 128 + ls["location_z_cm"]
    closed = np.ones(heights.shape, bool)
    for x0, y0, x1, y1 in ls["hole_rects"]:
        closed[max(0, y0 - 2):y1 + 3, max(0, x0 - 2):x1 + 3] = False
    grid = np.linspace(3, ls["resolution"] - 4, 20).astype(int)
    job = tmp_path / "check.json"
    job.write_text(json.dumps({
        "package": str(root), "name": data["name"],
        "heights": [[x * ls["scale_x"], y * ls["scale_y"], heights[y, x]] for x in grid for y in grid if closed[y, x]],
        "open": [[(x0 + x1) / 2 * ls["scale_x"], (y0 + y1) / 2 * ls["scale_y"]] for x0, y0, x1, y1 in ls["hole_rects"] if x1 > x0 and y1 > y0]}))
    log = unreal_run.run_script(Path(__file__).with_name("unreal_check.py"), project / "Check.uproject", installed(), env={"ASSET_FORGE_CHECK": str(job)})
    answer = json.loads(job.read_text())
    assert "failures" in answer, "the engine closed early: " + log[-3000:]
    assert answer["failures"] == []
