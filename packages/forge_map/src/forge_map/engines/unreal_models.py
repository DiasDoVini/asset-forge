"""The 3D models of an Unreal package: every asset becomes one plain mesh file plus rows in a material table.

Unreal's own glTF importer makes a separate asset, material and texture per file and per node: a tower in two parts
arrives as two meshes, a kit of forty models brings forty copies of the same atlas, and its materials do not support
instancing in a packaged game. Here the nodes are joined with their transforms, equal textures are written once, and
the import script builds the materials from the table.

Meshes keep the glTF frame (Y up, meters, right-handed), which Unreal's importer turns into X, Z, Y centimeters: map x,
map y and height, without mirroring.
"""
from __future__ import annotations

import hashlib
import io
import json
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

MAX_TEXTURE = 2048
CONVEX_ABOVE = 20_000              # triangles: heavier models collide with convex hulls instead of their own triangles
TRUNK = ("tree", "dead_tree")

_TYPES = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
_WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def linear(c: float) -> float:
    """sRGB 0..1 to linear: Unreal's color parameters are linear."""
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_linear(color: str, alpha: float = 1.0) -> list[float]:
    h = color.lstrip("#")
    return [round(linear(int(h[i:i + 2], 16) / 255), 5) for i in (0, 2, 4)] + [alpha]


@dataclass
class Prim:
    positions: np.ndarray          # N×3
    normals: np.ndarray
    uv: np.ndarray                 # N×2, v from the top (glTF)
    faces: np.ndarray              # M×3, counter-clockwise seen from outside
    material: str                  # key in Models.materials


@dataclass
class Models:
    """Writes the meshes, textures and materials of one package."""

    pkg: Any
    materials: dict[str, dict[str, Any]] = field(default_factory=dict)
    meshes: dict[str, dict[str, Any]] = field(default_factory=dict)
    _textures: dict[str, str] = field(default_factory=dict)

    # ---- tables
    def material(self, m: dict[str, Any], name: str = "") -> str:
        """Key of a material, adding it to the table. Equal ones share a key."""
        digest = hashlib.sha1(json.dumps(m, sort_keys=True).encode()).hexdigest()[:8]
        key = f"{name}_{digest}" if name else digest
        self.materials.setdefault(key, m)
        return key

    def flat(self, color: str) -> str:
        return self.material({"kind": "pbr", "color": hex_linear(color), "roughness": 0.85, "metallic": 0.0},
                             "color_" + color.lstrip("#").lower())

    def texture(self, data: bytes, max_side: int = MAX_TEXTURE) -> str:
        """Writes an image of a model once, however many models carry it."""
        digest = hashlib.sha1(data).hexdigest()[:12]
        if digest not in self._textures:
            im = Image.open(io.BytesIO(data))
            if max(im.size) > max_side or im.format not in ("PNG", "JPEG"):
                im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
                im.thumbnail((max_side, max_side), Image.LANCZOS)
                buf = io.BytesIO()
                im.save(buf, "PNG")
                data, ext = buf.getvalue(), "png"
            else:
                ext = "png" if im.format == "PNG" else "jpg"
            rel = f"textures/model_{digest}.{ext}"
            self.pkg.add(rel, data)
            self._textures[digest] = rel
        return self._textures[digest]

    def mesh(self, mid: str, prims: list[Prim], collision: dict[str, Any] | None = None, lods: bool = False) -> str:
        """Writes meshes/<mid>.glb: one mesh, one section per material."""
        prims = _join(prims)
        faces = sum(len(p.faces) for p in prims)
        rel = f"meshes/{mid}.glb"
        self.pkg.add(rel, glb(mid, prims))
        pts = np.concatenate([p.positions for p in prims])
        lo, hi = pts.min(0), pts.max(0)
        self.meshes[mid] = {"file": rel, "materials": [p.material for p in prims], "triangles": faces, "lods": lods,
                            "collision": collision or {"type": "none"},
                            # X, Y, Z in Unreal's frame
                            "size_cm": [round(float(v) * 100, 1) for v in (hi - lo)[[0, 2, 1]]],
                            "min_cm": [round(float(v) * 100, 1) for v in lo[[0, 2, 1]]]}
        return mid

    # ---- assets
    def model(self, mid: str, path: Path, kinds: set[str], blocks: bool) -> str | None:
        """An asset's glTF as one mesh. `kinds` are the map kinds that use it. None when it holds no triangles."""
        prims = read_model(path, self)
        if not prims:
            return None
        return self.mesh(mid, prims, collision_for(prims, kinds) if blocks else None, lods=True)

    def sprite(self, mid: str, path: Path, width: float, height: float) -> str:
        """A picture as two crossed planes standing on the ground, visible from every side."""
        im = Image.open(path).convert("RGBA")
        buf = io.BytesIO()
        im.save(buf, "PNG")
        h = max(height, 0.1)
        w = h * im.width / max(im.height, 1)
        if w > width * 2:
            w, h = width * 2, width * 2 * im.height / max(im.width, 1)
        key = self.material({"kind": "pbr", "color": [1, 1, 1, 1], "albedo": self.texture(buf.getvalue()), "roughness": 0.9,
                             "metallic": 0.0, "blend": "masked", "two_sided": True}, "sprite")
        x = np.array([-w / 2, w / 2, w / 2, -w / 2])
        y = np.array([0, 0, h, h])
        a = np.stack([x, y, np.zeros(4)], 1)
        p = np.concatenate([a, a[:, [2, 1, 0]]])
        n = np.repeat([[0.0, 0, 1], [1.0, 0, 0]], 4, 0)
        uv = np.tile([[0, 1], [1, 1], [1, 0], [0, 0]], (2, 1))
        f = np.array([[0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6]])
        return self.mesh(mid, [Prim(p, n, uv, f, key)])


