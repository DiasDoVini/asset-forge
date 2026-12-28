"""3D generation, texturing, remeshing and rigging on the user's own Meshy or Tripo account.

These run on the provider's servers and spend the user's credits there; everything else in the app stays local. The
request is checked before anything is sent, a create is never repeated, and each job logs the task id: passing it back
as ``resume_task`` fetches a result that was already paid for.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Literal

import numpy as np
import trimesh
from forge_core import Context, OutputFile, Pipeline, PipelineParams
from forge_core.cloud3d import CloudClient, CloudError, CloudTask
from forge_core.cloud3d import client as cloud_client
from forge_core.content import is_nsfw
from forge_core.i18n import tr
from forge_core.pipeline import Cancelled
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, model_validator
from scipy.spatial import cKDTree

from . import geometry as g
from .anim_pipelines import write_rig
from .character import DEFAULT_HEIGHT, _pose_sheet
from .gen_pipelines import IMAGE_EXTENSIONS, Side, _resolve_image_path
from .geometry.anim import SKIN_KEY, Clips, Rig, Skin
from .geometry.skinned import SkinnedModel, clips_from, load_skinned, place_model
from .pipelines import derived_slug, input_file, jsonable, mark_base, record, settings, up_axis, write_mesh

Provider = Literal["meshy", "tripo"]
MESHY_LOW_POLY = ("meshy-smart-topology-latest", "meshy-t2.5")
MESHY_PROMPT, TRIPO_PROMPT = 800, 1024
QUARTER_TURNS = (0.0, np.pi / 2, np.pi, -np.pi / 2)

PROVIDER = Field("meshy", description="whose account does the work. Each needs your own API key (Options > Cloud 3D) "
                                      "and spends your credits there")
RESUME = Field(None, max_length=100, description="id of a task this provider already finished (it is in the log of the "
               "job that created it): downloads that result again and spends nothing. Meshy keeps files 3 days, Tripo 7")


class MeshyOptions(BaseModel):
    """Meshy (needs a plan with API access)."""
    model_config = ConfigDict(title="Meshy", extra="forbid")
    model: Literal["latest", "meshy-7.1", "meshy-6-lite", "meshy-smart-topology-latest", "meshy-t2.5"] = Field(
        "latest", description="latest: most detail; meshy-6-lite: cheapest; smart-topology and t2.5: clean low poly for games")
    texture: bool = Field(True, description="also texture the model")
    texture_model: Literal["meshy-7", "meshy-n1", "meshy-6-lite"] = Field(
        "meshy-7", description="meshy-7: PBR up to 8K; meshy-n1: base color only, suits low poly; meshy-6-lite: 2K")
    pbr: bool = Field(True, description="metallic, roughness and normal maps (not with meshy-n1)")
    texture_resolution: Literal["2k", "4k", "8k"] = Field("2k", description="4k and 8k need the meshy-7 texture model")
    pose: Literal["a-pose", "t-pose"] | None = Field(None, description="characters: pose to generate them in, ready to rig")


class TripoOptions(BaseModel):
    """Tripo (pay as you go)."""
    model_config = ConfigDict(title="Tripo", extra="forbid")
    model: Literal["v3.5-20261108", "v3.1-20260211", "P2-20260801", "P1-20260311"] = Field(
        "v3.5-20261108", description="v3.5: most detail; v3.1: cheapest, allows smart low poly; P1 and P2: clean low poly for games")
    texture: bool = Field(True, description="also texture the model")
    pbr: bool = Field(True, description="metallic, roughness and normal maps")
    texture_quality: Literal["standard", "detailed", "extreme"] = Field("standard", description="detailed and extreme (8K) cost more")
    geometry_quality: Literal["standard", "detailed"] = Field("standard", description="detailed: finer surface, costs more (v3 models)")
    smart_low_poly: bool = Field(False, description="hand-made looking low poly, up to 20000 triangles (v3.1 only)")
    seed: int | None = Field(None, ge=0, description="shape seed (empty = random)")


def _clamp(v: int, lo: int, hi: int) -> int:
    return max(lo, min(int(v), hi))


# ---- requests and their price ----------------------------------------------------------------

def meshy_body(o: MeshyOptions, target: int, views: int = 1) -> dict:
    """Generation fields shared by Meshy's text, image and multi-image endpoints. Raises on combinations it refuses."""
    low = o.model in MESHY_LOW_POLY
    if views > 1 and low:
        raise ValueError(tr("Meshy's low poly models take a single image: remove the side views or choose another model"))
    body: dict = {"ai_model": o.model, "topology": "triangle", "should_texture": o.texture, "target_formats": ["glb"]}
    if low:
        if target:
            body["target_polycount"] = _clamp(target, 100, 30_000)
    else:
        body["should_remesh"] = bool(target)
        if target:
            body["target_polycount"] = _clamp(target, 100, 300_000)
    if o.pose:
        body["pose_mode"] = o.pose
    if o.texture:
        if o.texture_resolution != "2k" and o.texture_model != "meshy-7":
            raise ValueError(tr("4k and 8k textures need the meshy-7 texture model"))
        if views > 1 and o.texture_model == "meshy-6-lite":
            raise ValueError(tr("the meshy-6-lite texture model does not take side views"))
        if o.model == "meshy-6-lite" and o.texture_model == "meshy-n1":
            raise ValueError(tr("the meshy-n1 texture model does not work with meshy-6-lite"))
        body["texture_model"] = o.texture_model
        body["texture_resolution"] = o.texture_resolution
        if o.pbr and o.texture_model != "meshy-n1":
            body["enable_pbr"] = True
    return body


