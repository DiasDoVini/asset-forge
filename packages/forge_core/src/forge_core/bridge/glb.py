"""Minimal GLB/glTF reader for the bridge: counts triangles and pulls textures out per material, without the 3D package."""
from __future__ import annotations

import base64
import io
import json
import re
import struct
import unicodedata
from pathlib import Path
from typing import Any

from PIL import Image


class Glb:
    def __init__(self, path: Path):
        self.path = Path(path)
        raw = self.path.read_bytes()
        self.bin = b""
        if raw[:4] == b"glTF":
            pos, length = 12, struct.unpack_from("<I", raw, 8)[0]
            self.json: dict[str, Any] = {}
            while pos + 8 <= min(length, len(raw)):
                size, kind = struct.unpack_from("<II", raw, pos)
                chunk = raw[pos + 8:pos + 8 + size]
                if kind == 0x4E4F534A:
                    self.json = json.loads(chunk)
                elif kind == 0x004E4942:
                    self.bin = chunk
                pos += 8 + size
        else:
            self.json = json.loads(raw)

    def _all(self, key: str) -> list[dict[str, Any]]:
        return self.json.get(key) or []

    @property
    def skinned(self) -> bool:
        return bool(self._all("skins"))

    @property
    def animations(self) -> list[str]:
        return [a.get("name") or f"Clip{i}" for i, a in enumerate(self._all("animations"))]

    def triangles(self) -> int:
        total = 0
        for m in self._all("meshes"):
            for p in m.get("primitives", []):
                if p.get("mode", 4) != 4:
                    continue
                acc = p.get("indices", p.get("attributes", {}).get("POSITION"))
                if acc is not None:
                    total += self._all("accessors")[acc]["count"] // 3
        return total

    def used_materials(self) -> list[tuple[int | None, bool]]:
        """(material index or None, has vertex colours) of every material the geometry uses."""
        seen: dict[int | None, bool] = {}
        for m in self._all("meshes"):
            for p in m.get("primitives", []):
                i = p.get("material")
                seen[i] = seen.get(i, False) or "COLOR_0" in p.get("attributes", {})
        return list(seen.items())

    def image(self, texture: dict[str, Any] | None) -> Image.Image | None:
        if not texture:
            return None
        tex = self._all("textures")[texture["index"]]
        src = tex.get("source", (tex.get("extensions") or {}).get("EXT_texture_webp", {}).get("source"))
        if src is None:
            return None
        im = self._all("images")[src]
        if "bufferView" in im:
            bv = self._all("bufferViews")[im["bufferView"]]
            buf = self._all("buffers")[bv.get("buffer", 0)]
            data = self.bin if not buf.get("uri") else self._uri(buf["uri"])
            off = bv.get("byteOffset", 0)
            data = data[off:off + bv["byteLength"]]
        else:
            data = self._uri(im["uri"])
        return Image.open(io.BytesIO(data))

    def _uri(self, uri: str) -> bytes:
        if uri.startswith("data:"):
            return base64.b64decode(uri.split(",", 1)[1])
        target = (self.path.parent / uri).resolve()
        if not target.is_relative_to(self.path.parent.resolve()):
            raise ValueError(f"texture outside the asset folder: {uri}")
        return target.read_bytes()


def camel(text: str) -> str:
    """Same rule as the script that runs in the engine: "wooden barrel" -> "WoodenBarrel"."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return "".join(p[:1].upper() + p[1:] for p in re.split(r"[^A-Za-z0-9]+", text) if p) or "Asset"


def _orm(glb: Glb, mr: dict | None, occ: dict | None) -> Image.Image | None:
    """Unreal's packing (R occlusion, G roughness, B metallic). glTF already uses G and B; only R may live elsewhere."""
    m, o = glb.image(mr), glb.image(occ)
    if m is None and o is None:
        return None
    same = mr and occ and mr["index"] == occ["index"]
    if m is not None:
        m = m.convert("RGB")
        if same:
            return m
        r = o.convert("RGB").resize(m.size).getchannel(0) if o is not None else Image.new("L", m.size, 255)
        return Image.merge("RGB", (r, m.getchannel(1), m.getchannel(2)))
    r = o.convert("RGB").getchannel(0)
    white = Image.new("L", r.size, 255)
    return Image.merge("RGB", (r, white, white))


