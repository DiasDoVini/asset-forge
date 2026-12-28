"""Characters and animations made in other tools: Mixamo, AccuRIG, Cascadeur, Blender (FBX, BVH, DAE, USD, BLEND, rigged GLB).

Blender (free, already installed by the user) converts the file; from there the forge reads the skeleton, recognises its
naming and either creates a character, puts the animations on a character that already exists, or replaces its rig.
"""
from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Literal

import numpy as np
from forge_core import Importer, ImportContext, OutputFile
from forge_core.i18n import tr
from forge_core.pipeline import NotApplicable
from pydantic import BaseModel, ConfigDict, Field

from .geometry import bone_names
from .geometry import skeleton as sk
from .geometry.anim import SKIN_KEY, Clip, Clips, Part, Rig, Skin
from .geometry.gltf_anim import AnimationFile, GltfSkeleton, SampledClip
from .geometry.retarget import retarget
from .geometry.skinned import SkinnedModel, load_skinned, place_model

LOOPS = ("idle", "walk", "run", "jog", "sprint", "crouch", "loop", "dance")
_BLENDER_ACTION = re.compile(r"^(?:.*\|)?(.*?)(?:\.\d{3})?$")
_NO_NAME = re.compile(r"^(mixamo\.com|take ?\d*|scene|animation|baselayer|action|armatureaction|clip\d*|)$", re.IGNORECASE)


class RigImportOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["auto", "animations", "replace", "new"] = Field(
        "auto", description="animations: put the file's animations on the character it is imported into; replace: the file's mesh and skeleton "
                            "take the place of that character's (its animations are carried over); new: a character of its own; auto: animations "
                            "when the file has any, replace when it only has a rig")
    names: Literal["unreal", "mixamo", "keep"] | None = Field(None, description="bone names of the result (default: the character's; unreal for a new one)")
    in_place: bool = Field(False, description="remove the travel of walks and runs, so the game moves the character")
    loop: bool | None = Field(None, description="mark the animations as looping (default: guessed from the name)")
    keep_mesh: bool | None = Field(None, description="with replace: keep the character's own mesh and textures and take only the skeleton and weights "
                                                     "(default: when both have the same shape, as an auto-rigger returns)")
    mesh_from: str | None = Field(None, description="with new: asset whose mesh and textures to keep, when the file is the same model coming back "
                                                     "with bones")
    prefix: str = Field("", max_length=40, description="text before the name of each animation")


def _clip_names(f: AnimationFile, src: Path, o: RigImportOptions, used: set[str]) -> dict[str, str]:
    """Readable names. Mixamo calls every clip 'mixamo.com': the file name says what it is."""
    stem = src.stem.split("@")[-1]
    out = {}
    for raw in f.clip_names:
        name = _BLENDER_ACTION.match(raw)[1].strip()
        if _NO_NAME.match(name.replace(" ", "").replace("_", "")) or (name.lower() == "mixamo.com"):
            name = stem
        name = o.prefix + (re.sub(r"[^A-Za-z0-9_\-]+", "_", name).strip("_") or "Clip")
        base, n = name, 2
        taken = {u.lower() for u in used}                   # engines and Windows do not tell "Run" from "run"
        while name.lower() in taken:
            name, n = f"{base}_{n}", n + 1
        used.add(name)
        out[raw] = name
    return out


def _is_loop(name: str, o: RigImportOptions) -> bool:
    return o.loop if o.loop is not None else any(w in name.lower() for w in LOOPS)


def _renamed(f: AnimationFile) -> GltfSkeleton:
    names = bone_names.unreal_names(f.skeleton.names)
    f.skeleton.names = [names[n] for n in f.skeleton.names]
    return f.skeleton


def _upright(points: dict[str, np.ndarray]) -> np.ndarray | None:
    """Quarter-turn rotation (3x3) that makes a skeleton stand on Y looking at +Z, or None when it already does.
    Files disagree about which axis is up (BVH does not even say)."""
    if any(n not in points for n in ("pelvis", "Head", "thigh_l", "thigh_r")):
        return None
    up = points["Head"] - points["pelvis"]
    left = points["thigh_l"] - points["thigh_r"]
    axes = []
    for v in (up, left):
        a = np.zeros(3)
        k = int(np.argmax(np.abs(v)))
        a[k] = np.sign(v[k]) or 1.0
        axes.append(a)
    if abs(float(np.dot(*axes))) > 0.5:
        return None
    up, left = axes
    turn = np.stack([left, up, np.cross(left, up)])         # rows: where X, Y and Z come from
    return None if np.allclose(turn, np.eye(3)) else turn


