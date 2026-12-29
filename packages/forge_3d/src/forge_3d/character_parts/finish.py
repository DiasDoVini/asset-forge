"""3d.character_finish: rig, animations, checks, previews and game files of an assembled character."""
from __future__ import annotations

import io
import json
import struct
from pathlib import Path

import numpy as np
import trimesh
from forge_core import Context, OutputFile, Pipeline, PipelineParams
from PIL import Image
from pydantic import Field

from ..anim_pipelines import write_rig
from ..character import AnimationChoice, _clips_for
from ..geometry.anim import SKIN_KEY, Clips, export_glb, join_pieces, skin_pieces
from ..geometry.deform import deformation_report, pose_vertices, skinning_matrices
from ..geometry.lod import make_lod
from ..geometry.skeleton import remap_weights
from ..pipelines import input_file, jsonable, write_report
from . import fit
from .assemble import PART_FILE, load_parts, skeleton_from
from .previews import render_shots, strip
from .rig import Item, add_motion, build


class FinishParams(PipelineParams):
    animations: AnimationChoice = Field(default_factory=lambda: AnimationChoice(sets=["basic"]))
    hair_bones: bool = Field(True, description="chains of bones for hair that hangs below the jaw")
    lods: list[int] = Field(default_factory=lambda: [50_000, 20_000, 7_000], description=(
        "triangles of the lighter versions (LOD1, LOD2...), with textures baked again; empty = none"))
    previews: bool = Field(True, description="turntable, face close-up and pose sheet (needs Blender)")


def compact_glb(path: Path, quality: int = 92) -> None:
    """Re-encode the textures of a GLB as JPEG, in place: several times smaller, read by every engine."""
    raw = path.read_bytes()
    jlen = struct.unpack("<I", raw[12:16])[0]
    doc = json.loads(raw[20:20 + jlen])
    blob = raw[28 + jlen:]
    images = {im["bufferView"]: im for im in doc.get("images", []) if "bufferView" in im}
    out = bytearray()
    for i, view in enumerate(doc["bufferViews"]):
        start = view.get("byteOffset", 0)
        data = blob[start:start + view["byteLength"]]
        if i in images:
            buf = io.BytesIO()
            Image.open(io.BytesIO(data)).convert("RGB").save(buf, "JPEG", quality=quality, subsampling=0)
            if buf.tell() < len(data):
                data = buf.getvalue()
                images[i]["mimeType"] = "image/jpeg"
        while len(out) % 4:
            out.append(0)
        view["byteOffset"], view["byteLength"] = len(out), len(data)
        out += data
    while len(out) % 4:
        out.append(0)
    doc["buffers"][0]["byteLength"] = len(out)
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(out)) + struct.pack("<II", len(text), 0x4E4F534A) + text
                     + struct.pack("<II", len(out), 0x004E4942) + bytes(out))


def clipping_report(rigged, clips, samples: int = 5) -> dict:
    """How deep the added pieces go into the body and head while the clips play."""
    pieces = skin_pieces(rigged.mesh)
    spans, start = {}, 0
    for name, m in pieces.items():
        spans[name] = (start, start + len(m.vertices))
        start += len(m.vertices)
    out = {}
    names = [n for n in pieces if n not in ("body", "head")]
    if not names or not clips:
        return out
    verts = np.asarray(rigged.mesh.vertices)
    solid_faces = np.vstack([np.asarray(pieces["body"].faces) + spans["body"][0], np.asarray(pieces["head"].faces) + spans["head"][0]])
    for clip in clips:
        for t in np.linspace(0, clip.duration, samples, endpoint=not clip.loop):
            v = pose_vertices(verts, rigged.joints, rigged.weights, skinning_matrices(rigged.rig, clip, float(t)))
            solid = trimesh.Trimesh(v, solid_faces, process=False)
            for n in names:
                a, b = spans[n]
                share, depth = fit.clipping(trimesh.Trimesh(v[a:b], pieces[n].faces, process=False), solid, 2500)
                cur = out.setdefault(n, {"worst_inside_pct": 0.0, "worst_depth_cm": 0.0, "clip": None, "mean_inside_pct": []})
                cur["mean_inside_pct"].append(100 * share)
                if 100 * share > cur["worst_inside_pct"]:
                    cur.update(worst_inside_pct=round(100 * share, 1), worst_depth_cm=round(100 * depth, 1), clip=clip.name)
    for r in out.values():
        r["mean_inside_pct"] = round(float(np.mean(r["mean_inside_pct"])), 1)
    return out


