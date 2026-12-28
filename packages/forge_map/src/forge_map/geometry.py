"""Map geometry on the height grid: polyline smoothing, rasterized masks and distance fields (cached per build)."""
from __future__ import annotations

from functools import cached_property

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from . import outline
from .doc import MapDoc, MapPath, Point, Region


def catmull_rom(points: list[Point], closed: bool = False, step: float = 1.5) -> list[Point]:
    """Smooth curve through the points (centripetal-free uniform Catmull-Rom), sampled about every `step` meters."""
    pts = [tuple(map(float, p)) for p in points]
    if len(pts) < 3:
        return pts
    if closed:
        ext = [pts[-1], *pts, pts[0], pts[1]]
    else:
        ext = [pts[0], *pts, pts[-1]]
    out: list[Point] = []
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = (np.array(ext[j]) for j in (i - 1, i, i + 1, i + 2))
        n = max(2, int(np.ceil(np.linalg.norm(p2 - p1) / step)))
        for t in np.linspace(0, 1, n, endpoint=False):
            t2, t3 = t * t, t * t * t
            q = 0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3)
            out.append((float(q[0]), float(q[1])))
    out.append(pts[0] if closed else pts[-1])
    return out


def path_points(path: MapPath) -> list[Point]:
    pts = catmull_rom(path.points, path.closed) if path.smooth else [tuple(p) for p in path.points]
    if path.closed and not path.smooth and pts:
        pts = [*pts, pts[0]]
    return pts


def polyline_length(points: list[Point]) -> float:
    a = np.asarray(points, np.float64)
    return float(np.linalg.norm(np.diff(a, axis=0), axis=1).sum()) if len(a) > 1 else 0.0


def point_along(points: list[Point], t: float) -> tuple[Point, float]:
    """Point at fraction t (0..1) of the polyline length, and the heading there (degrees, clockwise from +x)."""
    a = np.asarray(points, np.float64)
    seg = np.linalg.norm(np.diff(a, axis=0), axis=1)
    total = seg.sum()
    target = max(0.0, min(1.0, t)) * total
    acc = 0.0
    for i, s in enumerate(seg):
        if acc + s >= target and s > 0:
            u = (target - acc) / s
            p = a[i] + (a[i + 1] - a[i]) * u
            d = a[i + 1] - a[i]
            return (float(p[0]), float(p[1])), float(np.degrees(np.arctan2(d[1], d[0])))
        acc += s
    d = a[-1] - a[-2] if len(a) > 1 else np.array([1.0, 0.0])
    return (float(a[-1][0]), float(a[-1][1])), float(np.degrees(np.arctan2(d[1], d[0])))


def point_in_polygon(x: float, y: float, poly: list[Point]) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1:
            inside = not inside
    return inside


