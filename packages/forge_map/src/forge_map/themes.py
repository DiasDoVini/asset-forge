"""Theme presets: the look of a map, independent of its layout. A theme gives materials by role, the render lighting,
scatter items by role, names for object kinds and prompts to generate the matching assets with the project style.

Layout templates (templates.py) ask for roles ("ground", "lane", "jungle"...) and the theme answers.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .doc import Look, Material, MaterialRule, ScatterItem, Team


@dataclass
class Theme:
    id: str
    title: str
    description: str
    prompt: str                                       # what the place is, for AI prompts
    materials: dict[str, Material]                    # role -> material (id = role)
    look: Look
    scatter: dict[str, list[ScatterItem]]             # role -> items
    names: dict[str, str] = field(default_factory=dict)     # kind or role -> display name
    asset_prompts: dict[str, str] = field(default_factory=dict)  # kind -> what to generate
    teams: list[Team] = field(default_factory=list)

    def material(self, role: str) -> Material:
        m = self.materials.get(role) or self.materials["ground"]
        return m.model_copy(update={"id": role})

    def items(self, role: str) -> list[ScatterItem]:
        return [i.model_copy() for i in self.scatter.get(role, [])]

    def name(self, key: str, default: str) -> str:
        return self.names.get(key, default)

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "description": self.description, "prompt": self.prompt,
                "materials": {k: m.model_dump(mode="json") for k, m in self.materials.items()},
                "look": self.look.model_dump(mode="json"), "names": self.names,
                "asset_prompts": self.asset_prompts, "teams": [t.model_dump(mode="json") for t in self.teams],
                "scatter": {k: [i.model_dump(mode="json") for i in v] for k, v in self.scatter.items()}}


def _m(preset: str, color: str | None = None, color2: str | None = None, tiling: float = 4.0, name: str = "",
       prompt: str = "", rule: MaterialRule | None = None, roughness: float = 0.8) -> Material:
    return Material(id=preset, name=name, preset=preset, color=color, color2=color2, tiling=tiling, prompt=prompt,
                    rule=rule, roughness=roughness)


def _i(kind: str, weight: float = 1.0, smin: float = 0.8, smax: float = 1.2) -> ScatterItem:
    return ScatterItem(kind=kind, weight=weight, scale_min=smin, scale_max=smax)


GOTHIC = Theme(
    id="gothic_victorian",
    title="Gothic Victorian Europe",
    description="Foggy dusk in a gothic Victorian city edge: wet cobblestone, gas lamps, wrought iron, graveyards, "
                "dead oaks and a black river.",
    prompt="gothic Victorian Europe at dusk, wet cobblestone streets, gas lamps, wrought iron fences, gothic "
           "cathedrals and graveyards, foggy black river",
    materials={
        "ground": _m("grass", "#3e4a36", "#232b20", 5, "Dark moss grass", "dark wet moss grass with dead leaves"),
        "ground2": _m("mud", "#3b3129", "#221b16", 6, "Mud", "dark muddy soil with puddles",
                      MaterialRule(noise=0.55, coverage=0.75)),
        "lane": _m("cobblestone", "#6c6964", "#23211f", 3, "Wet cobblestone", "wet dark Victorian cobblestone street"),
        "road": _m("cobblestone", "#5f5b56", "#201e1c", 3, "Cobblestone"),
        "trail": _m("dirt", "#4a3a2c", "#2c2219", 4, "Trodden earth", "trodden dark earth path"),
        "plaza": _m("flagstone", "#7a746c", "#2b2826", 6, "Cathedral flagstone", "large worn gothic flagstone tiles"),
        "jungle": _m("leaves", "#5a4128", "#2b2219", 5, "Graveyard soil", "graveyard soil with fallen dead leaves"),
        "rock": _m("rock", "#5e5b58", "#34312f", 8, "Slate rock", "dark slate rock",
                   MaterialRule(slope_min=28, coverage=0.9, noise=0.2)),
        "pit": _m("marble", "#5b5560", "#29252b", 6, "Black marble", "cracked black marble floor with runes"),
        "riverbed": _m("gravel", "#4a4a48", "#262624", 3, "River gravel"),
        "sand": _m("mud", "#4f4336", "#2d251d", 5, "Bank mud"),
        "snow": _m("snow", "#c9ced6", "#9aa4b2", 6, "Grey snow"),
    },
    look=Look(tint="#c6cde4", ambient=0.9, glow=1.35, vignette=0.38, water_color="#25343c", relief=1.2,
              colors={"tree": "#2a4433", "bush": "#2f4430", "dead_tree": "#4a3d33", "grave": "#9c9890",
                      "statue": "#bdb8b0", "rock": "#5c5a58", "cliff": "#45423f", "ruin": "#7a7068"}),
    scatter={
        "forest": [_i("dead_tree", 3, 0.8, 1.3), _i("tree", 2, 0.9, 1.3)],
        "jungle": [_i("dead_tree", 4, 0.8, 1.3), _i("tree", 3, 0.9, 1.4), _i("bush", 1)],
        "jungle_decor": [_i("grave", 5, 0.8, 1.1), _i("statue", 0.6), _i("rock", 1.5)],
        "jungle_landmark": [_i("ruin", 1, 0.9, 1.4), _i("cliff", 1, 0.8, 1.3)],
        "lane_edge": [_i("lamp", 1, 1.0, 1.0)],
        "fence": [_i("fence", 1, 1.0, 1.0)],
        "riverbank": [_i("rock", 2, 0.5, 1.0), _i("bush", 2, 0.6, 1.0)],
        "base_decor": [_i("statue", 1, 1.0, 1.3), _i("brazier", 1.2, 1.0, 1.0)],
        "brush": [_i("bush", 1, 0.9, 1.3)],
        "open": [_i("rock", 1, 0.5, 1.0), _i("flowers", 0.5)],
        "town": [_i("crate", 1), _i("lamp", 0.8, 1.0, 1.0)],
    },
    names={"core": "Reliquary Nexus", "tower": "Spire Tower", "inhibitor": "Alchemical Seal", "spawn": "Sanctuary",
           "shop": "Apothecary", "buff_a": "Spectral Lamplighter", "buff_b": "Crimson Count",
           "camp_1": "Ghoul Pack", "camp_2": "Gargoyle Roost", "camp_3": "Raven Swarm", "camp_4": "Clockwork Golems",
           "objective_a": "Abomination of the Belfry", "objective_b": "Thames Wyrm",
           "river_spirit": "Will-o'-the-wisp", "artifact": "Alchemist's Relic", "ward_spot": "Seance Candle"},
    asset_prompts={
        "core": "gothic cathedral reliquary crystal nexus on a stone dais, stained glass and wrought iron",
        "tower": "slender gothic stone spire defense tower with a glowing lantern top and iron gargoyles",
        "inhibitor": "alchemical seal obelisk with brass rings and a glowing rune core",
        "spawn": "circular sanctuary platform with gothic arches and candles",
        "shop": "Victorian apothecary stall with bottles and a striped awning",
        "camp": "pack of ghouls in tattered Victorian clothes",
        "buff_camp": "towering spectral lamplighter wraith",
        "objective": "monstrous belfry abomination made of bells and stone",
        "river_spirit": "small glowing will-o'-the-wisp spirit",
        "artifact": "alchemist relic: brass reliquary with a glowing vial",
        "tree": "gnarled dark yew tree, top-down game prop",
        "dead_tree": "dead twisted oak tree without leaves",
        "grave": "weathered gothic gravestone",
        "lamp": "Victorian cast iron gas street lamp",
        "statue": "weeping angel stone statue",
        "ruin": "ruined gothic mausoleum",
        "fence": "wrought iron fence segment with spikes",
        "brazier": "iron brazier with fire",
        "rock": "dark slate boulder",
        "bush": "dark thorny hedge bush",
        "cliff": "jagged dark slate cliff rock",
    },
    teams=[Team(id="order", name="Order of the Lamp", color="#5b8def"),
           Team(id="court", name="Crimson Court", color="#d9434f")],
)

VERDANT = Theme(
    id="verdant_fantasy",
    title="Verdant fantasy",
    description="Bright high-fantasy meadows, forests, sandy paths and clear blue water.",
    prompt="bright high fantasy meadows and forests, sunny, ancient elven ruins",
    materials={
        "ground": _m("grass", "#5c9a40", "#3a6a2a", 5, "Meadow"),
        "ground2": _m("moss", "#4c7a33", "#2f4f22", 6, "Moss", rule=MaterialRule(noise=0.6, coverage=0.6)),
        "lane": _m("flagstone", "#b9ab8e", "#6b604d", 4, "Old flagstone"),
        "road": _m("dirt", "#9a7a52", "#6b5236", 4, "Dirt road"),
        "trail": _m("dirt", "#8a6c48", "#5e4a31", 4, "Trail"),
        "plaza": _m("marble", "#e4ddd0", "#a49c8e", 6, "Marble"),
        "jungle": _m("leaves", "#5e7a2e", "#3d3020", 5, "Forest floor"),
        "rock": _m("rock", "#8e8a82", "#5e5a54", 8, "Granite", rule=MaterialRule(slope_min=30, coverage=0.9, noise=0.2)),
        "pit": _m("flagstone", "#9a8f7e", "#4f483f", 5, "Ancient stone"),
        "riverbed": _m("gravel", "#9b917f", "#6a6255", 3, "Pebbles"),
        "sand": _m("sand", None, None, 5, "Sand", rule=MaterialRule(height_max=0.2, coverage=1.0, noise=0.2)),
        "snow": _m("snow", None, None, 6, "Snow", rule=MaterialRule(height_min=0.78, coverage=1.0, noise=0.3)),
    },
    look=Look(tint="#ffffff", ambient=1.0, glow=0.6, vignette=0.2, water_color="#2f7aa0"),
    scatter={
        "forest": [_i("tree", 4, 0.8, 1.4), _i("bush", 1)],
        "jungle": [_i("tree", 5, 0.8, 1.4), _i("bush", 2)],
        "jungle_decor": [_i("rock", 2), _i("flowers", 3)],
        "jungle_landmark": [_i("ruin", 1), _i("cliff", 1)],
        "lane_edge": [_i("lamp", 1, 1, 1)],
        "fence": [_i("fence", 1, 1, 1)],
        "riverbank": [_i("rock", 2, 0.5, 1.0), _i("bush", 2, 0.6, 1.0), _i("flowers", 1)],
        "base_decor": [_i("statue", 1), _i("brazier", 1)],
        "brush": [_i("bush", 1, 0.9, 1.3)],
        "open": [_i("flowers", 3), _i("rock", 1, 0.5, 1.0), _i("bush", 1)],
        "town": [_i("crate", 1), _i("lamp", 0.5, 1, 1)],
    },
    names={"core": "Heart Tree", "tower": "Guardian Tower", "inhibitor": "Rune Stone", "objective_a": "Ancient Drake",
           "objective_b": "Forest Titan"},
    asset_prompts={"tree": "lush round oak tree", "tower": "white stone guardian tower with a blue crystal"},
    teams=[Team(id="blue", name="Blue", color="#3b82f6"), Team(id="red", name="Red", color="#ef4444")],
)

DESERT = Theme(
    id="arid_desert",
    title="Arid desert",
    description="Sun-baked dunes, sandstone ruins, oases and dry canyons.",
    prompt="sun-baked desert with sandstone ruins and oases",
    materials={
        "ground": _m("sand", "#d6b97f", "#b8945a", 6, "Sand"),
        "ground2": _m("dirt", "#b07a4a", "#7a5232", 6, "Red earth", rule=MaterialRule(noise=0.6, coverage=0.7)),
        "lane": _m("flagstone", "#c9a06a", "#7a5a3a", 4, "Sandstone"),
        "road": _m("dirt", "#a8814f", "#7a5a36", 4, "Packed earth"),
        "trail": _m("dirt", "#a8814f", "#7a5a36", 4, "Trail"),
        "plaza": _m("bricks", "#c48a5a", "#6b4a33", 4, "Clay bricks"),
        "jungle": _m("gravel", "#a08860", "#6f5a3c", 4, "Scrubland"),
        "rock": _m("rock", "#b07a52", "#7a4f34", 8, "Canyon rock", rule=MaterialRule(slope_min=25, coverage=0.95)),
        "pit": _m("flagstone", "#a87850", "#5c3f2a", 5, "Temple floor"),
        "riverbed": _m("mud", "#6b5a3a", "#45391f", 4, "Wet mud"),
        "sand": _m("sand", None, None, 5, "Sand"),
        "snow": _m("sand", "#efe0bf", "#d8c49a", 6, "Pale sand"),
    },
    look=Look(tint="#fff4e0", ambient=1.05, glow=0.5, vignette=0.25, water_color="#2f8a96"),
    scatter={
        "forest": [_i("tree", 1, 0.8, 1.2), _i("bush", 2)],
        "jungle": [_i("bush", 3), _i("rock", 2), _i("tree", 1)],
        "jungle_decor": [_i("rock", 2), _i("crate", 0.5)],
        "jungle_landmark": [_i("ruin", 1), _i("cliff", 2)],
        "lane_edge": [_i("brazier", 1, 1, 1)],
        "fence": [_i("fence", 1, 1, 1)],
        "riverbank": [_i("bush", 3), _i("tree", 1)],
        "base_decor": [_i("statue", 1), _i("brazier", 1)],
        "brush": [_i("bush", 1)],
        "open": [_i("rock", 1, 0.5, 1.2), _i("bush", 0.5)],
        "town": [_i("crate", 1)],
    },
    teams=[Team(id="sun", name="Sun", color="#f59e0b"), Team(id="moon", name="Moon", color="#8b5cf6")],
)

FROZEN = Theme(
    id="frozen_north",
    title="Frozen north",
    description="Snowfields, pine forests, frozen lakes and grey rock.",
    prompt="frozen northern land with snowy pine forests and frozen lakes",
    materials={
        "ground": _m("snow", None, None, 6, "Snow"),
        "ground2": _m("gravel", "#9aa3ad", "#6b737c", 4, "Frozen gravel", rule=MaterialRule(noise=0.65, coverage=0.6)),
        "lane": _m("cobblestone", "#8f979f", "#4b5158", 3, "Icy stone"),
        "road": _m("dirt", "#7f746a", "#544c45", 4, "Slush road"),
        "trail": _m("dirt", "#9a9088", "#6d655e", 4, "Trail"),
        "plaza": _m("flagstone", "#a6adb5", "#5e646b", 6, "Granite slabs"),
        "jungle": _m("snow", "#dfe6ee", "#b5c2d0", 5, "Deep snow"),
        "rock": _m("rock", "#6e747a", "#45494e", 8, "Grey rock", rule=MaterialRule(slope_min=26, coverage=0.95)),
        "pit": _m("marble", "#b8d6e8", "#6d8ea3", 5, "Ice"),
        "riverbed": _m("gravel", "#7d868f", "#50575e", 3, "Stones"),
        "sand": _m("gravel", "#8d959d", "#5c636a", 4, "Shore"),
        "snow": _m("snow", None, None, 6, "Snow"),
    },
    look=Look(tint="#e8f0ff", ambient=1.0, glow=0.8, vignette=0.25, water_color="#5f8fa8"),
    scatter={
        "forest": [_i("tree", 4, 0.8, 1.3), _i("rock", 1)],
        "jungle": [_i("tree", 5, 0.8, 1.4), _i("rock", 1)],
        "jungle_decor": [_i("rock", 2), _i("statue", 0.3)],
        "jungle_landmark": [_i("ruin", 1), _i("cliff", 2)],
        "lane_edge": [_i("brazier", 1, 1, 1)],
        "fence": [_i("fence", 1, 1, 1)],
        "riverbank": [_i("rock", 2, 0.5, 1.0)],
        "base_decor": [_i("statue", 1), _i("brazier", 1)],
        "brush": [_i("bush", 1)],
        "open": [_i("rock", 1, 0.5, 1.0)],
        "town": [_i("crate", 1)],
    },
    teams=[Team(id="frost", name="Frost", color="#38bdf8"), Team(id="ember", name="Ember", color="#f97316")],
)

THEMES: dict[str, Theme] = {t.id: t for t in (GOTHIC, VERDANT, DESERT, FROZEN)}


def theme(tid: str | None) -> Theme:
    return THEMES.get(tid or "") or VERDANT
