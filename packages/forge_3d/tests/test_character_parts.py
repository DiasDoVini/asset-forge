"""Characters by parts: the geometry of joining, the rig's extra bones, and the bookkeeping of a build."""
import json
import re
import struct

import numpy as np
import pytest
import trimesh
from PIL import Image

from forge_3d.character_parts import cape, fit, flow, prompts, refs, rig
from forge_3d.geometry import skeleton as sk
from forge_3d.geometry.anim import SKIN_KEY, Clip, Key, Part, Rig, Skin, Track, export_glb, join_pieces, load_skin, save_skin, skin_pieces
from forge_3d.geometry.pbr import PBRMaps, with_maps


def painted(mesh: trimesh.Trimesh, color) -> trimesh.Trimesh:
    uv = np.random.default_rng(0).random((len(mesh.vertices), 2))
    mesh = trimesh.Trimesh(mesh.vertices, mesh.faces, process=False)
    mesh.visual = trimesh.visual.TextureVisuals(uv=uv, material=trimesh.visual.material.PBRMaterial())
    return with_maps(mesh, PBRMaps(Image.new("RGB", (16, 16), color), None, None, None))


def test_clip_cuts_triangles_at_the_line():
    box = painted(trimesh.creation.box((1, 1, 1)).subdivide(), (200, 10, 10))
    cut = fit.clip(box, 0.13 - np.asarray(box.vertices)[:, 1])
    assert cut.bounds[1][1] == pytest.approx(0.13)
    assert cut.bounds[0][1] == pytest.approx(-0.5)
    assert len(cut.visual.uv) == len(cut.vertices)
    only = np.zeros(len(box.faces), bool)
    assert len(fit.clip(box, 0.13 - np.asarray(box.vertices)[:, 1], only=only).faces) == len(box.faces)


def test_tones_tell_skin_from_hair_in_the_shade():
    t = fit.Tones(np.array([0.85, 0.6, 0.5]), np.array([0.3, 0.15, 0.08]))
    assert t.distinct
    assert t.is_skin(np.array([[0.55, 0.39, 0.33]])).all()          # shaded skin
    assert t.is_hair(np.array([[0.2, 0.1, 0.05]])).all()
    assert not t.is_skin(np.array([[0.1, 0.2, 0.8]])).any()         # blue cloth
    assert not t.is_hair(np.array([[0.1, 0.2, 0.8]])).any()


def test_profile_helpers_are_periodic():
    p = np.full(fit.BINS, np.nan)
    p[3], p[40] = 1.0, 2.0
    full = fit._fill(p, 0.01)
    assert np.isfinite(full).all() and full.min() >= 0.99 and full.max() <= 2.01
    assert fit._at(full, np.array([-np.pi]))[0] == pytest.approx(fit._at(full, np.array([np.pi - 1e-9]))[0], abs=1e-6)


JOINTS = {"root": (None, (0, 0, 0)), "pelvis": ("root", (0, 1.0, 0)), "spine_01": ("pelvis", (0, 1.1, 0)), "spine_02": ("spine_01", (0, 1.2, 0)),
          "spine_03": ("spine_02", (0, 1.35, 0)), "neck_01": ("spine_03", (0, 1.5, 0)), "Head": ("neck_01", (0, 1.58, 0.01)),
          "Head_leaf": ("Head", (0, 1.78, 0.01))}
for s, d in (("l", 1), ("r", -1)):
    JOINTS |= {f"clavicle_{s}": ("spine_03", (0.03 * d, 1.45, 0)), f"upperarm_{s}": (f"clavicle_{s}", (0.18 * d, 1.45, 0)),
               f"lowerarm_{s}": (f"upperarm_{s}", (0.3 * d, 1.22, 0)), f"hand_{s}": (f"lowerarm_{s}", (0.4 * d, 1.0, 0)),
               f"index_01_{s}": (f"hand_{s}", (0.44 * d, 0.92, 0.03)), f"middle_01_{s}": (f"hand_{s}", (0.44 * d, 0.92, 0.0)),
               f"pinky_01_{s}": (f"hand_{s}", (0.44 * d, 0.92, -0.03)),
               f"thigh_{s}": ("pelvis", (0.09 * d, 0.95, 0)), f"calf_{s}": (f"thigh_{s}", (0.1 * d, 0.5, 0)),
               f"foot_{s}": (f"calf_{s}", (0.1 * d, 0.08, 0)), f"ball_{s}": (f"foot_{s}", (0.1 * d, 0.02, 0.12))}


