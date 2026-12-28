"""Outlines read from drawings: the silhouette of a picture, the shapes of an SVG, or the rings of a GeoJSON.

Every reader returns a `Traced`: an `Outline` of kind "custom" whose rings fill 0..1 on both axes, and `ratio`, the width of
the drawing divided by its height, to pick a map size that does not stretch it.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
from PIL import Image
from scipy import ndimage

from forge_core.i18n import tr

from .outline import MAX_RINGS, Outline, Ring, border, cut, grid_faces, raster, ring_area, simplify

Mode = Literal["auto", "alpha", "background", "dark", "light"]
MAX_SIDE = 1024                    # pixels a picture is traced at
MAX_POINTS = 12_000                # of a whole outline
MAX_SVG = 8_000_000                # characters


@dataclass
class Traced:
    outline: Outline
    ratio: float                   # width / height
    mode: str = ""                 # how the picture was read
    points: int = 0
    pieces: int = 0
    holes: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"outline": self.outline.model_dump(mode="json"), "ratio": round(self.ratio, 4), "mode": self.mode,
                "points": self.points, "pieces": self.pieces, "holes": self.holes}


def contours(field: np.ndarray, level: float = 0.0) -> list[np.ndarray]:
    """Closed lines (x, y in samples) around what is above `level`, in between the samples. What touches the border of
    the array is closed along it."""
    from .body import _chains

    f = np.pad(np.asarray(field, np.float64) - level, 1, constant_values=-1e-3)
    rows, cols = f.shape
    f[f == 0] = 1e-9
    k = cut(grid_faces(rows, cols), f)
    if not len(k.faces):
        return []
    yy, xx = np.divmod(np.arange(rows * cols), cols)
    v = k.extend(np.stack([xx, yy], 1).astype(np.float64)) - 1
    return [v[line[:-1]] for line in _chains(border(k.faces)) if len(line) > 3]


def _finish(rings: list[np.ndarray], detail: float, smooth: bool, min_piece: float, source: str, mode: str = "") -> Traced:
    """`detail`: how far (share of the longest side) a line may be from the drawing. `min_piece`: smallest piece or hole
    that stays, as a share of the largest."""
    rings = [r for r in rings if len(r) >= 3 and np.isfinite(r).all()]
    if not rings:
        raise ValueError(tr("no closed shape found in the drawing"))
    areas = np.array([ring_area(r) for r in rings])
    keep = areas >= max(areas.max() * min_piece, 1e-12)
    if areas.max() <= 0:
        raise ValueError(tr("no closed shape found in the drawing"))
    rings = [r for r, a in sorted(((r, a) for r, a, k in zip(rings, areas, keep) if k), key=lambda t: -t[1])][:MAX_RINGS]
    every = np.concatenate(rings)
    lo, size = every.min(0), np.maximum(np.ptp(every, axis=0), 1e-9)
    longest = float(size.max())
    tol = max(detail, 0.0) * longest
    while True:
        out = [simplify(r, tol) for r in rings]
        if sum(map(len, out)) <= MAX_POINTS:
            break
        tol = max(tol * 1.5, longest * 1e-4)
    # simplified lines may no longer reach the sides of the drawing
    every = np.concatenate(out)
    lo, size = every.min(0), np.maximum(np.ptp(every, axis=0), 1e-9)
    deep = _nesting(out)
    o = Outline(shape="custom", source=source[:300],
                rings=[Ring(points=[(round(float(x), 5), round(float(y), 5)) for x, y in (r - lo) / size], smooth=smooth) for r in out])
    return Traced(o, float(size[0] / size[1]), mode, sum(map(len, out)), int(sum(d % 2 == 0 for d in deep)), int(sum(d % 2 for d in deep)))


def _nesting(rings: list[np.ndarray]) -> list[int]:
    """How many other rings each one lies in."""
    from .volumes import inside

    boxes = [(r.min(0), r.max(0)) for r in rings]
    out = []
    for i, r in enumerate(rings):
        p = r[0]
        out.append(sum(bool(inside(q, p[:1], p[1:])[0]) for j, q in enumerate(rings)
                       if j != i and (boxes[j][0] <= p).all() and (p <= boxes[j][1]).all()))
    return out


# ---------------------------------------------------------------- pictures

def silhouette(img: Image.Image, mode: Mode = "auto", tolerance: float = 0.5) -> tuple[np.ndarray, float, str]:
    """(field, level, mode): the drawing is where the field is above the level."""
    im = img.convert("RGBA")
    if max(im.size) > MAX_SIDE:
        im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    a = np.asarray(im, np.float32) / 255
    alpha = a[..., 3]
    edge = np.concatenate([alpha[0], alpha[-1], alpha[:, 0], alpha[:, -1]])
    if mode == "auto":
        mode = "alpha" if (alpha < 0.5).mean() > 0.01 and (edge < 0.5).mean() > 0.2 else "background"
    t = float(np.clip(tolerance, 0.01, 0.99))
    if mode == "alpha":
        return alpha, t, mode
    rgb = a[..., :3] * alpha[..., None] + (1 - alpha[..., None])
    if mode == "background":                    # what is not the color of the border of the picture
        b = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
        d = np.sqrt(((rgb - np.median(b, axis=0)) ** 2).sum(-1))
        # a half of the slider sits between the background and the drawing, whatever their colors
        return d / max(float(np.percentile(d, 99.5)), 0.05), t, mode
    lum = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
    return (1 - lum if mode == "dark" else lum), t, mode


def from_image(img: Image.Image, mode: Mode = "auto", tolerance: float = 0.5, detail: float = 0.002, smooth: bool = False,
               holes: bool = False, min_piece: float = 0.001, source: str = "") -> Traced:
    """The silhouette of a picture. `holes`: keep the openings inside it (otherwise a drawn border counts as filled)."""
    field, level, used = silhouette(img, mode, tolerance)
    field = ndimage.gaussian_filter(np.pad(field, 2, mode="constant"), 0.6)
    on = field > level
    if not on.any():
        raise ValueError(tr("nothing in the picture stands out: change the tolerance or the way it is read"))
    if not holes:
        field = np.where(ndimage.binary_fill_holes(on) & ~on, level + 1, field)
    return _finish(contours(field, level), detail, smooth, min_piece, source, used)


# ---------------------------------------------------------------- SVG

_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_CMD = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])([^MmLlHhVvCcSsQqTtAaZz]*)")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
CURVE = 16                         # straight sides per curve


def _arc_numbers(text: str) -> list[float]:
    """Arguments of an arc: its two flags may be written without spaces ("a1 1 0 0110 10")."""
    out: list[float] = []
    i = 0
    while i < len(text):
        if text[i] in " ,\t\r\n":
            i += 1
        elif len(out) % 7 in (3, 4) and text[i] in "01":
            out.append(float(text[i]))
            i += 1
        else:
            m = _NUM.match(text, i)
            if m is None:
                break
            out.append(float(m.group()))
            i = m.end()
    return out


def _arc(p: complex, rx: float, ry: float, turn: float, large: bool, sweep: bool, q: complex) -> list[complex]:
    rx, ry = abs(rx), abs(ry)
    if p == q or rx < 1e-12 or ry < 1e-12:
        return [q]
    spin = np.exp(1j * math.radians(turn))
    m = (p - q) / 2 / spin
    s = max(1.0, math.sqrt((m.real / rx) ** 2 + (m.imag / ry) ** 2))
    rx, ry = rx * s, ry * s
    k = (rx * ry) ** 2 / max((rx * m.imag) ** 2 + (ry * m.real) ** 2, 1e-18) - 1
    k = math.sqrt(max(k, 0)) * (-1 if large == sweep else 1)
    c = complex(k * rx * m.imag / ry, -k * ry * m.real / rx)
    a0 = math.atan2((m.imag - c.imag) / ry, (m.real - c.real) / rx)
    a1 = math.atan2((-m.imag - c.imag) / ry, (-m.real - c.real) / rx)
    if sweep and a1 < a0:
        a1 += 2 * math.pi
    if not sweep and a1 > a0:
        a1 -= 2 * math.pi
    t = np.linspace(a0, a1, max(4, int(abs(a1 - a0) / (2 * math.pi) * 64)) + 1)[1:]
    out = (rx * np.cos(t) + 1j * ry * np.sin(t) + c) * spin + (p + q) / 2
    return [*out[:-1], q]


def path_rings(text: str) -> list[np.ndarray]:
    """The lines of the `d` of an SVG path."""
    rings: list[list[complex]] = []
    line: list[complex] = []
    at = start = 0j
    last, ctrl = "", 0j

    def close() -> None:
        if len(line) >= 3:
            rings.append(list(line))
        line.clear()

    for letter, rest in _CMD.findall(text):
        up, rel = letter.upper(), letter.islower()
        n = _ARGS[up]
        nums = _arc_numbers(rest) if up == "A" else [float(v) for v in _NUM.findall(rest)]
        if up == "Z":
            close()
            at, last = start, "Z"
            continue
        for i in range(0, len(nums) - n + 1, n):
            v = nums[i:i + n]
            o = at if rel else 0j
            if not line and up != "M":
                line.append(at)
            if up == "M":
                if i == 0:
                    close()
                    at = start = complex(*v) + o
                else:                              # more pairs after a move are lines
                    at = complex(*v) + o
                line.append(at)
            elif up in "LHV":
                x = v[0] + o.real if up != "V" else at.real
                y = (v[-1] + o.imag) if up != "H" else at.imag
                at = complex(x, y)
                line.append(at)
            elif up == "A":
                q = complex(v[5], v[6]) + o
                line += _arc(at, v[0], v[1], v[2], v[3] != 0, v[4] != 0, q)
                at = q
            else:
                p = [complex(a, b) + o for a, b in zip(v[::2], v[1::2])]
                cubic = up in "CS"
                if up in "ST":                     # mirrors the handle of the curve before
                    same = last in (("C", "S") if cubic else ("Q", "T"))
                    p.insert(0, 2 * at - ctrl if same else at)
                t = np.linspace(0, 1, CURVE + 1)[1:]
                if cubic:
                    pts = (1 - t) ** 3 * at + 3 * (1 - t) ** 2 * t * p[0] + 3 * (1 - t) * t ** 2 * p[1] + t ** 3 * p[2]
                else:
                    pts = (1 - t) ** 2 * at + 2 * (1 - t) * t * p[0] + t ** 2 * p[1]
                line += list(pts)
                ctrl, at = p[-2], p[-1]
            last = up
    close()
    return [np.array([(z.real, z.imag) for z in r], np.float64) for r in rings]


def _matrix(text: str | None) -> np.ndarray:
    m = np.eye(3)
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", text or ""):
        v = [float(x) for x in _NUM.findall(args)]
        k = np.eye(3)
        if name == "matrix" and len(v) == 6:
            k[:2] = [[v[0], v[2], v[4]], [v[1], v[3], v[5]]]
        elif name == "translate" and v:
            k[:2, 2] = v[0], v[1] if len(v) > 1 else 0
        elif name == "scale" and v:
            k[0, 0], k[1, 1] = v[0], v[1] if len(v) > 1 else v[0]
        elif name == "rotate" and v:
            a = math.radians(v[0])
            k[:2, :2] = [[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]
            if len(v) >= 3:
                c = np.array(v[1:3])
                k[:2, 2] = c - k[:2, :2] @ c
        elif name in ("skewX", "skewY") and v:
            k[(0, 1) if name == "skewX" else (1, 0)] = math.tan(math.radians(v[0]))
        m = m @ k
    return m


HIDDEN = {"defs", "clipPath", "mask", "marker", "pattern", "symbol", "metadata", "style", "title", "desc", "text"}


def svg_shapes(text: str) -> list[list[np.ndarray]]:
    """The closed lines of every visible element of an SVG, in its own units."""
    import xml.etree.ElementTree as ET

    if len(text) > MAX_SVG:
        raise ValueError(tr("the SVG is too big"))
    if "<!ENTITY" in text:
        raise ValueError(tr("the SVG uses entities, which are not read"))
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise ValueError(tr("this is not a valid SVG: {error}", error=str(e))) from None
    out: list[list[np.ndarray]] = []

    def num(el, key: str, default: float = 0.0) -> float:
        m = _NUM.search(el.get(key) or "")
        return float(m.group()) if m else default

    todo = [(root, np.eye(3))]
    while todo:
        el, m = todo.pop()
        tag = el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""
        style = (el.get("style") or "").replace(" ", "")
        if tag in HIDDEN or el.get("display") == "none" or "display:none" in style or not tag:
            continue
        m = m @ _matrix(el.get("transform"))
        rings: list[np.ndarray] = []
        if tag == "path":
            rings = path_rings(el.get("d") or "")
        elif tag in ("polygon", "polyline"):
            v = [float(x) for x in _NUM.findall(el.get("points") or "")]
            rings = [np.array(v[:len(v) // 2 * 2], np.float64).reshape(-1, 2)]
        elif tag == "rect":
            x, y, w, h = (num(el, k) for k in ("x", "y", "width", "height"))
            rings = [np.array([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], np.float64)] if w > 0 and h > 0 else []
        elif tag in ("circle", "ellipse"):
            rx, ry = (num(el, "r"),) * 2 if tag == "circle" else (num(el, "rx"), num(el, "ry"))
            t = np.linspace(0, 2 * np.pi, 96, endpoint=False)
            rings = [np.stack([num(el, "cx") + rx * np.cos(t), num(el, "cy") + ry * np.sin(t)], 1)] if rx > 0 and ry > 0 else []
        rings = [r @ m[:2, :2].T + m[:2, 2] for r in rings if len(r) >= 3]
        if rings:
            out.append(rings)
        todo += [(c, m) for c in reversed(el)]
    return out


def from_shapes(shapes: list[list[np.ndarray]], detail: float = 0.001, smooth: bool = False, holes: bool = True,
                min_piece: float = 0.0005, source: str = "") -> Traced:
    """The union of shapes, each one a list of closed lines (even-odd). One shape keeps its exact lines; several (the
    states of a country) are joined, which rounds them to 1/2000 of the drawing."""
    shapes = [s for s in shapes if s]
    if not shapes:
        raise ValueError(tr("no closed shape found in the drawing"))
    every = np.concatenate([r for s in shapes for r in s])
    lo, span = every.min(0), np.maximum(np.ptp(every, axis=0), 1e-9)
    if len(shapes) == 1:
        rings = shapes[0]
        if not holes:
            deep = _nesting(rings)
            rings = [r for r, d in zip(rings, deep) if d == 0]
        return _finish(rings, detail, smooth, min_piece, source)
    # a background as big as the whole drawing is not part of it
    full = [len(s) == 1 and len(s[0]) <= 5 and (np.ptp(s[0], axis=0) >= span * 0.999).all()
            and ring_area(s[0]) > span.prod() * 0.99 for s in shapes]
    if any(full) and not all(full):
        return from_shapes([s for s, f in zip(shapes, full) if not f], detail, smooth, holes, min_piece, source)
    step = float(span.max()) / 2000
    cols, rows = (int(v / step) + 5 for v in span)
    mask = np.zeros((rows, cols), bool)
    for s in shapes:
        mask |= raster([r - lo + 2 * step for r in s], rows, cols, step, step)
    mask = ndimage.binary_closing(mask, iterations=2)      # hairlines between neighbours
    if not holes:
        mask = ndimage.binary_fill_holes(mask)
    lines = contours(ndimage.gaussian_filter(mask.astype(np.float32), 0.7), 0.5)
    return _finish([(r - 2) * step + lo for r in lines], max(detail, 0.0004), smooth, min_piece, source)


def from_svg(text: str, detail: float = 0.001, smooth: bool = False, holes: bool = True, min_piece: float = 0.0005,
             source: str = "") -> Traced:
    return from_shapes(svg_shapes(text), detail, smooth, holes, min_piece, source)


def from_file(path: Path, mode: Mode = "auto", tolerance: float = 0.5, detail: float = 0.002, smooth: bool = False,
              holes: bool = False, min_piece: float = 0.001, source: str = "") -> Traced:
    """An SVG or a picture, by its content."""
    return from_bytes(Path(path).read_bytes(), mode, tolerance, detail, smooth, holes, min_piece, source or Path(path).name)


def from_bytes(data: bytes, mode: Mode = "auto", tolerance: float = 0.5, detail: float = 0.002, smooth: bool = False,
               holes: bool = False, min_piece: float = 0.001, source: str = "") -> Traced:
    import io

    head = data[:2000].lstrip(b"\xef\xbb\xbf \t\r\n")
    if head.startswith(b"<"):
        return from_svg(data.decode("utf-8", "replace"), detail, smooth, holes, min_piece, source)
    try:
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > 80_000_000:
            raise ValueError(tr("the picture is too big"))
        img.load()
    except (OSError, Image.DecompressionBombError):
        raise ValueError(tr("this file is not a picture or an SVG")) from None
    return from_image(img, mode, tolerance, detail, smooth, holes, min_piece, source)


# ---------------------------------------------------------------- GeoJSON

def from_geometry(geometry: dict[str, Any], detail: float = 0.001, min_piece: float = 0.0005, source: str = "") -> Traced:
    """A GeoJSON Polygon or MultiPolygon in degrees, flattened so that it keeps its proportions at its latitude."""
    kind_, c = geometry.get("type"), geometry.get("coordinates") or []
    polygons = [c] if kind_ == "Polygon" else c if kind_ == "MultiPolygon" else []
    rings = [np.asarray(r, np.float64)[:-1, :2] for p in polygons for r in p if len(r) >= 4]
    if not rings:
        raise ValueError(tr("no closed shape found in the drawing"))
    # pieces on both sides of the 180° meridian belong together
    big = max(rings, key=ring_area)
    if big[:, 0].mean() > 90:
        rings = [r + [360, 0] if r[:, 0].mean() < -90 else r for r in rings]
    elif big[:, 0].mean() < -90:
        rings = [r - [360, 0] if r[:, 0].mean() > 90 else r for r in rings]
    lat = np.concatenate(rings)[:, 1]
    k = math.cos(math.radians(float(lat.min() + lat.max()) / 2))
    return _finish([r * [k, -1] for r in rings], detail, False, min_piece, source)
