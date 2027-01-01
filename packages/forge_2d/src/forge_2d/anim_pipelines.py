"""Sprite animation pipelines.

2d.animate      base sprite + "walking in profile" + N frames  ->  asset kind=animation
2d.anim_frame   regenerates/edits one frame of an animation (new version)
2d.anim_edit    non-AI operations: delete, duplicate, move, duration, fps, reverse, ping-pong, mirror, replace
"""
from __future__ import annotations

import io
import math
import random
from pathlib import Path
from typing import Any, Literal

import numpy as np
from PIL import Image
from pydantic import Field

from forge_core.i18n import tr
from forge_core import AssetVersion, ComfyError, OutputFile, Pipeline, PipelineParams, slugify
from forge_core.pipeline import Context
from forge_core.runner import resolve_input

from . import graphs, imaging
from .animation import (ANIM_FILE, PRESETS, Anchor, Animation, align_frames, find_cycle, fit_canvas, phases_for,
                        sample_indices)
from .pixel import extract_palette, pixelize
from .pipelines import _ensure_comfy, _models, _open, _seed, _upload

PresetName = Literal[tuple(PRESETS)]  # type: ignore[valid-type]

# ---------------------------------------------------------------- helpers


def _run_batch(ctx: Context, graph: graphs.Graph, want: list[str | None], span: tuple[float, float], label: str
               ) -> dict[str, list[Image.Image]]:
    """Like pipelines._run, but returns all images of each node (frame batches), in order."""
    ctx.check_cancelled()
    a, b = span
    ctx.progress(a, label)
    outs = ctx.comfy.run_workflow(graph.to_dict(), on_progress=lambda v, m: ctx.progress(a + (b - a) * v, label))
    result: dict[str, list[Image.Image]] = {}
    for o in sorted(outs, key=lambda o: o.filename):
        if o.node_id in want:
            result.setdefault(o.node_id, []).append(_open(io.BytesIO(ctx.comfy.download(o.filename, o.subfolder, o.type))))
    missing = [w for w in want if w and w not in result]
    if missing:
        raise ComfyError(tr("workflow produced no output in nodes {missing}", missing=missing))
    return result


def _comfy_has(ctx: Context, folder: str, name: str) -> bool:
    try:
        return name in ctx.comfy.models(folder)
    except Exception:
        return False


WAN_FILES = (("diffusion_models", "wan_high"), ("diffusion_models", "wan_low"), ("loras", "wan_lora_high"),
             ("loras", "wan_lora_low"), ("text_encoders", "wan_clip"), ("vae", "wan_vae"))


def _local_model_dirs() -> list[Path]:
    """Known local model folders (Comfy Desktop + FORGE_COMFY_MODELS_DIR)."""
    import os

    dirs = []
    if os.environ.get("FORGE_COMFY_MODELS_DIR"):
        dirs.append(Path(os.environ["FORGE_COMFY_MODELS_DIR"]))
    if os.environ.get("LOCALAPPDATA"):
        dirs.append(Path(os.environ["LOCALAPPDATA"]) / "Comfy-Desktop" / "ComfyUI-Shared" / "models")
    return [d for d in dirs if d.is_dir()]


def video_status(ctx: Context, models: dict[str, str]) -> tuple[bool, str]:
    """(ready, reason). Requires all Wan files in Comfy and no download in progress
    (<file>.dl / .part / .partial markers in the local folders)."""
    missing = [models[key] for folder, key in WAN_FILES if not _comfy_has(ctx, folder, models[key])]
    if missing:
        return False, tr("Wan models missing in ComfyUI: {missing}", missing=missing)
    for d in _local_model_dirs():
        for folder, key in WAN_FILES:
            f = d / folder / models[key]
            for suffix in (".dl", ".part", ".partial", ".download"):
                if Path(str(f) + suffix).exists():
                    return False, tr("{models} is still downloading", models=models[key])
    return True, ""


