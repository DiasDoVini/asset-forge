"""Model kits: the models built by the tool, the library project, the packs and their use in a map."""
from __future__ import annotations

import io
import json
import zipfile

import pytest
import trimesh

from forge_core.project import Project
from forge_map import asset_plan
from forge_map.assets import AssetResolver
from forge_map.build import build
from forge_map.kinds import KINDS, kind
from forge_map.kit import KITS, apply, ensure, install_zip, installed, models
from forge_map.templates import TemplateParams, generate


def test_starter_kit_covers_every_kind():
    assert {u.split(":")[0] for u in KITS["starter"].use} == set(KINDS)


@pytest.mark.parametrize("name", list(models.MODELS))
def test_models_have_the_size_of_their_kind(name):
    m = models.build_model(name)
    k = kind(models.MODELS[name][0])
    assert abs(m.bounds[0][1]) < 1e-6, "stands on the ground"
    assert 0.4 * k.height <= m.extents[1] <= max(2.0 * k.height, 2.5)
    assert max(m.extents[0], m.extents[2]) <= 2.6 * k.radius + 0.6
    assert len(m.faces) < 1500
    assert m.visual.uv.min() >= 0 and m.visual.uv.max() <= 1


def test_apply_gives_everything_a_model_and_teams_their_colors(tmp_path):
    d = generate("moba", TemplateParams(size=100, seed=1, resolution=129))
    out, n = apply(d, "starter", tmp_path)
    assert n and all(o.asset for o in out.objects) and all(i.asset for s in out.scatter for i in s.items)
    towers = {o.team: o.asset for o in out.objects if o.kind == "tower"}
    assert towers == {d.teams[0].id: "map-kit-starter:tower-blue", d.teams[1].id: "map-kit-starter:tower-red"}
    assert not any(o.asset for o in d.objects), "the input stays as it was"
    p = Project.create(tmp_path / "game")
    b = build(out, AssetResolver(p))
    for ref in {o.asset for o in out.objects} | {i.asset for i in b.instances}:
        a = b.resolver.resolve(ref)
        assert a and a.is_3d and a.top and a.top_radius > 0, ref
    # weights of the variants add up to the weight of the item they came from
    for before, after in zip(d.scatter, out.scatter):
        assert sum(i.weight for i in after.items) == pytest.approx(sum(i.weight for i in before.items))


def test_base_models_still_count_as_needing_art(tmp_path):
    d = generate("town", TemplateParams(size=80, seed=1, resolution=97, theme="frozen_north"))
    out, _ = apply(d, "starter", tmp_path)
    assert set(asset_plan.needed(out)) == set(asset_plan.needed(d))
    linked, n = asset_plan.link(out, {"building": "my-house"})
    assert n and all(o.asset == "my-house" for o in linked.objects if o.kind == "building")
    again, _ = apply(linked, "starter", tmp_path)
    assert all(o.asset == "my-house" for o in again.objects if o.kind == "building")


def test_themes_get_their_own_plants(tmp_path):
    d = generate("island", TemplateParams(size=80, seed=1, resolution=97, theme="arid_desert"))
    refs = {i.asset for s in apply(d, "starter", tmp_path)[0].scatter for i in s.items if i.kind == "tree"}
    assert "map-kit-starter:tree-palm" in refs and "map-kit-starter:tree-pine" not in refs


def _pack(names: list[str], extra: dict[str, bytes] | None = None) -> bytes:
    """An archive laid out like the ones GitHub makes of the packs: glTF + .bin files in addons/<pack>/Assets/gltf."""
    buf = io.BytesIO()
    root = "Pack-abc/addons/pack/Assets/gltf/"
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Pack-abc/LICENSE.txt", "CC0")
        for n in names:
            files = trimesh.Scene(trimesh.creation.box((2, 1, 1))).export(file_type="gltf")
            text = json.loads(files.pop("model.gltf"))
            for i, b in enumerate(text["buffers"]):
                z.writestr(f"{root}{n}_{b['uri']}", files[b["uri"]])
                b["uri"] = f"{n}_{b['uri']}"
            z.writestr(f"{root}{n}.gltf", json.dumps(text))
        for k, v in (extra or {}).items():
            z.writestr(k, v)
    return buf.getvalue()


def test_pack_becomes_a_library_project(tmp_path):
    kit = KITS["kaykit-city"]
    archive = tmp_path / "pack.zip"
    archive.write_bytes(_pack(["building_A_withoutBase", "car_sedan", "bench", "road_corner"],
                              {"../evil.png": b"x", "Pack-abc/run.exe": b"x", "Pack-abc/broken.glb": b"nope"}))
    root = tmp_path / "projects"
    d = generate("town", TemplateParams(size=80, seed=1, resolution=97))
    with pytest.raises(ValueError):
        apply(d, kit.id, root)
    assert install_zip(kit, archive, root) == 3                    # no road tiles, no broken file
    assert installed(kit, root) and not (tmp_path / "evil.png").exists()
    lib = Project.load(root / kit.project)
    assert (lib.root / "LICENSE.txt").exists() and "CC0" in lib.config.description
    av = lib.store.get("building-a-withoutbase")
    assert av.extra["kit"]["license"] == "CC0 1.0" and max(av.extra["size_m"]) == pytest.approx(10, abs=0.01)
    assert set(ensure(kit, root)) == {"building_A_withoutBase", "car_sedan", "bench"}
    out, _ = apply(d, kit.id, root)
    assert {o.asset for o in out.objects if o.kind == "building"} == {f"{kit.project}:building-a-withoutbase"}
    assert all(o.asset for o in out.objects), "the starter kit fills what the pack does not have"
    assert install_zip(kit, archive, root) == 3 and lib.store.version_numbers("bench") == [1]