class Grid:
    """The height grid of a document: shape, meters per cell and cached masks/distances (in meters)."""

    def __init__(self, doc: MapDoc, shape: tuple[int, int] | None = None):
        self.doc = doc
        self.rows, self.cols = shape or doc.grid_shape()
        w, h = doc.size
        self.dx = w / (self.cols - 1)
        self.dy = h / (self.rows - 1)
        self._cache: dict[tuple, np.ndarray] = {}
        # filled by terrain.evaluate: tunnel id -> volumes.TunnelProfile, and the cells ((rows-1)×(cols-1)) left out of
        # the terrain at their mouths
        self.tunnels: dict = {}
        self.holes: np.ndarray | None = None
        self.water = None                    # water.Water: rivers and lakes

    @property
    def shape(self) -> tuple[int, int]:
        return self.rows, self.cols

    @property
    def cell(self) -> float:
        return (self.dx + self.dy) / 2

    @cached_property
    def coords(self) -> tuple[np.ndarray, np.ndarray]:
        """(X, Y) in meters for every sample."""
        xs = np.arange(self.cols, dtype=np.float32) * self.dx
        ys = np.arange(self.rows, dtype=np.float32) * self.dy
        return np.meshgrid(xs, ys)

    @cached_property
    def edge(self) -> np.ndarray:
        """Meters from every sample to the outline of the map, positive inside (the rectangle, when it has none)."""
        return outline.distance(self.doc, self.rows, self.cols)

    @cached_property
    def outside(self) -> np.ndarray | None:
        """Samples outside the outline. None when the map is the whole rectangle."""
        o = self.doc.outline
        return None if o is None or o.shape == "rectangle" else self.edge < 0

    def to_px(self, pts: list[Point]) -> list[tuple[float, float]]:
        return [(x / self.dx, y / self.dy) for x, y in pts]

    def _canvas(self) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        im = Image.new("L", (self.cols, self.rows), 0)
        return im, ImageDraw.Draw(im)

    def line_mask(self, pts: list[Point], width_m: float = 0.0) -> np.ndarray:
        im, dr = self._canvas()
        px = self.to_px(pts)
        if len(px) == 1:
            px = px * 2
        dr.line(px, fill=255, width=max(1, int(round(width_m / self.cell))))
        return np.asarray(im) > 0

    def polygon_mask(self, poly: list[Point]) -> np.ndarray:
        im, dr = self._canvas()
        if len(poly) >= 3:
            dr.polygon(self.to_px(poly), fill=255)
        return np.asarray(im) > 0

    def distance_to(self, mask: np.ndarray) -> np.ndarray:
        """Meters from every sample to the nearest True cell of mask (inf when the mask is empty)."""
        if not mask.any():
            return np.full(self.shape, np.inf, np.float32)
        return ndimage.distance_transform_edt(~mask, sampling=(self.dy, self.dx)).astype(np.float32)

    def path_distance(self, path: MapPath) -> np.ndarray:
        key = ("path", path.id, tuple(map(tuple, path.points)), path.closed, path.smooth)
        if key not in self._cache:
            self._cache[key] = self.distance_to(self.line_mask(path_points(path)))
        return self._cache[key]

    def stroke_distance(self, pts: list[Point]) -> np.ndarray:
        key = ("stroke", tuple(map(tuple, pts)))
        if key not in self._cache:
            self._cache[key] = self.distance_to(self.line_mask(list(pts)))
        return self._cache[key]

    def band(self, pts: list[Point], half: float, reach: float, square: bool = False,
             ) -> tuple[tuple[slice, slice], np.ndarray, np.ndarray] | None:
        """(box, meters outside a band of half width `half` along the line, fraction 0..1 of its length). The arrays
        cover only `box`, the samples around the line: beyond `reach` meters from the band they may be inf. None when
        the line has no length or lies off the grid. Exact, unlike `path_distance`,
        which measures from whole samples. `square` ends stop at the line's ends instead of rounding past them."""
        a = np.asarray(pts, np.float64)
        a = a[np.r_[True, np.any(np.diff(a, axis=0) != 0, axis=1)]]
        if len(a) < 2:
            return None
        seg = np.linalg.norm(np.diff(a, axis=0), axis=1)
        start = np.r_[0.0, np.cumsum(seg)]
        pad = half + reach + self.cell

        def window(lo: np.ndarray, hi: np.ndarray) -> tuple[slice, slice]:
            (x0, y0), (x1, y1) = lo - pad, hi + pad
            r0, c0 = max(0, int(y0 / self.dy)), max(0, int(x0 / self.dx))
            return (slice(r0, max(r0, min(self.rows, int(y1 / self.dy) + 2))),
                    slice(c0, max(c0, min(self.cols, int(x1 / self.dx) + 2))))

        whole = window(a.min(0), a.max(0))
        size = tuple(w.stop - w.start for w in whole)
        if 0 in size:
            return None
        out, near = np.full(size, np.inf, np.float32), np.full(size, np.inf, np.float32)
        frac = np.zeros(size, np.float32)
        for i, ln in enumerate(seg):
            w = window(np.minimum(a[i], a[i + 1]), np.maximum(a[i], a[i + 1]))
            X, Y = self.coords[0][w] - a[i][0], self.coords[1][w] - a[i][1]
            if not X.size:
                continue
            box = tuple(slice(q.start - o.start, q.stop - o.start) for q, o in zip(w, whole))
            ux, uy = (a[i + 1] - a[i]) / ln
            along, across = X * ux + Y * uy, np.abs(Y * ux - X * uy)
            beyond = np.maximum(-along, 0) + np.maximum(along - ln, 0)
            to_line = np.hypot(beyond, across)
            d = np.maximum(to_line - half, 0)
            if square:  # joints between segments stay round
                end = ((along < 0) & (i == 0)) | ((along > ln) & (i == len(seg) - 1))
                d = np.where(end, np.hypot(beyond, np.maximum(across - half, 0)), d)
            out[box] = np.minimum(out[box], d)
            closer = to_line < near[box]
            frac[box] = np.where(closer, (start[i] + np.clip(along, 0, ln)) / start[-1], frac[box])
            near[box] = np.where(closer, to_line, near[box])
        return whole, out, frac

    def region_soft(self, region: Region, feather: float | None = None) -> np.ndarray:
        """Region mask in [0,1] with a soft edge of `feather` meters (half outside, half inside)."""
        f = region.feather if feather is None else feather
        key = ("region", region.id, tuple(map(tuple, region.polygon)), f)
        if key not in self._cache:
            m = self.polygon_mask(region.polygon).astype(np.float32)
            if f > 0:
                m = ndimage.gaussian_filter(m, sigma=max(0.5, f / self.cell / 2.5))
            self._cache[key] = np.clip(m, 0, 1)
        return self._cache[key]

    def region_hard(self, region: Region) -> np.ndarray:
        key = ("region_hard", region.id, tuple(map(tuple, region.polygon)))
        if key not in self._cache:
            self._cache[key] = self.polygon_mask(region.polygon)
        return self._cache[key]

    def sample(self, arr: np.ndarray, x: float, y: float) -> float:
        """Bilinear sample of a grid array at (x, y) meters."""
        fx = min(max(x / self.dx, 0), self.cols - 1.0001)
        fy = min(max(y / self.dy, 0), self.rows - 1.0001)
        x0, y0 = int(fx), int(fy)
        tx, ty = fx - x0, fy - y0
        a = arr[y0, x0] * (1 - tx) + arr[y0, x0 + 1] * tx
        b = arr[y0 + 1, x0] * (1 - tx) + arr[y0 + 1, x0 + 1] * tx
        return float(a * (1 - ty) + b * ty)


