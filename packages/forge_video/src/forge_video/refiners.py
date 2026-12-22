"""Video refiner: the critic sees 8 frames across the clip."""
from __future__ import annotations

from PIL import Image

from forge_core.i18n import tr
from forge_core.refine import Action, ActionSpec, Brief, Preview, PreviewContext, Refiner, preview_from_image

from . import ff


class ClipRefiner(Refiner):
    id = "video.clip"
    title = "Video clip"
    description = "Short video refined until the action and the look meet the brief (review by frames over time)."
    default_criteria = [
        "The requested action happens clearly and in the right order",
        "Characters and objects keep their identity (no deforming or changing appearance)",
        "Natural motion, no jitter, extra limbs or objects appearing out of nowhere",
        "Framing and style consistent with the brief",
    ]

    def initial_action(self, brief: Brief) -> Action:
        if brief.references:
            return Action(pipeline="video.animate", params={"input_asset": "$reference", "prompt": brief.prompt},
                          note=tr("animate the reference"))
        return Action(pipeline="video.generate", params={"prompt": brief.prompt}, note=tr("first clip from the text"))

    def actions(self) -> list[ActionSpec]:
        return [
            ActionSpec("video.generate", tr("generate again (more specific prompt about action and camera, another seed/engine)"),
                       tr("prompt in English: subject + action + camera; wan14 engine for more faithful motion")),
            ActionSpec("video.animate", tr("animate from an image (reference or a good frame)"), 'input_asset="$reference"'),
            ActionSpec("video.regen_segment", tr("only one segment is bad: redo between two times keeping the rest"),
                       tr("input_asset=\"$current\"; start/end in seconds; prompt of what should happen")),
            ActionSpec("video.extend", tr("the clip is good but ends too early"), tr("input_asset=\"$current\"; prompt of what comes next")),
            ActionSpec("video.edit", tr("assembly adjustments: trim, speed, loop, fades"), 'input_asset="$current"'),
        ]

    def previews(self, ctx: PreviewContext) -> list[Preview]:
        src = ctx.project.store.files_of(ctx.asset, "primary")[0]
        info = ff.probe(src)
        n = 8
        frames = [ff.frame_at(src, info.duration * (i + 0.5) / n) for i in range(n)]
        w = 320
        h = round(frames[0].height * w / frames[0].width)
        sheet = Image.new("RGB", (w * 4, h * 2))
        for i, f in enumerate(frames):
            sheet.paste(f.resize((w, h)), ((i % 4) * w, (i // 4) * h))
        label = tr("8 frames across {duration:.1f}s (left→right, top→bottom), {width}x{height}", duration=info.duration, width=info.width, height=info.height)
        return [preview_from_image(sheet, ctx, "frames.png", label)]

    def critic_guidance(self) -> str:
        return ("Evaluate continuity between the frames: character identity, anatomy, objects that vanish or appear. "
                "If only one part of the timeline fails, prefer video.regen_segment on that interval.")


REFINERS = [ClipRefiner()]
