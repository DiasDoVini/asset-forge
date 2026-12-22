"""2D refiner for advanced generation (loop generate → Claude reviews → adjust)."""
from __future__ import annotations

from PIL import Image

from forge_core.i18n import tr
from forge_core.refine import Action, ActionSpec, Brief, Preview, PreviewContext, Refiner, preview_from_image

from . import imaging


class AssetRefiner(Refiner):
    id = "2d.asset"
    title = "2D asset"
    description = "Sprite, icon, character or 2D item refined until it meets the brief (project style applied)."
    default_criteria = [
        "Meets what the brief asks for (content, pose, proportions)",
        "Follows the visual style of the project and the references",
        "Readable, clean silhouette, without artifacts, text or cut-off parts",
        "Clean transparent background when it is an object/character",
    ]

    def initial_action(self, brief: Brief) -> Action:
        asset_type = brief.params.get("asset_type", "object")
        if brief.references:
            return Action(pipeline="2d.image2d",
                          params={"input_asset": "$reference", "prompt": brief.prompt, "asset_type": asset_type},
                          note=tr("redraw the reference as an asset in the project style"))
        return Action(pipeline="2d.text2d", params={"prompt": brief.prompt, "asset_type": asset_type},
                      note=tr("first generation from the text"))

    def actions(self) -> list[ActionSpec]:
        return [
            ActionSpec("2d.text2d", tr("generate again from scratch (rewritten/more specific prompt, another seed or asset_type)"),
                       tr("English prompt describing only the content; new seed for variation")),
            ActionSpec("2d.image2d", tr("redraw from an image (reference or result) in the project style"),
                       tr("input_asset=\"$reference\" or \"$current\"; prompt with what to adjust")),
            ActionSpec("2d.edit", tr("fix something specific while keeping the rest (color, detail, pose of a part)"),
                       tr("input_asset=\"$current\"; short, precise instruction in English; reference_assets=\"$references\" helps with identity")),
            ActionSpec("2d.soul", tr("the project has a Creator Soul and the result is not in the collection's style"),
                       tr("content prompt; strategy restyle (default) or derive (more faithful); optional references=soul:<id>/<ref>")),
            ActionSpec("2d.remove_bg", tr("dirty background, halo or bad cutout"), tr("input_asset=\"$current\"; hard_edges=true for sprites")),
            ActionSpec("2d.enhance", tr("good result but small/blurry"), tr("input_asset=\"$current\"; method esrgan or seedvr2")),
            ActionSpec("2d.pixelize", tr("the brief asks for pixel art and the result is not pixel-perfect yet"),
                       tr("input_asset=\"$current\"; size in art pixels; optional outline")),
        ]

    def previews(self, ctx: PreviewContext) -> list[Preview]:
        store = ctx.project.store
        files = store.files_of(ctx.asset, "primary")
        img = Image.open(files[0]).convert("RGBA")
        out = [preview_from_image(img, ctx, "result.png", tr("result"))]
        if ctx.asset.kind == "sprite" or max(img.size) <= 256:
            out.append(preview_from_image(imaging.preview(img, 512), ctx, "result_zoom.png", tr("enlarged (nearest)")))
        return out

    def critic_guidance(self) -> str:
        return (tr("The previews show the final PNG over a gray background (transparency = gray). Check the cutout, "
                   "white halo, cut-off parts, deformed hands/face and consistency with the references. For pixel "
                   "art, judge legibility at native resolution. Edits (2d.edit) preserve the rest of the image; "
                   "regenerating (2d.text2d/2d.image2d) changes everything — use it when the composition is wrong."))


REFINERS = [AssetRefiner()]
