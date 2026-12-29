"""The map document ("asset-forge-map/1"): everything the editor edits and the build turns into terrain, splat maps,
scatter instances, a top-down render and engine exports.

Coordinates are meters on the map plane, seen from above: origin at the top-left corner, x to the right, y down (the
same as an image). Heights are meters above the lowest point. `rotation` is in degrees, clockwise seen from above.
Engine exporters convert this frame (see `engines/`).
"""
from __future__ import annotations

import json
import math
import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .outline import Body, Outline

FORMAT = "asset-forge-map/1"

Point = tuple[float, float]


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}"


# limits that keep one document from exhausting the server (the editor evaluates every edit)
MAX_POINTS = 10_000
ID_PATTERN = r"^[A-Za-z0-9_.-]{1,64}$"


class _M(BaseModel):
    model_config = ConfigDict(extra="ignore")


TerrainGenerator = Literal["flat", "hills", "mountains", "island", "valley", "plateaus"]


class TerrainOp(_M):
    """A sculpt step, applied in order: a brush stroke (points) or a single stamp (one point).

    `ramp` climbs in a straight line along its points (two or more), at full width: `radius` is half of it and the soft
    edge lies outside. Its strength is 1 unless given."""

    type: Literal["raise", "lower", "flatten", "smooth", "ramp"] = "raise"
    points: list[Point] = Field(default_factory=list, max_length=MAX_POINTS)
    radius: float = Field(6.0, gt=0, le=16384, description="meters")
    strength: float = Field(0.5, ge=0, le=1)
    height: float | None = Field(None, ge=0, le=1, description="flatten: target height (0..1); empty = height under "
                                                                   "the first point")
    height_from: float | None = Field(None, ge=0, le=1, description="ramp: height (0..1) at the first point; empty = "
                                                                    "the ground there")
    height_to: float | None = Field(None, ge=0, le=1, description="ramp: height (0..1) at the last point; empty = the "
                                                                  "ground there")
    feather: float | None = Field(None, ge=0, le=16384, description="ramp: meters of soft edge outside its width; "
                                                                    "empty = a quarter of the radius")

    @model_validator(mode="after")
    def _ramp_strength(self) -> "TerrainOp":
        if self.type == "ramp" and "strength" not in self.model_fields_set:
            self.strength = 1.0
        return self


class Terrain(_M):
    resolution: int = Field(257, ge=33, le=2049, description="height samples along the longest side")
    height_scale: float = Field(16.0, ge=0, le=2000, description="meters between height 0 and 1")
    generator: TerrainGenerator = "hills"
    base: float = Field(0.25, ge=0, le=1, description="base level (0..1)")
    relief: float = Field(0.35, ge=0, le=1, description="how much the generator varies the height")
    feature_size: float = Field(40.0, gt=0, description="typical size of hills, in meters")
    water_level: float | None = Field(None, ge=0, le=1, description="height (0..1) under which there is water")
    noise: Literal["value", "gradient"] = Field("value", description="gradient: rounder, more natural hills "
                                                                       "(value: maps made before it existed)")
    symmetry: Literal["none", "point", "mirror_x"] = Field("none", description="makes the generated hills the same for "
                                                           "both teams: turned half around, or mirrored left/right")
    canvas: tuple[float, float, float, float] | None = Field(None, description="(x, y, width, length) in meters of the frame "
                                                             "the hills and their symmetry are made for, when it is not the "
                                                             "whole map (a layout inside a shape, a map that was resized)")

    @field_validator("canvas")
    @classmethod
    def _canvas(cls, v):
        if v is not None and not (all(map(math.isfinite, v)) and 1 <= v[2] <= 65536 and 1 <= v[3] <= 65536
                                  and abs(v[0]) <= 65536 and abs(v[1]) <= 65536):
            raise ValueError("canvas must be (x, y, width, length) in meters")
        return v

    erosion: int = Field(0, ge=0, le=60, description="thermal erosion passes (softens slopes)")
    ops: list[TerrainOp] = Field(default_factory=list, max_length=5000)


class MaterialRule(_M):
    """Where a material appears by itself (procedural layer). Empty limits = no limit."""

    height_min: float | None = None
    height_max: float | None = None
    slope_min: float | None = Field(None, description="degrees")
    slope_max: float | None = Field(None, description="degrees")
    noise: float = Field(0.0, ge=0, le=1, description="breaks the edges with noise (0 = clean edge)")
    coverage: float = Field(1.0, ge=0, le=1, description="opacity of the layer where the rule matches")