# ---------------------------------------------------------------- reading glTF

def _accessor(doc: dict, buf: bytes, i: int) -> np.ndarray:
    a = doc["accessors"][i]
    if "sparse" in a or "bufferView" not in a:
        raise ValueError("sparse accessor")
    v = doc["bufferViews"][a["bufferView"]]
    t, n = np.dtype(_TYPES[a["componentType"]]), _WIDTH[a["type"]]
    start = v.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = v.get("byteStride") or t.itemsize * n
    if stride == t.itemsize * n:
        out = np.frombuffer(buf, t, a["count"] * n, start).reshape(a["count"], n)
    else:
        raw = np.frombuffer(buf, "u1", stride * (a["count"] - 1) + t.itemsize * n, start)
        rows = np.lib.stride_tricks.as_strided(raw, (a["count"], t.itemsize * n), (stride, 1))
        out = np.ascontiguousarray(rows).view(t).reshape(a["count"], n)
    if a.get("normalized"):
        out = out.astype(np.float64) / np.iinfo(t).max
    return out


def _matrix(node: dict) -> np.ndarray:
    if "matrix" in node:
        return np.array(node["matrix"], np.float64).reshape(4, 4).T
    m = np.eye(4)
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    m[:3, :3] = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                          [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                          [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]) * node.get("scale", (1, 1, 1))
    m[:3, 3] = node.get("translation", (0, 0, 0))
    return m


