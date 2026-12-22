"""2D importers: Aseprite, animated GIF/APNG/WebP, sprite sheets (grid, auto, JSON), images in non-web
formats (BMP, TIFF, TGA, PSD, ICO...) and ZIP of frames.

All write the same thing the 2D pipelines write (animation: animation.json + frames/ + sheet.png + preview.gif), so the
viewer, frame editor and exporters work on the imported asset without any difference.
"""
from __future__ import annotations

import json
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageSequence
from pydantic import BaseModel, ConfigDict, Field

from forge_core.i18n import tr
from forge_core import ImportContext, Importer, NotApplicable, OutputFile

from . import spritesheet as ss
from .animation import Animation
from .aseprite import AsepriteError, read_aseprite

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}                       # the UI reads it directly: raw copy
CONVERT_EXTS = {".bmp", ".tif", ".tiff", ".tga", ".ico", ".psd", ".dds", ".gif", ".ppm", ".pgm", ".pbm", ".jfif",
                ".jpe", ".pcx", ".icns", ".avif"}                    # converted to PNG
ANIMATED_EXTS = {".gif", ".apng", ".png", ".webp"}
MAX_FRAMES = 2000


def _fps_of(durations: list[int]) -> int:
    ds = sorted(d for d in durations if d > 0) or [100]
    return max(1, min(60, round(1000 / ds[len(ds) // 2])))


def _save_animation(ctx: ImportContext, frames: list[Image.Image], durations: list[int], *, loop: bool = True,
                    tags: list[dict[str, Any]] | None = None, source: Path | None = None,
                    source_role_name: str | None = None, extra: dict[str, Any] | None = None,
                    anchor: str = "none", slices: list[dict[str, Any]] | None = None) -> list[OutputFile]:
    if not frames:
        raise ValueError(tr("the file has no frames"))
    if len(frames) > MAX_FRAMES:
        raise ValueError(tr("too many frames ({count} > {MAX_FRAMES})", count=len(frames), MAX_FRAMES=MAX_FRAMES))
    size = frames[0].size
    if any(f.size != size for f in frames):
        frames = ss.uniform_canvas(frames, "bottom" if anchor == "bottom" else "center")
    meta: dict[str, Any] = {"source": ctx.src.name, "anchor": anchor, "method": "import"}
    if tags:
        meta["tags"] = tags
    if slices:
        meta["slices"] = slices
    anim = Animation(frames, _fps_of(durations), loop, durations, meta)
    outs = anim.save(ctx.version_dir)
    if source is not None:
        keep = ctx.version_dir / (source_role_name or ("source" + source.suffix.lower()))
        shutil.copyfile(source, keep)
        outs.append(OutputFile(keep, "source"))
    ctx.meta["kind"] = "animation"
    ctx.extra().update({"frames": len(frames), "size": list(frames[0].size), **(extra or {})})
    return outs


# ---------------------------------------------------------------- Aseprite

class AsepriteOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_hidden: bool = Field(False, description="include hidden layers in the composition")
    tag: str | None = Field(None, description="import only the frames of this tag")
    layers: list[str] | None = Field(None, description="import only these layers (names)")


class AsepriteImporter(Importer):
    id = "2d.aseprite"
    title = "Aseprite (.aseprite / .ase)"
    description = ("Reads the Aseprite file (RGBA, grayscale or indexed; layers, groups, opacity, blend modes, "
                   "linked cels, durations and tags). Becomes an animation (or an image, if it has 1 frame); the "
                   "original file is kept as the source.")
    exts = {".aseprite", ".ase"}
    kind = "animation"
    Options = AsepriteOptions

    def run(self, ctx: ImportContext) -> list[OutputFile]:
        o = AsepriteOptions.model_validate(ctx.options or {})
        try:
            ase = read_aseprite(ctx.src)
        except (AsepriteError, ValueError) as e:
            raise ValueError(tr("invalid Aseprite file: {e}", e=e)) from e
        only = None
        if o.layers:
            names = set(o.layers)
            only = {i for i, ly in enumerate(ase.layers) if ly.name in names}
            if not only:
                raise ValueError(tr("no layer with these names: {names} (available: {layers})", names=sorted(names), layers=[ly.name for ly in ase.layers]))
        idx = list(range(len(ase.frames)))
        tags = [{"name": t.name, "from": t.from_, "to": t.to, "direction": t.direction, "repeat": t.repeat}
                for t in ase.tags]
        if o.tag:
            t = next((t for t in tags if t["name"] == o.tag), None)
            if t is None:
                raise ValueError(tr("tag not found: {tag} (available: {tags})", tag=o.tag, tags=[t['name'] for t in tags]))
            idx = list(range(t["from"], t["to"] + 1))
            tags = [{**t, "from": 0, "to": len(idx) - 1}]
        frames = [ase.render_frame(i, include_hidden=o.include_hidden, only_layers=only) for i in idx]
        durations = [ase.durations[i] for i in idx]
        info = {"aseprite": {"size": [ase.width, ase.height], "color_depth": ase.color_depth,
                             "layers": [{"name": ly.name, "visible": ly.visible, "blend": ly.blend, "opacity": ly.opacity,
                                         "group": ly.type == 1} for ly in ase.layers],
                             "tags": tags, "slices": ase.slices, "skipped": ase.skipped,
                             "palette": [f"#{r:02x}{g:02x}{b:02x}" for r, g, b, _a in ase.palette[:256]]}}
        if len(frames) == 1:
            ctx.meta["kind"] = "image"
            img = ctx.version_dir / "image.png"
            frames[0].save(img)
            keep = ctx.version_dir / "source.aseprite"
            shutil.copyfile(ctx.src, keep)
            ctx.extra().update(info)
            return [OutputFile(img, "primary", "image/png"), OutputFile(keep, "source")]
        loop = not (len(tags) == 1 and tags[0]["direction"] == "forward" and tags[0].get("repeat") == 1)
        return _save_animation(ctx, frames, durations, loop=loop, tags=tags, source=ctx.src,
                               source_role_name="source.aseprite", extra=info, anchor="none", slices=ase.slices)


# ---------------------------------------------------------------- animated GIF / APNG / WebP

class AnimatedImageImporter(Importer):
    id = "2d.animated_image"
    title = "Animated GIF / APNG / WebP"
    description = "Extracts the frames (with each one's duration) from an animated image and creates a sprite animation."
    exts = ANIMATED_EXTS
    kind = "animation"
    priority = 10

    def run(self, ctx: ImportContext) -> list[OutputFile]:
        try:
            im = Image.open(ctx.src)
        except Exception as e:
            raise NotApplicable() from e
        if getattr(im, "n_frames", 1) <= 1:
            raise NotApplicable()
        frames, durations = [], []
        for fr in ImageSequence.Iterator(im):
            frames.append(fr.convert("RGBA"))
            durations.append(int(fr.info.get("duration", 100)) or 100)
        loop = im.info.get("loop", 0) != 1
        return _save_animation(ctx, frames, durations, loop=loop, source=ctx.src,
                               source_role_name="source" + ctx.src.suffix.lower())


# ---------------------------------------------------------------- images in non-web formats

class ImageConvertImporter(Importer):
    id = "2d.image_convert"
    title = "Image (BMP, TIFF, TGA, PSD, ICO, DDS…)"
    description = "Converts to PNG (the UI only reads PNG/JPG/WebP) and keeps the original as the source."
    exts = CONVERT_EXTS
    kind = "image"
    priority = 5

    def run(self, ctx: ImportContext) -> list[OutputFile]:
        try:
            im = Image.open(ctx.src)
            im.load()
        except Exception as e:
            raise ValueError(tr("could not open the image ({suffix}): {e}", suffix=ctx.src.suffix, e=e)) from e
        out = ctx.version_dir / "image.png"
        im.convert("RGBA").save(out)
        keep = ctx.version_dir / ("source" + ctx.src.suffix.lower())
        shutil.copyfile(ctx.src, keep)
        ctx.extra().update({"original_format": (im.format or ctx.src.suffix.lstrip(".")).upper(), "size": list(im.size)})
        return [OutputFile(out, "primary", "image/png"), OutputFile(keep, "source")]


# ---------------------------------------------------------------- sprite sheet

class SheetOptions(BaseModel):
    """Any of these fields being present enables import as a sprite sheet."""

    model_config = ConfigDict(extra="forbid")

    mode: str | None = Field(None, description="grid | auto | descriptor | rects (default: based on what is provided)")
    columns: int | None = Field(None, ge=1, le=1024)
    rows: int | None = Field(None, ge=1, le=1024)
    cell_width: int | None = Field(None, ge=1)
    cell_height: int | None = Field(None, ge=1)
    margin_x: int = Field(0, ge=0)
    margin_y: int = Field(0, ge=0)
    spacing_x: int = Field(0, ge=0)
    spacing_y: int = Field(0, ge=0)
    margin: int | None = Field(None, ge=0, description="shortcut: margin_x = margin_y")
    spacing: int | None = Field(None, ge=0, description="shortcut: spacing_x = spacing_y")
    skip_empty: bool = Field(True, description="skip empty (transparent) cells")
    count: int | None = Field(None, ge=1, description="use only the first N frames")
    fps: int | None = Field(None, ge=1, le=60)
    loop: bool = True
    anchor: str = Field("center", description="center | bottom: how to align crops of different sizes (mode=auto)")
    merge_gap: int = Field(0, ge=0, le=64, description="mode=auto: merges islands separated by up to N px")
    min_area: int = Field(4, ge=1, description="mode=auto: ignores islands with fewer pixels than this")
    rects: list[list[int]] | None = Field(None, description="mode=rects: [[x, y, w, h], ...]")
    descriptor: dict[str, Any] | None = Field(None, description="Aseprite/TexturePacker JSON (contents)")
    descriptor_file: str | None = Field(None, description="path of the Aseprite/TexturePacker JSON")
    auto_descriptor: bool = Field(True, description="use the <name>.json next to the image, if it exists")


_SHEET_KEYS = {"mode", "columns", "rows", "cell_width", "cell_height", "rects", "descriptor", "descriptor_file"}


class SpriteSheetImporter(Importer):
    id = "2d.spritesheet"
    title = "Sprite sheet (PNG grid)"
    description = ("PNG/WebP/JPG with several sprites: slices by grid (columns/rows or cell size, margin and "
                   "spacing), by automatic island detection, by rectangles or by the Aseprite/TexturePacker JSON "
                   "next to it, and creates an animation. For individual slices use the Slice tab (2d.slice "
                   "pipeline).")
    exts = IMAGE_EXTS | {".gif", ".bmp", ".tga", ".tif", ".tiff"}
    kind = "animation"
    priority = 20
    Options = SheetOptions

    def run(self, ctx: ImportContext) -> list[OutputFile]:
        raw = dict(ctx.options or {})
        unknown = set(raw) - set(SheetOptions.model_fields)
        if unknown:
            raise ValueError(tr("unknown sprite sheet options: {unknown} (valid: {model_fields})", unknown=sorted(unknown), model_fields=sorted(SheetOptions.model_fields)))
        sibling = None
        if not (_SHEET_KEYS & raw.keys()):
            cand = ctx.src.with_suffix(".json")
            if raw.get("auto_descriptor", True) and cand.is_file():
                sibling = cand
            else:
                raise NotApplicable()
        o = SheetOptions.model_validate(raw)
        if o.margin is not None:
            o.margin_x = o.margin_y = o.margin
        if o.spacing is not None:
            o.spacing_x = o.spacing_y = o.spacing
        sheet = Image.open(ctx.src)
        sheet.load()
        sheet = sheet.convert("RGBA")

        desc: ss.Descriptor | None = None
        if o.descriptor is not None or o.descriptor_file or sibling or o.mode == "descriptor":
            data = o.descriptor
            if data is None:
                f = Path(o.descriptor_file) if o.descriptor_file else sibling
                if f is None or not f.is_file():
                    raise ValueError(tr("mode=descriptor without `descriptor`/`descriptor_file`"))
                data = json.loads(f.read_text(encoding="utf-8-sig"))
            try:
                desc = ss.parse_descriptor(data)
            except ValueError as e:
                if sibling is not None and o.descriptor is None and not o.descriptor_file and o.mode != "descriptor":
                    raise NotApplicable() from e   # any JSON next to the image: not a descriptor
                raise
        tags: list[dict[str, Any]] = []
        durations: list[int] = []
        info: dict[str, Any]
        if desc is not None:
            frames = ss.descriptor_frames(sheet, desc)
            durations = [f.duration or 0 for f in desc.frames]
            tags = desc.tags
            info = {"sheet": {"mode": "descriptor", "app": desc.app, "frames": len(frames)}}
        else:
            mode = o.mode or ("rects" if o.rects else "auto" if o.columns is None and o.cell_width is None else "grid")
            if mode == "rects":
                if not o.rects:
                    raise ValueError(tr("mode=rects needs `rects`"))
                rects = [tuple(int(v) for v in r) for r in o.rects]   # type: ignore[misc]
            elif mode == "auto":
                rects = ss.detect_sprites(sheet, o.min_area, o.merge_gap)
            elif mode == "grid":
                g = ss.GridSpec(columns=o.columns, rows=o.rows, cell_width=o.cell_width, cell_height=o.cell_height,
                                margin_x=o.margin_x, margin_y=o.margin_y, spacing_x=o.spacing_x, spacing_y=o.spacing_y) \
                    if (o.columns or o.cell_width) and (o.rows or o.cell_height) else _grid_fallback(sheet, o)
                rects = ss.grid_cells(sheet.size, g)
            else:
                raise ValueError(tr("invalid mode: {mode}", mode=mode))
            if o.skip_empty:
                mask = ss.content_mask(sheet)
                rects = [r for r in rects if not ss.is_empty(mask, r)]
            if not rects:
                raise ValueError(tr("the sheet yielded no frames (check the grid; empty cells are skipped)"))
            frames = ss.crop_frames(sheet, rects)
            info = {"sheet": {"mode": mode, "rects": [list(r) for r in rects]}}
        if o.count:
            frames = frames[: o.count]
            durations = durations[: o.count]
        fps = o.fps or 10
        if not any(durations) or len(durations) != len(frames):
            durations = [round(1000 / fps)] * len(frames)
        else:
            durations = [d or round(1000 / fps) for d in durations]
        return _save_animation(ctx, frames, durations, loop=o.loop, tags=tags, source=ctx.src,
                               source_role_name="source" + ctx.src.suffix.lower(), extra=info,
                               anchor="bottom" if o.anchor == "bottom" else "none")


def _grid_fallback(sheet: Image.Image, o: SheetOptions) -> ss.GridSpec:
    """Only one half of the given grid (e.g. only `columns`): the other comes from automatic detection."""
    det = ss.detect_grid(sheet).get("grid")
    if not det:
        raise ValueError(tr("provide columns/rows or cell_width/cell_height"))
    d = {k: v for k, v in det.items()}
    cols = o.columns or (None if o.cell_width else d["columns"])
    rows = o.rows or (None if o.cell_height else d["rows"])
    return ss.GridSpec(columns=cols, rows=rows, cell_width=o.cell_width, cell_height=o.cell_height,
                       margin_x=o.margin_x, margin_y=o.margin_y, spacing_x=o.spacing_x, spacing_y=o.spacing_y)


# ---------------------------------------------------------------- ZIP

class ZipOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fps: int = Field(10, ge=1, le=60)
    loop: bool = True


class ZipFramesImporter(Importer):
    id = "2d.zip_frames"
    title = "ZIP of frames or sheet + JSON"
    description = ("ZIP with a PNG sequence (natural order: walk_2 before walk_10) becomes an animation; ZIP with a "
                   "sheet + Aseprite/TexturePacker JSON becomes an animation via the descriptor; an .aseprite inside "
                   "the ZIP is read.")
    exts = {".zip"}
    kind = "animation"
    Options = ZipOptions

    def run(self, ctx: ImportContext) -> list[OutputFile]:
        o = ZipOptions.model_validate({k: v for k, v in (ctx.options or {}).items() if k in ZipOptions.model_fields})
        try:
            zf = zipfile.ZipFile(ctx.src)
        except zipfile.BadZipFile as e:
            raise NotApplicable() from e
        with zf, tempfile.TemporaryDirectory() as td:
            root = Path(td)
            names = [n for n in zf.namelist() if not n.endswith("/") and "__MACOSX" not in n and not Path(n).name.startswith(".")]
            for n in names:   # safe extraction: only the file name, no paths
                (root / Path(n).name).write_bytes(zf.read(n))
            files = sorted((root / Path(n).name for n in names), key=lambda p: ss.natural_key(p.name))
            files = list(dict.fromkeys(files))
            ase = [f for f in files if f.suffix.lower() in (".aseprite", ".ase")]
            if ase:
                return AsepriteImporter().run(_sub(ctx, ase[0]))
            jsons = [f for f in files if f.suffix.lower() == ".json"]
            imgs = [f for f in files if f.suffix.lower() in IMAGE_EXTS | {".gif", ".bmp", ".tga"}]
            for j in jsons:
                try:
                    desc = ss.parse_descriptor(json.loads(j.read_text(encoding="utf-8-sig")))
                except ValueError:
                    continue
                img = next((f for f in imgs if desc.image and f.name == Path(desc.image).name), None) or \
                    next((f for f in imgs if f.stem == j.stem), None) or (imgs[0] if len(imgs) == 1 else None)
                if img is None:
                    continue
                sub = _sub(ctx, img, {"descriptor": json.loads(j.read_text(encoding="utf-8-sig")), "fps": o.fps, "loop": o.loop})
                return SpriteSheetImporter().run(sub)
            if not imgs:
                raise ValueError(tr("the ZIP has no images, sheet+JSON or .aseprite"))
            frames = [Image.open(f).convert("RGBA") for f in imgs]
            for fr in frames:
                fr.load()
            return _save_animation(ctx, frames, [round(1000 / o.fps)] * len(frames), loop=o.loop, source=ctx.src,
                                   source_role_name="source.zip", extra={"frames_from": [f.name for f in imgs]})


def _sub(ctx: ImportContext, src: Path, options: dict[str, Any] | None = None) -> ImportContext:
    """Context for a file extracted from the ZIP (still in the temp folder), writing to the same version."""
    return ImportContext(project=ctx.project, src=src, version_dir=ctx.version_dir, slug=ctx.slug, version=ctx.version,
                         name=ctx.name, options=options or {}, meta=ctx.meta)


from .layered import KritaImporter, PixeloramaImporter  # noqa: E402  (uses _save_animation from here)

IMPORTERS: list[Importer] = [AsepriteImporter(), AnimatedImageImporter(), ImageConvertImporter(), SpriteSheetImporter(),
                             ZipFramesImporter(), PixeloramaImporter(), KritaImporter()]
