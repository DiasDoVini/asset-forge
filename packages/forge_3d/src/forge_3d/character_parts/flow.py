"""3d.character_parts: the whole way from a concept to a game character, one reviewable stage at a time.

A build is known by the name of its asset ("royal-knight"). Its state lives in ``.forge/characters/<name>.json`` of the
project: what was asked, and for every step the asset it made, from which inputs, and whether it was approved. Every run
goes on from there: it makes what is missing or out of date and stops where someone has to look (or never, in one go).
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import threading
import time
from pathlib import Path
from typing import Any, Literal

from forge_core import Context, OutputFile, Pipeline, PipelineParams
from forge_core.i18n import tr
from pydantic import BaseModel, ConfigDict, Field

from ..character import AnimationChoice
from ..generation import free_memory
from ..pipelines import derived_slug, jsonable
from . import prompts
from .assemble import CapeOptions, HeadFit, Placement, Slot
from .fit import SLOT_VIEW
from .previews import render_shots, strip

Status = Literal["pending", "review", "approved", "failed"]


# ---- what is asked -----------------------------------------------------------------------------------

class PartSpec(BaseModel):
    remove: list[str] = Field(default_factory=list, description='things to leave out of this part, named as in the picture ("crown", "cape")')
    notes: str | None = Field(None, description="extra instruction for the reference picture")
    asset: str | None = Field(None, description="use this existing asset instead of generating: a mesh, or an image to make it from")


class HeadSpec(PartSpec):
    model_config = ConfigDict(title="Head")
    portrait: str | None = Field(None, description="a close-up picture of the character (asset or file); more pixels for the face than the "
                                 "head of the full-body concept")


class BodySpec(PartSpec):
    model_config = ConfigDict(title="Body")
    outfit: str | None = Field(None, description="the clothes that stay on the body, in words (helps when a removed item hid part of them)")
    hair_up: bool = Field(False, description=(
        "for long hair: pin it up on the body reference, so it does not merge with the shoulders (the detailed head keeps the real hairstyle)"))
    back: Literal["draw", "guess"] = Field("draw", description=(
        "what is behind: draw = a picture of the back is made from the body reference and used for the 3D model, which otherwise invents things "
        "there (a backpack because of two straps); guess = only the front is used"))
    side_views: dict[Literal["back", "left", "right"], str] = Field(default_factory=dict, description=(
        "your own pictures of the other sides of the body, in the pose of the body reference (asset or file); left = its own left side"))


class ItemSpec(BaseModel):
    name: str = Field(..., pattern=r"^[A-Za-z0-9][A-Za-z0-9 _\-]*$", description='short name: "sword", "pointed hat"')
    slot: Slot = Field(..., description="where it goes; hand_r/hand_l get closed fingers and a weapon bone, floating things bob, skirts swing")
    description: str = Field("", description="what it looks like (default: its name)")
    in_concept: bool = Field(True, description="false: the concept does not show it, design it in the same style")
    asset: str | None = Field(None, description="use this existing mesh (or image) instead of generating")
    skip: bool = Field(False, description="leave it out for now")
    placement: Placement = Field(default_factory=Placement)


QUALITY = {
    # (resolution, refined from 512, triangles, texture). A head fills the grid: 1024 is what fits in 16 GB; bodies are slender
    "high": {"ref_steps": 8, "head": (1024, True, 80_000, 4096), "body": (1536, False, 80_000, 4096), "item": (1024, True, 20_000, 2048)},
    "draft": {"ref_steps": 4, "head": (512, False, 40_000, 2048), "body": (1024, True, 40_000, 2048), "item": (512, False, 10_000, 1024)},
}


#: sampling steps of the 3D generator. Not part of what makes a step outdated: characters finished with fewer stay finished
STEPS = {"high": 25, "draft": 12}


class CharacterPartsParams(PipelineParams):
    prompt: str | None = Field(None, description="without a concept image: describe the character and choose one of the concepts it draws")
    concepts: int = Field(3, ge=1, le=6, description="how many concepts to draw from the prompt")
    head: HeadSpec = Field(default_factory=HeadSpec)
    body: BodySpec = Field(default_factory=BodySpec)
    cape: CapeOptions | None = Field(None, description="a cape cut to the body and simulated (it is taken off the body picture by itself)")
    items: list[ItemSpec] = Field(default_factory=list, description=(
        "wearables and props made on their own: only what cannot stay on the body (held, floating, hats, bulky or swinging things). "
        "Clothes that hug the body look better as part of it"))
    head_fit: HeadFit = Field(default_factory=HeadFit)
    height: float | None = Field(None, gt=0, description="height in meters (default: project 3d.default_height, else 1.8)")
    quality: Literal["high", "draft"] = "high"
    seed: int | None = Field(None, description="base seed (default: random, then kept for this character)")
    animations: AnimationChoice = Field(default_factory=lambda: AnimationChoice(sets=["basic"]))
    lods: list[int] = Field(default_factory=lambda: [50_000, 20_000, 7_000], description="triangles of LOD1, LOD2...")
    mode: Literal["review", "one_shot"] = Field("review", description=(
        "review: stop after each stage (references, 3D parts, assembly) until its parts are approved; one_shot: go through to the end"))
    approve: list[str] = Field(default_factory=list, description='steps that are good, e.g. ["head_ref", "body_ref"], or ["all"]')
    redo: list[str] = Field(default_factory=list, description=(
        'steps to make again with another seed, e.g. ["head_3d"]; only what depends on them is made again'))
    concept: str | None = Field(None, description="the chosen concept, when several were drawn (slug@v002)")


#: fields that are orders for one run, not part of what the character is
RUN_ONLY = {"approve", "redo", "input_asset"}


# ---- state -------------------------------------------------------------------------------------------

class Step(BaseModel):
    id: str
    status: Status = "pending"
    asset: str | None = Field(None, description="slug@version it made")
    preview: str | None = Field(None, description="picture for review, relative to the state folder")
    seed_offset: int = 0
    inputs: dict[str, str | None] = Field(default_factory=dict)
    config: str = ""
    error: str | None = None
    history: list[str] = Field(default_factory=list, description="earlier results")


class Build(BaseModel):
    name: str
    concept: str | None = None
    spec: dict[str, Any] = Field(default_factory=dict)
    steps: dict[str, Step] = Field(default_factory=dict)
    updated: float = 0.0

    def params(self) -> CharacterPartsParams:
        return CharacterPartsParams.model_validate(self.spec)


_lock = threading.RLock()


def folder(project) -> Path:
    return Path(project.root) / ".forge" / "characters"


def _file(project, name: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_\-]*", name):
        raise KeyError(name)
    return folder(project) / f"{name}.json"


def load(project, name: str) -> Build:
    path = _file(project, name)
    if not path.exists():
        raise KeyError(name)
    with _lock:
        return Build.model_validate_json(path.read_text(encoding="utf-8"))


def save(project, b: Build) -> None:
    b.updated = time.time()
    path = _file(project, b.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(b.model_dump_json(indent=1), encoding="utf-8")
        os.replace(tmp, path)


def listed(project) -> list[Build]:
    out = []
    for f in sorted(folder(project).glob("*.json")):
        try:
            out.append(load(project, f.stem))
        except (KeyError, ValueError):
            continue
    return sorted(out, key=lambda b: -b.updated)


def slug_of(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def order(p: CharacterPartsParams) -> list[tuple[str, list[str], int]]:
    """(step, steps it needs, stage) in the order they run."""
    items = [i for i in p.items if not i.skip]
    out = [("concept", [], 0)] if p.prompt else []
    base = ["concept"] if p.prompt else []
    out += [("head_ref", base, 1), ("body_ref", base, 1)]
    out += [(f"item_ref:{slug_of(i.name)}", base, 1) for i in items]
    out += [("head_3d", ["head_ref"], 2), ("body_3d", ["body_ref"], 2)]
    out += [(f"item_3d:{slug_of(i.name)}", [f"item_ref:{slug_of(i.name)}"], 2) for i in items]
    out += [("assembly", ["head_3d", "body_3d"] + [f"item_3d:{slug_of(i.name)}" for i in items], 3), ("finish", ["assembly"], 4)]
    return out


STAGES = ["Concept", "References", "3D parts", "Assembly", "Rig, animations and game files"]


def taken_off(p: CharacterPartsParams) -> list[str]:
    """What must not be on the body because it is made apart."""
    names = list(p.body.remove)
    if p.cape and not any("cape" in n or "cloak" in n for n in names):
        names.append("cape")
    for i in p.items:
        if i.in_concept and not any(i.name.lower() in n.lower() for n in names):
            names.append(i.description or i.name)
    return names


def config_of(step: str, p: CharacterPartsParams, concept: str | None) -> dict[str, Any]:
    """The settings a step depends on: when they change it is out of date.
    Defaults are left out, so a new option does not make finished steps old."""
    q = QUALITY[p.quality]
    kind, _, which = step.partition(":")
    item = next((i for i in p.items if slug_of(i.name) == which), None)
    worn = [i.name for i in p.items if i.in_concept and i.slot in ("head_top", "face", "neck")]
    return {
        "concept": lambda: {"prompt": p.prompt, "n": p.concepts},
        "head_ref": lambda: {**p.head.model_dump(exclude_defaults=True), "worn": worn, "steps": q["ref_steps"], "from": concept if not p.head.portrait else None},
        "body_ref": lambda: {**p.body.model_dump(exclude_defaults=True, exclude={"back", "side_views"}), "off": taken_off(p), "steps": q["ref_steps"], "from": concept},
        "item_ref": lambda: {**item.model_dump(include={"description", "name", "in_concept", "asset"}), "held": SLOT_VIEW.get(item.slot),
                             "steps": q["ref_steps"], "from": concept},
        "head_3d": lambda: {"q": q["head"]}, "body_3d": lambda: {"q": q["body"], **p.body.model_dump(exclude_defaults=True, include={"back", "side_views"})}, "item_3d": lambda: {"q": q["item"]},
        "assembly": lambda: {"cape": p.cape.model_dump() if p.cape else None, "fit": p.head_fit.model_dump(exclude_defaults=True), "height": p.height,
                             "items": [(slug_of(i.name), i.slot, i.placement.model_dump(exclude_defaults=True)) for i in p.items if not i.skip]},
        "finish": lambda: {"animations": p.animations.model_dump(exclude_defaults=True), "lods": p.lods},
    }[kind]()


def _digest(config: dict) -> str:
    return hashlib.sha1(json.dumps(config, sort_keys=True, default=str).encode()).hexdigest()[:12]


def plan(b: Build) -> list[dict[str, Any]]:
    """Every step with its status and whether it has to be made (again)."""
    p = b.params()
    out, dirty = [], set()
    for step, needs, stage in order(p):
        s = b.steps.get(step) or Step(id=step)
        inputs = {n: b.steps[n].asset if n in b.steps else None for n in needs}
        missing = s.asset is None or s.status in ("pending", "failed")
        old = not missing and (s.inputs != inputs or s.config != _digest(config_of(step, p, b.concept)))
        todo = missing or old or any(n in dirty for n in needs)
        if todo:
            dirty.add(step)
        ready = all(n not in dirty and b.steps[n].status == "approved" for n in needs)
        out.append({"id": step, "stage": stage, "needs": needs, "todo": todo, "outdated": todo and not missing, "ready": ready,
                    "status": s.status if not todo or missing else "pending", "asset": s.asset, "preview": s.preview,
                    "error": s.error, "history": s.history})
    return out


def review(b: Build, approve: list[str] = (), redo: list[str] = ()) -> None:
    """Record a verdict. ``approve`` may be ["all"]: everything that waits for review."""
    known = {s for s, _, _ in order(b.params())}
    bad = [s for s in [*approve, *redo] if s != "all" and s not in known]
    if bad:
        raise ValueError(tr("unknown steps: {steps}. This character has: {known}", steps=", ".join(bad), known=", ".join(sorted(known))))
    for s in b.steps.values():
        if s.status == "review" and s.id not in redo and ("all" in approve or s.id in approve):
            s.status = "approved"
    for name in redo:
        s = b.steps.setdefault(name, Step(id=name))
        if s.asset:
            s.history = (s.history + [s.asset])[-10:]
        s.status, s.seed_offset = "pending", s.seed_offset + 1


def view(b: Build) -> dict[str, Any]:
    steps = plan(b)
    waiting = [s["id"] for s in steps if s["status"] == "review" and not s["todo"]]
    runnable = [s["id"] for s in steps if s["todo"] and s["ready"]]
    done = all(not s["todo"] for s in steps)
    return {"name": b.name, "concept": b.concept, "spec": b.spec, "stages": STAGES, "steps": steps, "waiting": waiting,
            "runnable": runnable, "finished": done, "updated": b.updated}


# ---- the pipeline --------------------------------------------------------------------------------------

class CharacterParts(Pipeline):
    id = "3d.character_parts"
    title = "Character by parts"
    description = (
        "Guided build of a high-quality game character from one approved concept: clean references of head, body and each item; "
        "head and body generated apart in 3D (the face gets a whole model's worth of detail); cape simulated; assembly with hidden "
        "seams; Unreal-named rig with fingers and cloth bones; library animations; previews, LODs and game files. "
        "Give the build a name with `asset` and call the pipeline again with the same name to go on: in review mode it stops after "
        "each stage; pass approve=[...] for good steps and redo=[...] for bad ones (redoing the head does not touch the body); "
        "other settings are remembered, send only what changes. mode=one_shot runs everything (about 40 min in high quality on "
        "a 16 GB GPU). The finished character is the asset <name>-character.")
    resources = {"gpu"}
    kind = "image"
    Params = CharacterPartsParams
    accepts_input = True

    def default_slug(self, params: CharacterPartsParams) -> str:
        return derived_slug(params, "build") if params.input_asset else " ".join((params.prompt or "character").split()[:4])

    def run(self, ctx: Context, params: CharacterPartsParams) -> list[OutputFile]:
        b = self._state(ctx, params)
        review(b, ["all"] if b.params().mode == "one_shot" else params.approve, params.redo)
        save(ctx.project, b)
        p = b.params()
        made = 0
        names = [s for s, _, _ in order(p)]
        while True:
            ctx.check_cancelled()
            self._news(ctx, b)
            todo = next((s for s in plan(b) if s["todo"] and s["ready"]), None)
            if todo is None:
                break
            k = names.index(todo["id"])
            self._make(ctx, b, p, todo, (0.02 + 0.93 * k / len(names), 0.02 + 0.93 * (k + 1) / len(names)))
            made += 1
        state = view(b)
        if state["waiting"] and not state["finished"]:
            ctx.log("waiting for review: " + ", ".join(state["waiting"]))
        elif state["finished"]:
            ctx.log(f"finished: {b.steps['finish'].asset}")
        elif not made:
            ctx.log("nothing to do")
        return self._overview(ctx, b, state)

    # ---- state ---------------------------------------------------------------------------------------

    def _state(self, ctx: Context, params: CharacterPartsParams) -> Build:
        try:
            b = load(ctx.project, ctx.slug)
        except KeyError:
            if ctx.input is None and ctx.input_path is None and not params.prompt:
                raise ValueError("start with a concept image (input_asset) or a prompt")
            b = Build(name=ctx.slug)
        given = params.model_dump(mode="json", include=set(params.model_fields_set) - RUN_ONLY)
        b.spec = {**b.spec, **given}
        if b.spec.get("seed") is None:
            b.spec["seed"] = random.randrange(2**31 - 1000)
        if ctx.input is not None:
            b.concept = ctx.input.ref
        elif ctx.input_path is not None:
            b.concept = str(ctx.input_path)
        elif params.concept:
            b.concept = params.concept
            if "concept" in b.steps:
                b.steps["concept"].asset, b.steps["concept"].status = params.concept, "approved"
        slugs = [slug_of(i.name) for i in b.params().items]
        if len(set(slugs)) != len(slugs):
            raise ValueError("two items have the same name")
        return b

    # ---- steps ---------------------------------------------------------------------------------------

    @staticmethod
    def _news(ctx: Context, b: Build, made: str | None = None) -> None:
        """Verdicts given while this run was busy count too."""
        now = load(ctx.project, b.name)
        b.steps = {**now.steps, **({made: b.steps[made]} if made else {})}

    def _make(self, ctx: Context, b: Build, p: CharacterPartsParams, todo: dict, span: tuple[float, float]) -> None:
        name = todo["id"]
        s = b.steps.setdefault(name, Step(id=name))
        if todo["outdated"] and s.asset:
            s.history = (s.history + [s.asset])[-10:]
        ctx.progress(span[0], name)
        if s.status == "failed":                    # trying again: the old error is no longer news
            s.status, s.error = "pending", None
            save(ctx.project, b)
        inputs = {n: b.steps[n].asset for n in todo["needs"]}
        try:
            s.asset = self._produce(ctx, b, p, name, (p.seed or 0) + s.seed_offset, span)
        except BaseException as e:
            self._news(ctx, b, name)
            s.status, s.error = "failed", str(e) or type(e).__name__
            save(ctx.project, b)
            raise
        s.error = None
        s.inputs = inputs
        s.config = _digest(config_of(name, p, b.concept))
        s.status = "approved" if p.mode == "one_shot" or name == "finish" else "review"
        if name == "concept":
            b.concept = s.asset
        s.preview = self._preview(ctx, b, name, s.asset)
        self._news(ctx, b, name)
        save(ctx.project, b)
        ctx.log(f"{name}: {s.asset}")

    def _produce(self, ctx: Context, b: Build, p: CharacterPartsParams, name: str, seed: int, span: tuple[float, float]) -> str:
        from forge_core.runner import run_pipeline

        def nested(pipeline: str, params: dict, suffix: str) -> str:
            lo, hi = span
            return run_pipeline(ctx.project, pipeline, params, asset=f"{b.name}-{suffix}", folder=b.name, cancel=ctx._cancel,
                                comfy_url=ctx.comfy_url, on_log=lambda m: ctx.log(f"[{suffix}] {m}"),
                                on_progress=lambda v, m: ctx.progress(lo + (hi - lo) * v, f"{suffix}: {m or ''}".strip())).ref

        q = QUALITY[p.quality]
        kind, _, which = name.partition(":")
        item = next((i for i in p.items if slug_of(i.name) == which), None)
        given = {"head": p.head.asset, "body": p.body.asset, "item": item.asset if item else None}[kind.split("_")[0]] \
            if kind.split("_")[0] in ("head", "body", "item") else None
        if kind == "concept":
            text = prompts.CONCEPT.format(style="", prompt=(p.prompt or "").strip().rstrip("."))
            refs = [nested("2d.text2d", {"prompt": text, "asset_type": "character", "raw_prompt": False, "width": 832, "height": 1216,
                                         "seed": seed + i}, "concept") for i in range(p.concepts)]
            if len(refs) > 1:
                ctx.log("choose one with concept=...: " + ", ".join(refs))
            return refs[0]
        if kind.endswith("_ref"):
            if given:
                return given
            source = (p.head.portrait if kind == "head_ref" else None) or b.concept
            if not source:
                raise ValueError("there is no concept image")
            ref = {"input_asset": source, "seed": seed, "steps": q["ref_steps"]}
            if kind == "head_ref":
                worn = [i.description or i.name for i in p.items if i.in_concept and i.slot in ("head_top", "face", "neck")]
                ref |= {"part": "head", "remove": p.head.remove + worn, "notes": p.head.notes, "crop": not p.head.portrait}
            elif kind == "body_ref":
                ref |= {"part": "body", "remove": taken_off(p), "outfit": p.body.outfit, "hair_up": p.body.hair_up, "notes": p.body.notes}
            else:
                ref |= {"part": "item", "item": item.description or item.name, "item_in_concept": item.in_concept,
                        "view": SLOT_VIEW.get(item.slot, "worn")}
            return nested("3d.character_ref", ref, f"{which or kind.split('_')[0]}-ref")
        if kind.endswith("_3d"):
            part = kind.split("_")[0]
            source = b.steps[f"{part}_ref" + (f":{which}" if which else "")].asset
            if _is_mesh(ctx, source):
                if _has_colors(ctx, source):
                    return source
                if part != "body" or not b.concept:
                    ctx.log(tr("warning: {asset} has no texture, so this part will be gray: give it one first with 3d.texture_ai", asset=source))
                    return source
                ctx.log(tr("{asset} has no texture: painting it from the concept", asset=source))
                painted = nested("3d.texture_ai", {"input_asset": source, "source_image": b.concept, "seed": seed % 2**31}, "body")
                return painted
            resolution, cascade, faces, texture = q[part]
            height = {"head": 0.4, "body": p.height or 1.8, "item": 0.6}[part]
            sides = dict(p.body.side_views) if part == "body" else {}
            if part == "body" and p.body.back == "draw" and "back" not in sides:
                sides["back"] = nested("2d.view", {"input_asset": source, "view": "back", "subject": "character", "seed": seed % 2**31}, "body-back")
            self._free_images(ctx)
            return nested("3d.image_to_3d", {
                "input_asset": source, "generator": "trellis2", "side_views": sides, "target_faces": faces, "seed": seed % 2**31, "height": height,
                "fix_depth_tilt": False,
                "trellis": {"resolution": resolution, "texture": True, "texture_size": texture, "cascade": cascade, "steps": STEPS[p.quality]}}, which or part)
        if kind == "assembly":
            return nested("3d.character_assemble", {
                "input_asset": b.steps["body_3d"].asset, "head": b.steps["head_3d"].asset, "head_fit": p.head_fit.model_dump(),
                "cape": p.cape.model_dump() if p.cape else None, "height": p.height,
                "items": [{"asset": b.steps[f"item_3d:{slug_of(i.name)}"].asset, "name": i.name, "slot": i.slot,
                           "placement": i.placement.model_dump()} for i in p.items if not i.skip]}, "assembled")
        return nested("3d.character_finish", {"input_asset": b.steps["assembly"].asset, "animations": p.animations.model_dump(),
                                              "lods": p.lods}, "character")

    def _free_images(self, ctx: Context) -> None:
        try:
            free_memory(ctx.comfy.url)                # the image editor's models would not leave room for the 3D ones
        except Exception as e:
            ctx.log(f"could not free the image models: {e}")

    # ---- pictures ------------------------------------------------------------------------------------

    def _preview(self, ctx: Context, b: Build, name: str, ref: str) -> str | None:
        """A picture of the result, for the person or agent that reviews it."""
        from forge_core.runner import resolve_input
        from PIL import Image

        av, path = resolve_input(ctx.project, ref)
        files = ctx.project.store.files_of(av, None) if av else [path]
        picks = [f for f in files if f.name in ("face.png", "turntable.png", "poses.png")] or [f for f in files if f.name == "preview.png"]
        try:
            if picks:
                image = _stack([Image.open(f).convert("RGB") for f in picks])
            else:
                mesh = next((f for f in files if f.name == "model.glb" or f.suffix.lower() == ".glb"), None)
                if mesh is not None:
                    images = render_shots(ctx, mesh, [{"yaw": y, "pitch": 0, "width": 460, "height_px": 640} for y in (0, 40, 90, 180)], 16)
                    if not images:
                        return None
                    image = strip(images)
                else:
                    image = Image.open(next(f for f in files if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"))).convert("RGB")
        except StopIteration:
            return None
        out = folder(ctx.project) / b.name / f"{name.replace(':', '-')}.jpg"
        out.parent.mkdir(parents=True, exist_ok=True)
        image.thumbnail((2000, 2000))
        image.save(out, quality=90)
        return f"{b.name}/{out.name}"

    def _overview(self, ctx: Context, b: Build, state: dict) -> list[OutputFile]:
        from PIL import Image, ImageDraw

        rows = []
        for s in state["steps"]:
            if not s["preview"]:
                continue
            im = Image.open(folder(ctx.project) / s["preview"]).convert("RGB")
            im.thumbnail((900, 300))
            tile = Image.new("RGB", (im.width, im.height + 26), (232, 233, 236))
            tile.paste(im, (0, 26))
            ImageDraw.Draw(tile).text((8, 7), f"{s['id']}  [{s['status']}]  {s['asset']}", fill=(40, 42, 48))
            rows.append(tile)
        path = ctx.version_dir / "overview.png"
        (_stack(rows) if rows else Image.new("RGB", (640, 120), (232, 233, 236))).save(path)
        data = ctx.version_dir / "character.json"
        data.write_text(json.dumps(jsonable(state), indent=1), encoding="utf-8")
        ctx.meta.setdefault("extra", {})["character_build"] = jsonable(
            {"name": b.name, "waiting": state["waiting"], "finished": state["finished"],
             "result": b.steps["finish"].asset if state["finished"] else None})
        return [OutputFile(path, "primary", "image/png"), OutputFile(data, "source", "application/json")]


def _stack(images: list) -> Any:
    from PIL import Image

    out = Image.new("RGB", (max(i.width for i in images), sum(i.height for i in images)), (232, 233, 236))
    y = 0
    for i in images:
        out.paste(i, (0, y))
        y += i.height
    return out


def _has_colors(ctx: Context, ref: str) -> bool:
    from forge_core.runner import resolve_input

    from .. import geometry as g

    av, path = resolve_input(ctx.project, ref)
    files = ctx.project.store.files_of(av, "primary") if av else [path]
    mesh = g.load_mesh(next(f for f in files if f.suffix.lower() in g.MESH_EXTENSIONS))
    plain = getattr(getattr(mesh.visual, "material", None), "baseColorFactor", None)      # low-poly models color each piece, without a texture
    return g.pbr.maps_of(mesh) is not None or mesh.visual.kind in ("vertex", "face") or (plain is not None and min(plain[:3]) < 250)


def _is_mesh(ctx: Context, ref: str) -> bool:
    from forge_core.runner import resolve_input

    from .. import geometry as g

    av, path = resolve_input(ctx.project, ref)
    files = ctx.project.store.files_of(av, "primary") if av else [path]
    return any(f.suffix.lower() in g.MESH_EXTENSIONS for f in files)
