"""Geometry of putting a character together: a separately generated head onto a body, and items onto both.

Everything is Y-up, facing +Z, metres, feet at y = 0. The body keeps the small head it was generated with only until it
has told where the real one goes: the detailed head is registered to it (scale, position, pitch), then the body is cut
along its collar or neck and the detailed neck is shaped to meet it.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import trimesh
from PIL import Image
from scipy import ndimage
from scipy.optimize import minimize
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from ..geometry.bridge import weld
from ..geometry.pbr import maps_of, with_maps
from ..geometry.skeleton import _shoulders_and_neck, surface_points
from ..geometry.texture import rasterize_uv, texel_points, texture_image

BINS = 48   # azimuth steps of a neck profile


# ---- mesh helpers ------------------------------------------------------------------------------

def has_uv(mesh: trimesh.Trimesh) -> bool:
    uv = getattr(mesh.visual, "uv", None)
    return mesh.visual.kind == "texture" and uv is not None and len(uv) == len(mesh.vertices)


def rebuild(mesh: trimesh.Trimesh, vertices: np.ndarray, faces: np.ndarray, uv: np.ndarray | None) -> trimesh.Trimesh:
    out = trimesh.Trimesh(vertices, faces, process=False)
    if uv is not None:
        out.visual = trimesh.visual.TextureVisuals(uv=uv, material=mesh.visual.material)
    out.remove_unreferenced_vertices()
    return out


def keep_faces(mesh: trimesh.Trimesh, mask: np.ndarray) -> trimesh.Trimesh:
    return rebuild(mesh, np.asarray(mesh.vertices), np.asarray(mesh.faces)[mask], np.asarray(mesh.visual.uv) if has_uv(mesh) else None)


def clip(mesh: trimesh.Trimesh, signed: np.ndarray, only: np.ndarray | None = None) -> trimesh.Trimesh:
    """Keep the side where ``signed`` (one value per vertex) is positive, cutting the triangles it crosses; positions and
    UVs are interpolated, so the border is clean and textures stay in place. ``only``: faces the cut applies to."""
    v, f = np.asarray(mesh.vertices, dtype=np.float64), np.asarray(mesh.faces)
    uv = np.asarray(mesh.visual.uv, dtype=np.float64) if has_uv(mesh) else None
    s = np.where(np.abs(signed) < 1e-12, 1e-12, signed)
    only = np.ones(len(f), bool) if only is None else only
    inside = (s[f] > 0).sum(1)
    keep = f[(inside == 3) | ~only]
    new_v, new_uv, new_f, cache = [], [], [], {}

    def cross(a: int, b: int) -> int:
        key = (a, b) if a < b else (b, a)
        if key not in cache:
            t = s[a] / (s[a] - s[b])
            cache[key] = len(v) + len(new_v)
            new_v.append(v[a] + t * (v[b] - v[a]))
            if uv is not None:
                new_uv.append(uv[a] + t * (uv[b] - uv[a]))
        return cache[key]

    for tri in f[only & (inside > 0) & (inside < 3)]:
        ring = []
        for a, b in zip(tri, np.roll(tri, -1)):
            if s[a] > 0:
                ring.append(int(a))
            if (s[a] > 0) != (s[b] > 0):
                ring.append(cross(int(a), int(b)))
        new_f += [(ring[0], ring[i], ring[i + 1]) for i in range(1, len(ring) - 1)]
    if new_v:
        v = np.vstack([v, new_v])
        uv = np.vstack([uv, new_uv]) if uv is not None else None
        keep = np.vstack([keep, np.asarray(new_f, dtype=keep.dtype)])
    return rebuild(mesh, v, keep, uv)


def even_rim(mesh: trimesh.Trimesh, near: np.ndarray, passes: int = 30) -> trimesh.Trimesh:
    """Smooth the open borders among the vertices ``near`` (mask): the teeth that cutting whole triangles leaves behind."""
    _, wf, _ = weld(mesh)
    wf, f = np.asarray(wf), np.asarray(mesh.faces)
    n = int(wf.max()) + 1
    ids = np.zeros(len(mesh.vertices), dtype=np.int64)
    ids[f.ravel()] = wf.ravel()
    e = np.sort(np.vstack([wf[:, [0, 1]], wf[:, [1, 2]], wf[:, [2, 0]]]), axis=1)
    e, count = np.unique(e, axis=0, return_counts=True)
    e = e[(count == 1) & (e[:, 0] != e[:, 1])]
    if not len(e):
        return mesh
    pos = np.zeros((n, 3))
    pos[ids] = np.asarray(mesh.vertices)
    ok = np.zeros(n, bool)
    ok[ids[near]] = True
    degree = np.bincount(e.ravel(), minlength=n)
    move = ok & (degree == 2)
    x = pos.copy()
    for _ in range(passes):
        s = np.stack([np.bincount(e[:, 0], x[e[:, 1], k], n) + np.bincount(e[:, 1], x[e[:, 0], k], n) for k in range(3)], 1)
        x[move] = 0.5 * x[move] + 0.25 * s[move]
    out = mesh.copy()
    out.vertices = np.asarray(mesh.vertices) + (x - pos)[ids]
    return out


def rim_crumbs(body: trimesh.Trimesh, axis: np.ndarray, neck: float, height: float) -> np.ndarray:
    """Faces of specks welded to the edge of the collar (half an earring of the old head): tiny and of another color.

    The trim of a collar is of another color too, but it is long.
    """
    c, color = body.triangles_center, face_colors(body)
    near = (np.abs(c[:, 1] - neck) < 0.025 * height) & (np.hypot(c[:, 0] - axis[0], c[:, 2] - axis[1]) < 0.11 * height)
    crumbs = np.zeros(len(c), bool)
    if near.sum() < 50:
        return crumbs
    odd = near & (np.abs(color - np.median(color[near], axis=0)).sum(1) > 0.5)
    lab = islands(body, odd)
    for i in np.unique(lab[lab >= 0]):
        patch = lab == i
        if patch.sum() < 0.001 * len(c) and np.ptp(c[patch], axis=0).max() < 0.012 * height:
            crumbs |= patch
    return crumbs


def islands(mesh: trimesh.Trimesh, faces: np.ndarray | None = None) -> np.ndarray:
    """Label per face of the pieces joined by shared (welded) edges, among ``faces`` (mask; others get -1)."""
    _, wf, _ = weld(mesh)
    wf = np.asarray(wf)
    pick = np.arange(len(wf)) if faces is None else np.nonzero(faces)[0]
    labels = np.full(len(wf), -1)
    if not len(pick):
        return labels
    n = int(wf.max()) + 1
    sub = wf[pick]
    edges = np.sort(np.vstack([sub[:, [0, 1]], sub[:, [1, 2]], sub[:, [2, 0]]]), axis=1)
    owner = np.tile(np.arange(len(sub)), 3)
    key = edges[:, 0].astype(np.int64) * n + edges[:, 1]
    order = np.argsort(key, kind="stable")
    same = key[order][1:] == key[order][:-1]
    a, b = owner[order][:-1][same], owner[order][1:][same]
    _, lab = connected_components(coo_matrix((np.ones(len(a)), (a, b)), shape=(len(sub), len(sub))), directed=False)
    labels[pick] = lab
    return labels


def face_colors(mesh: trimesh.Trimesh) -> np.ndarray:
    """Linear-ish 0..1 RGB at the centre of every face (grey without a texture)."""
    img = texture_image(mesh)
    if img is None or not has_uv(mesh):
        return np.full((len(mesh.faces), 3), 0.6)
    px = np.asarray(img.convert("RGB"), dtype=np.float32) / 255
    h, w = px.shape[:2]
    uv = np.asarray(mesh.visual.uv)[np.asarray(mesh.faces)].mean(1)
    return px[np.clip(((1 - uv[:, 1] % 1) * h).astype(int), 0, h - 1), np.clip((uv[:, 0] % 1 * w).astype(int), 0, w - 1)]


def sample_colors(mesh: trimesh.Trimesh, count: int = 80_000) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(points, face normals, colors) spread evenly over the surface (faces are much denser around eyes and hair)."""
    pts, idx = trimesh.sample.sample_surface(mesh, count, seed=0)
    img = texture_image(mesh)
    if img is None or not has_uv(mesh):
        return pts, mesh.face_normals[idx], np.full((len(pts), 3), 0.6)
    bary = trimesh.triangles.points_to_barycentric(mesh.triangles[idx], pts)
    uv = np.einsum("nk,nkd->nd", bary, np.asarray(mesh.visual.uv)[np.asarray(mesh.faces)[idx]])
    px = np.asarray(img.convert("RGB"), dtype=np.float32) / 255
    h, w = px.shape[:2]
    return pts, mesh.face_normals[idx], px[np.clip(((1 - uv[:, 1] % 1) * h).astype(int), 0, h - 1), np.clip((uv[:, 0] % 1 * w).astype(int), 0, w - 1)]


