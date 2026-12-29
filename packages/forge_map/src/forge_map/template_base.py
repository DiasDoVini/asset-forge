"""What every layout template is made of: parameters, options and the first version of a document."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

import numpy as np

from .doc import MapDoc, ScatterRule, Terrain, TerrainOp
from .outline import Body, Outline, edge_distance
from .themes import Theme


@dataclass
class TemplateParams:
    size: float = 128.0
    seed: int = 1
    theme: str = "verdant_fantasy"
    lanes: int | None = None                            # moba, moba_vr: 1..3 (empty = the template's)
    resolution: int | None = None
    density: float = 1.0                                # multiplies every scatter density
    options: dict[str, Any] = field(default_factory=dict)
    length: float | None = None                         # meters from top to bottom (empty = as wide)
    outline: Outline | None = None                      # shape of the map (templates with `Template.outline` build on it)
    body: Body | None = None                            # what is under the ground


@dataclass
class Option:
    """A choice of one template (TemplateParams.options)."""

    id: str
    title: str
    choices: dict[str, str]                             # value -> title, the default first

    def pick(self, p: TemplateParams) -> str:
        v = str(p.options.get(self.id, ""))
        return v if v in self.choices else next(iter(self.choices))


@dataclass
class Template:
    id: str
    title: str
    description: str
    build: Callable[[TemplateParams, Theme], MapDoc]
    default_size: float = 128.0
    lanes: tuple[int, ...] = ()                         # numbers of lanes it takes, the default first
    options: tuple[Option, ...] = ()
    min_size: float = 32.0                              # smallest square it can still be played on
    outline: bool = False                               # spreads over a map of any shape by itself

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "description": self.description, "default_size": self.default_size,
                "min_size": self.min_size, "follows_outline": self.outline,
                "lanes": list(self.lanes), "options": [{"id": o.id, "title": o.title, "choices": [{"id": k, "title": v} for k, v in o.choices.items()]}
                            for o in self.options]}


def inland(d: MapDoc, m: int) -> tuple[np.ndarray, float]:
    """(meters to the edge of the map at the middle of m×m cells, how roomy its shape is: 1 = like a whole square)."""
    S = d.size[0]
    c = (np.arange(m) + 0.5) * S / m
    xx, yy = np.meshgrid(c, c)
    if d.outline is None:
        return np.minimum.reduce([xx, yy, S - xx, S - yy]), 1.0
    edge = edge_distance(d, xx.ravel(), yy.ravel()).reshape(m, m)
    return edge, float(np.clip(min(math.sqrt((edge > 0).mean()), edge.max() / (S * 0.42)), 0.2, 1.0))


def _rule(name: str, items, density: float, min_distance: float, p: TemplateParams, **kw) -> ScatterRule:
    return ScatterRule(id=f"scatter-{name}", name=name, items=items, density=density * p.density,
                       min_distance=min_distance, **kw)


def _base_doc(p: TemplateParams, th: Theme, template: str, roles: list[str], **terrain: Any) -> MapDoc:
    res = p.resolution or (257 if p.size <= 96 else 385 if p.size <= 160 else 513)
    mats = [th.material(r) for r in roles]
    return MapDoc(name=template, size=(p.size, p.size), seed=p.seed, theme=th.prompt, theme_preset=th.id,
                  outline=p.outline, template=template, terrain=Terrain(resolution=res, **terrain), materials=mats,
                  look=th.look.model_copy(), teams=[t.model_copy() for t in th.teams])


def _ellipse(cx: float, cy: float, rx: float, ry: float, rot: float = 0.0, n: int = 14,
             jitter: float = 0.0, seed: int = 0) -> list[tuple[float, float]]:
    rng = np.random.default_rng(seed)
    out = []
    a0 = math.radians(rot)
    for i in range(n):
        a = i * 2 * math.pi / n
        k = 1 + (rng.uniform(-jitter, jitter) if jitter else 0)
        x, y = rx * math.cos(a) * k, ry * math.sin(a) * k
        out.append((round(cx + x * math.cos(a0) - y * math.sin(a0), 2), round(cy + x * math.sin(a0) + y * math.cos(a0), 2)))
    return out


def level_pads(d: MapDoc, kinds: tuple[str, ...] = ("spawn", "core", "tower", "inhibitor", "shop", "building", "vehicle",
                                                   "supply_drop", "objective", "heal", "artifact", "capture_point",
                                                   "extraction", "enemy_spawn", "build_spot", "flag",
                                                   "jump_pad")) -> None:
    """Levels the ground under every big object that would stand tilted or half buried. Call it last: it looks at the
    finished terrain."""
    from .kinds import kind
    from .terrain import evaluate

    hm, g = evaluate(d)
    scale = d.terrain.height_scale
    pads = []
    for o in d.objects:
        if o.on or o.kind not in kinds:
            continue
        r = (o.radius or kind(o.kind).radius) * o.scale
        c0, c1 = max(0, int((o.x - r) / g.dx)), min(g.cols, int((o.x + r) / g.dx) + 2)
        r0, r1 = max(0, int((o.y - r) / g.dy)), min(g.rows, int((o.y + r) / g.dy) + 2)
        if c1 <= c0 or r1 <= r0 or float(np.ptp(hm[r0:r1, c0:c1])) * scale < 0.15 * r:
            continue
        h = min(1.0, max(0.0, float(g.sample(hm, o.x, o.y))))
        pads.append(TerrainOp(type="ramp", points=[(round(o.x - r, 2), o.y), (round(o.x + r, 2), o.y)], radius=round(r * 1.1, 2),
                              strength=1.0, height_from=h, height_to=h, feather=round(max(1.5, r), 2)))
    d.terrain.ops += pads
