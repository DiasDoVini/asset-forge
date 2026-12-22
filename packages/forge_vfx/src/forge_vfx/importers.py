"""VFX importers: GLSL shader (`vec4 effect(vec2 uv)`), shader.json and particles.json.

They write the same as the VFX pipelines (definition + rendered preview), so the viewer, editing and export to
Godot/Unity/XNA work. The shader is compiled on the GPU on import: a compile error rejects the file.
"""
from __future__ import annotations

import json
import re

from pydantic import ValidationError

from forge_core.i18n import tr
from forge_core import ImportContext, Importer, NotApplicable, OutputFile

from . import render
from .particles import ParticleSystem
from .pipelines import write_particles, write_shader
from .shaders import RESERVED, ShaderDef, Uniform

def _read_text(path) -> str:
    """UTF-8 (with or without BOM); files saved on Windows in cp1252 are also accepted."""
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


_UNIFORM_RE = re.compile(
    r"^[ \t]*uniform[ \t]+(?:(?:lowp|mediump|highp)[ \t]+)?(float|vec2|vec3|vec4|bool)[ \t]+(\w+)[ \t]*;[^\n]*\n?", re.M)


def _shader_from_glsl(code: str, name: str) -> ShaderDef:
    if not re.search(r"vec4\s+effect\s*\(\s*vec2\s+\w+\s*\)", code):
        raise NotApplicable()
    uniforms: list[Uniform] = []

    def take(m: re.Match[str]) -> str:
        typ, uname = m.group(1), m.group(2)
        if uname in RESERVED:
            return ""
        if typ in ("vec3", "vec4"):
            uniforms.append(Uniform(name=uname, type="color", default=[1.0, 1.0, 1.0, 1.0], label=uname))
        elif typ == "vec2":
            uniforms.append(Uniform(name=uname, type="vec2", default=[0.5, 0.5], label=uname))
        else:
            uniforms.append(Uniform(name=uname, type=typ, default=[1.0], label=uname))
        return ""

    body = _UNIFORM_RE.sub(take, code).strip() + "\n"
    uses_tex = "sampleTex" in body
    return ShaderDef(name=name, description=tr("imported from {name}", name=name), code=body, uniforms=uniforms, uses_texture=uses_tex,
                     mode="sprite" if uses_tex else "overlay", one_shot="uProgress" in body)


class ShaderImporter(Importer):
    id = "vfx.shader_import"
    title = "GLSL shader (effect) or shader.json"
    description = ("A .glsl/.frag file with `vec4 effect(vec2 uv)` (declared uniforms become controls) or an Asset "
                   "Forge shader.json. Compiles on the GPU and renders the preview.")
    exts = {".glsl", ".frag", ".json"}
    kind = "shader"

    def run(self, ctx: ImportContext) -> list[OutputFile]:
        text = _read_text(ctx.src)
        if ctx.src.suffix.lower() == ".json":
            try:
                data = json.loads(text)
            except ValueError as e:
                raise NotApplicable() from e
            if not isinstance(data, dict) or "code" not in data:
                raise NotApplicable()
            try:
                sd = ShaderDef(**data)
            except ValidationError as e:
                raise ValueError(tr("invalid shader.json: {e}", e=e)) from e
        else:
            sd = _shader_from_glsl(text, ctx.src.stem)
        ok, why = render.available()
        if not ok:
            raise ValueError(tr("cannot compile the shader here: {why}", why=why))
        try:
            return write_shader(ctx, sd, None)
        except Exception as e:
            raise ValueError(tr("the shader did not compile: {e}", e=e)) from e


class ParticlesImporter(Importer):
    id = "vfx.particles_import"
    title = "Particles (particles.json)"
    description = "Asset Forge particle system JSON definition (emitters, gradients, embedded textures)."
    exts = {".json"}
    kind = "particles"

    def run(self, ctx: ImportContext) -> list[OutputFile]:
        try:
            data = json.loads(_read_text(ctx.src))
        except ValueError as e:
            raise NotApplicable() from e
        if not isinstance(data, dict) or "emitters" not in data:
            raise NotApplicable()
        try:
            ps = ParticleSystem(**data)
        except ValidationError as e:
            raise ValueError(tr("invalid particles.json: {e}", e=e)) from e
        return write_particles(ctx, ps)


IMPORTERS = [ShaderImporter(), ParticlesImporter()]
