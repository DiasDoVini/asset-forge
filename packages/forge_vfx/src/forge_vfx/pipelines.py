"""VFX pipelines: portable shaders, particle systems and effect textures.

Files per version:
  shader    → shader.json (primary), effect.glsl (source), preview.png, sheet.png (report), texture.png (texture, optional)
  particles → particles.json (primary), preview.png, sheet.png (report)
  texture   → texture.png (primary)
"""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any, Literal

import numpy as np
from PIL import Image
from pydantic import Field, ValidationError

from forge_core.i18n import tr
from forge_core import ComfyError, OutputFile, Pipeline, PipelineParams
from forge_core.pipeline import Context
from forge_core.runner import resolve_input

from . import library, particle_presets, particles, render
from .particles import ParticleSystem
from .shaders import ShaderDef

Generator = Literal["auto", "template", "claude"]


# ---------------------------------------------------------------- helpers

def _image_of(ctx: Context, ref: str | None = None) -> Image.Image | None:
    if ref is None:
        files = ctx.input_files("texture") or ctx.input_files("primary")
        files = [f for f in files if f.suffix.lower() in (".png", ".webp", ".jpg", ".jpeg")]
        if not files:
            return None
        return Image.open(files[0]).convert("RGBA")
    av, path = resolve_input(ctx.project, ref)
    if av is not None:
        fs = ctx.project.store.files_of(av, "primary")
        path = fs[0] if fs else None
    return Image.open(path).convert("RGBA") if path else None


