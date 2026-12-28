"""What every layout template is made of: parameters, options and the first version of a document."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

import numpy as np

from .doc import MapDoc, ScatterRule, Terrain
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

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "description": self.description, "default_size": self.default_size,
                "lanes": list(self.lanes), "options": [{"id": o.id, "title": o.title, "choices": [{"id": k, "title": v} for k, v in o.choices.items()]}
                            for o in self.options]}


def _rule(name: str, items, density: float, min_distance: float, p: TemplateParams, **kw) -> ScatterRule:
    return ScatterRule(id=f"scatter-{name}", name=name, items=items, density=density * p.density,
                       min_distance=min_distance, **kw)


def _base_doc(p: TemplateParams, th: Theme, template: str, roles: list[str], **terrain: Any) -> MapDoc:
    res = p.resolution or (257 if p.size <= 96 else 385 if p.size <= 160 else 513)
    mats = [th.material(r) for r in roles]
    return MapDoc(name=template, size=(p.size, p.size), seed=p.seed, theme=th.prompt, theme_preset=th.id,
                  template=template, terrain=Terrain(resolution=res, **terrain), materials=mats,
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
