"""Evaluates a map document once (heights, material weights, water, scatter, textures) for the render, the
validators and the engine exporters."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image

from . import materials as mat
from .assets import AssetResolver
from .doc import MapDoc
from .geometry import Grid
from .scatter import Instance, scatter
from .terrain import evaluate, water_mask


@dataclass
class Built:
    doc: MapDoc
    grid: Grid
    heights: np.ndarray            # 0..1, rows×cols
    weights: np.ndarray            # materials×rows×cols, sums to 1
    dominant: np.ndarray           # material index per sample
    water: np.ndarray              # 0..1 coverage
    instances: list[Instance]
    resolver: AssetResolver
    textures: dict[str, Image.Image] = field(default_factory=dict)

    @property
    def height_m(self) -> np.ndarray:
        return self.heights * self.doc.terrain.height_scale

    def height_at(self, x: float, y: float) -> float:
        """Meters at (x, y)."""
        return self.grid.sample(self.heights, x, y) * self.doc.terrain.height_scale

    def texture(self, material_id: str) -> Image.Image:
        if material_id not in self.textures:
            m = self.doc.material(material_id)
            if m is None:
                raise KeyError(material_id)
            self.textures[material_id] = mat.texture_for(m, self.resolver.file, seed=self.doc.seed)
        return self.textures[material_id]


def build(doc: MapDoc, resolver: AssetResolver | None = None, with_scatter: bool = True,
          version_dir: Path | None = None) -> Built:
    hm, g = evaluate(doc)
    w = mat.weights(doc, hm, g)
    dom = mat.dominant(w)
    water = water_mask(doc, hm, g)
    inst = scatter(doc, hm, g, dom, water) if with_scatter else []
    return Built(doc, g, hm, w, dom, water, inst, resolver or AssetResolver(None, version_dir))
