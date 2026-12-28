"""The walls of a map as a cut through the ground: the texture, how it lies on the mesh, and the dents in it."""
from __future__ import annotations

import numpy as np
import pytest

from forge_map import earth_cut, surface
from forge_map.build import build
from forge_map.doc import MapDoc, Material
from forge_map.outline import Body, Outline


def hilly(shape: str | None, size: float, thickness: float, material: str | None = None, seed: int = 3) -> MapDoc:
    d = MapDoc(size=(size, size), seed=seed, outline=Outline(shape=shape) if shape else None,
               body=Body(kind="block", thickness=thickness, material=material),
               materials=[Material(id="grass", preset="grass"), Material(id="rock", preset="rock", color="#808890"),
                          Material(id="bricks", preset="bricks", tiling=3), Material(id="layers", preset="strata", color="#b06030")])
    d.terrain.generator, d.terrain.relief, d.terrain.height_scale, d.terrain.resolution = "hills", 0.6, size * 0.06, 129
    return d


def walls(d: MapDoc):
    return build(d, with_scatter=False).volume_meshes()[-1].parts[0]


def test_texture_has_topsoil_and_layers_and_repeats_across():
    mm = surface.material_maps(hilly(None, 100, 30).material(earth_cut.CUT), seed=1, procedural_size=256)
    a = np.asarray(mm.albedo, np.float32)
    assert a.shape[:2] == (256, 512) and mm.normal.size == (512, 256)
    rows = a.mean((1, 2))
    assert rows[:12].mean() < rows[60:].mean() * 0.7                                   # dark earth under the grass
    down, across = np.abs(np.diff(a.mean(2), axis=0)).mean(), np.abs(np.diff(a.mean(2), axis=1)).mean()
    assert down > across * 1.3                                                         # layers lie flat
    assert np.abs(a[:, 0] - a[:, -1]).mean() < np.abs(np.diff(a, axis=1)).mean() * 2   # no seam


@pytest.mark.parametrize("shape,size,thick", [(None, 120, 120), ("circle", 300, 300), ("circle", 200, 12)])
def test_topsoil_follows_the_ground_and_nothing_repeats_downward(shape, size, thick):
    d = hilly(shape, size, thick)
    p = walls(d)
    assert p.material == earth_cut.CUT
    v = p.uv[:, 1]
    assert 0 <= v.min() and v.max() <= 1
    surface_ = v < 0.01
    heights = p.vertices[surface_, 1]
    assert np.ptp(heights) > 0.5                                                       # hills at the edge, topsoil on all of them
    # meters per repeat across: several times the height, not a few meters
    around = np.pi * size if shape else 4 * size
    assert around / np.ptp(p.uv[:, 0]) > thick * 2.5
    assert np.isclose(np.ptp(p.uv[:, 0]) % 1, 0, atol=1e-3) or np.isclose(np.ptp(p.uv[:, 0]) % 1, 1, atol=1e-3)


def test_dents_are_small_go_in_and_leave_the_edges_alone():
    d = hilly("circle", 300, 300)
    p = walls(d)
    r = np.hypot(p.vertices[:, 0] - 150, p.vertices[:, 2] - 150)
    assert r.max() < 150.1 and 145 < r.min() < 149.5
    ends = (p.uv[:, 1] < 0.01) | (p.vertices[:, 1] < p.vertices[:, 1].min() + 0.01)
    assert np.allclose(r[ends], 150, atol=0.1)
    assert np.allclose(np.linalg.norm(p.normals, axis=1), 1, atol=1e-3)


def test_corners_of_a_cube_do_not_open():
    p = walls(hilly(None, 120, 120))
    # two columns of vertices per corner, at the same places
    corner = (np.abs(p.vertices[:, 0]) < 3) & (np.abs(p.vertices[:, 2]) < 3)
    at = np.round(p.vertices[corner], 3)
    _, n = np.unique(at, axis=0, return_counts=True)
    assert (n >= 2).sum() >= 5


def test_a_chosen_material_stays():
    p = walls(hilly(None, 120, 120, "bricks"))
    assert p.material == "bricks" and np.ptp(p.uv[:, 0]) == pytest.approx(480 / 3, rel=0.01)
    assert walls(hilly(None, 120, 120, "rock")).uv[:, 0].max() < 20                    # rock gets bigger with the wall
    d = hilly(None, 120, 120, "layers")
    assert walls(d).material == earth_cut.CUT and d.material(earth_cut.CUT).color == "#b06030"
    assert hilly(None, 120, 120).material(earth_cut.CUT).color == "#808890"
    assert earth_cut.CUT not in [m.id for m in d.materials]


def test_small_hole_and_plate():
    d = hilly("ring", 60, 20)
    p = walls(d)
    assert np.isfinite(p.vertices).all() and np.isfinite(p.uv).all()
    d.body.kind, d.body.thickness = "plate", 0.5
    p = walls(d)
    assert np.isfinite(p.normals).all() and p.uv[:, 1].max() < 0.3                     # a thin sheet shows its topsoil only


def test_open_world_river_goes_around_a_hole():
    from forge_map.templates import TemplateParams, generate

    d = generate("open_world", TemplateParams(size=600, seed=5, outline=Outline(shape="ring", hole=0.4), body=Body(), resolution=257))
    river = next(p for p in d.paths if p.kind == "river")
    r = np.hypot(*(np.array(river.points) - 300).T)
    assert r[:-2].min() > 120 + 25                                                      # not along the hole