def _stay(clip: SampledClip, skeleton: GltfSkeleton) -> SampledClip:
    """Takes out the straight-line travel along the floor (Y-up)."""
    idx = skeleton.index()
    if "pelvis" not in idx or len(clip.times) < 2:
        return clip
    p = clip.world[:, idx["pelvis"], :3, 3]
    travel = p[-1] - p[0]
    travel[1] = 0.0
    k = ((clip.times - clip.times[0]) / max(clip.times[-1] - clip.times[0], 1e-9))[:, None] * travel[None]
    clip.world[..., :3, 3] -= k[:, None, :]
    return clip


def _skeleton(rig: Rig) -> sk.Skeleton:
    return sk.Skeleton([sk.Joint(b.name, b.parent, np.asarray(b.pivot, dtype=np.float64), b.deform) for b in rig.bones],
                       template=rig.skin.template if rig.skin else "custom")


def retarget_file(f: AnimationFile, src: Path, rig: Rig, o: RigImportOptions, used: set[str]) -> list[Clip]:
    source = _renamed(f)
    lost = bone_names.missing(source.names)
    if lost:
        raise ValueError(tr("this skeleton is not a humanoid the forge recognises (missing: {bones})", bones=", ".join(lost[:6])))
    names = _clip_names(f, src, o, used)
    target = _skeleton(rig)
    turn = _upright(dict(zip(source.names, source.bind_positions)))
    if turn is not None:
        turn4 = np.eye(4)
        turn4[:3, :3] = turn
        source.bind_world = turn4 @ source.bind_world
    out = []
    for raw, name in names.items():
        clip = f.clip(raw)
        if clip.duration <= 1e-3:
            continue
        if turn is not None:
            clip.world = turn4 @ clip.world
        if o.in_place:
            clip = _stay(clip, source)
        out.append(retarget(source, clip, target, name=name, loop=_is_loop(name, o)))
    return out


def _height(points: np.ndarray) -> float:
    return float(np.ptp(np.asarray(points)[:, 1]))


def _name_bones(model: SkinnedModel, naming: str) -> str:
    """Renames in place; returns the rig template."""
    names = bone_names.unreal_names([b.name for b in model.bones])
    if naming == "mixamo":
        from .geometry.retarget import MIXAMO_TO_UNREAL

        back = {v: k for k, v in MIXAMO_TO_UNREAL.items()}
        names = {k: back.get(v, v) for k, v in names.items()}
        top = model.bones[0]
        if top.name == "root" and not top.deform:               # Mixamo's skeletons start at the hips
            model.bones.pop(0)
            for b in model.bones:
                b.parent = None if b.parent == "root" else b.parent
            model.joints = (np.maximum(model.joints.astype(np.int64), 1) - 1).astype(np.uint16)
    if naming != "keep":
        for b in model.bones:
            b.name, b.parent = names[b.name], names[b.parent] if b.parent else None
        for c in model.clips:
            for t in c.tracks:
                t.part = names.get(t.part, t.part)
    have = {b.name for b in model.bones}
    if naming == "unreal" and "root" not in have and "pelvis" in have:
        # Unreal's characters stand on a root bone on the floor
        hips = next(b for b in model.bones if b.name == "pelvis")
        if hips.parent is None:
            floor = float(model.mesh.bounds[0][1])
            hips.parent = "root"
            model.bones.insert(0, Part(name="root", pivot=(hips.pivot[0], floor, hips.pivot[2]), source="bone", deform=False))
            model.joints = (model.joints + 1).astype(np.uint16)
    if not bone_names.missing(have):
        return "humanoid-unreal" + ("-fingers" if "index_01_l" in have else "")
    return "humanoid-mixamo" if {"Hips", "LeftArm", "LeftUpLeg"} <= have else "custom"


