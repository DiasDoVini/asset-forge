"""Floating islands, bridges and tunnels: surfaces, meshes, reachability and the engine packages."""
from __future__ import annotations

import json

import numpy as np
import pytest

from forge_map import mesh, nav
from forge_map import volumes as vol
from forge_map.build import build
from forge_map.doc import Bridge, Island, MapDoc, MapObject, Material, ScatterItem, ScatterRule, Tunnel
from forge_map.validate import validate


def circle(x: float, y: float, r: float, n: int = 12) -> list[tuple[float, float]]:
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return [(float(x + r * np.cos(t)), float(y + r * np.sin(t))) for t in a]


@pytest.fixture
def doc() -> MapDoc:
    d = MapDoc(size=(100, 100), materials=[Material(id="grass", preset="grass"), Material(id="rock", preset="rock")])
    d.terrain.generator = "flat"
    d.terrain.base = 0.5
    d.terrain.height_scale = 30
    d.terrain.resolution = 201
    d.islands = [Island(id="a", polygon=circle(30, 30, 10)), Island(id="b", polygon=circle(62, 30, 8), altitude=30)]
    d.bridges = [Bridge(id="deck", points=[(38, 30), (56, 30)])]
    d.tunnels = [Tunnel(id="t", points=[(10, 80), (90, 80)])]
    d.objects = [MapObject(id="pad", kind="jump_pad", x=30, y=55, props={"target": [30, 30]}),
                 MapObject(id="relic", kind="artifact", x=62, y=30, on="b")]
    return MapDoc.model_validate(d.model_dump())


def test_layers_appear_with_the_first_volume(doc):
    assert {"islands", "tunnels"} <= {layer.id for layer in doc.layers}
    assert not {"islands", "tunnels"} & {layer.id for layer in MapDoc().layers}


def test_island_floats_and_carries_objects(doc):
    b = build(doc)
    a = b.volumes.islands["a"]
    assert a.bottom[a.edge > 0].min() > b.height_m.max()
    assert b.height_at(62, 30, "b") == pytest.approx(30, abs=1)
    assert b.height_at(62, 30) < 20
    assert b.target_height(30, 30) == pytest.approx(b.height_at(30, 30, "a"))


def test_tunnel_floor_keeps_cover_and_slope(doc):
    b = build(doc)
    p = b.volumes.tunnels["t"]
    s0, s1 = p.roof
    mid = (p.s > s0 + 3) & (p.s < s1 - 3)
    assert (p.ground - p.floor)[mid].min() >= p.tunnel.height + p.tunnel.cover * 0.5
    slope = np.degrees(np.arctan(np.abs(np.diff(p.floor) / np.diff(p.s))))
    assert slope.max() <= p.tunnel.max_slope + 0.01
    assert b.grid.holes.any()
    # the ground over the passage is untouched, the way down is open
    assert b.height_at(50, 80) == pytest.approx(b.height_at(50, 60), abs=0.1)
    assert b.height_at(10 + s0 * 0.7, 80) < b.height_at(50, 60) - 1


def test_every_place_can_be_reached(doc):
    b = build(doc)
    assert {"a", "b"} <= nav.reachable(b)
    checks = {c.id: c.ok for c in validate(b).checks}
    assert checks["islands"] and checks["islands.access"] and checks["bridges"]
    assert checks["tunnels"] and checks["tunnels.depth"] and checks["tunnels.mouths"]
    doc.bridges = []
    assert "b" not in nav.reachable(build(doc))


def test_scatter_on_islands_stays_on_top(doc):
    doc.scatter = [ScatterRule(id="s", items=[ScatterItem(kind="bush")], density=10, min_distance=2, on=["islands"])]
    b = build(doc)
    assert len(b.instances) > 5
    for it in b.instances:
        s = b.volumes.islands[it.on]
        assert s.contains(it.x, it.y) and s.edge_distance(it.x, it.y) >= 0.5


def test_tunnel_mouths_stay_clear_of_scatter(doc):
    doc.scatter = [ScatterRule(id="s", items=[ScatterItem(kind="bush")], density=20, min_distance=1.5)]
    b = build(doc)
    p = b.volumes.tunnels["t"]
    for it in b.instances:
        s, off = p.nearest(it.x, it.y)
        assert off > p.tunnel.width / 2 or p.roof[0] < s < p.roof[1]


def test_meshes_face_outside(doc):
    b = build(doc)
    vols = {v.id: v for v in b.volume_meshes()}
    assert set(vols) == {"a", "b", "deck", "t"}
    top, rock = vols["a"].parts
    assert top.normals[:, 1].min() > 0
    v, f = rock.vertices.astype(float), rock.faces
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    c = v[f].mean(1)
    middle = np.array([30, v[:, 1].mean() + 1, 30])
    assert (np.einsum("ij,ij->i", n, c - middle) > 0).mean() > 0.95
    floor, walls = vols["t"].parts[:2]
    assert floor.normals[:, 1].min() > 0.9
    # the walls are seen from inside: their normals point to the middle of the passage
    assert (walls.normals[:, 2] * (80 - walls.vertices[:, 2])).min() > -1e-3
    for x in b.volume_meshes():
        for p in x.parts:
            assert np.isfinite(p.uv).all() and p.faces.max() < len(p.vertices)


def test_terrain_mesh_opens_at_the_mouths(doc):
    b = build(doc)
    _, with_holes, _ = mesh.terrain_arrays(b, 1025)
    doc.tunnels = []
    _, full, _ = mesh.terrain_arrays(build(doc), 1025)
    assert len(full) - len(with_holes) == 2 * int(b.grid.holes.sum())


@pytest.mark.parametrize("engine", ["godot", "unity", "unreal"])
def test_engine_packages_carry_the_volumes(doc, engine, tmp_path):
    from importlib import import_module

    doc.name = "isles"
    b = build(doc)
    import_module(f"forge_map.engines.{engine}").export(b, tmp_path)
    names = {p.name for p in tmp_path.rglob("*") if p.is_file()}
    assert "volumes.glb" in names
    if engine == "unity":
        vols = json.loads(next(tmp_path.rglob("*.volumes.json")).read_text(encoding="utf-8"))["volumes"]
        assert {v["kind"] for v in vols} == {"island", "bridge", "tunnel"}
        assert all(len(v["positions"]) == len(v["normals"]) for v in vols)
        holes = np.frombuffer(next(tmp_path.rglob("holes.raw")).read_bytes(), np.uint8)
        side = int(round(len(holes) ** 0.5))
        assert side * side == len(holes) and 0 < holes.sum() < len(holes) * 0.05
    if engine == "unreal":
        assert "holes.png" in names


def test_untouched_maps_have_no_volumes():
    b = build(MapDoc(size=(64, 64)))
    assert b.grid.holes is None and b.volume_meshes() == [] and not vol.Volumes().surface("x")