class Material(_M):
    id: str
    name: str = ""
    preset: str = "grass"          # procedural texture (see materials.PRESETS)
    color: str | None = None       # main color (empty = the preset's)
    color2: str | None = None      # secondary color: mortar, cracks, dark patches (empty = the preset's)
    texture: str | None = Field(None, description="image asset used as albedo: slug, slug@v003, project:slug or "
                                                  "file:textures/<name>.png")
    variants: list[str] = Field(default_factory=list, max_length=16, description="other textures made for this material "
                                "(same kind of references as texture), to choose from")
    tiling: float = Field(4.0, gt=0, description="meters covered by one repeat of the texture")
    roughness: float = Field(0.8, ge=0, le=1)
    rule: MaterialRule | None = None
    prompt: str = Field("", description="the surface for AI generation: what it is made of, without places or objects "
                                    "(the project style is added, the theme is not)")


class PaintStroke(_M):
    material: str
    points: list[Point] = Field(max_length=MAX_POINTS)
    radius: float = Field(4.0, gt=0, le=16384)
    strength: float = Field(1.0, ge=0, le=1)


PathKind = Literal["lane", "road", "trail", "river", "stream", "wall", "fence"]


class RiverSection(_M):
    """A stretch of a river, from `at` to the next section: its own width and depth, and a waterfall where it starts."""

    at: float = Field(0.5, ge=0, le=1, description="where it starts, as a fraction of the length (0 = first point)")
    width: float | None = Field(None, gt=0, le=16384, description="meters (empty = the river's)")
    depth: float | None = Field(None, gt=0, le=500, description="meters of water (empty = the river's)")
    drop: float = Field(0.0, ge=0, le=500, description="meters the water falls where the section starts (waterfall)")


class MapPath(_M):
    id: str = Field(default_factory=lambda: new_id("path-"))
    name: str = ""
    kind: PathKind = "road"
    points: list[Point] = Field(max_length=MAX_POINTS)
    width: float = Field(6.0, gt=0, le=16384)
    material: str | None = None
    flatten: bool = True           # levels the terrain along the path (roads, lanes)
    carve: float = Field(0.0, ge=0, description="rivers: meters of water, dug under the surface "
                                                     "(0 = 1.5 for a river, 0.6 for a stream)")
    bank: float = Field(0.3, ge=0, le=200, description="rivers: meters from the ground down to the water")
    sections: list[RiverSection] = Field(default_factory=list, max_length=200, description="rivers: stretches with "
                                         "another width or depth, and waterfalls")
    fords: bool = Field(True, description="rivers: lanes and roads cross it on fords (false = they leave the gap, for a "
                                          "bridge)")
    water_material: str | None = Field(None, description="rivers: material drawn on the water (empty = plain water)")
    water_opacity: float = Field(0.8, ge=0, le=1)
    flow: float = Field(0.6, ge=0, le=20, description="rivers: speed of the water in the 3D view, meters per second")
    height: float = Field(0.0, ge=0, le=2000, description="wall: meters the terrain rises along the line, at the "
                                                          "path's width (0 = drawn only)")
    closed: bool = False
    smooth: bool = True            # Catmull-Rom through the points
    team: str | None = None
    layer: str = "paths"


RegionKind = Literal["base", "jungle", "lane", "river", "water", "forest", "town", "plaza", "brush", "spawn",
                     "objective", "exclusion", "custom"]


class Region(_M):
    id: str = Field(default_factory=lambda: new_id("region-"))
    name: str = ""
    kind: RegionKind = "custom"
    polygon: list[Point] = Field(max_length=MAX_POINTS)
    material: str | None = None
    height: float | None = Field(None, ge=0, le=1, description="levels the terrain inside to this height (0..1)")
    feather: float = Field(4.0, ge=0, le=16384, description="meters of soft edge")
    depth: float = Field(1.0, gt=0, le=500, description="water: meters of water, dug under the surface")
    bank: float = Field(0.2, ge=0, le=200, description="water: meters from the shore down to the water")
    water_material: str | None = Field(None, description="water: material drawn on it (empty = plain water)")
    water_opacity: float = Field(0.8, ge=0, le=1)
    team: str | None = None
    layer: str = "regions"