def meshy_credits(o: MeshyOptions) -> int:
    bare, textured = {"meshy-6-lite": (5, 15), "meshy-t2.5": (5, 15), "meshy-smart-topology-latest": (10, 20)}.get(o.model, (20, 30))
    return textured + 5 * (o.texture_resolution == "8k") if o.texture else bare


def tripo_body(o: TripoOptions, target: int) -> dict:
    low = o.model.startswith("P")
    if o.smart_low_poly and o.model != "v3.1-20260211":
        raise ValueError(tr("smart low poly needs the Tripo v3.1 model"))
    if low and o.geometry_quality != "standard":
        raise ValueError(tr("Tripo's P models have no detailed geometry"))
    # pbr turns the texture on by itself: a bare mesh needs both off
    body: dict = {"model": o.model, "texture": o.texture, "pbr": o.texture and o.pbr}
    if o.texture:
        body["texture_quality"] = o.texture_quality
    if o.smart_low_poly:
        body["smart_low_poly"] = True
        body["face_limit"] = _clamp(target or 20_000, 500, 20_000)
    elif low:
        if target:
            body["face_limit"] = _clamp(target, 50, 50_000 if o.model.startswith("P2") else 20_000)
    else:
        body["geometry_quality"] = o.geometry_quality
        if target:
            body["face_limit"] = _clamp(target, 500, 1_000_000)
    if o.seed is not None:
        body["model_seed"] = o.seed
    return body


def tripo_credits(o: TripoOptions, text: bool) -> int:
    total = {"v3.5-20261108": 30, "v3.1-20260211": 10 if text else 20, "P2-20260801": 100, "P1-20260311": 30 if text else 40}[o.model]
    if o.texture:
        total += 10 + {"standard": 0, "detailed": 10, "extreme": 20}[o.texture_quality]
    if o.geometry_quality == "detailed":
        total += 15 if o.model.startswith("v3.5") else 20
    return total + 10 * o.smart_low_poly


# ---- shared steps ----------------------------------------------------------------------------

def _client(ctx: Context, provider: str) -> CloudClient:
    if is_nsfw(ctx.project):
        raise ValueError(tr("18+ projects are not sent to cloud services: use the local generators"))
    return cloud_client(provider)


def _send_image(client: CloudClient, path: Path, tmp: Path) -> str:
    """The picture re-encoded: only pixels leave the machine (no camera or author metadata), in a format both take."""
    with Image.open(path) as src:
        im = ImageOps.exif_transpose(src)
        im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info else "RGB")
    im.thumbnail((4096, 4096), Image.Resampling.LANCZOS)
    if min(im.size) < 32:
        raise ValueError(tr("the image is too small"))
    im.info.clear()
    out = tmp / f"{path.stem}.png"
    im.save(out)
    if out.stat().st_size > 19 * 1024 ** 2:
        flat = Image.new("RGB", im.size, "white")
        flat.paste(im, mask=im.getchannel("A") if im.mode == "RGBA" else None)
        out = tmp / f"{path.stem}.jpg"
        flat.save(out, quality=93)
    return client.image(out)


