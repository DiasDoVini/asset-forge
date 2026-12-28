"""Asset library: the sources are played by library_mock on this computer, nothing comes from the internet."""
import hashlib
import io
import json
import re
import sys
import threading
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import library_mock as lm  # noqa: E402

from forge_core.config import Settings, get_settings  # noqa: E402
from forge_core.export import run_export  # noqa: E402
from forge_core.library import archive, curated, gltf, hdr, licenses, net, packs, register, service  # noqa: E402
from forge_core.library.model import RemoteFile  # noqa: E402
from forge_core.pipeline import Cancelled  # noqa: E402
from forge_core.project import Project  # noqa: E402
from forge_core.runner import run_pipeline  # noqa: E402


@pytest.fixture
def mock(tmp_path, monkeypatch):
    m = lm.Mock().start()
    monkeypatch.setenv("FORGE_LANG", "en")
    monkeypatch.setenv("FORGE_PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setenv(net.CACHE_DIR, str(tmp_path / "cache"))
    monkeypatch.setenv(net.MIRROR, m.url())
    get_settings.cache_clear()
    yield m
    m.stop()
    get_settings.cache_clear()


@pytest.fixture
def project(tmp_path, mock):
    return Project.create(tmp_path / "projects" / "demo", name="Demo")


def add(project, item, **kw):
    return run_pipeline(project, "library.add", {"item": item, **kw})


# ---------------------------------------------------------------- network

@pytest.mark.parametrize("url", ["http://dl.polyhaven.org/x", "https://evil.example/x", "https://dl.polyhaven.org.evil.example/x",
                                 "https://u:p@dl.polyhaven.org/x", "https://dl.polyhaven.org:8443/x", "file:///etc/passwd"])
def test_only_the_sources(mock, url):
    with pytest.raises(net.LibraryError):
        net.fetch(RemoteFile(url, "x"))
    assert mock.hits == []


def test_mirror_is_only_for_this_computer(mock, monkeypatch):
    monkeypatch.setenv(net.MIRROR, "http://example.com")
    with pytest.raises(net.LibraryError):
        net.check("https://dl.polyhaven.org/x")


def test_redirect_to_another_host_is_refused(mock, monkeypatch):
    monkeypatch.setattr(mock, "answer", lambda *a: ("redirect", "https://evil.example/file.zip"))
    with pytest.raises(net.LibraryError):
        net.fetch(RemoteFile("https://ambientcg.com/get?file=a.zip", "a.zip"))
    assert len(mock.hits) == 1


def test_resume_hash_size_and_cache(mock, monkeypatch):
    full = "/dl.polyhaven.org/big.bin"
    data = mock.files[full]
    f = RemoteFile("https://dl.polyhaven.org/big.bin", "big.bin", len(data), "md5:" + hashlib.md5(data).hexdigest())
    mock.cut[full] = 600_000                                # the connection drops, once
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    got = net.fetch(f)
    assert got.read_bytes() == data and mock.ranges == ["bytes=524288-"]
    n = len(mock.hits)
    assert net.fetch(f) == got and len(mock.hits) == n      # from the cache
    wrong = RemoteFile(f.url, f.path, f.size, "md5:" + "0" * 32)
    with pytest.raises(net.LibraryError, match="hash"):
        net.fetch(wrong)
    assert not list(net.cached_path(wrong).parent.glob("*"))
    with pytest.raises(net.LibraryError, match="larger"):
        net.fetch(RemoteFile(f.url, f.path, f.size - 10))


def test_cancel(mock):
    f = service.item("polyhaven:clear_sky").variant().files[0]
    with pytest.raises(net.Interrupted):
        net.fetch_all((f,), cancelled=lambda: True)


def test_old_metadata_is_better_than_nothing(mock):
    service.search("barrel")
    for p in (net.cache_dir() / "meta").glob("*"):
        import os
        os.utime(p, (1, 1))
    mock.broken = {"api.polyhaven.com"}
    assert service.search("barrel", source="polyhaven")["items"]


# ---------------------------------------------------------------- zips

def test_zip_slip_and_junk(tmp_path):
    z = tmp_path / "bad.zip"
    with zipfile.ZipFile(z, "w") as f:
        for name in ("../out.png", "/abs.png", "a/../../b.png", "C:/x.png", "ok/a.png", "run.exe", "s.py", "aux.png", "OK/A.png", "__MACOSX/a.png"):
            f.writestr(name, b"1")
        link = zipfile.ZipInfo("link.png")
        link.external_attr = 0o120777 << 16
        f.writestr(link, "/etc/passwd")
    out = archive.extract(z, tmp_path / "in" / "here")
    assert [p.name for p in out] == ["a.png"]
    assert sorted(p.name for p in tmp_path.rglob("*.png")) == ["a.png"]


def test_zip_bomb(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "MAX_TOTAL", 1000)
    z = tmp_path / "big.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        f.writestr("a.png", b"0" * 5000)
    with pytest.raises(ValueError):
        archive.extract(z, tmp_path / "out")


# ---------------------------------------------------------------- search

def test_search_every_source(mock):
    r = service.search("barrel")
    assert {i["id"] for i in r["items"]} == {"polyhaven:Barrel_01", "kaykit:dungeon/barrel_large"} and not r["errors"]
    barrel = next(i for i in r["items"] if i["provider"] == "polyhaven")
    assert barrel["author"] == "Jorge Camacho" and barrel["license"]["id"] == "cc0" and barrel["thumb"] == "/api/library/thumb/polyhaven:Barrel_01"
    assert not any("dl.polyhaven" in h or "raw." in h for h in mock.hits)       # searching downloads no file


def test_portuguese_and_filters(mock):
    assert {i["id"] for i in service.search("barril")["items"]} == {"polyhaven:Barrel_01", "kaykit:dungeon/barrel_large"}
    assert [i["id"] for i in service.search("grama", type="material")["items"]] == ["ambientcg:Grass005"]
    assert {i["provider"] for i in service.search(style="lowpoly")["items"]} == {"kaykit"}
    assert service.search(use="noncommercial")["items"] == []
    assert {i["type"] for i in service.search(type="hdri")["items"]} == {"hdri"}


def test_a_source_that_fails_does_not_stop_the_others(mock):
    mock.broken = {"ambientcg.com"}
    r = service.search("sky")
    assert list(r["errors"]) == ["ambientcg"] and r["items"]


def test_collections_point_to_known_things(mock):
    from forge_core.library.kaykit import PACKS
    from forge_core.library.polyhaven import COLLECTIONS

    for c in curated.COLLECTIONS.values():
        assert c.cover.split(":")[0] in service.PROVIDERS and c.style_prompt
        for pid, q in c.parts:
            assert pid in service.PROVIDERS and (not q.group or q.group in (PACKS if pid == "kaykit" else COLLECTIONS))
    assert "kaykit:dungeon" in {i["id"] for i in service.search(collection="lowpoly-fantasy")["items"]}
    assert [i["id"] for i in service.search(collection="realistic-urban", type="material")["items"]] == ["polyhaven:brick_wall_001"]


def test_unknown_items(mock):
    for bad in ("nowhere:x", "polyhaven:../../x", "polyhaven:none", "ambientcg:Nothing1", "kaykit:none", "kaykit:dungeon/none", "x"):
        with pytest.raises(KeyError):
            service.item(bad)


# ---------------------------------------------------------------- adding

def test_add_model(project):
    av = add(project, "polyhaven:Barrel_01")
    assert (av.modality, av.kind, av.name) == ("3d", "mesh", "Barrel 01")
    glb = project.store.file_path(av, av.primary()).read_bytes()
    n = int.from_bytes(glb[12:16], "little")
    doc = json.loads(glb[20:20 + n])
    assert glb[:4] == b"glTF" and "uri" not in doc["images"][0] and "uri" not in doc["buffers"][0]
    o = av.extra["origin"]
    assert (o["provider"], o["license"], o["variant"], o["url"]) == ("polyhaven", "cc0", "1k", "https://polyhaven.com/a/Barrel_01")
    assert len(o["files"]) == 3 and re.match(r"\d{4}-\d\d-\d\d$", o["retrieved"])
    assert av.preview() is not None


@pytest.mark.parametrize("item", ["polyhaven:brick_wall_001", "ambientcg:Grass005"])
def test_add_material(project, item):
    av = add(project, item)
    names = {f.path for f in av.files}
    assert (av.modality, av.kind) == ("2d", "image") and av.primary().path == "albedo.png"
    assert {"albedo.png", "normal.png", "roughness.png", "ao.png", "height.png", "preview.png", "material.json"} <= names
    assert av.extra["material"]["normal_format"] == "opengl"


def test_add_skies(project):
    av = add(project, "polyhaven:clear_sky")
    assert (av.modality, av.kind, av.primary().path) == ("3d", "hdri", "sky.hdr") and av.preview().path == "preview.png"
    av = add(project, "ambientcg:EveningSkyHDRI049B")
    assert av.primary().path == "sky.exr" and av.preview().path == "preview.png"


def test_add_one_piece_and_a_pack(project):
    av = add(project, "kaykit:dungeon/chest")
    assert av.extra["origin"]["author"] == "Kay Lousberg" and av.kind == "mesh"
    pack = add(project, "kaykit:dungeon")
    items = [project.store.get(r) for r in pack.extra["pack"]["items"]]
    assert {i.name for i in items} == {"Chest", "Barrel large"} and all(i.kind == "mesh" and i.extra["origin"]["license"] == "cc0" for i in items)
    assert project.store.get_meta(items[0].slug).folder == "Library/KayKit Dungeon Remastered"


def test_wrong_variant(project):
    with pytest.raises(ValueError, match="Available: 1k"):
        add(project, "polyhaven:Barrel_01", variant="99k")
    assert project.store.slugs() == []


def test_cancelled_pack_leaves_nothing(project):
    ev = threading.Event()

    def on(v, m):
        if m and "2/2" in m:
            ev.set()

    with pytest.raises(Cancelled):
        run_pipeline(project, "library.add", {"item": "kaykit:dungeon"}, on_progress=on, cancel=ev)
    assert [a.slug for a in project.store.latest()] == []


# ---------------------------------------------------------------- packs downloaded by hand

def kit_zip(path, license_text=lm.KENNEY_LICENSE, extra=()):
    doc, blob = lm.cube_gltf("Textures/colormap.png", "bed.bin")
    files = {"License.txt": license_text, "Models/GLTF format/bed.gltf": doc, "Models/GLTF format/bed.bin": blob,
             "Models/GLTF format/Textures/colormap.png": lm.png(), "Models/OBJ format/bed.obj": b"v 0 0 0", "Models/FBX format/bed.fbx": b"x",
             "Previews/bed.png": lm.png((10, 200, 10)), "Preview.png": lm.png(), **dict(extra)}
    path.write_bytes(lm.zipped(files))
    return path


def test_recognise_kenney(project, tmp_path):
    z = kit_zip(tmp_path / "kenney_furniture-kit.zip")
    guess, found = packs.inspect(z)
    assert (guess.source, guess.title, guess.author, guess.license) == ("kenney", "Furniture Kit", "Kenney", "cc0")
    assert found.models == ["Models/GLTF format/bed.gltf"]
    av = run_pipeline(project, "library.import_pack", {"file": str(z)})
    (bed,) = [project.store.get(r) for r in av.extra["pack"]["items"]]
    assert bed.kind == "mesh" and bed.extra["origin"]["piece"] == "bed" and project.store.get_meta(bed.slug).folder == "Library/Furniture Kit"


@pytest.mark.parametrize("text,expected", [
    ("License: (Creative Commons Zero, CC0)", "cc0"), ("Licensed under CC-BY 4.0", "cc-by-4.0"), ("http://creativecommons.org/licenses/by/3.0/", "cc-by-3.0"),
    ("https://creativecommons.org/licenses/by-nc/4.0/", "cc-by-nc-4.0"), ("CC BY-SA 3.0", "cc-by-sa-3.0"), ("Quaternius Asset License (QAL)", "qal"), ("hello", "")])
def test_license_text(text, expected):
    assert licenses.from_text(text) == expected


def test_classify():
    c = packs.classify(["Grass005_1K-JPG_Color.jpg", "Grass005_1K-JPG_NormalGL.jpg", "Grass005_1K-JPG_NormalDX.jpg", "Grass005_1K-JPG_Roughness.jpg", "Grass005.png"])
    assert set(c.materials["Grass005_1K-JPG"]) == {"albedo", "normal", "normal_dx", "roughness"} and not c.images
    c = packs.classify(["PNG/Default/tile_01.png", "PNG/Retina/tile_01.png", "Audio/hit.ogg", "Audio/hit.wav", "Preview.png"])
    assert c.images == ["PNG/Default/tile_01.png"] and c.sounds == ["Audio/hit.wav"]
    c = packs.classify(["wood_box_diff_2k.jpg", "wood_box_nor_gl_2k.jpg"])
    assert set(c.materials["wood_box"]) == {"albedo", "normal"}


def test_import_images_with_a_chosen_license(project, tmp_path):
    z = tmp_path / "sprites.zip"
    z.write_bytes(lm.zipped({"a_hero.png": lm.png(size=(32, 32)), "b_tree.png": lm.png(size=(32, 32))}))
    av = run_pipeline(project, "library.import_pack", {"file": str(z), "license": "cc-by-nc-4.0", "author": "Someone", "match": "hero", "title": "Sprites"})
    assert len(av.extra["pack"]["items"]) == 1
    r = register.report(project)
    assert r["counts"]["noncommercial"] == 2 and any("commercial" in w for w in r["warnings"])


# ---------------------------------------------------------------- register and credits

def test_register_follows_the_lineage(project, tmp_path):
    barrel = add(project, "polyhaven:Barrel_01")
    img = tmp_path / "mine.png"
    img.write_bytes(lm.png())
    mine = project.store.import_file(img, slug="mine", modality="2d", kind="image")
    child = project.store.import_file(img, slug="child", modality="2d", kind="image", parent=barrel.ref)
    n, d = project.store.reserve_version("level")
    (d / "map.json").write_text(json.dumps({"layers": [{"objects": [{"asset": barrel.slug}, {"asset": "gone"}]}], "materials": [{"texture": f"demo:{child.slug}"}]}))
    level = project.store.finalize("level", n, [(d / "map.json", "primary", None)], modality="map", kind="map", name="Level")
    rows = {r["slug"]: r for r in register.report(project)["assets"]}
    assert rows["mine"]["flags"] == ["unknown"]
    assert rows["child"]["sources"][0]["title"] == "Barrel 01" and not rows["child"]["own"]
    assert [s["title"] for s in rows["level"]["sources"]] == ["Barrel 01"]
    register.set_source(project, mine.ref, "Old map", "Ana", "cc-by-4.0", "https://example.com/map")
    rows = {r["slug"]: r for r in register.report(project)["assets"]}
    assert rows["mine"]["flags"] == ["credit"]
    text = register.project_credits(project)
    assert text.index("Attribution required") < text.index('"Old map" by Ana, licensed under CC BY 4.0') < text.index("Barrel 01")
    assert text.count("Barrel 01") == 1
    with pytest.raises(ValueError):
        register.set_source(project, barrel.ref, "x", "y", "own")
    assert register.asset_credits(project, level).count("Jorge Camacho") == 1


def test_register_ai_models(project, tmp_path):
    img = tmp_path / "x.png"
    img.write_bytes(lm.png())
    for slug, model in (("free", "z_image_turbo"), ("nc", "qwen-image-2.1")):
        n, d = project.store.reserve_version(slug)
        (d / "image.png").write_bytes(img.read_bytes())
        project.store.finalize(slug, n, [(d / "image.png", "primary", None)], modality="2d", kind="image", name=slug, pipeline="2d.text2d", extra={"model": model})
    rows = {r["slug"]: r for r in register.report(project)["assets"]}
    assert rows["free"]["ai"][0]["use"] == "open" and rows["free"]["flags"] == []
    assert "noncommercial" in rows["nc"]["flags"]


def test_exports_carry_the_credits(project, tmp_path):
    mat = add(project, "polyhaven:brick_wall_001")
    for engine, inside in (("unreal", "import_unreal.py"), ("unity", ".cs"), ("godot", ".tres")):
        (z,) = run_export(project, mat.ref, "library.material", {"engine": engine}, tmp_path / engine)
        names = zipfile.ZipFile(z).namelist()
        assert "THIRD_PARTY.md" in names and any(n.endswith(inside) for n in names)
        texts = [zipfile.ZipFile(z).read(n).decode() for n in names if n.endswith(inside)]
        assert "@name@" not in texts[0] and "brick_wall_001" in texts[0]
        if engine == "unreal":
            compile(texts[0], "import_unreal.py", "exec")
    sky = add(project, "polyhaven:clear_sky")
    (z,) = run_export(project, sky.ref, "library.hdri", {"engine": "unreal"}, tmp_path / "sky")
    assert "Greg Zaal" in zipfile.ZipFile(z).read("THIRD_PARTY.md").decode()
    exr = add(project, "ambientcg:EveningSkyHDRI049B")
    with pytest.raises(ValueError):
        run_export(project, exr.ref, "library.hdri", {"engine": "unreal"}, tmp_path / "exr")
    one = tmp_path / "one.png"
    one.write_bytes(b"x")
    assert register.add_to_export(project, mat, [one], tmp_path) == [one]


# ---------------------------------------------------------------- formats

def test_gltf_stays_inside_its_folder(tmp_path):
    (tmp_path / "secret.bin").write_bytes(b"1234")
    d = tmp_path / "m"
    d.mkdir()
    (d / "a.gltf").write_text(json.dumps({"asset": {"version": "2.0"}, "buffers": [{"uri": "../secret.bin", "byteLength": 4}]}))
    with pytest.raises(ValueError):
        gltf.pack(d / "a.gltf", d / "a.glb")


def test_hdr(tmp_path):
    p = tmp_path / "s.hdr"
    p.write_bytes(lm.sky_hdr())
    px = hdr.read(p)
    assert px.shape == (32, 64, 3) and px[0, 0, 0] == pytest.approx(90 * 2.0 ** (129 - 136)) and hdr.picture(px).size == (64, 32)
    p.write_bytes(b"nope")
    with pytest.raises(ValueError):
        hdr.read(p)


def test_height_16_bits_and_directx_normal(tmp_path):
    from forge_core.library import ingest

    Image.fromarray(np.linspace(0, 65535, 4096).reshape(64, 64).astype(np.uint16)).save(tmp_path / "h.png")
    (tmp_path / "c.png").write_bytes(lm.png())
    Image.new("RGB", (64, 64), (128, 50, 250)).save(tmp_path / "n.png")
    d = tmp_path / "out"
    d.mkdir()
    ingest.material({"albedo": tmp_path / "c.png", "height": tmp_path / "h.png", "normal_dx": tmp_path / "n.png"}, d)
    h = np.asarray(Image.open(d / "height.png"))
    assert h.min() == 0 and h.max() == 255 and 120 < h.mean() < 135
    assert Image.open(d / "normal.png").getpixel((0, 0)) == (128, 205, 250)


def test_apply_material(project):
    pytest.importorskip("forge_3d")
    import trimesh

    box, mat = add(project, "polyhaven:Barrel_01"), add(project, "ambientcg:Grass005")
    av = run_pipeline(project, "library.apply_material", {"input_asset": box.ref, "material_asset": mat.slug, "tile": 0.5})
    assert (av.slug, av.version, av.modality, av.kind) == (box.slug, 2, "3d", "mesh")
    m = trimesh.load(project.store.file_path(av, av.primary()), force="mesh")
    assert m.visual.material.normalTexture is not None and np.ptp(m.visual.uv[:, 0]) >= 1.9
    row = next(r for r in register.report(project)["assets"] if r["slug"] == av.slug)
    assert {s["title"] for s in row["sources"]} == {"Barrel 01", "Grass 005"}


# ---------------------------------------------------------------- server, chat and MCP

@pytest.fixture
def web(tmp_path, project):
    from forge_core.server import create_app

    settings = Settings(projects_dir=tmp_path / "projects", comfy_url="http://127.0.0.1:9", host="127.0.0.1", port=8765, web_dist=None)
    with TestClient(create_app(settings, isolate_jobs=False), base_url="http://127.0.0.1:8765") as c:
        yield c


def test_routes(web, mock, tmp_path):
    assert {s["id"] for s in web.get("/api/library/sources").json()["search"]} == {"polyhaven", "ambientcg", "kaykit"} and mock.hits == []
    assert web.get("/api/library/search", params={"q": "barrel"}).json()["total"] == 2
    d = web.get("/api/library/items/kaykit:dungeon/chest").json()
    assert d["variants"][0]["files"] == 3 and d["default_variant"] == "gltf"
    r = web.get("/api/library/thumb/polyhaven:Barrel_01")
    assert r.headers["content-type"] == "image/webp" and Image.open(io.BytesIO(r.content)).size == (256, 256)
    assert web.get("/api/library/preview/kaykit:dungeon/chest").content[:4] == b"glTF"
    assert web.get("/api/library/preview/polyhaven:clear_sky").status_code == 404
    assert web.get("/api/library/items/polyhaven:none").status_code == 404
    mock.broken = {"dl.polyhaven.org"}
    up = web.post("/api/projects/demo/uploads", files={"file": ("kit.zip", kit_zip(tmp_path / "k.zip").read_bytes())}).json()
    got = web.post("/api/projects/demo/library/inspect", json={"path": up["path"]}).json()
    assert got["author"] == "Kenney" and got["groups"][0] == {"type": "model", "count": 1, "samples": ["bed"], "default": True}
    assert web.post("/api/projects/demo/library/inspect", json={"path": str(tmp_path / "k.zip")}).status_code == 404
    assert web.get("/api/library/cache").json()["bytes"] > 0 and web.delete("/api/library/cache").json()["freed"] > 0


def test_job_and_register_routes(web):
    job = web.post("/api/jobs", json={"project": "demo", "pipeline": "library.add", "params": {"item": "polyhaven:Barrel_01"}}).json()
    for _ in range(200):
        s = web.get(f"/api/jobs/{job['id']}").json()
        if s["status"] in ("done", "error", "failed"):
            break
        time.sleep(0.05)
    assert s["status"] == "done", s
    rep = web.get("/api/projects/demo/licenses").json()
    assert rep["counts"]["third_party"] == 1
    r = web.get("/api/projects/demo/licenses/credits")
    assert "Jorge Camacho" in r.text and "THIRD_PARTY.md" in r.headers["content-disposition"]
    assert web.put("/api/projects/demo/licenses/none", json={"license": "cc0"}).status_code == 404


def test_mcp_and_chat_tools(project, mock, monkeypatch):
    from forge_core import chat, mcp_server

    r = mcp_server.library_search("barrel")
    assert {i["id"] for i in r["items"]} == {"polyhaven:Barrel_01", "kaykit:dungeon/barrel_large"} and "collections" not in r
    assert len(mcp_server.library_search()["collections"]) == len(curated.COLLECTIONS)
    av = add(project, "polyhaven:Barrel_01")
    rep = mcp_server.license_report("demo", credits=True)
    assert rep["assets"][0]["sources"][0]["license_name"] == "CC0 1.0" and "Jorge Camacho" in rep["credits"]
    sent = []
    tools = {t.name: t for t in chat.tools_for(project, lambda req: sent.append(req) or {"status": "done", "result": av.ref, "id": "j"})}
    assert "Barrel_01" in tools["library_search"].run({"query": "barrel"}).text
    assert not tools["library_add"].run({"item": "polyhaven:Barrel_01", "folder": "Props"}).is_error
    assert sent[0]["pipeline"] == "library.add" and sent[0]["folder"] == "Props"
    assert "third_party" in tools["license_report"].run({}).text
