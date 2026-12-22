"""Pipelines of the Pixel art modality (CPU, no ComfyUI, deterministic).

- pixel.map  "Pixel map → sprite": draws a pixel map (JSON) on the spec's exact canvas.
- pixel.fit  "Fit image to spec": fits any image (AI render, sketch) to the spec.
- pixel.autotile "Autotile from base tile": the 16 edge variants (cardinal mask, see autotile.py)
  and/or the game's minimal set, atlas + JSON, test map and report (see AutotileTiles).
- pixel.poses "Enemy poses (sheet)": N pixel maps -> frames, damage silhouettes (_hit), sheet + JSON
  and coherence report per pose class (see PoseSet).
- pixel.slice "Slice image into parts": cuts parts out of a whole image (e.g. an AI-generated character)
  with a slicing JSON and fits each one to the spec's canvas (see slice.py and SliceParts).
- pixel.parallax "Parallax layer": publishes a 640x360 background layer (pixel map or PNG) with the
  borrowed palette, the horizontal seam and the stack against the solid tiles (see parallax.py and ParallaxLayer).

Each version writes:
    sprite.png        primary  — exact canvas, NOT enlarged (16 PPU in Unity)
    sprite_L.png      part     — back side when side="both" (same shape, 22% darker)
    pixelmap.json     source   — the editable map (in fit, generated from the fitted PNG)
    preview.png       preview  — enlargement with grid, safe area and pivot
    report.json/.md   report   — result of the validators (aceite-assetforge.md)
extra.validation = report summary; extra.spec = the spec used; extra.pixel = side, group, material, tags, colors.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from forge_core.i18n import tr
from forge_core import OutputFile, Pipeline, PipelineParams
from forge_core.pipeline import Context

from . import pixelmap as pmod
from .config import load_palette, load_specs
from .fit import fit_to_spec
from .palette import nearest
from .preview import zoom_preview
from .raster import save_png
from .spec import AssetSpec, PaletteSet, resolve_spec, side_of_file
from .validators import Report, autotile_report, validate

Side = Literal["R", "L", "both"]


def _preview_scale(spec: AssetSpec) -> int:
    return max(4, min(16, 320 // max(spec.canvas)))


def _side_name(file_name: str | None, side: str) -> str | None:
    """part_x_arm_up_R_v01.png -> part_x_arm_up_L_v01.png (or appends the side before the version)."""
    if not file_name:
        return None
    cur = side_of_file(file_name)
    if cur:
        return file_name.replace(f"_{cur}_v", f"_{side}_v", 1)
    import re

    return re.sub(r"(_v\d{2})", rf"_{side}\1", file_name, count=1)


def _input_meta(ctx: Context) -> dict[str, Any]:
    return dict(ctx.input.extra) if ctx.input is not None else {}


def _resolve(ctx: Context, spec: str | dict[str, Any] | None, canvas: tuple[int, int] | None) -> tuple[AssetSpec, PaletteSet]:
    specs = load_specs(ctx.project)
    if spec is None:
        prev = _input_meta(ctx).get("spec")
        if isinstance(prev, dict):
            spec = prev
    return resolve_spec(spec, specs, canvas=canvas), load_palette(ctx.project)


def write_outputs(ctx: Context, spec: AssetSpec, palette: PaletteSet, primary: Image.Image, pm: pmod.PixelMap, *,
                  side: Side, group: str | None, file_name: str | None, right: Image.Image | None = None,
                  left: Image.Image | None = None, extra: dict[str, Any] | None = None, material: str | None = None,
                  tags: list[str] | None = None) -> list[OutputFile]:
    """Writes sprite(s), map, preview and reports; fills ctx.meta. `right`/`left` only when side='both'.
    material/tags: color by material and color tags (§7 validators), saved in extra.pixel."""
    d = ctx.version_dir
    files: list[OutputFile] = []
    prim_side = "L" if side == "L" else ("R" if side == "both" else (side_of_file(file_name or "") or None))
    prim_name = _side_name(file_name, "L") if side == "L" else file_name
    save_png(primary, d / "sprite.png")
    files.append(OutputFile(d / "sprite.png", "primary", "image/png"))
    tags = list(tags or [])
    report = validate(primary, spec, palette, name=prim_name, side=prim_side, palette_group=group,
                      material=material, tags=tags)
    reports: dict[str, Report] = {"primary": report}
    if side == "both" and left is not None:
        save_png(left, d / "sprite_L.png")
        files.append(OutputFile(d / "sprite_L.png", "part", "image/png"))
        reports["L"] = validate(left, spec, palette, name=_side_name(file_name, "L"), side="L", pair=right,
                                palette_group=group, material=material, tags=tags)
    (d / "pixelmap.json").write_text(pm.to_json(), encoding="utf-8")
    files.append(OutputFile(d / "pixelmap.json", "source", "application/json"))
    scale = _preview_scale(spec)
    prev = zoom_preview(primary, spec, scale=scale)
    if side == "both" and left is not None:
        prev_l = zoom_preview(left, spec, scale=scale)
        both = Image.new("RGB", (prev.width + prev_l.width + 8, max(prev.height, prev_l.height)), (0x1a, 0x18, 0x30))
        both.paste(prev, (0, 0))
        both.paste(prev_l, (prev.width + 8, 0))
        prev = both
    prev.save(d / "preview.png", format="PNG")
    files.append(OutputFile(d / "preview.png", "preview", "image/png"))
    rep_json = {"ok": all(r.ok for r in reports.values()), **{k: r.model_dump(mode="json") for k, r in reports.items()}}
    (d / "report.json").write_text(json.dumps(rep_json, ensure_ascii=False, indent=1), encoding="utf-8")
    md = tr("# Validation report (Asset Forge Pixel)\n\n") + "\n".join(r.to_markdown() for r in reports.values())
    (d / "report.md").write_text(md, encoding="utf-8")
    files += [OutputFile(d / "report.json", "report", "application/json"),
              OutputFile(d / "report.md", "report", "text/markdown")]
    ctx.meta["kind"] = spec.kind
    ex = ctx.meta.setdefault("extra", {})
    ex["validation"] = report.summary()
    if "L" in reports:
        ex["validation_L"] = reports["L"].summary()
        ex["validation"]["ok_all"] = rep_json["ok"]
    ex["spec"] = spec.model_dump(mode="json")
    ex["pixel"] = {"side": side, "palette_group": group, "file_name": file_name, "material": material, "tags": tags,
                   "palette": "fallback" if palette.fallback else "project", **(extra or {})}
    for r in reports.values():
        ctx.log((tr("validators OK") if r.ok else tr("validators FAILED: ") + ", ".join(c.id for c in r.failed if c.elim))
                + (f" ({r.side})" if r.side else ""))
    return files


def quantize_map(pm: pmod.PixelMap, palette: PaletteSet, group: str | None,
                 outline_color: str) -> tuple[pmod.PixelMap, dict[str, str]]:
    """Replaces the legend colors outside the palette (core + group) with the closest allowed one (OKLab).
    Returns the map (the same one, if nothing changed) and {old_color: new_color}. Fallback palette: leaves it alone."""
    if palette.fallback:
        return pm, {}
    allowed = palette.allowed(group)
    interior = sorted(allowed - {outline_color}) or sorted(allowed)
    legend, changes = {}, {}
    for ch, col in pm.legend.items():
        rgb, a = pmod.color_alpha(col)            # "#rrggbbaa": the palette applies to the RGB, the alpha stays
        if rgb in allowed:
            legend[ch] = col
        else:
            new = nearest(rgb, interior)
            changes[col] = legend[ch] = new if a == 255 else f"{new}{a:02x}"
    return (pm.model_copy(update={"legend": legend}) if changes else pm), changes


# ---------------------------------------------------------------- pixel.map

class MapParams(PipelineParams):
    map: dict[str, Any] | None = Field(None, description="pixel map JSON ({\"format\": \"asset-forge-pixelmap/1\", "
                                                         "\"width\", \"height\", \"legend\", \"rows\", \"outline\", ...}); "
                                                         "empty = uses the input_asset's pixelmap.json")
    spec: str | dict[str, Any] | None = Field(None, description="preset (head, torso, limb, icon, tile...) or inline spec; "
                                                                "empty = the input_asset's spec or a generic one with the "
                                                                "map's size")
    palette_group: str | None = Field(None, description="project palette group (personagem/chest, tile/stone, icons...)")
    side: Side = Field("R", description="\"R\" front; \"L\" back side (22% darker); \"both\" writes both")
    quantize: bool = Field(True, description="replace legend colors outside the palette with the closest allowed one")
    file_name: str | None = Field(None, description="final name in the game (e.g. part_body_arm_up_R_v01.png) for the name validator")
    material: str | None = Field(None, description="material for the color rule (copper, iron, soul, wood, leather); "
                                                   "empty = the input_asset's/spec's")
    tags: list[str] | None = Field(None, description="color tags: danger/blood/castle/vania/life allow crimson; "
                                                     "soul/reward/noble/fire/light allow gold; empty = the "
                                                     "input_asset's")


class PixelMapToSprite(Pipeline):
    id = "pixel.map"
    title = "Pixel map → sprite"
    description = ("Draws a sprite from a pixel map (text + legend): exact canvas, pivot and safe area, locked "
                   "palette, automatic 1 px outline and validators. Deterministic, no AI.")
    resources = {"cpu"}
    kind = "sprite"
    Params = MapParams
    accepts_input = True
    same_asset = True

    def default_slug(self, params: MapParams) -> str:  # type: ignore[override]
        if params.file_name:
            return Path(params.file_name).stem
        if isinstance(params.spec, str):
            return f"pixel {params.spec}"
        return "pixel sprite"

    def _load_map(self, ctx: Context, p: MapParams) -> pmod.PixelMap:
        if p.map is not None:
            return pmod.parse(p.map)
        src = ctx.input_files("source")
        js = [f for f in src if f.suffix == ".json"]
        if js:
            return pmod.parse(js[0].read_text(encoding="utf-8"))
        prim = ctx.input_files("primary")
        if prim:
            return pmod.from_image(Image.open(prim[0]))
        raise ValueError(tr("pixel.map needs `map` or an input_asset with pixelmap.json/PNG"))

    def run(self, ctx: Context, p: MapParams) -> list[OutputFile]:
        pm = self._load_map(ctx, p)
        spec, palette = _resolve(ctx, p.spec, (pm.width, pm.height))
        if (pm.width, pm.height) != tuple(spec.canvas):
            raise ValueError(tr("the map is {width}x{height}, but spec {name!r} requires {width2}x{height2}", width=pm.width, height=pm.height, name=spec.name, width2=spec.width, height2=spec.height))
        prev = _input_meta(ctx).get("pixel") or {}     # edit: inherits group and name from the input asset
        group = p.palette_group or prev.get("palette_group") or spec.palette_group
        file_name = p.file_name or prev.get("file_name")
        material = p.material or prev.get("material")
        tags = p.tags if p.tags is not None else prev.get("tags")
        changes: dict[str, str] = {}
        if p.quantize:
            pm, changes = quantize_map(pm, palette, group, spec.outline_color)
            if changes:
                ctx.log(tr("colors outside the palette quantized: ") + ", ".join(f"{a}->{b}" for a, b in changes.items()))
        right = pmod.render(pm, side="R")
        left = pmod.render(pm, side="L") if p.side in ("L", "both") else None
        primary = left if p.side == "L" else right
        stored = pm.model_copy(update={"side": "L" if p.side == "L" else ("R" if p.side == "both" else pm.side)})
        ctx.progress(0.6, tr("validating"))
        return write_outputs(ctx, spec, palette, primary, stored, side=p.side, group=group, file_name=file_name,
                             right=right, left=left, extra={"quantized": changes}, material=material, tags=tags)


# ---------------------------------------------------------------- pixel.fit

class FitParams(PipelineParams):
    spec: str | dict[str, Any] = Field(..., description="preset (head, torso, limb, hand, boot, cape, back, icon, tile...) or an inline spec")
    palette_group: str | None = Field(None, description="project palette group (empty = the spec's)")
    side: Side = Field("R", description="\"R\", \"L\" (22% darker) or \"both\"")
    upscale: bool = Field(False, description="enlarge (nearest neighbor, integer factor) images smaller than the safe area")
    key_background: bool = Field(True, description="no alpha: remove the solid-color background connected to the edges")
    file_name: str | None = Field(None, description="final name in the game, for the name validator")
    material: str | None = Field(None, description="material for the color rule (copper, iron, soul, wood, leather)")
    tags: list[str] | None = Field(None, description="color tags: danger/blood/castle/vania/life allow crimson; "
                                                     "soul/reward/noble/fire/light allow gold")


class FitToSpec(Pipeline):
    id = "pixel.fit"
    title = "Fit image to spec"
    description = ("Fits any image (background-less AI render, sketch) to the spec's exact canvas: crops, reduces to "
                   "the safe area, anchors to the pivot, binary alpha, quantizes to the palette, removes islands and "
                   "redraws the 1 px outline. Also writes the pixel map for editing.")
    resources = {"cpu"}
    kind = "sprite"
    Params = FitParams
    requires_input = True

    def default_slug(self, params: FitParams) -> str:  # type: ignore[override]
        if params.file_name:
            return Path(params.file_name).stem
        return f"pixel {params.spec}" if isinstance(params.spec, str) else "pixel fit"

    def run(self, ctx: Context, p: FitParams) -> list[OutputFile]:
        files = ctx.input_files("primary") or ctx.input_files()
        imgs = [f for f in files if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tga")]
        if not imgs:
            raise ValueError(tr("pixel.fit needs an image input_asset"))
        spec, palette = _resolve(ctx, p.spec, None)
        group = p.palette_group or spec.palette_group
        with Image.open(imgs[0]) as src:
            src.load()
            ctx.progress(0.2, tr("fitting"))
            right = fit_to_spec(src, spec, palette, palette_group=group, upscale=p.upscale, key_bg=p.key_background)
        left = pmod.shade_side(right, 0.78, keep=spec.outline_color) if p.side in ("L", "both") else None
        primary = left if p.side == "L" else right
        pm = pmod.from_image(primary, outline_color=spec.outline_color)
        if p.side == "L":
            pm = pm.model_copy(update={"side": None})
        ctx.progress(0.7, tr("validating"))
        return write_outputs(ctx, spec, palette, primary, pm, side=p.side, group=group, file_name=p.file_name,
                             right=right, left=left, extra={"source": imgs[0].name}, material=p.material, tags=p.tags)


# ---------------------------------------------------------------- pixel.autotile

class AutotileParams(PipelineParams):
    edge_style: str | dict[str, Any] = Field("grass", description="preset (\"grass\", \"stone\", \"brick\") or EdgeStyle dict "
                                                                  "(accepts {\"preset\": \"grass\", ...})")
    material: str | None = Field(None, description="material of the minimal names (dirt -> dirt_top...); empty = the "
                                                   "end of the prefix")
    palette_group: str | None = Field(None, description="palette group (tile/dirt...); empty = the input_asset's")
    set: Literal["full16", "minimal", "both"] = Field("both", description="full16 = the 16 masks; minimal = top, top_l, top_r, top_b; "
                                                                          "both = both")
    prefix: str | None = Field(None, description="file prefix (tile_catacumba_dirt); empty = the input_asset's file "
                                                 "name without _vNN")
    version: int = Field(1, ge=1, le=99, description="_vNN suffix of the files")
    seed: int = Field(1, description="seed of the details (tips, tufts); same seed = same PNGs")
    columns: int = Field(4, ge=1, le=32, description="atlas columns")


class AutotileTiles(Pipeline):
    """Writes, per version:
        <prefix>_m00_vNN.png .. _m15_vNN.png    part    — the 16 masks (set full16/both)
        <prefix>_top[_l|_r|_b]_vNN.png          part    — the game's minimal set (set minimal/both)
        atlas.png                               primary — all exported tiles in a grid (16 PPU)
        atlas.json                              source  — rectangles [x, y, w, h] (top-left), mask, name
        test_map.png / test_map_4x.png          preview — 12x8 map with holes (1x and enlarged 4x)
        report.json / report.md                 report  — check_autotile + validation of each file
    """

    id = "pixel.autotile"
    title = "Autotile from the base tile"
    description = ("From an approved base tile (16x16 or 11x11, tileable), draws the 16 edge variants of the "
                   "cardinal mask (up=1, right=2, down=4, left=8; 15 = base) and/or the game's minimal set (_top, "
                   "_top_l, _top_r, _top_b), with atlas + JSON, test map and validators. Deterministic.")
    resources = {"cpu"}
    kind = "tileset"
    Params = AutotileParams
    requires_input = True

    def default_slug(self, params: AutotileParams) -> str:  # type: ignore[override]
        return f"{params.prefix or 'tile'} autotile"

    def run(self, ctx: Context, p: AutotileParams) -> list[OutputFile]:
        import re

        from . import autotile as at
        from .spec import spec_name_for_file

        files_in = ctx.input_files("primary") or ctx.input_files()
        pngs = [f for f in files_in if f.suffix.lower() == ".png"]
        if not pngs:
            raise ValueError(tr("pixel.autotile needs an input_asset with the base tile (16x16 or 11x11 PNG)"))
        with Image.open(pngs[0]) as im:
            base = im.convert("RGBA")
        if base.size not in ((at.TILE, at.TILE), (at.TILE11, at.TILE11)):
            raise ValueError(tr("the base tile must be 16x16 or 11x11 (got {size}x{size2})", size=base.size[0], size2=base.size[1]))
        size = base.size[0]
        prev = _input_meta(ctx).get("pixel") or {}
        palette = load_palette(ctx.project)
        specs = load_specs(ctx.project)
        group = p.palette_group or prev.get("palette_group")
        prefix = p.prefix or re.sub(r"_v\d{2}$", "", Path(prev.get("file_name") or pngs[0].name).stem)
        material = p.material or prefix.rsplit("_", 1)[-1]
        allowed = sorted(palette.allowed(group)) if not palette.fallback else []
        edge_style = p.edge_style
        if isinstance(edge_style, str):            # 11 px base: "grass" becomes "grass11" (shallower crust)
            edge_style = at.edge_preset_for_size(edge_style, size)
        elif isinstance(edge_style, dict) and isinstance(edge_style.get("preset"), str):
            edge_style = {**edge_style, "preset": at.edge_preset_for_size(edge_style["preset"], size)}
        style = at.EdgeStyle.coerce(edge_style)
        vs = f"_v{p.version:02d}"
        d = ctx.version_dir
        ctx.progress(0.2, tr("drawing the variants"))
        full = at.make_autotile_set(base, style, allowed, seed=p.seed)
        exported: dict[str, Image.Image] = {}
        masks: dict[str, int] = {}
        if p.set in ("full16", "both"):
            for m in at.ALL_MASKS:
                name = f"{prefix}_{at.mask_name(m)}{vs}.png"
                exported[name], masks[name] = full[m], m
        if p.set in ("minimal", "both"):
            mini = at.minimal_set(base, style, material, allowed, seed=p.seed, tiles_by_mask=full)
            stem = prefix[: -len(material) - 1] if prefix.endswith("_" + material) else prefix
            for key, img in mini.items():
                name = f"{stem}_{key}{vs}.png"
                exported[name] = img
                masks[name] = at.MINIMAL_MASKS[key[len(material) + 1:]][0]
        files: list[OutputFile] = []
        for name, img in exported.items():
            save_png(img, d / name)
            files.append(OutputFile(d / name, "part", "image/png"))
        sheet, meta = at.atlas(exported, columns=p.columns, masks=masks)
        meta.update({"prefix": prefix, "material": material, "palette_group": group, "seed": p.seed,
                     "edge_style": style.model_dump(mode="json")})
        save_png(sheet, d / "atlas.png")
        at.write_atlas_json(meta, d / "atlas.json")
        files += [OutputFile(d / "atlas.png", "primary", "image/png"),
                  OutputFile(d / "atlas.json", "source", "application/json")]
        ctx.progress(0.6, tr("validating"))
        save_png(at.render_test_map(full), d / "test_map.png")
        big = at.render_test_map(full, background="#1a1830")
        save_png(big.resize((big.width * 4, big.height * 4), Image.Resampling.NEAREST), d / "test_map_4x.png")
        files += [OutputFile(d / "test_map.png", "preview", "image/png"),
                  OutputFile(d / "test_map_4x.png", "preview", "image/png")]
        set_rep = autotile_report(full, name=f"{prefix}_mNN{vs}.png")
        per_file: dict[str, Report] = {}
        for name, img in exported.items():
            fallback = "tile_edge" if size == at.TILE else "tile11_edge"
            sp = specs.get(spec_name_for_file(name, canvas=img.size) or fallback) or specs[fallback]
            per_file[name] = validate(img, sp, palette, name=name, palette_group=group)
        ok = set_rep.ok and all(r.ok for r in per_file.values())
        rep_json = {"ok": ok, "autotile": set_rep.model_dump(mode="json"),
                    "files": {k: r.model_dump(mode="json") for k, r in per_file.items()}}
        (d / "report.json").write_text(json.dumps(rep_json, ensure_ascii=False, indent=1), encoding="utf-8")
        md = [tr("# Validation report — autotile (Asset Forge Pixel)"), "",
              tr("Cardinal mask: up=1, right=2, down=4, left=8 (bit = solid neighbor); 15 = base."), "",
              set_rep.to_markdown(), *[r.to_markdown() for r in per_file.values()]]
        (d / "report.md").write_text("\n".join(md), encoding="utf-8")
        files += [OutputFile(d / "report.json", "report", "application/json"),
                  OutputFile(d / "report.md", "report", "text/markdown")]
        ctx.meta["kind"] = "tileset"
        ex = ctx.meta.setdefault("extra", {})
        ex["validation"] = {**set_rep.summary(), "ok_all": ok,
                            "files_failed": {k: r.summary()["failed"] for k, r in per_file.items() if not r.ok}}
        ex["pixel"] = {"palette_group": group, "material": material, "prefix": prefix, "set": p.set,
                       "seed": p.seed, "files": list(exported), "palette": "fallback" if palette.fallback else "project",
                       "tile_size": size, "edge_style": edge_style if isinstance(edge_style, str) else None}
        ex["atlas"] = {k: meta[k] for k in ("tile_size", "ppu", "columns", "rows", "width", "height")}
        bad = [k for k, r in per_file.items() if not r.ok]
        ctx.log("autotile: " + (tr("validators OK") if ok else tr("validators FAILED: ")
                                + ", ".join(c.id for c in set_rep.failed if c.elim)
                                + ((tr("; files: ") + ", ".join(bad)) if bad else "")))
        return files


# ---------------------------------------------------------------- pixel.poses

class BodyParams(BaseModel):
    """Body-only coherence (validators.check_body_coherence; flyers: wings and claws are left out)."""

    model_config = ConfigDict(extra="forbid")
    box: tuple[int, int, int, int] = Field(..., description="(x0, y0, x1, y1) inclusive, y from BOTTOM to top")
    body_colors: list[str] | None = Field(None, description="colors that count as body (empty = every pixel in the box)")
    wing_colors: list[str] = Field(default_factory=list, description="wing colors (allowed in the separate poses)")
    compare: list[int] | None = Field(None, description="poses compared with each other (empty = all)")
    eye_color: str | None = Field(None, description="eye line = where the head width is measured")
    head_poses: list[int] | None = Field(None, description="poses whose head varies ± 1 px (empty = compare)")
    head_offsets: dict[int, tuple[int, int]] | None = Field(None, description="{pose: (min, max)} relative to the smallest head of "
                                                                              "head_poses (e.g. dive)")
    boxes: dict[int, tuple[int, int, int, int]] | None = Field(None, description="own box per pose")
    max_mask_diff: float = Field(0.40, description="maximum body mask difference between pairs")


class PosesParams(PipelineParams):
    maps: list[dict[str, Any]] = Field(..., min_length=1, description="pose pixel maps, in order (same canvas)")
    cyclic: list[str] = Field(default_factory=list, description="looping classes (walk cycle): the last -> first pair also "
                                                                "counts in the 8–60%")
    body: BodyParams | None = Field(None, description="body coherence (flyers): runs check_body_coherence")
    classes: list[str] | None = Field(None, description="class of each pose (parallel to maps), e.g. [\"locomocao\", "
                                                        "\"locomocao\", \"ataque\", \"ataque\"]; empty = all the same")
    labels: list[str] | None = Field(None, description="name of each pose for the previews (idle, step...)")
    spec: str | dict[str, Any] = Field("enemy", description="preset (enemy, enemy_skeleton, enemy_flyer) or inline spec")
    palette_group: str | None = Field(None, description="palette group (inimigo/esqueleto...); empty = the spec's")
    prefix: str = Field("enemy_catacumba_inimigo_v01", description="file prefix: <prefix>_<n>.png (and <prefix>_<n>_hit.png)")
    mode: Literal["ground", "flyer"] = Field("ground", description="ground = stable ground line; flyer = center of mass per "
                                                                   "class")
    columns: int | None = Field(None, ge=1, le=64, description="sheet columns (empty = a single row, the strip)")
    hit: bool = Field(True, description="write the white silhouette of each pose (damage flash)")
    hit_color: str = Field("#ffffff", description="damage silhouette color")
    quantize: bool = Field(True, description="replace legend colors outside the palette with the closest allowed one")
    material: str | None = Field(None, description="material for the color rule (rare for enemies)")
    tags: list[str] | None = Field(None, description="color tags added to the spec's (enemies already have danger)")
    preview_scale: int = Field(6, ge=1, le=16, description="preview enlargement")
    sheet_meta: dict[str, Any] | None = Field(None, description="free metadata added to sheet.json (e.g. animations {name: "
                                                                "[frames]}, frame order)")


class PoseSet(Pipeline):
    """Writes, per version:
        <prefix>_<n>.png        part    — each pose on the spec's exact canvas (16 PPU)
        <prefix>_<n>_hit.png    part    — flat silhouette (#ffffff) of the pose, for the damage flash
        sheet.png               primary — the poses side by side (or in a grid), 1:1
        sheet.json              source  — rectangles, pivot (px and normalized), class and name of each frame
        pixelmaps.json          source  — the editable maps (list, in order)
        preview.png             preview — enlarged strip with labels, ground and pivot + onion skin per class
        report.json / .md       report  — check_pose_set per class (+ loop of the `cyclic` classes), body
                                          coherence (`body`: check_body_coherence) and validation of each pose
    `sheet_meta` adds free keys to sheet.json (animations, frame order, version remapping).
    """

    id = "pixel.poses"
    title = "Enemy poses (sheet)"
    description = ("Draws N poses of an enemy from pixel maps (same canvas/pivot/palette), writes each frame, the "
                   "white damage silhouette, the sheet + JSON (rectangles, pivot, classes) and runs the validators "
                   "of each pose and of coherence per pose class (stable ground, palette, 8–60%).")
    resources = {"cpu"}
    kind = "spritesheet"
    Params = PosesParams

    def default_slug(self, params: PosesParams) -> str:  # type: ignore[override]
        return f"{params.prefix} poses"

    def run(self, ctx: Context, p: PosesParams) -> list[OutputFile]:
        from .poses import animation_strip, hit_silhouette, onion_skin, pose_sheet, write_sheet_json
        from .spec import norm_hex
        from .validators import check_pose_set, pose_class_groups

        n = len(p.maps)
        if p.classes is not None and len(p.classes) != n:
            raise ValueError(tr("classes has {count} labels for {n} poses", count=len(p.classes), n=n))
        if p.labels is not None and len(p.labels) != n:
            raise ValueError(tr("labels has {count} names for {n} poses", count=len(p.labels), n=n))
        maps = [pmod.parse(m) for m in p.maps]
        spec, palette = _resolve(ctx, p.spec, (maps[0].width, maps[0].height))
        group = p.palette_group or spec.palette_group
        bad = [i for i, m in enumerate(maps) if (m.width, m.height) != tuple(spec.canvas)]
        if bad:
            raise ValueError(tr("poses {bad} don't have the canvas of spec {name!r} ({width}x{height})", bad=bad, name=spec.name, width=spec.width, height=spec.height))
        changes: dict[str, str] = {}
        if p.quantize:
            for i, m in enumerate(maps):
                maps[i], ch = quantize_map(m, palette, group, spec.outline_color)
                changes.update(ch)
            if changes:
                ctx.log(tr("colors outside the palette quantized: ") + ", ".join(f"{a}->{b}" for a, b in changes.items()))
        imgs = [pmod.render(m, side="R") for m in maps]
        d = ctx.version_dir
        files: list[OutputFile] = []
        names = [f"{p.prefix}_{i}.png" for i in range(n)]
        hit_color = norm_hex(p.hit_color)
        tags = list(p.tags or [])
        reports: dict[str, Report] = {}
        ctx.progress(0.3, tr("validating the poses"))
        for name, img in zip(names, imgs):
            save_png(img, d / name)
            files.append(OutputFile(d / name, "part", "image/png"))
            reports[name] = validate(img, spec, palette, name=name, palette_group=group, material=p.material,
                                     tags=tags)
            if p.hit:
                hname = name[:-4] + "_hit.png"
                save_png(hit_silhouette(img, hit_color), d / hname)
                files.append(OutputFile(d / hname, "part", "image/png"))
        piv = spec.pivot_xy()
        labels = p.labels or [str(i) for i in range(n)]
        sheet, meta = pose_sheet(imgs, p.columns, names=names, labels=p.labels, classes=p.classes, pivot=piv)
        meta.update({"prefix": p.prefix, "spec": spec.name, "palette_group": group, "mode": p.mode,
                     "hit_suffix": "_hit" if p.hit else None, "cyclic": p.cyclic})
        for k, v in (p.sheet_meta or {}).items():
            if k in meta:
                raise ValueError(tr("sheet_meta: the key {k!r} is reserved", k=k))
            meta[k] = v
        save_png(sheet, d / "sheet.png")
        write_sheet_json(meta, d / "sheet.json")
        (d / "pixelmaps.json").write_text(json.dumps([m.to_dict() for m in maps], ensure_ascii=False, indent=1),
                                          encoding="utf-8")
        files += [OutputFile(d / "sheet.png", "primary", "image/png"),
                  OutputFile(d / "sheet.json", "source", "application/json"),
                  OutputFile(d / "pixelmaps.json", "source", "application/json")]
        ctx.progress(0.6, tr("pose coherence"))
        set_checks = check_pose_set(imgs, mode=p.mode, classes=p.classes, cyclic=p.cyclic)
        if p.body is not None:
            from .validators import check_body_coherence

            b = p.body
            for i in [*(b.compare or []), *(b.head_poses or []), *(b.head_offsets or {}), *(b.boxes or {})]:
                if not 0 <= i < n:
                    raise ValueError(tr("body: pose {i} outside 0..{n}", i=i, n=n - 1))
            set_checks += check_body_coherence(
                imgs, b.box, body_colors=b.body_colors, wing_colors=b.wing_colors, compare=b.compare,
                eye_color=b.eye_color, boxes=b.boxes, max_mask_diff=b.max_mask_diff, head_poses=b.head_poses,
                head_offsets=b.head_offsets)
        set_ok = all(c.ok for c in set_checks)
        set_rep = Report.build(set_checks, spec=spec.name, kind="pose_set", file=f"{p.prefix}_*.png",
                               canvas=tuple(spec.canvas))
        # preview: strip with labels (name · class) + onion skin of each class with 2+ poses
        cls = p.classes or ["*"] * n
        strip = animation_strip(imgs, p.preview_scale, pivot=piv,
                                labels=[f"{i} {labels[i]} · {cls[i]}" for i in range(n)])
        groups = pose_class_groups(n, p.classes)
        onions = [(k, onion_skin([imgs[i] for i in idx], p.preview_scale)) for k, idx in groups.items() if len(idx) > 1]
        W = max([strip.width] + [sum(o.width + 8 for _, o in onions) + 8])
        H = strip.height + (max((o.height for _, o in onions), default=0) + 22 if onions else 0)
        prev = Image.new("RGB", (W, H), (0x1a, 0x18, 0x30))
        prev.paste(strip, (0, 0))
        from PIL import ImageDraw, ImageFont

        dr = ImageDraw.Draw(prev)
        x = 8
        for k, o in onions:
            prev.paste(o, (x, strip.height + 14))
            dr.text((x, strip.height + 2), f"onion: {k}", fill=(0xcd, 0xc9, 0xdf), font=ImageFont.load_default())
            x += o.width + 8
        prev.save(d / "preview.png", format="PNG")
        files.append(OutputFile(d / "preview.png", "preview", "image/png"))
        ok = set_ok and all(r.ok for r in reports.values())
        rep_json = {"ok": ok, "pose_set": set_rep.model_dump(mode="json"),
                    "frames": {k: r.model_dump(mode="json") for k, r in reports.items()}}
        (d / "report.json").write_text(json.dumps(rep_json, ensure_ascii=False, indent=1), encoding="utf-8")
        md = [tr("# Validation report — poses (Asset Forge Pixel)"), "",
              f"Classes: {json.dumps(groups, ensure_ascii=False)}", "", set_rep.to_markdown(),
              *[r.to_markdown() for r in reports.values()]]
        (d / "report.md").write_text("\n".join(md), encoding="utf-8")
        files += [OutputFile(d / "report.json", "report", "application/json"),
                  OutputFile(d / "report.md", "report", "text/markdown")]
        ctx.meta["kind"] = "spritesheet"
        ex = ctx.meta.setdefault("extra", {})
        ex["validation"] = {**set_rep.summary(), "ok_all": ok,
                            "frames_failed": {k: r.summary()["failed"] for k, r in reports.items() if not r.ok},
                            "pose_set": {c.id: c.ok for c in set_checks}}
        ex["spec"] = spec.model_dump(mode="json")
        ex["pixel"] = {"palette_group": group, "prefix": p.prefix, "files": names, "classes": p.classes,
                       "labels": p.labels, "mode": p.mode, "tags": tags, "quantized": changes, "cyclic": p.cyclic,
                       "body": p.body.model_dump(mode="json") if p.body else None,
                       "palette": "fallback" if palette.fallback else "project"}
        ex["sheet"] = {k: meta[k] for k in ("frame_size", "count", "columns", "rows", "width", "height", "pivot")}
        ctx.log("poses: " + (tr("validators OK") if ok else tr("validators FAILED: ")
                             + ", ".join(c.id for c in set_checks if not c.ok)
                             + ((tr("; frames: ") + ", ".join(k for k, r in reports.items() if not r.ok))
                                if any(not r.ok for r in reports.values()) else "")))
        return files


# ---------------------------------------------------------------- pixel.slice

class SliceParams(PipelineParams):
    slice: dict[str, Any] = Field(..., description="slicing JSON {\"format\": \"asset-forge-slice/1\", \"source_size\", "
                                                   "\"background\", \"parts\": [{\"name\", \"file_name\", \"spec\", "
                                                   "\"palette_group\", \"rect\", \"polygon\", \"erase\", \"target\", \"mask\", "
                                                   "\"clear\", \"colors\"}]} (see forge_pixel.slice)")
    preview_scale: int = Field(10, ge=1, le=16, description="part preview enlargement")


class SliceParts(Pipeline):
    """Writes, per version:
        <file_name of each part>   part    — each part on the exact canvas of its spec (16 PPU)
        sprite.png                 primary — the first part (the one the asset represents)
        source.<ext>               source  — the input image unchanged (e.g. the raw AI generation)
        slice.json                 source  — the slicing JSON used
        overlay.png                preview — the background-less source with rectangles, polygons, erased areas and grid
        preview.png                preview — the enlarged parts
        report.json / .md          report  — validators of each part
    The parts' `mask` accepts a file or an asset (slug@vNNN; uses the primary PNG)."""

    id = "pixel.slice"
    title = "Slice image into parts"
    description = ("Cuts parts out of a whole image (e.g. the entire AI-generated character) from a slicing JSON "
                   "(rectangle/polygon in the source, box on the canvas, silhouette mask, erased areas) and fits "
                   "each one to the spec: cell by the mode of the colors already quantized to the locked palette, "
                   "crop to the safe area, 1 px outline and validators. Keeps the input image as the source. "
                   "Deterministic.")
    resources = {"cpu"}
    kind = "sprite"
    Params = SliceParams
    requires_input = True

    def default_slug(self, params: SliceParams) -> str:  # type: ignore[override]
        parts = params.slice.get("parts") or [{}]
        fn = parts[0].get("file_name")
        return Path(fn).stem if fn else "pixel slice"

    def run(self, ctx: Context, p: SliceParams) -> list[OutputFile]:
        import shutil

        from forge_core.runner import resolve_input

        from .slice import SliceSpec, overlay, slice_image

        files_in = ctx.input_files("primary") or ctx.input_files()
        imgs = [f for f in files_in if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp")]
        if not imgs:
            raise ValueError(tr("pixel.slice needs an image input_asset (the whole image to slice)"))
        sl = SliceSpec.model_validate(p.slice)
        specs = load_specs(ctx.project)
        palette = load_palette(ctx.project)
        masks: dict[str, Image.Image] = {}
        for part in sl.parts:
            if part.mask and part.mask not in masks:
                av, path = resolve_input(ctx.project, part.mask)
                if av is not None:
                    fs = ctx.project.store.files_of(av, "primary") or ctx.project.store.files_of(av)
                    path = next(f for f in fs if f.suffix.lower() == ".png")
                with Image.open(path) as im:
                    masks[part.mask] = im.convert("RGBA")
        with Image.open(imgs[0]) as src:
            src.load()
            ctx.progress(0.2, tr("slicing"))
            results = slice_image(src, sl, palette, specs, masks)
            ov = overlay(src, sl, 1)
        d = ctx.version_dir
        out: list[OutputFile] = []
        src_copy = d / ("source" + imgs[0].suffix.lower())
        shutil.copyfile(imgs[0], src_copy)
        (d / "slice.json").write_text(sl.model_dump_json(indent=1), encoding="utf-8")
        reports: dict[str, Report] = {}
        ctx.progress(0.6, tr("validating"))
        for i, r in enumerate(results):
            name = r.part.file_name or f"{r.part.name}.png"
            save_png(r.image, d / name)
            out.append(OutputFile(d / name, "part", "image/png"))
            if i == 0:
                save_png(r.image, d / "sprite.png")
                out.append(OutputFile(d / "sprite.png", "primary", "image/png"))
            reports[name] = validate(r.image, r.spec, palette, name=r.part.file_name, side=r.part.side,
                                     palette_group=r.group, material=r.part.material, tags=r.part.tags)
        out += [OutputFile(src_copy, "source", "image/png" if src_copy.suffix == ".png" else "image/jpeg"),
                OutputFile(d / "slice.json", "source", "application/json")]
        ov.save(d / "overlay.png")
        out.append(OutputFile(d / "overlay.png", "preview", "image/png"))
        tiles = [zoom_preview(r.image, r.spec, scale=p.preview_scale) for r in results]
        prev = Image.new("RGB", (sum(t.width + 8 for t in tiles), max(t.height for t in tiles)), (0x1a, 0x18, 0x30))
        x = 0
        for t in tiles:
            prev.paste(t, (x, 0))
            x += t.width + 8
        prev.save(d / "preview.png", format="PNG")
        out.append(OutputFile(d / "preview.png", "preview", "image/png"))
        ok = all(r.ok for r in reports.values())
        rep_json = {"ok": ok, **{k: r.model_dump(mode="json") for k, r in reports.items()}}
        (d / "report.json").write_text(json.dumps(rep_json, ensure_ascii=False, indent=1), encoding="utf-8")
        (d / "report.md").write_text(tr("# Validation report — slicer (Asset Forge Pixel)\n\n")
                                     + "\n".join(r.to_markdown() for r in reports.values()), encoding="utf-8")
        out += [OutputFile(d / "report.json", "report", "application/json"),
                OutputFile(d / "report.md", "report", "text/markdown")]
        first = results[0]
        first_name = first.part.file_name or f"{first.part.name}.png"
        ctx.meta["kind"] = first.spec.kind
        ex = ctx.meta.setdefault("extra", {})
        ex["validation"] = reports[first_name].summary()
        ex["validation"]["ok_all"] = ok
        ex["spec"] = first.spec.model_dump(mode="json")
        ex["pixel"] = {"side": first.part.side, "palette_group": first.group, "file_name": first.part.file_name,
                       "material": first.part.material, "tags": first.part.tags,
                       "palette": "fallback" if palette.fallback else "project", "source": imgs[0].name,
                       "parts": [r.part.file_name or r.part.name for r in results]}
        for name, r in reports.items():
            ctx.log(f"{name}: " + (tr("validators OK") if r.ok else "REPROVOU: " + ", ".join(c.id for c in r.failed if c.elim)))
        return out


# ---------------------------------------------------------------- pixel.parallax

class ParallaxParams(PipelineParams):
    map: dict[str, Any] | None = Field(None, description="layer pixel map (outline.auto=false); empty = the input_asset's PNG")
    spec: str | dict[str, Any] | None = Field(None, description="\"parallax\" (opaque) or \"parallax_open\" (binary "
                                                                "transparency); empty = deduced from the name (bg_*_far = "
                                                                "opaque)")
    borrow_groups: list[str] = Field(default_factory=list, description="groups of the locked palette whose colors the layer may use "
                                                                       "besides the core (there is no background group)")
    palette_group: str | None = Field(None, description="name of the proposed group (e.g. fundo/castelo); empty = from the name")
    file_name: str | None = Field(None, description="final name in the game, e.g. bg_castelo_far_v01.png")
    tags: list[str] | None = Field(None, description="color tags (castle allows crimson; light/fire allow gold)")
    solid_assets: list[str] = Field(default_factory=list, description="solid tiles of the gameplay plane (refs) for "
                                                                      "check_parallax_stack")
    stack_assets: list[str] = Field(default_factory=list, description="FARTHER layers of the same stack (refs, from the farthest "
                                                                      "to the nearest)")
    wall_assets: list[str] = Field(default_factory=list, description="background walls (refs), informational only")


class ParallaxLayer(Pipeline):
    """Writes, per version:
        sprite.png         primary — the 640x360 layer (not enlarged; 16 PPU)
        pixelmap.json      source  — the editable map (when it came from `map`)
        preview.png        preview — the layer repeated 2x horizontally (marks on the seam) and, with
                                     stack_assets, the stack composed up to this layer
        report.json / .md  report  — spec validators + check_tileable_x + check_parallax_stack
    """

    id = "pixel.parallax"
    title = "Parallax layer"
    description = ("Publishes a parallax background layer (640x360, repeats in x) drawn by hand or procedurally: "
                   "locked palette (core + borrowed groups), binary alpha, horizontal seam and the stack against the "
                   "solid tiles (each layer darker and lower in contrast than the gameplay plane; distant < nearer).")
    resources = {"cpu"}
    kind = "sprite"
    Params = ParallaxParams
    accepts_input = True

    def default_slug(self, params: ParallaxParams) -> str:  # type: ignore[override]
        return Path(params.file_name).stem if params.file_name else "parallax layer"

    def _png(self, ctx: Context, ref: str) -> Image.Image:
        from .api import _resolve_file

        _, path = _resolve_file(ctx.project, ref)
        with Image.open(path) as im:
            return im.convert("RGBA")

    def run(self, ctx: Context, p: ParallaxParams) -> list[OutputFile]:
        import re

        from .parallax import composite, seam_marks, stack_vertical, tile_x
        from .spec import spec_name_for_file
        from .validators import check_parallax_stack, check_tileable_x

        pm = None
        if p.map is not None:
            pm = pmod.parse(p.map)
            img = pmod.render(pm, outline=False)
        else:
            prim = ctx.input_files("primary") or ctx.input_files()
            pngs = [f for f in prim if f.suffix.lower() == ".png"]
            if not pngs:
                raise ValueError(tr("pixel.parallax needs `map` or an input_asset with a PNG"))
            with Image.open(pngs[0]) as im:
                img = im.convert("RGBA")
            pm = pmod.from_image(img)
        spec_ref = p.spec or (spec_name_for_file(p.file_name) if p.file_name else None) or "parallax"
        spec, palette = _resolve(ctx, spec_ref, None)
        m = re.match(r"^bg_([a-z0-9]+)_", p.file_name or "")
        group = p.palette_group or ("fundo/" + m.group(1) if m else "fundo")
        if not palette.fallback:
            missing = [g for g in p.borrow_groups if g not in palette.groups]
            if missing:
                raise ValueError(tr("unknown palette groups: {missing}", missing=missing))
            cols = sorted({c for g in p.borrow_groups for c in palette.groups[g]})
            palette = palette.model_copy(update={"groups": {**palette.groups, group: cols}})
        ctx.progress(0.4, tr("validating"))
        report = validate(img, spec, palette, name=p.file_name, palette_group=group if not palette.fallback else None,
                          tags=list(p.tags or []))
        checks = list(report.checks)
        checks.append(check_tileable_x(img, spec.tile_tolerance))
        stack = [self._png(ctx, r) for r in p.stack_assets]
        if p.solid_assets:
            solids = [self._png(ctx, r) for r in p.solid_assets]
            walls = [self._png(ctx, r) for r in p.wall_assets] or None
            names = [tr("layer {i}", i=i) for i in range(len(stack))] + [Path(p.file_name or tr("this")).stem]
            checks.append(check_parallax_stack(dict(zip(names, [*stack, img])), solids, walls))
        report = Report.build(checks, spec=spec.name, kind=spec.kind, file=p.file_name, canvas=img.size)
        d = ctx.version_dir
        files: list[OutputFile] = []
        save_png(img, d / "sprite.png")
        files.append(OutputFile(d / "sprite.png", "primary", "image/png"))
        (d / "pixelmap.json").write_text(pm.to_json(), encoding="utf-8")
        files.append(OutputFile(d / "pixelmap.json", "source", "application/json"))
        prev = [seam_marks(composite([tile_x(img, 2)], background="#0b0a12"), [img.width])]
        if stack:
            prev.append(composite([*stack, img]))
        stack_vertical(prev).convert("RGB").save(d / "preview.png", format="PNG")
        files.append(OutputFile(d / "preview.png", "preview", "image/png"))
        (d / "report.json").write_text(json.dumps({"ok": report.ok, "primary": report.model_dump(mode="json")},
                                                  ensure_ascii=False, indent=1), encoding="utf-8")
        (d / "report.md").write_text(tr("# Validation report — parallax (Asset Forge Pixel)\n\n") + report.to_markdown(),
                                     encoding="utf-8")
        files += [OutputFile(d / "report.json", "report", "application/json"),
                  OutputFile(d / "report.md", "report", "text/markdown")]
        ctx.meta["kind"] = spec.kind
        ex = ctx.meta.setdefault("extra", {})
        ex["validation"] = report.summary()
        st = report.get("parallax_stack")
        if st is not None:
            ex["parallax_stack"] = {k: st.data[k] for k in ("layers", "solid_limit", "margins") if k in st.data}
        ex["spec"] = spec.model_dump(mode="json")
        ex["pixel"] = {"palette_group": group, "borrow_groups": p.borrow_groups, "file_name": p.file_name,
                       "tags": list(p.tags or []), "palette": "fallback" if palette.fallback else "project"}
        ctx.log(tr("validators OK") if report.ok else tr("validators FAILED: ")
                + ", ".join(c.id for c in report.failed if c.elim))
        return files


PIPELINES: list[Pipeline] = [PixelMapToSprite(), FitToSpec(), AutotileTiles(), PoseSet(), SliceParts(),
                             ParallaxLayer()]
