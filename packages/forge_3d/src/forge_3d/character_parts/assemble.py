"""3d.character_assemble: head, body, cape and items put together into one standing character (still separate meshes)."""
from __future__ import annotations

import json
from typing import Literal

import numpy as np
import trimesh
from forge_core import Context, OutputFile, Pipeline, PipelineParams
from pydantic import BaseModel, ConfigDict, Field

from .. import animlib
from .. import geometry as g
from ..geometry import skeleton as sk
from ..geometry.retarget import fit_character
from ..pipelines import derived_slug, input_file, jsonable, settings
from . import cape as cape_maker
from . import fit
from .previews import render_shots, strip
from .rig import bone_id

Slot = Literal["head_top", "face", "neck", "shoulders", "back", "waist", "skirt", "hip_l", "hip_r", "hand_r", "hand_l", "floating"]
Vec3 = tuple[float, float, float]
PART_FILE = "assembly.json"


class Placement(BaseModel):
    """Fine adjustment on top of the automatic placement."""
    model_config = ConfigDict(title="Placement")
    size: float | None = Field(None, gt=0, description="height of the item in meters (default: fitted to the character)")
    grip: float = Field(0.12, ge=0, le=1, description="held items: where the hand is, from 0 (bottom end) to 1 (top end)")
    offset: Vec3 = Field((0.0, 0.0, 0.0), description="move, in meters: x = the character's left, y = up, z = forward")
    rotation: Vec3 = Field((0.0, 0.0, 0.0), description="turn, in degrees, around the item's own axes")


class CapeOptions(BaseModel):
    """A cape cut to this body and dropped on it with cloth simulation."""
    model_config = ConfigDict(title="Cape")
    length: float = Field(0.88, gt=0.1, le=1.0, description="1 = down to the floor")
    flare: float = Field(1.5, ge=0.6, le=3.0, description="width of the hem compared to the shoulders")
    color: str = Field("#8a1f2b", pattern=r"^#[0-9a-fA-F]{6}$")
    trim: str | None = Field("#c9a24b", description="color of the border, or null for none")
    lining: str | None = Field(None, description="color of the inside (default: same as the outside)")


class PlacedItem(BaseModel):
    asset: str = Field(..., description="mesh asset (slug or slug@v002)")
    name: str = Field("", description="name of the part (default: the asset's)")
    slot: Slot
    placement: Placement = Field(default_factory=Placement)


class HeadFit(BaseModel):
    """The head is placed over the one the body was generated with; adjust it here."""
    model_config = ConfigDict(title="Head")
    scale: float = Field(1.0, ge=0.5, le=2.0)
    offset: Vec3 = Field((0.0, 0.0, 0.0), description="move, in meters: x = the character's left, y = up, z = forward")
    match_skin: bool = Field(True, description="even out the skin tone between head and body, and make skin matte")


class AssembleParams(PipelineParams):
    head: str = Field(..., description="the separately generated head (mesh asset)")
    head_fit: HeadFit = Field(default_factory=HeadFit)
    cape: CapeOptions | None = Field(None, description="add a simulated cape")
    items: list[PlacedItem] = Field(default_factory=list)
    height: float | None = Field(None, gt=0, description="height of the finished character in meters (default: project 3d.default_height, else 1.8)")
    preview: bool = Field(True, description="render front, side and back (needs Blender)")


def mesh_of(ctx: Context, ref: str) -> trimesh.Trimesh:
    from forge_core.runner import resolve_input

    av, path = resolve_input(ctx.project, ref)
    files = ctx.project.store.files_of(av, None) if av else [path]
    names = [f for f in files if f.name == "model.glb"] or [f for f in files if f.suffix.lower() in g.MESH_EXTENSIONS]
    if not names:
        raise ValueError(f"{ref} has no 3D model")
    return g.load_mesh(names[0])


def load_parts(path) -> dict[str, trimesh.Trimesh]:
    scene = trimesh.load(path, force="scene", process=False)
    return dict(scene.geometry)


