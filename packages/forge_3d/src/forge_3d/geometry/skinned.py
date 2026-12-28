"""Bring a skinned GLB made elsewhere (cloud rigging services, DCC tools) into our rig format.

Our skeletons bind with identity rotations: a bone is only a point, and a clip stores how far each bone turned away
from the rest pose. A foreign file has bones with their own axes, units and up direction. What both agree on is where
the skin ends up, so everything is derived from the skinning matrices (joint world matrix x inverse bind matrix).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial.transform import Rotation

from .anim import Clip, Key, Part, Track
from .gltf_anim import AnimationFile, SampledClip, _topological, accessor
from .retarget import _rot, _same_rot, reduce_keys

_PREFIX = re.compile(r"^mixamorig\d*[:_]?")


@dataclass
class SkinnedModel:
    mesh: trimesh.Trimesh                    # rest pose, world space
    bones: list[Part]                        # parents before children
    joints: np.ndarray                       # (V, 4) indices into bones
    weights: np.ndarray                      # (V, 4)
    clips: list[Clip]
    file: AnimationFile
    bind: np.ndarray                         # (J, 4, 4) world bind matrices, in file joint order


def bone_name(name: str) -> str:
    """'mixamorig:LeftArm' -> 'LeftArm': the names the rest of the app knows."""
    return _PREFIX.sub("", name) or name


def _inverse_binds(f: AnimationFile) -> np.ndarray:
    index = f.doc["skins"][0].get("inverseBindMatrices")
    if index is None:
        return np.repeat(np.eye(4)[None], len(f.skeleton.names), axis=0)
    return accessor(f.doc, f.blob, index).reshape(-1, 4, 4).transpose(0, 2, 1)


def _bind_world(f: AnimationFile, fallback: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """(world matrices of the joints in the pose the skin was bound in, matrix that puts the skin in the world).

    When the nodes rest in the bind pose, every skinning matrix is the same one: the placement of the whole model.
    A file whose nodes rest in some other pose (the first frame of its animation) needs ``fallback``, the placement
    found in another file of the same rig."""
    ibm = _inverse_binds(f)
    skinning = f.skeleton.bind_world @ ibm
    spread = float(np.abs(skinning - skinning[0]).max())
    size = float(np.ptp(f.skeleton.bind_positions, axis=0).max()) or 1.0
    if spread <= 0.01 * max(size, 1e-6):
        place = skinning[0]
    elif fallback is not None:
        place = fallback
    else:
        place = f.skeleton.above[f.skeleton.parents.index(-1)]
    return place[None] @ np.linalg.inv(ibm), place


def _skinned_meshes(f: AnimationFile, place: np.ndarray) -> tuple[trimesh.Trimesh, np.ndarray, np.ndarray]:
    scene = trimesh.load(f.path, file_type="glb", force="scene", process=False)
    geoms = [x for x in scene.geometry.values() if isinstance(x, trimesh.Trimesh)]
    prims = [p for m in f.doc["meshes"] for p in m["primitives"] if p.get("mode", 4) == 4]
    counts = [f.doc["accessors"][p["attributes"]["POSITION"]]["count"] for p in prims]
    if [len(x.vertices) for x in geoms] != counts:
        raise ValueError("could not match the file's meshes with their skin weights")
    meshes, joints, weights = [], [], []
    for geom, prim in zip(geoms, prims):
        at = prim["attributes"]
        if "JOINTS_0" not in at or "WEIGHTS_0" not in at:
            continue
        sets = [k for k in range(8) if f"JOINTS_{k}" in at and f"WEIGHTS_{k}" in at]
        j = np.concatenate([accessor(f.doc, f.blob, at[f"JOINTS_{k}"]) for k in sets], axis=1).astype(np.int64)
        w = np.concatenate([accessor(f.doc, f.blob, at[f"WEIGHTS_{k}"]) for k in sets], axis=1)
        top = np.argsort(-w, axis=1, kind="stable")[:, :4]
        j, w = np.take_along_axis(j, top, axis=1), np.take_along_axis(w, top, axis=1)
        total = w.sum(axis=1, keepdims=True)
        w = np.where(total > 1e-9, w / np.maximum(total, 1e-9), np.array([1.0, 0, 0, 0]))
        geom = geom.copy()
        geom.vertices = trimesh.transform_points(accessor(f.doc, f.blob, at["POSITION"]), place)
        meshes.append(geom)
        joints.append(j)
        weights.append(w)
    if not meshes:
        raise ValueError("the file has no skinned mesh")
    whole = meshes[0] if len(meshes) == 1 else trimesh.util.concatenate(meshes)
    if len(whole.vertices) != sum(map(len, joints)):
        raise ValueError("could not join the file's skinned meshes")
    if np.linalg.det(place[:3, :3]) < 0:
        whole.invert()
    return whole, np.concatenate(joints), np.concatenate(weights)


def load_skinned(path: str | Path) -> SkinnedModel:
    f = AnimationFile(path)
    bind, place = _bind_world(f)
    mesh, joints, weights = _skinned_meshes(f, place)
    names = [bone_name(n) for n in f.skeleton.names]
    if len(set(names)) != len(names):
        names = f.skeleton.names if len(set(f.skeleton.names)) == len(names) else [f"{n}_{i}" for i, n in enumerate(names)]
    used = set(np.unique(joints[weights > 1e-4]).tolist())
    order = _topological(f.skeleton.parents)
    bones = [Part(name=names[k], pivot=tuple(map(float, bind[k, :3, 3])), source="bone", deform=k in used,
                  parent=names[f.skeleton.parents[k]] if f.skeleton.parents[k] >= 0 else None) for k in order]
    rank = np.empty(len(order), dtype=np.int64)
    rank[order] = np.arange(len(order))
    model = SkinnedModel(mesh, bones, rank[joints].astype(np.uint16), weights, [], f, bind)
    model.clips = [convert_clip(model, f, n) for n in f.clip_names]
    return model


def clips_from(model: SkinnedModel, path: str | Path) -> list[Clip]:
    """The clips of another file of the same rig (services return each animation as a file of its own)."""
    f = AnimationFile(path)
    return [convert_clip(model, f, n) for n in f.clip_names]


def convert_clip(model: SkinnedModel, f: AnimationFile, name: str, rot_tol_deg: float = 0.4) -> Clip:
    clip: SampledClip = f.clip(name)
    bind, _ = _bind_world(f, model.bind[0] @ _inverse_binds(model.file)[0])
    index = {bone_name(n): k for k, n in enumerate(f.skeleton.names)} | {n: k for k, n in enumerate(f.skeleton.names)}
    ours = {b.name: np.asarray(b.pivot) for b in model.bones}
    shared = [n for n in ours if n in index]
    if not shared:
        raise ValueError(f"animation '{name}' was made for another skeleton")

    def spread(points: np.ndarray) -> float:
        return float(np.linalg.norm(np.ptp(points, axis=0)))

    scale = spread(np.array([ours[n] for n in shared])) / max(spread(bind[[index[n] for n in shared], :3, 3]), 1e-9)
    turned = np.einsum("tjab,jcb->tjac", _rot(clip.world), _rot(bind))     # world rotation away from the bind pose
    pos = clip.world[..., :3, 3] * scale
    size = spread(np.array(list(ours.values()))) or 1.0
    still = np.repeat(np.eye(3)[None], len(clip.times), axis=0)

    tracks = []
    for b in model.bones:
        k = index.get(b.name)
        if k is None:
            continue
        p = index.get(b.parent) if b.parent else None
        parent_rot = turned[:, p] if p is not None else still
        quats = Rotation.from_matrix(np.einsum("tba,tbc->tac", parent_rot, turned[:, k])).as_quat()
        for t in range(1, len(quats)):
            if np.dot(quats[t], quats[t - 1]) < 0:
                quats[t] = -quats[t]
        if p is None:
            offsets = pos[:, k] - bind[k, :3, 3] * scale
        else:
            offsets = np.einsum("tba,tb->ta", parent_rot, pos[:, k] - pos[:, p]) - (bind[k, :3, 3] - bind[p, :3, 3]) * scale
        if np.abs(offsets).max() < 0.002 * size:
            offsets = None                                                    # bones keep their length
        keep = reduce_keys(clip.times, quats, offsets, rot_tol_deg, 0.001 * size)
        if offsets is None and all(_same_rot(quats[i], np.array([0, 0, 0, 1.0]), rot_tol_deg) for i in keep):
            continue
        euler = Rotation.from_quat(quats[keep]).as_euler("XYZ", degrees=True)
        tracks.append(Track(part=b.name, keys=[
            Key(t=round(float(clip.times[i]), 4), rotation_deg=tuple(round(float(x), 3) for x in euler[n]),
                position=tuple(round(float(x), 5) for x in offsets[i]) if offsets is not None else (0.0, 0.0, 0.0))
            for n, i in enumerate(keep)]))
    return Clip(name=name, duration=max(clip.duration, 1e-3), loop=False, tracks=tracks)


def place_model(model: SkinnedModel, matrix: np.ndarray) -> None:
    """Move, turn and scale the whole character (uniform scale), clips included. In place."""
    s = float(np.cbrt(abs(np.linalg.det(matrix[:3, :3]))))
    turn = matrix[:3, :3] / s
    model.mesh.apply_transform(matrix)
    for b in model.bones:
        b.pivot = tuple(map(float, trimesh.transform_points([b.pivot], matrix)[0]))
    for clip in model.clips:
        for track in clip.tracks:
            for key in track.keys:
                r = turn @ Rotation.from_euler("XYZ", key.rotation_deg, degrees=True).as_matrix() @ turn.T
                key.rotation_deg = tuple(round(float(x), 3) for x in Rotation.from_matrix(r).as_euler("XYZ", degrees=True))
                key.position = tuple(round(float(x), 5) for x in s * (turn @ np.asarray(key.position)))
