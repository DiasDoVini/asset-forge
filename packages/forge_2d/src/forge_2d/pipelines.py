"""2D pipelines.

"2d" block of project.yaml (all optional):
    2d:
      width: 1024            # generation resolution
      height: 1024
      transparent: true      # removes the background by default (except tile/background)
      pixel_art: false       # pixelizes the outputs by default
      pixel: {size: 64, colors: 16, outline: null, dither: false, scale: 1}
      models: {zimage_unet: ..., qwen_edit_unet: ...}   # overrides graphs.DEFAULT_MODELS
      loras: [{name: x.safetensors, strength: 0.8}]      # style LoRAs for Z-Image
      engine: z-image        # Text → 2D engine: z-image | qwen-image-2.1 | qwen-image-2.1-full
"""
from __future__ import annotations

import io
import random
import shutil
import tempfile
from pathlib import Path
from typing import Any, Literal

import numpy as np
from PIL import Image
from pydantic import Field, model_validator

from forge_core.i18n import tr
from forge_core import ComfyError, OutputFile, Pipeline, PipelineParams
from forge_core.pipeline import Context
from forge_core.runner import resolve_input

from . import graphs, imaging, prompts
from .pixel import extract_palette, hex_to_rgb, pixelize

PIXEL_DEFAULTS = {"size": 64, "colors": 16, "outline": None, "dither": False, "scale": 1, "mode": "downscale"}


# ---------------------------------------------------------------- helpers

def _models(style: dict[str, Any]) -> dict[str, str]:
    m = dict(graphs.DEFAULT_MODELS)
    m.update(style.get("models") or {})
    return m


def _noncommercial(ctx: Context, model: str) -> None:
    """The model's license forbids commercial use: says so in the job log and keeps it in the asset's metadata."""
    ctx.log(tr("{model}: the license of this model does not allow commercial use of the result", model=model))
    ctx.meta.setdefault("extra", {})["license_use"] = "noncommercial"


def _seed(seed: int | None) -> int:
    return seed if seed is not None and seed >= 0 else random.randint(0, 2**31 - 1)