class RiggedImporter(Importer):
    id = "3d.rigged"
    title = "Character or animation (FBX, BVH, DAE, USD, BLEND)"
    description = ("Files from Mixamo, AccuRIG, Cascadeur and Blender. Recognises the skeleton and creates a character, or, when imported "
                   "into an existing character, adds the animations to it or replaces its rig. Uses the installed Blender to read them. "
                   "A file without a skeleton becomes a mesh.")
    exts = {".fbx", ".bvh", ".dae", ".blend", ".usd", ".usda", ".usdc", ".usdz", ".glb"}
    kind = "animation"
    priority = 5
    Options = RigImportOptions

    def run(self, ctx: ImportContext) -> list[OutputFile]:
        into = self._existing(ctx)
        if ctx.src.suffix.lower() == ".glb" and not (into and set(ctx.options) & {"mode", "names", "in_place", "keep_mesh", "mesh_from", "prefix", "loop"}):
            raise NotApplicable("a GLB comes in as it is, unless it is for an existing character")
        o = RigImportOptions.model_validate(ctx.options or {})
        with tempfile.TemporaryDirectory(prefix="forge-rig-") as tmp:
            glb = self._to_glb(ctx, Path(tmp))
            return self._read(ctx, glb, o, into)

    def _existing(self, ctx: ImportContext):
        """The character this file is being imported into, if there is one."""
        try:
            av = ctx.project.store.get(ctx.slug)
        except FileNotFoundError:
            return None
        return av if any(f.path.endswith("rig.json") for f in av.files) else None

    def _to_glb(self, ctx: ImportContext, tmp: Path) -> Path:
        if ctx.src.suffix.lower() == ".glb":
            return ctx.src
        from forge_core.bridge import blender

        out = tmp / "converted.glb"
        blender.convert(ctx.src, out)
        return out

    def _read(self, ctx: ImportContext, glb: Path, o: RigImportOptions, into) -> list[OutputFile]:
        try:
            f = AnimationFile(glb)
        except (ValueError, KeyError, IndexError):
            f = None
        keep = ctx.version_dir / ("source" + ctx.src.suffix.lower())
        if f is None or not f.skeleton.names:
            if o.mode in ("animations", "replace"):
                raise ValueError(tr("this file has no skeleton"))
            return self._mesh(ctx, glb, keep)
        has_mesh = any(m.get("name") != "forge_skeleton" for m in f.doc.get("meshes", []))
        mode = o.mode
        if mode == "auto":
            mode = "new" if into is None else "animations" if f.clip_names else "replace"
        if mode in ("animations", "replace") and into is None:
            raise ValueError(tr("choose the character that receives this file"))
        before = f"{into.slug}@v{into.version:03d}" if into else None
        details: dict[str, Any] = {"made_with": bone_names.source_of(f.skeleton.names)}
        if mode == "animations":
            if not f.clip_names:
                raise ValueError(tr("this file has no animation"))
            files = self._animations(ctx, f, o, into, details)
        else:
            if not has_mesh:
                raise ValueError(tr("this file only has a skeleton and animations: import it into a character (choose the character as the destination)"))
            files = self._character(ctx, glb, o, into if mode == "replace" else None, details)
        shutil.copyfile(ctx.src, keep)
        ctx.extra().update({"rig_import": {**details, "mode": mode, "file": ctx.src.name, "into": before}})
        return [*files, OutputFile(keep, "source")]

    def _mesh(self, ctx: ImportContext, glb: Path, keep: Path) -> list[OutputFile]:
        from .geometry.analyze import mesh_stats
        from .geometry.io import load_mesh

        stats = mesh_stats(load_mesh(glb))
        shutil.copyfile(glb, ctx.version_dir / "model.glb")
        shutil.copyfile(ctx.src, keep)
        ctx.meta["kind"] = "mesh"
        ctx.extra().update({"mesh": stats, "original_format": ctx.src.suffix.lstrip(".").upper()})
        return [OutputFile(ctx.version_dir / "model.glb", "primary", "model/gltf-binary"), OutputFile(keep, "source")]

    def _load(self, ctx: ImportContext, av) -> tuple[Rig, Clips, dict, tuple[np.ndarray, np.ndarray]]:
        from . import geometry as g

        d = ctx.project.store.version_dir(av.slug, av.version)
        rig = Rig.model_validate_json((d / "rig.json").read_text(encoding="utf-8"))
        if rig.skin is None:
            raise ValueError(tr("{ref} has no skeleton: rig it first", ref=av.ref))
        clips = Clips.model_validate_json((d / "clips.json").read_text(encoding="utf-8")) if (d / "clips.json").exists() else Clips()
        meshes = {p.name: g.load_mesh(d / p.file) for p in rig.rigid}
        meshes[SKIN_KEY] = g.load_mesh(d / rig.skin.mesh)
        data = np.load(d / rig.skin.weights)
        order = {b.name: i for i, b in enumerate(rig.bones)}
        remap = np.array([order.get(str(n), 0) for n in data["joint_names"]], dtype=np.uint16)
        joints, weights = remap[data["joints"]], data["weights"]
        mesh = meshes[SKIN_KEY]
        if len(joints) != len(mesh.vertices):
            joints, weights = sk.remap_weights(data["positions"], joints, weights, mesh)
        return rig, clips, meshes, (joints, weights)

    def _write(self, ctx: ImportContext, rig: Rig, clips: Clips, meshes: dict, skin) -> list[OutputFile]:
        from .anim_pipelines import write_rig
        from .character import _pose_sheet

        sheet = ctx.version_dir / "poses.png"
        _pose_sheet(meshes[SKIN_KEY], rig, clips.clips[::-1][:8], *skin).save(sheet)      # the newest first
        return [*write_rig(ctx, rig, clips, meshes, skin=skin), OutputFile(sheet, "preview", "image/png")]

    def _animations(self, ctx, f: AnimationFile, o: RigImportOptions, into, details) -> list[OutputFile]:
        rig, clips, meshes, skin = self._load(ctx, into)
        new = retarget_file(f, ctx.src, rig, o, {c.name for c in clips.clips})
        if not new:
            raise ValueError(tr("this file has no animation"))
        for c in new:
            clips.upsert(c)
        details["animations"] = [c.name for c in new]
        self._keep_look(ctx, into)
        return self._write(ctx, rig, clips, meshes, skin)

    def _character(self, ctx, glb: Path, o: RigImportOptions, into, details) -> list[OutputFile]:
        model = load_skinned(glb)
        old = self._load(ctx, into) if into else None
        naming = o.names or ("mixamo" if old and "mixamo" in old[0].skin.template else "unreal")
        template = _name_bones(model, "unreal" if naming == "mixamo" else naming)
        turn = _upright({b.name: np.asarray(b.pivot) for b in model.bones})
        if turn is not None:
            m = np.eye(4)
            m[:3, :3] = turn
            place_model(model, m)
        own = old[2][SKIN_KEY] if old else self._mesh_of(ctx, o.mesh_from) if o.mesh_from else None
        h = _height(model.mesh.vertices)
        scale = 1.0
        if own is not None:
            want = _height(own.vertices)
            scale = want / h if h > 0 and abs(want / h - 1) > 0.02 else 1.0
        elif h > 20:                                       # centimetres taken as metres
            scale = 0.01
        if scale != 1.0:
            place_model(model, np.diag([scale, scale, scale, 1.0]))
        if naming == "mixamo":
            template = _name_bones(model, "mixamo")
        rig = Rig(units="m", parts=model.bones, skin=Skin(template=template))
        rank = {b.name: i for i, b in enumerate(rig.bones)}
        joints = np.array([rank[b.name] for b in model.bones], dtype=np.uint16)[model.joints]
        used: set[str] = set()
        f = model.file
        names = _clip_names(f, ctx.src, o, used)
        for c in model.clips:
            c.name = names[c.name]
            c.loop = _is_loop(c.name, o)
        clips = Clips(clips=[c for c in model.clips if c.duration > 0.05])
        details["animations"] = [c.name for c in clips.clips]
        if old:
            carried = self._carry(old, rig, {c.name for c in clips.clips}, ctx)
            clips.clips += carried
            details["carried_over"] = [c.name for c in carried]
            self._keep_look(ctx, into)
        mesh, weights = model.mesh, model.weights
        if own is not None and o.keep_mesh is not False:
            same = self._same_shape(own, mesh)
            if same or o.keep_mesh:
                joints, weights = sk.remap_weights(np.asarray(mesh.vertices), joints, weights, own)
                mesh = own
                details["kept_mesh"] = True
        return self._write(ctx, rig, clips, {SKIN_KEY: mesh}, (joints, weights))

    @staticmethod
    def _mesh_of(ctx: ImportContext, ref: str):
        from .geometry.io import load_mesh

        av = ctx.project.store.get(ref)
        f = av.primary()
        if f is None or not f.path.lower().endswith((".glb", ".gltf")):
            raise ValueError(tr("{ref} is not a 3D model", ref=av.ref))
        return load_mesh(ctx.project.store.file_path(av, f))

    @staticmethod
    def _same_shape(a, b) -> bool:
        """Both meshes cover the same surface in the same pose (within 1% of the height)."""
        from scipy.spatial import cKDTree

        va, vb = np.asarray(a.vertices), np.asarray(b.vertices)
        tol = 0.01 * max(_height(va), 1e-6)
        return all(float(np.percentile(cKDTree(x).query(y)[0], 98)) < tol for x, y in ((va, vb), (vb, va)))

    def _carry(self, old, rig: Rig, have: set[str], ctx: ImportContext) -> list[Clip]:
        """The character's own animations, moved to the new skeleton (its rest pose may differ)."""
        from .geometry.anim import export_glb

        old_rig, old_clips, meshes, skin = old
        todo = [c for c in old_clips.clips if c.name not in have]
        if not todo:
            return []
        tmp = ctx.version_dir / "carry.tmp.glb"
        try:
            export_glb(old_rig, meshes, todo, tmp, skin=skin)
            f = AnimationFile(tmp)
            source = _renamed(f)
            if bone_names.missing(source.names):
                return []
            target = _skeleton(rig)
            loops = {c.name: c.loop for c in todo}
            return [retarget(source, f.clip(n), target, name=n, loop=loops.get(n)) for n in f.clip_names]
        finally:
            tmp.unlink(missing_ok=True)

    @staticmethod
    def _keep_look(ctx: ImportContext, into) -> None:
        for key in ("character", "mesh"):
            if key in into.extra:
                ctx.extra().setdefault(key, into.extra[key])
