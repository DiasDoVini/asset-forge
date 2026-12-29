"""Rig for a character made of parts: one skeleton, one skin per part, extra bones for what hangs or floats.

- Body weights: bone heat on a watertight proxy (Blender) or the built-in solver; each part then gets what suits it: the
  head follows head and neck, rigid items one bone, cloth and long hair chains of bones.
- Extra bones move in every clip: their motion is simulated (gravity, air, the body as capsules) and baked into the keys,
  so it plays anywhere; engines that prefer live physics can drive the same chains.
Names follow the Unreal mannequin; ``weapon_r``/``weapon_l`` hang from the hands like sockets.
"""
from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
import trimesh
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from .. import blender
from ..geometry import skeleton as sk
from ..geometry.anim import Clip, Key, Part, Rig, Skin, Track, join_pieces, world_matrices
from ..geometry.retarget import PRIMARY_CHILD, FINGERS
from .fit import Tones, face_colors, hand_frame, smooth_faces, smoothstep

Log = Callable[[str], None]
CAPE_COLS, CAPE_ROWS = 5, 5
SLOT_BONE = {"head_top": "Head", "face": "Head", "neck": "neck_01", "shoulders": "clavicle", "back": "spine_03", "waist": "spine_01",
             "hip_l": "pelvis", "hip_r": "pelvis"}


@dataclass
class Chains:
    """A sheet of bones: ``joints[c, r]`` for r = 0..rows (the last one is the tip, without a bone)."""
    prefix: str
    parent: str
    joints: np.ndarray
    closed: bool = False              # skirts: the last column is next to the first

    def bone(self, c: int, r: int) -> str:
        return f"{self.prefix}_{c + 1:02d}_{r + 1:02d}"

    @property
    def shape(self) -> tuple[int, int]:
        return self.joints.shape[0], self.joints.shape[1] - 1


@dataclass
class Item:
    name: str
    slot: str
    mesh: trimesh.Trimesh


@dataclass
class Rigged:
    rig: Rig
    mesh: trimesh.Trimesh             # all parts joined (see join_pieces)
    joints: np.ndarray
    weights: np.ndarray
    skeleton: sk.Skeleton             # the humanoid part, for retargeting
    chains: list[Chains] = field(default_factory=list)
    floating: list[str] = field(default_factory=list)
    holding: list[str] = field(default_factory=list)      # hands closed around something: "l", "r"