class CharacterFinish(Pipeline):
    id = "3d.character_finish"
    title = "Finish character"
    description = ("Turn an assembled character (from 3d.character_assemble) into a game character: skeleton with Unreal mannequin "
                   "names and finger bones, skin weights, bone chains for cape, skirt and long hair, weapon bones in the hands, "
                   "library animations with the cloth motion baked in, clipping and deformation report, turntable, face and pose "
                   "previews, and game files with levels of detail (SK_<name>.glb, SK_<name>_LOD1.glb...).")
    resources = {"cpu"}
    kind = "animation"
    Params = FinishParams
    requires_input = True

    def default_slug(self, params: FinishParams) -> str:
        return (params.input_asset or "character").split("@")[0].removesuffix("-assembled") + "-character"

    def run(self, ctx: Context, params: FinishParams) -> list[OutputFile]:
        source = next((f for f in ctx.input_files() if f.name == PART_FILE), None)
        if source is None:
            raise ValueError("the input must be an assembled character (3d.character_assemble)")
        info = json.loads(source.read_text(encoding="utf-8"))
        parts = load_parts(input_file(ctx))
        body, head, cape = parts.pop("body"), parts.pop("head"), parts.pop("cape", None)
        skel = skeleton_from(info)
        t = info["neck"].get("tones")
        ctx.progress(0.03, "skeleton and weights")
        rigged = build(body, head, skel, [Item(n, info["slots"].get(n, "back"), m) for n, m in parts.items()], cape,
                       hair=params.hair_bones, tones=fit.Tones(np.array(t["skin"]), np.array(t["hair"])) if t else None, on_log=ctx.log)
        ctx.log(f"{len(rigged.rig.bones)} bones; {len(rigged.mesh.faces)} triangles in {len(skin_pieces(rigged.mesh))} meshes")
        clips = _clips_for(params.animations, skel, ctx, (0.12, 0.22))
        ctx.progress(0.22, "cloth and prop motion")
        clips = add_motion(rigged, clips, on_step=lambda v: (ctx.check_cancelled(), ctx.progress(0.22 + 0.2 * v, "cloth and prop motion")))
        files: list[OutputFile] = []
        report: dict = {"clipping_rest": info["clipping"], "bones": len(rigged.rig.bones),
                        "triangles": {n: len(m.faces) for n, m in skin_pieces(rigged.mesh).items()}}
        if clips:
            ctx.progress(0.44, "checking deformation and clipping")
            d = deformation_report(rigged.mesh, rigged.rig, clips, rigged.joints, rigged.weights, samples=8)
            report["deformation"] = {"grade": d["grade"], "worst_ratio": d["worst_ratio"], "clips": [c for c in d["clips"] if c["grade"] != "ok"]}
            report["clipping"] = clipping_report(rigged, clips)
            ctx.log(f"deformation: {d['grade']}")
            for n, c in report["clipping"].items():
                ctx.log(f"{n}: on average {c['mean_inside_pct']}% inside the body while moving, at worst {c['worst_inside_pct']}% ({c['clip']})")
        ctx.progress(0.52, "writing the animated model")
        out = write_rig(ctx, rigged.rig, Clips(clips=clips), {SKIN_KEY: rigged.mesh}, skin=(rigged.joints, rigged.weights))
        name = "".join(w.capitalize() for w in ctx.slug.split("-"))
        game = ctx.version_dir / f"SK_{name}.glb"
        game.write_bytes((ctx.version_dir / "animated.glb").read_bytes())
        compact_glb(game)
        files.append(OutputFile(game, "source", "model/gltf-binary"))
        report["files"] = {game.name: {"triangles": len(rigged.mesh.faces), "megabytes": round(game.stat().st_size / 1e6, 1)}}
        for i, budget in enumerate(params.lods, 1):
            ctx.check_cancelled()
            ctx.progress(0.55 + 0.2 * (i - 1) / len(params.lods), f"level of detail {i}")
            path = ctx.version_dir / f"SK_{name}_LOD{i}.glb"
            mesh = write_lod(rigged, budget, path, texture=max(512, 2048 >> (i - 1)))
            files.append(OutputFile(path, "source", "model/gltf-binary"))
            report["files"][path.name] = {"triangles": len(mesh.faces), "megabytes": round(path.stat().st_size / 1e6, 1)}
        if params.previews:
            ctx.progress(0.77, "previews")
            files += previews(ctx, game, rigged, clips)
        files.append(write_report(ctx, report, "report.json"))
        ctx.meta.setdefault("extra", {})["character"] = jsonable({**report, "skeleton": skel.template, "height": info["height"],
                                                                "naming": "unreal", "joints": len(rigged.rig.bones)})
        return out + files


