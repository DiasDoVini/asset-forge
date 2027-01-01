"""FBX for Unreal and the kit with placement. They need Blender: skipped where it is not installed."""
import json

import numpy as np
import pytest
import trimesh
from forge_core import Project
from forge_core.bridge import blender
from forge_core.export import run_export
from forge_core.pipeline import Registry, set_registry
from PIL import Image

import forge_3d
from forge_3d.exporters import FbxParams

T = trimesh.transformations


@pytest.fixture
def project(tmp_path):
    reg = Registry()
    reg.add(forge_3d.modality)
    set_registry(reg)
    p = Project.create(tmp_path / "proj", name="Test")
    for name, color in (("crate", "red"), ("barrel", "blue")):
        box = trimesh.creation.box((1, 2, 0.5))
        box.visual = trimesh.visual.TextureVisuals(uv=np.random.default_rng(0).random((8, 2)), material=trimesh.visual.material.PBRMaterial(
            name="Material", baseColorTexture=Image.new("RGB", (16, 16), color)))
        scene = trimesh.Scene()
        scene.add_geometry(box, geom_name=name, node_name=f"{name}1", transform=T.translation_matrix([1, 2, 3]))
        scene.graph.update(frame_to=f"{name}2", geometry=name, matrix=T.translation_matrix([4, 0, -1]) @ np.diag([1, 2, 1, 1]))
        scene.export(tmp_path / f"{name}.glb")
        p.store.import_file(tmp_path / f"{name}.glb", slug=name, modality="3d", kind="mesh")
    yield p
    set_registry(None)


def test_sockets_are_checked_before_blender():
    with pytest.raises(ValueError):
        FbxParams(purpose="unreal_static", sockets=[{"name": "", "position": [0, 0, 0]}])
    with pytest.raises(ValueError):
        FbxParams(purpose="unreal_static", sockets=[{"name": "Muzzle", "position": [0, 0]}])


@pytest.mark.skipif(blender.find() is None, reason="Blender is not installed")
def test_two_models_in_one_folder_keep_their_textures(project, tmp_path):
    names = []
    for slug in ("crate", "barrel"):
        files = run_export(project, slug, "3d.fbx", {"purpose": "unreal_static", "sockets": [{"name": "Top", "position": [0, 1, 0]}]}, tmp_path / "out")
        assert any(f.suffix == ".fbx" for f in files)
        names.append({f.name for f in files if f.suffix == ".png"})
    assert names[0] and names[1] and not names[0] & names[1]


@pytest.mark.skipif(blender.find() is None, reason="Blender is not installed")
def test_kit_has_one_mesh_and_two_places_in_unreal_axes(project, tmp_path):
    files = run_export(project, "crate", "3d.unreal_kit", {"folder": "/Game/Props"}, tmp_path / "kit")
    layout = json.loads(next(f for f in files if f.name == "layout.json").read_text(encoding="utf-8"))
    assert len(layout["meshes"]) == 1 and layout["folder"] == "/Game/Props"
    places = {a["name"]: a for a in layout["actors"]}
    assert places["crate1"]["location_cm"] == pytest.approx([100, 300, 200], abs=0.1)        # x, front, up
    assert places["crate2"]["scale"] == pytest.approx([1, 1, 2], abs=1e-3)
    assert any(f.name == "import_in_unreal.py" for f in files)
    with pytest.raises(ValueError, match="/Game/"):
        run_export(project, "crate", "3d.unreal_kit", {"folder": "C:/x"}, tmp_path / "bad")