def _run(ctx: Context, client: CloudClient, path: str, body: dict | None, resume: str | None, credits: int,
         span: tuple[float, float], label: str) -> CloudTask:
    """Create the task (or pick up ``resume``) and wait for it."""
    a, b = span
    ctx.check_cancelled()
    if resume:
        task_id = resume.strip()
        if not task_id.replace("-", "").replace("_", "").isalnum():
            raise ValueError(tr("this is not a task id"))
        ctx.log(f"{client.title}: fetching task {task_id} (no new charge)")
    else:
        ctx.log(f"{client.title}: {label}, about {credits} credits of your account")
        ctx.progress(a, f"{client.title}: {label}")
        task_id = client.create(path, body or {})
        ctx.log(f"{client.title} task: {task_id} (to fetch it again without paying: resume_task)")
    ctx.meta.setdefault("extra", {}).setdefault("cloud_tasks", []).append(task_id)
    try:
        task = client.wait(task_id, lambda v: ctx.progress(a + (b - a) * v, f"{client.title}: {label}"), ctx.check_cancelled)
    except Cancelled:
        if not resume:
            if client.cancel(task_id):
                ctx.log(f"{client.title}: task cancelled, credits returned")
            else:
                ctx.log(f"{client.title}: the task had already started and cannot be stopped there. It will finish and be "
                        f"charged; fetch it later with resume_task={task_id}")
        raise
    if task.credits is not None and not resume:
        ctx.log(f"{client.title}: {task.credits:g} credits used")
    return task


def _result_mesh(ctx: Context, client: CloudClient, task: CloudTask) -> tuple[trimesh.Trimesh, OutputFile]:
    out = task.output or {}
    url = (out.get("model_urls") or {}).get("glb") or out.get("model_url")
    if not url:
        raise CloudError(tr("the {service} task has no 3D model (is it the id of another kind of task?)", service=client.title))
    ctx.progress(0.9, "downloading")
    original = client.download(url, ctx.version_dir / "provider.glb")
    return g.load_mesh(original), OutputFile(original, "source", "model/gltf-binary")


def _mesh_input(ctx: Context) -> tuple[trimesh.Trimesh, Path | None]:
    """The input model in Y-up, and its file when it can be sent as it is."""
    from .edit_pipelines import _load_y_up

    if any(f.name == "rig.json" for f in ctx.input_files()):
        raise ValueError(tr("the input is already an animation asset: choose the model it was made from"))
    path = input_file(ctx)
    return _load_y_up(path), path if path.suffix.lower() == ".glb" and up_axis(path) == 1 else None


def _send_model(ctx: Context, client: CloudClient, mesh: trimesh.Trimesh, path: Path | None, tmp: Path) -> str:
    if path is None:
        path = g.save_mesh(mesh, tmp / "input.glb")
    ctx.progress(0.03, f"sending the model to {client.title}")
    return client.model(path)


def fit_matrix(original: trimesh.Trimesh, result: trimesh.Trimesh) -> np.ndarray:
    """Providers recentre, rescale and sometimes turn what they are given: the matrix that puts ``result`` back where
    ``original`` stands. Quarter turns are tried; staying as it came wins unless another one is clearly closer."""
    target = original.bounds.mean(axis=0)
    tree = cKDTree(trimesh.sample.sample_surface(original, 6000, seed=0)[0])
    points = trimesh.sample.sample_surface(result, 3000, seed=0)[0]
    best, best_cost = np.eye(4), np.inf
    for i, angle in enumerate(QUARTER_TURNS):
        turn = trimesh.transformations.rotation_matrix(angle, [0, 1, 0])
        corners = trimesh.transform_points(trimesh.bounds.corners(result.bounds), turn)
        lo, hi = corners.min(axis=0), corners.max(axis=0)
        s = float(np.linalg.norm(original.extents) / max(np.linalg.norm(hi - lo), 1e-12))
        m = trimesh.transformations.translation_matrix(target) @ np.diag([s, s, s, 1.0]) \
            @ trimesh.transformations.translation_matrix(-(lo + hi) / 2) @ turn
        cost = float(tree.query(trimesh.transform_points(points, m))[0].mean())
        if cost < best_cost * (1.0 if i == 0 else 0.7):
            best, best_cost = m, cost
    return best


def _write_result(ctx: Context, mesh: trimesh.Trimesh, original: OutputFile, before: trimesh.Trimesh | None,
                  generation: dict) -> list[OutputFile]:
    from .tex_pipelines import finish_pbr, write_pbr_files

    maps = finish_pbr(ctx, {"model": mesh}, normal_map=False)    # keeps the provider's own normal map
    files = [write_mesh(ctx, maps["model"], "model", "glb", "primary"), *write_pbr_files(ctx, maps), original]
    record(ctx, before, maps["model"], generation=generation)
    return files