def write_lod(rigged, budget: int, path: Path, texture: int) -> trimesh.Trimesh:
    pieces = skin_pieces(rigged.mesh)
    area = {n: float(m.area) for n, m in pieces.items()}
    # the head gets three times its share: that is where people look
    weight = {n: a * (3.0 if n == "head" else 1.0) for n, a in area.items()}
    total = sum(weight.values())
    low, J, W, start = {}, [], [], 0
    for n, m in pieces.items():
        end = start + len(m.vertices)
        faces = max(120, int(budget * weight[n] / total))
        size = texture if n in ("head", "body") else max(256, texture // 2)
        lod = make_lod(m, faces, size) if faces < len(m.faces) else m
        j, w = remap_weights(np.asarray(m.vertices), rigged.joints[start:end], rigged.weights[start:end], lod)
        low[n] = lod
        J.append(j)
        W.append(w)
        start = end
    mesh = join_pieces(low)
    export_glb(rigged.rig, {SKIN_KEY: mesh}, [], path, skin=(np.vstack(J), np.vstack(W)))
    compact_glb(path)
    return mesh


POSES = ("idle", "walk", "sprint", "run", "jog", "jump", "crouch", "sword", "punch", "roll", "spell", "sit", "hit", "death")


def previews(ctx: Context, model: Path, rigged, clips) -> list[OutputFile]:
    H = float(rigged.mesh.bounds[1][1])
    head = next(np.asarray(b.pivot) for b in rigged.rig.bones if b.name == "Head")
    whole = {"center": [0, H / 2, 0], "height": 1.08 * H, "width": 400, "height_px": 640}
    face = {"center": [float(head[0]), float(head[1] + 0.25 * (H - head[1])), 0], "height": 0.24 * H, "width": 600, "height_px": 640}
    picked = []
    for word in POSES:
        c = next((c for c in clips if word in c.name.lower() and c not in picked), None)
        if c:
            picked.append(c)
    picked = (picked + [c for c in clips if c not in picked])[:10]
    pose = {"center": [0, 0.5 * H, 0], "height": 1.45 * H, "width": 520, "height_px": 560}
    shots = [{**whole, "yaw": y} for y in range(0, 360, 45)] + [{**face, "yaw": y} for y in (0, 40, 90)]
    shots += [{**pose, "yaw": y, "clip": c.name, "time": c.duration * f} for c in picked for y, f in ((30, 0.35),)]
    images = render_shots(ctx, model, shots)
    if not images:
        return []
    out = []
    for name, sheet in (("poses.png", strip(images[11:], 5, [c.name for c in picked]) if picked else None),
                        ("face.png", strip(images[8:11])), ("turntable.png", strip(images[:8]))):
        if sheet is not None:
            sheet.save(ctx.version_dir / name)
            out.insert(0, OutputFile(ctx.version_dir / name, "preview", "image/png"))
    return out