def _pixel_cfg(style: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    cfg = {**PIXEL_DEFAULTS, **(style.get("pixel") or {})}
    cfg.update({k: v for k, v in overrides.items() if v is not None})
    return cfg


def _palette(style: dict[str, Any], explicit: list[str] | None = None, use_project: bool = True) -> np.ndarray | None:
    if explicit:
        return hex_to_rgb(explicit)
    if use_project and style.get("palette"):
        return hex_to_rgb(style["palette"])
    return None


def _open(path: Path) -> Image.Image:
    im = Image.open(path)
    im.load()
    return im


def _resolve_image(ctx: Context, ref: str) -> Image.Image:
    av, path = resolve_input(ctx.project, ref)
    if av is not None:
        files = ctx.project.store.files_of(av, "primary") or ctx.project.store.files_of(av)
        path = files[0]
    return _open(path)


def _input_image(ctx: Context) -> Image.Image:
    files = ctx.input_files("primary") or ctx.input_files()
    if not files:
        raise ValueError(tr("input asset has no file"))
    return _open(files[0])


def _ensure_comfy(ctx: Context, files: dict[str, str] | None = None) -> None:
    """The configured ComfyUI (2D, :8188) if it sees the models; otherwise another running Asset Forge instance."""
    _use_comfy_with(ctx, (), files, tr("this pipeline"))


ENGINES = ("z-image", "qwen-image-2.1", "qwen-image-2.1-full")
EngineName = Literal["z-image", "qwen-image-2.1", "qwen-image-2.1-full"]


def _use_comfy_with(ctx: Context, nodes: tuple[str, ...], files: dict[str, str] | None, what: str) -> None:
    """Uses a ComfyUI instance with the `nodes` and the files (`{folder: file}`): the configured one first, then
    the other Asset Forge ones (e.g. Qwen-Image 2.1 needs ComfyUI 0.38+, which the TRELLIS instance has)."""
    from forge_core.comfy_select import use_instance

    use_instance(ctx, nodes=nodes, files=files, what=what)


def _upload(ctx: Context, img: Image.Image, name: str = "in.png") -> str:
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / name
        img.save(p)
        return ctx.comfy.upload_image(p)


def _run(ctx: Context, graph: graphs.Graph, want: list[str | None], span: tuple[float, float] = (0.05, 0.9),
         label: str | None = None) -> dict[str, Image.Image]:
    ctx.check_cancelled()
    a, b = span
    label = label or tr("generating")
    ctx.progress(a, label)
    outs = ctx.comfy.run_workflow(graph.to_dict(), on_progress=lambda v, m: ctx.progress(a + (b - a) * v, label))
    result: dict[str, Image.Image] = {}
    for o in outs:
        if o.node_id in want and o.node_id not in result:
            result[o.node_id] = _open(io.BytesIO(ctx.comfy.download(o.filename, o.subfolder, o.type)))
    missing = [w for w in want if w and w not in result]
    if missing:
        raise ComfyError(tr("workflow produced no output in nodes {missing}", missing=missing))
    ctx.progress(b, tr("post-processing"))
    return result


def _finish(ctx: Context, img: Image.Image, *, mask: Image.Image | None = None, trim: bool = True,
            pixel: dict[str, Any] | None = None, palette: np.ndarray | None = None) -> list[OutputFile]:
    """Applies alpha/crop/pixelization and writes files. Sets ctx.meta['kind']."""
    d = ctx.version_dir
    if mask is not None:
        img = imaging.apply_mask(img, mask)
        if trim:
            img = imaging.trim(img, pad=8)
    if pixel is None:
        out = d / "image.png"
        img.save(out)
        ctx.meta["kind"] = "image"
        files = [OutputFile(out, "primary")]
        if max(img.size) < 256:
            imaging.preview(img).save(d / "preview.png")
            files.append(OutputFile(d / "preview.png", "preview"))
        return files

    src = d / "source.png"
    img.save(src)
    res = pixelize(img, mode=pixel["mode"], size=pixel["size"], colors=pixel["colors"], palette=palette,
                   dither=bool(pixel["dither"]), outline_color=pixel["outline"], scale=int(pixel["scale"] or 1),
                   crop=True, remove_bg="auto")
    sprite = d / "sprite.png"
    res.scaled.save(sprite)
    prev = d / "preview.png"
    imaging.preview(res.sprite, 512).save(prev)
    ctx.meta["kind"] = "sprite"
    ctx.meta.setdefault("extra", {}).update({"pixel": {**pixel, "art_size": list(res.sprite.size), "colors_used": res.colors}})
    return [OutputFile(sprite, "primary"), OutputFile(prev, "preview"), OutputFile(src, "source")]


def _ref_images(ctx: Context, style: dict[str, Any], use_project_refs: bool, extra: list[str], limit: int = 2,
                query: str | None = None) -> list[Image.Image]:
    """Explicit refs > project refs > refs of the attached Creator Souls (searched by `query`)."""
    imgs = [_resolve_image(ctx, r) for r in extra[:limit]]
    if use_project_refs:
        for p in style.get("refs", []):
            if len(imgs) >= limit:
                break
            imgs.append(_open(Path(p)))
        if len(imgs) < limit and query and style.get("souls"):
            from .soul_pipelines import ref_canvas, soul_refs

            found = soul_refs(ctx, query, limit - len(imgs))
            if found:
                ctx.meta.setdefault("extra", {})["soul_references"] = [
                    {"ref": f"soul:{r['soul'].id}/{r['id']}", "name": r.get("name") or r["stem"]} for r in found]
            imgs += [ref_canvas(Image.open(r["soul"].ref_path(r["id"]))) for r in found]
    return [imaging.flatten(i) for i in imgs[:limit]]


# ---------------------------------------------------------------- common params

class _GenParams(PipelineParams):
    seed: int | None = Field(None, description="seed (empty = random)")
    transparent: bool | None = Field(None, description="remove background (empty = project/type default)")
    pixelize: bool | None = Field(None, description="pixelize the output (empty = the project's 2d.pixel_art)")
    pixel_size: int | None = Field(None, description="longest side in art pixels when pixelizing")
    pixel_colors: int | None = Field(None, description="number of colors when pixelizing")


def _pixel_or_none(style: dict[str, Any], p: _GenParams, force: bool | None = None) -> dict[str, Any] | None:
    on = force if force is not None else (p.pixelize if p.pixelize is not None else bool(style.get("pixel_art")))
    return _pixel_cfg(style, size=p.pixel_size, colors=p.pixel_colors) if on else None


# ---------------------------------------------------------------- Text → 2D

class Text2DParams(_GenParams):
    prompt: str = Field(..., description="what to draw (content only; the project style is added)")
    asset_type: prompts.AssetType = Field("object", description="object, character, creature, tile, icon, ui, background, effect, free")
    width: int | None = Field(None, ge=256, le=2048)
    height: int | None = Field(None, ge=256, le=2048)
    steps: int = Field(8, ge=1, le=50, description="steps (Z-Image and full Qwen-Image; Turbo always uses 8)")
    use_style: bool = Field(True, description="attach the project's global style")
    raw_prompt: bool = Field(False, description="use the prompt literally, without composition")
    engine: EngineName | None = Field(None, description="engine: z-image (fast), qwen-image-2.1 (Turbo, 8 steps, "
                                                        "best with text and composition) or qwen-image-2.1-full (25 "
                                                        "steps). Empty = the project's 2d.engine, otherwise z-image. The "
                                                        "Qwen-Image 2.1 license does not allow commercial use")
    negative: str = Field("", description=(
        "what must not appear, separated by commas; the project's own list is added. Qwen-Image 2.1 takes it as a negative prompt; "
        "Z-Image has none, so it goes at the end of the prompt as \"no X, no Y\""))


class Text2D(Pipeline):
    id = "2d.text2d"
    title = "Text → 2D"
    description = ("Generates a 2D asset from text (Z-Image Turbo or Qwen-Image 2.1), with the project style, "
                   "transparent background and optional pixelization.")
    resources = {"gpu"}
    kind = "image"
    Params = Text2DParams
    force_pixel: bool | None = None

    def run(self, ctx: Context, p: Text2DParams) -> list[OutputFile]:
        style = ctx.style()
        pixel = _pixel_or_none(style, p, self.force_pixel)
        transparent = p.transparent if p.transparent is not None else (
            bool(style.get("transparent", True)) and p.asset_type not in prompts.OPAQUE_TYPES)
        full = p.prompt if p.raw_prompt else prompts.compose(p.prompt, style, p.asset_type, pixel is not None, p.use_style)
        w = imaging.snap(p.width or int(style.get("width", 1024)))
        h = imaging.snap(p.height or int(style.get("height", 1024)))
        seed = _seed(p.seed)
        engine = p.engine or style.get("engine") or "z-image"
        negative = ", ".join(x for x in (p.negative, style.get("negative") if p.use_style and not p.raw_prompt else "") if x)
        if engine == "z-image" and negative:
            full = f"{full.rstrip(' .')}. {prompts.without(negative)}."
        ctx.log(f"prompt: {full}")
        if engine not in ENGINES:
            raise ValueError(tr("unknown engine: {engine} (available: {ENGINES})", engine=engine, ENGINES=', '.join(ENGINES)))
        models = _models(style)
        if engine == "z-image":
            need = {"diffusion_models": models["zimage_unet"], "text_encoders": models["zimage_clip"], "vae": models["zimage_vae"]}
            if transparent:
                need["background_removal"] = models["bg_removal"]
            _ensure_comfy(ctx, need)
            g, img_id, mask_id = graphs.text2img_zimage(full, w, h, seed, p.steps, models=models,
                                                        remove_bg=transparent, loras=style.get("loras") or [])
            model_name = "z-image-turbo"
        else:
            turbo = engine == "qwen-image-2.1"
            unet = models["qi21_unet" if turbo else "qi21_full_unet"]
            need = {"diffusion_models": unet, "text_encoders": models["qi21_clip"], "vae": models["qi21_vae"]}
            if transparent:
                need["background_removal"] = models["bg_removal"]
            _use_comfy_with(ctx, graphs.QI21_NODES, need, "o Qwen-Image 2.1")
            g, img_id, mask_id = graphs.text2img_qwen21(full, w, h, seed, models=models, turbo=turbo,
                                                        steps=p.steps if p.steps != 8 else 25, negative=negative,
                                                        remove_bg=transparent, loras=style.get("qi21_loras") or [])
            model_name = "qwen-image-2.1-turbo" if turbo else "qwen-image-2.1"
        out = _run(ctx, g, [img_id, mask_id])
        ctx.meta.update(seed=seed, prompt=p.prompt, extra={"full_prompt": full, "model": model_name,
                                                           "width": w, "height": h, "asset_type": p.asset_type})
        if engine != "z-image":
            _noncommercial(ctx, "Qwen-Image 2.1")
        return _finish(ctx, out[img_id], mask=out.get(mask_id) if mask_id else None, pixel=pixel,
                       palette=_palette(style))


class Text2Pixel(Text2D):
    id = "2d.text2pixel"
    title = "Text → Pixel Art"
    description = "Text → 2D already pixelized (grid, project palette and binary alpha)."
    kind = "sprite"
    force_pixel = True


# ---------------------------------------------------------------- Image → 2D

class Image2DParams(_GenParams):
    prompt: str = Field("", description="extra description/adjustments for the redraw")
    asset_type: prompts.AssetType = "object"
    use_refs: bool = Field(True, description="use the project's reference images as a style guide")
    reference_assets: list[str] = Field(default_factory=list, description="up to 2 extra refs (asset or file)")
    steps: int = Field(4, ge=1, le=50)
    megapixels: float = Field(1.0, ge=0.25, le=2.0)


class Image2D(Pipeline):
    id = "2d.image2d"
    title = "Image → 2D"
    description = "Redraws an image (photo, sketch, render) as a 2D asset in the project style (Qwen-Image-Edit)."
    resources = {"gpu"}
    requires_input = True
    Params = Image2DParams

    def default_slug(self, params: Image2DParams) -> str:
        return Path((params.input_asset or "asset").split("@")[0]).stem + "-2d"

    def run(self, ctx: Context, p: Image2DParams) -> list[OutputFile]:
        style = ctx.style()
        pixel = _pixel_or_none(style, p)
        transparent = p.transparent if p.transparent is not None else (
            bool(style.get("transparent", True)) and p.asset_type not in prompts.OPAQUE_TYPES)
        src = imaging.flatten(_input_image(ctx))
        refs = _ref_images(ctx, style, p.use_refs, p.reference_assets,
                           query=p.prompt or (ctx.input.prompt if ctx.input else None) or (ctx.input.name if ctx.input else None))
        instruction = prompts.to2d_instruction(p.prompt, style, p.asset_type, bool(refs), pixel is not None)
        seed = _seed(p.seed)
        _ensure_comfy(ctx)
        names = [_upload(ctx, src, "src.png")] + [_upload(ctx, r, f"ref{i}.png") for i, r in enumerate(refs)]
        ctx.log(tr("instruction: {instruction}", instruction=instruction))
        g, img_id, mask_id = graphs.qwen_edit(instruction, names, seed, p.steps, models=_models(style),
                                              megapixels=p.megapixels, remove_bg=transparent)
        out = _run(ctx, g, [img_id, mask_id])
        ctx.meta.update(seed=seed, prompt=p.prompt or None,
                        extra={"instruction": instruction, "model": "qwen-image-edit-2511", "refs": len(refs)})
        return _finish(ctx, out[img_id], mask=out.get(mask_id) if mask_id else None, pixel=pixel,
                       palette=_palette(style))


# ---------------------------------------------------------------- Edit

class EditParams(PipelineParams):
    """`prompt` is accepted as another name of `instruction`."""
    instruction: str = Field(..., min_length=1, description=(
        "what to change, e.g. \"make the sword blade blue and add frost\" (also accepted as `prompt`). To move something, do it in two "
        "edits, or it comes out twice: first \"remove the lantern and fill its place with the wall\", then \"add the same lantern on "
        "the left of the door\" with the original in reference_assets. To change one spot only, use region or mask"))
    reference_assets: list[str] = Field(default_factory=list, description="up to 2 reference images (asset or file)")
    mask: str | None = Field(None, description="mask (file/asset; white = editable area). Outside it the original is kept")
    region: tuple[float, float, float, float] | None = Field(None, description=(
        "only change inside this rectangle: left, top, right, bottom, from 0 to 1 of the picture. The rest stays pixel by pixel"))
    keep_style: bool = True
    seed: int | None = None
    steps: int = Field(4, ge=1, le=50)
    megapixels: float = Field(1.0, ge=0.25, le=2.0)
    transparent: bool | None = Field(None, description="empty = keep transparency if the input had alpha")
    pixelize: bool | None = Field(None, description="empty = pixelize if the input was a sprite")

    @model_validator(mode="before")
    @classmethod
    def _prompt_is_instruction(cls, data: Any) -> Any:
        if isinstance(data, dict) and "prompt" in data:
            data = dict(data)
            text = data.pop("prompt")
            if not data.get("instruction"):
                data["instruction"] = text
        return data

    @model_validator(mode="after")
    def _rectangle(self):
        if self.region and not (0 <= self.region[0] < self.region[2] <= 1 and 0 <= self.region[1] < self.region[3] <= 1):
            raise ValueError("region must be left, top, right, bottom between 0 and 1")
        return self


class Edit(Pipeline):
    id = "2d.edit"
    title = "2D Edit"
    description = "Edits an asset by natural-language instruction (Qwen-Image-Edit), with optional mask and references. Creates a new version."
    resources = {"gpu"}
    requires_input = True
    same_asset = True
    Params = EditParams

    def run(self, ctx: Context, p: EditParams) -> list[OutputFile]:
        style = ctx.style()
        original = _input_image(ctx)
        was_sprite = ctx.input is not None and ctx.input.kind == "sprite"
        if was_sprite:  # edits the high-resolution source when it exists
            srcs = ctx.input_files("source")
            if srcs:
                original = _open(srcs[0])
        transparent = p.transparent if p.transparent is not None else imaging.has_alpha(original)
        pixel_on = p.pixelize if p.pixelize is not None else was_sprite
        refs = [imaging.flatten(_resolve_image(ctx, r)) for r in p.reference_assets[:2]]
        instruction = prompts.edit_instruction(p.instruction, style, p.keep_style)
        seed = _seed(p.seed)
        _ensure_comfy(ctx)
        names = [_upload(ctx, imaging.flatten(original), "src.png")] + [_upload(ctx, r, f"ref{i}.png") for i, r in enumerate(refs)]
        ctx.log(tr("instruction: {instruction}", instruction=instruction))
        g, img_id, mask_id = graphs.qwen_edit(instruction, names, seed, p.steps, models=_models(style),
                                              megapixels=p.megapixels, remove_bg=transparent)
        out = _run(ctx, g, [img_id, mask_id])
        edited = out[img_id]
        alpha = out.get(mask_id) if mask_id else None
        if p.mask or p.region:
            region = _resolve_image(ctx, p.mask).convert("L") if p.mask else Image.new("L", original.size, 255)
            if p.region:
                w, h = region.size
                box = [round(v * s) for v, s in zip(p.region, (w, h, w, h))]
                inside = Image.new("L", region.size, 0)
                inside.paste(region.crop(box), box[:2])
                region = inside
            edited = imaging.composite_region(imaging.flatten(original), edited, region).convert("RGB")
            if alpha is not None:  # inside the mask uses the new alpha, outside keeps the original
                orig_a = original.convert("RGBA").split()[3]
                alpha = imaging.composite_region(orig_a.convert("RGB"), alpha.convert("RGB"), region).convert("L")
        elif edited.size != original.size:
            edited = edited.resize(original.size, Image.Resampling.LANCZOS)
            if alpha is not None:
                alpha = alpha.resize(original.size, Image.Resampling.BILINEAR)
        ctx.meta.update(seed=seed, prompt=p.instruction, extra={"instruction": instruction, "model": "qwen-image-edit-2511"})
        pixel = None
        if pixel_on:
            prev_pixel = (ctx.input.extra.get("pixel") if ctx.input else None) or {}
            pixel = _pixel_cfg(style, **{k: prev_pixel.get(k) for k in ("size", "colors", "outline", "dither", "scale", "mode")})
        return _finish(ctx, edited, mask=alpha, trim=not (p.mask or p.region), pixel=pixel, palette=_palette(style))


# ---------------------------------------------------------------- Enhancement

class EnhanceParams(PipelineParams):
    method: Literal["auto", "esrgan", "seedvr2", "nearest"] = Field(
        "auto", description="auto: nearest for sprites/pixel art, seedvr2 for the rest (faithful, slower); esrgan = fast, but the "
                            "4x-UltraSharp license does not allow commercial use")
    scale: float = Field(2.0, ge=1.0, le=8.0)
    seed: int | None = None
    color_correction: Literal["lab", "wavelet", "adain", "none"] = "lab"


class Enhance(Pipeline):
    id = "2d.enhance"
    title = "2D Enhancement"
    description = "Increases resolution and sharpness (SeedVR2, ESRGAN 4x-UltraSharp or nearest for pixel art). Preserves transparency."
    resources = {"gpu"}
    requires_input = True
    same_asset = True
    Params = EnhanceParams

    def run(self, ctx: Context, p: EnhanceParams) -> list[OutputFile]:
        style = ctx.style()
        img = _input_image(ctx)
        is_sprite = ctx.input is not None and ctx.input.kind == "sprite"
        method = p.method
        if method == "auto":
            method = "nearest" if is_sprite or max(img.size) <= 128 else "seedvr2"
        target = (round(img.width * p.scale), round(img.height * p.scale))
        alpha = img.convert("RGBA").split()[3] if imaging.has_alpha(img) else None
        ctx.meta.update(kind=ctx.input.kind if ctx.input else "image",
                        extra={"method": method, "scale": p.scale, "from": list(img.size), "to": list(target)})
        out_path = ctx.version_dir / ("sprite.png" if is_sprite else "image.png")

        if method == "nearest":
            k = max(1, round(p.scale))
            img.resize((img.width * k, img.height * k), Image.Resampling.NEAREST).save(out_path)
            return [OutputFile(out_path, "primary")]

        _ensure_comfy(ctx)
        name = _upload(ctx, imaging.flatten(img), "src.png")
        if method == "esrgan":
            _noncommercial(ctx, "4x-UltraSharp")
            g, nid = graphs.upscale_esrgan(name, p.scale, models=_models(style))
        else:
            g, nid = graphs.upscale_seedvr2(name, p.scale, _seed(p.seed), models=_models(style),
                                            color_correction=p.color_correction)
        up = _run(ctx, g, [nid], label=f"upscale {method}")[nid]
        if up.size != target:
            up = up.resize(target, Image.Resampling.LANCZOS)
        if alpha is not None:
            up = imaging.apply_mask(up, imaging.resize_alpha(alpha, up.size))
        up.save(out_path)
        return [OutputFile(out_path, "primary")]


# ---------------------------------------------------------------- Remove background

class RemoveBgParams(PipelineParams):
    model: Literal["birefnet", "lucida"] = Field(
        "birefnet", description="birefnet: general use, best with hair and thin parts; lucida: drawings, effects, glass and "
                                "smoke (optional download in Setup)")
    hard_edges: bool = Field(False, description="binary alpha (good for sprites)")
    threshold: int = Field(128, ge=1, le=254)
    trim: bool = Field(True, description="crop to the object's outline")
    padding: int = Field(0, ge=0, le=256)


class RemoveBg(Pipeline):
    id = "2d.remove_bg"
    title = "Remove background"
    description = "Removes the background (BiRefNet or Lucida) and writes a transparent PNG."
    resources = {"gpu"}
    requires_input = True
    same_asset = True
    Params = RemoveBgParams

    def run(self, ctx: Context, p: RemoveBgParams) -> list[OutputFile]:
        style = ctx.style()
        img = imaging.flatten(_input_image(ctx))
        models = _models(style)
        if p.model == "lucida":
            models["bg_removal"] = models["bg_lucida"]
        _ensure_comfy(ctx, {"background_removal": models["bg_removal"]})
        g, nid = graphs.remove_background(_upload(ctx, img, "src.png"), models=models)
        mask = _run(ctx, g, [nid], label=tr("removing background"))[nid]
        out = imaging.apply_mask(img, mask, hard=p.hard_edges, threshold=p.threshold)
        if p.trim:
            out = imaging.trim(out, p.padding)
        path = ctx.version_dir / "image.png"
        out.save(path)
        ctx.meta["kind"] = ctx.input.kind if ctx.input else "image"
        ctx.meta["extra"] = {"model": p.model}
        return [OutputFile(path, "primary")]


# ---------------------------------------------------------------- Pixelizer

class PixelizeParams(PipelineParams):
    mode: Literal["downscale", "grid"] = Field(
        "downscale", description="downscale: any image; grid: image that already looks like pixel art (detects the grid)")
    size: int | None = Field(None, ge=4, le=512, description="longest side in art pixels (default 2d.pixel.size or 64)")
    cell: float | None = Field(None, ge=1, description="image px per art pixel (overrides size)")
    colors: int | None = Field(None, ge=2, le=256)
    palette: list[str] | None = Field(None, description="explicit hex palette")
    use_project_palette: bool = True
    palette_from_refs: bool = Field(False, description="extract the palette from the project refs")
    dither: bool | None = None
    outline: str | None = Field(None, description="hex color of the outer outline, e.g. #1a1c2c")
    remove_bg: Literal["auto", "yes", "no"] = "auto"
    crop: bool = True
    scale: int | None = Field(None, ge=1, le=16, description="nearest factor of the final file")
    min_island: int = Field(2, ge=1)


class Pixelize(Pipeline):
    id = "2d.pixelize"
    title = "2D Pixelizer"
    description = "Converts any image to pixel-perfect pixel art (grid, project palette, binary alpha, outline). Runs on CPU."
    resources = {"cpu"}
    kind = "sprite"
    requires_input = True
    same_asset = True
    Params = PixelizeParams

    def run(self, ctx: Context, p: PixelizeParams) -> list[OutputFile]:
        style = ctx.style()
        img = _input_image(ctx)
        cfg = _pixel_cfg(style, size=p.size, colors=p.colors, dither=p.dither, outline=p.outline, scale=p.scale, mode=p.mode)
        palette = _palette(style, p.palette, p.use_project_palette)
        if palette is None and p.palette_from_refs and style.get("refs"):
            palette = extract_palette([_open(Path(r)) for r in style["refs"]], cfg["colors"])
        ctx.progress(0.2, tr("pixelating"))
        res = pixelize(img, mode=cfg["mode"], size=None if p.cell else cfg["size"], cell=p.cell, colors=cfg["colors"],
                       palette=palette, dither=bool(cfg["dither"]), outline_color=cfg["outline"],
                       remove_bg={"auto": "auto", "yes": True, "no": False}[p.remove_bg], crop=p.crop,
                       scale=int(cfg["scale"] or 1), min_island=p.min_island)
        d = ctx.version_dir
        res.scaled.save(d / "sprite.png")
        imaging.preview(res.sprite, 512).save(d / "preview.png")
        ctx.meta["extra"] = {"pixel": {**cfg, "art_size": list(res.sprite.size), "colors_used": res.colors,
                                       "palette": res.palette(),
                                       "grid_cell": res.grid.cell if res.grid else None}}
        files = [OutputFile(d / "sprite.png", "primary"), OutputFile(d / "preview.png", "preview")]
        # keeps the high-resolution source for future edits
        src = (ctx.input_files("source") or ctx.input_files("primary"))[0]
        dest = d / f"source{src.suffix.lower()}"
        shutil.copy2(src, dest)
        files.append(OutputFile(dest, "source"))
        return files


# ---------------------------------------------------------------- Checkpoint (SD/SDXL/Pony/Illustrious)

class CheckpointParams(_GenParams):
    prompt: str = Field(..., description="what to draw; for Pony/Illustrious use tags (score_9, 1girl, ...)")
    negative: str = Field("", description="negative prompt (empty = the project's 2d.checkpoint_negative or default)")
    checkpoint: str = Field("", description="file in models/checkpoints (empty = the project's 2d.checkpoint)")
    loras: list[dict[str, Any]] = Field(default_factory=list, description='[{"name": "x.safetensors", "strength": 0.8}]')
    asset_type: prompts.AssetType = "object"
    use_style: bool = Field(True, description="attach the project's style prompt")
    width: int | None = Field(None, ge=256, le=2048)
    height: int | None = Field(None, ge=256, le=2048)
    steps: int = Field(28, ge=1, le=100)
    cfg: float = Field(6.0, ge=1.0, le=20.0)
    sampler: str = "euler_ancestral"
    scheduler: str = "normal"
    clip_skip: int = Field(0, ge=0, le=4, description="2 for Pony/Illustrious/anime")


DEFAULT_NEGATIVE = "lowres, bad anatomy, bad hands, extra fingers, blurry, jpeg artifacts, watermark, text, signature"


class CheckpointText2D(Pipeline):
    id = "2d.checkpoint"
    title = "Text → 2D (checkpoint)"
    description = ("Generates with any SD/SDXL/Pony/Illustrious checkpoint installed in ComfyUI + LoRAs (e.g. style "
                   "models or adult models in 18+ projects). Optional transparent background and pixelization.")
    resources = {"gpu"}
    kind = "image"
    Params = CheckpointParams

    def run(self, ctx: Context, p: CheckpointParams) -> list[OutputFile]:
        style = ctx.style()
        ckpt = p.checkpoint or style.get("checkpoint") or ""
        _ensure_comfy(ctx)
        available = ctx.comfy.models("checkpoints")
        if not ckpt:
            raise ValueError(tr("choose a checkpoint (or set 2d.checkpoint in the project). Installed: {available}", available=available))
        if ckpt not in available:
            raise ValueError(tr("checkpoint not found in ComfyUI: {ckpt}. Installed: {available}", ckpt=ckpt, available=available))
        loras = list(p.loras) + list(style.get("checkpoint_loras") or [])
        missing = [lr["name"] for lr in loras if lr["name"] not in ctx.comfy.models("loras")]
        if missing:
            raise ValueError(tr("LoRAs not found in models/loras: {missing}", missing=missing))
        pixel = _pixel_or_none(style, p)
        transparent = p.transparent if p.transparent is not None else (
            bool(style.get("transparent", True)) and p.asset_type not in prompts.OPAQUE_TYPES)
        parts = [p.prompt]
        if p.use_style and style.get("prompt"):
            parts.append(style["prompt"])
        if transparent:
            parts.append("simple background, white background")
        full = ", ".join(x for x in parts if x)
        negative = p.negative or style.get("checkpoint_negative") or DEFAULT_NEGATIVE
        is_xl = "xl" in ckpt.lower() or "pony" in ckpt.lower() or "illustrious" in ckpt.lower()
        side = 1024 if is_xl else 512
        w = imaging.snap(p.width or int(style.get("width", side)))
        h = imaging.snap(p.height or int(style.get("height", side)))
        seed = _seed(p.seed)
        ctx.log(f"{ckpt} | prompt: {full}")
        g, img_id, mask_id = graphs.text2img_checkpoint(full, negative, w, h, seed, checkpoint=ckpt, steps=p.steps,
                                                        cfg=p.cfg, sampler=p.sampler, scheduler=p.scheduler,
                                                        clip_skip=p.clip_skip, loras=loras, models=_models(style),
                                                        remove_bg=transparent)
        out = _run(ctx, g, [img_id, mask_id])
        ctx.meta.update(seed=seed, prompt=p.prompt, extra={"full_prompt": full, "negative": negative, "checkpoint": ckpt,
                                                           "loras": loras, "width": w, "height": h})
        return _finish(ctx, out[img_id], mask=out.get(mask_id) if mask_id else None, pixel=pixel, palette=_palette(style))


PIPELINES: list[Pipeline] = [Text2D(), Text2Pixel(), CheckpointText2D(), Image2D(), Edit(), Enhance(), RemoveBg(), Pixelize()]