def _transparency(im: Image.Image | None) -> str:
    """What a material marked as see-through really needs. Many tools mark every textured material that way, and in an engine
    that costs speed and draws the surfaces in the wrong order."""
    if im is None or "A" not in im.convert("RGBA" if "transparency" in im.info else im.mode).getbands():
        return ""
    counts = im.convert("RGBA").getchannel("A").histogram()
    total = max(sum(counts), 1)
    if sum(counts[:250]) / total < 0.001:
        return ""
    return "mask" if sum(counts[16:240]) / total < 0.05 else "blend"


def extract_materials(glb: Glb, out: Path, base: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Writes the textures of each used material as PNG and describes it for the shared master material.
    Returns (materials, warnings)."""
    out.mkdir(parents=True, exist_ok=True)
    mats, warnings, names = [], [], set()
    for index, vcol in glb.used_materials():
        m = glb._all("materials")[index] if index is not None else {}
        slot = m.get("name") or (f"material_{index}" if index is not None else "default")
        name = camel(f"{base} {slot}") if len(glb.used_materials()) > 1 else camel(base)
        while name.lower() in names:
            name += "2"
        names.add(name.lower())
        pbr = m.get("pbrMetallicRoughness") or {}
        textures: dict[str, dict[str, Any]] = {}

        def put(param: str, suffix: str, use: str, im: Image.Image | None) -> None:
            if im is None:
                return
            if im.mode not in ("RGB", "RGBA", "L"):
                im = im.convert("RGBA" if "transparency" in im.info or im.mode in ("PA", "LA") else "RGB")
            f = out / f"T_{name}_{suffix}.png"
            im.save(f)
            textures[param] = {"file": f.as_posix(), "name": f.stem, "use": use}

        base_im = glb.image(pbr.get("baseColorTexture"))
        mode = {"MASK": "mask", "BLEND": "blend"}.get(m.get("alphaMode", "OPAQUE"), "")
        if mode == "blend" and (pbr.get("baseColorFactor") or [1, 1, 1, 1])[3] > 0.99:
            mode = _transparency(base_im)
        if base_im is not None and not mode:
            base_im = base_im.convert("RGB")      # an ignored alpha would only cost memory
        put("BaseColorMap", "BaseColor", "color", base_im)
        put("NormalMap", "Normal", "normal", (n := glb.image(m.get("normalTexture"))) and n.convert("RGB"))
        put("ORMMap", "ORM", "data", _orm(glb, pbr.get("metallicRoughnessTexture"), m.get("occlusionTexture")))
        put("EmissiveMap", "Emissive", "color", (e := glb.image(m.get("emissiveTexture"))) and e.convert("RGB"))
        strength = ((m.get("extensions") or {}).get("KHR_materials_emissive_strength") or {}).get("emissiveStrength", 1.0)
        glow = [c * strength for c in m.get("emissiveFactor", [0, 0, 0])]
        for t in (pbr.get("baseColorTexture"), m.get("normalTexture")):
            if t and "KHR_texture_transform" in (t.get("extensions") or {}):
                warnings.append("texture_transform")
        rough_d, metal_d = (1.0, 1.0) if m else (0.8, 0.0)
        mats.append({"slot": slot, "name": name, "textures": textures, "blend": mode, "cutoff": m.get("alphaCutoff", 0.5),
                     "two_sided": bool(m.get("doubleSided")),
                     "scalars": {"Roughness": pbr.get("roughnessFactor", rough_d), "Metallic": pbr.get("metallicFactor", metal_d),
                                 **({"VertexColorAmount": 1.0} if vcol else {})},
                     "vectors": {"BaseColorTint": pbr.get("baseColorFactor", [1, 1, 1, 1]),
                                 **({"EmissiveTint": [*glow, 1.0]} if any(glow) else {})}})
    return mats, sorted(set(warnings))