@pytest.fixture(scope="module")
def person():
    pos = {k: np.array(p, float) for k, (_, p) in JOINTS.items()}
    def limb(a, b, r):
        return trimesh.creation.cylinder(radius=r, segment=[pos[a], pos[b]], sections=16).subdivide()
    body = trimesh.util.concatenate([trimesh.creation.box((0.32, 0.55, 0.2), trimesh.transformations.translation_matrix((0, 1.2, 0))).subdivide().subdivide()]
                                    + [limb(f"{a}_{s}", f"{b}_{s}", r) for s in "lr" for a, b, r in
                                       (("upperarm", "lowerarm", 0.04), ("lowerarm", "hand", 0.035), ("thigh", "calf", 0.07), ("calf", "foot", 0.05))])
    body.apply_translation([0, -body.bounds[0][1], 0])
    head = trimesh.creation.icosphere(3, 0.12)
    head.apply_translation([0, 1.68, 0.01])
    skel = sk.Skeleton([sk.Joint(n, p, np.array(q, float), n not in ("root", "Head_leaf")) for n, (p, q) in JOINTS.items()], template="humanoid-unreal")
    return painted(body, (30, 60, 200)), painted(head, (220, 160, 130)), skel


@pytest.fixture
def no_blender(monkeypatch):
    monkeypatch.setattr("forge_3d.blender.find", lambda: None)


@pytest.fixture
def rigged(person, no_blender):
    body, head, skel = person
    joints = {j.name: j.position for j in skel.joints}
    cloak = cape.make(body, joints)
    lm = fit.landmarks(body, head, joints)
    sword = fit.place_item(painted(trimesh.creation.box((0.05, 1.0, 0.02)), (90, 90, 90)), "hand_r", lm)
    orb = fit.place_item(painted(trimesh.creation.icosphere(1, 0.1), (90, 200, 90)), "floating", lm)
    return rig.build(body, head, skel, [rig.Item("sword", "hand_r", sword), rig.Item("magic orb", "floating", orb)], cloak)


def test_cape_without_blender_hangs_behind(person, no_blender):
    body, _, skel = person
    notes = []
    m = cape.make(body, {j.name: j.position for j in skel.joints}, length=0.8, on_log=notes.append)
    assert any("Blender" in n for n in notes)
    assert m.bounds[1][1] == pytest.approx(1.5, abs=0.12) and 0.1 < m.bounds[0][1] < 0.5
    low = np.asarray(m.vertices)[np.asarray(m.vertices)[:, 1] < 0.9]
    assert low[:, 2].max() < -0.05


def test_held_item_leaves_the_hand_on_the_thumb_side(person):
    _, _, skel = person
    joints = {j.name: j.position for j in skel.joints}
    for side in "lr":
        grip, along, across, palm = fit.hand_frame(joints, side)
        assert across[2] > 0.9                                  # thumbs forward
        assert palm[0] * (1 if side == "r" else -1) > 0.5       # palms towards the body
    body, head, _ = person
    lm = fit.landmarks(body, head, joints)
    s = fit.place_item(trimesh.creation.box((0.05, 1.0, 0.02)), "hand_r", lm, grip=0.1, size=1.0)
    axis = s.extents
    assert np.argmax(axis) == 2 and s.bounds[1][2] > 0.8 and s.bounds[0][2] < 0


def test_rig_has_cloth_weapon_and_prop_bones(rigged):
    names = [b.name for b in rigged.rig.bones]
    assert {"weapon_r", "prop_magic_orb", "cape_01_01", "cape_05_05"} <= set(names)
    assert rigged.rig.part("weapon_r").parent == "hand_r" and rigged.rig.part("cape_03_01").parent == "spine_03"
    assert np.allclose(rigged.weights.sum(1), 1, atol=1e-5)
    pieces = skin_pieces(rigged.mesh)
    assert list(pieces) == ["body", "head", "cape", "sword", "magic_orb"]
    start = sum(len(pieces[p].vertices) for p in ("body", "head", "cape"))
    assert (rigged.joints[start:start + len(pieces["sword"].vertices), 0] == names.index("weapon_r")).all()


