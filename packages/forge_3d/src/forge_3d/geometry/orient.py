"""Standard orientation of long objects (weapons, tools, vehicles): the long axis along +X, thin end forward."""
from __future__ import annotations

import numpy as np
import trimesh

MIN_ELONGATION = 1.25      # below this there is no long axis to speak of


def long_axis_to_x(mesh: trimesh.Trimesh, min_elongation: float = MIN_ELONGATION) -> tuple[trimesh.Trimesh, dict]:
    """Turns the longest axis of a Y-up mesh to X, its thinner end (barrel, blade, tip) to +X, and keeps what was up as far
    up as possible. Returns (mesh, {"turned": bool, "elongation", "sure": whether the two ends really differ,
    "matrix": what was applied})."""
    pts, face = trimesh.sample.sample_surface(mesh, 20_000, seed=0)
    pts = np.asarray(pts)
    mid = pts.mean(0)
    w, axes = np.linalg.eigh(np.cov((pts - mid).T))
    size = [np.ptp((pts - mid) @ axes[:, i]) for i in range(3)]
    long = int(np.argmax(size))
    elongation = float(size[long] / max(sorted(size)[1], 1e-9))
    if elongation < min_elongation:
        return mesh, {"turned": False, "elongation": round(elongation, 2), "sure": False, "matrix": np.eye(4)}
    x = axes[:, long]
    # the grip of a pistol pulls the axis of inertia off the barrel; the side of the tightest box does not follow it
    try:
        box = np.linalg.inv(trimesh.bounds.oriented_bounds(pts)[0])[:3, :3]
        side = box[:, int(np.argmax(np.abs(x @ box)))]
        if abs(side @ x) > np.cos(np.radians(40)):
            x = side * np.sign(side @ x)
    except Exception:  # noqa: BLE001 - flat or degenerate clouds have no such box
        pass
    near = int(np.argmax(np.abs(x)))
    if abs(x[near]) > np.cos(np.radians(4)):        # already straight: leave it exactly there
        x = np.eye(3)[near] * np.sign(x[near])
    t = (pts - mid) @ x
    side = (pts - mid) - np.outer(t, x)
    r = np.linalg.norm(side, axis=1)
    lo, hi = np.percentile(t, [0.5, 99.5])
    thick = [float(np.percentile(r[m], 90)) for m in (t < lo + 0.3 * (hi - lo), t > hi - 0.3 * (hi - lo))]
    if thick[0] < thick[1]:
        x = -x
    up = np.array([0.0, 1.0, 0.0])
    if abs(up @ x) > 0.94:          # it was standing on its end: what faced the front goes up
        up = np.array([0.0, 0.0, 1.0])
    y = up - (up @ x) * x
    y /= np.linalg.norm(y)
    m = np.eye(4)
    m[:3, :3] = np.stack([x, y, np.cross(x, y)])
    out = mesh.copy()
    if not np.allclose(m, np.eye(4), atol=1e-6):
        out.apply_transform(m)
    ratio = min(thick) / max(max(thick), 1e-9)
    return out, {"turned": True, "elongation": round(elongation, 2), "sure": ratio < 0.85, "matrix": m}


def move_pivot(mesh: trimesh.Trimesh, pivot: str | tuple[float, float, float], up: int = 1) -> np.ndarray:
    """Moves the mesh so that the chosen point is its origin; returns the shift. ``pivot``: keep, center, bottom_center or a point."""
    lo, hi = mesh.bounds
    if pivot == "keep":
        return np.zeros(3)
    if isinstance(pivot, str):
        at = (lo + hi) / 2
        if pivot == "bottom_center":
            at[up] = lo[up]
        elif pivot != "center":
            raise ValueError(f"unknown pivot: {pivot}")
    else:
        at = np.asarray(pivot, dtype=np.float64)
    mesh.apply_translation(-at)
    return -at
