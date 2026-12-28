"""Racing, tower defense, shooter, capture, dungeon, open world and the VR layouts: every option passes its own rules."""
from __future__ import annotations

import itertools

import pytest

from forge_map.build import build
from forge_map.templates import TEMPLATES, TemplateParams, generate
from forge_map.validate import validate

GAMES = ["shooter", "capture", "racing", "tower_defense", "dungeon", "vr_arena", "vr_waves", "vr_climb", "vr_hub"]


def make(name: str, seed: int = 1, resolution: int = 257, **options):
    return generate(name, TemplateParams(size=TEMPLATES[name].default_size, seed=seed, resolution=resolution, options=options))


def report(d):
    return validate(build(d))


def check(rep, cid: str):
    return next(c for c in rep.checks if c.id == cid)


CASES = [(n, dict(zip([o.id for o in TEMPLATES[n].options], c))) for n in GAMES
         for c in itertools.product(*[o.choices for o in TEMPLATES[n].options])]


@pytest.mark.parametrize("name,options", CASES, ids=lambda v: v if isinstance(v, str) else "-".join(v.values()))
def test_every_option_passes_its_rules(name, options):
    rep = report(make(name, 3, **options))
    bad = [c for c in rep.checks if not c.ok and c.level != "info" and c.id != "assets.missing"]
    assert rep.ok and not bad, bad


@pytest.mark.parametrize("goal,river", [("survival", "yes"), ("extraction", "no")])
def test_open_world(goal, river):
    d = make("open_world", 2, 385, goal=goal, river=river)
    b = build(d)
    rep = validate(b)
    assert rep.ok, rep.to_markdown()
    assert (len(b.grid.water.falls) >= 2) == (river == "yes")
    assert sum(o.kind == "extraction" for o in d.objects) == (3 if goal == "extraction" else 0)


def test_same_seed_same_map():
    for name in ("racing", "dungeon", "vr_climb"):
        assert make(name, 7).to_json() == make(name, 7).to_json()


def test_maps_survive_a_round_trip():
    from forge_map.doc import parse

    d = make("vr_climb")
    assert {"islands", "gameplay"} <= {la.id for la in d.layers}
    assert parse(d.model_dump(mode="json")).to_json() == d.to_json()


def test_rules_notice_what_is_wrong():
    d = make("racing")
    marks = [o for o in d.objects if o.kind == "checkpoint"]
    marks[2].props["order"], marks[5].props["order"] = 5, 2
    assert not check(report(d), "race.order").ok
    marks[1].x = marks[1].y = 4.0
    assert not check(report(d), "race.checkpoints").ok

    d = make("dungeon")
    d.paths, d.terrain.ops = [], []                 # no corridors: every room is shut
    assert not check(report(d), "game.reach").ok

    d = make("vr_climb")
    d.objects = [o for o in d.objects if o.id != "obj-wall-3"]
    assert not check(report(d), "climb.reach").ok

    d = make("shooter")
    game = d.meta["game"]                           # the sides trade places
    game["attackers"], game["defenders"] = game["defenders"], game["attackers"]
    assert not check(report(d), "fps.timing").ok


def test_vr_layouts_have_anchors_and_a_play_area():
    for name in ("vr_arena", "vr_waves", "vr_climb", "vr_hub"):
        d = make(name)
        assert d.meta["vr"] and d.meta["game"]["play_area_m"] > 0
        assert sum(o.kind == "teleport_anchor" for o in d.objects) >= 3
