"""Files from Mixamo, AccuRIG, Cascadeur and Blender: bone names, retargeting onto a character, rig replacement."""
import os
from functools import lru_cache
from pathlib import Path

import numpy as np
import pytest
from forge_core import Project
from forge_core.bridge import blender, inbox
from forge_core.pipeline import Registry, set_registry

import forge_3d
from forge_3d.geometry import bone_names as bn
from forge_3d.geometry import save_mesh
from forge_3d.geometry import skeleton as sk
from forge_3d.geometry.anim import Clip, Clips, Key, Part, Rig, Skin, Track, export_glb, world_matrices
from forge_3d.geometry.retarget import MIXAMO_TO_UNREAL, fit_character

from .test_character import _clips, _tpose_figure

MIXAMO = {v: f"mixamorig:{k}" for k, v in MIXAMO_TO_UNREAL.items()}


@lru_cache(maxsize=1)
def _figure_and_skin():
    mesh = _tpose_figure()
    skel = fit_character(mesh)
    return mesh, skel, sk.skin_weights(mesh, skel, method="heat")


def _file(path, names=lambda n: n, clips=None, turn=None):
    """A rigged figure as another tool would write it: other bone names and, optionally, another up axis."""
    mesh, skel, (joints, weights) = _figure_and_skin()
    mesh = mesh.copy()
    m = np.eye(3) if turn is None else turn
    mesh.vertices = np.asarray(mesh.vertices) @ m.T
    parts = [Part(name=names(j.name), pivot=tuple(m @ j.position), parent=names(j.parent) if j.parent else None, source="bone",
                  deform=j.deform) for j in skel.joints]
    rig = Rig(parts=parts, skin=Skin())
    order = {b.name: i for i, b in enumerate(rig.bones)}
    remap = np.array([order[names(j.name)] for j in skel.joints], dtype=np.uint16)
    todo = [Clip(name=c.name, duration=c.duration, tracks=[Track(part=names(t.part), keys=t.keys) for t in c.tracks]) for c in clips or []]
    return export_glb(rig, {"skin": mesh}, todo, path, skin=(remap[joints], weights))


@pytest.fixture
def project(tmp_path, monkeypatch):
    reg = Registry()
    reg.add(forge_3d.modality)
    set_registry(reg)
    monkeypatch.setattr("forge_core.bridge.unreal.work_dir", lambda: tmp_path / "bridge")
    monkeypatch.setattr(inbox, "work_dir", lambda: tmp_path / "bridge")

    def convert(src, dst, **options):                          # stands in for Blender: the file is a GLB already
        dst.write_bytes(src.read_bytes())
        return {}

    monkeypatch.setattr(blender, "convert", convert)
    yield Project.create(tmp_path / "demo", name="Demo")
    set_registry(None)


def _rig_of(project, av):
    d = project.store.version_dir(av.slug, av.version)
    rig = Rig.model_validate_json((d / "rig.json").read_text(encoding="utf-8"))
    clips = Clips.model_validate_json((d / "clips.json").read_text(encoding="utf-8")).clips
    return rig, {c.name: c for c in clips}


@pytest.mark.parametrize("names, kind, expect", [
    (["mixamorig:Hips", "mixamorig:LeftArm", "mixamorig:LeftUpLeg"], "mixamo", ["pelvis", "upperarm_l", "thigh_l"]),
    (["mixamorig7:Hips", "mixamorig7:RightHandIndex2"], "mixamo", ["pelvis", "index_02_r"]),
    (["CC_Base_BoneRoot", "CC_Base_Hip", "CC_Base_L_Thigh", "CC_Base_L_Forearm", "CC_Base_R_Mid1", "CC_Base_L_UpperarmTwist01"], "accurig",
     ["root", "pelvis", "thigh_l", "lowerarm_l", "middle_01_r", "CC_Base_L_UpperarmTwist01"]),
    (["Hips", "upper_arm.L", "forearm.L", "shin.R", "tail"], "other", ["pelvis", "upperarm_l", "lowerarm_l", "calf_r", "tail"]),
    (["pelvis", "stomach", "chest", "arm_l", "forearm_l", "toe_r"], "other", ["pelvis", "spine_01", "spine_03", "upperarm_l", "lowerarm_l", "ball_r"]),
])
def test_bone_names(names, kind, expect):
    assert bn.source_of(names) == kind
    assert list(bn.unreal_names(names).values()) == expect