def _generation(client: CloudClient, task: CloudTask, **more) -> dict:
    return {"provider": client.id, "task_id": task.id, "credits": task.credits, **more}


def _target(ctx: Context, params) -> int:
    return settings(ctx).poly_budget if params.target_faces is None else params.target_faces


# ---- 3d.cloud_text_to_3d / 3d.cloud_image_to_3d ----------------------------------------------

class _CloudGenParams(PipelineParams):
    provider: Provider = PROVIDER
    meshy: MeshyOptions = Field(default_factory=MeshyOptions, description="options used when the provider is meshy")
    tripo: TripoOptions = Field(default_factory=TripoOptions, description="options used when the provider is tripo")
    target_faces: int | None = Field(None, ge=0, description="triangles to ask for (default: project 3d.poly_budget; 0 = as dense as "
                                     "the provider makes it)")
    height: float | None = Field(None, gt=0, description="scale so the model is this tall in project units (default: project 3d.default_height)")
    resume_task: str | None = RESUME

    def body(self, target: int, views: int = 1) -> dict:
        return meshy_body(self.meshy, target, views) if self.provider == "meshy" else tripo_body(self.tripo, target)

    def price(self, text: bool) -> int:
        if self.resume_task:
            return 0
        return meshy_credits(self.meshy) if self.provider == "meshy" else tripo_credits(self.tripo, text)


def _finish_generation(ctx: Context, client: CloudClient, task: CloudTask, params: _CloudGenParams) -> list[OutputFile]:
    mesh, original = _result_mesh(ctx, client, task)
    ctx.log(f"{client.title} model: {len(mesh.faces)} faces")
    if client.id == "tripo":    # its models look along +X; the app's convention is +Z
        mesh.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2, [0, 1, 0]))
    height = params.height or settings(ctx).default_height
    if height:
        mesh.apply_scale(height / mesh.extents[1])
    lo, hi = mesh.bounds
    mesh.apply_translation([-(lo[0] + hi[0]) / 2, -lo[1], -(lo[2] + hi[2]) / 2])
    options = params.meshy if params.provider == "meshy" else params.tripo
    return _write_result(ctx, mesh, original, None, _generation(client, task, model=f"{client.title} {options.model}",
                                                                 options=options.model_dump()))


class CloudTextTo3DParams(_CloudGenParams):
    prompt: str = Field(..., min_length=1, max_length=MESHY_PROMPT, description="what to build (the project style is appended)")
    use_style: bool = Field(True, description="append the project style prompt")

    @model_validator(mode="after")
    def _valid(self):
        self.body(20_000)
        return self


class CloudTextTo3D(Pipeline):
    id = "3d.cloud_text_to_3d"
    title = "Text → 3D (Meshy / Tripo)"
    description = ("Paid cloud service: builds a 3D model from a text on your Meshy or Tripo account, with your API key and "
                   "credits. The prompt is sent to the provider.")
    resources = {"cpu"}
    kind = "mesh"
    Params = CloudTextTo3DParams

    def credits(self, params: CloudTextTo3DParams) -> int:
        return params.price(text=True)

    def run(self, ctx: Context, params: CloudTextTo3DParams) -> list[OutputFile]:
        client = _client(ctx, params.provider)
        limit = MESHY_PROMPT if client.id == "meshy" else TRIPO_PROMPT
        prompt = params.prompt.strip()
        style = (ctx.style("3d").get("prompt") or "").strip() if params.use_style else ""
        if style and len(prompt) + len(style) + 2 <= limit:
            prompt = f"{prompt.rstrip('.')}. {style}"
        elif style:
            ctx.log(f"the project style does not fit in {client.title}'s {limit} characters: left out")
        path = "/text-to-3d" if client.id == "meshy" else "/generation/text-to-model"
        body = {"prompt": prompt, **params.body(_target(ctx, params))}
        task = _run(ctx, client, path, body, params.resume_task, self.credits(params), (0.03, 0.9), "text to 3D")
        ctx.meta["prompt"] = params.prompt
        return _finish_generation(ctx, client, task, params)


