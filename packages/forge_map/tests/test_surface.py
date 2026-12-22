"""HD terrain surface: splat maps, seamless material maps, the live /map/surface route and the version outputs."""
import base64
import io

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from forge_map import materials, surface
from forge_map.templates import TemplateParams, generate
from forge_map.terrain import evaluate


def _doc():
    return generate("moba", TemplateParams(size=64, seed=2, theme="gothic_victorian", resolution=129))


def test_splat_pages_sum_to_255_and_follow_material_order():
    d = _doc()
    hm, g = evaluate(d)
    w = materials.weights(d, hm, g)
    pages = surface.splat_images(w)
    assert len(pages) == -(-len(d.materials) // 4)
    total = sum(np.asarray(p).astype(int).sum(-1) for p in pages)
    assert total.min() == 255 and total.max() == 255
    # the dominant material of a pixel has the largest value of all channels, at its own slot
    dom = materials.dominant(w)
    r, c = dom.shape[0] // 2, dom.shape[1] // 2
    page, ch = surface.splat_slot(int(dom[r, c]))
    assert np.asarray(pages[page])[r, c, ch] == max(np.asarray(p)[r, c].max() for p in pages)
    small = surface.splat_images(w, max_side=32)
    assert max(small[0].size) == 32


def test_procedural_maps_are_hd_and_tile_seamlessly():
    d = _doc()
    for m in d.materials[:4]:
        mm = surface.material_maps(m, None, seed=d.seed)
        assert mm.albedo.size == (1024, 1024) and mm.normal.size == (1024, 1024) and mm.source == "procedural"
        a = np.asarray(mm.albedo).astype(float)
        edge = np.abs(a[:, 0] - a[:, -1]).mean()
        inner = np.abs(a[:, 511] - a[:, 512]).mean()
        assert edge <= inner * 1.6 + 2, (m.id, edge, inner)


def test_normal_map_convention_and_directx_flip():
    ramp = np.linspace(0, 255, 64).astype(np.uint8)
    horiz = Image.fromarray(np.tile(ramp, (64, 1)), "L")              # brighter to the right
    gl = np.asarray(surface.normal_from_albedo(horiz, blur=0)).astype(int)
    dx = np.asarray(surface.normal_from_albedo(horiz, blur=0, directx=True)).astype(int)
    assert gl[32, 32, 0] < 128                                        # rising to +x: the normal leans to -x
    assert abs(gl[32, 32, 1] - 128) <= 1 and gl[32, 32, 2] > 200
    assert (gl[..., 0] == dx[..., 0]).all()
    vert = Image.fromarray(np.tile(ramp[:, None], (1, 64)), "L")      # brighter downwards
    g2 = np.asarray(surface.normal_from_albedo(vert, 40, blur=0)).astype(int)
    d2 = np.asarray(surface.normal_from_albedo(vert, 40, blur=0, directx=True)).astype(int)
    assert g2[32, 32, 1] > 128 and d2[32, 32, 1] < 128


def test_asset_texture_uses_sibling_normal(tmp_path):
    d = _doc()
    folder = tmp_path / "mat"
    folder.mkdir()
    Image.new("RGB", (4096, 4096), (90, 80, 70)).save(folder / "albedo.png")
    Image.new("RGB", (64, 64), (10, 200, 250)).save(folder / "normal.png")
    m = d.materials[0].model_copy(update={"texture": "some-texture"})
    mm = surface.material_maps(m, lambda ref: folder / "albedo.png", max_side=2048)
    assert mm.source == "asset" and mm.albedo.size == (2048, 2048) and mm.normal.size == (2048, 2048)
    assert mm.normal.getpixel((5, 5)) == (10, 200, 250)
    flipped = surface.material_maps(m, lambda ref: folder / "albedo.png", max_side=256, directx=True)
    assert flipped.normal.getpixel((5, 5)) == (10, 55, 250)


def test_surface_routes(tmp_path):
    from forge_core.config import Settings
    from forge_core.server import create_app

    settings = Settings(projects_dir=tmp_path, comfy_url="http://127.0.0.1:1", host="127.0.0.1", port=0, web_dist=None)
    with TestClient(create_app(settings, isolate_jobs=False)) as c:
        c.post("/api/projects", json={"slug": "demo"})
        doc = _doc().model_dump(mode="json")
        s = c.post("/api/projects/demo/map/surface", json={"doc": doc, "splat_size": 64, "texture_size": 256}).json()
        assert len(s["splat"]) == -(-len(doc["materials"]) // 4) and s["splat"][0].startswith("data:application/octet-stream;base64,")
        raw = base64.b64decode(s["splat"][0].split(",", 1)[1])
        assert len(raw) == s["splat_width"] * s["splat_height"] * 4
        m = s["materials"][1]
        assert m["splat"] == [0, 1] and m["tiling"] == doc["materials"][1]["tiling"]
        r = c.get(m["albedo_url"])
        assert r.status_code == 200 and Image.open(io.BytesIO(r.content)).size == (256, 256)
        n = c.get(m["normal_url"])
        assert n.status_code == 200 and n.content != r.content
        assert c.get("/api/projects/demo/map/material.png?preset=nope&size=64").status_code == 200   # falls back
        assert c.post("/api/projects/demo/map/surface", json={"doc": {"size": "bad"}}).status_code == 422
        hb = c.post("/api/projects/demo/map/heights.bin", json={"doc": doc})
        rows, cols = int(hb.headers["x-rows"]), int(hb.headers["x-cols"])
        arr = np.frombuffer(hb.content, "<f4")
        assert arr.size == rows * cols and 0 <= arr.min() <= arr.max() <= doc["terrain"]["height_scale"] + 1e-3


def test_version_writes_surface(tmp_path):
    from forge_core.project import ProjectRegistry
    from forge_core.runner import run_pipeline

    proj = ProjectRegistry(tmp_path).create("demo")
    av = run_pipeline(proj, "map.build", {"doc": _doc().model_dump(mode="json")}, asset="m", name="Arena")
    srf = av.extra["map"]["surface"]
    vdir = proj.store.version_dir("m", av.version)
    assert srf["splat"] and all((vdir / s).exists() for s in srf["splat"])
    first = srf["materials"][0]
    assert (vdir / first["albedo"]).exists() and (vdir / first["normal"]).exists()
    assert first["size"] == [1024, 1024] and first["source"] == "procedural"
    # a rebuild of the same asset keeps its name
    av2 = run_pipeline(proj, "map.build", {"input_asset": av.ref, "doc": _doc().model_dump(mode="json")})
    assert av2.slug == "m" and av2.version == av.version + 1 and av2.name == "Arena"