def smoothstep(e0: float, e1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - e0) / ((e1 - e0) or 1e-9), 0, 1)
    return t * t * (3 - 2 * t)


def _axis_weights(n_in: int, n_out: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    pos = np.linspace(0, n_in - 1, n_out)
    i0 = np.floor(pos).astype(np.int64)
    i1 = np.minimum(i0 + 1, n_in - 1)
    return i0, i1, (pos - i0).astype(np.float32)


def resample(arr: np.ndarray, rows: int, cols: int) -> np.ndarray:
    """Bilinear resample of a 2D array to (rows, cols), corners aligned (separable, fast for large outputs)."""
    a = np.asarray(arr, np.float32)
    if a.shape == (rows, cols):
        return a.copy()
    y0, y1, wy = _axis_weights(a.shape[0], rows)
    t = a[y0] * (1 - wy)[:, None] + a[y1] * wy[:, None]
    x0, x1, wx = _axis_weights(a.shape[1], cols)
    return (t[:, x0] * (1 - wx)[None, :] + t[:, x1] * wx[None, :]).astype(np.float32)


def tightest_bend(points, span: float = 6.0) -> float:
    """Radius in meters of the tightest bend of a closed line, measured over twice `span`."""
    pts = np.asarray(points, np.float64)
    if float(np.hypot(*(pts[0] - pts[-1]))) > 0.01:
        pts = np.r_[pts, pts[:1]]
    run = np.r_[0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T))]
    q = np.stack([np.interp(np.arange(0, run[-1], span / 3), run, pts[:, i]) for i in (0, 1)], 1)
    a, c = np.roll(q, 3, 0), np.roll(q, -3, 0)
    twice = np.abs((q[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (q[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))
    sides = np.hypot(*(q - a).T) * np.hypot(*(c - q).T) * np.hypot(*(c - a).T)
    return float((sides / np.maximum(2 * twice, 1e-6)).min())