def test_cloth_motion_closes_the_loop_and_keeps_out_of_the_legs(rigged):
    walk = Clip(name="Sway_Loop", duration=1.0, loop=True, tracks=[Track(part="spine_03", keys=[
        Key(t=t, rotation_deg=(0, 25 * np.sin(2 * np.pi * t), 0)) for t in np.linspace(0, 1, 9)])])
    out = rig.add_motion(rigged, [walk])[0]
    tracks = {t.part: t for t in out.tracks}
    chain = tracks["cape_03_03"].keys
    assert chain[0].rotation_deg == pytest.approx(chain[-1].rotation_deg, abs=1.0)
    assert max(abs(a) for t in tracks.values() if t.part.startswith("cape") for k in t.keys for a in k.rotation_deg) < 120
    bob = tracks["prop_magic_orb"].keys
    assert bob[0].position == pytest.approx(bob[-1].position, abs=1e-6) and max(k.position[1] for k in bob) > 0.005


def test_pieces_survive_file_and_export(tmp_path, rigged):
    skin = Skin()
    save_skin(rigged.mesh, tmp_path / "mesh.glb", skin)
    assert [p.name for p in skin.pieces] == list(skin_pieces(rigged.mesh))
    back = load_skin(tmp_path / "mesh.glb", skin)
    assert np.allclose(back.vertices, rigged.mesh.vertices, atol=1e-5)
    path = export_glb(rigged.rig, {SKIN_KEY: back}, [], tmp_path / "out.glb", skin=(rigged.joints, rigged.weights))
    raw = path.read_bytes()
    doc = json.loads(raw[20:20 + struct.unpack("<I", raw[12:16])[0]])
    skinned = [n for n in doc["nodes"] if "skin" in n]
    assert len(skinned) == 5 and len(doc["skins"]) == 1


def test_edited_mesh_forgets_its_pieces():
    a, b = trimesh.creation.box(), trimesh.creation.icosphere(1)
    joined = join_pieces({"a": a, "b": b})
    assert list(skin_pieces(joined.copy())) == ["a", "b"]
    joined.update_faces(np.arange(len(joined.faces)) > 0)
    assert skin_pieces(joined) == {}


def test_glb_textures_become_jpeg(tmp_path):
    from forge_3d.character_parts.finish import compact_glb

    m = painted(trimesh.creation.icosphere(2), (200, 10, 10))
    noise = Image.fromarray(np.random.default_rng(0).integers(0, 255, (256, 256, 3), dtype=np.uint8))
    m = with_maps(m, PBRMaps(noise, None, None, None))
    path = tmp_path / "a.glb"
    m.export(path)
    before = path.stat().st_size
    compact_glb(path)
    assert path.stat().st_size < before
    assert len(trimesh.load(path, force="mesh").faces) == len(m.faces)


# ---- references ----

def test_head_crop_of_a_full_body_picture():
    im = Image.new("RGB", (400, 800), (200, 200, 205))
    im.paste((40, 60, 160), (140, 160, 260, 760))
    im.paste((210, 160, 130), (170, 60, 230, 160))
    x0, y0, x1, y1 = refs.head_crop(im)
    assert x0 < 170 and x1 > 230 and y0 <= 60 and 160 < y1 < 400
    assert refs.head_crop(im.crop((100, 40, 300, 240))) is None      # already a close-up


def test_prompts_name_what_to_remove_and_keep():
    text = prompts.body(["cape", "sword"], "blue tunic and brown boots")
    assert "Remove the cape and sword." in text and "blue tunic and brown boots" in text and "separated fingers" in text
    assert "{" not in text + prompts.head() + prompts.item("round shield", "held")
    assert "exact same head, unchanged" in prompts.head(["crown"]) and "the crown" in prompts.head(["crown"])
    assert not re.search("hair|beard|glove|bare", prompts.head() + prompts.body())      # the editor adds whatever is named
    assert "hair is pinned up" in prompts.body(hair_up=True)


