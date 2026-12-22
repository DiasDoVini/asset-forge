"""Levels of detail of the models a map uses: generator, cache, API route and engine packages."""
import json
import time

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient
from PIL import Image

pytest.importorskip("forge_3d")

from forge_3d.geometry.io import load_mesh, save_mesh
from forge_3d.geometry.simplify import simplify
from forge_map import lods
from forge_map.assets import AssetResolver
from forge_map.build import build
from forge_map.doc import MapObject
from forge_map.engines import unity, unreal
from forge_map.templates import TemplateParams, generate


def _model():
    """A textured ball, red on top and blue below, of 5120 faces."""
    m = trimesh.creation.icosphere(subdivisions=4, radius=1.0)
    m.apply_translation([0, 1, 0])
    uv = np.stack([np.full(len(m.vertices), 0.5), np.clip(m.vertices[:, 1] / 2, 0, 1)], 1)
    im = np.zeros((64, 64, 3), np.uint8)
    im[:32] = (220, 20, 20)
    im[32:] = (20, 20, 220)
    m.visual = trimesh.visual.TextureVisuals(uv=uv, material=trimesh.visual.material.PBRMaterial(
        baseColorTexture=Image.fromarray(im), metallicFactor=0.0, roughnessFactor=0.8))
    return m


@pytest.fixture
def project(tmp_path):
    from forge_core.project import ProjectRegistry

    p = ProjectRegistry(tmp_path).create("demo")
    save_mesh(_model(), tmp_path / "ball.glb")
    p.store.import_file(tmp_path / "ball.glb", slug="ball")
    return p


def test_generator_reduces_faces_and_keeps_the_look(tmp_path):
    from forge_3d.geometry.lod import main

    save_mesh(_model(), tmp_path / "m.glb")
    assert main([str(tmp_path / "m.glb"), f"{tmp_path / 'a.glb'}:1000:256", f"{tmp_path / 'b.glb'}:300:128"]) == 0
    for name, faces, side in (("a.glb", 1000, 256), ("b.glb", 300, 128)):
        low = load_mesh(tmp_path / name)
        assert faces * 0.8 <= len(low.faces) <= faces
        assert np.allclose(low.extents, 2.0, atol=0.1)
        tex = low.visual.material.baseColorTexture
        assert max(tex.size) == side
        colors = trimesh.visual.color.uv_to_color(low.visual.uv, tex).astype(int)
        top, bottom = colors[low.vertices[:, 1] > 1.4], colors[low.vertices[:, 1] < 0.6]
        assert (top[:, 0] > 150).all() and (bottom[:, 2] > 150).all()
    assert lods.glb_faces(tmp_path / "m.glb") == 5120


def test_simplify_survives_flat_and_repeated_faces():
    m = trimesh.creation.icosphere(subdivisions=4)
    bad = np.vstack([m.faces, m.faces[:60], np.repeat(m.faces[:20, :1], 3, 1)])
    out = simplify(trimesh.Trimesh(m.vertices, bad, process=False), target_faces=600, planar=False)
    assert 400 <= len(out.faces) <= 600


def test_levels_are_cached_outside_the_asset(project):
    a = AssetResolver(project).resolve("ball")
    before = sorted(f.name for f in a.mesh.parent.iterdir())
    files = lods.ensure(a, project.root.parent)
    assert [lods.glb_faces(f) for f in files] == pytest.approx([1536, 512], rel=0.1)
    assert all(".forge" in f.parts for f in files) and sorted(f.name for f in a.mesh.parent.iterdir()) == before
    stamp = files[0].stat().st_mtime_ns
    assert lods.ensure(a, project.root.parent) == files and files[0].stat().st_mtime_ns == stamp


def _resolve_when_ready(c, ref):
    for _ in range(300):
        info = c.post("/api/projects/demo/map/resolve", json={"refs": [ref]}).json()[ref]
        if not info["lods_pending"]:
            return info
        time.sleep(0.2)
    raise AssertionError("the levels were never ready")


def test_route_makes_levels_in_the_background(project, monkeypatch):
    from forge_core.config import Settings
    from forge_core.server import create_app

    settings = Settings(projects_dir=project.root.parent, comfy_url="http://127.0.0.1:1", host="127.0.0.1", port=0, web_dist=None)
    full = AssetResolver(project).resolve("ball").mesh.read_bytes()
    with TestClient(create_app(settings, isolate_jobs=False)) as c:
        first = c.post("/api/projects/demo/map/resolve", json={"refs": ["ball", "nope"]}).json()
        assert first["nope"] is None and first["ball"]["lods_pending"] and first["ball"]["lod_urls"] == []
        info = _resolve_when_ready(c, "ball")
        assert len(info["lod_urls"]) == 2
        r = c.get(info["lod_urls"][1])
        assert r.status_code == 200 and len(r.content) < len(full) and "immutable" in r.headers["cache-control"]
        assert c.get("/api/projects/demo/map/lod.glb?ref=nope&level=1").status_code == 404

        # a reduction that fails is remembered, and the model itself is used
        for f in (project.root / ".forge" / "lods").iterdir():
            f.unlink()
        monkeypatch.setattr(lods.sys, "executable", "no-such-python")
        assert _resolve_when_ready(c, "ball")["lod_urls"] == []
        assert list((project.root / ".forge" / "lods").glob("*.failed"))
        assert c.get("/api/projects/demo/map/lod.glb?ref=ball&level=1").content == full


def test_engine_packages(project, tmp_path):
    d = generate("moba", TemplateParams(size=64, seed=2, theme="gothic_victorian", resolution=129))
    d.scatter = []
    d.objects = [MapObject(id="o", kind="statue", x=20, y=20, asset="ball"), MapObject(id="p", kind="rock", x=30, y=20)]
    b = build(d, AssetResolver(project))
    files = unity.export(b, tmp_path / "u", include_nav=False, texture_size=256)
    root = next(f for f in files if f.name.endswith(".mapdata.json"))
    data = json.loads(root.read_text(encoding="utf-8"))
    ball, rock = data["placements"]
    assert len(ball["lods"]) == 2 and all((root.parent / x).exists() for x in ball["lods"]) and rock["lods"] == []
    assert len(data["lod_heights"]) == 3 and "LODGroup" in next(f for f in files if f.suffix == ".cs").read_text(encoding="utf-8")
    off = unity.export(b, tmp_path / "u2", include_nav=False, texture_size=256, include_lods=False)
    assert not [f for f in off if "_lod" in f.name]
    ue = unreal.export(b, tmp_path / "ue", include_nav=False, texture_size=256)
    assert json.loads(next(f for f in ue if f.name.endswith(".mapdata.json")).read_text(encoding="utf-8"))["lods"] == [[0.3, 0.3], [0.1, 0.1]]
    compile(next(f for f in ue if f.name == "import_map.py").read_text(encoding="utf-8"), "import_map.py", "exec")
