"""3d.script and the Sculta wrapper, with a stand-in program: no download and no AI."""
import hashlib
import io
import sys
import zipfile

import pytest
from forge_core import Project, run_pipeline
from forge_core.pipeline import Registry, set_registry

import forge_3d
from forge_3d import script_pipelines, sculta

FAKE = '''
import json, sys, time
import trimesh
from PIL import Image
args = sys.argv[1:]
if args[0] == "spec":
    print("SPEC", *args[1:]); sys.exit(0)
code = sys.stdin.read()
assert "--no-fs" in args and "--strict" in args and "--scene" in args
if "sleep" in code:
    time.sleep(30)
if "bad" in code:
    print(json.dumps({"ok": False, "error": "line 1: unknown name 'bad'; fix: box(1, 1, 1)"})); sys.exit(1)
if "open" in code:
    print(json.dumps({"ok": False, "text": "WT!=ok"})); sys.exit(3)
trimesh.Scene({"body": trimesh.creation.box((1, 2, 1))}).export(args[args.index("--out") + 1])
Image.new("RGB", (64, 64), "gray").save(args[args.index("--render") + 1])
print(json.dumps({"ok": True, "text": "OK parts=1", "parts": {"body": {"volume": 2.0}}, "warnings": []}))
'''


@pytest.fixture
def engine(tmp_path, monkeypatch):
    exe = tmp_path / "fake_sculta.py"
    exe.write_text(FAKE, encoding="utf-8")
    monkeypatch.setattr(sculta, "find", lambda: exe)
    monkeypatch.setattr(sculta, "command", lambda: [sys.executable, str(exe)])
    sculta._spec.cache_clear()


@pytest.fixture
def project(tmp_path):
    reg = Registry()
    reg.add(forge_3d.modality)
    set_registry(reg)
    yield Project.create(tmp_path / "proj", name="Test")
    set_registry(None)


def talk(monkeypatch, *answers):
    asked, left = [], list(answers)

    def ask(system, history):
        asked.append((system, [dict(m) for m in history]))
        history.append({"role": "assistant", "text": left[0], "tool_calls": []})
        return left.pop(0)

    monkeypatch.setattr(script_pipelines, "ask", ask)
    return asked


def test_code_becomes_a_model_and_can_be_changed(project, engine):
    av = run_pipeline(project, "3d.script", {"code": "body = box(1, 2, 1)"}, asset="crate")
    assert av.ref == "crate@v001" and av.kind == "mesh"
    assert {f.role for f in av.files} == {"primary", "preview", "source", "report"}
    assert av.extra["script"]["parts"] == ["body"] and av.extra["stats"]["after"]["watertight"]
    again = run_pipeline(project, "3d.script", {"input_asset": "crate", "code": "body = box(1, 3, 1)"})
    assert again.ref == "crate@v002"
    assert "box(1, 3, 1)" in project.store.files_of(again, "source")[0].read_text(encoding="utf-8")


def test_the_reason_of_a_failure_reaches_the_caller(project, engine):
    with pytest.raises(Exception, match="unknown name 'bad'; fix"):
        run_pipeline(project, "3d.script", {"code": "bad"})
    with pytest.raises(Exception, match="WT!=ok"):
        run_pipeline(project, "3d.script", {"code": "open"})


def test_ai_corrects_errors_and_reviews_the_picture(project, engine, monkeypatch):
    asked = talk(monkeypatch, "```\nbad\n```", "Here:\n```sculta\nbody = box(1, 1, 1)\n```", "KEEP")
    av = run_pipeline(project, "3d.script", {"prompt": "a wooden crate", "review": 2})
    assert len(asked) == 3 and "SPEC --topic patterns" in asked[0][0]
    assert "unknown name 'bad'" in asked[1][1][-1]["text"]
    assert asked[2][1][-1]["images"][0].endswith("preview.png")
    assert project.store.files_of(av, "source")[0].read_text(encoding="utf-8") == "body = box(1, 1, 1)\n"


def test_a_failed_improvement_keeps_the_model_that_worked(project, engine, monkeypatch):
    talk(monkeypatch, "```\ngood = 1\n```", *["```\nbad\n```"] * 3)
    av = run_pipeline(project, "3d.script", {"prompt": "crate"})
    assert project.store.files_of(av, "source")[0].read_text(encoding="utf-8") == "good = 1\n"