# ---- the build ----

def _build(**spec) -> flow.Build:
    return flow.Build(name="royal-knight", concept="knight@v001", spec={"seed": 1, **spec})


def _finish(b: flow.Build, status="approved") -> None:
    """Pretend every step was made."""
    p = b.params()
    for step, needs, _ in flow.order(p):
        b.steps[step] = flow.Step(id=step, status=status, asset=f"{step.replace(':', '-')}@v001", inputs={n: b.steps[n].asset for n in needs},
                                  config=flow._digest(flow.config_of(step, p, b.concept)))


def todo(b):
    return [s["id"] for s in flow.plan(b) if s["todo"]]


ITEMS = [{"name": "sword", "slot": "hand_r"}, {"name": "Pointed Hat", "slot": "head_top"}]


def test_new_build_starts_with_the_references():
    b = _build(items=ITEMS)
    assert flow.view(b)["runnable"] == ["head_ref", "body_ref", "item_ref:sword", "item_ref:pointed-hat"]
    assert flow.taken_off(_build(items=ITEMS, cape={}).params()) == ["cape", "sword", "Pointed Hat"]


def test_redoing_the_head_leaves_the_body_alone():
    b = _build(items=ITEMS)
    _finish(b)
    assert todo(b) == [] and flow.view(b)["finished"]
    flow.review(b, redo=["head_3d"])
    assert todo(b) == ["head_3d", "assembly", "finish"]
    assert b.steps["head_3d"].history == ["head_3d@v001"] and b.steps["head_3d"].seed_offset == 1


def test_moving_an_item_only_assembles_again():
    b = _build(items=ITEMS)
    _finish(b)
    b.spec["items"] = [{**ITEMS[0], "placement": {"offset": [0, 0.1, 0]}}, ITEMS[1]]
    assert todo(b) == ["assembly", "finish"]
    b.spec["animations"] = {"sets": ["all"]}
    b.spec["items"] = ITEMS
    assert todo(b) == ["finish"]


def test_review_gates_the_next_stage():
    b = _build()
    p = b.params()
    for s in ("head_ref", "body_ref"):
        b.steps[s] = flow.Step(id=s, status="review", asset=f"{s}@v001", config=flow._digest(flow.config_of(s, p, b.concept)))
    assert flow.view(b)["waiting"] == ["head_ref", "body_ref"] and flow.view(b)["runnable"] == []
    flow.review(b, approve=["head_ref"])
    assert flow.view(b)["runnable"] == ["head_3d"]
    flow.review(b, approve=["all"])
    assert flow.view(b)["runnable"] == ["head_3d", "body_3d"]
    with pytest.raises(ValueError):
        flow.review(b, approve=["tail_ref"])


def test_state_is_saved_and_names_are_safe(tmp_path):
    class P:
        root = tmp_path
    flow.save(P, _build())
    assert flow.load(P, "royal-knight").concept == "knight@v001"
    assert [b.name for b in flow.listed(P)] == ["royal-knight"]
    with pytest.raises(KeyError):
        flow.load(P, "../royal-knight")