def _material(doc: dict, buf: bytes, i: int | None, models: Models) -> str:
    if i is None:
        return models.material({"kind": "pbr", "color": [1, 1, 1, 1], "roughness": 0.9, "metallic": 0.0}, "plain")
    m = doc["materials"][i]
    pbr = m.get("pbrMetallicRoughness", {})

    def image(ref: dict | None) -> str | None:
        if not ref:
            return None
        src = doc["textures"][ref["index"]].get("source")
        view = doc["images"][src].get("bufferView") if src is not None else None
        if view is None:
            return None
        v = doc["bufferViews"][view]
        o = v.get("byteOffset", 0)
        return models.texture(buf[o:o + v["byteLength"]])

    out = {"kind": "pbr", "color": pbr.get("baseColorFactor", [1, 1, 1, 1]), "roughness": pbr.get("roughnessFactor", 1.0),
           "metallic": pbr.get("metallicFactor", 1.0), "albedo": image(pbr.get("baseColorTexture")),
           "normal": image(m.get("normalTexture")), "normal_gl": True, "orm": image(pbr.get("metallicRoughnessTexture")),
           "emissive": image(m.get("emissiveTexture")), "emissive_color": m.get("emissiveFactor", [0, 0, 0]),
           "two_sided": bool(m.get("doubleSided")), "blend": {"MASK": "masked", "BLEND": "translucent"}.get(m.get("alphaMode"), "opaque")}
    return models.material({k: v for k, v in out.items() if v is not None}, "model")


def _flat_normals(p: np.ndarray) -> np.ndarray:
    """Normals of unshared triangles (three rows each)."""
    a, b, c = p[0::3], p[1::3], p[2::3]
    n = np.cross(b - a, c - a)
    return np.repeat(n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12), 3, 0)


def read_model(path: Path, models: Models) -> list[Prim]:
    """Every triangle of a .glb in the model's own space, node transforms applied. Files with compression or parts
    outside the binary go through trimesh."""
    raw = Path(path).read_bytes()
    try:
        magic, _, _ = struct.unpack_from("<4sII", raw)
        n, _ = struct.unpack_from("<II", raw, 12)
        if magic != b"glTF":
            raise ValueError("not a .glb")
        doc = json.loads(raw[20:20 + n])
        if doc.get("extensionsRequired"):
            raise ValueError("needs " + ", ".join(doc["extensionsRequired"]))
        return _read_glb(doc, raw[20 + n + 8:], models)
    except (ValueError, KeyError, struct.error):
        import trimesh

        data = trimesh.load(path, force="scene").export(file_type="glb")
        n, _ = struct.unpack_from("<II", data, 12)
        return _read_glb(json.loads(data[20:20 + n]), data[20 + n + 8:], models)


def _read_glb(doc: dict, buf: bytes, models: Models) -> list[Prim]:
    out: list[Prim] = []
    nodes = doc.get("nodes", [])

    def visit(i: int, parent: np.ndarray) -> None:
        node = nodes[i]
        m = parent @ _matrix(node)
        for p in doc["meshes"][node["mesh"]]["primitives"] if "mesh" in node else ():
            if p.get("mode", 4) != 4:
                continue
            attrs = p["attributes"]
            pos = _accessor(doc, buf, attrs["POSITION"]).astype(np.float64) @ m[:3, :3].T + m[:3, 3]
            f = (_accessor(doc, buf, p["indices"]).ravel().astype(np.int64) if "indices" in p else np.arange(len(pos))).reshape(-1, 3)
            if np.linalg.det(m[:3, :3]) < 0:
                f = f[:, ::-1]
            uv = _accessor(doc, buf, attrs["TEXCOORD_0"]).astype(np.float64) if "TEXCOORD_0" in attrs else np.zeros((len(pos), 2))
            if "NORMAL" in attrs:
                nor = _accessor(doc, buf, attrs["NORMAL"]).astype(np.float64) @ np.linalg.inv(m[:3, :3])
                nor /= np.maximum(np.linalg.norm(nor, axis=1, keepdims=True), 1e-12)
            else:                              # glTF: a mesh without normals is flat shaded
                pos, uv = pos[f.ravel()], uv[f.ravel()]
                nor, f = _flat_normals(pos), np.arange(len(pos)).reshape(-1, 3)
            if len(f):
                out.append(Prim(pos, nor, uv, f, _material(doc, buf, p.get("material"), models)))
        for c in node.get("children", ()):
            visit(c, m)

    scene = doc.get("scenes", [{}])[doc.get("scene", 0)]
    for i in scene.get("nodes", range(len(nodes))):
        visit(i, np.eye(4))
    return out