def _friendly(e: Exception) -> str:
    msg = str(e)
    if "UNETLoader" in msg and ("shape" in msg or "invalid" in msg or "header" in msg.lower()):
        return tr("incomplete or corrupted model file (download in progress?): {msg}", msg=msg)
    return msg


class BaseSprite:
    """High-resolution base sprite to generate from + pixel art info to restore the style."""

    def __init__(self, ctx: Context, av: AssetVersion | None, path: Path | None):
        self.av = av
        store = ctx.project.store
        self.is_sprite = bool(av and av.kind == "sprite")
        if av is not None:
            src = (store.files_of(av, "source") if self.is_sprite else []) or store.files_of(av, "primary")
            img = _open(src[0])
        else:
            img = _open(path)
        self.hi = imaging.trim(img.convert("RGBA"), 0) if imaging.has_alpha(img) else img.convert("RGBA")
        self.sprite = _open(store.files_of(av, "primary")[0]).convert("RGBA") if self.is_sprite else None
        self.pixel = dict(av.extra.get("pixel") or {}) if self.is_sprite and av else {}

    @property
    def ref(self) -> str | None:
        return self.av.ref if self.av else None

    def palette(self) -> np.ndarray | None:
        return extract_palette([self.sprite], 256) if self.sprite is not None else None

    def art_height(self) -> int | None:
        if self.sprite is None:
            return None
        bbox = self.sprite.split()[3].getbbox()
        return (bbox[3] - bbox[1]) if bbox else self.sprite.height


def _content_height(img: Image.Image) -> int:
    bbox = img.split()[3].point(lambda v: 255 if v > 16 else 0).getbbox()
    return (bbox[3] - bbox[1]) if bbox else img.height


def _pixelize_frames(frames: list[Image.Image], base: BaseSprite, style: dict[str, Any], art_height: int | None,
                     colors: int | None) -> tuple[list[Image.Image], dict[str, Any]]:
    """Pixelizes all frames with the same grid and palette (consistency across frames)."""
    h = max(_content_height(f) for f in frames)
    target = art_height or int((style.get("pixel") or {}).get("size", 64))
    cell = max(1.0, h / max(1, target))
    palette = base.palette()
    ncolors = colors or int(base.pixel.get("colors") or (style.get("pixel") or {}).get("colors", 16))
    if palette is None and style.get("palette"):
        from .pixel import hex_to_rgb
        palette = hex_to_rgb(style["palette"])
    if palette is None:  # common palette extracted from all frames
        palette = extract_palette(frames, ncolors)
    outline = base.pixel.get("outline") or (style.get("pixel") or {}).get("outline")
    out = [pixelize(f, mode="downscale", size=None, cell=cell, palette=palette, colors=ncolors, remove_bg=False,
                    crop=False, outline_color=outline, min_island=2).sprite for f in frames]
    return out, {"cell": cell, "art_height": target, "colors": ncolors, "outline": outline}


