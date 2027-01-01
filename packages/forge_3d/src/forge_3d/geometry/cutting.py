"""Cutting a piece off a model with planes, closing both sides with a flat cap. UVs, textures and vertex colors stay in place,
and the model does not have to be a closed solid (generated ones seldom are)."""
from __future__ import annotations

from dataclasses import dataclass

import manifold3d as m3d
import numpy as np
import trimesh
from scipy.spatial import cKDTree

from .bridge import weld


@dataclass
class _Soup:
    v: np.ndarray                 # positions
    a: np.ndarray                 # per-vertex data carried along (UV or colors; may have 0 columns)
    f: np.ndarray
    tag: np.ndarray               # per face: -1 = surface of the model, i = cap made by plane i

    def take(self, mask: np.ndarray) -> "_Soup":
        return _Soup(self.v, self.a, self.f[mask], self.tag[mask])


def _split(s: _Soup, origin: np.ndarray, normal: np.ndarray, eps: float) -> tuple[_Soup, _Soup]:
    """(side the normal points away from, side it points to), cutting the triangles in between."""
    d = (s.v - origin) @ normal
    d = np.where(np.abs(d) < eps, 0.0, d)
    sf = np.sign(d)[s.f]
    inside, outside = (sf <= 0).all(1), (sf >= 0).all(1)
    flat = inside & outside
    inside &= ~flat
    crossing = np.nonzero(~inside & ~outside)[0]
    if not len(crossing):
        return s.take(inside), s.take(outside)
    new_v: list = []
    new_a: list = []
    cache: dict[tuple[int, int], int] = {}

    def cross(i: int, j: int) -> int:
        key = (i, j) if i < j else (j, i)
        if key not in cache:
            i, j = key                                  # the same point whichever triangle asks
            t = d[i] / (d[i] - d[j])
            cache[key] = len(s.v) + len(new_v)
            new_v.append(s.v[i] + t * (s.v[j] - s.v[i]))
            new_a.append(s.a[i] + t * (s.a[j] - s.a[i]))
        return cache[key]

    faces: tuple[list, list] = ([], [])
    tags: tuple[list, list] = ([], [])
    for fi in crossing:
        tri = s.f[fi]
        for k, sign in enumerate((-1, 1)):
            ring = []
            for i, j in zip(tri, np.roll(tri, -1)):
                if d[i] * sign >= 0:
                    ring.append(int(i))
                if d[i] * d[j] < 0:
                    ring.append(cross(int(i), int(j)))
            for n in range(1, len(ring) - 1):
                faces[k].append((ring[0], ring[n], ring[n + 1]))
                tags[k].append(s.tag[fi])
    v = np.vstack([s.v, np.asarray(new_v).reshape(-1, 3)])
    a = np.vstack([s.a, np.asarray(new_a).reshape(len(new_v), s.a.shape[1])])
    out = []
    for k, whole in enumerate((inside, outside)):
        f = np.vstack([s.f[whole], np.asarray(faces[k], dtype=s.f.dtype).reshape(-1, 3)])
        out.append(_Soup(v, a, f, np.concatenate([s.tag[whole], np.asarray(tags[k], dtype=s.tag.dtype)])))
    return out[0], out[1]


def _ids(v: np.ndarray, eps: float) -> np.ndarray:
    """One number per place: vertices closer than ``eps`` share it."""
    pairs = cKDTree(v).query_pairs(eps, output_type="ndarray")
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    return connected_components(coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(len(v), len(v))), directed=False)[1]


