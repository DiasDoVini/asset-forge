"""Meshy and Tripo pipelines against a fake of both APIs: nothing here touches the network."""
import base64
import io
import json
import struct

import httpx
import numpy as np
import pytest
import trimesh
from forge_core import Project, cloud3d, run_pipeline
from forge_core.pipeline import Cancelled, Registry, set_registry
from PIL import Image
from pydantic import ValidationError
from scipy.spatial.transform import Rotation

import forge_3d
from forge_3d import cloud_pipelines as cp
from forge_3d import geometry as g
from forge_3d.geometry.anim import SKIN_KEY, Rig, Skin
from forge_3d.geometry.deform import posed_mesh
from forge_3d.geometry.skinned import _bind_world, _inverse_binds, clips_from, load_skinned, place_model


# ---- a skinned GLB the way other tools write them: turned bones, centimeters, Z-up armature ----

def _glb(doc: dict, blob: bytes) -> bytes:
    js = json.dumps(doc).encode()
    js += b" " * (-len(js) % 4)
    blob += b"\0" * (-len(blob) % 4)
    return (struct.pack("<4sII", b"glTF", 2, 28 + len(js) + len(blob)) + struct.pack("<I4s", len(js), b"JSON") + js
            + struct.pack("<I4s", len(blob), b"BIN\0") + blob)


def foreign_rig(rest_is_bind: bool = True, prefix: str = "mixamorig:") -> bytes:
    """A 2 m tall post along Y with three bones, animated ("bend"). Stored in centimeters, lying down (Z-up)."""
    post = trimesh.creation.box((0.4, 2.0, 0.2)).subdivide().subdivide().subdivide()
    post.apply_translation((0, 1, 0))
    armature = trimesh.transformations.rotation_matrix(-np.pi / 2, [1, 0, 0]) @ np.diag([0.01, 0.01, 0.01, 1])
    v = trimesh.transform_points(post.vertices, np.linalg.inv(armature)).astype(np.float32)
    names = ["Hips", "Spine", "Head"]
    heights = [0.0, 0.7, 1.4]
    turns = [Rotation.from_euler("xyz", a, degrees=True).as_matrix() for a in ([20, 0, 40], [0, 90, 10], [180, 30, 0])]
    bind = []
    for h, r in zip(heights, turns):
        m = np.eye(4)
        m[:3, :3] = r
        m[:3, 3] = trimesh.transform_points([[0, h, 0]], np.linalg.inv(armature))[0]
        bind.append(m)
    local = [bind[0], np.linalg.inv(bind[0]) @ bind[1], np.linalg.inv(bind[1]) @ bind[2]]
    top = np.clip((post.vertices[:, 1] - 0.5) / 0.4, 0, 1)
    tip = np.clip((post.vertices[:, 1] - 1.2) / 0.4, 0, 1)
    weights = np.stack([1 - top, top * (1 - tip), top * tip, 0 * top], axis=1).astype(np.float32)
    joints = np.tile(np.array([0, 1, 2, 0], dtype=np.uint8), (len(v), 1))
    quat = [Rotation.from_matrix(m[:3, :3]).as_quat() for m in local]
    bent = (Rotation.from_quat(quat[1]) * Rotation.from_euler("x", 50, degrees=True)).as_quat()
    moved = local[0][:3, 3] + [30, 0, 10]

    blob, views, accs = b"", [], []

    def add(arr, comp, kind, **more):
        nonlocal blob
        blob += b"\0" * (-len(blob) % 4)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": arr.nbytes})
        accs.append({"bufferView": len(views) - 1, "componentType": comp, "count": len(arr), "type": kind, **more})
        blob += arr.tobytes()
        return len(accs) - 1

    at = {"POSITION": add(v, 5126, "VEC3", min=v.min(0).tolist(), max=v.max(0).tolist()),
          "JOINTS_0": add(joints, 5121, "VEC4"), "WEIGHTS_0": add(weights, 5126, "VEC4")}
    faces = add(post.faces.astype(np.uint32).reshape(-1), 5125, "SCALAR")
    ibm = add(np.array([np.linalg.inv(m).T for m in bind], dtype=np.float32).reshape(-1, 16), 5126, "MAT4")
    times = add(np.array([0, 1], dtype=np.float32), 5126, "SCALAR", min=[0], max=[1])
    rot = add(np.array([quat[1], bent], dtype=np.float32), 5126, "VEC4")
    pos = add(np.array([local[0][:3, 3], moved], dtype=np.float32), 5126, "VEC3")
    rest = [list(q) for q in quat]
    if not rest_is_bind:
        rest[1] = list(bent)
    nodes = [{"name": "Armature", "children": [1, 4], "matrix": armature.T.reshape(-1).tolist()}]
    for i, n in enumerate(names):
        nodes.append({"name": prefix + n, "translation": local[i][:3, 3].tolist(), "rotation": [float(x) for x in rest[i]],
                      **({"children": [i + 2]} if i < 2 else {})})
    nodes.append({"name": "body", "mesh": 0, "skin": 0})
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": nodes,
           "meshes": [{"primitives": [{"attributes": at, "indices": faces}]}],
           "skins": [{"joints": [1, 2, 3], "inverseBindMatrices": ibm}],
           "animations": [{"name": "bend", "samplers": [{"input": times, "output": rot}, {"input": times, "output": pos}],
                           "channels": [{"sampler": 0, "target": {"node": 2, "path": "rotation"}},
                                        {"sampler": 1, "target": {"node": 1, "path": "translation"}}]}],
           "bufferViews": views, "accessors": accs, "buffers": [{"byteLength": len(blob)}]}
    return _glb(doc, blob)