def test_two_bones_never_get_the_same_name():
    out = bn.unreal_names(["Hips", "Pelvis", "hip"])
    assert len(set(out.values())) == 3


def test_new_character_from_mixamo(project, tmp_path):
    src = _file(tmp_path / "Walking.fbx", lambda n: MIXAMO.get(n, n), [Clip(name="mixamo.com", duration=1.0, tracks=_clips()[1].tracks)])
    av = project.store.import_file(src, slug="hero")
    rig, clips = _rig_of(project, av)
    assert av.kind == "animation" and rig.skin.template == "humanoid-unreal"
    assert {"root", "pelvis", "hand_l"} <= {b.name for b in rig.bones}
    assert list(clips) == ["Walking"] and clips["Walking"].loop            # named after the file, not "mixamo.com"
    assert av.extra["rig_import"]["made_with"] == "mixamo"


def test_animations_go_to_the_character(project, tmp_path):
    project.store.import_file(_file(tmp_path / "hero.fbx", clips=_clips()), slug="hero")
    src = _file(tmp_path / "Turn.fbx", lambda n: MIXAMO.get(n, n), [Clip(name="mixamo.com", duration=1.0, tracks=_clips()[0].tracks)])
    av = project.store.import_file(src, slug="hero")
    rig, clips = _rig_of(project, av)
    assert list(clips) == ["Wave_Loop", "Walk_Loop", "Turn"]
    a, b = (world_matrices(rig, clips[n], 0.5) for n in ("Wave_Loop", "Turn"))
    assert max(np.linalg.norm(a[n][:3, 3] - b[n][:3, 3]) for n in a) < 0.01


def test_file_with_another_up_axis(project, tmp_path):
    project.store.import_file(_file(tmp_path / "hero.fbx", clips=_clips()), slug="hero")
    z_up = np.array([[1.0, 0, 0], [0, 0, -1], [0, 1, 0]])
    clip = Clip(name="still", duration=1.0, tracks=[Track(part="spine_01", keys=[Key(t=0), Key(t=1)])])
    av = project.store.import_file(_file(tmp_path / "walk.bvh", clips=[clip], turn=z_up), slug="hero")
    rig, clips = _rig_of(project, av)
    assert world_matrices(rig, clips["still"], 0.5)["Head"][1, 3] == pytest.approx(rig.part("Head").pivot[1], abs=0.01)


def test_new_rig_keeps_animations_and_look(project, tmp_path):
    first = project.store.import_file(_file(tmp_path / "hero.fbx", clips=_clips()), slug="hero")
    av = project.store.import_file(_file(tmp_path / "rigged.fbx"), slug="hero")
    info = av.extra["rig_import"]
    assert info["mode"] == "replace" and info["kept_mesh"] and info["carried_over"] == ["Wave_Loop", "Walk_Loop"]
    (ra, a), (rb, b) = _rig_of(project, first), _rig_of(project, av)
    x, y = world_matrices(ra, a["Wave_Loop"], 0.5)["hand_l"], world_matrices(rb, b["Wave_Loop"], 0.5)["hand_l"]
    assert np.linalg.norm(x[:3, 3] - y[:3, 3]) < 0.01


