"""Automatic validators (aceite-assetforge.md §2-§3): pass/fail, without looking at the image.

`validate(img, spec, palette)` runs all the checks that apply to the spec and returns a `Report`.
Checks marked `elim` reject the asset (it does not go on to the visual rubric).
Coordinates in the details below follow Unity's `.meta`: (x, y) in px from the BOTTOM-left corner.

Checks: canvas, alpha, palette, outline, islands, safe_area, anchor, tileable, opaque, max_colors,
coverage, name, material_color, thickness, color_rules, shape (11 px block shape: alpha = canonical
mask), lr_pair. For sets of images:
check_pose_set (enemies, by pose class), check_nine_slice (UI), check_cumulative (crack stages,
dark core only), check_same_canvas; tiles (acceptance §B): check_autotile (16 masks,
joins and test map; `autotile_report` returns a Report), check_wall_contrast (wall x solid) and
check_ore_on_base (ore over stone), check_shape_seams (shape x full block at the contact edges);
backgrounds: check_tileable_x (wide layer repeats in x) and
check_parallax_stack (layers far -> near x solid tiles).

Coordinate exception: the §7 checks (material_color, thickness, color_rules) return in `data`
`*_px` lists with [x, y] in IMAGE coordinates (top-left corner = [0, 0]), ready to highlight the pixels
in the preview (`data["coords"] == "top-left"`).
"""
from __future__ import annotations

import re
from typing import Any, Literal, Sequence

import numpy as np
from PIL import Image
from pydantic import BaseModel, Field

from forge_core.i18n import tr
from .palette import darken, hex_to_rgb, js_round, rgb_to_hex
from .raster import border_pixels, bbox, components, neighbors4, to_rgba
from .spec import AssetSpec, PaletteSet, norm_hex, side_of_file

MAX_LISTED = 12


class Check(BaseModel):
    id: str
    title: str
    ok: bool
    elim: bool = True
    skipped: bool = False
    detail: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


class Report(BaseModel):
    ok: bool
    spec: str
    kind: str | None = None
    file: str | None = None
    side: str | None = None
    canvas: tuple[int, int] | None = None
    checks: list[Check] = Field(default_factory=list)

    @classmethod
    def build(cls, checks: list[Check], **kw: Any) -> "Report":
        ok = all(c.ok for c in checks if c.elim)
        return cls(ok=ok, checks=checks, **kw)

    def get(self, check_id: str) -> Check | None:
        return next((c for c in self.checks if c.id == check_id), None)

    @property
    def failed(self) -> list[Check]:
        return [c for c in self.checks if not c.ok]

    def summary(self) -> dict[str, Any]:
        """Compact summary for asset.json (extra.validation)."""
        return {
            "ok": self.ok,
            "spec": self.spec,
            "file": self.file,
            "side": self.side,
            "failed": [c.id for c in self.checks if not c.ok and c.elim],
            "warnings": [c.id for c in self.checks if not c.ok and not c.elim],
            "checks": {c.id: ("skip" if c.skipped else c.ok) for c in self.checks},
        }

    def to_markdown(self) -> str:
        head = tr("## Validators — `{file}`", file=self.file or 'sprite.png') + (tr(" (side {side})", side=self.side) if self.side else "")
        res = tr("**PASSED the validators** (moves on to the visual rubric)") if self.ok else \
            tr("**REJECTED** — failed an [elim] check: ") + ", ".join(f"`{c.id}`" for c in self.checks if c.elim and not c.ok)
        lines = [head, "", f"Spec: `{self.spec}` ({self.kind or '?'}"
                 + (f", canvas {self.canvas[0]}x{self.canvas[1]}" if self.canvas else "") + ")", "", tr("Result: {res}", res=res), "",
                 tr("| Check | Type | Result | Detail |"), "|---|---|---|---|"]
        for c in self.checks:
            mark = "—" if c.skipped else (tr("pass") if c.ok else tr("**fail**"))
            kind = "[elim]" if c.elim else tr("warning")
            detail = c.detail.replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {c.title} | {kind} | {mark} | {detail} |")
        pal = self.get("palette")
        if pal and not pal.ok and pal.data.get("off_palette"):
            lines += ["", tr("Colors outside the palette (color: pixels):"), ""]
            lines += [f"- `{k}`: {v}" for k, v in pal.data["off_palette"].items()]
        return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- helpers

def _bl(arr_h: int, ys: np.ndarray, xs: np.ndarray, limit: int = MAX_LISTED) -> list[tuple[int, int]]:
    """Image coordinates -> (x, y) from the bottom-left corner (clamped)."""
    return [(int(x), int(arr_h - 1 - y)) for y, x in list(zip(ys, xs))[:limit]]


def _fmt_pts(pts: list[tuple[int, int]], total: int) -> str:
    s = ", ".join(f"({x},{y})" for x, y in pts)
    return s + (f" … (+{total - len(pts)})" if total > len(pts) else "")


def _colors(arr: np.ndarray) -> dict[str, int]:
    op = arr[..., 3] > 0
    if not op.any():
        return {}
    uniq, cnt = np.unique(arr[op, :3], axis=0, return_counts=True)
    return dict(sorted(((rgb_to_hex(c), int(n)) for c, n in zip(uniq, cnt)), key=lambda t: (-t[1], t[0])))


def _color_mask(arr: np.ndarray, color: str) -> np.ndarray:
    r, g, b = hex_to_rgb(color)
    return (arr[..., 3] > 0) & (arr[..., 0] == r) & (arr[..., 1] == g) & (arr[..., 2] == b)


def _skip(cid: str, title: str, why: str, elim: bool = True) -> Check:
    return Check(id=cid, title=title, ok=True, elim=elim, skipped=True, detail=why)


def _tl(mask: np.ndarray, limit: int = 256) -> list[list[int]]:
    """Pixels of a mask as [x, y] in image coordinates (top-left), for highlighting."""
    ys, xs = np.nonzero(mask)
    return [[int(x), int(y)] for y, x in list(zip(ys, xs))[:limit]]


def _fmt_tl(pts: list[list[int]], total: int, limit: int = MAX_LISTED) -> str:
    s = ", ".join(f"[{x},{y}]" for x, y in pts[:limit])
    return s + (f" … (+{total - min(len(pts), limit)})" if total > min(len(pts), limit) else "")