def _fit_square(img: Image.Image, size: int = 256) -> Image.Image:
    """Centers the image in a transparent square with a margin (effects like outline need room)."""
    bb = img.getbbox() or (0, 0, img.width, img.height)
    img = img.crop(bb)
    s = int(max(img.size) * 1.25)
    sq = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    sq.alpha_composite(img, ((s - img.width) // 2, (s - img.height) // 2))
    return sq.resize((size, size), Image.Resampling.LANCZOS)


def _use_claude(gen: Generator, has_prompt: bool) -> bool:
    if gen == "template" or not has_prompt:
        return False
    from forge_core.critic import api_available

    ok, why = api_available()
    if gen == "claude" and not ok:
        raise ValueError(tr("generator=claude unavailable: {why}", why=why))
    return ok


def write_shader(ctx: Context, sd: ShaderDef, texture: Image.Image | None, *, frames: int = 16,
                 size: int = 256) -> list[OutputFile]:
    d = ctx.version_dir
    tex = texture if sd.uses_texture else None
    if sd.uses_texture and tex is None:
        tex = render.placeholder_sprite(size)
    imgs = render.render_frames(sd, (size, size), frames, texture=tex)
    (d / "shader.json").write_text(sd.model_dump_json(indent=2), encoding="utf-8")
    (d / "effect.glsl").write_text(sd.code, encoding="utf-8")
    hero = imgs[len(imgs) // 2] if sd.one_shot else imgs[0]
    (render.on_background(hero, sd.blend) if sd.blend == "add" else hero).save(d / "preview.png")
    render.contact_sheet(imgs[:: max(1, len(imgs) // 8)][:8], 4, sd.blend).save(d / "sheet.png")
    files = [OutputFile(d / "shader.json", "primary", "application/json"), OutputFile(d / "effect.glsl", "source", "text/x-glsl"),
             OutputFile(d / "preview.png", "preview"), OutputFile(d / "sheet.png", "report")]
    if tex is not None:
        tex.save(d / "texture.png")
        files.append(OutputFile(d / "texture.png", "texture"))
    ctx.meta["kind"] = "shader"
    ctx.meta.setdefault("extra", {}).update({"shader": {"name": sd.name, "blend": sd.blend, "mode": sd.mode,
                                                         "one_shot": sd.one_shot, "duration": sd.duration,
                                                         "uses_texture": sd.uses_texture, "template": sd.template,
                                                         "uniforms": [u.name for u in sd.uniforms]}})
    return files


def _shader_with_retries(ctx: Context, prompt: str, *, base: ShaderDef | None, sprite: bool) -> ShaderDef:
    from . import llm

    err = None
    for attempt in range(3):
        ctx.progress(0.1 + attempt * 0.2, tr("Claude writing the shader") if not err else tr("fixing compile error"))
        data = llm.generate_shader(prompt, base=base.model_dump() if base else None, error=err, sprite=sprite)
        try:
            sd = ShaderDef(**data, template=base.template if base else None)
            render.compile_check(sd)
            return sd
        except (ValidationError, render.ShaderCompileError) as e:
            err = str(e)
            ctx.log(tr("attempt {attempt} failed: {err}", attempt=attempt + 1, err=err[:300]))
    raise ValueError(tr("the generated shader did not compile after 3 attempts: {err}", err=err))


# ---------------------------------------------------------------- Shader

class ShaderParams(PipelineParams):
    prompt: str = Field("", description="the effect: \"blue magic portal swirling\", \"sprite dissolving into embers\"")
    template: Literal["auto", *library.TEMPLATES.keys()] = Field(  # type: ignore[valid-type]
        "auto", description="library starting point (auto = chosen from the prompt)")
    generator: Generator = Field("auto", description="auto: Claude if there is an API key, otherwise template; template: library only")
    code: str | None = Field(None, description="ready-made GLSL code (vec4 effect(vec2 uv)); agents can write it directly")
    uniforms: dict[str, Any] = Field(default_factory=dict, description="values, e.g.: {\"uColor\": [1,0.2,0.1,1], \"uSpeed\": 2}")
    uniform_defs: list[dict[str, Any]] | None = Field(None, description="with `code`: declarations [{name,type,default,min,max,label}]")
    blend: Literal["auto", "alpha", "add"] = "auto"
    one_shot: bool | None = None
    duration: float | None = Field(None, gt=0, le=60)
    colors: list[str] = Field(default_factory=list, description="hex colors for the template's color slots")
    frames: int = Field(16, ge=4, le=64, description="preview frames")


def _hex_rgb(h: str) -> list[float]:
    r, g, b, _ = particles.parse_color(h)
    return [r, g, b]


class TextToShader(Pipeline):
    id = "vfx.shader"
    title = "Text → Shader"
    description = ("2D effect shader (fire, portal, shield, lightning, dissolve, outline...) with a rendered preview "
                   "and export to Godot, Unity, XNA/tModLoader, GLSL and Shadertoy. Optional input: a sprite for "
                   "effects applied over it.")
    resources = {"gpu"}
    kind = "shader"
    accepts_input = True
    Params = ShaderParams

    def default_slug(self, params: ShaderParams) -> str:
        if params.prompt:
            return super().default_slug(params)
        return params.template if params.template != "auto" else "shader"

    def run(self, ctx: Context, p: ShaderParams) -> list[OutputFile]:
        ok, why = render.available()
        if not ok:
            raise ComfyError(why)
        tex = _image_of(ctx)
        tex = _fit_square(tex) if tex is not None else None
        colors = [_hex_rgb(c) for c in p.colors] or None
        if p.code:
            sd = ShaderDef(name=(p.prompt or "custom")[:40], description=p.prompt, code=p.code,
                           uniforms=p.uniform_defs or [], uses_texture="sampleTex" in p.code,
                           mode="sprite" if "sampleTex" in p.code else "overlay")
            gen = "code"
        elif _use_claude(p.generator, bool(p.prompt)):
            base = library.from_template(p.template) if p.template != "auto" else None
            sd = _shader_with_retries(ctx, p.prompt, base=base, sprite=tex is not None)
            gen = "claude"
        else:
            # with an input sprite, choose among the effects applied over a sprite
            name = p.template if p.template != "auto" else library.pick_template(p.prompt, sprite=tex is not None)
            sd = library.from_template(name, p.prompt, colors)
            gen = "template"
            ctx.log(f"template: {name}")
        upd: dict[str, Any] = {}
        if p.blend != "auto":
            upd["blend"] = p.blend
        if p.one_shot is not None:
            upd["one_shot"] = p.one_shot
        if p.duration:
            upd["duration"] = p.duration
        if p.prompt and not sd.description:
            upd["description"] = p.prompt
        sd = sd.model_copy(update=upd).with_values(p.uniforms)
        ctx.progress(0.75, tr("rendering preview"))
        ctx.meta.update(prompt=p.prompt or None)
        files = write_shader(ctx, sd, tex, frames=p.frames)
        ctx.meta["extra"]["generator"] = gen
        return files


class ShaderEditParams(PipelineParams):
    instruction: str = Field("", description="what to change (uses Claude): 'make it slower and more purple'")
    code: str | None = Field(None, description="new complete GLSL code (replaces)")
    uniforms: dict[str, Any] = Field(default_factory=dict, description="new uniform values")
    uniform_defs: list[dict[str, Any]] | None = Field(None, description="redefines the uniform list (with code)")
    blend: Literal["keep", "alpha", "add"] = "keep"
    one_shot: bool | None = None
    duration: float | None = Field(None, gt=0, le=60)
    texture: str | None = Field(None, description="replaces the preview sprite (asset or file)")
    frames: int = Field(16, ge=4, le=64)


class ShaderEdit(Pipeline):
    id = "vfx.shader_edit"
    title = "Edit shader"
    description = "Edits a shader: code, values, blend, duration or a natural-language instruction (Claude). New version."
    resources = {"gpu"}
    requires_input = True
    same_asset = True
    Params = ShaderEditParams

    def run(self, ctx: Context, p: ShaderEditParams) -> list[OutputFile]:
        src = ctx.input_files("primary")
        if not src or src[0].name != "shader.json":
            raise ValueError(tr("the input is not a shader asset"))
        sd = ShaderDef.model_validate_json(src[0].read_text(encoding="utf-8"))
        tex = _image_of(ctx, p.texture) if p.texture else None
        if tex is not None:
            tex = _fit_square(tex)
        elif sd.uses_texture:
            t = ctx.input_files("texture")
            tex = Image.open(t[0]).convert("RGBA") if t else None
        if p.instruction:
            sd = _shader_with_retries(ctx, p.instruction, base=sd, sprite=sd.uses_texture or tex is not None)
        upd: dict[str, Any] = {}
        if p.code:
            upd["code"] = p.code
            upd["uses_texture"] = "sampleTex" in p.code
        if p.uniform_defs is not None:
            upd["uniforms"] = p.uniform_defs
        if p.blend != "keep":
            upd["blend"] = p.blend
        if p.one_shot is not None:
            upd["one_shot"] = p.one_shot
        if p.duration:
            upd["duration"] = p.duration
        if upd:
            sd = ShaderDef(**{**sd.model_dump(), **upd})
        sd = sd.with_values(p.uniforms)
        if not (p.instruction or upd or p.uniforms or p.texture):
            raise ValueError(tr("no change requested"))
        render.compile_check(sd)
        ctx.meta.update(prompt=p.instruction or (ctx.input.prompt if ctx.input else None))
        return write_shader(ctx, sd, tex, frames=p.frames)


# ---------------------------------------------------------------- Particles

def particle_textures(ctx: Context, ps: ParticleSystem) -> dict[str, np.ndarray]:
    out = {}
    for em in ps.emitters:
        if em.texture.startswith("asset:") and em.texture not in out:
            img = _image_of(ctx, em.texture[6:])
            if img is None:
                raise ValueError(tr("texture not found: {texture}", texture=em.texture))
            out[em.texture] = np.asarray(img.resize((64, 64), Image.Resampling.LANCZOS), np.float32) / 255
    return out


def write_particles(ctx: Context, ps: ParticleSystem, *, frames: int = 16, size: int = 256) -> list[OutputFile]:
    d = ctx.version_dir
    texs = particle_textures(ctx, ps)
    imgs = particles.render(ps, frames, size=(size, size), textures=texs)
    (d / "particles.json").write_text(ps.model_dump_json(indent=2), encoding="utf-8")
    hero = imgs[min(len(imgs) - 1, max(1, len(imgs) // 4))] if not ps.loop else imgs[len(imgs) // 2]
    render.on_background(hero, "alpha").save(d / "preview.png")
    render.contact_sheet(imgs[:: max(1, len(imgs) // 8)][:8], 4, "alpha").save(d / "sheet.png")
    ctx.meta["kind"] = "particles"
    ctx.meta.setdefault("extra", {}).update({"particles": {"name": ps.name, "emitters": [e.name for e in ps.emitters],
                                                           "loop": ps.loop, "duration": ps.duration, "preset": ps.preset}})
    return [OutputFile(d / "particles.json", "primary", "application/json"), OutputFile(d / "preview.png", "preview"),
            OutputFile(d / "sheet.png", "report")]


def _particles_from_llm(ctx: Context, prompt: str, base: ParticleSystem | None) -> ParticleSystem:
    from . import llm

    err = None
    schema = ParticleSystem.model_json_schema()
    for attempt in range(3):
        ctx.progress(0.1 + attempt * 0.2, tr("Claude designing the system") if not err else tr("fixing the JSON"))
        data = llm.generate_particles(prompt, schema, base=base.model_dump() if base else None, error=err)
        try:
            return ParticleSystem(**data)
        except ValidationError as e:
            err = str(e)
            ctx.log(tr("attempt {attempt} invalid: {err}", attempt=attempt + 1, err=err[:300]))
    raise ValueError(tr("the generated system is invalid after 3 attempts: {err}", err=err))


class ParticlesParams(PipelineParams):
    prompt: str = Field("", description="the effect: \"campfire with embers\", \"green poison bubbles\", \"coin burst\"")
    preset: Literal["auto", *particle_presets.PRESETS.keys()] = "auto"  # type: ignore[valid-type]
    generator: Generator = "auto"
    definition: dict[str, Any] | None = Field(None, description="complete particles.json (agents can send it ready-made)")
    colors: list[str] = Field(default_factory=list, description="hex colors applied to the additive emitters")
    scale: float = Field(1.0, ge=0.2, le=4.0, description="overall size")
    speed: float = Field(1.0, ge=0.2, le=4.0)
    amount: float = Field(1.0, ge=0.1, le=5.0, description="multiplies the number of particles")
    loop: bool | None = None
    duration: float | None = Field(None, gt=0, le=60)
    frames: int = Field(16, ge=4, le=64)


class TextToParticles(Pipeline):
    id = "vfx.particles"
    title = "Text → particles"
    description = ("2D particle system (fire, smoke, sparks, explosion, magic, rain, snow, coins...) with preview, "
                   "flipbook and export to Godot (CPUParticles2D) and Unity (ParticleSystem).")
    resources = {"cpu"}
    kind = "particles"
    Params = ParticlesParams

    def default_slug(self, params: ParticlesParams) -> str:
        if params.prompt:
            return super().default_slug(params)
        return params.preset if params.preset != "auto" else "particles"

    def run(self, ctx: Context, p: ParticlesParams) -> list[OutputFile]:
        colors = [_hex_rgb(c) for c in p.colors] or None
        if p.definition:
            ps = ParticleSystem(**p.definition)
            gen = "definition"
        elif _use_claude(p.generator, bool(p.prompt)):
            base = particle_presets.from_preset(p.preset) if p.preset != "auto" else None
            ps = _particles_from_llm(ctx, p.prompt, base)
            gen = "claude"
        else:
            name = p.preset if p.preset != "auto" else particle_presets.pick_preset(p.prompt)
            ps = particle_presets.from_preset(name, p.prompt, colors=colors, scale=p.scale, speed=p.speed, amount=p.amount)
            gen = "preset"
            ctx.log(f"preset: {name}")
        upd: dict[str, Any] = {}
        if p.loop is not None:
            upd["loop"] = p.loop
        if p.duration:
            upd["duration"] = p.duration
        if p.prompt:
            upd["description"] = p.prompt
        ps = ps.model_copy(update=upd)
        ctx.progress(0.6, tr("simulating"))
        ctx.meta.update(prompt=p.prompt or None)
        files = write_particles(ctx, ps, frames=p.frames)
        ctx.meta["extra"]["generator"] = gen
        return files


class ParticlesEditParams(PipelineParams):
    instruction: str = Field("", description="what to change (uses Claude): 'more sparks, slower smoke'")
    definition: dict[str, Any] | None = Field(None, description="complete particles.json (replaces)")
    colors: list[str] = Field(default_factory=list)
    scale: float = Field(1.0, ge=0.2, le=4.0)
    speed: float = Field(1.0, ge=0.2, le=4.0)
    amount: float = Field(1.0, ge=0.1, le=5.0)
    loop: bool | None = None
    duration: float | None = Field(None, gt=0, le=60)
    frames: int = Field(16, ge=4, le=64)


def _scale_system(ps: ParticleSystem, scale: float, speed: float, amount: float, colors: list[list[float]] | None) -> ParticleSystem:
    d = ps.model_dump()
    for i, em in enumerate(d["emitters"]):
        em["size"] = [x * scale for x in em["size"]]
        em["speed"] = [x * scale * speed for x in em["speed"]]
        em["position"] = [x * scale for x in em["position"]]
        em["gravity"] = [x * scale for x in em["gravity"]]
        for k in ("radius", "width", "height"):
            em[k] *= scale
        em["rate"] *= amount
        for b in em["bursts"]:
            b["count"] = max(1, round(b["count"] * amount))
        if colors and em["blend"] == "add":
            em["color"] = particles.tint_gradient(em["color"], colors[i % len(colors)])
    return ParticleSystem(**d)


class ParticlesEdit(Pipeline):
    id = "vfx.particles_edit"
    title = "Edit particles"
    description = "Edits a particle system: JSON, scale, speed, amount, colors or an instruction (Claude). New version."
    resources = {"cpu"}
    requires_input = True
    same_asset = True
    Params = ParticlesEditParams

    def run(self, ctx: Context, p: ParticlesEditParams) -> list[OutputFile]:
        src = ctx.input_files("primary")
        if not src or src[0].name != "particles.json":
            raise ValueError(tr("the input is not a particles asset"))
        ps = ParticleSystem.model_validate_json(src[0].read_text(encoding="utf-8"))
        if p.definition:
            ps = ParticleSystem(**p.definition)
        if p.instruction:
            ps = _particles_from_llm(ctx, p.instruction, ps)
        colors = [_hex_rgb(c) for c in p.colors] or None
        if p.scale != 1 or p.speed != 1 or p.amount != 1 or colors:
            ps = _scale_system(ps, p.scale, p.speed, p.amount, colors)
        upd: dict[str, Any] = {}
        if p.loop is not None:
            upd["loop"] = p.loop
        if p.duration:
            upd["duration"] = p.duration
        ps = ps.model_copy(update=upd)
        ctx.meta.update(prompt=p.instruction or (ctx.input.prompt if ctx.input else None))
        return write_particles(ctx, ps, frames=p.frames)


# ---------------------------------------------------------------- Effect texture (Z-Image)

class TextureParams(PipelineParams):
    prompt: str = Field(..., description='"wispy smoke puff", "bright magic spark", "fire flame tongue", "slash arc"')
    alpha_from: Literal["luminance", "background_removal"] = Field(
        "luminance", description="luminance: black background becomes transparent (additive effects); background_removal: solid objects")
    size: int = Field(256, ge=32, le=1024, description="side of the final PNG")
    soft_edges: bool = Field(True, description="fades the square's edges (avoids cuts on particles)")
    seed: int | None = None


class EffectTexture(Pipeline):
    id = "vfx.texture"
    title = "Effect texture"
    description = ("Generates a texture for particles/flipbooks (smoke, spark, flame, glow, slash) with Z-Image on a "
                   "black background and alpha from luminance. Use it in particles with texture='asset:<slug>'.")
    resources = {"gpu"}
    kind = "texture"
    Params = TextureParams

    def run(self, ctx: Context, p: TextureParams) -> list[OutputFile]:
        from forge_2d import graphs as g2
        from forge_2d.pipelines import _models, _run

        style = ctx.style("2d")
        seed = p.seed if p.seed is not None and p.seed >= 0 else random.randint(0, 2**31 - 1)
        from forge_core.comfy_select import use_instance

        use_instance(ctx, what=tr("the VFX texture"))
        if p.alpha_from == "luminance":
            full = (f"{p.prompt}, single isolated game VFX element, centered, glowing, on pure black background, "
                    "high contrast, no text, no frame, fully contained in the image")
        else:
            full = f"{p.prompt}, single isolated game VFX element, centered, plain background, no text"
        g, img_id, mask_id = g2.text2img_zimage(full, 1024, 1024, seed, 8, models=_models(style),
                                                remove_bg=p.alpha_from == "background_removal")
        out = _run(ctx, g, [img_id, mask_id], label=tr("generating texture"))
        img = out[img_id].convert("RGB")
        a = np.asarray(img, np.float32) / 255
        if p.alpha_from == "luminance":
            alpha = np.clip((a.max(axis=2) - 0.04) / 0.96, 0, 1)
            rgb = np.where(alpha[..., None] > 1e-3, a / np.maximum(a.max(axis=2, keepdims=True), 1e-3), 0)
        else:
            alpha = np.asarray(out[mask_id].convert("L"), np.float32) / 255
            rgb = a
        if p.soft_edges:
            h, w = alpha.shape
            y, x = np.mgrid[0:h, 0:w]
            r = np.sqrt(((x - w / 2) / (w / 2)) ** 2 + ((y - h / 2) / (h / 2)) ** 2)
            alpha *= np.clip((1.0 - r) / 0.15, 0, 1)
        res = Image.fromarray((np.dstack([np.clip(rgb, 0, 1), alpha]) * 255).astype(np.uint8), "RGBA")
        res = res.resize((p.size, p.size), Image.Resampling.LANCZOS)
        path = ctx.version_dir / "texture.png"
        res.save(path)
        ctx.meta.update(seed=seed, prompt=p.prompt, extra={"full_prompt": full, "alpha_from": p.alpha_from})
        return [OutputFile(path, "primary")]


PIPELINES: list[Pipeline] = [TextToShader(), ShaderEdit(), TextToParticles(), ParticlesEdit(), EffectTexture()]