def test_batch_plans_a_picture_and_a_model_for_every_kind(tmp_path):
    d = generate("moba", TemplateParams(size=100, seed=1, resolution=129))
    d, _ = apply(d, "starter", tmp_path)
    items = asset_plan.batch(d)
    by = {i["id"]: i for i in items}
    a, b = (t.id for t in d.teams)
    first, second = by[f"tower:{a}"], by[f"tower:{b}"]
    assert first["concept"]["pipeline"] == "2d.text2d" and first["depends_on"] is None
    assert second["concept"]["pipeline"] == "2d.edit" and second["depends_on"] == first["id"]
    assert first["model"] == {"pipeline": "3d.image_to_3d", "asset": first["asset"], "folder": first["model"]["folder"],
                              "category": "environment", "params": {"height": kind("tower").height}}
    assert "height" not in by[f"spawn:{a}"]["model"]["params"], "flat things keep their proportions"
    assert by["tree"]["concept"]["asset"] == by["tree"]["asset"] + "-concept"
    from forge_core.pipeline import get_registry
    from forge_core.runner import validate_params

    for i in items:
        validate_params(get_registry().get(i["concept"]["pipeline"]), i["concept"]["params"])
        validate_params(get_registry().get(i["model"]["pipeline"]), i["model"]["params"])


def test_repeat_score_prefers_even_textures():
    import numpy as np
    from PIL import Image

    from forge_map.pipelines import repeat_score

    rng = np.random.default_rng(0)
    even = rng.normal(120, 25, (256, 256)).clip(0, 255)
    patch = even.copy()
    patch[60:120, 60:120] += 90
    slope = even + np.linspace(-60, 60, 256)[None]
    s = [repeat_score(Image.fromarray(a.clip(0, 255).astype(np.uint8))) for a in (even, patch, slope)]
    assert s[0] < s[1] and s[0] < s[2]


def test_texture_variations_stay_in_the_map(tmp_path, monkeypatch):
    from PIL import Image

    from forge_core.pipeline import OutputFile
    from forge_core.runner import run_pipeline
    from forge_2d.surface import Seamless

    n = [0]

    def fake(self, ctx, p):
        n[0] += 1
        f = ctx.version_dir / "texture.png"
        Image.effect_noise((256, 256), 10 + 20 * n[0]).convert("RGB").save(f)
        return [OutputFile(f, "primary")]

    monkeypatch.setattr(Seamless, "run", fake)
    p = Project.create(tmp_path / "game")
    d = generate("blank", TemplateParams(size=60, seed=1, resolution=65))
    first = run_pipeline(p, "map.build", {"doc": d.model_dump(mode="json")}, asset="m")
    mat = d.materials[0].id
    for total in (3, 6):
        av = run_pipeline(p, "map.textures", {"input_asset": "m", "materials": [mat], "variations": 3})
        out = json.loads((p.store.version_dir("m", av.version) / "map.json").read_text(encoding="utf-8"))["materials"][0]
        assert len(out["variants"]) == total and out["texture"] == out["variants"][0]
        for ref in out["variants"]:
            assert (p.store.version_dir("m", av.version) / ref[5:]).exists()
    assert first.version == 1

    # the editor sends the version it edits: without it the render would fall back to the procedural texture
    from fastapi.testclient import TestClient
    from forge_core.config import Settings
    from forge_core.server import create_app

    doc = json.loads((p.store.version_dir("m", av.version) / "map.json").read_text(encoding="utf-8"))
    settings = Settings(projects_dir=tmp_path, comfy_url="http://127.0.0.1:1", host="127.0.0.1", port=0, web_dist=None)
    with TestClient(create_app(settings, isolate_jobs=False)) as c:
        pics = [c.post("/api/projects/game/map/evaluate", json={"doc": doc, "size": 256, "validate_map": False, **extra})
                .json()["image"] for extra in ({}, {"map": av.ref})]
    assert pics[0] != pics[1]


def test_unity_package_carries_models_without_gltf(tmp_path):
    """Unity reads no glTF by itself: every .glb of the package comes with plain mesh data the import script reads."""
    import base64

    import numpy as np

    from forge_map.engines import unity

    project = Project.create(tmp_path / "game")
    doc, _ = apply(generate("moba_vr", TemplateParams(size=200, seed=1)), "starter", tmp_path)
    unity.export(build(doc, AssetResolver(project)), tmp_path / "out", include_nav=False, texture_size=256,
                 include_lods=False)
    root = next((tmp_path / "out").iterdir())
    glbs = sorted((root / "assets").glob("*.glb"))
    assert glbs
    for glb in glbs:
        data = json.loads(glb.with_name(glb.name + ".mesh.json").read_text(encoding="utf-8"))
        mesh = trimesh.load(glb, force="mesh")
        pos = np.vstack([np.frombuffer(base64.b64decode(p["positions"]), "<f4").reshape(-1, 3) for p in data["parts"]])
        assert np.allclose(np.ptp(pos, 0), np.ptp(mesh.vertices, 0), atol=1e-3)
        for p in data["parts"]:
            n = len(base64.b64decode(p["positions"])) // 12
            idx = np.frombuffer(base64.b64decode(p["indices"]), "<i4")
            assert idx.max() < n and len(idx) % 3 == 0
            assert not p["albedo"] or (root / p["albedo"]).is_file()