class MapObject(_M):
    id: str = Field(default_factory=lambda: new_id("obj-"))
    name: str = ""
    kind: str = Field("prop", pattern=ID_PATTERN)  # see kinds.KINDS
    asset: str | None = Field(None, description="slug, slug@v003, project:slug or project:slug@v003; empty = "
                                                "placeholder shape")
    x: float
    y: float
    z: float = Field(0.0, description="meters above the terrain")
    rotation: float = 0.0
    scale: float = Field(1.0, gt=0)
    radius: float | None = Field(None, gt=0, le=16384, description="footprint in meters (empty = the kind's default)")
    team: str | None = Field(None, pattern=ID_PATTERN)
    layer: str = "objects"
    props: dict[str, Any] = Field(default_factory=dict)  # jump_pad, portal: target = [x, y], where it sends the hero
    on: str | None = Field(None, description="id of the island, bridge or tunnel it stands on (empty = the ground)")

    @property
    def target(self) -> Point | None:
        """props.target as a point in meters, or None when it is missing or not a pair of numbers."""
        v = self.props.get("target")
        if isinstance(v, (list, tuple)) and len(v) == 2 and all(
                isinstance(c, (int, float)) and not isinstance(c, bool) and math.isfinite(c) for c in v):
            return float(v[0]), float(v[1])
        return None


class ScatterItem(_M):
    kind: str = "tree"
    asset: str | None = None
    weight: float = Field(1.0, gt=0)
    scale_min: float = Field(0.8, gt=0)
    scale_max: float = Field(1.2, gt=0)
    radius: float | None = Field(None, gt=0)


class ScatterRule(_M):
    """Fills an area with instances (Poisson disk), filtered by rules. Evaluated at build time (scatter.json)."""

    id: str = Field(default_factory=lambda: new_id("scatter-"))
    name: str = ""
    items: list[ScatterItem]
    density: float = Field(1.0, ge=0, le=100, description="instances per 100 m² where every rule passes")
    min_distance: float = Field(3.0, ge=0.25, le=4096, description="meters between instances")
    regions: list[str] = Field(default_factory=list, description="region ids or kinds where it may appear "
                                                                 "(empty = the whole map)")
    exclude_regions: list[str] = Field(default_factory=list, description="region ids or kinds to avoid")
    materials: list[str] = Field(default_factory=list, description="only on these materials (dominant layer)")
    height_min: float | None = None
    height_max: float | None = None
    slope_max: float | None = Field(None, description="degrees")
    path_distance_min: float | None = Field(None, description="keep this far from paths (meters)")
    path_distance_max: float | None = Field(None, description="stay this close to paths (meters): lamps, fences")
    paths: list[str] = Field(default_factory=list, description="path ids or kinds the path distances refer to "
                                                               "(empty = all except rivers)")
    object_distance_min: float = Field(2.0, ge=0, description="meters from placed objects' footprints")
    mode: Literal["area", "along_path", "falls"] = Field("area", description="falls: around the waterfalls "
                                                "of the matching rivers; area: fills the allowed area; along_path: "
                                                "rows on both sides of the matching paths every min_distance meters "
                                                "(lamps, fences), path_distance_max meters from the edge")
    avoid_water: bool = True
    align_to_path: bool = False    # faces along the nearest path (fences, lamps)
    seed: int = 0
    enabled: bool = True
    layer: str = "scatter"
    on: list[str] = Field(default_factory=list, description="fills the top of floating islands instead of the ground: "
                                                            "island ids, or 'islands' for all of them")


class Island(_M):
    """A floating island: a walkable top over a rock underside. The ground below stays as it is."""

    id: str = Field(default_factory=lambda: new_id("island-"), pattern=ID_PATTERN)
    name: str = ""
    polygon: list[Point] = Field(max_length=MAX_POINTS)
    altitude: float | None = Field(None, ge=-1000, le=4000, description="height of the top, in meters above the map's "
                                   "lowest point; empty = floats just above the highest ground below it")
    thickness: float = Field(8.0, ge=0.5, le=1000, description="meters from the top to the lowest tip")
    relief: float = Field(0.6, ge=0, le=200, description="meters of bumps on the top (flat near the edge)")
    roughness: float = Field(0.5, ge=0, le=1, description="how jagged the underside is")
    smooth: bool = True            # rounds the outline
    material: str | None = Field(None, description="material of the top (empty = the map's first)")
    side_material: str | None = Field(None, description="material of the underside (empty = the map's rock)")
    seed: int = 0
    team: str | None = Field(None, pattern=ID_PATTERN)
    layer: str = "islands"