def test_pipeline_runs_stage_by_stage(tmp_path, monkeypatch):
    """The orchestrator with the heavy steps replaced: stops for review, goes on, resumes after a failure, redoes one part."""
    from forge_core.project import Project
    from forge_core.runner import run_pipeline

    project = Project.create(tmp_path / "p")
    concept = tmp_path / "concept.png"
    Image.new("RGB", (64, 96), (120, 90, 60)).save(concept)
    made, broken, version = [], {"body_3d"}, iter(range(1, 99))

    def produce(self, ctx, b, p, name, seed, span):
        if name in broken:
            raise RuntimeError("no memory")
        made.append(name)
        return f"{name}@v{next(version):03d}"
    monkeypatch.setattr(flow.CharacterParts, "_produce", produce)
    monkeypatch.setattr(flow.CharacterParts, "_preview", lambda *a: None)

    def go(**params):
        return run_pipeline(project, "3d.character_parts", params, asset="royal-knight")

    go(input_asset=str(concept), seed=5)
    assert made == ["head_ref", "body_ref"]
    with pytest.raises(RuntimeError):
        go(approve=["all"])
    assert flow.load(project, "royal-knight").steps["body_3d"].status == "failed"
    broken.clear()
    go()                                                         # resumes: the head is not made twice
    assert made == ["head_ref", "body_ref", "head_3d", "body_3d"]
    made.clear()
    av = go(mode="one_shot", approve=["all"])
    assert made == ["assembly", "finish"] and av.extra["character_build"]["finished"]
    made.clear()
    go(redo=["head_3d"], mode="one_shot")
    assert made == ["head_3d", "assembly", "finish"]

    def approving(self, ctx, b, p, name, seed, span):            # someone approves the body while the head is being made
        if name == "head_ref":
            other = flow.load(ctx.project, b.name)
            flow.review(other, ["body_ref"])
            flow.save(ctx.project, other)
        return produce(self, ctx, b, p, name, seed, span)
    go(redo=["body_ref"], mode="review")
    monkeypatch.setattr(flow.CharacterParts, "_produce", approving)
    made.clear()
    go(redo=["head_ref"])
    assert made == ["head_ref", "body_3d"]


# ---- server, agents, generation ----

@pytest.fixture
def served(tmp_path, monkeypatch):
    from forge_core.config import get_settings
    from forge_core.project import Project

    monkeypatch.setenv("FORGE_PROJECTS_DIR", str(tmp_path))
    get_settings.cache_clear()
    project = Project.create(tmp_path / "game", name="Game")
    b = _build(items=ITEMS)
    _finish(b, "review")
    b.steps["head_ref"].preview = "royal-knight/head_ref.jpg"
    (flow.folder(project) / "royal-knight").mkdir(parents=True)
    Image.new("RGB", (40, 60), (200, 150, 120)).save(flow.folder(project) / b.steps["head_ref"].preview)
    flow.save(project, b)
    yield project
    get_settings.cache_clear()


def test_routes_show_the_build_and_take_verdicts(served):
    from fastapi.testclient import TestClient
    from forge_core.config import get_settings
    from forge_core.server import create_app

    url = "/api/projects/game/characters"
    with TestClient(create_app(get_settings(), isolate_jobs=False), base_url="http://127.0.0.1:8765") as c:
        (build,) = c.get(url).json()
        head = next(s for s in build["steps"] if s["id"] == "head_ref")
        assert c.get(head["preview_url"]).headers["content-type"] == "image/jpeg"
        out = c.post(f"{url}/royal-knight/review", json={"approve": ["head_ref"], "redo": ["body_ref"]}).json()
        states = {s["id"]: s for s in out["steps"]}
        assert states["head_ref"]["status"] == "approved" and states["body_ref"]["todo"] and states["body_3d"]["todo"]
        assert not states["head_3d"]["todo"]
        assert c.post(f"{url}/royal-knight/review", json={"approve": ["tail"]}).status_code == 422
        assert c.get(f"{url}/nobody").status_code == 404 and c.get("/api/projects/none/characters").status_code == 404


def test_agent_sees_the_build_with_pictures(served):
    from forge_core import mcp_server

    assert json.loads(mcp_server.character_build("game")[0])[0]["name"] == "royal-knight"
    out = mcp_server.character_build("game", "royal-knight")
    assert "head_ref" in json.loads(out[0])["waiting"] and out[1] == "head_ref" and not isinstance(out[2], str)
    with pytest.raises(ValueError):
        mcp_server.character_build("game", "nobody")


def test_spine_takes_the_curve_of_the_reference():
    ref = {"pelvis": np.array([0, 0.9, 0]), "spine_01": np.array([0, 1.0, 0.03]), "spine_02": np.array([0, 1.12, 0.04]),
           "spine_03": np.array([0, 1.27, 0.035]), "neck_01": np.array([0, 1.5, 0.03])}
    bent = {k: sk.Joint(k, None, v + [0, 0, {"spine_03": 0.09, "pelvis": -0.05}.get(k, 0)]) for k, v in ref.items()}
    fit.spine_joints(bent, ref)
    names = list(ref)
    for a, b in zip(names, names[1:]):
        want, got = ref[b] - ref[a], bent[b].position - bent[a].position
        assert np.degrees(np.arccos(want @ got / np.linalg.norm(want) / np.linalg.norm(got))) < 3


