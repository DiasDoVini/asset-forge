"""Evaluates a map document once (heights, material weights, water, scatter, textures) for the render, the
validators and the engine exporters."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image

from . import body, outline
from . import materials as mat
from . import volumes as vol
from . import water as wat
from .assets import AssetResolver
from .doc import MapDoc
from .geometry import Grid, resample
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
    volumes: vol.Volumes = field(default_factory=vol.Volumes)     # islands, bridges, tunnels

    @property
    def height_m(self) -> np.ndarray:
        return self.heights * self.doc.terrain.height_scale

    def height_at(self, x: float, y: float, on: str | None = None) -> float:
        """Meters at (x, y): the ground, or the island, bridge or tunnel floor with the id `on`."""
        s = self.volumes.surface(on)
        if s is not None:
            return s.height(x, y)
        return self.grid.sample(self.heights, x, y) * self.doc.terrain.height_scale

    def target_height(self, x: float, y: float, on: str | None = None) -> float:
        """Meters where something thrown or sent to (x, y) lands: `on` when given, else the highest island there."""
        if self.volumes.surface(on) is None:
            s = self.volumes.island_at(x, y)
            on = s.island.id if s else None
        return self.height_at(x, y, on)

    @property
    def lowest_floor(self) -> float | None:
        """Meters of the lowest tunnel floor."""
        return min((float(t.floor.min()) for t in self.volumes.tunnels.values()), default=None)

    def volume_meshes(self, grid: tuple[int, int] | None = None) -> list[vol.Volume]:
        """Islands, bridges, tunnels and the body of the map: its walls and bottom, which join the ground when it is
        drawn with `grid` (rows, columns) samples."""
        if "_meshes" not in self.__dict__:
            self.__dict__["_meshes"] = vol.meshes(self.doc, self.volumes, self.heights, self.grid)
        rows, cols = grid or self.grid.shape
        key = "_body", rows, cols
        if key not in self.__dict__:
            self.__dict__[key] = body.body_volume(self.doc, resample(self.height_m, rows, cols),
                                                  outline.distance(self.doc, rows, cols), self.lowest_floor)
        return [*self.__dict__["_meshes"], *([self.__dict__[key]] if self.__dict__[key] else [])]

    def water_bodies(self) -> list[wat.Body]:
        """Meshes of the rivers, waterfalls and lakes. The sea is a plane at `terrain.water_level`, but on a map with an
        outline or a body it is one of these too, cut at the edge."""
        if "_waters" not in self.__dict__:
            found = wat.bodies(self.doc, self.grid.water, self.grid)
            self.__dict__["_waters"] = body.water_bodies(self.doc, found, self.height_m, self.grid.edge, self.lowest_floor)
        return self.__dict__["_waters"]

    def water_texture(self, material_id: str) -> Image.Image:
        """Texture of a material of `water.looks` (the map's own or a built-in one)."""
        key = "water:" + material_id
        if key not in self.textures:
            self.textures[key] = mat.texture_for(wat.looks(self.doc)[material_id], self.resolver.file, seed=self.doc.seed)
        return self.textures[key]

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
    volumes = vol.evaluate(doc, hm, g)
    inst = scatter(doc, hm, g, dom, water, volumes=volumes) if with_scatter else []
    return Built(doc, g, hm, w, dom, water, inst, resolver or AssetResolver(None, version_dir), volumes=volumes)