class CloudImageTo3DParams(_CloudGenParams):
    side_views: dict[Side, str] = Field(default_factory=dict, description=(
        "extra images of the same subject by side, the input image being the front (multi-view): "
        '{"left": "slug@v002" | file, "back": ..., "right": ...}. "left" = its own left side'))

    @model_validator(mode="after")
    def _valid(self):
        self.body(20_000, 1 + len(self.side_views))
        return self


class CloudImageTo3D(Pipeline):
    id = "3d.cloud_image_to_3d"
    title = "Image → 3D (Meshy / Tripo)"
    description = ("Paid cloud service: builds a 3D model from an image, or from up to four views, on your Meshy or Tripo account, "
                   "with your API key and credits. The images are sent to the provider.")
    resources = {"cpu"}
    kind = "mesh"
    Params = CloudImageTo3DParams
    requires_input = True

    def default_slug(self, params: CloudImageTo3DParams) -> str:
        return derived_slug(params, "3d")

    def credits(self, params: CloudImageTo3DParams) -> int:
        return params.price(text=False)

    def run(self, ctx: Context, params: CloudImageTo3DParams) -> list[OutputFile]:
        files = [f for f in ctx.input_files("primary") + ctx.input_files() if f.suffix.lower() in IMAGE_EXTENSIONS]
        if not files:
            raise ValueError(tr("the input must be an image (png, jpg, webp)"))
        client = _client(ctx, params.provider)
        views = {"front": files[0], **{s: _resolve_image_path(ctx, r) for s, r in params.side_views.items() if r}}
        kept = []
        for side, src in views.items():
            out = ctx.version_dir / ("input.png" if side == "front" else f"view_{side}.png")
            with Image.open(src) as im:
                im.convert("RGBA").save(out)
            kept.append(OutputFile(out, "source", "image/png"))
        path, body = "", None
        if not params.resume_task:
            ctx.progress(0.01, "preparing images")
            body = params.body(_target(ctx, params), len(views))
            with tempfile.TemporaryDirectory() as tmp:
                sent = {side: _send_image(client, f, Path(tmp)) for side, f in views.items()}
            order = [s for s in ("front", "left", "back", "right") if s in sent]
            if client.id == "meshy":
                path = "/image-to-3d" if len(sent) == 1 else "/multi-image-to-3d"
                body |= {"image_url": sent["front"]} if len(sent) == 1 else {"image_urls": [sent[s] for s in order]}
            else:
                path = "/generation/image-to-model" if len(sent) == 1 else "/generation/multiview-to-model"
                body |= {"input": sent["front"]} if len(sent) == 1 else {"inputs": [{s: sent[s]} for s in order]}
        task = _run(ctx, client, path, body, params.resume_task, self.credits(params), (0.05, 0.9), "image to 3D")
        out_files = _finish_generation(ctx, client, task, params) + kept
        mark_base(ctx)
        return out_files


# ---- 3d.cloud_texture ------------------------------------------------------------------------

class CloudTextureParams(PipelineParams):
    provider: Provider = PROVIDER
    prompt: str | None = Field(None, max_length=MESHY_PROMPT, description="how the surface should look")
    image: str | None = Field(None, description="or a reference image: asset or file")
    pbr: bool = Field(True, description="metallic, roughness and normal maps")
    quality: Literal["standard", "high", "ultra"] = Field("standard", description="standard 2K, high 4K, ultra 8K")
    keep_uv: bool = Field(True, description="Meshy: use the model's own UVs when it has them")
    resume_task: str | None = RESUME

    @model_validator(mode="after")
    def _one_source(self):
        if not self.resume_task and bool((self.prompt or "").strip()) == bool(self.image):
            raise ValueError(tr("describe the texture or give a reference image (one of the two)"))
        return self


