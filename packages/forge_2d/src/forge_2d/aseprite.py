"""Reading and writing the Aseprite binary format (.aseprite / .ase), without depending on Aseprite.

Reference: https://github.com/aseprite/aseprite/blob/main/docs/ase-file-specs.md

Reading: RGBA, grayscale and indexed (palette + transparent index); layers (visibility, groups, opacity,
the most common blend modes), raw/compressed/linked cels, tilemap layers with embedded tilesets, tags (with
direction and repeats), per-frame durations and slices (rectangle, 9-slice center and pivot). Reference layers and
external tilesets are skipped.
Each frame comes composited into an RGBA image of the canvas size; `layers=True` also returns each layer separately.

Writing: RGBA, one layer at a time (or several, named), one compressed cel per frame/layer, tags and durations.
What is written is read back by this module and by Aseprite.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

import numpy as np
from PIL import Image

from forge_core.i18n import tr

MAGIC_FILE = 0xA5E0
MAGIC_FRAME = 0xF1FA

DIRECTIONS = ["forward", "reverse", "pingpong", "pingpong_reverse"]  # 0..3
BLEND_NAMES = ["normal", "multiply", "screen", "overlay", "darken", "lighten", "color_dodge", "color_burn", "hard_light",
               "soft_light", "difference", "exclusion", "hue", "saturation", "color", "luminosity", "addition",
               "subtract", "divide"]


class AsepriteError(ValueError):
    pass


@dataclass
class AseLayer:
    name: str
    flags: int
    type: int            # 0 normal, 1 group, 2 tilemap
    child_level: int
    blend: int
    opacity: int
    tileset: int | None = None   # tilemap layers
    effects: list[dict[str, Any]] = field(default_factory=list)   # Asset Forge editor effects
    clip: bool = False           # clipping mask (only where the layer below has pixels)

    @property
    def visible(self) -> bool:
        return bool(self.flags & 1)

    @property
    def reference(self) -> bool:
        return bool(self.flags & 64)


@dataclass
class AseCel:
    layer: int
    x: int
    y: int
    opacity: int
    z: int
    image: Image.Image | None      # RGBA (tilemaps: rendered from the tileset at the end of reading)
    link: int | None = None        # frame to copy from (linked cel)
    tilemap: tuple[int, int, list[int]] | None = None   # (columns, rows, indices) in tilemap cels


@dataclass
class AseTag:
    name: str
    from_: int
    to: int
    direction: str = "forward"
    repeat: int = 0


@dataclass
class AseFile:
    width: int
    height: int
    color_depth: int
    layers: list[AseLayer] = field(default_factory=list)
    frames: list[list[AseCel]] = field(default_factory=list)   # cels of each frame
    durations: list[int] = field(default_factory=list)         # ms
    tags: list[AseTag] = field(default_factory=list)
    palette: list[tuple[int, int, int, int]] = field(default_factory=list)
    slices: list[dict[str, Any]] = field(default_factory=list)
    tilesets: dict[int, tuple[int, int, list[Image.Image]]] = field(default_factory=dict)  # id -> (tw, th, tiles)
    grid: tuple[int, int, int, int] = (0, 0, 16, 16)
    pixel_ratio: tuple[int, int] = (1, 1)
    skipped: list[str] = field(default_factory=list)           # what was not read (tilemaps...)

    # ---- composition -----------------------------------------------------
    def parents(self, idx: int) -> list[int]:
        """Indices of the groups above the layer. In the file the group comes BEFORE its children (level + 1)."""
        out = []
        level = self.layers[idx].child_level
        for j in range(idx - 1, -1, -1):
            o = self.layers[j]
            if o.type == 1 and o.child_level == level - 1:
                out.append(j)
                level = o.child_level
                if level == 0:
                    break
        return out

    def _layer_visible(self, idx: int) -> bool:
        """Visible if it and all the groups above it are visible."""
        return self.layers[idx].visible and all(self.layers[j].visible for j in self.parents(idx))

    def resolved_cels(self, frame: int) -> list[AseCel]:
        """Cels of the frame with linked ones already resolved to the original image."""
        out = []
        for c in self.frames[frame]:
            if c.link is not None:
                src = next((s for s in self.frames[c.link] if s.layer == c.layer and s.link is None), None)
                if src is None or src.image is None:
                    continue
                c = AseCel(c.layer, src.x, src.y, c.opacity, c.z, src.image)
            if c.image is not None:
                out.append(c)
        return out

    def _placed(self, c: AseCel) -> np.ndarray:
        """Cel at canvas size (uint8 RGBA), with the cel opacity applied."""
        out = np.zeros((self.height, self.width, 4), np.uint8)
        arr = np.asarray(c.image.convert("RGBA"), np.uint8)
        h, w = arr.shape[:2]
        x0, y0 = max(c.x, 0), max(c.y, 0)
        x1, y1 = min(c.x + w, self.width), min(c.y + h, self.height)
        if x1 > x0 and y1 > y0:
            out[y0:y1, x0:x1] = arr[y0 - c.y:y1 - c.y, x0 - c.x:x1 - c.x]
        if c.opacity < 255:
            out[..., 3] = (out[..., 3].astype(np.uint16) * c.opacity // 255).astype(np.uint8)
        return out

    def render_frame(self, frame: int, include_hidden: bool = False, only_layers: set[int] | None = None) -> Image.Image:
        from .effects import apply_effects

        canvas = np.zeros((self.height, self.width, 4), np.float32)
        by_layer = {c.layer: c for c in self.resolved_cels(frame)}
        clip_base: np.ndarray | None = None
        for li, lay in enumerate(self.layers):
            if lay.type == 1 or lay.reference:
                continue
            c = by_layer.get(li)
            visible = (include_hidden or self._layer_visible(li)) and (only_layers is None or li in only_layers)
            data = apply_effects(self._placed(c), lay.effects) if c is not None else None
            if not lay.clip:
                clip_base = data if (visible and data is not None) else None
            elif data is not None:
                if clip_base is None:
                    data = None
                else:
                    data = data.copy()
                    data[..., 3] = (data[..., 3].astype(np.uint16) * clip_base[..., 3] // 255).astype(np.uint8)
            if not visible or data is None:
                continue
            src = data.astype(np.float32) / 255.0
            group_op = float(np.prod([self.layers[j].opacity / 255.0 for j in self.parents(li)])) if lay.child_level else 1.0
            src[..., 3] *= (lay.opacity / 255.0) * group_op
            canvas = _blend(canvas, src, lay.blend)
        return Image.fromarray(np.clip(canvas * 255 + 0.5, 0, 255).astype(np.uint8), "RGBA")


def _blend(dst: np.ndarray, src: np.ndarray, mode: int) -> np.ndarray:
    """Premultiplied-correct composition of src over dst (floats 0..1) with the Aseprite blend mode."""
    sa, da = src[..., 3:4], dst[..., 3:4]
    sc, dc = src[..., :3], dst[..., :3]
    name = BLEND_NAMES[mode] if 0 <= mode < len(BLEND_NAMES) else "normal"
    if name == "multiply":
        b = sc * dc
    elif name == "screen":
        b = sc + dc - sc * dc
    elif name == "overlay":
        b = np.where(dc <= 0.5, 2 * sc * dc, 1 - 2 * (1 - sc) * (1 - dc))
    elif name == "hard_light":
        b = np.where(sc <= 0.5, 2 * sc * dc, 1 - 2 * (1 - sc) * (1 - dc))
    elif name == "darken":
        b = np.minimum(sc, dc)
    elif name == "lighten":
        b = np.maximum(sc, dc)
    elif name == "difference":
        b = np.abs(dc - sc)
    elif name == "exclusion":
        b = sc + dc - 2 * sc * dc
    elif name == "addition":
        b = np.minimum(1.0, sc + dc)
    elif name == "subtract":
        b = np.maximum(0.0, dc - sc)
    elif name == "color_dodge":
        b = np.where(sc >= 1, 1.0, np.minimum(1.0, dc / np.maximum(1e-6, 1 - sc)))
    elif name == "color_burn":
        b = np.where(sc <= 0, 0.0, 1 - np.minimum(1.0, (1 - dc) / np.maximum(1e-6, sc)))
    elif name == "divide":
        b = np.where(sc <= 0, 1.0, np.minimum(1.0, dc / np.maximum(1e-6, sc)))
    else:  # normal (and hue/sat/color/luminosity, which stay as normal)
        b = sc
    ra = sa + da * (1 - sa)
    # where there's a backdrop, the blend is proportional to its opacity; where there isn't, the source color wins
    mixed = (1 - da) * sc + da * b
    rc = np.where(ra > 0, (sa * mixed + (1 - sa) * da * dc) / np.maximum(ra, 1e-6), 0.0)
    return np.concatenate([rc, ra], axis=-1)


# ---------------------------------------------------------------- reading

class _R:
    def __init__(self, data: bytes) -> None:
        self.d = data
        self.p = 0

    def u8(self) -> int:
        v = self.d[self.p]
        self.p += 1
        return v

    def u16(self) -> int:
        v = struct.unpack_from("<H", self.d, self.p)[0]
        self.p += 2
        return v

    def i32(self) -> int:
        v = struct.unpack_from("<i", self.d, self.p)[0]
        self.p += 4
        return v

    def i16(self) -> int:
        v = struct.unpack_from("<h", self.d, self.p)[0]
        self.p += 2
        return v

    def u32(self) -> int:
        v = struct.unpack_from("<I", self.d, self.p)[0]
        self.p += 4
        return v

    def skip(self, n: int) -> None:
        self.p += n

    def string(self) -> str:
        n = self.u16()
        s = self.d[self.p:self.p + n].decode("utf-8", "replace")
        self.p += n
        return s

    def bytes(self, n: int) -> bytes:
        b = self.d[self.p:self.p + n]
        self.p += n
        return b


def _pixels_to_rgba(raw: bytes, w: int, h: int, depth: int, palette: list[tuple[int, int, int, int]],
                    transparent: int) -> Image.Image:
    if depth == 32:
        arr = np.frombuffer(raw, np.uint8, count=w * h * 4).reshape(h, w, 4)
        return Image.fromarray(arr.copy(), "RGBA")
    if depth == 16:
        arr = np.frombuffer(raw, np.uint8, count=w * h * 2).reshape(h, w, 2)
        rgba = np.stack([arr[..., 0], arr[..., 0], arr[..., 0], arr[..., 1]], axis=-1)
        return Image.fromarray(rgba.copy(), "RGBA")
    if depth == 8:
        idx = np.frombuffer(raw, np.uint8, count=w * h).reshape(h, w)
        pal = np.zeros((256, 4), np.uint8)
        for i, c in enumerate(palette[:256]):
            pal[i] = c
        rgba = pal[idx].copy()
        rgba[idx == transparent, 3] = 0
        return Image.fromarray(rgba, "RGBA")
    raise AsepriteError(tr("unsupported color depth: {depth}", depth=depth))


def read_aseprite(src: str | Path | bytes | BinaryIO) -> AseFile:
    """Reads an .aseprite/.ase. Raises AsepriteError if it is not a valid file."""
    if isinstance(src, (str, Path)):
        data = Path(src).read_bytes()
    elif isinstance(src, bytes):
        data = src
    else:
        data = src.read()
    if len(data) < 128:
        raise AsepriteError(tr("file too short to be an .aseprite"))
    r = _R(data)
    r.u32()  # file size
    if r.u16() != MAGIC_FILE:
        raise AsepriteError(tr("not an Aseprite file (signature 0xA5E0 missing)"))
    n_frames, w, h, depth = r.u16(), r.u16(), r.u16(), r.u16()
    flags = r.u32()
    r.u16()          # speed (obsolete)
    r.skip(8)
    transparent = r.u8()
    r.skip(3)
    ncolors = r.u16()
    pw, ph = r.u8(), r.u8()
    gx, gy, gw, gh = r.i16(), r.i16(), r.u16(), r.u16()
    r.skip(84)
    if depth not in (8, 16, 32):
        raise AsepriteError(tr("invalid color depth: {depth}", depth=depth))
    ase = AseFile(w, h, depth, pixel_ratio=(pw or 1, ph or 1))
    if gw and gh:
        ase.grid = (gx, gy, gw, gh)
    prev_chunk = 0
    if depth == 8 and ncolors:
        ase.palette = [(0, 0, 0, 255)] * ncolors
    layer_opacity_valid = bool(flags & 1)
    r.p = 128
    new_palette = False
    for fi in range(n_frames):
        fstart = r.p
        fsize = r.u32()
        if r.u16() != MAGIC_FRAME:
            raise AsepriteError(tr("frame {fi}: 0xF1FA signature missing", fi=fi))
        old_chunks = r.u16()
        duration = r.u16()
        r.skip(2)
        new_chunks = r.u32()
        nchunks = new_chunks or old_chunks
        ase.durations.append(duration or 100)
        ase.frames.append([])
        for _ in range(nchunks):
            cstart = r.p
            csize = r.u32()
            ctype = r.u16()
            cend = cstart + csize
            if ctype == 0x2004:  # layer
                lflags, ltype, level = r.u16(), r.u16(), r.u16()
                r.skip(4)
                blend = r.u16()
                opacity = r.u8()
                r.skip(3)
                name = r.string()
                ts_index = r.u32() if ltype == 2 else None
                ase.layers.append(AseLayer(name, lflags, ltype, level, blend, opacity if layer_opacity_valid else 255, ts_index))
            elif ctype == 0x2005:  # cel
                li, x, y, op, ctp, z = r.u16(), r.i16(), r.i16(), r.u8(), r.u16(), r.i16()
                r.skip(5)
                if ctp == 1:
                    ase.frames[fi].append(AseCel(li, x, y, op, z, None, link=r.u16()))
                elif ctp in (0, 2):
                    cw, ch = r.u16(), r.u16()
                    body = r.bytes(cend - r.p)
                    raw = zlib.decompress(body) if ctp == 2 else body
                    bpp = {32: 4, 16: 2, 8: 1}[depth]
                    if len(raw) < cw * ch * bpp:
                        raise AsepriteError(tr("frame {fi}: truncated cel", fi=fi))
                    img = _pixels_to_rgba(raw, cw, ch, depth, ase.palette, transparent) if cw and ch else None
                    ase.frames[fi].append(AseCel(li, x, y, op, z, img))
                elif ctp == 3:
                    tw_, th_, bits = r.u16(), r.u16(), r.u16()
                    id_mask = r.u32()
                    r.skip(12 + 10)
                    if bits != 32:
                        ase.skipped.append(tr("tilemap with {bits} bits per tile (frame {fi})", bits=bits, fi=fi))
                    else:
                        raw = zlib.decompress(r.bytes(cend - r.p))
                        ids = [v & id_mask for v in struct.unpack_from(f"<{tw_ * th_}I", raw)]
                        ase.frames[fi].append(AseCel(li, x, y, op, z, None, tilemap=(tw_, th_, ids)))
                else:
                    ase.skipped.append(tr("cel of type {ctp} (layer {li}, frame {fi})", ctp=ctp, li=li, fi=fi))
            elif ctype == 0x2023:  # tileset
                ts_id, ts_flags, count = r.u32(), r.u32(), r.u32()
                tw_, th_ = r.u16(), r.u16()
                r.skip(2 + 14)
                ts_name = r.string()
                if ts_flags & 1:
                    r.skip(8)
                if ts_flags & 2:
                    zlen = r.u32()
                    raw = zlib.decompress(r.bytes(zlen))
                    sheet = _pixels_to_rgba(raw, tw_, th_ * count, depth, ase.palette, transparent) if count else None
                    tiles = [sheet.crop((0, i * th_, tw_, (i + 1) * th_)) for i in range(count)] if sheet else []
                    ase.tilesets[ts_id] = (tw_, th_, tiles)
                else:
                    ase.skipped.append(tr("external tileset \"{ts_name}\"", ts_name=ts_name))
            elif ctype == 0x2018:  # tags
                n = r.u16()
                r.skip(8)
                for _t in range(n):
                    a, b, d, rep = r.u16(), r.u16(), r.u8(), r.u16()
                    r.skip(6 + 3 + 1)
                    ase.tags.append(AseTag(r.string(), a, b, DIRECTIONS[d] if d < 4 else "forward", rep))
            elif ctype == 0x2019:  # palette
                total = r.u32()
                first, last = r.u32(), r.u32()
                r.skip(8)
                if len(ase.palette) < total:
                    ase.palette += [(0, 0, 0, 255)] * (total - len(ase.palette))
                for i in range(first, last + 1):
                    eflags = r.u16()
                    rr, gg, bb, aa = r.u8(), r.u8(), r.u8(), r.u8()
                    if eflags & 1:
                        r.string()
                    ase.palette[i] = (rr, gg, bb, aa)
                new_palette = True
            elif ctype in (0x0004, 0x0011) and depth == 8 and not new_palette:
                packets = r.u16()
                pos = 0
                for _p in range(packets):
                    pos += r.u8()
                    n = r.u8() or 256
                    for i in range(n):
                        rr, gg, bb = r.u8(), r.u8(), r.u8()
                        if ctype == 0x0011:
                            rr, gg, bb = (rr * 255) // 63, (gg * 255) // 63, (bb * 255) // 63
                        while len(ase.palette) <= pos + i:
                            ase.palette.append((0, 0, 0, 255))
                        ase.palette[pos + i] = (rr, gg, bb, 255)
                    pos += n
            elif ctype == 0x2022:  # slices
                n = r.u32()
                flags_s = r.u32()
                r.skip(4)
                name = r.string()
                for _k in range(n):
                    fno = r.u32()
                    sx, sy = struct.unpack_from("<ii", r.d, r.p)
                    r.skip(8)
                    sw, sh = r.u32(), r.u32()
                    sl: dict[str, Any] = {"name": name, "frame": fno, "x": sx, "y": sy, "w": sw, "h": sh}
                    if flags_s & 1:
                        cx, cy = struct.unpack_from("<ii", r.d, r.p)
                        r.skip(8)
                        sl["center"] = {"x": cx, "y": cy, "w": r.u32(), "h": r.u32()}
                    if flags_s & 2:
                        px_, py_ = struct.unpack_from("<ii", r.d, r.p)
                        r.skip(8)
                        sl["pivot"] = {"x": px_, "y": py_}
                    ase.slices.append(sl)
            elif ctype == 0x2020 and prev_chunk == 0x2004 and ase.layers:  # Asset Forge data on the layer
                uflags = r.u32()
                if uflags & 1:
                    txt = r.string()
                    if txt.startswith("asset-forge:"):
                        import json as _json
                        try:
                            meta = _json.loads(txt[len("asset-forge:"):])
                            ase.layers[-1].effects = list(meta.get("effects") or [])
                            ase.layers[-1].clip = bool(meta.get("clip"))
                        except ValueError:
                            ase.skipped.append(tr("data of layer \"{name}\" unreadable", name=ase.layers[-1].name))
            elif ctype == 0x2020 and prev_chunk == 0x2022 and ase.slices:  # slice color
                uflags = r.u32()
                if uflags & 1:
                    r.string()
                if uflags & 2:
                    rr, gg, bb = r.u8(), r.u8(), r.u8()
                    ase.slices[-1]["color"] = f"#{rr:02x}{gg:02x}{bb:02x}"
            prev_chunk = ctype
            r.p = cend
        r.p = fstart + fsize
    _render_tilemaps(ase)
    return ase


def _render_tilemaps(ase: AseFile) -> None:
    """Tilemap cels become an image (tileset tiles pasted on the grid, from the cel position)."""
    for fi, cels in enumerate(ase.frames):
        for c in cels:
            if c.tilemap is None:
                continue
            lay = ase.layers[c.layer] if c.layer < len(ase.layers) else None
            ts = ase.tilesets.get(lay.tileset) if lay and lay.tileset is not None else None
            if ts is None:
                ase.skipped.append(tr("tilemap without tileset (frame {fi})", fi=fi))
                continue
            tw, th, tiles = ts
            cols, rows, ids = c.tilemap
            img = Image.new("RGBA", (cols * tw, rows * th))
            for i, t in enumerate(ids):
                if 0 < t < len(tiles):
                    img.paste(tiles[t], ((i % cols) * tw, (i // cols) * th))
            c.image = img


# ---------------------------------------------------------------- writing

def _chunk(ctype: int, body: bytes) -> bytes:
    return struct.pack("<IH", len(body) + 6, ctype) + body


def _string(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("<H", len(b)) + b


def write_aseprite(path: str | Path, frames: list[Image.Image] | list[list[tuple[str, Image.Image]]],
                   durations: list[int] | None = None, tags: list[dict[str, Any]] | None = None,
                   slices: list[dict[str, Any]] | None = None) -> Path:
    """Writes an RGBA .aseprite.

    `frames`: list of images (one layer "Layer 1") or, per frame, list of (layer name, image) — the layers
    are the same in all frames, ordered bottom to top. All images are the same size.
    `tags`: [{"name", "from", "to", "direction": forward|reverse|pingpong|pingpong_reverse, "repeat"}].
    """
    if not frames:
        raise AsepriteError(tr("no frames to write"))
    per_frame: list[list[tuple[str, Image.Image]]] = [
        [("Layer 1", f)] if isinstance(f, Image.Image) else list(f) for f in frames]  # type: ignore[arg-type]
    names = [n for n, _ in per_frame[0]]
    w, h = per_frame[0][0][1].size
    durs = list(durations or [])
    durs += [durs[-1] if durs else 100] * (len(per_frame) - len(durs))

    out = bytearray()
    for fi, layers in enumerate(per_frame):
        if [n for n, _ in layers] != names:
            raise AsepriteError(tr("layers must be the same in all frames"))
        chunks = []
        if fi == 0:
            chunks.append(_chunk(0x2007, struct.pack("<HHI", 1, 0, 0) + b"\0" * 8))   # color profile: sRGB
            for name in names:
                chunks.append(_chunk(0x2004, struct.pack("<HHHHHHB3x", 3, 0, 0, 0, 0, 0, 255) + _string(name)))
            if tags:
                body = struct.pack("<H8x", len(tags))
                for t in tags:
                    d = DIRECTIONS.index(t.get("direction", "forward")) if t.get("direction", "forward") in DIRECTIONS else 0
                    body += struct.pack("<HHBH6x3xB", int(t["from"]), int(t["to"]), d, int(t.get("repeat", 0)), 0) + _string(t["name"])
                chunks.append(_chunk(0x2018, body))
        for li, (_n, img) in enumerate(layers):
            img = img.convert("RGBA")
            if img.size != (w, h):
                raise AsepriteError(tr("all images must be the same size"))
            body = struct.pack("<HhhBHh5x", li, 0, 0, 255, 2, 0) + struct.pack("<HH", w, h) + zlib.compress(img.tobytes(), 6)
            chunks.append(_chunk(0x2005, body))
        if fi == 0 and slices:
            for s in slices:
                body = struct.pack("<III", 1, 0, 0) + _string(s["name"]) + struct.pack(
                    "<IiiII", 0, int(s["x"]), int(s["y"]), int(s["w"]), int(s["h"]))
                chunks.append(_chunk(0x2022, body))
        payload = b"".join(chunks)
        n = len(chunks)
        out += struct.pack("<IHHHxxI", 16 + len(payload), MAGIC_FRAME, min(n, 0xFFFF), int(durs[fi]), n) + payload
    header = struct.pack("<IHHHHHIH8xBxxxHBBhhHH84x", 128 + len(out), MAGIC_FILE, len(per_frame), w, h, 32, 1,
                         int(durs[0]), 0, 0, 1, 1, 0, 0, 16, 16)
    assert len(header) == 128, len(header)
    p = Path(path)
    p.write_bytes(header + bytes(out))
    return p
