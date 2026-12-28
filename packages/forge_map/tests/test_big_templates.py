"""The two templates built around height and distance: MOBA for VR and battle royale."""
from __future__ import annotations

import math

import numpy as np
import pytest

from forge_map.build import build
from forge_map.terrain import evaluate
from forge_map.templates import TEMPLATES, TemplateParams, generate
from forge_map.validate import validate


def make(template: str, size: float | None = None, resolution: int = 257, **kw):
    return generate(template, TemplateParams(size=size or TEMPLATES[template].default_size, resolution=resolution, **kw))


@pytest.mark.parametrize("lanes,center", [(None, "island"), (3, "crater"), (2, "temple"), (3, "plateau")])
def test_moba_vr_is_a_valid_moba(lanes, center):
    d = make("moba_vr", lanes=lanes, seed=2, options={"center": center})
    rep = validate(build(d))
    assert rep.ok, rep.to_markdown()
    bad = {c.id for c in rep.checks if not c.ok and c.level != "info"}
    assert not bad & {"moba.symmetry", "tunnels.ways", "tunnels.mouths", "islands.access", "vr.width"}, rep.to_markdown()
    assert rep.stats["lanes"] == (lanes or 2)
    assert any(i.id == "island-center" for i in d.islands) == (center == "island")


def test_moba_vr_lanes_run_at_different_heights():
    d = make("moba_vr", seed=5)
    b = build(d)
    mid = d.size[0] / 2
    high, low = b.height_at(mid, d.size[1] * 0.15), b.height_at(mid, d.size[1] * 0.85)
    assert high - low > d.terrain.height_scale * 0.4


def test_mirrored_terrain_is_the_same_for_both_teams():
    d = make("moba_vr", seed=3, options={"tunnels": "no"})
    hm, _ = evaluate(d)
    assert np.abs(hm - hm[:, ::-1]).max() < 0.04


@pytest.mark.parametrize("land,pois", [("island", "9"), ("inland", "6")])
def test_battle_royale_places_are_linked_and_zones_close(land, pois):
    d = make("battle_royale", seed=4, resolution=385, options={"land": land, "pois": pois})
    rep = validate(build(d))
    assert rep.ok, rep.to_markdown()
    assert rep.stats["places"] == int(pois) and rep.stats["loot"] > 30 and rep.stats["vehicles"] >= 3
    for a, b in zip(d.zones, d.zones[1:]):
        assert math.hypot(a.x - b.x, a.y - b.y) + b.radius <= a.radius + 0.5
    assert (d.terrain.water_level is None) == (land == "inland")


def test_options_can_leave_things_out_and_unknown_values_fall_back():
    d = make("battle_royale", options={"islands": "no", "tunnels": "no", "land": "moon"})
    assert not d.islands and not d.tunnels and d.terrain.water_level is not None


def test_validator_finds_a_place_that_cannot_be_reached():
    d = make("battle_royale", seed=1, resolution=385)
    landing = next(o for o in d.objects if o.kind == "landing")
    landing.x = landing.y = 3.0                    # out in the sea
    rep = validate(build(d))
    assert not next(c for c in rep.checks if c.id == "br.reach").ok


def test_same_seed_same_map():
    assert make("battle_royale", seed=9).to_json() == make("battle_royale", seed=9).to_json()


@pytest.mark.parametrize("template", ["moba_vr", "battle_royale"])
def test_big_objects_stand_level(template):
    import numpy as np

    from forge_map.kinds import kind

    d = generate(template, TemplateParams(size=TEMPLATES[template].default_size, seed=1))
    b = build(d)
    y, x = np.mgrid[:b.grid.rows, :b.grid.cols] * b.grid.cell
    for o in d.objects:
        if o.kind in ("spawn", "core", "tower", "shop", "building") and not o.on:
            r = (o.radius or kind(o.kind).radius) * o.scale * 0.8
            under = b.heights[np.hypot(x - o.x, y - o.y) <= r] * d.terrain.height_scale
            assert np.ptp(under) < 0.6 * r + 0.2, o.id
