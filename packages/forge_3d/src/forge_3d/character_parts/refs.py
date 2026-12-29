"""3d.character_ref: a clean reference picture of one part (head, body or item), made from the approved concept."""
from __future__ import annotations

import io
import random
from typing import Literal

import numpy as np
from forge_core import Context, OutputFile, Pipeline, PipelineParams
from PIL import Image
from pydantic import Field
from scipy import ndimage

from ..pipelines import derived_slug
from . import prompts

IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def figure_box(image: Image.Image) -> tuple[int, int, int, int]:
    """Bounding box of what stands out from the (plain) background, from transparency or from the border's color."""
    rgba = np.asarray(image.convert("RGBA"))
    if (rgba[..., 3] < 128).mean() > 0.05:
        mask = rgba[..., 3] >= 128
    else:
        a = rgba[..., :3].astype(np.float32)
        rows = np.concatenate([a[:, :4], a[:, -4:]], axis=1).mean(axis=1, keepdims=True)    # the backdrop may be a gradient
        mask = np.abs(a - rows).max(axis=2) > 28
    mask = ndimage.binary_opening(mask, iterations=2)
    labels, n = ndimage.label(mask)
    if not n:
        return (0, 0, image.width, image.height)
    sizes = ndimage.sum(mask, labels, range(1, n + 1))
    ys, xs = np.nonzero(labels == int(np.argmax(sizes)) + 1)
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)


def head_crop(image: Image.Image) -> tuple[int, int, int, int] | None:
    """Region around the head of a full-body picture (None: it already is a close-up)."""
    x0, y0, x1, y1 = figure_box(image)
    h = y1 - y0
    if h < 1.5 * (x1 - x0) or h < 200:
        return None
    a = np.asarray(image.convert("L"), dtype=np.float32)[y0:y0 + max(int(0.1 * h), 4), x0:x1]
    edge = np.abs(a - np.median(np.concatenate([a[:, :3], a[:, -3:]], axis=1))) > 24
    cols = np.nonzero(edge.any(axis=0))[0]
    cx = x0 + (float(cols.mean()) if len(cols) else (x1 - x0) / 2)
    side = 0.30 * h
    top = max(0.0, y0 - 0.035 * h)
    left = min(max(0.0, cx - side / 2), max(0.0, image.width - side))
    return (int(left), int(top), int(min(image.width, left + side)), int(min(image.height, top + side)))


class CharacterRefParams(PipelineParams):
    part: Literal["head", "body", "item"] = Field("head", description=(
        "head: close-up of the same face with a bare neck; body: whole figure in A-pose, empty hands, without the things in "
        "`remove`; item: one garment or prop alone"))
    remove: list[str] = Field(default_factory=list, description=(
        'things to leave out, named as in the picture, e.g. ["cape", "sword"]: everything that will be its own part'))
    item: str = Field("", description='part=item: what to isolate, e.g. "round wooden shield"')
    item_in_concept: bool = Field(True, description="part=item: false when the concept does not show it (it is designed in the same style)")
    view: Literal["held", "worn", "free"] = Field("free", description="part=item: held = upright, handle at the bottom; worn = as it sits on the body")
    outfit: str | None = Field(None, description="part=body: the clothes in words; helps when something was hidden by a removed item")
    hair_up: bool = Field(False, description=(
        "for long hair: pin it up on the body reference, so it does not merge with the shoulders (the detailed head keeps the real hairstyle)"))
    notes: str | None = Field(None, description='extra instruction, e.g. "keep the glasses"')
    instruction: str | None = Field(None, description="replace the whole instruction (advanced)")
    crop: bool = Field(True, description="part=head: enlarge the head region of a full-body concept first (a separate portrait is better: more pixels)")
    seed: int | None = None
    steps: int = Field(8, ge=1, le=50, description="8 keeps faces and buckles crisp; 4 is a faster draft")
    megapixels: float = Field(0, ge=0, le=4, description="size of the result (0 = 1.5 for heads and items, 1.8 for bodies)")


class CharacterRef(Pipeline):
    id = "3d.character_ref"
    title = "Character part reference"
    description = ("From an approved character concept, draw a clean picture of one part made for 3D generation: the head alone "
                   "(same face, bare neck, even light), the body in A-pose without cape/weapons, or one garment/prop on its own. "
                   "Input: the concept image, always the original one and not another edit. Feed the result to 3d.image_to_3d.")
    kind = "image"
    Params = CharacterRefParams
    requires_input = True

    def default_slug(self, params: CharacterRefParams) -> str:
        return derived_slug(params, params.item or params.part)

    def run(self, ctx: Context, params: CharacterRefParams) -> list[OutputFile]:
        from forge_2d.graphs import DEFAULT_MODELS as MODELS_2D
        from forge_2d.graphs import qwen_edit
        from forge_core.comfy_select import use_instance

        source = next((f for f in ctx.input_files("primary") + ctx.input_files() if f.suffix.lower() in IMAGES), None)
        if source is None:
            raise ValueError("input must be the concept image (png/jpg/webp)")
        if params.part == "item" and not params.item.strip() and not params.instruction:
            raise ValueError("say which item to isolate")
        image = Image.open(source)
        image = _flatten(image)
        box = head_crop(image) if params.part == "head" and params.crop else None
        if box:
            image = image.crop(box)
            scale = 1024 / max(image.size)
            if scale > 1:
                image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
            ctx.log(f"head region of the concept: {box}")
        src = ctx.version_dir / "source.png"
        image.save(src)
        text = params.instruction or {
            "head": lambda: prompts.head(params.remove, params.notes),
            "body": lambda: prompts.body(params.remove, params.outfit, params.notes, params.hair_up),
            "item": lambda: prompts.item(params.item, params.view, params.item_in_concept) + prompts.note(params.notes),
        }[params.part]()
        models = {**MODELS_2D, **(ctx.style("2d").get("models") or {})}
        use_instance(ctx, files={"diffusion_models": models["qwen_edit_unet"]}, what="Qwen-Image-Edit")
        seed = params.seed if params.seed is not None else random.randrange(2**31)
        graph, node, _ = qwen_edit(text, [ctx.comfy.upload_image(src)], seed, params.steps, models=models,
                                   megapixels=params.megapixels or (1.8 if params.part == "body" else 1.5))
        outs = ctx.comfy.run_workflow(graph.to_dict(), output_nodes=[node],
                                      on_progress=lambda v, m: ctx.progress(0.05 + 0.9 * v, f"drawing the {params.item or params.part}"))
        out = next(o for o in outs if o.node_id == node)
        path = ctx.version_dir / "image.png"
        Image.open(io.BytesIO(ctx.comfy.download(out.filename, out.subfolder, out.type))).convert("RGB").save(path)
        ctx.meta.update(prompt=text, seed=seed)
        return [OutputFile(path, "primary", "image/png"), OutputFile(src, "source", "image/png")]


def _flatten(image: Image.Image) -> Image.Image:
    if image.mode in ("RGBA", "LA", "P"):
        rgba = image.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (205, 207, 211, 255))
        bg.alpha_composite(rgba)
        return bg.convert("RGB")
    return image.convert("RGB")