def _loops(s: _Soup, origin: np.ndarray, normal: np.ndarray, eps: float) -> tuple[list[np.ndarray], int]:
    """Closed outlines (vertex numbers, in the direction the cap needs) of the open border that lies on the plane, and how many
    of them had gaps that had to be bridged."""
    used = np.unique(s.f)
    on = used[np.abs((s.v[used] - origin) @ normal) < 4 * eps]
    if len(on) < 3:
        return [], 0
    place = np.full(len(s.v), -1)
    place[on] = _ids(s.v[on], eps * 2)
    first = {}
    for i in on:
        first.setdefault(int(place[i]), int(i))
    f = s.f
    e = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    p = place[e]
    p = p[(p >= 0).all(1) & (p[:, 0] != p[:, 1])]
    count: dict[tuple[int, int], int] = {}
    for a, b in p:                                      # an edge walked both ways is closed already
        if count.get((b, a), 0) > 0:
            count[b, a] -= 1
        else:
            count[a, b] = count.get((a, b), 0) + 1
    follow: dict[int, list[int]] = {}
    for (a, b), n in count.items():
        for _ in range(n):
            follow.setdefault(b, []).append(a)          # the cap runs against the surface
    loops, open_ = [], []
    while follow:
        incoming = {x for to in follow.values() for x in to}
        start = next((a for a in follow if a not in incoming), next(iter(follow)))
        path = [start]
        seen = {start: 0}
        while follow.get(path[-1]):
            here = path[-1]
            nxt = follow[here].pop()
            if not follow[here]:
                del follow[here]
            if nxt in seen:                             # closed: also cuts the small loop off a figure eight
                k = seen[nxt]
                loops.append(path[k:])
                for x in path[k + 1:]:
                    seen.pop(x, None)
                path = path[:k + 1]
                if k == 0 and not follow.get(nxt):
                    path = []
                    break
            else:
                seen[nxt] = len(path)
                path.append(nxt)
        if len(path) > 1:
            open_.append(path)
    gaps = len(open_)
    while open_:                                        # join the loose ends, nearest first
        chain = open_.pop(0)
        while open_:
            end, begin = s.v[first[chain[-1]]], s.v[first[chain[0]]]
            d = [np.linalg.norm(s.v[first[c[0]]] - end) for c in open_]
            k = int(np.argmin(d))
            if d[k] > np.linalg.norm(begin - end):
                break
            chain += open_.pop(k)
        loops.append(chain)
    return [np.array([first[x] for x in lp]) for lp in loops if len(lp) >= 3], gaps


def _cap(s: _Soup, origin: np.ndarray, normal: np.ndarray, number: int, eps: float) -> tuple[_Soup, int]:
    loops, gaps = _loops(s, origin, normal, eps)
    if not loops:
        return s, 0
    helper = np.eye(3)[int(np.argmin(np.abs(normal)))]
    x = np.cross(helper, normal)
    x /= np.linalg.norm(x)
    y = np.cross(normal, x)
    flat = [np.column_stack([(s.v[lp] - origin) @ x, (s.v[lp] - origin) @ y]) for lp in loops]
    order = np.concatenate(loops)
    tri = np.asarray(m3d.triangulate(flat, 1e-9), dtype=np.int64).reshape(-1, 3)
    if not len(tri):
        return s, gaps
    f = order[tri]
    keep = (f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])
    f = f[keep]
    n = np.cross(s.v[f[:, 1]] - s.v[f[:, 0]], s.v[f[:, 2]] - s.v[f[:, 0]]) @ normal
    if n.sum() < 0:
        f = f[:, ::-1]
    # the cap has vertices of its own: its color is not stretched from the texture around it
    vid, inv = np.unique(f, return_inverse=True)
    base = len(s.v)
    return _Soup(np.vstack([s.v, s.v[vid]]), np.vstack([s.a, s.a[vid]]), np.vstack([s.f, inv.reshape(-1, 3) + base]),
                 np.concatenate([s.tag, np.full(len(f), number)])), gaps