def _posed(model, t):
    rig = Rig(parts=model.bones, skin=Skin())
    return posed_mesh(model.mesh, rig, model.clips[0], t, model.joints, model.weights).vertices


def _truth(model, frame):
    """Skinning exactly as a glTF viewer does it."""
    clip = model.file.clip("bend")
    m = clip.world[frame] @ _inverse_binds(model.file)
    _, place = _bind_world(model.file)
    raw = trimesh.transform_points(model.mesh.vertices, np.linalg.inv(place))
    v = np.c_[raw, np.ones(len(raw))]
    return np.einsum("vk,vkab,vb->va", model.weights, m[model.joints], v)[:, :3]


def test_foreign_skeleton_moves_like_in_its_own_file(tmp_path):
    path = tmp_path / "r.glb"
    path.write_bytes(foreign_rig())
    model = load_skinned(path)
    assert [b.name for b in model.bones] == ["Hips", "Spine", "Head"]                 # prefix gone
    assert np.allclose(model.mesh.bounds, [[-0.2, 0, -0.1], [0.2, 2, 0.1]], atol=1e-4)  # meters, standing
    assert np.allclose(model.bones[1].pivot, (0, 0.7, 0), atol=1e-4)
    clip = model.file.clip("bend")
    assert np.abs(_posed(model, 0.0) - model.mesh.vertices).max() < 1e-3
    for frame in (len(clip.times) // 2, len(clip.times) - 1):
        got, want = _posed(model, clip.times[frame]), _truth(model, frame)
        assert np.abs(want - model.mesh.vertices).max() > 0.2                         # it does move
        assert np.abs(got - want).max() < 0.02


def test_animation_file_resting_in_another_pose(tmp_path):
    (tmp_path / "r.glb").write_bytes(foreign_rig())
    (tmp_path / "a.glb").write_bytes(foreign_rig(rest_is_bind=False))
    model = load_skinned(tmp_path / "r.glb")
    want = _posed(model, 1.0)
    model.clips = clips_from(model, tmp_path / "a.glb")
    assert np.abs(_posed(model, 1.0) - want).max() < 0.02


def test_placing_a_character_carries_its_clips(tmp_path):
    (tmp_path / "r.glb").write_bytes(foreign_rig())
    model = load_skinned(tmp_path / "r.glb")
    m = trimesh.transformations.translation_matrix([3, 0, 1]) @ trimesh.transformations.rotation_matrix(np.pi / 2, [0, 1, 0]) @ np.diag([2, 2, 2, 1.0])
    want = trimesh.transform_points(_posed(model, 1.0), m)
    place_model(model, m)
    assert np.abs(_posed(model, 1.0) - want).max() < 0.01


# ---- the fake services ----------------------------------------------------------------------

def _wedge() -> trimesh.Trimesh:
    """Tells its four sides apart."""
    m = trimesh.util.concatenate([trimesh.creation.box((1, 2, 0.4)), trimesh.creation.box((0.3, 0.3, 1.2)).apply_translation((0.3, 0.6, 0.7))])
    return trimesh.Trimesh(m.vertices, m.faces)


def _textured(mesh) -> bytes:
    uv = mesh.vertices[:, :2] / 4 + 0.5
    mat = trimesh.visual.material.PBRMaterial(baseColorTexture=Image.new("RGB", (16, 16), (200, 40, 40)),
                                              metallicRoughnessTexture=Image.new("RGB", (16, 16), (0, 120, 10)),
                                              normalTexture=Image.new("RGB", (16, 16), (128, 128, 255)))
    m = mesh.copy()
    m.visual = trimesh.visual.TextureVisuals(uv=uv, material=mat)
    return m.export(file_type="glb")


class Fake:
    def __init__(self):
        self.calls: list[tuple[str, str, object]] = []
        self.files = {"model": _textured(_wedge()), "rig": foreign_rig(), "clip": foreign_rig(rest_is_bind=False)}
        self.status = ["PENDING", "IN_PROGRESS", "SUCCEEDED"]
        self.polls: dict[str, int] = {}
        self.kind: dict[str, str] = {}
        self.create_error = None
        self.delete_status = 409

    def posts(self):
        return [(p, b) for m, p, b in self.calls if m == "POST"]

    def __call__(self, req: httpx.Request) -> httpx.Response:
        host, path = req.url.host, req.url.path
        if host == "files.example.com":
            assert "authorization" not in req.headers              # the key never goes to the file host
            return httpx.Response(200, content=self.files[path.strip("/")])
        assert host in ("api.meshy.ai", "openapi.tripo3d.ai")
        assert req.headers["authorization"] == "Bearer secret-key-123"
        path = path.removeprefix("/openapi/v2").removeprefix("/v3")
        is_json = req.headers.get("content-type", "").startswith("application/json")
        self.calls.append((req.method, path, json.loads(req.content) if is_json else req.content))
        return self.meshy(req, path) if host == "api.meshy.ai" else self.tripo(req, path)

    def _new(self, path):
        tid = f"task-{len(self.kind) + 1}"
        self.kind[tid] = path
        return tid

    def _state(self, tid):
        n = self.polls[tid] = self.polls.get(tid, -1) + 1
        return self.status[min(n, len(self.status) - 1)]

    def meshy(self, req, path):
        if path == "/balance":
            return httpx.Response(200, json={"balance": 420})
        if path.endswith("/userinfo"):
            return httpx.Response(200, json={"plan": "pro"})
        if path == "/animations/library":
            return httpx.Response(200, json=[{"action_id": 92, "name": "Double Combo"}])
        if req.method == "DELETE":
            return httpx.Response(self.delete_status)
        if req.method == "POST":
            if self.create_error:
                return self.create_error
            return httpx.Response(202, json={"id": self._new(path)})
        tid = path.rsplit("/", 1)[-1]
        url = "https://files.example.com/"
        out = {"/rigging": {"rigged_character_glb_url": url + "rig", "basic_animations": {"walking_glb_url": url + "clip"}},
               "/animations": {"animation_glb_url": url + "clip"}}.get(self.kind.get(tid), {"model_urls": {"glb": url + "model"}})
        return httpx.Response(200, json={"id": tid, "status": self._state(tid), "progress": 50, "output": out, "consumed_credits": 30,
                                         "task_error": {"message": "bad shape"}})

    def tripo(self, req, path):
        ok = lambda d: httpx.Response(200, json={"code": 0, "data": d})
        if path == "/account/balance":
            return ok({"balance": 77})
        if path == "/files":
            return ok({"file_token": f"file-{sum(p == '/files' for _, p, _ in self.calls)}"})
        if req.method == "POST":
            return self.create_error or ok({"task_id": self._new(path)})
        tid = path.rsplit("/", 1)[-1]
        name = {"/animations/rig": "rig", "/animations/retarget": "clip"}.get(self.kind.get(tid), "model")
        status = {"SUCCEEDED": "success", "PENDING": "queued", "IN_PROGRESS": "running", "FAILED": "failed"}[self._state(tid)]
        return ok({"status": status, "output": {"model_url": f"https://files.example.com/{name}"}, "credits_consumed": 40})


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setattr(cloud3d, "_transport", httpx.MockTransport(f))
    monkeypatch.setattr(cloud3d, "POLL_SECONDS", 0.0)
    monkeypatch.setattr(cloud3d.time, "sleep", lambda s: None)
    monkeypatch.setenv("MESHY_API_KEY", "secret-key-123")
    monkeypatch.setenv("TRIPO_API_KEY", "secret-key-123")
    return f


@pytest.fixture
def project(tmp_path):
    reg = Registry()
    reg.add(forge_3d.modality)
    set_registry(reg)
    proj = Project.create(tmp_path / "proj", name="T")
    src = tmp_path / "prop.glb"
    m = _wedge()
    m.apply_scale(3)
    m.apply_translation((5, 3, 0))
    g.save_mesh(m, src)
    proj.store.import_file(src, slug="prop", modality="3d", kind="mesh")
    img = tmp_path / "pic.png"
    Image.new("RGB", (64, 64), (10, 20, 30)).save(img)
    proj.store.import_file(img, slug="pic", modality="2d", kind="image")
    yield proj
    set_registry(None)


def _primary(project, av):
    return g.load_mesh(project.store.files_of(av, "primary")[0])


def test_meshy_text(project, fake):
    logs = []
    av = run_pipeline(project, "3d.cloud_text_to_3d", {"prompt": "a chest", "target_faces": 5000, "height": 1.0}, on_log=logs.append)
    (path, body), = fake.posts()
    assert path == "/text-to-3d"
    assert body == {"prompt": "a chest", "ai_model": "latest", "topology": "triangle", "should_texture": True, "target_formats": ["glb"],
                    "should_remesh": True, "target_polycount": 5000, "texture_model": "meshy-7", "texture_resolution": "2k", "enable_pbr": True}
    mesh = _primary(project, av)
    assert mesh.extents[1] == pytest.approx(1.0) and mesh.bounds[0][1] == pytest.approx(0, abs=1e-6)
    assert av.extra["generation"]["task_id"] == "task-1" and av.extra["generation"]["credits"] == 30
    names = {p.name for p in project.store.files_of(av)}
    assert {"model.glb", "provider.glb", "basecolor.png", "normal.png", "roughness.png"} <= names
    assert any("task-1" in line for line in logs) and not any("secret-key" in line for line in logs)


def test_resume_fetches_without_creating(project, fake):
    run_pipeline(project, "3d.cloud_text_to_3d", {"prompt": "a chest", "resume_task": "task-9"})
    assert fake.posts() == []
    with pytest.raises(ValueError):
        run_pipeline(project, "3d.cloud_text_to_3d", {"prompt": "a chest", "resume_task": "../balance"})


def test_meshy_image_and_views(project, fake):
    run_pipeline(project, "3d.cloud_image_to_3d", {"input_asset": "pic"})
    path, body = fake.posts()[-1]
    assert path == "/image-to-3d"
    sent = Image.open(io.BytesIO(base64.b64decode(body["image_url"].split(",")[1])))
    assert sent.size == (64, 64) and body["image_url"].startswith("data:image/png;base64,")
    run_pipeline(project, "3d.cloud_image_to_3d", {"input_asset": "pic", "side_views": {"back": "pic", "left": "pic"}})
    path, body = fake.posts()[-1]
    assert path == "/multi-image-to-3d" and len(body["image_urls"]) == 3 and "image_url" not in body


def test_tripo_views_and_front(project, fake):
    av = run_pipeline(project, "3d.cloud_image_to_3d", {"input_asset": "pic", "provider": "tripo", "side_views": {"back": "pic"}})
    path, body = fake.posts()[-1]
    assert path == "/generation/multiview-to-model"
    assert body["inputs"] == [{"front": "file-1"}, {"back": "file-2"}] and body["model"] == "v3.5-20261108"
    uploads = [b for p, b in fake.posts() if p == "/files"]
    assert len(uploads) == 2 and b'filename="input.png"' in uploads[0]                # not the asset's name
    assert _primary(project, av).extents[0] == pytest.approx(_wedge().extents[2], rel=0.01)   # +X front turned to +Z


def test_bare_tripo_mesh_turns_pbr_off():
    p = cp.CloudTextTo3DParams(prompt="x", provider="tripo", tripo={"texture": False})
    assert p.body(1000)["pbr"] is False and p.body(1000)["texture"] is False
    assert p.price(True) == 30


@pytest.mark.parametrize("params", [
    {"meshy": {"texture_model": "meshy-n1", "texture_resolution": "4k"}},
    {"meshy": {"model": "meshy-6-lite", "texture_model": "meshy-n1"}},
    {"provider": "tripo", "tripo": {"smart_low_poly": True}},
    {"provider": "tripo", "tripo": {"model": "P1-20260311", "geometry_quality": "detailed"}},
])
def test_refused_combinations_fail_before_spending(params):
    with pytest.raises(ValidationError):
        cp.CloudTextTo3DParams(prompt="x", **params)


@pytest.mark.parametrize("provider,path", [("meshy", "/retexture"), ("tripo", "/models/texture")])
def test_texture_stays_in_place(project, fake, provider, path):
    turned = _wedge()
    turned.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 1, 0]))     # came back turned
    fake.files["model"] = _textured(turned)
    before = g.load_mesh(project.store.files_of(project.store.get("prop"), "primary")[0])
    av = run_pipeline(project, "3d.cloud_texture", {"input_asset": "prop", "provider": provider, "prompt": "rusty iron"}, asset="prop")
    assert fake.posts()[-1][0] == path and av.slug == "prop" and av.version == 2
    assert np.allclose(_primary(project, av).bounds, before.bounds, atol=0.02)