def test_diffused_weights_agree_across_texture_seams():
    a = trimesh.creation.icosphere(2)
    split = trimesh.Trimesh(a.triangles.reshape(-1, 3), np.arange(len(a.faces) * 3).reshape(-1, 3), process=False)
    x = rig._diffuse(split, (split.vertices[:, 1] > 0).astype(float), 5)
    _, ids = np.unique(split.vertices.round(6), axis=0, return_inverse=True)
    spread = [np.ptp(x[ids.ravel() == i]) for i in range(20)]
    assert max(spread) < 1e-9 and 0 < x.mean() < 1


def test_rim_teeth_are_smoothed_and_the_rest_stays():
    tube = trimesh.creation.cylinder(radius=1, height=2, sections=48).subdivide().subdivide()
    c = tube.triangles_center
    teeth = 0.4 + 0.2 * np.sin(12 * np.arctan2(c[:, 1], c[:, 0]))
    cut = fit.keep_faces(tube, (c[:, 2] < teeth) & (np.hypot(c[:, 0], c[:, 1]) > 0.95))
    near = np.asarray(cut.vertices)[:, 2] > 0
    out = fit.even_rim(cut, near)
    def roughness(m):
        g = m.copy()
        g.merge_vertices(merge_tex=True, merge_norm=True)
        e = g.edges_sorted[trimesh.grouping.group_rows(g.edges_sorted, require_count=1)]
        e = e[g.vertices[e].mean(1)[:, 2] > 0]
        return np.abs(g.vertices[e[:, 0], 2] - g.vertices[e[:, 1], 2]).mean()
    assert roughness(out) < 0.6 * roughness(cut)
    assert np.allclose(out.vertices[~near], cut.vertices[~near])


def test_same_hue_in_the_shade_but_not_greys():
    red = np.array([0.7, 0.3, 0.2])
    assert fit.same_hue(red[None] * 0.4, red).all() and not fit.same_hue(np.array([[0.2, 0.3, 0.7]]), red).any()
    assert not fit.same_hue(np.array([[0.5, 0.5, 0.5]]), np.array([0.6, 0.6, 0.62])).any()


def test_crumbs_on_the_collar_go_but_its_trim_stays(monkeypatch):
    tube = trimesh.creation.cylinder(radius=0.07, height=0.1, sections=64)
    for _ in range(3):
        tube = tube.subdivide()
    tube.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
    c = tube.triangles_center
    colors = np.tile([0.0, 0.1, 0.4], (len(c), 1))
    speck = np.linalg.norm(c - c[np.argmax(c[:, 0] + c[:, 1])], axis=1) < 0.004
    trim = np.abs(c[:, 1] - 0.02) < 0.004
    colors[speck | trim] = [0.9, 0.7, 0.3]
    monkeypatch.setattr(fit, "face_colors", lambda m: colors)
    crumbs = fit.rim_crumbs(tube, np.zeros(2), 0.03, 1.75)
    assert crumbs[speck].all() and not crumbs[~speck].any()


def test_rib_cage_stays_in_one_piece():
    index = {n: i for i, n in enumerate(("pelvis", "spine_01", "spine_02", "spine_03", "upperarm_l"))}
    pos = {"pelvis": np.array([0, 1.0, 0]), "neck_01": np.array([0, 1.5, 0])}
    points = np.array([[0, 1.0, 0], [0, 1.4, 0]])
    w = np.array([[0.7, 0.3, 0, 0, 0], [0, 0.2, 0.3, 0.3, 0.2]])
    out = rig.firm_chest(points, w, index, pos)
    assert np.allclose(out[0], w[0]) and np.allclose(out[1], [0, 0, 0, 0.8, 0.2])