class CloudTexture(Pipeline):
    id = "3d.cloud_texture"
    title = "Texture (Meshy / Tripo)"
    description = ("Paid cloud service: textures a model from a text or a reference image on your Meshy or Tripo account. "
                   "The model is sent to the provider. The result is a new version, in the same place and size.")
    resources = {"cpu"}
    kind = "mesh"
    Params = CloudTextureParams
    requires_input = True
    same_asset = True

    def credits(self, params: CloudTextureParams) -> int:
        if params.resume_task:
            return 0
        table = {"standard": 10, "high": 10, "ultra": 15} if params.provider == "meshy" else {"standard": 10, "high": 20, "ultra": 30}
        return table[params.quality]

    def run(self, ctx: Context, params: CloudTextureParams) -> list[OutputFile]:
        client = _client(ctx, params.provider)
        before, path = _mesh_input(ctx)
        body, endpoint = None, ""
        if not params.resume_task:
            with tempfile.TemporaryDirectory() as tmp:
                image = _send_image(client, _resolve_image_path(ctx, params.image), Path(tmp)) if params.image else None
                model = _send_model(ctx, client, before, path, Path(tmp))
            text = (params.prompt or "").strip()
            if client.id == "meshy":
                endpoint = "/retexture"
                has_uv = getattr(before.visual, "uv", None) is not None
                body = {"model_url": model, "texture_model": "meshy-7", "enable_pbr": params.pbr, "target_formats": ["glb"],
                        "texture_resolution": {"standard": "2k", "high": "4k", "ultra": "8k"}[params.quality],
                        "uv_mode": "preserve" if params.keep_uv and has_uv else "auto",
                        **({"texture_image_url": image} if image else {"texture_prompt": text})}
            else:
                endpoint = "/models/texture"
                body = {"input": model, "pbr": params.pbr,
                        "texture_quality": {"standard": "standard", "high": "detailed", "ultra": "extreme"}[params.quality],
                        "texture_prompt": {"image": image} if image else {"text": text}}
        task = _run(ctx, client, endpoint, body, params.resume_task, self.credits(params), (0.08, 0.9), "texturing")
        mesh, original = _result_mesh(ctx, client, task)
        mesh.apply_transform(fit_matrix(before, mesh))
        if params.prompt:
            ctx.meta["prompt"] = params.prompt
        return _write_result(ctx, mesh, original, before, _generation(client, task, model=f"{client.title} texture"))


# ---- 3d.cloud_remesh -------------------------------------------------------------------------

class CloudRemeshParams(PipelineParams):
    provider: Provider = PROVIDER
    target_faces: int | None = Field(None, ge=100, le=300_000, description="triangles (default: project 3d.poly_budget). Tripo: 500 to 20000")
    resume_task: str | None = RESUME


class CloudRemesh(Pipeline):
    id = "3d.cloud_remesh"
    title = "Retopology (Meshy / Tripo)"
    description = ("Paid cloud service: rebuilds a model with cleaner topology and fewer triangles on your Meshy or Tripo account. "
                   "The model is sent to the provider. 3d.simplify does a plain reduction locally, for free.")
    resources = {"cpu"}
    kind = "mesh"
    Params = CloudRemeshParams
    requires_input = True
    same_asset = True

    def credits(self, params: CloudRemeshParams) -> int:
        return 0 if params.resume_task else 5 if params.provider == "meshy" else 35

    def run(self, ctx: Context, params: CloudRemeshParams) -> list[OutputFile]:
        client = _client(ctx, params.provider)
        before, path = _mesh_input(ctx)
        body, endpoint, target = None, "", _target(ctx, params) or 20_000
        if not params.resume_task:
            with tempfile.TemporaryDirectory() as tmp:
                model = _send_model(ctx, client, before, path, Path(tmp))
            if client.id == "meshy":
                endpoint = "/remesh"
                body = {"model_url": model, "topology": "triangle", "target_polycount": _clamp(target, 100, 300_000),
                        "target_formats": ["glb"]}
            else:
                endpoint = "/mesh/decimate"
                body = {"input": model, "model": "v4.0", "face_limit": _clamp(target, 500, 20_000), "bake": True}
        task = _run(ctx, client, endpoint, body, params.resume_task, self.credits(params), (0.08, 0.9), "retopology")
        mesh, original = _result_mesh(ctx, client, task)
        mesh.apply_transform(fit_matrix(before, mesh))
        if g.texture.texture_image(before) is not None and g.texture.texture_image(mesh) is None:
            ctx.log("the provider returned the new mesh without the texture")
        return _write_result(ctx, mesh, original, before, _generation(client, task, model=f"{client.title} retopology"))


# ---- 3d.cloud_rig ----------------------------------------------------------------------------

TripoClip = Literal["idle", "walk", "run", "dive", "climb", "jump", "slash", "shoot", "hurt", "fall", "turn"]
CREATURE_CLIP = {"quadruped": "preset:quadruped:walk", "hexapod": "preset:hexapod:walk", "octopod": "preset:octopod:walk",
                 "serpentine": "preset:serpentine:march", "aquatic": "preset:aquatic:march"}