def test_texture_needs_one_source():
    for bad in ({}, {"prompt": "x", "image": "pic"}):
        with pytest.raises(ValidationError):
            cp.CloudTextureParams(input_asset="prop", **bad)


def test_remesh(project, fake):
    run_pipeline(project, "3d.cloud_remesh", {"input_asset": "prop", "target_faces": 900}, asset="prop")
    path, body = fake.posts()[-1]
    assert path == "/remesh" and body["target_polycount"] == 900 and body["model_url"].startswith("data:model/gltf-binary;base64,")


@pytest.mark.parametrize("provider", ["meshy", "tripo"])
def test_rig(project, fake, provider):
    params = {"input_asset": "prop", "provider": provider}
    params |= {"meshy_actions": [92]} if provider == "meshy" else {"tripo_clips": ["jump"]}
    av = run_pipeline(project, "3d.cloud_rig", params)
    assert av.kind == "animation"
    info = av.extra["animation"]
    assert info["type"] == "skeleton" and [b["name"] for b in info["parts"]] == ["Hips", "Spine", "Head"]
    clips = [c["name"] for c in info["clips"]]
    assert clips == (["bend", "Walk", "Double Combo"] if provider == "meshy" else ["bend", "Jump"])
    again = run_pipeline(project, "3d.animate", {"input_asset": av.ref, "clip": json.loads(_clip())}, asset=av.slug)
    assert again.extra["animation"]["clips"]                                         # editable like a local one