def bone_id(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "item"


# ---- weights --------------------------------------------------------------------------------------

def _tails(skel: sk.Skeleton) -> dict[str, np.ndarray]:
    pos = {j.name: np.asarray(j.position, dtype=np.float64) for j in skel.joints}
    out = {}
    for j in skel.joints:
        kids = [c.name for c in skel.joints if c.parent == j.name]
        child = PRIMARY_CHILD.get(j.name) if PRIMARY_CHILD.get(j.name) in kids else (kids[0] if kids else None)
        if child:
            out[j.name] = pos[child]
        else:
            back = pos[j.name] - pos[j.parent] if j.parent else np.array([0, 0.05, 0])
            out[j.name] = pos[j.name] + back * 0.6
        if np.linalg.norm(out[j.name] - pos[j.name]) < 1e-4:
            out[j.name] = pos[j.name] + [0, 0.02, 0]
    return out


def body_weights(points: list[trimesh.Trimesh], skel: sk.Skeleton, on_log: Log | None = None) -> list[np.ndarray]:
    """Dense (V, joints) weights of each mesh, solved on all of them together."""
    n = len(skel.joints)
    if blender.available():
        verts = np.vstack([np.asarray(m.vertices) for m in points])
        start = np.cumsum([0] + [len(m.vertices) for m in points])
        faces = np.vstack([np.asarray(m.faces) + s for m, s in zip(points, start)])
        live = [i for i, j in enumerate(skel.joints) if j.deform]
        tails = _tails(skel)
        names = [skel.joints[i].name for i in live]
        by = {j.name: j for j in skel.joints}

        def parent(name: str) -> str | None:
            p = by[name].parent
            while p is not None and p not in names:
                p = by[p].parent
            return p
        try:
            with tempfile.TemporaryDirectory() as tmp:
                src, out = Path(tmp) / "in.npz", Path(tmp) / "out.npz"
                np.savez(src, vertices=verts, faces=faces, heads=[by[k].position for k in names], tails=[tails[k] for k in names])
                blender.run("skin", {"input": str(src), "output": str(out), "names": names, "parents": [parent(k) for k in names]},
                            on_log=on_log)
                with np.load(out) as data:
                    pv, pw = data["vertices"], data["weights"].astype(np.float64)
            ok = pw.sum(1) > 1e-6
            pv, pw = pv[ok], pw[ok] / pw[ok].sum(1, keepdims=True)
            d, i = cKDTree(pv).query(verts, k=6)
            w = 1 / np.maximum(d, 1e-5) ** 2
            solved = np.einsum("vk,vkb->vb", w / w.sum(1, keepdims=True), pw[i])
            full = np.zeros((len(verts), n))
            full[:, live] = solved
            return [full[a:b] for a, b in zip(start[:-1], start[1:])]
        except blender.BlenderError as e:
            if on_log:
                on_log(f"{e}; using the built-in weights")
    elif on_log:
        on_log("Blender not found: using the built-in weights (Blender gives cleaner shoulders and hips on layered clothes)")
    out = []
    for m in points:
        bare = trimesh.Trimesh(np.asarray(m.vertices), np.asarray(m.faces), process=False)
        j, w = sk.skin_weights(bare, skel, method="heat")
        full = np.zeros((len(m.vertices), n))
        np.add.at(full, (np.arange(len(j))[:, None], j), w)
        out.append(full)
    return out


def _sheet_weights(u: np.ndarray, t: np.ndarray, cols: int, rows: int, closed: bool = False) -> np.ndarray:
    """(V, cols, rows) weights of points at (u, t) in 0..1 of a sheet of bones: bilinear between bone middles."""
    out = np.zeros((len(u), cols, rows))
    x = u * cols - 0.5 if closed else np.clip(u, 0, 1) * (cols - 1)
    y = np.clip(t * rows - 0.5, 0, rows - 1)
    c0, r0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - c0, y - r0
    k = np.arange(len(u))
    for dc, wc in ((0, 1 - fx), (1, fx)):
        c = (c0 + dc) % cols if closed else np.clip(c0 + dc, 0, cols - 1)
        for dr, wr in ((0, 1 - fy), (1, fy)):
            out[k, c, np.clip(r0 + dr, 0, rows - 1)] += wc * wr
    return out


def _sheet_joints(points: np.ndarray, u: np.ndarray, t: np.ndarray, cols: int, rows: int, closed: bool = False) -> np.ndarray:
    """Joint positions of a sheet: local averages of the surface at regular (u, t)."""
    out = np.empty((cols, rows + 1, 3))
    cu = (np.arange(cols) + 0.5) / cols if closed else np.linspace(0, 1, cols)
    for c in range(cols):
        for r in range(rows + 1):
            du = u - cu[c]
            if closed:
                du = (du + 0.5) % 1 - 0.5
            d2 = (du * cols) ** 2 + ((t - r / rows) * rows * 1.5) ** 2
            near = np.argsort(d2)[:24]
            w = np.exp(-d2[near] * 6)
            out[c, r] = (points[near] * w[:, None]).sum(0) / max(w.sum(), 1e-12)
    return out


# ---- building ------------------------------------------------------------------------------------

def _diffuse(mesh: trimesh.Trimesh, values: np.ndarray, steps: int) -> np.ndarray:
    """Values averaged over the surface; copies of a vertex at texture seams get the same one, so seams stay closed."""
    from scipy.sparse import coo_matrix, diags

    key = np.round(np.asarray(mesh.vertices) / max(float(mesh.scale), 1e-9) * 1e6).astype(np.int64)
    _, first, ids = np.unique(key, axis=0, return_index=True, return_inverse=True)
    ids = ids.ravel()
    f = ids[np.asarray(mesh.faces)]
    a, b = f[:, [0, 1, 2]].ravel(), f[:, [1, 2, 0]].ravel()
    A = coo_matrix((np.ones(2 * len(a)), (np.r_[a, b], np.r_[b, a])), shape=(len(first),) * 2).tocsr()
    A.data[:] = 1
    A = diags(1 / np.maximum(np.asarray(A.sum(1)).ravel(), 1)) @ A
    x = values[first]
    for _ in range(steps):
        x = 0.5 * x + 0.5 * (A @ x)
    return x[ids]


def firm_chest(points: np.ndarray, weights: np.ndarray, index: dict[str, int], pos: dict[str, np.ndarray]) -> np.ndarray:
    """The trunk bends at the waist and the rib cage stays in one piece.

    Heat spreads the bend over the whole trunk, which squeezes a breastplate or an emblem like rubber.
    """
    low, top = pos["pelvis"][1], pos["neck_01"][1]
    share = smoothstep(((points[:, 1] - low) / max(top - low, 1e-6) - 0.2) / 0.25)[:, None]
    out = weights.copy()
    below = [index[k] for k in ("pelvis", "spine_01", "spine_02") if k in index]
    out[:, index["spine_03"]] += (weights[:, below] * share).sum(1)
    out[:, below] *= 1 - share
    return out


def follow_cover(mesh: trimesh.Trimesh, weights: np.ndarray, pos: dict[str, np.ndarray], H: float) -> tuple[trimesh.Trimesh, np.ndarray]:
    """(mesh, weights) where the legs under a hanging layer (tabard, apron, coat) do not poke through it.

    What is covered moves more like the cover and is tucked in a little: nobody sees it.
    """
    v, n = np.asarray(mesh.vertices), np.asarray(mesh.vertex_normals)
    hip = max(pos["thigh_l"][1], pos["thigh_r"][1])
    knee = min(pos["calf_l"][1], pos["calf_r"][1])
    zone = np.nonzero((v[:, 1] < hip + 0.04 * H) & (v[:, 1] > knee))[0]
    if len(zone) < 50:
        return mesh, weights
    cover, found = np.zeros((len(zone), weights.shape[1])), np.zeros(len(zone), bool)
    middle = float(np.mean(np.percentile(v[zone, 2], (15, 85))))
    for way in (1, -1):                                             # seen from the front, then from behind
        side = np.nonzero((n[zone, 2] * way > 0.25) & ((v[zone, 2] - middle) * way > 0))[0]    # not the inside of the cover
        if len(side) < 20:
            continue
        p, depth = v[zone[side]], v[zone[side], 2] * way
        gap, k = cKDTree(p[:, :2]).query(p[:, :2], k=min(24, len(side)), distance_upper_bound=0.01 * H)
        ahead = np.where(np.isfinite(gap), depth[np.minimum(k, len(side) - 1)] - depth[:, None], 0)
        ahead[(ahead < 0.006 * H) | (ahead > 0.075 * H)] = 0
        over = ahead.max(1) > 0
        best = side[k[np.arange(len(side)), ahead.argmax(1)][over]]
        cover[side[over]], found[side[over]] = weights[zone[best]], True
    if not found.any():
        return mesh, weights
    fade = smoothstep((v[zone, 1] - knee) / (0.35 * max(hip - knee, 1e-6)))
    share, target = np.zeros((len(v), 1)), weights.copy()
    share[zone[found], 0] = fade[found]
    target[zone[found]] = cover[found]
    mixed = weights * (1 - share) + target * share
    smooth = _diffuse(mesh, np.hstack([mixed, share, n * share]), 6)
    count = weights.shape[1]
    near = np.clip(smooth[:, [count]] * 3, 0, 1)
    tucked = mesh.copy()
    tucked.vertices = v - 0.014 * H * smooth[:, count + 1:]
    return tucked, weights * (1 - near) + smooth[:, :count] * near


def _hanging_hair(head: trimesh.Trimesh, pos: dict[str, np.ndarray], H: float, strands: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """(mask, u, t) of hair that falls below the jaw, None when there is not enough of it."""
    v = np.asarray(head.vertices)
    neck, top = pos["neck_01"], pos["Head"]
    level = top[1] + 0.01 * H
    r = np.hypot(v[:, 0] - neck[0], v[:, 2] - neck[2])
    ang = np.arctan2(v[:, 0] - neck[0], -(v[:, 2] - neck[2]))        # 0 = straight back
    column = np.percentile(r[np.abs(v[:, 1] - neck[1]) < 0.01 * H], 30) if (np.abs(v[:, 1] - neck[1]) < 0.01 * H).any() else 0.03 * H
    mask = (v[:, 1] < level) & (r > 1.35 * column) & (np.abs(ang) < 2.4) & strands
    low = float(v[mask, 1].min()) if mask.any() else level
    if mask.mean() < 0.03 or level - low < 0.06 * H:
        return None
    return mask, np.clip(ang / 4.8 + 0.5, 0, 1), np.clip((level - v[:, 1]) / (level - low), 0, 1)


def build(body: trimesh.Trimesh, head: trimesh.Trimesh, skel: sk.Skeleton, items: list[Item], cape: trimesh.Trimesh | None,
          *, hair: bool = True, tones: Tones | None = None, units: str = "m", on_log: Log | None = None) -> Rigged:
    pos = {j.name: np.asarray(j.position, dtype=np.float64) for j in skel.joints}
    H = max(pos["Head"][1] * 1.15, 1e-6)
    index = {j.name: i for i, j in enumerate(skel.joints)}
    parts = [Part(name=j.name, pivot=tuple(map(float, j.position)), parent=j.parent, source="bone", deform=j.deform) for j in skel.joints]
    wb, wh = body_weights([body, head], skel, on_log)
    body, wb = follow_cover(body, firm_chest(np.asarray(body.vertices), wb, index, pos), pos, H)

    # head: neck below, head above, and the body's own weights where the two meet
    hv = np.asarray(head.vertices)
    seam = float(np.percentile(hv[np.hypot(hv[:, 0] - pos["neck_01"][0], hv[:, 2] - pos["neck_01"][2]) < 0.05 * H, 1], 0.5))
    up = smoothstep((hv[:, 1] - (pos["neck_01"][1] + 0.3 * (pos["Head"][1] - pos["neck_01"][1]))) / max(0.9 * (pos["Head"][1] - pos["neck_01"][1]), 1e-6))
    far = smoothstep((np.hypot(hv[:, 0] - pos["neck_01"][0], hv[:, 2] - pos["neck_01"][2]) - 0.05 * H) / (0.02 * H))
    strands = np.ones(len(hv), bool)
    if tones is not None:
        strands[:] = False
        strands[np.asarray(head.faces)[smooth_faces(head, tones.is_hair(face_colors(head))) > 0.5].ravel()] = True
    low_skin = ~strands & (hv[:, 1] < pos["neck_01"][1])
    up = np.maximum(up, far * ~low_skin)                    # hair and beard hang from the head, not from the neck
    on_body = far * low_skin                                # shoulders that came with the head move with the body's
    far = far * ~low_skin
    ideal = np.zeros_like(wh)
    ideal[:, index["Head"]], ideal[:, index["neck_01"]] = up, 1 - up
    _, near = cKDTree(np.asarray(body.vertices)).query(hv)
    own = ((smoothstep((hv[:, 1] - seam) / (0.03 * H)) * (1 - far) + far) * (1 - on_body))[:, None]
    wh = _diffuse(head, ideal * own + wb[near] * (1 - own), 4)

    dense: dict[str, tuple[trimesh.Trimesh, dict[str, np.ndarray]]] = {}

    def humanoid(w: np.ndarray) -> dict[str, np.ndarray]:
        return {j.name: w[:, i] for i, j in enumerate(skel.joints) if w[:, i].any()}

    chains: list[Chains] = []
    floating: list[str] = []
    holding: list[str] = []

    def add_chain(ch: Chains) -> None:
        chains.append(ch)
        for c in range(ch.shape[0]):
            for r in range(ch.shape[1]):
                parts.append(Part(name=ch.bone(c, r), pivot=tuple(map(float, ch.joints[c, r])),
                                  parent=ch.bone(c, r - 1) if r else ch.parent, source="bone"))

    def sheet(ch: Chains, w: np.ndarray) -> dict[str, np.ndarray]:
        return {ch.bone(c, r): w[:, c, r] for c in range(ch.shape[0]) for r in range(ch.shape[1])}

    dense["body"] = (body, humanoid(wb))
    head_w = humanoid(wh)
    found = _hanging_hair(head, pos, H, strands) if hair else None
    if found:
        mask, u, t = found
        ch = Chains("hair", "Head", _sheet_joints(hv[mask], u[mask], t[mask], 5, 3))
        add_chain(ch)
        share = _diffuse(head, smoothstep(t / 0.4) * mask, 25)         # no hard border with what stays on the head
        head_w = {k: w * (1 - share) for k, w in head_w.items()}
        head_w.update(sheet(ch, _sheet_weights(u, t, 5, 3) * share[:, None, None]))
        if on_log:
            on_log("long hair: 5 chains of 3 bones")
    dense["head"] = (head, head_w)
    if cape is not None:
        uv = np.asarray(cape.visual.uv)
        u, t = np.clip(((uv[:, 0] % 0.5) - 0.01) / 0.48, 0, 1), np.clip(1 - (uv[:, 1] - 0.01) / 0.98, 0, 1)
        ch = Chains("cape", "spine_03", _sheet_joints(np.asarray(cape.vertices), u, t, CAPE_COLS, CAPE_ROWS))
        add_chain(ch)
        # its top lies on the shoulders and moves with them; the rest hangs from the bones
        _, under = cKDTree(np.asarray(body.vertices)).query(np.asarray(cape.vertices))
        rests = 1 - smoothstep(t / 0.4)
        w = {k: x * (1 - rests) for k, x in sheet(ch, _sheet_weights(u, t, CAPE_COLS, CAPE_ROWS)).items()}
        dense["cape"] = (cape, w | humanoid(_diffuse(cape, wb[under], 12) * rests[:, None]))
    used = {"body", "head", "cape"}
    for it in items:
        key = bone_id(it.name)
        while key in used:
            key += "_2"
        used.add(key)
        v = np.asarray(it.mesh.vertices)
        ones = np.ones(len(v))
        if it.slot in ("hand_r", "hand_l"):
            side = it.slot[-1]
            bone = f"weapon_{side}"
            if not any(p.name == bone for p in parts):
                parts.append(Part(name=bone, pivot=tuple(map(float, hand_frame(pos, side)[0])), parent=f"hand_{side}", source="bone"))
                holding.append(side)
            dense[key] = (it.mesh, {bone: ones})
        elif it.slot == "floating":
            bone = f"prop_{key}"
            parts.append(Part(name=bone, pivot=tuple(map(float, v.mean(0))), parent="spine_03", source="bone"))
            floating.append(bone)
            dense[key] = (it.mesh, {bone: ones})
        elif it.slot == "skirt":
            hip = pos["pelvis"]
            u = np.arctan2(v[:, 0] - hip[0], v[:, 2] - hip[2]) / (2 * np.pi) + 0.5
            t = np.clip((v[:, 1].max() - v[:, 1]) / max(np.ptp(v[:, 1]), 1e-9), 0, 1)
            ch = Chains(key, "pelvis", _sheet_joints(v, u, t, 8, 3, closed=True), closed=True)
            add_chain(ch)
            dense[key] = (it.mesh, sheet(ch, _sheet_weights(u, t, 8, 3, closed=True)))
        elif it.slot == "shoulders":
            left = smoothstep((v[:, 0] - pos["spine_03"][0]) / (0.05 * H) + 0.5)
            dense[key] = (it.mesh, {f"clavicle_{s}": 0.65 * w for s, w in (("l", left), ("r", 1 - left))}
                          | {f"upperarm_{s}": 0.35 * w for s, w in (("l", left), ("r", 1 - left))})
        else:
            dense[key] = (it.mesh, {SLOT_BONE.get(it.slot, "spine_03"): ones})

    rig = Rig(units=units, parts=parts, skin=Skin(template=skel.template))
    order = {b.name: i for i, b in enumerate(rig.bones)}
    J, W = [], []
    for mesh, weights in dense.values():
        j, w = _top4(weights, order, len(mesh.vertices))
        J.append(j)
        W.append(w)
    return Rigged(rig, join_pieces({k: m for k, (m, _) in dense.items()}), np.vstack(J), np.vstack(W), skel, chains, floating, holding)


def _top4(weights: dict[str, np.ndarray], order: dict[str, int], count: int) -> tuple[np.ndarray, np.ndarray]:
    full = np.column_stack(list(weights.values()))
    ids = np.array([order[k] for k in weights])
    k = min(4, full.shape[1])
    top = np.argpartition(-full, k - 1, axis=1)[:, :k]
    w = np.take_along_axis(full, top, axis=1)
    w[w < 0.01] = 0
    j = ids[top]
    if k < 4:
        w, j = np.pad(w, ((0, 0), (0, 4 - k))), np.pad(j, ((0, 0), (0, 4 - k)))
    s = w.sum(1, keepdims=True)
    w = np.where(s > 0, w / np.maximum(s, 1e-12), [[1, 0, 0, 0]])
    j = np.where(w > 0, j, 0) if count else j
    return j.astype(np.uint16), w.astype(np.float32)


# ---- motion of the extra bones -----------------------------------------------------------------------

def _capsules(rigged: Rigged) -> list[tuple[str, np.ndarray, np.ndarray, float]]:
    """(bone, ends in the bind pose, radius) for the limbs and trunk the cloth must not enter."""
    from ..geometry.anim import skin_pieces

    pos = {b.name: np.asarray(b.pivot) for b in rigged.rig.bones}
    body = skin_pieces(rigged.mesh)["body"]
    n = len(body.vertices)
    v = np.asarray(body.vertices)
    main = rigged.joints[np.arange(n), np.argmax(rigged.weights[:n], axis=1)]
    order = {b.name: i for i, b in enumerate(rigged.rig.bones)}
    out = []
    for a, b in (("pelvis", "spine_02"), ("spine_02", "spine_03"), ("spine_03", "neck_01"), ("thigh_l", "calf_l"), ("thigh_r", "calf_r"),
                 ("calf_l", "foot_l"), ("calf_r", "foot_r")):
        if a not in pos or b not in pos:
            continue
        pts = v[main == order[a]]
        if len(pts) < 20:
            continue
        d = pos[b] - pos[a]
        t = np.clip(((pts - pos[a]) @ d) / max(d @ d, 1e-12), 0, 1)
        away = pts - pos[a] - t[:, None] * d
        dist = np.linalg.norm(away, axis=1)
        behind = -away[:, 2] > 0.75 * dist                       # what the cloth rests on is the back
        out.append((a, pos[a], pos[b], float(np.percentile(dist[behind] if behind.sum() > 10 else dist, 80))))
    return out


def _wind(pose: dict[str, np.ndarray], fps: float) -> float:
    """Speed (m/s) an in-place walk or run stands for: how fast the planted foot slides back."""
    if "foot_l" not in pose:
        return 0.0
    l, r = pose["foot_l"][:, :3, 3], pose["foot_r"][:, :3, 3]
    if len(l) < 6:
        return 0.0
    vl, vr = np.gradient(l[:, 2]) * fps, np.gradient(r[:, 2]) * fps
    planted = np.where(l[:, 1] < r[:, 1], vl, vr)
    return float(np.clip(-np.median(planted), 0, 6))


def simulate(rigged: Rigged, clip: Clip, ch: Chains, capsules, fps: float = 30.0) -> list[Track]:
    """Keys of a sheet of bones in ``clip``: points hang from the parent bone, pulled by gravity and air."""
    frames = max(2, int(round(clip.duration * fps)) + 1)
    times = np.linspace(0, clip.duration, frames)
    names = {ch.parent, "foot_l", "foot_r"} | {c[0] for c in capsules}
    worlds = [world_matrices(rigged.rig, clip, float(t)) for t in times]
    pose = {n: np.array([w[n] for w in worlds]) for n in names if n in worlds[0]}
    pivot = {b.name: np.asarray(b.pivot) for b in rigged.rig.bones}
    C, R = ch.shape
    rest = ch.joints                                              # (C, R + 1, 3)
    P = pose[ch.parent]
    parent_pos = np.einsum("fab,crb->fcra", P[:, :3, :3], rest - pivot[ch.parent]) + P[:, None, None, :3, 3]
    seg = np.linalg.norm(np.diff(rest, axis=1), axis=2)
    side = np.linalg.norm(rest - np.roll(rest, -1, axis=0), axis=2)
    air = np.array([0, 0, -_wind(pose, fps) if clip.loop else 0.0])
    sub, passes = 3, 2 if clip.loop else 1
    dt = 1 / (fps * sub)
    x = parent_pos[0].copy()
    speed = np.zeros_like(x)
    ends = (0.05, 0.008) if ch.prefix == "hair" else (0.02, 0.0004)   # share of the modelled shape taken back per step
    stiff = np.geomspace(*ends, R + 1)[None, :, None]
    caps = [(pose[n], a - pivot[n], b - pivot[n], r) for n, a, b, r in capsules]
    history = np.empty((frames, C, R + 1, 3))

    def step(f0: int, f1: int, k: float) -> None:
        nonlocal x, speed
        target = parent_pos[f0] * (1 - k) + parent_pos[f1] * k
        prev = x.copy()
        speed += dt * (np.array([0, -9.8, 0]) + 2.2 * (air - speed))
        x = x + dt * speed
        x += (target - x) * stiff                                 # keeps some of its modelled shape
        x[:, 0] = target[:, 0]
        for _ in range(6):
            for M, a, b, r in caps:
                A = (M[f0, :3, :3] @ a + M[f0, :3, 3]) * (1 - k) + (M[f1, :3, :3] @ a + M[f1, :3, 3]) * k
                B = (M[f0, :3, :3] @ b + M[f0, :3, 3]) * (1 - k) + (M[f1, :3, :3] @ b + M[f1, :3, 3]) * k
                d = B - A
                s = np.clip(((x - A) @ d) / max(d @ d, 1e-12), 0, 1)
                out = x - A - s[..., None] * d
                dist = np.linalg.norm(out, axis=2)
                push = np.maximum(r - dist, 0)
                push[:, 0] = 0
                x += out / np.maximum(dist, 1e-6)[..., None] * push[..., None]
            last = C if ch.closed else C - 1
            nxt = (np.arange(last) + 1) % C                        # neighbours stay together
            d = x[nxt] - x[:last]
            ln = np.linalg.norm(d, axis=2)
            fix = d * (0.25 * (1 - side[:last] / np.maximum(ln, 1e-6)))[..., None]
            fix[:, 0] = 0
            np.add.at(x, np.arange(last), fix)
            np.add.at(x, nxt, -fix)
            for r in range(1, R + 1):                              # fixed length, from the top down
                d = x[:, r] - x[:, r - 1]
                x[:, r] = x[:, r - 1] + d * (seg[:, r - 1] / np.maximum(np.linalg.norm(d, axis=1), 1e-6))[:, None]
        x[..., 1] = np.maximum(x[..., 1], 0.01)
        speed = (x - prev) / dt
        limit = np.linalg.norm(speed, axis=2, keepdims=True)
        speed *= np.minimum(1, 12 / np.maximum(limit, 1e-6))

    for _ in range(fps.__int__() * 2):                             # settle on the first pose
        step(0, 0, 0.0)
    for _ in range(passes):
        history[0] = x
        for f in range(1, frames):
            for i in range(sub):
                step(f - 1, f, (i + 1) / sub)
            history[f] = x
    if clip.loop:                                                  # close what little gap is left
        gap = history[0] - history[-1]
        history += gap * smoothstep(np.linspace(0, 1, frames))[:, None, None, None] * 1.0
    return _to_tracks(ch, history, P[:, :3, :3], times)


def _swings(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """(N, 3, 3) smallest rotations taking directions a to b."""
    a = a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-12)
    b = b / np.maximum(np.linalg.norm(b, axis=1, keepdims=True), 1e-12)
    q = np.column_stack([np.cross(a, b), 1 + (a * b).sum(1)])
    q[q[:, 3] < 1e-6] = [1, 0, 0, 0]
    return Rotation.from_quat(q).as_matrix()


def _to_tracks(ch: Chains, x: np.ndarray, parent: np.ndarray, times: np.ndarray, every: int = 2) -> list[Track]:
    keep = np.unique(np.append(np.arange(0, len(times), every), len(times) - 1))
    x, parent, times = x[keep], parent[keep], times[keep]
    tracks = []
    for c in range(ch.shape[0]):
        above = parent
        for r in range(ch.shape[1]):
            bone_rest = ch.joints[c, r + 1] - ch.joints[c, r]
            now = _swings(np.einsum("fab,b->fa", above, bone_rest), x[:, c, r + 1] - x[:, c, r]) @ above
            local = np.einsum("fba,fbc->fac", above, now)
            euler = np.degrees(np.unwrap(np.radians(Rotation.from_matrix(local).as_euler("XYZ", degrees=True)), axis=0))
            tracks.append(Track(part=ch.bone(c, r), keys=[Key(t=float(t), rotation_deg=tuple(map(float, e))) for t, e in zip(times, euler)]))
            above = now
    return tracks


def grip_tracks(rigged: Rigged, side: str) -> list[Track]:
    """Fingers closed around a handle (constant)."""
    pos = {b.name: np.asarray(b.pivot) for b in rigged.rig.bones}
    if f"index_01_{side}" not in pos:
        return []
    _, along, across, palm = hand_frame(pos, side)
    axis = np.cross(along, palm)
    tracks = []
    for finger in FINGERS:
        for k, angle in zip((1, 2, 3), (62, 78, 45) if finger != "thumb" else (12, 28, 32)):
            name = f"{finger}_0{k}_{side}"
            if name not in pos:
                continue
            turn = Rotation.from_rotvec(np.radians(angle) * axis / np.linalg.norm(axis))
            if finger == "thumb":
                turn = Rotation.from_rotvec(np.radians(angle) * np.cross(across, palm) / np.linalg.norm(np.cross(across, palm)))
            tracks.append(Track(part=name, keys=[Key(t=0.0, rotation_deg=tuple(map(float, turn.as_euler("XYZ", degrees=True))))]))
    return tracks


def float_track(bone: str, clip: Clip, H: float) -> Track:
    """A slow bob that closes with the clip."""
    turns = max(1, round(clip.duration / 2.6))
    ts = np.linspace(0, clip.duration, 8 * turns + 1)
    p = 2 * np.pi * turns * ts / clip.duration
    return Track(part=bone, keys=[Key(t=float(t), position=(0.0, float(0.012 * H * np.sin(a)), 0.0),
                                      rotation_deg=(0.0, float(7 * np.sin(a)), float(3 * np.cos(a)))) for t, a in zip(ts, p)])


def add_motion(rigged: Rigged, clips: list[Clip], *, on_step: Callable[[float], None] | None = None) -> list[Clip]:
    """The clips with fingers closed on held items and motion for cloth, hair and floating props."""
    caps = _capsules(rigged) if rigged.chains else []
    H = float(rigged.mesh.extents[1])
    out = []
    for i, clip in enumerate(clips):
        extra: list[Track] = []
        for side in rigged.holding:
            extra += grip_tracks(rigged, side)
        names = {t.part for t in extra}
        clip = clip.model_copy(update={"tracks": [t for t in clip.tracks if t.part not in names] + extra})
        moving = [t for ch in rigged.chains for t in simulate(rigged, clip, ch, caps)] + [float_track(b, clip, H) for b in rigged.floating]
        out.append(clip.model_copy(update={"tracks": clip.tracks + moving}))
        if on_step:
            on_step((i + 1) / len(clips))
    return out