# ---------------------------------------------------------------- writing glTF

def _join(prims: list[Prim]) -> list[Prim]:
    out: dict[str, Prim] = {}
    for p in prims:
        q = out.get(p.material)
        out[p.material] = p if q is None else Prim(
            np.concatenate([q.positions, p.positions]), np.concatenate([q.normals, p.normals]),
            np.concatenate([q.uv, p.uv]), np.concatenate([q.faces, p.faces + len(q.positions)]), p.material)
    return list(out.values())


def glb(name: str, prims: list[Prim]) -> bytes:
    """A minimal binary glTF: one node, one mesh, materials by name only."""
    chunks: list[bytes] = []
    views, accs, out = [], [], []

    def put(a: np.ndarray, kind: str, comp: int, target: int, bounds: bool = False) -> int:
        data = np.ascontiguousarray(a).tobytes()
        views.append({"buffer": 0, "byteOffset": sum(map(len, chunks)), "byteLength": len(data), "target": target})
        chunks.append(data + b"\0" * (-len(data) % 4))
        acc = {"bufferView": len(views) - 1, "componentType": comp, "count": len(a) if kind != "SCALAR" else a.size, "type": kind}
        if bounds:
            acc |= {"min": a.min(0).tolist(), "max": a.max(0).tolist()}
        accs.append(acc)
        return len(accs) - 1

    for i, p in enumerate(prims):
        out.append({"attributes": {"POSITION": put(p.positions.astype("<f4"), "VEC3", 5126, 34962, True),
                                   "NORMAL": put(p.normals.astype("<f4"), "VEC3", 5126, 34962),
                                   "TEXCOORD_0": put(p.uv.astype("<f4"), "VEC2", 5126, 34962)},
                    "indices": put(p.faces.astype("<u4").ravel(), "SCALAR", 5125, 34963), "material": i})
    blob = b"".join(chunks)
    doc = {"asset": {"version": "2.0", "generator": "Asset Forge"}, "scene": 0, "scenes": [{"nodes": [0]}],
           "nodes": [{"mesh": 0, "name": name}], "meshes": [{"name": name, "primitives": out}],
           "materials": [{"name": p.material} for p in prims], "accessors": accs, "bufferViews": views,
           "buffers": [{"byteLength": len(blob)}]}
    j = json.dumps(doc, separators=(",", ":")).encode()
    j += b" " * (-len(j) % 4)
    return (struct.pack("<4sII", b"glTF", 2, 28 + len(j) + len(blob)) + struct.pack("<II", len(j), 0x4E4F534A) + j
            + struct.pack("<II", len(blob), 0x004E4942) + blob)


# ---------------------------------------------------------------- collision

def collision_for(prims: list[Prim], kinds: set[str]) -> dict[str, Any]:
    """How a blocking model collides: a tree by its trunk (a capsule: the crown must not stop cameras, shots or
    teleport arcs), a heavy model by convex hulls and everything else by its own triangles."""
    pts = np.concatenate([p.positions for p in prims])
    height = float(pts[:, 1].max())
    if kinds and kinds <= set(TRUNK) and height > 1:
        low = pts[pts[:, 1] < height * 0.2]
        center = (low.min(0) + low.max(0)) / 2 if len(low) else np.zeros(3)
        reach = float(np.percentile(np.hypot(*(low - center)[:, [0, 2]].T), 60)) if len(low) else 0.3
        r = float(np.clip(reach, 0.12, min(0.6, height * 0.08)))
        return {"type": "capsule", "radius_cm": round(r * 100, 1), "height_cm": round(max(height * 0.6, r * 2.2) * 100, 1),
                "x_cm": round(float(center[0]) * 100, 1), "y_cm": round(float(center[2]) * 100, 1)}
    return {"type": "convex" if sum(len(p.faces) for p in prims) > CONVEX_ABOVE else "triangles"}
