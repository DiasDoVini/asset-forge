"""Cutting, flattening, turning and recoloring models, and the numbered preview."""
import numpy as np
import pytest
import trimesh
from forge_core import Project, run_pipeline
from forge_core.pipeline import Registry, set_registry

import forge_3d
from forge_3d import geometry as g
from forge_3d.geometry.flatten import flatten
from forge_3d.geometry.texture import texture_image

move = trimesh.transformations.translation_matrix


@pytest.fixture
def project(tmp_path):
    reg = Registry()
    reg.add(forge_3d.modality)
    set_registry(reg)
    yield Project.create(tmp_path / "proj", name="Test")
    set_registry(None)


def add(project, tmp_path, mesh, slug="thing"):
    g.save_mesh(mesh, tmp_path / f"{slug}.glb")
    return project.store.import_file(tmp_path / f"{slug}.glb", slug=slug, modality="3d", kind="mesh")


def mesh_of(project, av):
    return g.load_mesh(project.store.files_of(av, "primary")[0])


@pytest.mark.parametrize("planes", [[(np.zeros(3), np.array([1, 0.2, 0.0]))], g.box_planes((0.9, 0, 0), (1, 0.8, 0.7), (10, 20, 5))])
@pytest.mark.parametrize("mesh", [trimesh.creation.icosphere(3), trimesh.creation.torus(1, 0.3)])
def test_cut_closes_both_sides(mesh, planes):
    piece, rest, _ = g.cut(mesh, planes)
    assert piece.is_watertight and rest.is_watertight
    assert piece.volume + rest.volume == pytest.approx(mesh.volume, rel=1e-4)
    assert piece.volume > 0 and rest.volume > 0


def test_cut_pipeline_leaves_two_assets_that_fit(project, tmp_path):
    add(project, tmp_path, trimesh.creation.box((2, 1, 1)))
    av = run_pipeline(project, "3d.cut", {"input_asset": "thing", "plane": {"point": [0.5, 0, 0], "normal": [1, 0, 0]}, "pivot": "keep"}, asset="end")
    left = next(s for s in project.store.slugs() if s.endswith("-rest"))
    piece, rest = mesh_of(project, av), mesh_of(project, project.store.get(left))
    assert piece.extents == pytest.approx([0.5, 1, 1], abs=1e-4)
    assert rest.extents == pytest.approx([1.5, 1, 1], abs=1e-4)
    assert piece.bounds[0][0] == pytest.approx(rest.bounds[1][0], abs=1e-4)


def test_cut_outside_the_model_says_so(project, tmp_path):
    add(project, tmp_path, trimesh.creation.box((1, 1, 1)))
    with pytest.raises(Exception, match="does not go through"):
        run_pipeline(project, "3d.cut", {"input_asset": "thing", "box": {"center": [9, 9, 9], "size": [1, 1, 1]}})


def test_long_objects_lie_along_x_thin_end_first():
    gun = trimesh.util.concatenate([trimesh.creation.box((0.1, 0.1, 1.0)), trimesh.creation.box((0.12, 0.3, 0.2), transform=move((0, -0.15, 0.4)))])
    out, info = g.long_axis_to_x(gun)
    assert info["turned"] and info["sure"]
    assert int(np.argmax(out.extents)) == 0
    heavy = out.vertices[out.vertices[:, 1] < out.bounds[0][1] + 0.05]
    assert heavy[:, 0].mean() < out.bounds.mean(0)[0]            # the grip stays behind and below
    ball, info = g.long_axis_to_x(trimesh.creation.icosphere(2))
    assert not info["turned"] and np.allclose(info["matrix"], np.eye(4))


def test_pivot():
    m = trimesh.creation.box((1, 2, 3), transform=move((5, 5, 5)))
    g.move_pivot(m, "bottom_center")
    assert m.bounds[0] == pytest.approx([-0.5, 0, -1.5])
    g.move_pivot(m, (0.5, 0, 0))
    assert m.bounds[1][0] == pytest.approx(0)


def test_flatten_presses_a_lump_and_nothing_else():
    wall = trimesh.creation.box((2, 2, 0.2)).subdivide().subdivide().subdivide().subdivide()
    lump = trimesh.creation.box((0.5, 0.5, 0.5), transform=move((0, 0, -0.3))).subdivide().subdivide()
    m = trimesh.util.concatenate([wall, lump])
    assert m.bounds[0][2] < -0.5
    out, _, info = flatten(m, [0, 0, -0.3], [0.9, 0.9, 0.7], (0, 0, -1))
    assert info["depth"] > 0.3
    assert out.bounds[0][2] > -0.2
    assert np.allclose(out.bounds[:, :2], m.bounds[:, :2], atol=1e-3)


def test_simplify_paints_the_texture_again(project, tmp_path):
    from PIL import Image

    m = trimesh.creation.icosphere(4)
    uv = np.stack([np.arctan2(m.vertices[:, 0], m.vertices[:, 2]) / 2 / np.pi + 0.5, m.vertices[:, 1] / 2 + 0.5], 1)
    img = np.zeros((64, 64, 3), np.uint8)
    img[:32], img[32:] = (220, 30, 30), (30, 30, 220)             # red above, blue below
    m.visual = trimesh.visual.TextureVisuals(uv=uv, material=trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(img)))
    add(project, tmp_path, m)
    av = run_pipeline(project, "3d.simplify", {"input_asset": "thing", "target_faces": 300, "bake": True, "texture_size": 512})
    out = mesh_of(project, av)
    assert len(out.faces) <= 330 and texture_image(out) is not None
    c = np.asarray(out.visual.to_color().vertex_colors)[:, :3].astype(int)
    up, down = out.vertices[:, 1] > 0.4, out.vertices[:, 1] < -0.4
    assert (c[up][:, 0] > c[up][:, 2]).mean() > 0.9 and (c[down][:, 2] > c[down][:, 0]).mean() > 0.9


def test_preview_has_axes_and_size():
    img = g.preview_sheet(trimesh.creation.box((1, 2, 3)), size=128)
    assert img.width >= 256 and len(img.convert("RGB").getcolors(10**6)) > 20


def body(helmet: bool) -> trimesh.Trimesh:
    """Shoulders, a neck and a head; the helmet is narrower at its top than the neck, which fooled the old search."""
    parts = [trimesh.creation.box((0.5, 1.4, 0.25), transform=move((0, 0.7, 0))),
             trimesh.creation.cylinder(0.06, 0.12, transform=move((0, 1.45, 0)) @ trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0])),
             trimesh.creation.icosphere(3, 0.13, )]
    parts[2].apply_translation((0, 1.62, 0))
    if helmet:
        parts.append(trimesh.creation.cylinder(0.03, 0.2, transform=move((0, 1.8, 0)) @ trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0])))
    return trimesh.util.concatenate(parts)


@pytest.mark.parametrize("helmet", [False, True])
def test_neck_is_between_shoulders_and_head(helmet):
    from forge_3d.character_parts.fit import neck_height

    assert 1.38 < neck_height(body(helmet)) < 1.54