def _compose_canvas(img: Image.Image, size: tuple[int, int], height_frac: float, bottom_frac: float = 0.1) -> Image.Image:
    """Sprite on a white background on a WxH canvas, centered, with slack for the movement."""
    W, H = size
    k = min(height_frac * H / img.height, 0.8 * W / img.width)
    s = img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (W, H), "white")
    y = round(H * (1 - bottom_frac)) - s.height if bottom_frac is not None else (H - s.height) // 2
    canvas.paste(imaging.flatten(s), ((W - s.width) // 2, max(0, y)), s.split()[3] if s.mode == "RGBA" else None)
    return canvas


def _anim_prompt(action: str, preset_motion: str, style: dict[str, Any], in_place: bool) -> str:
    parts = [p.strip().rstrip(".") for p in (action, preset_motion) if p and p.strip()]
    if in_place:
        parts.append("The character stays in place at the center of the frame (in-place animation, like on a treadmill)")
    parts.append("Static camera, the camera does not move or zoom. Plain solid white background")
    parts.append("2D game sprite animation, keep exactly the same character design, outfit, colors, proportions and art style")
    if style.get("prompt"):
        parts.append(style["prompt"].strip().rstrip("."))
    return ". ".join(parts) + "."


# ---------------------------------------------------------------- 2d.animate

class AnimateParams(PipelineParams):
    prompt: str = Field("", description="animation action, e.g. \"walking to the right, in profile\"")
    preset: PresetName | None = Field(None, description="motion preset: " + ", ".join(f"{k} ({v.title})" for k, v in PRESETS.items()))
    frames: int | None = Field(None, ge=2, le=32, description="number of sprites in the animation (preset default or 8)")
    method: Literal["auto", "video", "edit"] = Field(
        "auto", description="video: Wan 2.2 generates the motion (best); edit: Qwen generates pose by pose; auto: video if installed")
    fps: int | None = Field(None, ge=1, le=60)
    loop: bool | None = Field(None, description="looping animation (empty = preset default)")
    anchor: Literal["auto", "bottom", "center", "union", "none"] = Field(
        "auto", description="bottom: fixed feet (walk/run); center: items; union: keeps displacement (jump)")
    duration: float | None = Field(None, ge=0.5, le=5.0, description="seconds of video generated (video method)")
    resolution: int = Field(640, ge=320, le=960, description="longer side of the generated video")
    loop_strategy: Literal["cycle", "flf"] = Field(
        "cycle", description="loops in the video method: cycle = long video + cycle detection (continuous motion); "
                             "flf = first and last frame identical (starts and ends in the base pose)")
    pixelize: bool | None = Field(None, description="empty = pixelize if the base sprite is pixel art")
    pixel_colors: int | None = Field(None, ge=2, le=256)
    seed: int | None = None


class Animate(Pipeline):
    id = "2d.animate"
    title = "Animate sprite"
    description = ("Creates an animation (N frames) from a base sprite and an action prompt, keeping the "
                   "character/item. Generates a GIF and sprite sheet; exports grid+JSON, frames or GIF.")
    resources = {"gpu"}
    kind = "animation"
    requires_input = True
    Params = AnimateParams

    def default_slug(self, p: AnimateParams) -> str:
        base = (p.input_asset or "sprite").split("@")[0]
        base = Path(base).stem if ("/" in base or "\\" in base) else base
        what = p.preset or " ".join(slugify(p.prompt).split("-")[:3]) or "anim"
        return f"{base}-{what}"

    def run(self, ctx: Context, p: AnimateParams) -> list[OutputFile]:
        style = ctx.style()
        preset = PRESETS.get(p.preset) if p.preset else None
        n = p.frames or (preset.frames if preset else 8)
        fps = p.fps or (preset.fps if preset else 10)
        loop = p.loop if p.loop is not None else (preset.loop if preset else True)
        anchor: Anchor = (preset.anchor if preset else "bottom") if p.anchor == "auto" else p.anchor  # type: ignore[assignment]
        base = BaseSprite(ctx, ctx.input, ctx.input_path)
        pixel_on = p.pixelize if p.pixelize is not None else (base.is_sprite or bool(style.get("pixel_art")))
        seed = _seed(p.seed)
        _ensure_comfy(ctx)
        models = _models(style)

        method = p.method
        ready, why = video_status(ctx, models)
        if method == "auto":
            method = "video" if ready else "edit"
            if not ready:
                ctx.log(tr("using pose by pose (video unavailable: {why})", why=why))
        elif method == "video" and not ready:
            raise ComfyError(tr("video method unavailable: {why}. Use method=edit or wait.", why=why))
        ctx.log(tr("method: {method}, {n} frames, {fps} fps, loop={loop}, anchor={anchor}", method=method, n=n, fps=fps, loop=loop, anchor=anchor))

        if method == "video":
            try:
                raw = self._video(ctx, p, base, preset, n, fps, loop, anchor, seed, models, style)
            except ComfyError as e:
                if p.method != "auto":
                    raise ComfyError(_friendly(e)) from None
                ctx.log(tr("video failed ({friendly}); trying pose by pose", friendly=_friendly(e)))
                method = "edit"
                raw = self._edit(ctx, p, base, preset, n, seed, models, style)
        else:
            raw = self._edit(ctx, p, base, preset, n, seed, models, style)

        ctx.progress(0.92, tr("aligning frames"))
        frames = align_frames(raw, anchor, pad=4)
        pixel_meta = None
        if pixel_on:
            ctx.progress(0.95, tr("pixelating"))
            frames, pixel_meta = _pixelize_frames(frames, base, style, base.art_height(), p.pixel_colors)
        meta = {"base": base.ref, "action": p.prompt, "preset": p.preset, "method": method, "anchor": anchor,
                "seed": seed, "pixel": pixel_meta}
        anim = Animation(frames, fps=fps, loop=loop, meta=meta)
        ctx.meta.update(kind="animation", seed=seed, prompt=p.prompt or (preset.title if preset else None),
                        extra={**ctx.meta.get("extra", {}), "base": base.ref, "frames": len(frames), "fps": fps, "loop": loop, "method": method,
                               "preset": p.preset, "size": list(anim.size), "pixel": pixel_meta})
        return anim.save(ctx.version_dir)

    # -- generation methods ------------------------------------------------
    def _video(self, ctx, p, base: BaseSprite, preset, n, fps, loop, anchor, seed, models, style) -> list[Image.Image]:
        res = imaging.snap(p.resolution, 16)
        portrait = base.hi.height >= base.hi.width * 1.15
        W, H = (imaging.snap(round(res * 0.75), 16), res) if portrait else (res, res)
        frac = 0.55 if anchor == "union" else 0.7
        start = _compose_canvas(base.hi, (W, H), frac, 0.1 if anchor != "center" else None)
        flf = loop and p.loop_strategy == "flf"
        # loops: long video (several cycles) to find a clean cycle after the start-up
        dur = p.duration or (3.0 if loop and not flf else min(5.0, max(1.5, n / fps * 1.5)))
        length = max(17, int(round(dur * 16 / 4)) * 4 + 1)
        prompt = _anim_prompt(p.prompt, preset.motion if preset else "", style, in_place=anchor in ("bottom", "center"))
        ctx.log(tr("video {W}x{H}, {length} frames ({length2:.1f}s), {flf}: {prompt}", W=W, H=H, length=length, length2=length / 16, flf='FLF' if flf else 'i2v', prompt=prompt))
        name = _upload(ctx, start, "start.png")
        g, fid, mid = graphs.wan_i2v(prompt, name, W, H, length, seed, models=models,
                                     end_image=name if flf else None, remove_bg=True)
        out = _run_batch(ctx, g, [fid, mid], (0.05, 0.88), tr("generating video"))
        rgba = [imaging.apply_mask(v, m) for v, m in zip(out[fid], out[mid])]
        if loop and not flf:
            cyc = find_cycle(rgba)
            if cyc:
                s, period, q = cyc
                idx = [s + round(i * period / n) for i in range(n)]
                ctx.log(tr("cycle detected: frames {s}..{s2} (period {period}, quality {q:.2f})", s=s, s2=s + period, period=period, q=q))
                ctx.meta.setdefault("extra", {})["cycle"] = {"start": s, "period": period, "quality": round(q, 3)}
                return [rgba[i] for i in idx]
            ctx.log(tr("no clear cycle in the video; sampling the whole video"))
        idx = sample_indices(len(rgba), n, flf)
        ctx.log(tr("{count} video frames; using {idx}", count=len(rgba), idx=idx))
        return [rgba[i] for i in idx]

    def _edit(self, ctx, p, base: BaseSprite, preset, n, seed, models, style) -> list[Image.Image]:
        src = imaging.flatten(base.hi)
        name = _upload(ctx, src, "base.png")
        motion = preset.motion if preset else ""
        frames = []
        for i, phase in enumerate(phases_for(preset, p.prompt, n)):
            ctx.check_cancelled()
            instr = (f"Redraw this exact same character (identical design, outfit, colors, proportions, art style and size). "
                     f"Animation: {'. '.join(x for x in (p.prompt, motion) if x)}. Frame {i + 1} of {n}: {phase}. "
                     f"Same framing and scale, plain white background.")
            g, img_id, mask_id = graphs.qwen_edit(instr, [name], seed + i, 4, models=models, remove_bg=True)
            out = _run_batch(ctx, g, [img_id, mask_id], (0.05 + 0.85 * i / n, 0.05 + 0.85 * (i + 1) / n), f"frame {i + 1}/{n}")
            frames.append(imaging.apply_mask(out[img_id][0], out[mask_id][0]))
        return frames


# ---------------------------------------------------------------- 2d.anim_frame

class AnimFrameParams(PipelineParams):
    frame: int = Field(..., ge=0, description="frame index (0 = first)")
    instruction: str = Field("", description="what to change, e.g. \"raise the left arm higher\". Empty = regenerate faithful to the base character")
    use_base: bool = Field(True, description="use the base sprite as an identity reference")
    seed: int | None = None


class AnimFrame(Pipeline):
    id = "2d.anim_frame"
    title = "Regenerate frame"
    description = "Regenerates or edits an animation frame with AI (Qwen Edit), keeping size, alignment and palette."
    resources = {"gpu"}
    kind = "animation"
    requires_input = True
    same_asset = True
    Params = AnimFrameParams

    def run(self, ctx: Context, p: AnimFrameParams) -> list[OutputFile]:
        if ctx.input is None or ctx.input.kind != "animation" or ctx.input.modality != "2d":
            raise ValueError(tr("input must be an animation"))
        anim = Animation.load(ctx.project.store.version_dir(ctx.input.slug, ctx.input.version))
        if not 0 <= p.frame < len(anim.frames):
            raise ValueError(tr("frame {frame} out of range (0..{count})", frame=p.frame, count=len(anim.frames) - 1))
        style = ctx.style()
        pixel = anim.meta.get("pixel")
        cur = anim.frames[p.frame]
        k = max(1, round(pixel["cell"])) if pixel else 1
        hi = cur.resize((cur.width * k, cur.height * k), Image.Resampling.NEAREST) if k > 1 else cur
        images = [imaging.flatten(hi)]
        base = None
        if p.use_base and anim.meta.get("base"):
            try:
                av, path = resolve_input(ctx.project, anim.meta["base"])
                base = BaseSprite(ctx, av, path)
                images.append(imaging.flatten(base.hi))
            except Exception:
                base = None
        instr = (p.instruction.strip().rstrip(".") + ". " if p.instruction.strip() else
                 "Redraw this animation frame cleanly, fixing any artifacts. ")
        instr += ("Keep the same pose and framing as image 1" +
                  (" and make the character exactly match the design, colors and proportions of image 2" if base else "") +
                  ". Plain white background.")
        seed = _seed(p.seed)
        _ensure_comfy(ctx)
        names = [_upload(ctx, im, f"in{i}.png") for i, im in enumerate(images)]
        g, img_id, mask_id = graphs.qwen_edit(instr, names, seed, 4, models=_models(style), remove_bg=True)
        out = _run_batch(ctx, g, [img_id, mask_id], (0.05, 0.85), tr("redoing the frame"))
        new = imaging.apply_mask(out[img_id][0], out[mask_id][0])
        new = new.resize(hi.size, Image.Resampling.LANCZOS)
        new = _match_placement(new, hi)
        if pixel:
            pal = extract_palette([f for f in anim.frames], 256)
            new = pixelize(new, mode="downscale", size=None, cell=k, palette=pal, colors=pixel.get("colors", 16),
                           remove_bg=False, crop=False, outline_color=pixel.get("outline"), min_island=2).sprite
        new = fit_canvas([new], anim.size, "bottom")[0]
        anim.frames[p.frame] = new
        ctx.meta.update(kind="animation", seed=seed, prompt=p.instruction or None,
                        extra={**(ctx.input.extra or {}), "edited_frame": p.frame})
        return anim.save(ctx.version_dir)


def _match_placement(new: Image.Image, ref: Image.Image) -> Image.Image:
    """Shifts `new` so that its base and center of mass match `ref` (same canvas)."""
    from .animation import _alpha, _bbox, _centroid_x

    a_new, a_ref = _alpha(new), _alpha(ref)
    b_new, b_ref = _bbox(a_new), _bbox(a_ref)
    if not b_new or not b_ref:
        return new
    dx = round(_centroid_x(a_ref) - _centroid_x(a_new))
    dy = b_ref[3] - b_new[3]
    out = Image.new("RGBA", new.size)
    out.paste(new, (dx, dy))
    return out


# ---------------------------------------------------------------- 2d.anim_edit

class AnimEditParams(PipelineParams):
    ops: list[dict[str, Any]] = Field(..., description=(
        "list of operations applied in order: {\"op\":\"delete\",\"frames\":[2,3]}, {\"op\":\"duplicate\",\"frame\":0}, "
        "{\"op\":\"move\",\"frame\":4,\"to\":0}, {\"op\":\"duration\",\"frames\":[1],\"ms\":200} (frames omitted = all), "
        "{\"op\":\"fps\",\"value\":12}, {\"op\":\"loop\",\"value\":false}, {\"op\":\"reverse\"}, {\"op\":\"pingpong\"}, {\"op\":\"flip_h\"}, "
        "{\"op\":\"replace\",\"frame\":2,\"image\":\"<file or slug@v>\"}, {\"op\":\"insert\",\"at\":1,\"image\":\"...\"}"))


class AnimEdit(Pipeline):
    id = "2d.anim_edit"
    title = "Edit animation"
    description = "Edits frames without AI (delete, duplicate, reorder, duration, fps, reverse, ping-pong, mirror, replace). Creates a new version."
    resources = {"cpu"}
    kind = "animation"
    requires_input = True
    same_asset = True
    Params = AnimEditParams

    def run(self, ctx: Context, p: AnimEditParams) -> list[OutputFile]:
        if ctx.input is None or ctx.input.kind != "animation" or ctx.input.modality != "2d":
            raise ValueError(tr("input must be an animation"))
        anim = Animation.load(ctx.project.store.version_dir(ctx.input.slug, ctx.input.version))
        frames, durs = list(anim.frames), list(anim.durations or [])

        def load_img(ref: str) -> Image.Image:
            av, path = resolve_input(ctx.project, ref)
            if av is not None:
                path = ctx.project.store.files_of(av, "primary")[0]
            return fit_canvas([_open(path).convert("RGBA")], anim.size, anim.meta.get("anchor", "bottom"))[0]

        for op in p.ops:
            kind = op.get("op")
            if kind == "delete":
                drop = set(op["frames"])
                keep = [i for i in range(len(frames)) if i not in drop]
                if not keep:
                    raise ValueError(tr("the animation needs at least 1 frame"))
                frames, durs = [frames[i] for i in keep], [durs[i] for i in keep]
            elif kind == "duplicate":
                i = op["frame"]
                frames.insert(i + 1, frames[i].copy())
                durs.insert(i + 1, durs[i])
            elif kind == "move":
                i, j = op["frame"], op["to"]
                f, d = frames.pop(i), durs.pop(i)
                frames.insert(j, f)
                durs.insert(j, d)
            elif kind == "duration":
                idx = op.get("frames") or range(len(frames))
                for i in idx:
                    durs[i] = int(op["ms"])
            elif kind == "fps":
                anim.fps = int(op["value"])
                durs = [round(1000 / anim.fps)] * len(frames)
            elif kind == "loop":
                anim.loop = bool(op["value"])
            elif kind == "reverse":
                frames.reverse()
                durs.reverse()
            elif kind == "pingpong":
                frames += frames[-2:0:-1]
                durs += durs[-2:0:-1]
            elif kind == "flip_h":
                frames = [f.transpose(Image.Transpose.FLIP_LEFT_RIGHT) for f in frames]
            elif kind == "replace":
                frames[op["frame"]] = load_img(op["image"])
            elif kind == "insert":
                at = int(op.get("at", len(frames)))
                frames.insert(at, load_img(op["image"]))
                durs.insert(at, durs[min(at, len(durs) - 1)] if durs else round(1000 / anim.fps))
            else:
                raise ValueError(tr("unknown operation: {kind}", kind=kind))
        out = Animation(frames, fps=anim.fps, loop=anim.loop, durations=durs, meta=anim.meta)
        ctx.meta.update(kind="animation", extra={**(ctx.input.extra or {}), "frames": len(frames), "fps": anim.fps,
                                                 "loop": anim.loop, "ops": [o.get("op") for o in p.ops]})
        return out.save(ctx.version_dir)


# ---------------------------------------------------------------- 2d.view (directions)

VIEWS: dict[str, str] = {
    "front": "seen from the front, facing the viewer",
    "back": "seen from behind, back view, facing away from the viewer",
    "right": "side view, profile facing right",
    "left": "side view, profile facing left",
    "front_right": "three-quarter view facing front-right",
    "front_left": "three-quarter view facing front-left",
    "back_right": "three-quarter back view, facing away to the right",
    "back_left": "three-quarter back view, facing away to the left",
}


OBJECT_VIEWS: dict[str, str] = {
    "front": "seen straight from its front",
    "back": "seen straight from behind, its back side",
    "right": "seen exactly from the side, its front pointing to the right",
    "left": "seen exactly from the side, its front pointing to the left",
    "front_right": "three-quarter view, its front turned to the right",
    "front_left": "three-quarter view, its front turned to the left",
    "back_right": "three-quarter view from behind, its front turned away to the right",
    "back_left": "three-quarter view from behind, its front turned away to the left",
}
VIEW_INSTRUCTIONS = {
    "character": ("Redraw this exact same character (identical design, outfit, colors, proportions and art style), full body, {view}. "
                  "Same scale, neutral standing pose, plain white background."),
    "object": ("Redraw this exact same object (identical design, parts, materials, colors, proportions and art style), {view}. Only the "
               "object, alone: nobody holding it, no person, no hands, nothing added. Whole object visible, same scale, plain white background."),
    "unknown": ("Redraw this exact same subject (identical design, colors, proportions and art style), {view}. Nothing added that the picture "
                "does not show. Whole subject visible, same scale and pose, plain white background."),
}
PEOPLE, THINGS = {"character", "enemy"}, {"weapon", "item", "environment", "ui", "effect"}


def subject_of(ctx: Context) -> str:
    """character, object or unknown: from what the asset was drawn as, then from its category."""
    store, av = ctx.project.store, ctx.input
    for _ in range(12):
        if av is None:
            break
        drawn = (av.extra or {}).get("asset_type") or (av.params or {}).get("asset_type")
        if drawn in ("character", "creature"):
            return "character"
        if drawn in ("object", "icon", "ui", "effect", "weapon", "vehicle", "building"):
            return "object"
        try:
            av = store.get(av.parent) if av.parent else None
        except (FileNotFoundError, ValueError):
            break
    category = store.get_meta(ctx.input.slug).category if ctx.input is not None else None
    return "character" if category in PEOPLE else "object" if category in THINGS else "unknown"


class ViewParams(PipelineParams):
    subject: Literal["auto", "character", "object"] = Field("auto", description=(
        "object = weapon, prop, vehicle: drawn alone, without anyone holding it. auto = from how the asset was made and its category"))
    view: Literal[tuple(VIEWS)] = Field(..., description="direction: " + ", ".join(VIEWS))  # type: ignore[valid-type]
    prompt: str = Field("", description="extra adjustments")
    mirror_from: str | None = Field(None, description="instead of generating, mirrors another view (e.g. left from right)")
    seed: int | None = None


class View(Pipeline):
    id = "2d.view"
    title = "Sprite view/direction"
    description = ("Generates the same character/item seen from another direction (front, back, profile, 3/4), as an "
                   "asset linked to the base sprite — for 4/8-direction animations.")
    resources = {"gpu"}
    requires_input = True
    Params = ViewParams

    def default_slug(self, p: ViewParams) -> str:
        base = (p.input_asset or "sprite").split("@")[0]
        base = Path(base).stem if ("/" in base or "\\" in base) else base
        return f"{base}-{p.view.replace('_', '-')}"

    def run(self, ctx: Context, p: ViewParams) -> list[OutputFile]:
        style = ctx.style()
        base = BaseSprite(ctx, ctx.input, ctx.input_path)
        seed = _seed(p.seed)
        if p.mirror_from:
            av, path = resolve_input(ctx.project, p.mirror_from)
            src = ctx.project.store.files_of(av, "primary")[0] if av else path
            out = _open(src).convert("RGBA").transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            ctx.meta.update(kind=av.kind if av else "image", extra={"base": base.ref, "view": p.view, "mirrored": p.mirror_from})
            dest = ctx.version_dir / ("sprite.png" if av and av.kind == "sprite" else "image.png")
            out.save(dest)
            return [OutputFile(dest, "primary")]
        what = p.subject if p.subject != "auto" else subject_of(ctx)
        ctx.log(f"subject: {what}")
        instr = VIEW_INSTRUCTIONS[what].format(view=(OBJECT_VIEWS if what == "object" else VIEWS)[p.view])
        if p.prompt:
            instr += f" {p.prompt.strip()}"
        _ensure_comfy(ctx)
        name = _upload(ctx, imaging.flatten(base.hi), "base.png")
        g, img_id, mask_id = graphs.qwen_edit(instr, [name], seed, 4, models=_models(style), remove_bg=True)
        out = _run_batch(ctx, g, [img_id, mask_id], (0.05, 0.85), tr("{view} view", view=p.view))
        img = imaging.trim(imaging.apply_mask(out[img_id][0], out[mask_id][0]), 8)
        ctx.meta.update(seed=seed, prompt=p.prompt or None, extra={"base": base.ref, "view": p.view, "instruction": instr})
        d = ctx.version_dir
        if base.is_sprite:
            frames, pixel = _pixelize_frames([img], base, style, base.art_height(), None)
            sprite = imaging.trim(frames[0], 0)
            sprite.save(d / "sprite.png")
            img.save(d / "source.png")
            imaging.preview(sprite, 512).save(d / "preview.png")
            ctx.meta["kind"] = "sprite"
            ctx.meta["extra"]["pixel"] = {**pixel, "art_size": list(sprite.size)}
            return [OutputFile(d / "sprite.png", "primary"), OutputFile(d / "preview.png", "preview"),
                    OutputFile(d / "source.png", "source")]
        img.save(d / "image.png")
        ctx.meta["kind"] = "image"
        return [OutputFile(d / "image.png", "primary")]


ANIM_PIPELINES: list[Pipeline] = [Animate(), AnimFrame(), AnimEdit(), View()]