def rgb_to_hsv(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """RGB uint8 (..., 3) -> (H in degrees 0..360, S 0..1, V 0..1), vectorized (same formula as colorsys)."""
    c = rgb[..., :3].astype(np.float64) / 255.0
    r, g, b = c[..., 0], c[..., 1], c[..., 2]
    mx, mn = c.max(axis=-1), c.min(axis=-1)
    d = mx - mn
    s = np.where(mx > 0, d / np.where(mx > 0, mx, 1), 0.0)
    h = np.zeros_like(mx)
    nz = d > 0
    dd = np.where(nz, d, 1)
    rm = nz & (mx == r)
    gm = nz & (mx == g) & ~rm
    bm = nz & ~rm & ~gm
    h[rm] = ((g - b)[rm] / dd[rm]) % 6
    h[gm] = (b - r)[gm] / dd[gm] + 2
    h[bm] = (r - g)[bm] / dd[bm] + 4
    return h * 60.0, s, mx


def _hue_in(h: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Hue within [lo, hi] in degrees; lo > hi wraps around 0 (e.g. 340..10 = crimson)."""
    return (h >= lo) & (h <= hi) if lo <= hi else (h >= lo) | (h <= hi)


# ---------------------------------------------------------------- individual checks

def check_canvas(arr: np.ndarray, spec: AssetSpec) -> Check:
    h, w = arr.shape[:2]
    ok = (w, h) == tuple(spec.canvas)
    return Check(id="canvas", title=tr("Exact canvas"), ok=ok,
                 detail=f"{w}x{h}" + ("" if ok else tr(" (expected {width}x{height})", width=spec.width, height=spec.height)),
                 data={"size": [w, h], "expected": list(spec.canvas)})


def check_alpha(arr: np.ndarray, spec: AssetSpec) -> Check:
    if spec.alpha == "allow":
        return _skip("alpha", tr("Binary alpha"), tr("spec allows semi-transparency"), elim=False)
    a = arr[..., 3]
    if spec.alpha == "translucent":                     # water (acceptance §8)
        lo, hi = spec.alpha_range
        empty = int((a == 0).sum())
        out = (a < lo) | (a > hi)
        levels = sorted({int(v) for v in np.unique(a)})
        n = int(out.sum())
        ys, xs = np.nonzero(out)
        pts = _bl(arr.shape[0], ys, xs)
        ok = empty == 0 and n == 0 and len(levels) <= spec.alpha_levels
        return Check(id="alpha", title=tr("Translucent alpha ({lo}..{hi}, ≤ {alpha_levels} levels)", lo=lo, hi=hi, alpha_levels=spec.alpha_levels), ok=ok,
                     detail=tr("alpha levels {levels}; {empty} empty px; {n} px out of range", levels=levels, empty=empty, n=n)
                     + (f": {_fmt_pts(pts, n)}" if n else ""),
                     data={"levels": levels, "empty": empty, "count": n, "pixels": pts})
    bad = (a != 0) & (a != 255)
    n = int(bad.sum())
    ys, xs = np.nonzero(bad)
    pts = _bl(arr.shape[0], ys, xs)
    return Check(id="alpha", title=tr("Binary alpha"), ok=n == 0,
                 detail=tr("every pixel has alpha 0 or 255") if n == 0 else tr("{n} semi-transparent pixels: {fmt_pts}", n=n, fmt_pts=_fmt_pts(pts, n)),
                 data={"count": n, "pixels": pts})


def allowed_colors(spec: AssetSpec, palette: PaletteSet, side: str | None = None, group: str | None = None) -> set[str]:
    allowed = palette.allowed(group if group is not None else spec.palette_group)
    if side == "L":  # _L parts: the same colors at 78% (the outline stays)
        allowed = allowed | {darken(c, 0.78) for c in allowed if c != spec.outline_color}
    return allowed


def check_palette(arr: np.ndarray, spec: AssetSpec, palette: PaletteSet | None, side: str | None = None,
                  group: str | None = None) -> Check:
    title = tr("Palette")
    if palette is None or palette.fallback:
        return _skip("palette", title, tr("project without a declared palette (pixel.palette): check ignored"))
    g = group if group is not None else spec.palette_group
    try:
        allowed = allowed_colors(spec, palette, side, g)
    except KeyError as e:
        return Check(id="palette", title=title, ok=False, detail=str(e).strip('"'), data={"group": g})
    used = _colors(arr)
    off = {c: n for c, n in used.items() if c not in allowed}
    scope = tr("core") + (tr(" + group `{g}`", g=g) if g else "") + (tr(" (+ _L tones at 78%)") if side == "L" else "")
    if not off:
        detail = tr("{count} colors, all in {scope}", count=len(used), scope=scope)
    else:
        detail = tr("{count} colors outside {scope} ({count2} px): ", count=len(off), scope=scope, count2=sum(off.values())) + \
                 ", ".join(f"{c}×{n}" for c, n in list(off.items())[:MAX_LISTED])
    return Check(id="palette", title=title, ok=not off, detail=detail,
                 data={"group": g, "used": used, "off_palette": off})


def check_outline(arr: np.ndarray, spec: AssetSpec) -> Check:
    title = tr("1 px outline ") + spec.outline_color
    op = arr[..., 3] > 0
    oc = _color_mask(arr, spec.outline_color)
    border = border_pixels(op, edges=spec.outline_edges)
    if spec.outline == "optional":
        return _skip("outline", title, tr("outline optional in this spec"), elim=False)
    if spec.outline == "none":
        nb = int(border.sum())
        ring = int((border & oc).sum())
        ok = nb == 0 or ring <= nb // 2
        return Check(id="outline", title=tr("No outline"), ok=ok,
                     detail=tr("no outline ring") if ok else tr("{ring} of {nb} edge pixels are {outline_color}", ring=ring, nb=nb, outline_color=spec.outline_color),
                     data={"border": nb, "outline_on_border": ring})
    if not op.any():
        return Check(id="outline", title=title, ok=False, detail=tr("empty image"))
    missing = border & ~oc
    body = op & ~oc
    thick = oc & ~neighbors4(body)        # outline that does not touch the body = 2nd layer / loose outline
    n_miss, n_thick = int(missing.sum()), int(thick.sum())
    parts = []
    my, mx = np.nonzero(missing)
    ty, tx = np.nonzero(thick)
    miss_pts, thick_pts = _bl(arr.shape[0], my, mx), _bl(arr.shape[0], ty, tx)
    if n_miss:
        parts.append(tr("{n_miss} holes (silhouette edge without outline): {fmt_pts}", n_miss=n_miss, fmt_pts=_fmt_pts(miss_pts, n_miss)))
    if n_thick:
        parts.append(tr("{n_thick} px of thick/loose outline (does not touch the body): {fmt_pts}", n_thick=n_thick, fmt_pts=_fmt_pts(thick_pts, n_thick)))
    if not body.any():
        parts.append(tr("there are only outline pixels"))
    ok = not parts
    return Check(id="outline", title=title, ok=ok,
                 detail=tr("continuous, 1 px, outside only") if ok else "; ".join(parts),
                 data={"missing": n_miss, "thick": n_thick, "missing_px": miss_pts, "thick_px": thick_pts,
                       "outline_px": int(oc.sum())})


def check_islands(arr: np.ndarray, spec: AssetSpec) -> Check:
    title = tr("No islands (< {min_island} px)", min_island=spec.min_island)
    op = arr[..., 3] > 0
    comps = components(op, spec.island_connectivity)
    sparkle = {c for c in spec.sparkle_colors}
    bad = []
    for comp in comps:
        if len(comp) >= spec.min_island:
            continue
        cols = {rgb_to_hex(arr[y, x, :3]) for y, x in comp}
        if sparkle and cols <= sparkle:
            continue
        bad.append(comp)
    pts = [(int(c[0][1]), int(arr.shape[0] - 1 - c[0][0])) for c in bad]
    return Check(id="islands", title=title, ok=not bad,
                 detail=tr("{count} connected group(s), none isolated", count=len(comps)) if not bad else
                 tr("{count} small island(s) at {fmt_pts}", count=len(bad), fmt_pts=_fmt_pts(pts[:MAX_LISTED], len(pts))),
                 data={"components": len(comps), "islands": pts, "sizes": sorted(len(c) for c in comps)})


def check_safe_area(arr: np.ndarray, spec: AssetSpec) -> Check:
    title = tr("Inside the safe area")
    if spec.safe_area is None:
        return _skip("safe_area", title, tr("spec has no safe area"))
    x0, r0, x1, r1 = spec.safe_box_rows()
    op = arr[..., 3] > 0
    inside = np.zeros_like(op)
    inside[max(r0, 0):max(r1, 0), max(x0, 0):max(x1, 0)] = True
    out = op & ~inside
    n = int(out.sum())
    ys, xs = np.nonzero(out)
    pts = _bl(arr.shape[0], ys, xs)
    sx, sy, sw, sh = spec.safe_area
    return Check(id="safe_area", title=title, ok=n == 0,
                 detail=tr("everything at x {sx}..{sx2}, y {sy}..{sy2}", sx=sx, sx2=sx + sw - 1, sy=sy, sy2=sy + sh - 1) if n == 0 else
                 tr("{n} px outside the area ({sx},{sy},{sw},{sh}): {fmt_pts}", n=n, sx=sx, sy=sy, sw=sw, sh=sh, fmt_pts=_fmt_pts(pts, n)),
                 data={"outside": n, "pixels": pts})


def check_anchor(arr: np.ndarray, spec: AssetSpec) -> Check:
    title = tr("Anchor at the pivot (≤ {anchor_tolerance} px)", anchor_tolerance=spec.anchor_tolerance)
    if not spec.check_anchor:
        return _skip("anchor", title, tr("anchor not required in this spec"))
    op = arr[..., 3] > 0
    if not op.any():
        return Check(id="anchor", title=title, ok=False, detail=tr("empty image"))
    px, py = spec.pivot_xy()
    h = arr.shape[0]
    ys, xs = np.nonzero(op)
    yb = h - 1 - ys                                  # y from the bottom; pixel = [x, x+1] x [yb, yb+1]
    dx = np.maximum(np.maximum(xs - px, 0), px - (xs + 1))
    dy = np.maximum(np.maximum(yb - py, 0), py - (yb + 1))
    d = np.sqrt(dx ** 2 + dy ** 2)
    i = int(np.argmin(d))
    dist = float(d[i])
    ok = dist <= spec.anchor_tolerance
    return Check(id="anchor", title=title, ok=ok,
                 detail=tr("opaque pixel nearest to the pivot ({px:g},{py:g}) at ({xs},{yb}), distance {dist:.2f} px", px=px, py=py, xs=int(xs[i]), yb=int(yb[i]), dist=dist),
                 data={"distance": dist, "nearest": [int(xs[i]), int(yb[i])], "pivot": [px, py]})


def _pair_diffs(rgb: np.ndarray) -> tuple[np.ndarray, float]:
    """Mean difference between adjacent (inner) columns and that of the seam (last -> first)."""
    d = np.linalg.norm(rgb[:, 1:] - rgb[:, :-1], axis=2).mean(axis=0)
    seam = float(np.linalg.norm(rgb[:, -1] - rgb[:, 0], axis=1).mean())
    return d, seam


def seam_stats(arr: np.ndarray, axis: Literal["x", "y"], tolerance: float = 1.5) -> dict[str, float | bool]:
    """Tileability on one axis. x = seam between the last and the first column (lateral repetition).

    Difference = mean RGB distance per row between adjacent columns. The "core" boundaries
    (columns 1..W-2, without those touching the edge) give the reference; limit = max(tolerance × mean,
    largest core boundary) + 1 — the "≈ mean difference between inner columns" of the acceptance, without
    rejecting regular patterns such as brick (whose seam equals the inner joints).
    Fails if the seam (last×0) exceeds the limit or if the 1st/last column differs from its neighbors
    (the visible "grid": a line of a different color at the edge)."""
    rgb = arr[..., :3].astype(np.float64)
    if axis == "y":
        rgb = rgb.transpose(1, 0, 2)
    if rgb.shape[1] < 4:
        return {"seam": 0.0, "interior": 0.0, "limit": 0.0, "edge": 0.0, "edge_line": False, "ok": True}
    inner, seam = _pair_diffs(rgb)
    core = inner[1:-1]
    limit = max(tolerance * float(core.mean()), float(core.max())) + 1.0
    edge = float(max(inner[0], inner[-1]))
    edge_line = edge > limit
    ok = seam <= limit and not edge_line
    return {"seam": round(seam, 3), "interior": round(float(core.mean()), 3), "limit": round(limit, 3),
            "edge": round(edge, 3), "edge_line": bool(edge_line), "ok": bool(ok)}


def check_tileable(arr: np.ndarray, spec: AssetSpec) -> Check:
    title = tr("Seamless tileable")
    if not spec.tileable:
        return _skip("tileable", title, tr("spec not tileable"))
    axes = ["x", "y"] if spec.tile_axes == "both" else [spec.tile_axes]
    stats = {ax: seam_stats(arr, ax, spec.tile_tolerance) for ax in axes}
    ok = all(s["ok"] for s in stats.values())
    names = {"x": tr("last×0 column"), "y": tr("last×0 row")}
    parts = []
    for ax, s in stats.items():
        msg = tr("{names}: seam {seam:.1f} ≤ limit {limit:.1f}", names=names[ax], seam=s['seam'], limit=s['limit']) if s["ok"] else \
            (tr("{names}: seam {seam:.1f} > limit {limit:.1f}", names=names[ax], seam=s['seam'], limit=s['limit']) if s["seam"] > s["limit"]
             else tr("{names}: line of a different color at the edge (diff. {edge:.1f})", names=names[ax], edge=s['edge']))
        parts.append(msg)
    return Check(id="tileable", title=title, ok=ok, detail="; ".join(parts), data=stats)


def check_opaque(arr: np.ndarray, spec: AssetSpec) -> Check:
    title = tr("No transparent pixel")
    if not spec.opaque:
        return _skip("opaque", title, tr("transparency allowed in this spec"))
    transparent = arr[..., 3] == 0
    n = int(transparent.sum())
    ys, xs = np.nonzero(transparent)
    pts = _bl(arr.shape[0], ys, xs)
    return Check(id="opaque", title=title, ok=n == 0,
                 detail=tr("solid tile, no transparency") if n == 0 else tr("{n} transparent px: {fmt_pts}", n=n, fmt_pts=_fmt_pts(pts, n)),
                 data={"transparent": n})


def check_max_colors(arr: np.ndarray, spec: AssetSpec) -> Check:
    title = tr("Max. {max_colors} colors", max_colors=spec.max_colors) if spec.max_colors else tr("Color limit")
    if not spec.max_colors:
        return _skip("max_colors", title, tr("spec has no color limit"))
    used = _colors(arr)
    ok = len(used) <= spec.max_colors
    return Check(id="max_colors", title=title, ok=ok, detail=tr("{count} colors (limit {max_colors})", count=len(used), max_colors=spec.max_colors),
                 data={"count": len(used), "colors": list(used)})


def check_coverage(arr: np.ndarray, spec: AssetSpec) -> Check:
    if not spec.coverage:
        return _skip("coverage", tr("Object coverage"), tr("spec has no coverage range"))
    lo, hi = spec.coverage
    title = tr("Object covers {lo}..{hi} px", lo=lo, hi=hi)
    b = bbox(arr[..., 3] > 0)
    if b is None:
        return Check(id="coverage", title=title, ok=False, detail=tr("empty image"))
    w, h = b[2] - b[0], b[3] - b[1]
    m = max(w, h)
    return Check(id="coverage", title=title, ok=lo <= m <= hi,
                 detail=tr("largest dimension {m} px ({w}x{h})", m=m, w=w, h=h), data={"size": [w, h], "max_dim": m})


def check_name(name: str | None, spec: AssetSpec) -> Check:
    title = tr("File name")
    pat = spec.resolved_name_pattern()
    if not name:
        return _skip("name", title, tr("final name not provided"))
    if not pat:
        return _skip("name", title, tr("spec has no name pattern"))
    base = re.split(r"[\\/]", name)[-1]
    ok = re.match(pat, base) is not None
    return Check(id="name", title=title, ok=ok, detail=f"`{base}`" + ("" if ok else tr(" does not follow `{pat}`", pat=pat)),
                 data={"name": base, "pattern": pat})


# ---------------------------------------------------------------- §7: material, thickness, color rules

# color signatures (H in degrees, S and V in 0..1)
def _sig_copper(h, s, v):      # light metallic copper/orange (handle wood is darker: V < 60%)
    return _hue_in(h, 15, 35) & (s >= 0.45) & (v >= 0.60)


def _sig_soul(h, s, v):        # cyan soul glow
    return _hue_in(h, 170, 200) & (s >= 0.30) & (v >= 0.60)


def _sig_blue(h, s, v):        # saturated blue (not iron: iron is bluish gray)
    return _hue_in(h, 200, 260) & (s >= 0.40)


def _sig_gold(h, s, v):
    return _hue_in(h, 35, 55) & (s >= 0.40) & (v >= 0.60)


def _sig_crimson(h, s, v):
    return _hue_in(h, 340, 10) & (s >= 0.40)


# material -> (material range, forbidden signatures, range description)
MATERIAL_RULES: dict[str, tuple[Any, tuple[Any, ...], str]] = {
    "copper": (lambda h, s, v: _hue_in(h, 15, 35) & (s >= 0.45), (_sig_soul, _sig_blue),
               "hue 15–35° with S ≥ 45%"),
    "iron": (lambda h, s, v: (s <= 0.25) & (_hue_in(h, 200, 260) | (s < 0.10)), (_sig_copper, _sig_soul, _sig_blue),
             "S ≤ 25% and hue 200–260° (or neutral, S < 10%): bluish gray"),
    "soul": (lambda h, s, v: _hue_in(h, 170, 200) & (s >= 0.20) & (v >= 0.50), (_sig_copper,),
             "cyan 170–200° (S ≥ 20%, V ≥ 50%), the lightest tone with V ≥ 70%; gold only as a highlight ≤ 15%"),
    "wood": (lambda h, s, v: _hue_in(h, 20, 40) & (s >= 0.25) & (s <= 0.60), (_sig_soul,),
             "hue 20–40° with S 25–60%"),
    "leather": (lambda h, s, v: _hue_in(h, 20, 40) & (s >= 0.25) & (s <= 0.60), (_sig_soul,),
                "hue 20–40° with S 25–60%"),
}
MATERIAL_MIN_RATIO = 0.60
SOUL_GOLD_MAX = 0.15
# soul: crimson is the color of the offensive soul type (art decision); danger is left for enemies/projectiles
CRIMSON_TAGS = frozenset({"danger", "blood", "castle", "vania", "life", "soul"})
GOLD_TAGS = frozenset({"soul", "reward", "noble", "fire", "light"})
# palette groups whose "golden" color is the material's own (art decision: sand), not gold
GOLD_EXEMPT_GROUPS = frozenset({"tile/sand"})


def _fill_mask(arr: np.ndarray, spec: AssetSpec) -> np.ndarray:
    """Opaque pixels that are not the outline color."""
    return (arr[..., 3] > 0) & ~_color_mask(arr, spec.outline_color)


def check_material_color(arr: np.ndarray, spec: AssetSpec, material: str | None = None) -> Check:
    """Color by material (acceptance §7). Heuristic, without knowing which part is the "base" (stone, wooden handle):

    1. highlight pixels = fill (without the outline) that is NOT dark-neutral (V < 35%, or
       S < 30% with V < 50%: stone and shadows) nor white glow (S < 15% and V ≥ 90%; counts only on
       iron, which is neutral); among them, only the saturated (S ≥ 20%) or light (V ≥ 70%) ones;
    2. passes if ≥ 60% of those pixels fall in the material range AND none of them falls in a
       forbidden signature (copper/soul on iron, saturated blue on iron and copper, soul on copper, copper on soul...);
    3. soul: the lightest tone in the range has V ≥ 70% and gold (35–55°) is at most 15% of the highlights.

    A wooden handle (S ~50%, V < 60%) enters the highlights but falls outside the iron range; on an
    iron pickaxe the head is the majority, so it passes. A material without a rule (stone, gold...) is ignored.
    """
    mat = (material or spec.material or "").strip().lower() or None
    title = tr("Material color ({mat})", mat=mat) if mat else tr("Material color")
    if not mat:
        return _skip("material_color", title, tr("asset has no declared material"))
    if mat not in MATERIAL_RULES:
        return _skip("material_color", title, tr("material {mat!r} has no color rule", mat=mat))
    in_range, forbidden_sigs, desc = MATERIAL_RULES[mat]
    h, s, v = rgb_to_hsv(arr)
    fill = _fill_mask(arr, spec)
    dark = (v < 0.35) | ((s < 0.30) & (v < 0.50))
    white = (s < 0.15) & (v >= 0.90)
    accent = fill & ~dark & ((s >= 0.20) | (v >= 0.70))
    if mat != "iron":
        accent &= ~white
    n_acc = int(accent.sum())
    inside = accent & in_range(h, s, v)
    n_in = int(inside.sum())
    ratio = n_in / n_acc if n_acc else 0.0
    forb = np.zeros_like(accent)
    for sig in forbidden_sigs:
        forb |= accent & sig(h, s, v)
    n_forb = int(forb.sum())
    off = accent & ~inside
    problems = []
    if n_acc == 0:
        problems.append(tr("no highlight pixel (saturated or light) to judge the material"))
    elif ratio < MATERIAL_MIN_RATIO:
        problems.append(tr("only {ratio:.0f}% of the highlights in range ({n_in}/{n_acc}; minimum "
                           "{MATERIAL_MIN_RATIO:.0f}%)", ratio=ratio * 100, n_in=n_in, n_acc=n_acc, MATERIAL_MIN_RATIO=MATERIAL_MIN_RATIO * 100))
    if n_forb:
        problems.append(tr("{n_forb} px in a color forbidden for {mat}: {fmt_tl}", n_forb=n_forb, mat=mat, fmt_tl=_fmt_tl(_tl(forb), n_forb)))
    data: dict[str, Any] = {"coords": "top-left", "material": mat, "rule": desc, "accent": n_acc, "in_range": n_in,
                            "ratio": round(ratio, 3), "forbidden_px": _tl(forb), "off_px": _tl(off),
                            "in_px": _tl(inside)}
    if mat == "soul" and n_acc:
        vmax = float(v[inside].max()) if n_in else 0.0
        gold = accent & _sig_gold(h, s, v)
        g_ratio = int(gold.sum()) / n_acc
        data.update({"max_value": round(vmax, 3), "gold_ratio": round(g_ratio, 3), "gold_px": _tl(gold)})
        if n_in and vmax < 0.70:
            problems.append(tr("soul without glow: lightest tone with V {vmax:.0f}% (< 70%)", vmax=vmax * 100))
        if g_ratio > SOUL_GOLD_MAX:
            problems.append(tr("gold in {g_ratio:.0f}% of the highlights (soul accepts ≤ {SOUL_GOLD_MAX:.0f}%)", g_ratio=g_ratio * 100, SOUL_GOLD_MAX=SOUL_GOLD_MAX * 100))
    ok = not problems
    return Check(id="material_color", title=title, ok=ok,
                 detail=(tr("{ratio:.0f}% of the highlights in the {mat} range ({desc})", ratio=ratio * 100, mat=mat, desc=desc) if ok else "; ".join(problems)),
                 data=data)


def check_thickness(arr: np.ndarray, spec: AssetSpec, min_blocks: int | None = None, max_lonely: float = 0.15,
                    connectivity: Literal[4, 8] = 8) -> Check:
    """Thickness (acceptance §7): the fill (without outline) has ≥ 3 solid 2x2 blocks (overlapping
    positions count; `spec.min_blocks` changes the minimum: 2 for 11 px tiles) and at most 15% of the pixels
    without a neighbor of the same color (declared highlights do not count). "Neighbor" = 8-neighborhood: diagonal
    color bands (blade, 2 px diagonal handle) are continuous; what fails is the "dotting" (pixels of
    loose color). [elim] on icon and weapon."""
    if min_blocks is None:
        min_blocks = spec.min_blocks if spec.min_blocks is not None else 3
    elim = spec.kind in ("icon", "weapon")
    title = tr("Thickness (≥ {min_blocks} 2x2 blocks, ≤ {max_lonely}% loose px)", min_blocks=min_blocks, max_lonely=round(max_lonely * 100))
    fill = _fill_mask(arr, spec)
    n_fill = int(fill.sum())
    if n_fill == 0:
        return Check(id="thickness", title=title, ok=False, elim=elim, detail=tr("no fill (only outline or empty)"),
                     data={"coords": "top-left", "blocks": 0, "block_px": [], "lonely_px": [], "lonely_ratio": 0.0})
    blocks = fill[:-1, :-1] & fill[1:, :-1] & fill[:-1, 1:] & fill[1:, 1:]
    n_blocks = int(blocks.sum())
    rgb = arr[..., :3].astype(np.int32)
    key = (rgb[..., 0] << 16) | (rgb[..., 1] << 8) | rgb[..., 2]
    h, w = fill.shape
    pad_k = np.full((h + 2, w + 2), -1, np.int64)
    pad_k[1:-1, 1:-1] = np.where(fill, key, -1)
    same = np.zeros_like(fill)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if (dy == 0 and dx == 0) or (connectivity == 4 and dy != 0 and dx != 0):
                continue
            same |= pad_k[1 + dy:h + 1 + dy, 1 + dx:w + 1 + dx] == key
    sparkle = np.zeros_like(fill)
    for c in spec.sparkle_colors:
        sparkle |= _color_mask(arr, c)
    counted = fill & ~sparkle
    lonely = counted & ~same
    n_lonely, n_counted = int(lonely.sum()), int(counted.sum())
    ratio = n_lonely / n_counted if n_counted else 0.0
    problems = []
    if n_blocks < min_blocks:
        problems.append(tr("too thin: {n_blocks} solid 2x2 block(s) (minimum {min_blocks})", n_blocks=n_blocks, min_blocks=min_blocks))
    if ratio > max_lonely:
        problems.append(tr("dotted: {n_lonely} of {n_counted} px ({ratio:.0f}%) without a same-color neighbor: ", n_lonely=n_lonely, n_counted=n_counted, ratio=ratio * 100)
                        + _fmt_tl(_tl(lonely), n_lonely))
    ok = not problems
    return Check(id="thickness", title=title, ok=ok, elim=elim,
                 detail=(tr("{n_blocks} 2x2 blocks; {ratio:.0f}% loose px", n_blocks=n_blocks, ratio=ratio * 100) if ok else "; ".join(problems)),
                 data={"coords": "top-left", "blocks": n_blocks, "block_px": _tl(blocks), "lonely": n_lonely,
                       "lonely_ratio": round(ratio, 3), "lonely_px": _tl(lonely)})


def check_color_rules(arr: np.ndarray, spec: AssetSpec, tags: Sequence[str] | None = None,
                      palette_group: str | None = None) -> Check:
    """Color rules by tag (acceptance §7): crimson (hue 340–10°, S ≥ 40%) only with danger/blood/castle/
    vania/life/soul (offensive soul); gold (35–55°, S ≥ 40%, V ≥ 60%) only with soul/reward/noble/fire/light. The outline does not count.
    Groups in GOLD_EXEMPT_GROUPS (tile/sand) release the "gold": there it is the material's own color."""
    tg = {t.strip().lower() for t in [*(spec.tags or []), *(tags or [])] if t and t.strip()}
    groups = {g.strip() for g in (palette_group or spec.palette_group or "").split("+") if g.strip()}
    title = tr("Color rules (crimson/gold by tag)")
    h, s, v = rgb_to_hsv(arr)
    fill = _fill_mask(arr, spec)
    crimson = fill & _sig_crimson(h, s, v)
    gold = fill & _sig_gold(h, s, v)
    crimson_ok = bool(tg & CRIMSON_TAGS)
    gold_ok = bool(tg & GOLD_TAGS) or bool(groups & GOLD_EXEMPT_GROUPS)
    bad_c = crimson if not crimson_ok else np.zeros_like(crimson)
    bad_g = gold if not gold_ok else np.zeros_like(gold)
    problems = []
    if bad_c.any():
        n = int(bad_c.sum())
        problems.append(tr("{n} crimson px without tag {CRIMSON_TAGS}: {fmt_tl}", n=n, CRIMSON_TAGS='/'.join(sorted(CRIMSON_TAGS)), fmt_tl=_fmt_tl(_tl(bad_c), n)))
    if bad_g.any():
        n = int(bad_g.sum())
        problems.append(tr("{n} gold px without tag {GOLD_TAGS}: {fmt_tl}", n=n, GOLD_TAGS='/'.join(sorted(GOLD_TAGS)), fmt_tl=_fmt_tl(_tl(bad_g), n)))
    ok = not problems
    detail = (tr("crimson {sum} px, gold {sum2} px; tags: {tg}", sum=int(crimson.sum()), sum2=int(gold.sum()), tg=', '.join(sorted(tg)) or '—')
              if ok else "; ".join(problems))
    return Check(id="color_rules", title=title, ok=ok, detail=detail,
                 data={"coords": "top-left", "tags": sorted(tg), "crimson": int(crimson.sum()), "gold": int(gold.sum()),
                       "crimson_px": _tl(bad_c), "gold_px": _tl(bad_g)})


def check_lr_pair(left: Image.Image | np.ndarray, right: Image.Image | np.ndarray, factor: float = 0.78,
                  outline_color: str = "#0b0a12", tolerance: int = 2) -> Check:
    """_L = same alpha mask as _R and colors at `factor` (±tolerance per channel), except the outline."""
    title = tr("_L/_R pair (same shape, color at {factor}%)", factor=round(factor * 100))
    L, R = to_rgba(left), to_rgba(right)
    if L.shape != R.shape:
        return Check(id="lr_pair", title=title, ok=False, detail=tr("different canvases: {shape}x{shape2} × {shape3}x{shape4}", shape=L.shape[1], shape2=L.shape[0], shape3=R.shape[1], shape4=R.shape[0]))
    ml, mr = L[..., 3] > 0, R[..., 3] > 0
    mask_diff = int((ml != mr).sum())
    both = ml & mr
    oc = _color_mask(R, outline_color)
    exp = R[..., :3].astype(np.float64)
    exp[~oc] = js_round(exp[~oc] * factor)
    diff = np.abs(L[..., :3].astype(np.float64) - exp).max(axis=2)
    bad = both & (diff > tolerance)
    n_bad = int(bad.sum())
    ys, xs = np.nonzero(bad)
    pts = _bl(L.shape[0], ys, xs)
    parts = []
    if mask_diff:
        parts.append(tr("alpha mask differs by {mask_diff} px", mask_diff=mask_diff))
    if n_bad:
        parts.append(tr("{n_bad} px outside {factor}% ±{tolerance}: {fmt_pts}", n_bad=n_bad, factor=round(factor * 100), tolerance=tolerance, fmt_pts=_fmt_pts(pts, n_bad)))
    return Check(id="lr_pair", title=title, ok=not parts,
                 detail=tr("same mask, colors at 78%, outline intact") if not parts else "; ".join(parts),
                 data={"mask_diff": mask_diff, "color_off": n_bad, "pixels": pts})


# ---------------------------------------------------------------- block shapes

def check_shape(img: Image.Image | np.ndarray, shape: str, size: int | None = None) -> Check:
    """Block shape by alpha mask [elim]: the opaque pixels are EXACTLY the canonical mask of the shape
    (autotile.shape_mask: 1 px staircase on the slopes, 2 px on the peak, half block in the bottom rows).
    Rejects an empty pixel inside the shape (hole) and an opaque pixel outside it (pixel floating in the air)."""
    from .autotile import shape_mask

    a = to_rgba(img)
    h, w = a.shape[:2]
    n = int(size) if size else w
    title = tr("Shape {shape} ({n}x{n2})", shape=shape, n=n, n2=n)
    if (w, h) != (n, n):
        return Check(id="shape", title=title, ok=False, detail=tr("canvas {w}x{h} (expected {n}x{n2})", w=w, h=h, n=n, n2=n),
                     data={"shape": shape, "size": n})
    try:
        want = shape_mask(shape, n)
    except KeyError as e:
        return Check(id="shape", title=title, ok=False, detail=str(e).strip('"'), data={"shape": shape})
    op = a[..., 3] > 0
    holes = want & ~op
    extra = op & ~want
    nh, ne = int(holes.sum()), int(extra.sum())
    parts = []
    if nh:
        parts.append(tr("{nh} empty px inside the shape: {fmt_tl}", nh=nh, fmt_tl=_fmt_tl(_tl(holes), nh)))
    if ne:
        parts.append(tr("{ne} opaque px outside the shape: {fmt_tl}", ne=ne, fmt_tl=_fmt_tl(_tl(extra), ne)))
    return Check(id="shape", title=title, ok=not parts,
                 detail=(tr("alpha = {shape} mask ({sum} solid px)", shape=shape, sum=int(want.sum())) if not parts else "; ".join(parts)),
                 data={"coords": "top-left", "shape": shape, "size": n, "solid": int(want.sum()),
                       "holes": nh, "extra": ne, "holes_px": _tl(holes), "extra_px": _tl(extra)})


# edges of each shape that touch a block: (side of the shape, side of the neighboring block)
SHAPE_CONTACT_EDGES: dict[str, tuple[str, ...]] = {
    "full": ("left", "right", "up", "down"),
    "slope_down": ("left", "down"),
    "slope_up": ("right", "down"),
    "peak": ("down",),
    "half": ("left", "right", "down"),
}


def check_shape_seams(shape_img: Image.Image | np.ndarray, full_img: Image.Image | np.ndarray, shape: str,
                      tolerance: float = 1.5, crust_depth: int = 0) -> Check:
    """Seam of the shape with the full block of the same material [elim] (spec §5: "the seam only counts on the edges
    that touch a block"): on each contact edge (SHAPE_CONTACT_EDGES), the mean difference between the
    row/column of the shape and the opposite one of the neighboring full block (opaque pixels only) stays ≤ the
    tileability limit of the full block itself on that axis (seam_stats). E.g.: slope_down to the right of a
    full = column 10 of the full × column 0 of the slope; slope on top of the full = row 10 of the slope × row 0.
    `crust_depth`: pixels less than N px (vertically) from the top of their column are the crust of the
    exposed edge (grass, corner, parapet), not texture, and are left out of the count (0 = count everything).
    The limit of each edge is max(tileability limit of the block, seam of the full block itself on the same
    pixels + 1): the shape passes if it does not worsen the seam the material already has there."""
    s, f = to_rgba(shape_img), to_rgba(full_img)
    title = tr("Seam of the {shape} shape with the full block", shape=shape)
    if s.shape != f.shape:
        return Check(id="shape_seams", title=title, ok=False,
                     detail=tr("different canvases: {shape}x{shape2} × {shape3}x{shape4}", shape=s.shape[1], shape2=s.shape[0], shape3=f.shape[1], shape4=f.shape[0]))
    edges = SHAPE_CONTACT_EDGES.get(shape)
    if edges is None:
        return Check(id="shape_seams", title=title, ok=False, detail=tr("unknown shape: {shape!r}", shape=shape))
    lim = {ax: float(seam_stats(f, ax, tolerance)["limit"]) for ax in ("x", "y")}
    op = s[..., 3] > 0
    # depth of each pixel from the solid top of its column (0 = the pixel exposed from above)
    depth = np.cumsum(op, axis=0) - 1
    texture = op & (depth >= crust_depth)
    res: dict[str, dict[str, float]] = {}
    bad = []
    for side in edges:
        # (shape pixels on the edge, pixels of the neighboring block on the other side, texture mask of the edge)
        # (edge of the shape, edge of the neighboring block, the same edge on the full block itself, texture mask)
        if side == "left":
            es, ef, eo, ax, tx = s[:, 0], f[:, -1], f[:, 0], "x", texture[:, 0]
        elif side == "right":
            es, ef, eo, ax, tx = s[:, -1], f[:, 0], f[:, -1], "x", texture[:, -1]
        elif side == "down":
            es, ef, eo, ax, tx = s[-1, :], f[0, :], f[-1, :], "y", texture[-1, :]
        else:
            es, ef, eo, ax, tx = s[0, :], f[-1, :], f[0, :], "y", texture[0, :]
        both = (es[:, 3] > 0) & (ef[:, 3] > 0) & tx
        if not both.any():
            bad.append(tr("{side}: empty contact edge", side=side))
            continue

        def _mean(a, b):
            return float(np.linalg.norm(a[both, :3].astype(np.float64) - b[both, :3].astype(np.float64), axis=1).mean())

        d = _mean(es, ef)
        # the seam of the full block itself on the SAME pixels: in a regular pattern (brick mortar) a partial
        # sample of the edge may exceed the limit measured on the whole row; the shape does not worsen the material
        own = _mean(eo, ef)
        allowed = max(lim[ax], own + 1.0)
        res[side] = {"seam": round(d, 3), "limit": round(allowed, 3), "full_seam": round(own, 3), "px": int(both.sum())}
        if d > allowed:
            bad.append(tr("{side}: seam {d:.1f} > limit {allowed:.1f}", side=side, d=d, allowed=allowed))
    detail = ("; ".join(f"{k} {v['seam']:.1f} ≤ {v['limit']:.1f}" for k, v in res.items()) if not bad
              else "; ".join(bad))
    return Check(id="shape_seams", title=title, ok=not bad, detail=detail, data={"edges": res, "shape": shape})


# ---------------------------------------------------------------- full validation

def validate(img: Image.Image | np.ndarray, spec: AssetSpec, palette: PaletteSet | None = None, *,
             name: str | None = None, side: str | None = None, pair: Image.Image | np.ndarray | None = None,
             palette_group: str | None = None, references: Sequence[Image.Image] | None = None,
             material: str | None = None, tags: Sequence[str] | None = None) -> Report:
    """Runs all the checks of the spec.
    name: final file name (name check; the _L/_R side is also deduced from it).
    side: "L" accepts the 78% tones in the palette; with `pair` (the _R part) runs the pair check.
    references: images of the same category; checks that the canvas is the same (warning).
    material: copper, iron, soul, wood, leather (others have no rule); empty = spec.material.
    tags: color tags of the asset (added to spec.tags) for the crimson/gold rule."""
    arr = to_rgba(img)
    side = side or (side_of_file(name) if name else None)
    checks = [check_canvas(arr, spec)]
    geom_ok = checks[0].ok
    checks.append(check_alpha(arr, spec))
    checks.append(check_palette(arr, spec, palette, side, palette_group))
    checks.append(check_outline(arr, spec))
    checks.append(check_islands(arr, spec))
    if geom_ok:
        checks.append(check_safe_area(arr, spec))
        checks.append(check_anchor(arr, spec))
    else:
        checks.append(_skip("safe_area", tr("Inside the safe area"), tr("not evaluated: wrong canvas")))
        checks.append(_skip("anchor", tr("Anchor at the pivot"), tr("not evaluated: wrong canvas")))
    checks.append(check_tileable(arr, spec))
    checks.append(check_opaque(arr, spec))
    checks.append(check_max_colors(arr, spec))
    checks.append(check_coverage(arr, spec))
    checks.append(check_name(name, spec))
    checks.append(check_material_color(arr, spec, material))
    checks.append(check_thickness(arr, spec))
    checks.append(check_color_rules(arr, spec, tags, palette_group))
    if spec.shape is not None:               # block shape (11 px): alpha = canonical mask
        checks.append(check_shape(arr, spec.shape, spec.width) if geom_ok else
                      _skip("shape", tr("Shape {shape}", shape=spec.shape), tr("not evaluated: wrong canvas")))
    if spec.nine_slice is not None:          # 9-slice UI: margins declared in the spec
        checks.append(check_nine_slice(arr, spec.nine_slice))
    if pair is not None:
        checks.append(check_lr_pair(arr, pair, outline_color=spec.outline_color))
    if references:
        c = check_same_canvas([arr, *[to_rgba(r) for r in references]])
        c.elim = False
        c.title = tr("Same canvas as the references")
        checks.append(c)
    return Report.build(checks, spec=spec.name, kind=spec.kind, file=name, side=side,
                        canvas=(arr.shape[1], arr.shape[0]))


# ---------------------------------------------------------------- sets of images

def check_same_canvas(images: Sequence[Image.Image | np.ndarray]) -> Check:
    sizes = [(to_rgba(i).shape[1], to_rgba(i).shape[0]) for i in images]
    ok = len(set(sizes)) <= 1
    return Check(id="same_canvas", title=tr("Same canvas in all"), ok=ok,
                 detail=f"{sizes[0][0]}x{sizes[0][1]}" if ok and sizes else tr("sizes: ") + ", ".join(f"{w}x{h}" for w, h in sizes),
                 data={"sizes": sizes})


def _ground_row(arr: np.ndarray) -> int | None:
    rows = np.nonzero((arr[..., 3] > 0).any(axis=1))[0]
    return int(arr.shape[0] - 1 - rows.max()) if len(rows) else None


def _center_of_mass(arr: np.ndarray) -> tuple[float, float] | None:
    ys, xs = np.nonzero(arr[..., 3] > 0)
    return (float(xs.mean()), float(arr.shape[0] - 1 - ys.mean())) if len(xs) else None


PoseClasses = Sequence[str] | dict[str, Sequence[int]]


def pose_class_groups(n: int, classes: PoseClasses | None = None) -> dict[str, list[int]]:
    """Pose classes -> {label: [indices in order]}. Accepts a list parallel to the images
    (["locomocao", "locomocao", "ataque", "ataque"]) or a dict {label: [indices]}; an index without a class
    in the dict becomes its own class. None = all in the same class."""
    if classes is None:
        return {"*": list(range(n))}
    groups: dict[str, list[int]] = {}
    if isinstance(classes, dict):
        seen: set[int] = set()
        for label, idx in classes.items():
            for i in idx:
                if not 0 <= int(i) < n:
                    raise ValueError(tr("class {label!r}: pose index {i} out of 0..{n}", label=label, i=i, n=n - 1))
                groups.setdefault(str(label), []).append(int(i))
                seen.add(int(i))
        for i in range(n):
            if i not in seen:
                groups[f"#{i}"] = [i]
        return {k: sorted(v) for k, v in groups.items()}
    labels = list(classes)
    if len(labels) != n:
        raise ValueError(tr("classes has {count} labels for {n} poses", count=len(labels), n=n))
    for i, label in enumerate(labels):
        groups.setdefault(str(label), []).append(i)
    return groups


def check_pose_set(images: Sequence[Image.Image | np.ndarray], mode: Literal["ground", "flyer"] = "ground",
                   change_range: tuple[float, float] = (0.08, 0.60), max_palette_diff: int = 1,
                   com_tolerance: float = 2.0, classes: PoseClasses | None = None,
                   cyclic: Sequence[str] = ()) -> list[Check]:
    """Enemy pose coherence (acceptance §C and §7): same canvas and ground line in ALL poses;
    same palette (≤ 1 color difference), center of mass (flyer, ≤ 2 px) and change between
    consecutive poses (8%..60% of the body) only among poses of the SAME class (flight with flight, ground with ground;
    windup/strike and rest are their own classes). `classes`: see `pose_class_groups`.
    `cyclic`: looping classes (walk cycle): the last -> first pair is also compared."""
    arrs = [to_rgba(i) for i in images]
    out = [check_same_canvas(arrs)]
    if not out[0].ok:
        return out
    groups = pose_class_groups(len(arrs), classes)
    multi = {k: v for k, v in groups.items() if len(v) > 1}
    if mode == "ground":
        grounds = [_ground_row(a) for a in arrs]
        ok = len(set(grounds)) <= 1
        out.append(Check(id="ground_line", title=tr("Stable ground line"), ok=ok,
                         detail=tr("lowest foot at y={grounds}", grounds=grounds[0]) if ok else tr("ground lines: {grounds}", grounds=grounds),
                         data={"ground": grounds}))
    else:
        coms = [_center_of_mass(a) for a in arrs]
        spreads: dict[str, float] = {}
        for label, idx in groups.items():
            valid = [coms[i] for i in idx if coms[i]]
            spreads[label] = max((max(abs(a[0] - b[0]), abs(a[1] - b[1])) for a in valid for b in valid), default=0.0)
        spread = max(spreads.values(), default=0.0)
        out.append(Check(id="center_of_mass", title=tr("Center of mass varies ≤ {com_tolerance:g} px (per class)", com_tolerance=com_tolerance),
                         ok=spread <= com_tolerance,
                         detail=tr("maximum variation per class: ") + ", ".join(f"{k} {v:.2f} px" for k, v in spreads.items()),
                         data={"centers": coms, "spread": spread, "spread_per_class": spreads, "classes": groups}))
    pals = [set(_colors(a)) for a in arrs]
    diffs = [0] * len(arrs)
    for idx in groups.values():
        union = set().union(*(pals[i] for i in idx))
        for i in idx:
            diffs[i] = len(union - pals[i])
    out.append(Check(id="pose_palette", title=tr("Same palette in the class (≤ {max_palette_diff} color difference)", max_palette_diff=max_palette_diff),
                     ok=max(diffs, default=0) <= max_palette_diff,
                     detail=tr("missing colors per pose (within the class): {diffs}", diffs=diffs),
                     data={"missing_per_pose": diffs, "union": sorted(set().union(*pals)), "classes": groups}))
    lo, hi = change_range
    ratios, pairs = [], []
    loops = {str(c) for c in cyclic}
    for label, idx in groups.items():
        seq = list(zip(idx, idx[1:]))
        if label in loops and len(idx) > 2:
            seq.append((idx[-1], idx[0]))
        for i, j in seq:
            a, b = arrs[i], arrs[j]
            body = ((a[..., 3] > 0).sum() + (b[..., 3] > 0).sum()) / 2 or 1
            changed = ((a[..., 3] > 0) != (b[..., 3] > 0)) | (((a[..., 3] > 0) & (b[..., 3] > 0)) & (a[..., :3] != b[..., :3]).any(axis=2))
            r = round(float(changed.sum() / body), 3)
            ratios.append(r)
            pairs.append({"class": label, "from": i, "to": j, "ratio": r})
    ok = all(lo <= r <= hi for r in ratios)
    detail = (tr("change per consecutive pair of the same class: ") + ", ".join(
        f"{p['from']}→{p['to']} {p['ratio'] * 100:.0f}%" for p in pairs)) if pairs else tr("no class with 2+ poses")
    out.append(Check(id="pose_change", title=tr("Change between poses {lo}%..{hi}% (per class)", lo=round(lo * 100), hi=round(hi * 100)),
                     ok=ok, detail=detail, data={"ratios": ratios, "pairs": pairs, "classes": groups,
                                                 "classes_compared": sorted(multi), "cyclic": sorted(loops)}))
    return out


def check_body_coherence(images: Sequence[Image.Image | np.ndarray], box: tuple[int, int, int, int],
                         body_colors: Sequence[str] | None = None, wing_colors: Sequence[str] = (),
                         compare: Sequence[int] | None = None, eye_color: str | None = None,
                         boxes: dict[int, tuple[int, int, int, int]] | None = None,
                         max_mask_diff: float = 0.40, max_palette_diff: int = 1, head_tolerance: int = 1,
                         align: int = 1, head_poses: Sequence[int] | None = None,
                         head_offsets: dict[int, tuple[int, int]] | None = None) -> list[Check]:
    """Body-only coherence between poses (acceptance §7, flyers: wings and claws are left out).
    `box` = (x0, y0, x1, y1) inclusive, with y counted from BOTTOM to top like the pivot; `boxes` overrides per pose.
    With `body_colors`, only pixels of those colors count as body (palette, mask and head). `compare` = poses
    compared with each other (e.g. flight + dive); the others (e.g. upside-down rest) just cannot use a
    color outside body ∪ wings. Inside the box: body mask with a difference ≤ `max_mask_diff` between pairs,
    body palette with ≤ `max_palette_diff` colors missing vs the union, and body width on the `eye_color` row
    and the next one ± `head_tolerance` (without `eye_color`: the first 3 occupied rows). The outline enters the palette
    but not the mask/head (it also wraps the wings); the mask is compared at the best shift of up to
    `align` px (the dive shifts the body by 1 px). Head: `head_poses` (default = `compare`) are compared with each other
    with ± `head_tolerance`; `head_offsets` = {pose: (min, max)} relative to the smallest width of `head_poses`
    (e.g. dive {3: (0, 2)})."""
    from .palette import hex_to_rgb
    from .spec import OUTLINE_COLOR

    arrs = [to_rgba(i) for i in images]
    h = arrs[0].shape[0]
    idx = list(compare) if compare is not None else list(range(len(arrs)))
    rest = [i for i in range(len(arrs)) if i not in idx]
    body = {hex_to_rgb(c) for c in body_colors} if body_colors else None
    outline = hex_to_rgb(OUTLINE_COLOR)
    wings = {hex_to_rgb(c) for c in wing_colors}
    eye = hex_to_rgb(eye_color) if eye_color else None

    def crop(i: int) -> np.ndarray:
        x0, y0, x1, y1 = (boxes or {}).get(i, box)
        return arrs[i][h - 1 - y1:h - y0, x0:x1 + 1]

    def body_mask(c: np.ndarray, with_outline: bool = False) -> np.ndarray:
        m = c[..., 3] > 0
        if body is None:
            return m
        rgb = c[..., :3]
        hit = np.zeros(m.shape, bool)
        for col in body:
            if with_outline or col != outline:
                hit |= (rgb == col).all(axis=2)
        return m & hit

    crops = {i: crop(i) for i in range(len(arrs))}
    masks = {i: body_mask(crops[i]) for i in idx}
    worst, pairs = 0.0, []
    for n, i in enumerate(idx):
        for j in idx[n + 1:]:
            mi, mj = masks[i], masks[j]
            if mi.shape != mj.shape:      # own box in a pose: compares in the intersection aligned to the left/bottom
                hh, ww = min(mi.shape[0], mj.shape[0]), min(mi.shape[1], mj.shape[1])
                mi, mj = mi[-hh:, :ww], mj[-hh:, :ww]
            area = (mi.sum() + mj.sum()) / 2 or 1
            best = min(int((mi != np.roll(np.roll(mj, dy, 0), dx, 1)).sum())
                       for dy in range(-align, align + 1) for dx in range(-align, align + 1))
            r = round(float(best / area), 3)
            pairs.append({"from": i, "to": j, "ratio": r})
            worst = max(worst, r)
    out = [Check(id="body_mask", title=tr("Body: mask difference ≤ {max_mask_diff}%", max_mask_diff=round(max_mask_diff * 100)), ok=worst <= max_mask_diff,
                 detail=tr("worst pair {worst:.0f}% (poses {idx}, box {box})", worst=worst * 100, idx=idx, box=list(box)),
                 data={"pairs": pairs, "box": list(box), "compared": idx})]
    pals = {i: {tuple(int(v) for v in p[:3]) for p in crops[i][body_mask(crops[i], True)]} for i in idx}
    union = set().union(*pals.values()) if pals else set()
    missing = {i: len(union - pals[i]) for i in idx}
    allowed = (body or set()) | wings | {outline}
    extra = {i: sorted("#%02x%02x%02x" % c for c in {tuple(int(v) for v in p[:3]) for p in arrs[i][arrs[i][..., 3] > 0]}
                       - allowed) for i in rest} if body is not None else {}
    ok = max(missing.values(), default=0) <= max_palette_diff and not any(extra.values())
    out.append(Check(id="body_palette", title=tr("Body: same palette (≤ {max_palette_diff} color difference)", max_palette_diff=max_palette_diff), ok=ok,
                     detail=tr("body colors per pose: {idx}; missing vs union: {values}", idx=[len(pals[i]) for i in idx], values=list(missing.values()))
                     + (tr("; colors outside the set in the separate poses: {extra}", extra=extra) if any(extra.values()) else ""),
                     data={"colors_per_pose": {i: len(pals[i]) for i in idx}, "missing_per_pose": missing,
                           "extra_colors": extra}))
    hp = list(head_poses) if head_poses is not None else idx
    offsets = head_offsets or {}
    heads = {}
    for i in dict.fromkeys(hp + list(offsets)):
        c = crops[i]
        m = masks[i] if i in masks else body_mask(c)
        rows = [r for r in range(m.shape[0]) if m[r].any()]
        if eye is not None:
            eye_rows = [r for r in range(c.shape[0]) if ((c[r, :, :3] == eye).all(axis=1) & (c[r, :, 3] > 0)).any()]
            sel = [eye_rows[0], eye_rows[0] + 1] if eye_rows else rows[:3]
        else:
            sel = rows[:3]
        heads[i] = max((int(m[r].sum()) for r in sel if r < m.shape[0]), default=0)
    ref = [heads[i] for i in hp]
    spread = max(ref, default=0) - min(ref, default=0)
    base = min(ref, default=0)
    off_bad = {i: heads[i] for i, (lo, hi) in offsets.items() if not base + lo <= heads[i] <= base + hi}
    detail = tr("widths: {heads}; cycle {hp}: variation {spread} px", heads=heads, hp=hp, spread=spread)
    if offsets:
        detail += tr("; separate: ") + ", ".join(tr("{i} at {base}..{base2}", i=i, base=base + lo, base2=base + hi) for i, (lo, hi) in offsets.items())
    out.append(Check(id="body_head", title=tr("Body: head width ± {head_tolerance} px", head_tolerance=head_tolerance), ok=spread <= head_tolerance
                     and not off_bad, detail=detail, data={"head_widths": heads, "out_of_range": off_bad}))
    return out


def check_nine_slice(img: Image.Image | np.ndarray, border: tuple[int, int, int, int],
                     tolerance: float = 1.5) -> Check:
    """9-slice (UI): border = (L, B, R, T) as in Unity. The margins fit in the canvas, and the core and
    the border strips repeat seamlessly (seam ≤ limit, as in tileability)."""
    arr = to_rgba(img)
    h, w = arr.shape[:2]
    L, B, R, T = border
    title = f"9-slice (L,B,R,T = {L},{B},{R},{T})"
    if min(border) < 0 or L + R >= w or B + T >= h:
        return Check(id="nine_slice", title=title, ok=False, detail=tr("margins do not fit in the {w}x{h} canvas", w=w, h=h))
    cx0, cx1, cy0, cy1 = L, w - R, T, h - B        # core in image coordinates (top = T)
    regions = {
        "center": (arr[cy0:cy1, cx0:cx1], ["x", "y"]),
        "top": (arr[:cy0, cx0:cx1], ["x"]),
        "base": (arr[cy1:, cx0:cx1], ["x"]),
        "left": (arr[cy0:cy1, :cx0], ["y"]),
        "right": (arr[cy0:cy1, cx1:], ["y"]),
    }
    bad, data = [], {}
    for nm, (reg, axes) in regions.items():
        if reg.size == 0:
            continue
        for ax in axes:
            s = seam_stats(reg, ax, tolerance)  # type: ignore[arg-type]
            data[f"{nm}_{ax}"] = s
            if not s["ok"]:
                bad.append(f"{nm} ({ax})")
    alpha_bad = int(((arr[..., 3] != 0) & (arr[..., 3] != 255)).sum())
    if alpha_bad:
        bad.append(tr("{alpha_bad} semi-transparent px", alpha_bad=alpha_bad))
    return Check(id="nine_slice", title=title, ok=not bad,
                 detail=tr("margins fit; core and borders repeat seamlessly") if not bad else tr("seam at: ") + ", ".join(bad),
                 data=data)


def _luminance(rgb: np.ndarray) -> np.ndarray:
    c = rgb.astype(np.float64) / 255.0
    return 0.2126 * c[..., 0] + 0.7152 * c[..., 1] + 0.0722 * c[..., 2]


def check_cumulative(stages: Sequence[Image.Image | np.ndarray], core_colors: Sequence[str] | None = None,
                     core_tolerance: float = 0.05) -> Check:
    """Cumulative stages (cracks, acceptance §7): each stage contains all the pixels of the DARK CORE
    of the previous one (they stay opaque and in the core). The light reflection may change or vanish between stages.
    core_colors: core colors; empty = the darkest one(s) of all stages (luminance up to
    `core_tolerance` above the darkest)."""
    arrs = [to_rgba(s) for s in stages]
    title = tr("Cumulative stages (dark core)")
    if len({a.shape for a in arrs}) > 1:
        return Check(id="cumulative", title=title, ok=False, detail=tr("different canvases between stages"))
    if core_colors:
        core = {norm_hex(c) for c in core_colors}
    else:
        used = set().union(*(set(_colors(a)) for a in arrs))
        if not used:
            return Check(id="cumulative", title=title, ok=False, detail=tr("empty stages"))
        lum = {c: float(_luminance(np.array(hex_to_rgb(c)))) for c in used}
        darkest = min(lum.values())
        core = {c for c, v in lum.items() if v <= darkest + core_tolerance}

    def core_mask(a: np.ndarray) -> np.ndarray:
        m = np.zeros(a.shape[:2], bool)
        for c in core:
            m |= _color_mask(a, c)
        return m

    problems, lost_px = [], []
    for i, (a, b) in enumerate(zip(arrs, arrs[1:]), start=1):
        ca, cb = core_mask(a), core_mask(b)
        lost = ca & ~cb
        grew = int(((b[..., 3] > 0) & ~(a[..., 3] > 0)).sum()) + int((cb & ~ca).sum())
        if lost.any():
            problems.append(tr("stage {i} loses {sum} px of the core of stage {i2}: ", i=i + 1, sum=int(lost.sum()), i2=i)
                            + _fmt_tl(_tl(lost), int(lost.sum())))
            lost_px.append({"stage": i + 1, "px": _tl(lost)})
        elif grew == 0:
            problems.append(tr("stage {i} identical to {i2}", i=i + 1, i2=i))
    return Check(id="cumulative", title=title, ok=not problems,
                 detail=(tr("{count} stages, the core of each contains that of the previous one", count=len(arrs)) if not problems
                         else "; ".join(problems)),
                 data={"coords": "top-left", "core_colors": sorted(core), "lost": lost_px})


# ---------------------------------------------------------------- tiles: autotile, wall x solid, ore

def _lonely(arr: np.ndarray) -> np.ndarray:
    """Opaque pixels without any opaque neighbor (8-neighborhood, inside the image) of the SAME color."""
    op = arr[..., 3] > 0
    rgb = arr[..., :3].astype(np.int64)
    key = np.where(op, (rgb[..., 0] << 16) | (rgb[..., 1] << 8) | rgb[..., 2], -1)
    h, w = op.shape
    pad = np.full((h + 2, w + 2), -2, np.int64)
    pad[1:-1, 1:-1] = key
    same = np.zeros_like(op)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy or dx:
                same |= pad[1 + dy:h + 1 + dy, 1 + dx:w + 1 + dx] == key
    return op & ~same


def _edge_depth(tile: np.ndarray, base: np.ndarray, side: str) -> np.ndarray:
    """Edge depth per column (top/bottom) or per row (left/right): how many consecutive pixels, from the side,
    differ from the base tile (crust, rim). A transparent pixel counts as edge."""
    t, b = tile, base
    if side in ("left", "right"):
        t, b = t.transpose(1, 0, 2), b.transpose(1, 0, 2)
    if side in ("down", "right"):
        t, b = t[::-1], b[::-1]
    diff = (t != b).any(axis=2)
    n = diff.shape[0]
    out = np.zeros(diff.shape[1], int)
    for x in range(diff.shape[1]):
        k = 0
        while k < n and diff[k, x]:
            k += 1
        out[x] = k
    return out


def _set_tile_size(tiles: dict[int, np.ndarray]) -> int:
    """Tile size of a set: that of the base (15); without a base, the most common; empty = 16."""
    from .autotile import BASE_MASK, TILE

    if BASE_MASK in tiles:
        return int(tiles[BASE_MASK].shape[1])
    sizes = [int(a.shape[1]) for a in tiles.values() if a.shape[0] == a.shape[1]]
    return max(set(sizes), key=sizes.count) if sizes else TILE


def check_autotile(tiles_by_mask: dict[int, Image.Image | np.ndarray], required: Sequence[int] | None = None,
                   tolerance: float = 1.5, grid: Sequence[str] | None = None, max_orphans: int = 0,
                   tile_size: int | None = None) -> list[Check]:
    """Coherence of an autotile set (acceptance §B), 4-bit cardinal mask (see autotile.py).

    - autotile_set [elim]: all the masks of `required` present (default: the 16; or the minimal list);
    - autotile_canvas [elim]: all of the tile size (`tile_size`; empty = that of base 15: 16x16 in the delivered
      tiles, 11x11 in the new blocks); autotile_alpha [elim]: binary alpha and the base (15) opaque;
    - autotile_seams [elim]: for each pair of masks that can be neighbors (a with its solid side facing
      b, and the SAME exposure on the perpendicular axis; otherwise it is a legitimate terrain step), the seam
      between the last column/row of a and the first of b stays ≤ the tileability limit (seam_stats) of the
      "canonical" tile with that exposure (e.g. top|top measures against the top itself, mask 14); the
      base and each canonical one must also be tileable on the axis;
    - autotile_map [elim]: builds `render_test_map` (12x8 with holes; only when all the masks of the
      grid exist) and checks: no opaque island < 2 px; no "step" (the depth of the crust/rim changes,
      when crossing the join, at most what already changes inside the canonical tile, min. 1 px); no orphan
      pixel created by the join (without a same-color neighbor on the map, but with one when each checked
      neighbor is replaced by the canonical tile of the join and the rest by the base)."""
    from .autotile import BASE_MASK, DEFAULT_TEST_GRID, DOWN, LEFT, RIGHT, UP, masks_of_grid, render_test_map

    tiles = {int(k): to_rgba(v) for k, v in tiles_by_mask.items()}
    TILE = tile_size or _set_tile_size(tiles)
    req = sorted({int(m) for m in (required if required is not None else range(16))})
    out: list[Check] = []
    missing = [m for m in req if m not in tiles]
    out.append(Check(id="autotile_set", title=tr("Mask set ({count})", count=len(req)), ok=not missing,
                     detail=(tr("{count} variants; missing: {missing}", count=len(tiles), missing=missing) if missing else
                             tr("{count} masks present: {req}", count=len(req), req=req)),
                     data={"present": sorted(tiles), "required": req, "missing": missing}))
    bad_size = {m: [a.shape[1], a.shape[0]] for m, a in tiles.items() if a.shape[:2] != (TILE, TILE)}
    out.append(Check(id="autotile_canvas", title=tr("All {TILE}x{TILE2}", TILE=TILE, TILE2=TILE), ok=not bad_size,
                     detail=tr("all {TILE}x{TILE2}", TILE=TILE, TILE2=TILE) if not bad_size else tr("wrong sizes: {bad_size}", bad_size=bad_size),
                     data={"wrong": bad_size, "tile_size": TILE}))
    semi = {m: int(((a[..., 3] != 0) & (a[..., 3] != 255)).sum()) for m, a in tiles.items()}
    semi = {m: n for m, n in semi.items() if n}
    base_tr = int((tiles[BASE_MASK][..., 3] == 0).sum()) if BASE_MASK in tiles else 0
    probs: list[str] = []
    if semi:
        probs.append(tr("semi-transparency at {semi}", semi=semi))
    if base_tr:
        probs.append(tr("base (15) with {base_tr} transparent px", base_tr=base_tr))
    out.append(Check(id="autotile_alpha", title=tr("Binary alpha, opaque base"), ok=not probs,
                     detail=tr("alpha 0/255 in all; opaque base") if not probs else "; ".join(probs),
                     data={"semi": semi, "base_transparent": base_tr}))
    if bad_size or BASE_MASK not in tiles:
        why = tr("not evaluated: ") + (tr("wrong canvas") if bad_size else tr("the base (15) is missing"))
        out.append(_skip("autotile_seams", tr("Seamless joins"), why))
        out.append(_skip("autotile_map", tr("Coherent test map"), why))
        return out

    # ---- seams between neighboring pairs
    seam_bad: list[str] = []
    pairs = 0
    limits: dict[tuple[str, int], dict[str, Any] | None] = {}

    def canon_stats(axis: str, c: int) -> dict[str, Any] | None:
        if (axis, c) not in limits:
            limits[(axis, c)] = seam_stats(tiles[c], axis, tolerance) if c in tiles else None  # type: ignore[arg-type]
        return limits[(axis, c)]

    for axis in ("x", "y"):
        perp = (UP | DOWN) if axis == "x" else (LEFT | RIGHT)
        near, far = (RIGHT, LEFT) if axis == "x" else (DOWN, UP)
        for c in sorted({(m & perp) | near | far for m in tiles}):
            st = canon_stats(axis, c)
            if st is not None and not st["ok"]:
                seam_bad.append(tr("canonical {c:02d} not tileable on {axis} (seam {seam:.1f}, limit {limit:.1f}, "
                                   "edge {edge:.1f})", c=c, axis=axis, seam=st['seam'], limit=st['limit'], edge=st['edge']))
        for a, ta in tiles.items():
            if not a & near:
                continue
            for b, tb in tiles.items():
                if not b & far or (a & perp) != (b & perp):
                    continue
                st = canon_stats(axis, (a & perp) | near | far)
                if st is None:
                    continue
                pairs += 1
                ea = ta[:, -1] if axis == "x" else ta[-1, :]
                eb = tb[:, 0] if axis == "x" else tb[0, :]
                both = (ea[:, 3] > 0) & (eb[:, 3] > 0)
                if not both.any():
                    continue
                d = float(np.linalg.norm(ea[both, :3].astype(np.float64) - eb[both, :3].astype(np.float64),
                                         axis=1).mean())
                if d > float(st["limit"]):
                    seam_bad.append(tr("{a:02d}|{b:02d} ({axis}): seam {d:.1f} > {limit:.1f}", a=a, b=b, axis=axis, d=d, limit=st['limit']))
    out.append(Check(id="autotile_seams", title=tr("Seamless joins"), ok=not seam_bad,
                     detail=(tr("{pairs} neighboring pairs checked, all within the canonical tile limit", pairs=pairs)
                             if not seam_bad else "; ".join(seam_bad[:MAX_LISTED])
                             + (f" … (+{len(seam_bad) - MAX_LISTED})" if len(seam_bad) > MAX_LISTED else "")),
                     data={"pairs": pairs, "problems": seam_bad}))

    # ---- test map
    g = list(grid) if grid is not None else list(DEFAULT_TEST_GRID)
    masks = masks_of_grid(g)
    if not all(int(m) in tiles for m in masks.ravel() if m >= 0):
        out.append(_skip("autotile_map", tr("Coherent test map"),
                         tr("partial set: the test map needs all the masks of the grid"), elim=False))
        return out
    img = to_rgba(render_test_map(tiles, g))
    rows, cols = masks.shape
    probs = []
    small = [c for c in components(img[..., 3] > 0, 8) if len(c) < 2]
    if small:
        probs.append(tr("{count} isolated opaque pixel(s) in the map", count=len(small)))
    base = tiles[BASE_MASK]
    steps: list[str] = []
    for side, bit in (("up", UP), ("down", DOWN), ("left", LEFT), ("right", RIGHT)):
        horiz = side in ("up", "down")
        canon = bit ^ 15
        if canon not in tiles:
            continue
        pc = _edge_depth(tiles[canon], base, side)
        allowed = max(1, int(np.abs(np.diff(np.r_[pc, pc[:1]])).max()))
        for r in range(rows):
            for c in range(cols):
                a = int(masks[r, c])
                rr, cc = (r, c + 1) if horiz else (r + 1, c)
                if a < 0 or rr >= rows or cc >= cols:
                    continue
                b = int(masks[rr, cc])
                if b < 0 or (a & bit) or (b & bit):
                    continue
                jump = abs(int(_edge_depth(tiles[a], base, side)[-1]) - int(_edge_depth(tiles[b], base, side)[0]))
                if jump > allowed:
                    steps.append(tr("{side} at ({c},{r})→({cc},{rr}): {jump} px > {allowed}", side=side, c=c, r=r, cc=cc, rr=rr, jump=jump, allowed=allowed))
    if steps:
        probs.append(tr("{count} step(s): ", count=len(steps)) + "; ".join(steps[:6]))
    lonely_map = _lonely(img)
    orphans: list[list[int]] = []
    for r in range(rows):
        for c in range(cols):
            m = int(masks[r, c])
            if m < 0:
                continue
            border = np.zeros((TILE, TILE), bool)
            # reference: the variant surrounded by the base, with the canonical tile of each checked join in place
            # of the neighbor (the "ideal" join is the canonical's seam); the ends of each side are left out
            # (they touch diagonally, which may be air on the map)
            ref = np.tile(base, (3, 3, 1))
            ref[TILE:2 * TILE, TILE:2 * TILE] = tiles[m]
            inner = slice(1, -1)
            for side, (dr, dc), sl in (("right", (0, 1), (inner, -1)), ("left", (0, -1), (inner, 0)),
                                       ("down", (1, 0), (-1, inner)), ("up", (-1, 0), (0, inner))):
                rr, cc = r + dr, c + dc
                if not (0 <= rr < rows and 0 <= cc < cols) or masks[rr, cc] < 0:
                    continue
                horiz = side in ("left", "right")
                perp = (UP | DOWN) if horiz else (LEFT | RIGHT)
                if (m & perp) != (int(masks[rr, cc]) & perp):
                    continue
                canon = (m & perp) | ((LEFT | RIGHT) if horiz else (UP | DOWN))
                if canon not in tiles:
                    continue
                border[sl] = True
                ref[(1 + dr) * TILE:(2 + dr) * TILE, (1 + dc) * TILE:(2 + dc) * TILE] = tiles[canon]
            if not border.any():
                continue
            ref_lonely = _lonely(ref)[TILE:2 * TILE, TILE:2 * TILE]
            cell = lonely_map[r * TILE:(r + 1) * TILE, c * TILE:(c + 1) * TILE]
            ys, xs = np.nonzero(cell & ~ref_lonely & border)
            orphans += [[int(c * TILE + x), int(r * TILE + y)] for y, x in zip(ys, xs)]
    if len(orphans) > max_orphans:
        probs.append(tr("{count} orphan pixel(s) created at the join: {fmt_tl}", count=len(orphans), fmt_tl=_fmt_tl(orphans, len(orphans))))
    n_masks = len({int(m) for m in masks.ravel() if m >= 0})
    out.append(Check(id="autotile_map", title=tr("Coherent test map (no step or loose pixel)"), ok=not probs,
                     detail=(tr("{cols}x{rows} map with {n_masks} masks: no island, step or orphan", cols=cols, rows=rows, n_masks=n_masks) if not probs
                             else "; ".join(probs)),
                     data={"coords": "top-left", "islands": len(small), "steps": steps, "orphan_px": orphans[:256],
                           "grid": g}))
    return out


def autotile_report(tiles_by_mask: dict[int, Image.Image | np.ndarray], *, required: Sequence[int] | None = None,
                    name: str | None = None, **kw: Any) -> Report:
    """`check_autotile` wrapped in a Report (spec "autotile"); canvas = tile size of the set."""
    checks = check_autotile(tiles_by_mask, required=required, **kw)
    canv = next((c.data.get("tile_size") for c in checks if c.id == "autotile_canvas"), 16)
    return Report.build(checks, spec="autotile", kind="tile", file=name, canvas=(canv, canv))


def tile_stats(img: Image.Image | np.ndarray) -> dict[str, float]:
    """Mean luminance (OKLab L), internal contrast (standard deviation of L) and mean saturation (OKLab
    chroma) of the opaque pixels."""
    from .palette import rgb_to_oklab

    a = to_rgba(img)
    op = a[..., 3] > 0
    if not op.any():
        return {"luminance": 0.0, "contrast": 0.0, "chroma": 0.0}
    lab = rgb_to_oklab(a[op, :3])
    return {"luminance": round(float(lab[:, 0].mean()), 4), "contrast": round(float(lab[:, 0].std()), 4),
            "chroma": round(float(np.hypot(lab[:, 1], lab[:, 2]).mean()), 4)}


def check_wall_contrast(solid: Image.Image | np.ndarray, wall: Image.Image | np.ndarray) -> Check:
    """Background wall x solid tile of the same material (acceptance §B, readability) [elim]: the wall has
    LOWER mean luminance, LOWER internal contrast and LOWER saturation (chroma) than the solid."""
    s, w = tile_stats(solid), tile_stats(wall)
    names = {"luminance": tr("average luminance"), "contrast": tr("internal contrast"), "chroma": tr("saturation")}
    probs = [tr("wall {label} {w:.3f} ≥ solid {s:.3f}", label=label, w=w[k], s=s[k]) for k, label in names.items() if not w[k] < s[k]]
    detail = ", ".join(f"{names[k]} {w[k]:.3f} < {s[k]:.3f}" for k in names) if not probs else "; ".join(probs)
    return Check(id="wall_contrast", title=tr("Wall darker and more muted than the solid"), ok=not probs,
                 detail=detail, data={"solid": s, "wall": w})


def check_ore_on_base(ore_tile: Image.Image | np.ndarray, base_tile: Image.Image | np.ndarray,
                      min_shared: float = 0.60) -> Check:
    """Ore drawn OVER the stone (acceptance §B) [elim]: the ore tile is opaque, has the base canvas
    and ≥ 60% of the pixels identical to those of the base tile (the rest is the ore and its shadow)."""
    o, b = to_rgba(ore_tile), to_rgba(base_tile)
    title = tr("Ore over the base (opaque, ≥ {min_shared}% identical)", min_shared=round(min_shared * 100))
    if o.shape != b.shape:
        return Check(id="ore_on_base", title=title, ok=False,
                     detail=tr("different canvases: {shape}x{shape2} × {shape3}x{shape4}", shape=o.shape[1], shape2=o.shape[0], shape3=b.shape[1], shape4=b.shape[0]))
    holes = int((o[..., 3] == 0).sum())
    same = (o == b).all(axis=2) & (o[..., 3] > 0)
    ratio = float(same.sum()) / (o.shape[0] * o.shape[1])
    probs = []
    if holes:
        probs.append(tr("{tr} transparent px (floating ore)", tr=holes))
    if ratio < min_shared:
        probs.append(tr("only {ratio:.0f}% of the pixels identical to the base (minimum {min_shared:.0f}%)", ratio=ratio * 100, min_shared=min_shared * 100))
    return Check(id="ore_on_base", title=title, ok=not probs,
                 detail=tr("opaque, {ratio:.0f}% of the pixels identical to the base", ratio=ratio * 100) if not probs else "; ".join(probs),
                 data={"shared": round(ratio, 3), "transparent": holes, "coords": "top-left", "ore_px": _tl(~same)})


# ---------------------------------------------------------------- backgrounds / parallax

def check_tileable_x(img: Image.Image | np.ndarray, tolerance: float = 1.5, percentile: float = 99.0) -> Check:
    """Horizontal repetition of a wide layer (parallax) [elim]: the seam (last × 0 column) must not
    stand out from the inner boundaries. Difference per column pair = mean, per row, of the RGBA distance
    (alpha counts 255 when one side is transparent and the other is not). Limit = max(tolerance × inner
    mean, `percentile` percentile of the inner boundaries) + 1: a wide background has silhouettes with
    strong edges, so the reference is "a common inner boundary", not the largest. Also fails if the
    1st or last column differs from its neighbors (line of a different color at the edge)."""
    a = to_rgba(img).astype(np.float64)
    title = tr("Repeats horizontally without a seam")
    if a.shape[1] < 4:
        return _skip("tileable_x", title, tr("image too narrow"))
    v = np.concatenate([a[..., :3] * (a[..., 3:4] > 0), (a[..., 3:4] > 0) * 255.0], axis=2)
    inner = np.linalg.norm(v[:, 1:] - v[:, :-1], axis=2).mean(axis=0)
    seam = float(np.linalg.norm(v[:, -1] - v[:, 0], axis=1).mean())
    core = inner[1:-1]
    limit = max(tolerance * float(core.mean()), float(np.percentile(core, percentile))) + 1.0
    edge = float(max(inner[0], inner[-1]))
    rank = float((core < seam).mean() * 100)
    alpha_mis = int(((a[:, -1, 3] > 0) != (a[:, 0, 3] > 0)).sum())
    ok = seam <= limit and edge <= limit
    detail = (tr("seam {seam:.2f} ≤ limit {limit:.2f} (inner mean {mean:.2f}; the seam is larger than {rank:.0f}% "
                 "of the inner boundaries)", seam=seam, limit=limit, mean=float(core.mean()), rank=rank)) if ok else (
        tr("seam {seam:.2f} > limit {limit:.2f}", seam=seam, limit=limit) if seam > limit else tr("line of a different color at the edge (diff. {edge:.2f})", edge=edge))
    return Check(id="tileable_x", title=title, ok=ok, detail=detail,
                 data={"seam": round(seam, 3), "interior_mean": round(float(core.mean()), 3), "limit": round(limit, 3),
                       "edge": round(edge, 3), "seam_rank_pct": round(rank, 1), "alpha_mismatch_rows": alpha_mis})


PARALLAX_KEYS = ("luminance", "contrast", "chroma")


def check_parallax_stack(layers: Sequence[Image.Image | np.ndarray] | dict[str, Image.Image | np.ndarray],
                         solid_tiles: Sequence[Image.Image | np.ndarray],
                         walls: Sequence[Image.Image | np.ndarray] | None = None) -> Check:
    """Parallax stack x solid tiles (the idea of check_wall_contrast taken to the background) [elim].

    `layers` from the most DISTANT to the NEAREST (list, or dict name -> image in order). Measures from
    `tile_stats` on the opaque pixels: mean luminance (OKLab L), internal contrast (standard deviation of L)
    and saturation (mean OKLab chroma). Passes when:
      1. every layer has LOWER luminance, contrast and chroma than ALL the given solid tiles
         (the limit is the smallest value among them), so the play plane reads in front;
      2. contrast strictly grows from far to near (the far one is the most muted/
         atmospheric, the near one the most contrasted) and chroma does not decrease (each layer ≥ the previous;
         relaxed from "strict": margins of 0.001 would be noise, not a visual criterion).
    `walls` (optional, informational only): the background walls, which sit BETWEEN the parallax and the play plane."""
    named = list(layers.items()) if isinstance(layers, dict) else [(f"layer {i}", l) for i, l in enumerate(layers)]
    title = tr("Parallax stack: more muted than the solid, far < near")
    if not named or not solid_tiles:
        return Check(id="parallax_stack", title=title, ok=False, detail=tr("layers or solid tiles missing"))
    stats = {n: tile_stats(l) for n, l in named}
    solid = [tile_stats(t) for t in solid_tiles]
    limit = {k: min(s[k] for s in solid) for k in PARALLAX_KEYS}
    labels = {"luminance": tr("luminance"), "contrast": tr("contrast"), "chroma": tr("chroma")}
    probs: list[str] = []
    for n, s in stats.items():
        for k in PARALLAX_KEYS:
            if not s[k] < limit[k]:
                probs.append(tr("{n}: {labels} {s:.4f} ≥ solid {limit:.4f}", n=n, labels=labels[k], s=s[k], limit=limit[k]))
    for k in ("contrast", "chroma"):
        seq = [stats[n][k] for n, _ in named]
        for (na, a), (nb, b) in zip(zip([n for n, _ in named], seq), zip([n for n, _ in named][1:], seq[1:])):
            # contrast: strictly increasing; chroma: non-decreasing (backgrounds acceptance of 13 Oct, answer 4)
            if not (a < b if k == "contrast" else a <= b):
                probs.append(tr("{labels} {k} from {na} ({a:.4f}) to {nb} ({b:.4f})", labels=labels[k], k=tr("does not grow") if k == 'contrast' else tr("decreases"), na=na, a=a, nb=nb, b=b))
    margins = {n: {k: round(limit[k] - s[k], 4) for k in PARALLAX_KEYS} for n, s in stats.items()}
    data: dict[str, Any] = {"layers": stats, "solid_limit": limit, "solid": solid, "margins": margins,
                            "order": [n for n, _ in named]}
    if walls:
        data["walls"] = [tile_stats(w) for w in walls]
    detail = ("; ".join(tr("{n}: L {luminance:.3f} / contrast {contrast:.4f} / chroma {chroma:.4f}", n=n, luminance=s['luminance'], contrast=s['contrast'], chroma=s['chroma'])
                        for n, s in stats.items())
              + tr(" < solid L {luminance:.3f} / {contrast:.4f} / {chroma:.4f}", luminance=limit['luminance'], contrast=limit['contrast'], chroma=limit['chroma'])) \
        if not probs else "; ".join(probs)
    return Check(id="parallax_stack", title=title, ok=not probs, detail=detail, data=data)