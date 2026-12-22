"""VFX refiner for advanced generation: the critic sees the effect's frames over a dark background."""
from __future__ import annotations

import numpy as np
from PIL import Image

from forge_core.i18n import tr
from forge_core.refine import Action, ActionSpec, Brief, Preview, PreviewContext, Refiner, preview_from_image

from . import particles, render
from .particles import ParticleSystem
from .shaders import ShaderDef


class EffectRefiner(Refiner):
    id = "vfx.effect"
    title = "Visual effect (shader / particles)"
    description = "Shader or particle system refined until it has the requested look (review by animation frames)."
    default_criteria = [
        "Clearly reads as the requested effect at game size",
        "Suitable colors and intensity (not blown out to white, not dull)",
        "Coherent motion across frames (continuous loop or one-shot with a start, peak and end)",
        "Fits the frame: nothing cut off at the edges",
    ]

    def initial_action(self, brief: Brief) -> Action:
        if brief.params.get("particles"):
            return Action(pipeline="vfx.particles", params={"prompt": brief.prompt}, note=tr("first system from the text"))
        params = {"prompt": brief.prompt}
        if brief.references:
            params["input_asset"] = "$reference"
        return Action(pipeline="vfx.shader", params=params, note=tr("first shader from the text"))

    def actions(self) -> list[ActionSpec]:
        return [
            ActionSpec("vfx.shader", tr("regenerate the shader (another template, colors, or GLSL code you write in `code`)"),
                       tr("library template or code (vec4 effect(vec2 uv)) + uniform_defs")),
            ActionSpec("vfx.shader_edit", tr("adjust the current shader: uniform values, blend, duration, or fixed code"),
                       tr("input_asset=\"$current\"; uniforms={\"uSpeed\":0.5}; code for structural changes")),
            ActionSpec("vfx.particles", tr("regenerate the particle system (preset, colors, scale or full definition)"),
                       tr("definition = complete particles.json for full control")),
            ActionSpec("vfx.particles_edit", tr("adjust particles: scale, speed, amount, colors or JSON"),
                       tr("input_asset=\"$current\"; scale/speed/amount/colors or definition")),
        ]

    def previews(self, ctx: PreviewContext) -> list[Preview]:
        f = ctx.project.store.files_of(ctx.asset, "primary")[0]
        if f.name == "shader.json":
            sd = ShaderDef.model_validate_json(f.read_text(encoding="utf-8"))
            t = ctx.project.store.files_of(ctx.asset, "texture")
            tex = Image.open(t[0]).convert("RGBA") if t else (render.placeholder_sprite() if sd.uses_texture else None)
            frames = render.render_frames(sd, (256, 256), 8, texture=tex)
            blend = sd.blend
            what = tr("shader '{name}' ({one_shot} of {duration}s, blend {blend})", name=sd.name, one_shot='one-shot' if sd.one_shot else 'loop', duration=sd.duration, blend=sd.blend)
        else:
            ps = ParticleSystem.model_validate_json(f.read_text(encoding="utf-8"))
            frames = particles.render(ps, 8, size=(256, 256))
            blend = "alpha"
            what = tr("particles '{name}' ({count} emitters, {loop} of {duration}s)", name=ps.name, count=len(ps.emitters), loop='loop' if ps.loop else 'one-shot', duration=ps.duration)
        sheet = render.contact_sheet(frames, 4, blend)
        return [preview_from_image(sheet, ctx, "frames.png", tr("8 frames over time (left→right, top→bottom): {what}", what=what))]

    def critic_guidance(self) -> str:
        return ("The frames are composited over a dark background as in the game. Additive effects should glow "
                "without turning into a white blob; smoke should have volume and transparency. For one-shots the 1st "
                "frame is the start and the last is the end (it should vanish). Prefer adjusting values (shader_edit "
                "uniforms / particles_edit scale/amount) before regenerating; rewrite the code only if the shape is "
                "wrong.")


REFINERS = [EffectRefiner()]