def test_in_place_removes_the_travel(project, tmp_path):
    project.store.import_file(_file(tmp_path / "hero.fbx"), slug="hero")
    run = Clip(name="Run", duration=1.0, tracks=[Track(part="pelvis", keys=[Key(t=0), Key(t=1, position=(0, 0, 3.0))])])
    src = _file(tmp_path / "Run.fbx", clips=[run])
    ends = {}
    for flag in (False, True):
        av = project.store.import_file(src, slug="hero", options={"in_place": flag, "prefix": f"{flag}_"})
        rig, clips = _rig_of(project, av)
        ends[flag] = world_matrices(rig, clips[f"{flag}_Run"], 1.0)["pelvis"][2, 3] - rig.part("pelvis").pivot[2]
    assert ends[False] == pytest.approx(3.0, abs=0.02) and ends[True] == pytest.approx(0.0, abs=0.02)


def test_clear_refusals(project, tmp_path):
    box = tmp_path / "bones.fbx"
    _file(box, lambda n: f"bone{abs(hash(n))}", _clips())
    project.store.import_file(_file(tmp_path / "hero.fbx"), slug="hero")
    with pytest.raises(ValueError, match="not a humanoid"):
        project.store.import_file(box, slug="hero", options={"mode": "animations"})
    with pytest.raises(ValueError, match="no animation"):
        project.store.import_file(_file(tmp_path / "t.fbx"), slug="hero", options={"mode": "animations"})
    assert len(project.store.version_numbers("hero")) == 1                  # a refused file leaves no version behind


def test_plain_mesh_and_glb_come_in_as_meshes(project, tmp_path):
    glb = save_mesh(_tpose_figure(), tmp_path / "rock.glb")
    (tmp_path / "rock.fbx").write_bytes(glb.read_bytes())
    assert project.store.import_file(tmp_path / "rock.fbx", slug="rock").kind == "mesh"
    rigged = _file(tmp_path / "rigged.glb", clips=_clips())
    av = project.store.import_file(rigged, slug="as-is")
    assert av.kind == "mesh" and av.extra["import"]["importer"] == "3d.mesh"


def test_hand_off_loop(project, tmp_path, monkeypatch):
    clock = [1_000_000.0]
    monkeypatch.setattr(inbox.time, "time", lambda: clock[0])
    project.store.import_file(save_mesh(_tpose_figure(), tmp_path / "hero.glb"), slug="hero")
    h = inbox.hand_off(project, "hero", "mixamo", launch=False)
    assert h["file"].endswith("hero.fbx") and h["steps"]
    back = _file(Path(h["return"]) / "Walk.fbx", lambda n: MIXAMO.get(n, n), [Clip(name="mixamo.com", duration=1.0, tracks=_clips()[1].tracks)])
    old = Path(h["return"]) / "old.fbx"
    old.write_bytes(b"x")
    monkeypatch.setattr(inbox, "_created", lambda st: 0.0)
    os.utime(back, (clock[0] + 5, clock[0] + 5))
    os.utime(old, (clock[0] - 500, clock[0] - 500))
    clock[0] += 5.2
    assert inbox.scan(project.slug) == []                                   # still being written
    clock[0] += 10
    assert [f["name"] for f in inbox.scan(project.slug)] == ["Walk.fbx"]
    with pytest.raises(inbox.BridgeError):
        inbox.attach(project, str(old))
    av = inbox.attach(project, str(back))
    assert av.slug == "hero-rig" and av.parent == "hero@v001" and av.extra["rig_import"]["kept_mesh"]
    assert inbox.scan(project.slug) == []


def test_blender_return_becomes_a_version(project, tmp_path):
    project.store.import_file(save_mesh(_tpose_figure(), tmp_path / "rock.glb"), slug="rock", name="Rock")
    with pytest.raises(blender.BridgeError):
        blender.bring_back(project, "rock")
    d = tmp_path / "bridge/blender" / project.slug / "rock/v001/return"
    d.mkdir(parents=True)
    out = save_mesh(_tpose_figure(), d / "20260101-000000.glb")
    os.utime(out, (out.stat().st_mtime - 60,) * 2)
    av = blender.bring_back(project, "rock")
    assert (av.ref, av.parent, av.name) == ("rock@v002", "rock@v001", "Rock")
    assert blender.returned(project, "rock") == []