def test_leg_under_an_apron_moves_with_it_and_is_tucked_in():
    leg = trimesh.creation.cylinder(radius=0.07, height=0.8, sections=48)
    for _ in range(3):
        leg = leg.subdivide()
    leg.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
    leg.apply_translation([0, 0.6, 0])
    gx, gy = np.meshgrid(np.linspace(-0.15, 0.15, 31), np.linspace(0.6, 0.9, 31))
    grid = np.arange(31 * 31).reshape(31, 31)
    a, b, c, d = (g.ravel() for g in (grid[:-1, :-1], grid[:-1, 1:], grid[1:, 1:], grid[1:, :-1]))
    apron = trimesh.Trimesh(np.column_stack([gx.ravel(), gy.ravel(), np.full(gx.size, 0.12)]),
                            np.vstack([np.column_stack([a, b, c]), np.column_stack([a, c, d])]), process=False)
    both = trimesh.util.concatenate([leg, apron])
    w = np.zeros((len(both.vertices), 2))
    w[:len(leg.vertices), 0], w[len(leg.vertices):, 1] = 1, 1
    pos = {"thigh_l": np.array([0, 0.95, 0]), "thigh_r": np.array([0, 0.95, 0]), "calf_l": np.array([0, 0.45, 0]), "calf_r": np.array([0, 0.45, 0])}
    mesh, out = rig.follow_cover(both, w, pos, 1.8)
    v = np.asarray(both.vertices)[:len(leg.vertices)]
    front = (v[:, 2] > 0.06) & (np.abs(v[:, 1] - 0.8) < 0.05)
    back = (v[:, 2] < -0.05)
    assert out[:len(v)][front, 1].min() > 0.8 and (np.asarray(mesh.vertices)[:len(v)][front, 2] < v[front, 2] - 0.01).all()
    assert np.allclose(out[:len(v)][back], w[:len(v)][back])
    assert np.allclose(out[len(v):], w[len(v):])


# ---- views, draft quality, skin ----

def test_changing_the_back_remakes_the_body_but_not_its_reference():
    b = _build()
    _finish(b)
    b.spec["body"] = {"back": "guess"}
    assert todo(b)[0] == "body_3d" and "body_ref" not in todo(b) and "head_3d" not in todo(b)


def test_skin_is_matched_without_burning_it():
    gain = fit.skin_gain([0.9, 0.7, 0.55], [0.6, 0.42, 0.32])
    assert (gain >= 0.65).all() and (gain <= 1.5).all()
    assert (gain * np.array([0.6, 0.42, 0.32])).max() <= 0.93
    assert np.allclose(fit.skin_gain([0.1, 0.3, 0.9], [0.8, 0.55, 0.4]), 1)          # blue visor: not skin


def test_body_is_made_from_front_and_back(monkeypatch):
    """The step of the body, with the pipelines it calls replaced."""
    from types import SimpleNamespace

    asked = []

    def run(project, pipeline, params, asset=None, **kw):
        asked.append((pipeline, params))
        return SimpleNamespace(ref=f"{asset}@v001")
    monkeypatch.setattr(flow, "run_pipeline", run, raising=False)
    monkeypatch.setattr("forge_core.runner.run_pipeline", run)
    monkeypatch.setattr(flow, "_is_mesh", lambda ctx, ref: False)
    monkeypatch.setattr(flow.CharacterParts, "_free_images", lambda *a: None)
    ctx = SimpleNamespace(project=None, _cancel=None, comfy_url=None, log=lambda m: None, progress=lambda v, m=None: None)
    for body, sides, steps in (({}, {"back": "royal-knight-body-back@v001"}, 25), ({"back": "guess"}, {}, 25),
                               ({"side_views": {"back": "mine@v002"}}, {"back": "mine@v002"}, 12)):
        b = _build(body=body, **({"quality": "draft"} if steps == 12 else {}))
        _finish(b)
        asked.clear()
        flow.CharacterParts()._produce(ctx, b, b.params(), "body_3d", 7, (0, 1))
        pipeline, params = asked[-1]
        assert pipeline == "3d.image_to_3d" and params["side_views"] == sides and params["trellis"]["steps"] == steps
        assert [p for p, _ in asked[:-1]] == (["2d.view"] if sides and not body else [])