class CloudRigParams(PipelineParams):
    provider: Provider = PROVIDER
    body: Literal["biped", "quadruped", "hexapod", "octopod", "avian", "serpentine", "aquatic"] = Field(
        "biped", description="body plan. Meshy: biped or quadruped; the others only on Tripo")
    fingers: bool = Field(False, description="Meshy, biped: finger bones")
    meshy_actions: list[int] = Field(default_factory=list, max_length=10, description=(
        "Meshy: ids of animations from its library (up to 10, 3 credits each). Walking and running come with a biped rig"))
    tripo_clips: list[TripoClip] = Field(default_factory=lambda: ["idle", "walk", "run"], description=(
        "Tripo, biped: animations to add (10 credits each). Creatures get their walk cycle when this is not empty"))
    height: float | None = Field(None, gt=0, description="Meshy: height of the character in meters, for the stride (default: project "
                                 "3d.default_height, else 1.8)")
    resume_task: str | None = Field(None, max_length=100, description=(
        "id of a rig task that already finished: skips the rigging charge (animations asked for are still charged)"))

    @model_validator(mode="after")
    def _supported(self):
        if self.provider == "meshy" and self.body not in ("biped", "quadruped"):
            raise ValueError(tr("Meshy rigs bipeds and quadrupeds: choose Tripo for this body"))
        if self.provider == "meshy" and len(set(self.meshy_actions)) != len(self.meshy_actions):
            raise ValueError(tr("the same animation was chosen twice"))
        return self

    def tripo_presets(self) -> list[str]:
        if self.body == "biped":
            return [f"preset:{c}" for c in dict.fromkeys(self.tripo_clips)]
        return [CREATURE_CLIP[self.body]] if self.tripo_clips and self.body in CREATURE_CLIP else []