def test_adult_projects_do_not_send_the_picture(project, engine, monkeypatch):
    monkeypatch.setattr("forge_core.content.is_nsfw", lambda p: True)
    monkeypatch.setattr("forge_core.safety.verify_outputs", lambda *a: None)
    asked = talk(monkeypatch, "```\nx = 1\n```")
    run_pipeline(project, "3d.script", {"prompt": "crate", "review": 3})
    assert len(asked) == 1


def test_only_scripted_models_can_be_changed(project, engine, tmp_path):
    import trimesh

    trimesh.creation.box().export(tmp_path / "box.glb")
    project.store.import_file(tmp_path / "box.glb", slug="box", modality="3d", kind="mesh")
    with pytest.raises(Exception, match="script"):
        run_pipeline(project, "3d.script", {"input_asset": "box", "prompt": "taller"})


def test_time_limit(engine, tmp_path):
    with pytest.raises(sculta.ScultaError, match="1 "):
        sculta.build("sleep", tmp_path, timeout=1)


def test_missing_program_points_to_setup(project, monkeypatch):
    monkeypatch.setattr(sculta, "find", lambda: None)
    with pytest.raises(Exception, match="Sculta"):
        run_pipeline(project, "3d.script", {"code": "x = 1"})


def test_unpack_checks_the_hash_and_writes_only_the_program(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../evil.txt", "no")
        z.writestr("sculta.exe", b"program")
    archive, dest = tmp_path / "a.zip", tmp_path / "tools" / "sculta.exe"
    archive.write_bytes(buf.getvalue())
    with pytest.raises(RuntimeError):
        sculta.unpack(archive, sculta.Release("a.zip", 1, "0" * 64), dest)
    assert not dest.exists()
    sculta.unpack(archive, sculta.Release("a.zip", 1, hashlib.sha256(buf.getvalue()).hexdigest()), dest)
    assert dest.read_bytes() == b"program" and [p.name for p in dest.parent.iterdir()] == ["sculta.exe"]


def test_script_from_a_file(project, engine, tmp_path):
    f = tmp_path / "crate.scs"
    f.write_text("body = box(1, 2, 1)", encoding="utf-8")
    av = run_pipeline(project, "3d.script", {"code_file": str(f)})
    assert "box(1, 2, 1)" in str(av.params) + str(av.extra) + "".join(
        p.read_text(encoding="utf-8") for p in project.store.files_of(av) if p.suffix not in (".glb", ".png"))


def test_stand_ins_take_the_real_model_back_but_not_when_cut(tmp_path):
    import numpy as np
    import trimesh

    real = trimesh.creation.icosphere(2)
    real.apply_scale((1, 2, 0.5))
    box = script_pipelines.stand_in(real, 1)
    turn = trimesh.transformations.rotation_matrix(0.5, [0, 1, 0]) @ np.diag([2, 2, 2, 1])
    box.apply_transform(turn)
    trimesh.Scene({"a": box}).export(tmp_path / "s.glb")
    out = script_pipelines.put_back(tmp_path / "s.glb", {1: real}).to_geometry()
    want = real.copy()
    want.apply_transform(turn)
    assert len(out.faces) == len(real.faces) and np.allclose(out.bounds, want.bounds, atol=1e-4)

    bare = trimesh.creation.box()
    bare.visual = trimesh.visual.TextureVisuals(material=box.visual.material)          # what a boolean leaves: no marks
    trimesh.Scene({"a": bare}).export(tmp_path / "cut.glb")
    with pytest.raises(ValueError, match="not cut or joined"):
        script_pipelines.put_back(tmp_path / "cut.glb", {1: real})


@pytest.mark.skipif(sculta.find() is None, reason="Sculta is not installed")
@pytest.mark.parametrize("unit", ["m", "cm", "mm"])
def test_project_models_keep_their_size_in_any_unit(project, tmp_path, unit):
    import trimesh
    from forge_3d import geometry as g

    solid, rough = trimesh.creation.box((1, 2, 0.5)), trimesh.creation.icosphere(2)
    rough.update_faces(list(range(5, len(rough.faces))))                                # open: goes in as a stand-in
    for name, mesh in (("crate", solid), ("rock", rough)):
        g.save_mesh(mesh, tmp_path / f"{name}.glb")
        project.store.import_file(tmp_path / f"{name}.glb", slug=name, modality="3d", kind="mesh")
        av = run_pipeline(project, "3d.script", {"code": f'x = asset("{name}")', "unit": unit}, asset=f"{name}-{unit}")
        out = g.load_mesh(project.store.files_of(av, "primary")[0])
        assert out.extents == pytest.approx(mesh.extents, abs=0.01)