class CharacterAssemble(Pipeline):
    id = "3d.character_assemble"
    title = "Assemble character"
    description = ("Put a separately generated head on a body (input_asset: standing, A-pose, with its own rough head, which "
                   "is used to place the new one and then removed), hide or blend the neck seam, match the skin tone, add a "
                   "simulated cape and place wearables and props by slot. Reports how much each piece goes into the body. "
                   "Next: 3d.character_finish.")
    resources = {"cpu"}
    kind = "mesh"
    Params = AssembleParams
    requires_input = True

    def default_slug(self, params: AssembleParams) -> str:
        return derived_slug(params, "assembled")

    def run(self, ctx: Context, params: AssembleParams) -> list[OutputFile]:
        ctx.progress(0.02, "loading the parts")
        body = g.load_mesh(input_file(ctx))
        head = mesh_of(ctx, params.head)
        height = params.height or settings(ctx).default_height or 1.8
        body.apply_scale(height / float(body.extents[1]))
        lo, hi = body.bounds
        body.apply_translation([-(lo[0] + hi[0]) / 2, -lo[1], 0])
        ctx.progress(0.08, "placing the head")
        head, body, neck = fit.attach_head(head, body, scale=params.head_fit.scale, offset=params.head_fit.offset,
                                           match_skin=params.head_fit.match_skin)
        ctx.log(f"head placed (scale {neck.placement['scale']}, fit error {100 * neck.placement['error']:.1f}% of its size); "
                + ("the seam is hidden in the collar" if neck.kind == "collar" else "bare neck: the two surfaces are blended"))
        if neck.placement["error"] > 0.09:
            ctx.log("the head differs a lot from the one the body was generated with: check its size and position")
        k = height / float(max(head.bounds[1][1], body.bounds[1][1]))
        for m in (head, body):
            m.apply_scale(k)
        ctx.progress(0.3, "finding the joints")
        both = trimesh.Trimesh(np.vstack([body.vertices, head.vertices]),
                               np.vstack([body.faces, np.asarray(head.faces) + len(body.vertices)]), process=False)
        fingers = True
        try:
            reference = animlib.reference().skeleton
        except Exception as e:                       # without the animation library: no finger shapes to copy
            ctx.log(f"{e}: no finger bones")
            reference, fingers = None, False
        skel = fit_character(both, reference, naming="unreal", fingers=fingers)
        fit.head_joints(skel, neck, k, reference)
        joints = {j.name: np.asarray(j.position, dtype=np.float64) for j in skel.joints}
        parts: dict[str, trimesh.Trimesh] = {"body": body, "head": head}
        slots: dict[str, str] = {}
        if params.cape:
            ctx.progress(0.35, "simulating the cape")
            c = params.cape
            parts["cape"] = cape_maker.make(body, joints, length=c.length, flare=c.flare, color=c.color, trim=c.trim,
                                            lining=c.lining, on_log=ctx.log)
        lm = fit.landmarks(body, head, joints)
        clip = {}
        solid = trimesh.util.concatenate([trimesh.Trimesh(m.vertices, m.faces, process=False) for m in (body, head)])
        for i, it in enumerate(params.items):
            ctx.check_cancelled()
            ctx.progress(0.5 + 0.2 * i / len(params.items), f"placing {it.name or it.asset}")
            p = it.placement
            m = fit.place_item(mesh_of(ctx, it.asset), it.slot, lm, size=p.size, grip=p.grip, offset=p.offset, rotation=p.rotation)
            key = bone_id(it.name or it.asset.split("@")[0])
            while key in parts:
                key += "_2"
            parts[key], slots[key] = m, it.slot
        for key, m in parts.items():
            if key in ("body", "head"):
                continue
            share, depth = fit.clipping(m, solid)
            clip[key] = {"inside_pct": round(100 * share, 1), "depth_cm": round(100 * depth, 1)}
            ctx.log(f"{key}: {clip[key]['inside_pct']}% of it inside the body (up to {clip[key]['depth_cm']} cm)")
        ctx.progress(0.72, "writing")
        scene = trimesh.Scene()
        for name, m in parts.items():
            scene.add_geometry(m, node_name=name, geom_name=name)
        model = ctx.version_dir / "model.glb"
        g.save_mesh(scene, model)
        info = {"height": height, "neck": vars(neck), "slots": slots, "clipping": clip, "faces": {k: len(m.faces) for k, m in parts.items()},
                "skeleton": {"template": skel.template, "joints": [
                    {"name": j.name, "parent": j.parent, "position": [float(x) for x in j.position], "deform": j.deform} for j in skel.joints]}}
        path = ctx.version_dir / PART_FILE
        path.write_text(json.dumps(jsonable(info), indent=1), encoding="utf-8")
        out = [OutputFile(model, "primary", "model/gltf-binary"), OutputFile(path, "source", "application/json")]
        if params.preview:
            ctx.progress(0.8, "previews")
            top = float(height)
            face = {"center": [float(lm.crown[0]), float(joints["Head"][1] + 0.02 * top), 0], "height": 0.3 * top, "width": 520, "height_px": 640}
            whole = {"center": [0, top / 2, 0], "height": 1.06 * top, "width": 420, "height_px": 640}
            shots = [{**whole, "yaw": y} for y in (0, 35, 90, 180)] + [{**face, "yaw": y} for y in (0, 40)]
            sheet = render_shots(ctx, model, shots)
            if sheet:
                strip(sheet).save(ctx.version_dir / "preview.png")
                out.append(OutputFile(ctx.version_dir / "preview.png", "preview", "image/png"))
        ctx.meta.setdefault("extra", {})["assembly"] = jsonable({k: info[k] for k in ("height", "neck", "slots", "clipping", "faces")})
        return out


def skeleton_from(info: dict) -> sk.Skeleton:
    s = info["skeleton"]
    return sk.Skeleton([sk.Joint(j["name"], j["parent"], np.array(j["position"]), j["deform"]) for j in s["joints"]], template=s["template"])