def _clip() -> str:
    return json.dumps({"name": "nod", "duration": 1, "tracks": [{"part": "Head", "keys": [{"t": 0}, {"t": 1, "rotation_deg": [20, 0, 0]}]}]})


def test_unreadable_animation_does_not_lose_the_rig(project, fake):
    fake.files["clip"] = _textured(_wedge())
    logs = []
    av = run_pipeline(project, "3d.cloud_rig", {"input_asset": "prop"}, on_log=logs.append)
    assert av.kind == "animation" and any("left out" in x for x in logs)


def test_rig_body_plans():
    with pytest.raises(ValidationError):
        cp.CloudRigParams(body="hexapod")
    p = cp.CloudRigParams(provider="tripo", body="quadruped")
    assert p.tripo_presets() == ["preset:quadruped:walk"] and cp.CloudRig().credits(p) == 35


def test_errors_say_what_to_do(project, fake):
    fake.create_error = httpx.Response(402, json={"code": "insufficient_credits", "message": "top up"})
    with pytest.raises(cloud3d.CloudError, match="credits: top up"):
        run_pipeline(project, "3d.cloud_text_to_3d", {"prompt": "x"})
    fake.create_error = httpx.Response(403, json={"code": 2010, "message": "Insufficient balance"})
    with pytest.raises(cloud3d.CloudError, match="credits: Insufficient"):
        run_pipeline(project, "3d.cloud_text_to_3d", {"prompt": "x", "provider": "tripo"})
    fake.create_error, fake.status = None, ["FAILED"]
    with pytest.raises(cloud3d.CloudError, match="bad shape"):
        run_pipeline(project, "3d.cloud_text_to_3d", {"prompt": "x"})