class Bridge(_M):
    """A deck between two or more points. Each end sits on whatever is there: an island's top or the ground."""

    id: str = Field(default_factory=lambda: new_id("bridge-"), pattern=ID_PATTERN)
    name: str = ""
    points: list[Point] = Field(max_length=MAX_POINTS)
    width: float = Field(3.0, gt=0, le=200)
    sag: float = Field(0.0, ge=-50, le=50, description="meters the middle hangs (negative = arched)")
    rails: bool = True
    material: str | None = Field(None, description="empty = wood planks")
    layer: str = "islands"


class Tunnel(_M):
    """An underground passage between two mouths. It leaves the ground at the first and last points, dives by itself
    until it has `cover` meters of earth over the ceiling and never climbs more than `max_slope`."""

    id: str = Field(default_factory=lambda: new_id("tunnel-"), pattern=ID_PATTERN)
    name: str = ""
    points: list[Point] = Field(max_length=MAX_POINTS)
    width: float = Field(5.0, ge=1, le=200)
    height: float = Field(4.0, ge=1.5, le=200, description="meters from the floor to the top of the ceiling")
    cover: float = Field(1.0, ge=0.2, le=500, description="meters of ground over the ceiling, at least")
    max_slope: float = Field(18.0, ge=2, le=45, description="steepest floor, in degrees")
    smooth: bool = True            # Catmull-Rom through the points
    material: str | None = Field(None, description="material of the floor (empty = the walls')")
    wall_material: str | None = Field(None, description="material of walls and ceiling (empty = the map's rock)")
    layer: str = "tunnels"


class Zone(_M):
    """A circle of the shrinking safe area of a battle royale, from the first (largest) to the last."""

    x: float
    y: float
    radius: float = Field(gt=0, le=16384)
    wait: float = Field(60.0, ge=0, description="seconds before it starts to shrink into the next")
    shrink: float = Field(45.0, ge=0, description="seconds the shrinking takes")
    damage: float = Field(1.0, ge=0, description="damage per second outside")


class Layer(_M):
    id: str
    name: str = ""
    visible: bool = True
    locked: bool = False


class Team(_M):
    id: str
    name: str = ""
    color: str = "#3b82f6"


class Look(_M):
    """How the top-down render is lit (does not change exports, except the suggested sun)."""

    tint: str = "#ffffff"          # multiplies the whole image (dusk, night)
    ambient: float = Field(1.0, ge=0.2, le=1.5)
    sun_azimuth: float = 315.0     # degrees, light from the top-left
    sun_altitude: float = 45.0
    relief: float = Field(1.0, ge=0, le=3, description="hillshade strength")
    vignette: float = Field(0.25, ge=0, le=1)
    glow: float = Field(1.0, ge=0, le=2, description="strength of lamps, fires and magic glows")
    water_color: str = "#2b5d78"
    colors: dict[str, str] = Field(default_factory=dict, description="kind -> color of its placeholder icon")


TILE_EMPTY = "."


class TileTerrain(_M):
    """A terrain of the tile layer, keyed by one character in `TileLayer.grid`."""

    id: str = Field(description="single character used in the grid ('.' means no tile)")
    name: str = ""
    material: str | None = Field(None, description="material id painted on these cells (splat maps and render)")
    color: str | None = Field(None, description="flat color when there is no material (and the editor overlay)")

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if len(v) != 1 or v == TILE_EMPTY or v.isspace():
            raise ValueError("a tile terrain id is a single character other than '.'")
        return v


class TileLayer(_M):
    """A square-cell grid of terrains painted on the map plane, auto-tiled at render time (corner / Wang tiles).

    `grid` holds rows (top to bottom), one character per cell (left to right); '.' or an unknown character = no tile.
    Cell (row r, col c) covers x in [c·cell, (c+1)·cell) and y in [r·cell, (r+1)·cell) meters."""

    cell: float = Field(2.0, gt=0, description="meters per cell")
    terrains: list[TileTerrain] = Field(default_factory=list)
    grid: list[str] = Field(default_factory=list)
    layer: str = "regions"

    def terrain(self, tid: str) -> TileTerrain | None:
        return next((t for t in self.terrains if t.id == tid), None)

    @property
    def shape(self) -> tuple[int, int]:
        """(rows, cols) of the grid (cols = the longest row)."""
        return len(self.grid), max((len(r) for r in self.grid), default=0)