def main_color(colors: np.ndarray, avoid: np.ndarray | None = None) -> np.ndarray:
    """The color most of the samples share (centre of the densest cluster), away from ``avoid`` when possible."""
    c = np.asarray(colors, dtype=np.float64)
    if len(c) > 4000:
        c = c[np.random.default_rng(0).permutation(len(c))[:4000]]
    if avoid is not None:
        far = np.linalg.norm(_chroma(c) - _chroma(avoid), axis=-1) > 0.14
        if far.mean() > 0.2:
            c = c[far]
    x = _chroma(c)
    near = cKDTree(x).query_ball_point(x, 0.09, return_length=True)
    return np.median(c[np.linalg.norm(x - x[int(np.argmax(near))], axis=1) < 0.09], axis=0)


def _chroma(c: np.ndarray) -> np.ndarray:
    """Colors with shading mostly divided out, plus a little brightness: shadowed skin still reads as skin."""
    c = np.asarray(c, dtype=np.float64)
    total = c.sum(-1, keepdims=True)
    return np.concatenate([c / np.maximum(total, 0.12) * 2.2, 0.24 * np.log(total / 3 + 0.04)], axis=-1)


@dataclass
class Tones:
    """The two materials of a head, as they look in one mesh's texture."""
    skin: np.ndarray
    hair: np.ndarray

    @property
    def distinct(self) -> bool:
        return float(np.linalg.norm(_chroma(self.hair) - _chroma(self.skin))) > 0.14

    def distances(self, colors: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        c = _chroma(colors)
        return np.linalg.norm(c - _chroma(self.skin), axis=-1), np.linalg.norm(c - _chroma(self.hair), axis=-1)

    def is_skin(self, colors: np.ndarray, limit: float = 0.34) -> np.ndarray:
        s, h = self.distances(colors)
        return (s < limit) & ((s < h) | (not self.distinct))

    def is_hair(self, colors: np.ndarray, limit: float = 0.34) -> np.ndarray:
        s, h = self.distances(colors)
        return (h < limit) & (h < s) & self.distinct


def same_hue(colors: np.ndarray, tone: np.ndarray, degrees: float = 13.0) -> np.ndarray:
    """Whether colors are lighter or darker versions of a tone; never for greys, which every metal resembles."""
    a, b = np.asarray(colors, dtype=np.float64), np.asarray(tone, dtype=np.float64)
    if b.max() <= 0 or (b.max() - b.min()) / b.max() < 0.35:
        return np.zeros(len(a), bool)
    cos = (a @ b) / np.maximum(np.linalg.norm(a, axis=1) * np.linalg.norm(b), 1e-9)
    return cos > np.cos(np.radians(degrees))


def smooth_faces(mesh: trimesh.Trimesh, values: np.ndarray, passes: int = 12) -> np.ndarray:
    """Average a per-face value with the neighbouring faces: removes speckle from a color classification."""
    _, wf, _ = weld(mesh)
    wf = np.asarray(wf)
    n = int(wf.max()) + 1
    count = np.maximum(np.bincount(wf.ravel(), minlength=n), 1)
    x = np.asarray(values, dtype=np.float64)
    for _ in range(passes):
        x = (np.bincount(wf.ravel(), np.repeat(x, 3), minlength=n) / count)[wf].mean(1)
    return x


# ---- registration ------------------------------------------------------------------------------

@dataclass
class HeadPlacement:
    scale: float
    offset: np.ndarray
    pitch: float
    error: float                       # mean distance to the body's own head, relative to its size

    def apply(self, points: np.ndarray) -> np.ndarray:
        return self.scale * np.asarray(points) @ Rotation.from_euler("x", self.pitch).as_matrix().T + self.offset


def neck_height(body: trimesh.Trimesh) -> float:
    v = np.asarray(body.vertices)
    lo, hi = body.bounds
    H = float(hi[1] - lo[1])
    cx = float(np.median(v[(v[:, 1] > lo[1] + 0.45 * H) & (v[:, 1] < lo[1] + 0.75 * H), 0]))
    return _shoulders_and_neck(v, cx, float(lo[1]), H, surface_points(body))[1]


def register_head(head: trimesh.Trimesh, body: trimesh.Trimesh) -> HeadPlacement:
    """Similarity (scale, position, small pitch) that lays ``head`` over the head the body was generated with.

    Trimmed distances in both directions, so different hair or a longer neck do not pull the fit; the face counts double."""
    neck = neck_height(body)
    rng = np.random.default_rng(0)
    bp, _ = trimesh.sample.sample_surface(body, 60_000, seed=0)
    target = bp[bp[:, 1] > neck]
    if len(target) < 400:
        raise ValueError("the body has no head above its shoulders to place the detailed head on")
    top = target[:, 1].max()
    size = float(top - neck)
    target = target[rng.permutation(len(target))[:3000]]
    source, _ = trimesh.sample.sample_surface(head, 6000, seed=0)
    s_top, s_h = float(source[:, 1].max()), float(np.ptp(source[:, 1]))
    source = source[source[:, 1] > s_top - 0.9 * s_h][:4000]
    t_tree = cKDTree(target)
    t_front = target[:, 2] > np.percentile(target[:, 2], 60)

    def place(p):
        return HeadPlacement(float(np.exp(p[0])), np.array(p[1:4]), float(p[4]), 0.0)

    def cost(p):
        moved = place(p).apply(source)
        above = moved[moved[:, 1] > neck]
        if len(above) < 200:
            return 1e3
        d1 = t_tree.query(above)[0]
        d2 = cKDTree(above).query(target)[0]
        w = 1.0 + t_front
        k = np.argsort(d2)[: int(0.85 * len(d2))]
        return (np.sort(d1)[: int(0.8 * len(d1))].mean() + (d2[k] * w[k]).sum() / w[k].sum()) / size

    best = None
    mid = target.mean(0)
    for visible in (0.62, 0.72, 0.82, 0.92):       # share of the head model that is above the neck line
        s = size / (visible * s_h)
        start = [np.log(s), mid[0] - s * source[:, 0].mean(), top - s * s_top, mid[2] - s * np.median(source[:, 2]), 0.0]
        simplex = np.array([start] + [np.add(start, d) for d in np.diag([0.08, 0.05 * size, 0.08 * size, 0.08 * size, 0.08])])
        r = minimize(cost, start, method="Nelder-Mead", options={"initial_simplex": simplex, "maxiter": 260, "xatol": 1e-4, "fatol": 1e-5})
        if best is None or r.fun < best.fun:
            best = r
    out = place(best.x)
    out.error = float(best.fun) / 2
    return out


# ---- the neck ----------------------------------------------------------------------------------

@dataclass
class NeckReport:
    kind: str = "bare"                 # collar | bare
    axis: list[float] = field(default_factory=list)      # x, z of the neck
    shoulder_line: float = 0.0
    top: float = 0.0
    cut_height: float = 0.0
    placement: dict = field(default_factory=dict)
    tones: dict = field(default_factory=dict)
    skin_gain: list[float] = field(default_factory=list)
    removed_faces: int = 0


def _azimuth(p: np.ndarray, axis: np.ndarray) -> np.ndarray:
    return np.arctan2(p[:, 0] - axis[0], p[:, 2] - axis[1])      # 0 = front, + = character's left


def _bin(theta: np.ndarray) -> np.ndarray:
    return np.floor((theta + np.pi) / (2 * np.pi) * BINS).astype(int) % BINS


def _at(profile: np.ndarray, theta: np.ndarray) -> np.ndarray:
    """Periodic linear interpolation of a per-bin profile."""
    x = (theta + np.pi) / (2 * np.pi) * BINS - 0.5
    i = np.floor(x).astype(int)
    t = x - i
    return profile[i % BINS] * (1 - t) + profile[(i + 1) % BINS] * t


def _fill(profile: np.ndarray, smooth: float = 1.0) -> np.ndarray:
    ok = np.isfinite(profile)
    if not ok.any():
        raise ValueError("no neck found on the body")
    x = np.arange(BINS)
    p = np.interp(x, np.concatenate([x[ok] - BINS, x[ok], x[ok] + BINS]), np.tile(profile[ok], 3))
    return ndimage.gaussian_filter1d(p, smooth, mode="wrap")


def _radius(points: np.ndarray, axis: np.ndarray, q: float = 60) -> np.ndarray:
    r = np.hypot(points[:, 0] - axis[0], points[:, 2] - axis[1])
    b = _bin(_azimuth(points, axis))
    return np.array([np.percentile(r[b == k], q) if (b == k).sum() >= 2 else np.nan for k in range(BINS)])


def smoothstep(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def dominant(colors: np.ndarray) -> np.ndarray:
    return np.median(colors, axis=0)


def attach_head(head: trimesh.Trimesh, body: trimesh.Trimesh, *, scale: float = 1.0, offset=(0.0, 0.0, 0.0),
                match_skin: bool = True) -> tuple[trimesh.Trimesh, trimesh.Trimesh, NeckReport]:
    """(head, body) cut and shaped so the detailed head sits on the body with a hidden or continuous seam.

    ``scale``/``offset`` adjust the automatic placement (offset in metres)."""
    rep = NeckReport()
    place = register_head(head, body)
    head = head.copy()
    v = place.apply(head.vertices)
    H = float(body.extents[1])
    neck = neck_height(body)
    pivot = np.array([v[:, 0].mean(), neck, v[:, 2].mean()])
    head.vertices = (v - pivot) * scale + pivot + np.asarray(offset, dtype=np.float64)
    rep.placement = {"scale": round(place.scale * scale, 4), "offset": [round(float(x), 4) for x in place.offset],
                     "pitch_deg": round(float(np.degrees(place.pitch)), 2), "error": round(place.error, 4)}

    # materials of the detailed head, and the same materials in the body's texture (what lies under each of them)
    hv, hc = head.triangles_center, face_colors(head)
    top = float(head.bounds[1][1])
    size = top - neck                                        # shoulder line to crown
    chin = neck + 0.22 * size
    p, n, c = sample_colors(head)
    cx = float(np.median(p[:, 0]))
    crown = main_color(c[p[:, 1] > top - 0.12 * size])
    front = (p[:, 1] > neck + 0.32 * size) & (p[:, 1] < neck + 0.62 * size) & (np.abs(p[:, 0] - cx) < 0.2 * size) & (n[:, 2] > 0.35)
    face = c[front]
    stump = c[p[:, 1] < p[:, 1].min() + 0.06 * np.ptp(p[:, 1])]      # the bare neck the head was made with
    if front.sum() > 50 and len(stump) > 50:
        bare = main_color(stump)
        like = np.linalg.norm(_chroma(face) - _chroma(bare), axis=1) < 0.25
        if 30 < like.sum() < 0.5 * len(face):                    # goggles or a visor must not be taken for skin
            face = face[like]
            crown = main_color(c[p[:, 1] > top - 0.12 * size], bare)
    tones = Tones(main_color(face, crown) if len(face) > 30 else np.array([0.8, 0.6, 0.5]), crown)
    skin_h = smooth_faces(head, tones.is_skin(hc)) > 0.5
    hair_h = smooth_faces(head, tones.is_hair(hc)) > 0.5
    lab = islands(head, hair_h)
    if (lab >= 0).any():                                     # patches that never reach the head are pale skin or a collar
        hair_h &= np.isin(lab, np.unique(lab[(lab >= 0) & (hv[:, 1] > chin)]))
    bv, bc = body.triangles_center, face_colors(body)
    dist, near = cKDTree(hv).query(bv)
    p, n, c = sample_colors(body)
    d, i = cKDTree(hv).query(p)
    on_hair = (d < 0.08 * size) & hair_h[i] & (p[:, 1] > neck + 0.55 * size)
    on_skin = (d < 0.08 * size) & skin_h[i] & (p[:, 1] > neck + 0.32 * size) & (n[:, 2] > 0.2)
    old_hair = main_color(c[on_hair]) if on_hair.sum() > 60 else tones.hair
    btones = Tones(main_color(c[on_skin], old_hair) if on_skin.sum() > 60 else tones.skin, old_hair)
    rep.tones = {"skin": tones.skin.round(3).tolist(), "hair": tones.hair.round(3).tolist(),
                 "body_skin": btones.skin.round(3).tolist(), "body_hair": btones.hair.round(3).tolist()}

    # axis and radius of the neck column, read off the body (the chin and the nape skew what the head itself shows)
    levels = []
    for y in np.linspace(neck + 0.01 * size, neck + 0.2 * size, 12):
        m = (np.abs(p[:, 1] - y) < 0.005 * H) & (np.abs(p[:, 0] - cx) < 0.09 * H) & ~btones.is_hair(c)
        if m.sum() > 25:
            x0, x1 = np.percentile(p[m, 0], [4, 96])
            z0, z1 = np.percentile(p[m, 2], [4, 96])
            levels.append((x1 - x0, (x0 + x1) / 2, (z0 + z1) / 2, (x1 - x0 + z1 - z0) / 4))
    if not levels:
        raise ValueError("no neck found on the body")
    _, ax, az, column = min(levels)
    axis = np.array([ax, az])
    column = float(np.clip(column, 0.02 * H, 0.05 * H))
    rh = np.hypot(hv[:, 0] - axis[0], hv[:, 2] - axis[1])
    ahead = skin_h & (np.abs(_azimuth(hv, axis)) < 0.8) & (rh > 1.4 * column) & (hv[:, 1] > neck + 0.02 * size)
    jaw = float(np.percentile(hv[ahead, 1], 1)) if ahead.sum() > 20 else chin

    rep.axis, rep.shoulder_line, rep.top = [float(axis[0]), float(axis[1])], neck, top

    # where the body stops being clothes: the collar's edge around the neck, or the middle of a bare neck
    reach = 0.062 * H
    r = np.hypot(bv[:, 0] - axis[0], bv[:, 2] - axis[1])
    ring = (r < reach) & (bv[:, 1] > neck - 0.045 * H) & (bv[:, 1] < neck + 0.30 * size)
    b_skin, b_hair = btones.is_skin(bc), btones.is_hair(bc)
    cloth = smooth_faces(body, ~b_skin & ~b_hair, 4) > 0.5
    k = _bin(_azimuth(bv, axis))
    low, high = neck - 0.03 * H, neck + 0.24 * size
    edge = np.full(BINS, np.nan)
    steps = np.linspace(low, high, 26)
    for b in range(BINS):
        mine = ring & ~b_hair & (k == b)
        if mine.sum() < 6:
            continue
        y, c = bv[mine, 1], cloth[mine]
        # collar height in this direction: the level that best separates clothes below from skin above
        edge[b] = steps[int(np.argmax([((y < s) == c).mean() for s in steps]))]
    edge = _fill(ndimage.median_filter(_fill(edge, 0.01), 9, mode="wrap"), 1.5)
    bare_level = neck + 0.055 * size
    under = _at(edge, _azimuth(bv, axis)) - bv[:, 1]
    rim = ring & (under > 0) & (under < 0.02 * H)
    collar = bool(rim.any()) and float(cloth[rim].mean()) > 0.5
    rep.kind = "collar" if collar else "bare"
    cut = edge if collar else np.maximum(np.full(BINS, bare_level), edge)
    rep.cut_height = round(float(cut.mean()), 4)

    # body: remove the old head (everything above the cut around the neck) and the hair that hung from it. Clothes that
    # stand up around the neck column (open collars, raised shoulder pieces) stay
    before = len(body.faces)
    bverts = np.asarray(body.vertices)
    away = np.hypot(bverts[:, 0] - axis[0], bverts[:, 2] - axis[1])
    shell = cloth & (r > reach) & (bv[:, 1] < chin + 0.15 * size) & (dist > 0.05 * size)
    worn = islands(body, shell | (cloth & (bv[:, 1] < neck)))     # what hangs from the old head (straps, ear pieces) is not worn
    shell &= np.isin(worn, np.unique(worn[(worn >= 0) & (bv[:, 1] < neck - 0.03 * H)]))
    old = ~cloth & (away[np.asarray(body.faces)].mean(1) < 0.13 * H) & \
        (bv[:, 1] > _at(cut, _azimuth(bv, axis)) + 0.004 * H)      # skin and hair up here belong to the old head
    old |= (r < 0.12 * H) & (bv[:, 1] > chin + 0.03 * size)       # nothing worn reaches this high next to the face
    old |= ((r < reach) | (dist < 0.07 * size)) & (bv[:, 1] > _at(cut, _azimuth(bv, axis)) + 0.004 * H)
    old |= ~shell & (r > reach) & (r < 0.17 * H) & (bv[:, 1] > neck + 0.06 * size)
    faces = np.nonzero(~old)[0]
    body, shell = keep_faces(body, ~old), shell[faces]
    bverts = np.asarray(body.vertices)
    away = np.hypot(bverts[:, 0] - axis[0], bverts[:, 2] - axis[1])
    signed = np.where(away < reach * 1.3, _at(cut, _azimuth(bverts, axis)), chin) - bverts[:, 1]
    body = clip(body, signed, only=~shell)
    bv, bc = body.triangles_center, face_colors(body)
    if btones.distinct:
        away = np.hypot(bv[:, 0] - axis[0], bv[:, 2] - axis[1])
        strands = (smooth_faces(body, btones.is_hair(bc, 0.3), 3) > 0.5) & (bv[:, 1] > neck - 0.2 * H) & \
            (away < np.where(bv[:, 2] < axis[1], 0.2, 0.13) * H) & (np.abs(bv[:, 0] - axis[0]) < 0.085 * H)
        lab = islands(body, strands)
        if (lab >= 0).any():
            ids = np.unique(lab[(lab >= 0) & (bv[:, 1] > neck - 0.015 * H) & (away < np.where(bv[:, 2] < axis[1], 0.14, 0.09) * H)])
            big = np.nonzero(np.bincount(lab[lab >= 0]) > 0.0015 * len(bv))[0]
            hanging = np.isin(lab, np.intersect1d(ids, big))   # reached up to the head: hair, not a strap of that color
            if hanging.mean() < 0.3:
                body = keep_faces(body, ~hanging)
        # a ponytail or bun behind the neck, in the shade: same hue, much darker
        bv, bc = body.triangles_center, face_colors(body)
        away = np.hypot(bv[:, 0] - axis[0], bv[:, 2] - axis[1])
        back = (bv[:, 2] < axis[1]) & (away > 1.2 * column) & (away < 0.2 * H) & (np.abs(bv[:, 0] - axis[0]) < 0.085 * H) & \
            (bv[:, 1] > neck - 0.12 * H)
        tail = back & (smooth_faces(body, same_hue(bc, btones.hair) | same_hue(bc, tones.hair), 3) > 0.5)
        lab = islands(body, tail)
        for i in np.unique(lab[lab >= 0]):
            if np.median(bv[lab == i, 1]) <= neck - 0.03 * H:  # straps and packs of that color hang lower
                tail &= lab != i
        if tail.any():
            body = keep_faces(body, ~tail)
    lab = islands(body)
    count = np.bincount(lab)
    center = body.triangles_center
    height = np.bincount(lab, center[:, 1]) / np.maximum(count, 1)
    rad = np.bincount(lab, np.hypot(center[:, 0] - axis[0], center[:, 2] - axis[1])) / np.maximum(count, 1)
    small = count < 0.01 * len(body.faces)
    scraps = small & (height > neck - 0.02 * H) & (rad < 0.09 * H)
    scraps |= small & (height > chin) & (rad < 0.17 * H)       # crumbs of the old face, floating in front of the new one
    behind = np.bincount(lab, center[:, 2]) / np.maximum(count, 1) < axis[1]
    scraps |= (count < 0.003 * len(body.faces)) & behind & (height > neck - 0.06 * H) & (rad > 0.05 * H) & (rad < 0.17 * H)
    if btones.distinct:
        hairy = np.bincount(lab, btones.is_hair(face_colors(body), 0.3)) / np.maximum(count, 1)
        scraps |= small & (hairy > 0.6) & (height > neck - 0.12 * H) & (rad < 0.13 * H)
    body = keep_faces(body, ~scraps[lab])
    body = keep_faces(body, ~rim_crumbs(body, axis, neck, H))
    rep.removed_faces = before - len(body.faces)
    bverts = np.asarray(body.vertices)
    away = np.hypot(bverts[:, 0] - axis[0], bverts[:, 2] - axis[1])
    body = even_rim(body, (away < 0.11 * H) & (bverts[:, 1] > neck - 0.03 * H))

    # head: its neck goes a little into the collar (or just past a bare seam); shoulders are dropped, hair stays
    tuck = 0.022 * H if collar else 0.004 * H
    hverts = np.asarray(head.vertices)
    level = _at(cut, _azimuth(hverts, axis)) - tuck
    hv = head.triangles_center
    core = np.hypot(hv[:, 0] - axis[0], hv[:, 2] - axis[1]) < 1.05 * column
    # a chin or a helmet that reaches below a high collar's edge stays in front of it
    outside = smoothstep((np.hypot(hverts[:, 0] - axis[0], hverts[:, 2] - axis[1]) / column - 1.1) / 0.25)
    level = level + (np.minimum(level, jaw - 0.004 * H) - level) * outside
    head = clip(head, hverts[:, 1] - level, only=~hair_h | core)
    lab = islands(head)
    count = np.bincount(lab)
    head = keep_faces(head, (count >= max(40, 0.0015 * len(head.faces)))[lab])

    # shape the neck so both surfaces meet
    hv = np.asarray(head.vertices)
    th = _azimuth(hv, axis)
    rh = np.hypot(hv[:, 0] - axis[0], hv[:, 2] - axis[1])
    bverts = np.asarray(body.vertices)
    lvl_b = _at(cut, _azimuth(bverts, axis))
    rb = np.hypot(bverts[:, 0] - axis[0], bverts[:, 2] - axis[1])
    lip = (np.abs(bverts[:, 1] - lvl_b) < 0.010 * H) & (rb < reach * 1.3)
    lvl_h = _at(cut, th)
    strands = np.zeros(len(hv))                              # hair keeps its shape: only the neck is moulded
    if tones.distinct:
        f = np.asarray(head.faces)
        np.maximum.at(strands, f.ravel(), np.repeat(smooth_faces(head, tones.is_hair(face_colors(head)), 6), 3))
    ring_h = (strands < 0.5) & (np.abs(hv[:, 1] - lvl_h + 0.004 * H) < 0.010 * H) & (rh < 1.5 * column)
    moved = hv.copy()
    if collar and lip.sum() > 40:                               # only what is hidden inside the collar is squeezed in
        inside = _at(_fill(_radius(bverts[lip], axis, 25), 1.0), th) * 0.94
        k = np.where((hv[:, 1] < lvl_h) & (strands < 0.5) & (rh < 1.5 * column), np.minimum(1.0, inside / np.maximum(rh, 1e-6)), 1.0)
        k = np.maximum(k, 0.7)
    elif lip.sum() > 40 and ring_h.sum() > 20:
        want = _fill(_radius(bverts[lip], axis, 50), 1.0)
        have = np.minimum(_fill(_radius(hv[ring_h], axis, 70), 1.0), 1.25 * column)   # never the chin above the neck
        ratio = np.clip(want / np.maximum(have, 1e-6), 0.6, 1.5)
        blend = np.clip(jaw - lvl_h, 0.006 * H, 0.05 * H)
        w = 1 - smoothstep((hv[:, 1] - lvl_h) / blend)
        w *= 1 - smoothstep((rh / np.maximum(_at(have, th), 1e-6) - 1.08) / 0.25)
        w *= 1 - smoothstep((strands - 0.3) / 0.4)
        k = 1 + (_at(ratio, th) - 1) * w
        k *= 1 - 0.05 * smoothstep((lvl_h - hv[:, 1]) / (0.004 * H))    # the overlap goes just under the body's skin
    else:
        k = np.ones(len(hv))
    moved[:, 0] = axis[0] + (hv[:, 0] - axis[0]) * k
    moved[:, 2] = axis[1] + (hv[:, 2] - axis[1]) * k
    head.vertices = moved
    if match_skin:
        gain = skin_gain(tones.skin, btones.skin)
        rep.skin_gain = [round(float(x), 3) for x in gain]
        body = tone_skin(body, btones, gain)
        head = tone_skin(head, tones, np.ones(3))
    return head, body, rep


def skin_gain(want: np.ndarray, have: np.ndarray) -> np.ndarray:
    """Per-channel factor from one skin tone to another. Kept small, and never so bright that the shading of the skin is lost
    in a flat color; 1 when the two are not the same kind of color (one of them is then not skin)."""
    want, have = np.asarray(want, dtype=np.float64), np.asarray(have, dtype=np.float64)
    if np.linalg.norm(_chroma(want) - _chroma(have)) > 0.6:
        return np.ones(3)
    gain = np.clip(want / np.maximum(have, 0.02), 0.65, 1.5)
    return gain / max(1.0, float((gain * have).max()) / 0.92)


def tone_skin(mesh: trimesh.Trimesh, tones: Tones, gain: np.ndarray) -> trimesh.Trimesh:
    """Shift skin-colored texels by ``gain`` and make them non-metallic and not glossy (generators often give faces the
    shine of the armour next to them)."""
    maps = maps_of(mesh)
    if maps is None or not has_uv(mesh):
        return mesh
    a = np.asarray(maps.base.convert("RGBA"), dtype=np.float32) / 255
    d, other = tones.distances(a[..., :3])
    m = 1 - smoothstep((d - 0.14) / 0.14)
    if tones.distinct:
        m *= smoothstep((other - d) / 0.1 + 0.5)
    m = m[..., None].astype(np.float32)
    rgb = np.clip(a[..., :3] * (1 + (np.asarray(gain, np.float32) - 1) * m), 0, 1)
    maps.base = Image.fromarray(np.round(np.concatenate([rgb, a[..., 3:]], -1) * 255).astype(np.uint8))
    m = m[..., 0]
    if maps.metallic is not None:
        x = np.asarray(maps.metallic, np.float32)
        maps.metallic = Image.fromarray((x * (1 - m)).astype(np.uint8))
    if maps.roughness is not None:
        x = np.asarray(maps.roughness, np.float32)
        maps.roughness = Image.fromarray(np.maximum(x, 0.5 * 255 * m).astype(np.uint8))
    return with_maps(mesh, maps)


def head_joints(skel, neck: NeckReport, scale: float, reference=None) -> None:
    """Put neck and head joints where the neck really is (hair and ponytails mislead a fit on the silhouette), with the
    directions of the reference skeleton so the head keeps its level in every clip."""
    joints = {j.name: j for j in skel.joints}
    if "neck_01" not in joints or "Head" not in joints:
        return
    size = (neck.top - neck.shoulder_line) * scale
    base = np.array([neck.axis[0], neck.shoulder_line, neck.axis[1]]) * scale - [0, 0.02 * size, 0]
    up_neck, up_head = np.array([0.0, 1.0, 0.12]), np.array([0.0, 1.0, 0.0])
    if reference is not None:
        at = dict(zip(reference.names, reference.bind_positions))
        if "neck_01" in at and "Head" in at:
            up_neck = at["Head"] - at["neck_01"]
        if "Head" in at and "Head_leaf" in at:
            up_head = at["Head_leaf"] - at["Head"]
    head = base + up_neck / np.linalg.norm(up_neck) * 0.27 * size
    joints["neck_01"].position, joints["Head"].position = base, head
    leaf = joints.get("Head_leaf")
    if leaf is not None:
        leaf.position = head + up_head / np.linalg.norm(up_head) * 0.7 * size
    if reference is not None:
        spine_joints(joints, at)


def spine_joints(joints: dict, at: dict[str, np.ndarray]) -> None:
    """Lay the spine out from hips to neck with the curve of the reference. A spine fitted on armour or a big chest zigzags,
    and clips would then bend the trunk by the difference."""
    chain = ["pelvis", "spine_01", "spine_02", "spine_03", "neck_01"]
    if any(n not in joints or n not in at for n in chain):
        return
    low, high = np.asarray(joints["pelvis"].position, dtype=np.float64).copy(), np.asarray(joints["neck_01"].position)
    ref_low, ref = at["pelvis"], at["neck_01"] - at["pelvis"]
    rise = (high[1] - low[1]) / max(ref[1], 1e-9)
    limit = 0.03 * high[1]
    low[2] += float(np.clip(high[2] - ref[2] * rise - low[2], -limit, limit))
    lean = (high - low) - ref * rise                                  # what the limit left over, spread along the spine
    for n in chain[:-1]:
        d = at[n] - ref_low
        joints[n].position = low + d * rise + lean * (d[1] / max(ref[1], 1e-9))
    if "root" in joints:
        joints["root"].position = np.array([low[0], joints["root"].position[1], low[2]])


# ---- items ---------------------------------------------------------------------------------------

#: slot -> what to ask the image editor for, and what drives it once rigged
SLOT_VIEW = {"hand_r": "held", "hand_l": "held", "back": "held", "hip_l": "held", "hip_r": "held", "floating": "free"}


@dataclass
class Landmarks:
    """Where things go on this character (metres, Y-up)."""
    height: float
    joints: dict[str, np.ndarray]
    crown: np.ndarray
    head_size: np.ndarray             # width, height, depth of the head with hair
    chest_depth: tuple[float, float]  # z of the back and of the front at chest height

    def j(self, name: str) -> np.ndarray:
        return self.joints[name]


def landmarks(body: trimesh.Trimesh, head: trimesh.Trimesh, joints: dict[str, np.ndarray]) -> Landmarks:
    hv = np.asarray(head.vertices)
    upper = hv[hv[:, 1] > joints["Head"][1]]
    lo, hi = np.percentile(upper, 0.5, axis=0), upper.max(axis=0)
    v = np.asarray(body.vertices)
    chest = joints["spine_03"]
    m = (np.abs(v[:, 1] - chest[1]) < 0.04) & (np.abs(v[:, 0] - chest[0]) < 0.08)
    z = v[m, 2] if m.any() else np.array([chest[2] - 0.1, chest[2] + 0.1])
    return Landmarks(float(hi[1] - body.bounds[0][1]), joints, np.array([(lo[0] + hi[0]) / 2, hi[1], (lo[2] + hi[2]) / 2]),
                     hi - lo, (float(z.min()), float(z.max())))


def hand_frame(joints: dict[str, np.ndarray], side: str) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """(grip centre, along the fingers, towards the thumb side, out of the palm) of a hand in the bind pose."""
    hand = joints[f"hand_{side}"]
    knuckle = joints.get(f"middle_01_{side}", joints.get(f"hand_leaf_{side}", hand + [0, -0.08, 0]))
    along = knuckle - hand
    size = float(np.linalg.norm(along))
    along = along / max(size, 1e-9)
    if f"index_01_{side}" in joints:
        across = joints[f"index_01_{side}"] - joints[f"pinky_01_{side}"]
    else:
        across = np.array([0.0, 0.0, 1.0])
    across = across - along * float(across @ along)
    across /= max(np.linalg.norm(across), 1e-9)
    palm = np.cross(along, across) if side == "l" else np.cross(across, along)
    return hand + along * size * 0.95 + palm * size * 0.32, along, across, palm


DEFAULT_SIZE = {   # largest dimension, as a share of the character's height
    "hand_r": 0.55, "hand_l": 0.36, "back": 0.6, "hip_l": 0.45, "hip_r": 0.3, "floating": 0.14, "neck": 0.12, "waist": 0.24}


def place_item(item: trimesh.Trimesh, slot: str, lm: Landmarks, *, size: float | None = None, grip: float = 0.12,
               offset=(0.0, 0.0, 0.0), rotation=(0.0, 0.0, 0.0)) -> trimesh.Trimesh:
    """The item scaled, turned and moved to its slot. ``size``: height of the item in metres (head items: their width
    follows the head when empty). ``grip``: held items, where the hand is, as a share of the length from the bottom."""
    out = item.copy()
    lo, hi = out.bounds
    ext = hi - lo
    if slot in ("head_top", "face"):
        scale = (size / ext[1]) if size else (1.14 if slot == "head_top" else 0.95) * lm.head_size[0] / ext[0]
    elif slot == "shoulders":
        width = abs(lm.j("upperarm_l")[0] - lm.j("upperarm_r")[0]) * 1.5
        scale = (size / ext[1]) if size else width / ext[0]
    elif slot == "skirt":
        drop = lm.j("pelvis")[1] - lm.j("calf_l")[1]
        scale = (size or drop) / ext[1]
    else:
        scale = (size or DEFAULT_SIZE.get(slot, 0.3) * lm.height) / ext.max()
    center = (lo + hi) / 2
    R = Rotation.from_euler("xyz", rotation, degrees=True).as_matrix()
    offset = np.asarray(offset, dtype=np.float64)
    pivot = center.copy()
    if slot == "head_top":
        pivot[1] = lo[1] + 0.35 * ext[1]
        at, B = lm.crown, np.eye(3)
    elif slot == "face":
        pivot[2] = lo[2]
        at, B = np.array([lm.crown[0], lm.j("Head")[1] + 0.35 * lm.head_size[1], lm.crown[2] + 0.42 * lm.head_size[2]]), np.eye(3)
    elif slot in ("hand_r", "hand_l"):
        pivot[1] = lo[1] + grip * ext[1]
        at, along, across, palm = hand_frame(lm.joints, slot[-1])
        B = np.column_stack([along, across, np.cross(along, across)])     # blade to the thumb side, edge to the knuckles
    elif slot == "back":
        at = np.array([lm.j("spine_03")[0], lm.j("spine_03")[1], lm.chest_depth[0] - 0.6 * scale * ext[2] - 0.01 * lm.height])
        B = Rotation.from_euler("yz", [180, 35], degrees=True).as_matrix()
    elif slot in ("hip_l", "hip_r"):
        s = 1 if slot[-1] == "l" else -1
        pivot[1] = hi[1] - 0.15 * ext[1]
        at = lm.j("pelvis") + np.array([s * 0.115 * lm.height, 0.03 * lm.height, 0.0])
        B = Rotation.from_euler("yx", [90 * s, 20], degrees=True).as_matrix()
    elif slot == "shoulders":
        pivot[1] = lo[1] + 0.45 * ext[1]
        at, B = (lm.j("upperarm_l") + lm.j("upperarm_r")) / 2, np.eye(3)
    elif slot == "neck":
        at, B = lm.j("neck_01"), np.eye(3)
    elif slot == "waist":
        at, B = lm.j("spine_01"), np.eye(3)
    elif slot == "skirt":
        pivot[1] = hi[1]
        at, B = lm.j("pelvis") + [0, 0.02 * lm.height, 0], np.eye(3)
    elif slot == "floating":
        at, B = lm.j("spine_03") + np.array([0.34, 0.12, 0.05]) * lm.height, np.eye(3)
    else:
        raise ValueError(f"unknown slot: {slot}")
    v = (np.asarray(out.vertices) - pivot) * scale
    out.vertices = v @ (B @ R).T + at + offset
    return out


def clipping(item: trimesh.Trimesh, body: trimesh.Trimesh, limit: int = 6000) -> tuple[float, float]:
    """(share of the item's points inside the body, deepest one in metres), by the nearest surface point's normal."""
    v = np.asarray(item.vertices)
    if len(v) > limit:
        v = v[np.random.default_rng(0).permutation(len(v))[:limit]]
    pts, idx = trimesh.sample.sample_surface(body, 60_000, seed=0)
    d, i = cKDTree(pts).query(v, k=5)
    side = np.einsum("nkd,nkd->nk", v[:, None] - pts[i], body.face_normals[idx][i])
    inside = (np.median(side, axis=1) < 0) & (d[:, 0] < 0.15)
    depth = d[:, 0] * inside
    return float((depth > 0.003).mean()), float(depth.max(initial=0.0))