def test_create_that_timed_out_is_not_repeated(project, fake, monkeypatch):
    tries = []

    def slow(req):
        if req.method == "POST":
            tries.append(1)
            raise httpx.ReadTimeout("slow")
        return fake(req)

    monkeypatch.setattr(cloud3d, "_transport", httpx.MockTransport(slow))
    with pytest.raises(cloud3d.CloudError, match="accepted and charged"):
        run_pipeline(project, "3d.cloud_text_to_3d", {"prompt": "x"})
    assert len(tries) == 1


@pytest.mark.parametrize("deleted,text", [(200, "credits returned"), (409, "resume_task=task-1")])
def test_cancel_says_what_happens_to_the_credits(project, fake, deleted, text):
    import threading

    fake.status, fake.delete_status = ["PENDING"], deleted
    cancel, logs = threading.Event(), []

    def on_log(line):
        logs.append(line)
        if "task-1" in line:
            cancel.set()

    with pytest.raises(Cancelled):
        run_pipeline(project, "3d.cloud_text_to_3d", {"prompt": "x"}, on_log=on_log, cancel=cancel)
    assert any(text in line for line in logs)


def test_no_key_and_adult_projects(project, fake, monkeypatch):
    project.config.nsfw = True
    with pytest.raises(ValueError, match="cloud"):
        run_pipeline(project, "3d.cloud_text_to_3d", {"prompt": "a chest"})
    project.config.nsfw = False
    monkeypatch.delenv("MESHY_API_KEY")
    monkeypatch.setattr(cloud3d.user_settings, "get", lambda *a, **k: None)
    with pytest.raises(cloud3d.CloudError, match="API key"):
        run_pipeline(project, "3d.cloud_text_to_3d", {"prompt": "a chest"})
    assert fake.calls == []