def _mend(s: _Soup, eps: float) -> _Soup:
    """Splits border triangles at border vertices that lie in the middle of their edges (left where two cuts meet)."""
    for _ in range(4):
        used, inv = np.unique(s.f, return_inverse=True)
        place = _ids(s.v[used], eps * 2)[inv].reshape(-1, 3)
        e = np.vstack([place[:, [0, 1]], place[:, [1, 2]], place[:, [2, 0]]])
        owner = np.tile(np.arange(len(s.f)), 3)
        corner = np.repeat(np.arange(3), len(s.f))
        key, back, count = np.unique(np.sort(e, 1), axis=0, return_inverse=True, return_counts=True)
        border = np.nonzero((count[back.ravel()] == 1) & (e[:, 0] != e[:, 1]))[0]
        if not len(border):
            return s
        ends = s.v[np.column_stack([s.f[owner[border], corner[border]], s.f[owner[border], (corner[border] + 1) % 3]])]
        spots = np.unique(ends.reshape(-1, 3).round(12), axis=0)
        tree = cKDTree(spots)
        faces, tags, drop, v, a = [], [], set(), [s.v], [s.a]
        total = len(s.v)
        for b, (p, q) in zip(border, ends):
            fi = int(owner[b])
            length = np.linalg.norm(q - p)
            if fi in drop or length < 8 * eps:
                continue
            near = spots[tree.query_ball_point((p + q) / 2, length / 2)]
            t = (near - p) @ (q - p) / length ** 2
            gap = np.linalg.norm(near - (p + t[:, None] * (q - p)), axis=1)
            ok = (gap < 3 * eps) & (t * length > 4 * eps) & ((1 - t) * length > 4 * eps)
            if not ok.any():
                continue
            k = int(np.nonzero(ok)[0][np.argmin(np.abs(t[ok] - 0.5))])
            i, j, o = (int(s.f[fi, (corner[b] + n) % 3]) for n in range(3))
            v.append(near[k][None])
            a.append((s.a[i] + t[k] * (s.a[j] - s.a[i]))[None])
            faces += [(i, total, o), (total, j, o)]
            tags += [s.tag[fi]] * 2
            total += 1
            drop.add(fi)
        if not drop:
            return s
        keep = np.ones(len(s.f), bool)
        keep[list(drop)] = False
        s = _Soup(np.vstack(v), np.vstack(a), np.vstack([s.f[keep], np.array(faces)]), np.concatenate([s.tag[keep], tags]))
    return s


def _soup(mesh: trimesh.Trimesh) -> tuple[_Soup, str]:
    vis = mesh.visual
    uv = getattr(vis, "uv", None)
    if vis.kind == "texture" and uv is not None and len(uv) == len(mesh.vertices):
        kind, a = "uv", np.asarray(uv, dtype=np.float64)
    elif vis.kind in ("vertex", "face"):
        kind, a = "color", np.asarray(vis.vertex_colors, dtype=np.float64)
    else:
        kind, a = "none", np.zeros((len(mesh.vertices), 0))
    return _Soup(np.asarray(mesh.vertices, dtype=np.float64), a, np.asarray(mesh.faces, dtype=np.int64), np.full(len(mesh.faces), -1)), kind


def _spare_patch(mesh: trimesh.Trimesh, maps, color: tuple[int, int, int]) -> np.ndarray | None:
    """Paints a flat square in an unused corner of the texture; its UV, or None when the texture is full."""
    from PIL import Image
    from scipy import ndimage

    from .texture import rasterize_uv

    w, h = maps.base.size
    used = rasterize_uv(mesh, (w, h)).mask
    free = ndimage.distance_transform_edt(~np.pad(used, 1, constant_values=True))[1:-1, 1:-1]
    row, col = np.unravel_index(int(np.argmax(free)), free.shape)
    r = int(min(free[row, col] * 0.5, 24))
    if r < 3:
        return None
    for name, value in (("base", (*color, 255)), ("metallic", 0), ("roughness", 200), ("normal", (128, 128, 255))):
        img = getattr(maps, name)
        if img is not None:
            k = img.size[0] / w
            img = img.copy()
            img.paste(value, tuple(int(x * k) for x in (col - r, row - r, col + r, row + r)))
            setattr(maps, name, img)
    return np.array([(col + 0.5) / w, 1 - (row + 0.5) / h])