class CloudRig(Pipeline):
    id = "3d.cloud_rig"
    title = "Rig + animations (Meshy / Tripo)"
    description = ("Paid cloud service: gives a character or creature a skeleton and ready-made animations on your Meshy or Tripo "
                   "account. The model is sent to the provider and should face the front (+Z). Creates an animation asset, "
                   "editable like the local ones (3d.character_rig rigs humanoids locally, for free).")
    resources = {"cpu"}
    kind = "animation"
    Params = CloudRigParams
    requires_input = True

    def default_slug(self, params: CloudRigParams) -> str:
        return derived_slug(params, "rig")

    def credits(self, params: CloudRigParams) -> int:
        if params.provider == "meshy":
            return (0 if params.resume_task else 5) + 3 * len(params.meshy_actions)
        return (0 if params.resume_task else 25) + 10 * len(params.tripo_presets())

    def run(self, ctx: Context, params: CloudRigParams) -> list[OutputFile]:
        client = _client(ctx, params.provider)
        before, path = _mesh_input(ctx)
        limit = 380_000 if client.id == "meshy" else 100_000
        if len(before.faces) > limit:
            raise ValueError(tr("{service} rigs models of up to {limit} triangles and this one has {faces}: simplify it first",
                                service=client.title, limit=limit, faces=len(before.faces)))
        body = None
        if not params.resume_task:
            with tempfile.TemporaryDirectory() as tmp:
                model = _send_model(ctx, client, before, path, Path(tmp))
            if client.id == "meshy":
                body = {"model_url": model, "animation_type": params.body,
                        "height_meters": round(params.height or settings(ctx).default_height or DEFAULT_HEIGHT, 3)}
                if params.body == "biped":
                    body |= {"skeleton_template": "mixamo", "include_fingers": params.fingers}
            else:
                body = {"input": model, "rig_type": params.body, "out_format": "glb",
                        "model": "v3.0-20260909" if params.body == "biped" else "v2.5-20260210"}
                if params.body == "biped":
                    body["spec"] = "mixamo"
        task = _run(ctx, client, "/rigging" if client.id == "meshy" else "/animations/rig", body, params.resume_task,
                    5 if client.id == "meshy" else 25, (0.08, 0.5), "rigging")
        out = task.output or {}
        url = out.get("rigged_character_glb_url") or out.get("model_url")
        if not url:
            raise CloudError(tr("the {service} task has no rigged character", service=client.title))
        rigged = client.download(url, ctx.version_dir / "provider.glb")
        try:
            char = load_skinned(rigged)
        except (ValueError, KeyError, IndexError) as e:
            raise CloudError(tr("could not read the skeleton {service} returned ({error}). The paid result can be fetched again "
                                "with the task {task}.", service=client.title, error=e, task=task.id)) from e
        ctx.log(f"skeleton: {len(char.bones)} bones")
        if client.id == "meshy":
            self._meshy_clips(ctx, client, params, task, char)
        else:
            self._tripo_clips(ctx, client, params, task, char)
        ctx.log(f"animations: {', '.join(c.name for c in char.clips) or 'none'}")

        place_model(char, fit_matrix(before, char.mesh))
        names = {b.name for b in char.bones}
        template = "humanoid-mixamo" if {"Hips", "LeftArm", "LeftUpLeg"} <= names else "custom"
        rig = Rig(units=settings(ctx).units, parts=char.bones, skin=Skin(template=template))
        rank = {b.name: i for i, b in enumerate(rig.bones)}
        joints = np.array([rank[b.name] for b in char.bones], dtype=np.uint16)[char.joints]
        ctx.progress(0.95, "writing the animated model")
        sheet = ctx.version_dir / "poses.png"
        _pose_sheet(char.mesh, rig, char.clips, joints, char.weights).save(sheet)
        files = write_rig(ctx, rig, Clips(clips=char.clips), {SKIN_KEY: char.mesh}, skin=(joints, char.weights))
        ctx.meta.setdefault("extra", {}).update(jsonable({"generation": _generation(client, task, model=f"{client.title} rig")}))
        mark_base(ctx)
        return files + [OutputFile(sheet, "preview", "image/png"), OutputFile(rigged, "source", "model/gltf-binary")]

    def _add(self, ctx: Context, client: CloudClient, char: SkinnedModel, url: str | None, names: list[str]) -> None:
        """Clips of an animation file. They are extras: one that cannot be read must not lose the paid rig."""
        if not url:
            return
        with tempfile.TemporaryDirectory() as tmp:
            try:
                clips = clips_from(char, client.download(url, Path(tmp) / "clip.glb"))
            except (CloudError, ValueError, KeyError, IndexError) as e:
                ctx.log(f"animation {', '.join(names)} left out: {e}")
                return
        taken = {c.name for c in char.clips}
        for i, clip in enumerate(clips):
            base = names[i] if len(clips) == len(names) else clip.name
            name, n = base, 2
            while name in taken:
                name, n = f"{base}_{n}", n + 1
            taken.add(name)
            clip.name = name
            clip.loop = any(w in name.lower() for w in ("idle", "walk", "run", "march"))
            char.clips.append(clip)

    def _meshy_clips(self, ctx, client, params: CloudRigParams, task: CloudTask, char: SkinnedModel) -> None:
        basic = (task.output or {}).get("basic_animations") or {}
        self._add(ctx, client, char, basic.get("walking_glb_url"), ["Walk"])
        self._add(ctx, client, char, basic.get("running_glb_url"), ["Run"])
        if not params.meshy_actions:
            return
        try:
            known = {int(a["action_id"]): str(a["name"]) for a in client.animations(ids=params.meshy_actions)}
        except (CloudError, KeyError, ValueError, TypeError):
            known = {}
        names = [known.get(i, f"action_{i}") for i in params.meshy_actions]
        self._extra(ctx, client, char, "/animations", {"rig_task_id": task.id, "action_ids": params.meshy_actions}, names,
                    3 * len(names), (0.5, 0.9))

    def _tripo_clips(self, ctx, client, params: CloudRigParams, task: CloudTask, char: SkinnedModel) -> None:
        presets = params.tripo_presets()
        for i in range(0, len(presets), 5):      # five per request at most
            group = presets[i:i + 5]
            self._extra(ctx, client, char, "/animations/retarget",
                        {"input": task.id, "animations": group, "out_format": "glb", "export_with_geometry": True},
                        [p.rsplit(":", 1)[-1].capitalize() for p in group], 10 * len(group),
                        (0.5 + 0.4 * i / len(presets), 0.5 + 0.4 * (i + len(group)) / len(presets)))

    def _extra(self, ctx, client, char, path, body, names, price, span) -> None:
        try:
            done = _run(ctx, client, path, body, None, price, span, f"animations {', '.join(names)}")
        except CloudError as e:
            ctx.log(f"animations left out: {e}")
            return
        out = done.output or {}
        self._add(ctx, client, char, out.get("animation_glb_url") or out.get("model_url"), names)


CLOUD_PIPELINES: list[Pipeline] = [CloudTextTo3D(), CloudImageTo3D(), CloudTexture(), CloudRemesh(), CloudRig()]
