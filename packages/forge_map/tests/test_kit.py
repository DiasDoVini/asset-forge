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
