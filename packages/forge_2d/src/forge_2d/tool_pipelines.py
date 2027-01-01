"""2D tools without AI: contact sheets to compare options and change of one range of colors."""
from __future__ import annotations

from typing import Literal

import numpy as np
from PIL import Image
from pydantic import Field

from forge_core.i18n import tr
from forge_core import OutputFile, Pipeline, PipelineParams
from forge_core.pipeline import Context
from forge_core.runner import resolve_input

from .pipelines import _input_image, _open
from .recolor import ColorRange, recolor, show_mask
from .sheets import sheet

IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
MAX_TILES = 64


class ContactSheetParams(PipelineParams):
    assets: list[str] = Field(default_factory=list, description='what to compare: assets ("slug", "slug@v002") or image files; 3D models show their preview')
    versions_of: str | None = Field(None, description="instead of a list: every version of this asset")
    labels: list[str] = Field(default_factory=list, description="text over each one, in the same order (default: its name)")
    columns: int = Field(0, ge=0, le=16, description="0 = automatic")
    cell: int = Field(512, ge=96, le=1024, description="size of each picture in pixels")
    theme: Literal["light", "dark"] = "light"
    numbers: bool = Field(True, description="number the options, so one can be chosen by its number")


class ContactSheet(Pipeline):
    id = "2d.contact_sheet"
    title = "Contact sheet"
    description = ("One picture with several options side by side, numbered and labeled: concepts, seeds, versions, 3D previews. To show "
                   "them to someone and choose. No AI, takes a second.")
    resources = {"cpu"}
    Params = ContactSheetParams

    def default_slug(self, params: ContactSheetParams) -> str:
        return "contact sheet"

    def run(self, ctx: Context, p: ContactSheetParams) -> list[OutputFile]:
        store = ctx.project.store
        refs = list(p.assets)
        if p.versions_of:
            slug = p.versions_of.split("@")[0]
            refs += [f"{slug}@v{n:03d}" for n in store.version_numbers(slug)]
        if not refs:
            raise ValueError(tr("say what to compare: assets or versions_of"))
        if len(refs) > MAX_TILES:
            raise ValueError(tr("at most {n} pictures fit in one sheet", n=MAX_TILES))
        tiles, used = [], []
        for i, ref in enumerate(refs):
            ctx.check_cancelled()
            av, path = resolve_input(ctx.project, ref)
            if av is not None:
                used.append(av.ref)
                label = f"{av.name or av.slug} v{av.version}"
                pv = av.preview() if av.kind != "sprite" else av.primary()
                path = store.file_path(av, pv) if pv else next((f for f in store.files_of(av) if f.suffix.lower() in IMAGES), None)
                image = _open(path) if path else self._model(store.files_of(av, "primary"), av.ref)
            else:
                label, image = path.stem, _open(path)
            tiles.append((p.labels[i] if i < len(p.labels) and p.labels[i] else label, image))
        out = ctx.version_dir / "image.png"
        sheet(tiles, p.columns, p.cell, p.theme, p.numbers).save(out)
        ctx.meta["kind"] = "image"
        ctx.meta["extra"] = {"uses": used, "contact_sheet": [t for t, _ in tiles]}
        return [OutputFile(out, "primary", "image/png")]

    @staticmethod
    def _model(files, ref: str) -> Image.Image:
        """A model made before previews existed."""
        model = next((f for f in files if f.suffix.lower() in (".glb", ".gltf", ".obj", ".stl", ".ply")), None)
        if model is None:
            raise ValueError(tr("{ref} has no picture", ref=ref))
        from forge_3d import geometry as g

        return g.preview_sheet(g.load_mesh(model))


class RecolorParams(PipelineParams):
    range: ColorRange
    region: tuple[float, float, float, float] | None = Field(None, description="only inside this rectangle: left, top, right, bottom, from 0 to 1")
    preview_only: bool = Field(False, description="do not change anything: the result is a picture with the affected area in pink")


class Recolor(Pipeline):
    id = "2d.recolor"
    title = "Change a color"
    description = ("Turns one range of colors of a picture into another color or into gray, keeping light and shadow: team colors, variants "
                   "of an item, a part that came in the wrong color. Exact and repeatable, unlike editing by instruction. Try preview_only "
                   "first. No AI.")
    resources = {"cpu"}
    requires_input = True
    same_asset = True
    Params = RecolorParams

    def edits_input(self, params: RecolorParams) -> bool:
        return not params.preview_only

    def default_slug(self, params: RecolorParams) -> str:
        return "color preview"

    def run(self, ctx: Context, p: RecolorParams) -> list[OutputFile]:
        image = np.asarray(_input_image(ctx).convert("RGBA"))
        h, w = image.shape[:2]
        only = None
        if p.region:
            x0, y0, x1, y1 = p.region
            only = np.zeros((h, w), np.float32)
            only[round(y0 * h):round(y1 * h), round(x0 * w):round(x1 * w)] = 1
        new, mask = recolor(image, p.range, only)
        seen = image[..., 3] > 8
        changed = float(mask[seen].mean()) if seen.any() else 0.0
        ctx.log(tr("{pct}% of the picture is in the range", pct=round(100 * changed, 1)))
        if changed < 0.0002:
            raise ValueError(tr("no part of the picture has that color: widen the range (hue, tolerance, minimum saturation)"))
        sprite = ctx.input is not None and ctx.input.kind == "sprite" and not p.preview_only
        out = ctx.version_dir / ("sprite.png" if sprite else "image.png")
        Image.fromarray(show_mask(image, mask) if p.preview_only else new).save(out)
        ctx.meta["kind"] = "sprite" if sprite else "image"
        extra = dict(ctx.input.extra or {}) if sprite else {}
        ctx.meta["extra"] = {**{k: v for k, v in extra.items() if k == "pixel"}, "recolor": {"changed_pct": round(100 * changed, 2)}}
        return [OutputFile(out, "primary", "image/png")]


TOOL_PIPELINES: list[Pipeline] = [ContactSheet(), Recolor()]