DEFAULT_LAYERS = [Layer(id="regions", name="Regions"), Layer(id="paths", name="Paths"),
                  Layer(id="scatter", name="Scatter"), Layer(id="objects", name="Objects")]
VOLUME_LAYERS = {"islands": "Islands", "tunnels": "Tunnels"}     # added when a map starts using them


class MapDoc(_M):
    format: str = FORMAT
    name: str = "map"
    size: tuple[float, float] = (128.0, 128.0)
    seed: int = 1
    outline: Outline | None = Field(None, description="shape seen from above; empty = the whole rectangle of `size`")
    body: Body | None = Field(None, description="what is under the ground and around the map; empty = nothing")
    theme: str = Field("", description="what the place is (used in AI prompts with the project style)")
    theme_preset: str | None = None
    template: str | None = None
    terrain: Terrain = Field(default_factory=Terrain)
    materials: list[Material] = Field(default_factory=list)
    paint: list[PaintStroke] = Field(default_factory=list, max_length=5000)
    paths: list[MapPath] = Field(default_factory=list, max_length=2000)
    regions: list[Region] = Field(default_factory=list, max_length=2000)
    objects: list[MapObject] = Field(default_factory=list, max_length=20000)
    scatter: list[ScatterRule] = Field(default_factory=list, max_length=200)
    tiles: TileLayer | None = None
    islands: list[Island] = Field(default_factory=list, max_length=200)
    bridges: list[Bridge] = Field(default_factory=list, max_length=200)
    tunnels: list[Tunnel] = Field(default_factory=list, max_length=60)
    zones: list[Zone] = Field(default_factory=list, max_length=30)
    layers: list[Layer] = Field(default_factory=lambda: [layer.model_copy() for layer in DEFAULT_LAYERS])
    teams: list[Team] = Field(default_factory=list)
    look: Look = Field(default_factory=Look)
    meta: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _volume_layers(self) -> "MapDoc":
        self.add_volume_layers()
        return self

    def add_volume_layers(self) -> None:
        """Layers of the islands and tunnels, once the map has any."""
        have = {layer.id for layer in self.layers}
        for lid, used in (("islands", self.islands or self.bridges), ("tunnels", self.tunnels)):
            if used and lid not in have:
                self.layers.append(Layer(id=lid, name=VOLUME_LAYERS[lid]))

    @field_validator("size")
    @classmethod
    def _size(cls, v: tuple[float, float]) -> tuple[float, float]:
        w, h = float(v[0]), float(v[1])
        if not (4 <= w <= 16384 and 4 <= h <= 16384):
            raise ValueError("size must be between 4 and 16384 meters per side")
        return (w, h)

    # ---- lookups --------------------------------------------------------
    def material(self, mid: str | None) -> Material | None:
        if mid == "_earth_cut":             # the walls of a map with a body, made from its other materials
            from .earth_cut import material

            return material(self)
        return next((m for m in self.materials if m.id == mid), None) if mid else None

    def team(self, tid: str | None) -> Team | None:
        return next((t for t in self.teams if t.id == tid), None) if tid else None

    def regions_matching(self, keys: list[str]) -> list[Region]:
        """Regions whose id or kind is in `keys`."""
        ks = set(keys)
        return [r for r in self.regions if r.id in ks or r.kind in ks]

    def grid_shape(self) -> tuple[int, int]:
        """(rows, cols) of the height grid: `terrain.resolution` samples along the longest side."""
        w, h = self.size
        n = self.terrain.resolution
        if w >= h:
            return max(2, round((n - 1) * h / w) + 1), n
        return n, max(2, round((n - 1) * w / h) + 1)

    def to_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), ensure_ascii=False, indent=1)


def parse(data: str | bytes | dict[str, Any]) -> MapDoc:
    """Reads a map document (JSON text or dict). Raises ValueError with a readable message."""
    if isinstance(data, (str, bytes)):
        data = json.loads(data)
    if not isinstance(data, dict):
        raise ValueError("a map document is a JSON object")
    fmt = data.get("format", FORMAT)
    if fmt != FORMAT:
        raise ValueError(f"unsupported map format: {fmt} (expected {FORMAT})")
    return MapDoc.model_validate(data)