def _finish(s: _Soup, kind: str, mesh: trimesh.Trimesh, maps, patch: np.ndarray | None, color) -> trimesh.Trimesh:
    from .pbr import with_maps
    from .texture import texture_image

    a = s.a.copy()
    capped = np.unique(s.f[s.tag >= 0])
    if len(capped) and kind == "uv":
        if patch is not None:
            a[capped] = patch
        else:                                           # one texel for the whole cap: the most typical color of its edge
            img = texture_image(mesh)
            if img is not None:
                px = np.asarray(img.convert("RGB"), dtype=np.float64)
                uv = s.a[capped] % 1.0
                c = px[np.clip(((1 - uv[:, 1]) * px.shape[0]).astype(int), 0, px.shape[0] - 1),
                       np.clip((uv[:, 0] * px.shape[1]).astype(int), 0, px.shape[1] - 1)]
                a[capped] = s.a[capped][int(np.argmin(np.abs(c - np.median(c, axis=0)).sum(1)))]
    elif len(capped) and kind == "color":
        a[capped] = (*color, 255) if color is not None else np.median(s.a[capped], axis=0)
    out = trimesh.Trimesh(s.v, s.f, process=False)
    if kind == "uv":
        out.visual = trimesh.visual.TextureVisuals(uv=a, material=mesh.visual.material)
        if patch is not None:
            out = with_maps(out, maps, name=getattr(mesh.visual.material, "name", None) or "pbr")
    elif kind == "color":
        out.visual = trimesh.visual.ColorVisuals(out, vertex_colors=np.clip(a, 0, 255).astype(np.uint8))
    good = out.area_faces > 1e-16
    out.update_faces(good)
    out.remove_unreferenced_vertices()
    out.merge_vertices(merge_tex=False, merge_norm=True)
    return out


def box_planes(center, size, rotation_deg=(0.0, 0.0, 0.0)) -> list[tuple[np.ndarray, np.ndarray]]:
    """(point, outward normal) of the six sides of a box."""
    from scipy.spatial.transform import Rotation

    r = Rotation.from_euler("xyz", rotation_deg, degrees=True).as_matrix()
    c = np.asarray(center, dtype=np.float64)
    out = []
    for axis in range(3):
        for sign in (-1.0, 1.0):
            n = r[:, axis] * sign
            out.append((c + n * float(size[axis]) / 2, n))
    return out


def open_edges(mesh: trimesh.Trimesh) -> int:
    _, f, _ = weld(mesh)
    f = np.asarray(f)
    e = np.sort(np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    e = e[e[:, 0] != e[:, 1]]
    _, n = np.unique(e, axis=0, return_counts=True)
    return int((n == 1).sum())


def cut(mesh: trimesh.Trimesh, planes: list[tuple[np.ndarray, np.ndarray]], cap_color: tuple[int, int, int] | None = None
        ) -> tuple[trimesh.Trimesh | None, trimesh.Trimesh | None, dict]:
    """(piece, rest, report): the piece is what lies inside every plane (point, outward normal). Either is None when empty."""
    from .pbr import maps_of

    s, kind = _soup(mesh)
    eps = float(np.linalg.norm(mesh.extents)) * 1e-7 + 1e-12
    apart, gaps = [], 0
    for i, (origin, normal) in enumerate(planes):
        origin, normal = np.asarray(origin, dtype=np.float64), np.asarray(normal, dtype=np.float64)
        normal = normal / np.linalg.norm(normal)
        s, out = _split(s, origin, normal, eps)
        apart.append(out.take(out.tag < 0))
        s, g = _cap(s, origin, normal, i, eps)
        gaps += g
    caps = s.take(s.tag >= 0)
    apart.append(_Soup(caps.v, caps.a, caps.f[:, ::-1], caps.tag))
    parts, base = [], 0
    for p in apart:
        parts.append(_Soup(p.v, p.a, p.f + base, p.tag))
        base += len(p.v)
    rest = _Soup(np.vstack([p.v for p in parts]), np.vstack([p.a for p in parts]), np.vstack([p.f for p in parts]),
                 np.concatenate([p.tag for p in parts]))
    maps = patch = None
    if cap_color is not None and kind == "uv":
        maps = maps_of(mesh)
        patch = _spare_patch(mesh, maps, cap_color) if maps is not None else None
    found = []
    for soup in (s, rest):
        if not (soup.tag < 0).any():
            found.append(None)
            continue
        if len(planes) > 1:
            soup = _mend(soup, eps)
        found.append(_finish(soup, kind, mesh, maps, patch, cap_color))
    report = {"open_edges_before": open_edges(mesh), "gaps_bridged": gaps, "cap_faces": int(len(caps.f))}
    for name, m in zip(("piece", "rest"), found):
        if m is not None:
            report[name] = {"faces": int(len(m.faces)), "open_edges": open_edges(m), "size": [round(float(x), 4) for x in m.extents]}
    return found[0], found[1], report
