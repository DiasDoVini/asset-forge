"""Pipelines of the Map modality (CPU and deterministic, except map.textures which uses the image models).

- map.generate  new map from a layout template and a theme, optionally filled from a prompt
- map.build     saves an edited map document (the web editor and agents) and bakes it again
- map.fill      adds scatter rules from a prompt ("dense dead forest in the jungle, lamps along the lanes, night")
- map.link      points objects/scatter of some kinds at assets (any project: other-project:slug)
- map.shape     changes the outline (circle, triangle, a drawing...), the body under the ground or the size of a map
- map.textures  generates the materials' textures with AI in the project style (seamless), stored in the map

Each version writes:
    map.json          primary  — the editable document (asset-forge-map/1)
    topdown.png       preview  — top-down render with objects
    base.png          part     — render without objects (background of the web editor)
    heightmap.png     texture  — 16-bit heights (0 = lowest, 65535 = highest)
    terrain.glb       part     — terrain mesh with the baked albedo
    volumes.glb       part     — floating islands, bridges, tunnels and the body of the map (only when it has any)
    scatter.json      part     — the scatter instances
    nav.png           part     — navigation overlay (walkable / blocked / water, semi-transparent, see nav.py)
    splat_<i>.png     texture  — material weights, 4 materials per RGBA image (see surface.py)
    materials/*.png   texture  — per-material seamless albedo (<id>.png) and normal map (<id>_n.png), HD
    textures/*.png    texture  — material textures (AI or picked), when there are any
    report.json/.md   report   — validators (generic + genre rules)
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Literal

import numpy as np
from PIL import Image
from pydantic import Field

from forge_core import OutputFile, Pipeline, PipelineParams
from forge_core.i18n import tr
from forge_core.pipeline import Context

from . import doc as docmod
from . import nav, outline
from .assets import AssetResolver
from .build import build
from .materials import average_color, hex_rgb, rgb_hex
from .noise import fbm
from .render import RenderOptions, render
from .shape_params import ShapeParams, body_from, outline_of, size_for
from .kit import KITS, apply as apply_kit
from .templates import TEMPLATES, TemplateParams, generate
from .themes import THEMES
from .validate import validate

TemplateId = Literal["blank", "island", "highlands", "river_valley", "town", "arena", "moba", "moba_vr", "battle_royale",
                     "shooter", "capture", "racing", "tower_defense", "dungeon", "open_world", "vr_arena", "vr_waves", "vr_climb",
                     "vr_hub"]
ThemeId = Literal["gothic_victorian", "verdant_fantasy", "arid_desert", "frozen_north"]


def _resolver(ctx: Context) -> AssetResolver:
    return AssetResolver(ctx.project, ctx.version_dir)


def _input_doc(ctx: Context) -> docmod.MapDoc:
    files = [f for f in ctx.input_files() if f.name == "map.json"] or ctx.input_files("primary")
    if not files:
        raise ValueError(tr("input asset has no map.json"))
    return docmod.parse(files[0].read_text(encoding="utf-8"))


def _carry_textures(ctx: Context) -> None:
    """Copies textures/ of the input version (AI or picked material textures) into the new version."""
    if ctx.input is None:
        return
    src = ctx.project.store.version_dir(ctx.input.slug, ctx.input.version) / "textures"
    if src.is_dir():
        shutil.copytree(src, ctx.version_dir / "textures", dirs_exist_ok=True)


def _water_height(b) -> float | None:
    from .engines.common import sea_level

    h = sea_level(b)
    return None if h is None else round(h, 3)


def write_outputs(ctx: Context, d: docmod.MapDoc, render_size: int = 2048, labels: bool = False) -> list[OutputFile]:
    """Bakes the document and writes every file of a map version; fills ctx.meta."""
    from .engines.common import height16, png16
    from .mesh import write_glb, write_volumes_glb

    out = ctx.version_dir
    ctx.progress(0.1, tr("terrain and materials"))
    b = build(d, _resolver(ctx))
    ctx.check_cancelled()
    ctx.progress(0.45, tr("rendering the top-down view"))
    top = render(b, RenderOptions(size=render_size, labels=labels))
    base = render(b, RenderOptions(size=min(render_size, 1536), objects=False))
    ctx.check_cancelled()
    ctx.progress(0.75, tr("terrain mesh"))
    (out / "map.json").write_text(d.to_json(), encoding="utf-8")
    top.save(out / "topdown.png")
    walk = nav.walkable(b)
    nav.nav_image(b, top.size).save(out / "nav.png")
    base.save(out / "base.png")
    rows, cols = b.grid.shape
    h16, top_m = height16(b, rows, cols)
    png16(h16).save(out / "heightmap.png")
    write_glb(b, out / "terrain.glb")
    vols = write_volumes_glb(b, out / "volumes.glb")
    ctx.progress(0.82, tr("material textures"))
    from . import surface
    srf = surface.write(d, b.weights, out, b.resolver.file)
    (out / "scatter.json").write_text(json.dumps([i.to_dict() for i in b.instances]), encoding="utf-8")
    ctx.progress(0.9, tr("validating"))
    rep = validate(b)
    (out / "report.json").write_text(json.dumps(rep.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "report.md").write_text(rep.to_markdown(), encoding="utf-8")
    files = [OutputFile(out / "map.json", "primary", "application/json"),
             OutputFile(out / "topdown.png", "preview", "image/png"),
             OutputFile(out / "base.png", "part", "image/png"),
             OutputFile(out / "heightmap.png", "texture", "image/png"),
             OutputFile(out / "terrain.glb", "part", "model/gltf-binary"),
             *([OutputFile(vols, "part", "model/gltf-binary")] if vols else []),
             OutputFile(out / "scatter.json", "part", "application/json"),
             OutputFile(out / "nav.png", "part", "image/png"),
             OutputFile(out / "report.json", "report", "application/json"),
             OutputFile(out / "report.md", "report", "text/markdown")]
    files += [OutputFile(out / n, "texture", "image/png") for n in srf["splat"]]
    for m in srf["materials"]:
        files += [OutputFile(out / m["albedo"], "texture", "image/png"), OutputFile(out / m["normal"], "texture", "image/png")]
    tex = out / "textures"
    if tex.is_dir():
        files += [OutputFile(p, "texture", "image/png") for p in sorted(tex.glob("*.png"))]
    ctx.meta["kind"] = "map"
    ex = ctx.meta.setdefault("extra", {})
    ex["map"] = {"size": list(d.size), "template": d.template, "theme": d.theme_preset, "objects": len(d.objects),
                 "islands": len(d.islands), "bridges": len(d.bridges), "tunnels": len(d.tunnels),
                 "zones": len(d.zones), "scatter": len(b.instances), "materials": len(d.materials), "max_height_m": round(top_m, 2),
                 "base_size": list(base.size), "water_height_m": _water_height(b), "nav": nav.stats(b, walk),
                 "surface": srf}
    if outline.shaped(d):
        ex["map"]["shape"] = outline.stats(d)
    ex["validation"] = rep.summary()
    ctx.log(tr("map: {objects} objects, {scatter} scattered, report {status}", objects=len(d.objects),
               scatter=len(b.instances), status=tr("OK") if rep.ok else tr("with errors")))
    return files


def tint_to_palette(d: docmod.MapDoc, palette: list[str], amount: float = 0.45) -> None:
    """Moves each material color toward the nearest color of the project palette (style / Creator Soul)."""
    pal = [hex_rgb(c) for c in palette if c]
    if not pal:
        return
    from .materials import preset

    for m in d.materials:
        for attr, fallback in (("color", preset(m.preset).color), ("color2", preset(m.preset).color2)):
            c = hex_rgb(getattr(m, attr) or fallback)
            near = min(pal, key=lambda p: float(np.sum((p - c) ** 2)))
            setattr(m, attr, rgb_hex(c * (1 - amount) + near * amount))


# ---------------------------------------------------------------- map.generate

class GenerateParams(ShapeParams, PipelineParams):
    template: TemplateId = Field("moba", description="layout: blank, island, highlands, river_valley, town, arena, moba, moba_vr, "
                                         "battle_royale, shooter, capture, racing, tower_defense, dungeon, open_world, "
                                         "vr_arena, vr_waves, vr_climb, vr_hub (see map_catalog for what each one is)")
    theme: ThemeId = Field("verdant_fantasy", description="look: materials, lighting, scatter, names and asset prompts")
    size: float | None = Field(None, ge=16, le=4096, description="side in meters, or the longest side of a map that is not "
                                                                 "square (empty = the template's)")
    seed: int = 1
    lanes: int | None = Field(None, ge=1, le=3, description="moba, moba_vr: number of lanes (empty = the template's)")
    options: dict[str, str] = Field(default_factory=dict, description="choices of the template: moba_vr center "
                                    "(island, crater, plateau, temple); battle_royale land (island, inland) and pois "
                                    "(6, 9, 12); both islands and tunnels (yes, no); map_catalog lists those of "
                                    "every template")
    density: float = Field(1.0, ge=0, le=4, description="multiplies every scatter density")
    resolution: int | None = Field(None, ge=65, le=2049, description="height samples per side (empty = by size)")
    prompt: str = Field("", description="fill from a prompt after building the layout (see map.fill)")
    use_llm: bool = Field(False, description="rewrite the prompt with the local LLM before parsing it")
    kit: str = Field("", description="give every object and plant a ready 3D model: starter (made by the tool), or an "
                                     "installed pack (map_catalog lists the kits); empty = placeholder shapes")
    use_palette: bool = Field(True, description="tint the materials toward the project's palette (style or Soul)")
    name: str = Field("", description="map name (used in exports)")
    render_size: int = Field(2048, ge=256, le=4096)


class GenerateMap(Pipeline):
    id = "map.generate"
    title = "Generate map"
    description = ("Builds a complete, editable game map from a layout template (MOBA, battle royale, shooter, racing, tower defense, dungeon, open world, VR games, island, highlands, river "
                   "valley, town, arena) and a theme: terrain, materials, paths, regions, objects and rule-based "
                   "scatter, with a top-down render and validators. Runs on CPU.")
    resources = {"cpu"}
    kind = "map"
    Params = GenerateParams

    def default_slug(self, params: GenerateParams) -> str:
        return params.name or f"{params.theme.split('_')[0]} {params.template}"

    def run(self, ctx: Context, p: GenerateParams) -> list[OutputFile]:
        t = TEMPLATES[p.template]
        shape, ratio = outline_of(p, _resolver(ctx), ctx.project.root.parent)
        width, length = size_for(p.size or t.default_size, p.length, ratio)
        d = generate(p.template, TemplateParams(size=width, length=length, seed=p.seed, theme=p.theme, lanes=p.lanes,
                                                 resolution=p.resolution, density=p.density, options=p.options,
                                                 outline=shape, body=body_from(p)))
        d.name = docmod_name(p.name or ctx.slug)
        style = ctx.style("map")
        if style.get("prompt"):
            d.meta["style_prompt"] = style["prompt"][:400]
        if p.use_palette and style.get("palette"):
            tint_to_palette(d, style["palette"])
        if p.prompt.strip():
            from .fill import apply, plan

            fp = plan(p.prompt, d, p.use_llm)
            d = apply(d, fp)
            for note in fp.notes:
                ctx.log(note)
        if p.kit:
            d, _ = apply_kit(d, p.kit, ctx.project.root.parent)
        ctx.meta.update(seed=p.seed, prompt=p.prompt or None)
        return write_outputs(ctx, d, p.render_size)


def docmod_name(text: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in text).strip("_")[:48] or "map"


# ---------------------------------------------------------------- map.build

class BuildParams(PipelineParams):
    input_asset: str | None = Field(None, description="map to update (empty with doc = new map)")
    doc: dict[str, Any] | None = Field(None, description="the full map document (asset-forge-map/1); empty = rebuild "
                                                         "the input as it is")
    render_size: int = Field(2048, ge=256, le=4096)
    labels: bool = Field(False, description="write object names on the top-down render")


class BuildMap(Pipeline):
    id = "map.build"
    title = "Save map"
    description = "Saves an edited map document as a new version and bakes terrain, render, mesh and report."
    resources = {"cpu"}
    kind = "map"
    accepts_input = True
    same_asset = True
    Params = BuildParams

    def default_slug(self, params: BuildParams) -> str:
        return str((params.doc or {}).get("name") or "map")

    def run(self, ctx: Context, p: BuildParams) -> list[OutputFile]:
        if p.doc is not None:
            d = docmod.parse(p.doc)
        elif ctx.input is not None:
            d = _input_doc(ctx)
        else:
            raise ValueError(tr("provide doc (map document) or input_asset"))
        _carry_textures(ctx)
        return write_outputs(ctx, d, p.render_size, p.labels)


# ---------------------------------------------------------------- map.fill

class FillParams(PipelineParams):
    input_asset: str = Field(..., description="map to fill")
    prompt: str = Field(..., description="what to add and where, e.g. 'dense dead forest in the jungle, gas lamps "
                                         "along the lanes, graves near the river, night'")
    use_llm: bool = Field(False, description="rewrite the prompt with the local LLM before parsing it")
    replace: bool = Field(False, description="remove the existing scatter rules first")


class FillMap(Pipeline):
    id = "map.fill"
    title = "Fill map from prompt"
    description = ("Adds scatter rules (forests, rocks, graves, lamps along paths, fences, ruins...) and lighting "
                   "from a prompt, in the map's theme. Understands places (jungle, base, river, lanes, roads, "
                   "edges) and density words.")
    resources = {"cpu"}
    kind = "map"
    requires_input = True
    same_asset = True
    Params = FillParams

    def run(self, ctx: Context, p: FillParams) -> list[OutputFile]:
        from .fill import apply, plan

        d = _input_doc(ctx)
        fp = plan(p.prompt, d, p.use_llm)
        if not fp.rules and not fp.look:
            raise ValueError(tr("nothing in the prompt matches a fill preset (try: forest, rocks, graves, lamps, "
                                "fences, bushes, ruins, statues, fires, night, fog)"))
        for note in fp.notes:
            ctx.log(note)
        _carry_textures(ctx)
        ctx.meta["prompt"] = p.prompt
        return write_outputs(ctx, apply(d, fp, p.replace))


# ---------------------------------------------------------------- map.link

class LinkParams(PipelineParams):
    input_asset: str = Field(..., description="map to update")
    assets: dict[str, str] = Field(..., description="kind -> asset ref (slug, slug@v003 or other-project:slug), "
                                                    "e.g. {\"tower\": \"spire-tower\"}")
    overwrite: bool = Field(False, description="also replace assets already set")


class LinkAssets(Pipeline):
    id = "map.link"
    title = "Use assets in map"
    description = "Points every object and scatter item of the given kinds at an asset, from this or another project."
    resources = {"cpu"}
    kind = "map"
    requires_input = True
    same_asset = True
    Params = LinkParams

    def run(self, ctx: Context, p: LinkParams) -> list[OutputFile]:
        from .asset_plan import link

        d, n = link(_input_doc(ctx), p.assets, p.overwrite)
        ctx.log(tr("{n} objects and scatter items now use an asset", n=n))
        _carry_textures(ctx)
        return write_outputs(ctx, d)


class KitParams(PipelineParams):
    input_asset: str = Field(..., description="map to update")
    kit: str = Field("starter", description="model kit: " + ", ".join(KITS))
    overwrite: bool = Field(False, description="also replace assets already set")


class UseKit(Pipeline):
    id = "map.kit"
    title = "Use a model kit in map"
    description = ("Gives every object and scatter item a ready 3D model from a kit: the starter kit made by Asset Forge "
                   "or an installed free pack (CC0). Good as a base until the map has its own art.")
    resources = {"cpu"}
    kind = "map"
    requires_input = True
    same_asset = True
    Params = KitParams

    def run(self, ctx: Context, p: KitParams) -> list[OutputFile]:
        d, n = apply_kit(_input_doc(ctx), p.kit, ctx.project.root.parent, p.overwrite)
        ctx.log(tr("{n} objects and scatter items now use an asset", n=n))
        _carry_textures(ctx)
        return write_outputs(ctx, d)


# ---------------------------------------------------------------- map.shape

class ShapeMapParams(ShapeParams, PipelineParams):
    input_asset: str = Field(..., description="map to change")
    size: float | None = Field(None, ge=4, le=16384, description="new longest side (or width, with `length`) in meters; empty = "
                                                                 "as it is")
    keep: Literal["place", "stretch"] = Field("place", description="on a new size, place: everything stays where it is, around "
                                                                   "the middle; stretch: everything grows with the map")
    outside: Literal["keep", "remove"] = Field("keep", description="what falls outside the new shape: keep it (the report names "
                                                                   "it) or remove it and shorten the roads")


class ShapeMap(Pipeline):
    id = "map.shape"
    title = "Change the shape of a map"
    description = ("Gives a map another outline (circle, triangle, hexagon, ring, a list of points, the silhouette of a picture, "
                   "a country), a body under the ground (plate, block = cube or cylinder, floating island) or another size. "
                   "Saves a new version and says what fell outside.")
    resources = {"cpu"}
    kind = "map"
    requires_input = True
    same_asset = True
    Params = ShapeMapParams

    def run(self, ctx: Context, p: ShapeMapParams) -> list[OutputFile]:
        from .fit import drop_outside, reshape

        d = _input_doc(ctx)
        shape, ratio = outline_of(p, _resolver(ctx), ctx.project.root.parent)
        size = None
        if p.size or p.length or shape is not None:
            if shape is None:
                ratio = d.size[0] / d.size[1]
            size = size_for(p.size or max(d.size), p.length, ratio)
        d = reshape(d, shape, body_from(p, d.body), size, p.keep)
        lost = outline.left_out(d)
        if lost:
            names = [n for v in lost.values() for n in v]
            ctx.log(tr("{n} things fall outside the new shape: {names}", n=len(names), names=", ".join(names[:12])))
            if p.outside == "remove":
                d = drop_outside(d)
        _carry_textures(ctx)
        return write_outputs(ctx, d)


# ---------------------------------------------------------------- map.textures

# presets without a layout of their own; the others (stones, planks) have one, and need it from the prompt
LOOSE_GROUND = {"grass", "dirt", "mud", "gravel", "sand", "moss", "leaves", "snow"}


def ground_noise(color: np.ndarray, size: int, seed: int) -> Image.Image:
    """Wrapping noise around a color. Loose ground is generated from it: from nothing, the image model lays out stones
    or tufts in a grid."""
    n = sum(w * fbm((size, size), period, seed + i, octaves=1, wrap=True)
            for i, (period, w) in enumerate(((size / 24, 0.3), (size / 96, 0.35), (3.0, 0.35))))
    n = (n - n.mean()) / max(1e-6, float(n.std()))
    return Image.fromarray(np.clip(np.asarray(color, np.float32) + n[..., None] * 22, 0, 255).astype(np.uint8), "RGB")


def ground_prompt(what: str, style: dict[str, Any], loose: bool = False) -> str:
    """Prompt of a ground material: what it is made of, plus the project's art style.

    The map's theme stays out: it names trees, bridges and ruins, and the model paints them as a little scene. The model
    runs without a negative prompt, so the view is stated in positive words. "Tile" is avoided too: it turns grass and
    earth into a grid of tiles, and so does "pattern" for loose ground."""
    from forge_2d import prompts

    if loose:
        return prompts.compose(f"{what.strip().rstrip('.')}, continuous irregular surface, flat top-down view straight "
                               "from above, even lighting, fills the entire frame edge to edge", style, "free")
    return prompts.compose(f"seamless repeating pattern, {what.strip().rstrip('.')}, continuous surface, flat "
                           "top-down view straight from above, even lighting, uniform density, fills the entire frame "
                           "edge to edge", style, "free")


def repeat_score(img: Image.Image) -> float:
    """How much a texture shows its repetition when tiled, lower is better: big light and dark areas (the eye finds
    them at once in a floor) and single spots that stand out, against how much fine detail there is."""
    a = np.asarray(img.convert("L").resize((256, 256), Image.Resampling.LANCZOS), np.float32) / 255
    big = np.asarray(img.convert("RGB").resize((8, 8), Image.Resampling.BOX), np.float32) / 255
    detail = float(a.std()) + 1e-3
    blocks = a.reshape(16, 16, 16, 16).swapaxes(1, 2).reshape(256, -1)
    spots = float(np.abs(blocks.mean(1) - np.median(blocks.mean(1))).max())
    return float(big.std((0, 1)).mean()) * 3 + spots - min(detail, 0.2) * 0.5


class TexturesParams(PipelineParams):
    input_asset: str = Field(..., description="map whose materials get AI textures")
    materials: list[str] = Field(default_factory=list, description="material ids (empty = every material)")
    size: int = Field(1024, ge=256, le=2048)
    variations: int = Field(1, ge=1, le=6, description="textures made for each material: the one that repeats best is "
                                                       "used and the others stay in the map to choose from")
    doc: dict[str, Any] | None = Field(None, description="the map document with edits not saved yet (empty = as saved)")
    seed: int | None = None


class MapTextures(Pipeline):
    id = "map.textures"
    title = "AI textures for map materials"
    description = ("Generates a seamless texture for each material in the project style, from the material "
                   "description, stores it in the map and uses it in the render and the exports.")
    resources = {"gpu"}
    kind = "map"
    requires_input = True
    same_asset = True
    Params = TexturesParams

    def run(self, ctx: Context, p: TexturesParams) -> list[OutputFile]:
        from forge_2d.surface import Seamless, SeamlessParams

        class Ground(Seamless):
            def __init__(self, material: docmod.Material):
                self.material, self.loose = material, material.preset in LOOSE_GROUND

            def full_prompt(self, prompt: str, style: dict[str, Any]) -> str:
                return ground_prompt(prompt, style, self.loose)

            def start_image(self, sp: SeamlessParams, seed: int) -> tuple[Image.Image, float] | None:
                return (ground_noise(average_color(self.material), sp.size, seed), 0.8) if self.loose else None

        d = docmod.parse(p.doc) if p.doc is not None else _input_doc(ctx)
        _carry_textures(ctx)
        tex_dir = ctx.version_dir / "textures"
        tex_dir.mkdir(exist_ok=True)
        todo = [m for m in d.materials if not p.materials or m.id in p.materials]
        for i, m in enumerate(todo):
            what = m.prompt or f"{m.name or m.preset} ground surface"
            seamless = Ground(m)
            made: list[tuple[float, Path]] = []
            for v in range(p.variations):
                ctx.check_cancelled()
                ctx.progress(0.05 + 0.6 * (i + v / p.variations) / max(1, len(todo)), tr("texture {name}", name=m.name or m.id))
                tmp = ctx.version_dir / f".tex-{m.id}-{v}"
                tmp.mkdir(exist_ok=True)
                sub = Context(project=ctx.project, pipeline=seamless, version_dir=tmp, slug=ctx.slug, version=ctx.version,
                              comfy_url=ctx.comfy_url, _on_log=ctx._on_log, _cancel=ctx._cancel)
                outs = seamless.run(sub, SeamlessParams(prompt=what, size=p.size,
                                                        seed=None if p.seed is None else p.seed + i + v * 1000))
                src = next(o.path for o in outs if o.role == "primary")
                # a name of its own: the textures of earlier versions stay available as variants
                dst = tex_dir / f"{docmod_name(m.id)}-v{ctx.version}{'abcdef'[v]}.png"
                shutil.move(str(src), dst)
                shutil.rmtree(tmp, ignore_errors=True)
                with Image.open(dst) as im:
                    made.append((repeat_score(im), dst))
            made.sort(key=lambda t: t[0])
            if len(made) > 1:
                ctx.log(tr("{name}: using variation {n} of {total}", name=m.name or m.id,
                           n=made[0][1].stem[-1], total=len(made)))
            refs = [f"file:textures/{f.name}" for _, f in made]
            old = [r for r in (m.texture, *m.variants) if r and r not in refs]
            m.texture = refs[0]
            m.variants = [*refs, *dict.fromkeys(old)][:16] if len(refs) + len(old) > 1 else []
        return write_outputs(ctx, d)


PIPELINES: list[Pipeline] = [GenerateMap(), BuildMap(), FillMap(), LinkAssets(), UseKit(), ShapeMap(), MapTextures()]
__all__ = ["PIPELINES", "THEMES", "write_outputs"]
