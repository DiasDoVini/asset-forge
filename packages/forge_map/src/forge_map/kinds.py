"""Kinds of map objects: footprint, placeholder shape and how they are drawn from above.

A kind is only a hint: any string works, unknown kinds behave like "prop". Engine exporters build placeholders
(box/cylinder/cone/sphere) with `size` (width, height in meters) for objects without an asset.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

Shape = Literal["box", "cylinder", "cone", "sphere"]
Icon = Literal["tower", "inhibitor", "core", "spawn", "camp", "objective", "artifact", "tree", "rock", "grave",
               "lamp", "bush", "building", "statue", "fence", "crate", "dot", "brazier", "ruin", "jump_pad", "portal",
               "heal"]


@dataclass(frozen=True)
class Kind:
    id: str
    title: str
    category: str               # structure, objective, camp, spawn, artifact, vegetation, rock, decor, light, building,
                                # gameplay
    radius: float               # footprint radius in meters
    height: float               # placeholder height in meters
    shape: Shape
    icon: Icon
    color: str                  # neutral color (team objects use the team color)
    blocks: bool = True         # blocks movement (validation and nav hints)

    def to_dict(self) -> dict:
        return asdict(self)


KINDS: dict[str, Kind] = {k.id: k for k in [
    # MOBA structures
    Kind("tower", "Tower", "structure", 2.2, 9.0, "cylinder", "tower", "#9ca3af"),
    Kind("inhibitor", "Inhibitor", "structure", 2.0, 4.0, "box", "inhibitor", "#a78bfa"),
    Kind("core", "Core / nexus", "structure", 4.5, 10.0, "cone", "core", "#f0abfc"),
    Kind("spawn", "Spawn platform", "spawn", 6.0, 0.5, "cylinder", "spawn", "#93c5fd", blocks=False),
    Kind("shop", "Shop", "building", 2.0, 4.0, "box", "building", "#fbbf24"),
    # neutral content
    Kind("camp", "Jungle camp", "camp", 3.0, 2.0, "sphere", "camp", "#f59e0b", blocks=False),
    Kind("buff_camp", "Buff camp", "camp", 3.5, 3.0, "sphere", "camp", "#ef4444", blocks=False),
    Kind("objective", "Neutral objective", "objective", 6.0, 6.0, "sphere", "objective", "#e879f9", blocks=False),
    Kind("river_spirit", "River spirit", "objective", 2.0, 1.5, "sphere", "objective", "#67e8f9", blocks=False),
    Kind("artifact", "Artifact / relic", "artifact", 1.4, 2.0, "cone", "artifact", "#fde047", blocks=False),
    Kind("ward_spot", "Vision spot", "artifact", 1.0, 1.0, "cone", "artifact", "#a3e635", blocks=False),
    # gameplay devices
    Kind("jump_pad", "Jump pad", "gameplay", 2.0, 0.4, "cylinder", "jump_pad", "#22d3ee", blocks=False),
    Kind("portal", "Portal", "gameplay", 2.0, 4.0, "cylinder", "portal", "#8b5cf6", blocks=False),
    Kind("heal", "Healing fountain", "gameplay", 1.8, 1.5, "cylinder", "heal", "#4ade80", blocks=False),
    # battle royale
    Kind("loot", "Loot crate", "gameplay", 0.7, 0.9, "box", "crate", "#f59e0b", blocks=False),
    Kind("vehicle", "Vehicle", "gameplay", 2.2, 1.8, "box", "crate", "#38bdf8"),
    Kind("supply_drop", "Supply drop", "gameplay", 1.6, 2.2, "box", "crate", "#f43f5e", blocks=False),
    Kind("landing", "Landing point", "spawn", 5.0, 0.2, "cylinder", "spawn", "#a5f3fc", blocks=False),
    # other kinds of games
    Kind("checkpoint", "Checkpoint", "gameplay", 5.0, 5.0, "box", "fence", "#facc15", blocks=False),
    Kind("flag", "Flag", "gameplay", 0.8, 4.0, "cylinder", "artifact", "#f43f5e", blocks=False),
    Kind("capture_point", "Capture point", "objective", 5.0, 0.3, "cylinder", "spawn", "#fde68a", blocks=False),
    Kind("enemy_spawn", "Enemy spawn", "spawn", 2.0, 3.0, "cylinder", "portal", "#ef4444", blocks=False),
    Kind("build_spot", "Tower building spot", "gameplay", 1.8, 0.4, "cylinder", "spawn", "#a3e635", blocks=False),
    Kind("pickup", "Weapon or item pickup", "gameplay", 0.6, 1.2, "box", "crate", "#fb7185", blocks=False),
    Kind("extraction", "Extraction point", "objective", 4.0, 3.0, "cylinder", "heal", "#34d399", blocks=False),
    Kind("ore", "Ore / resource", "gameplay", 1.4, 1.6, "sphere", "rock", "#60a5fa"),
    # VR
    Kind("teleport_anchor", "Teleport anchor (VR)", "gameplay", 0.8, 0.15, "cylinder", "heal", "#22d3ee", blocks=False),
    Kind("climb_wall", "Climbing wall (VR)", "gameplay", 2.0, 4.0, "box", "fence", "#f97316"),
    Kind("target", "Shooting target", "gameplay", 0.6, 1.8, "box", "artifact", "#f87171", blocks=False),
    # environment
    Kind("tree", "Tree", "vegetation", 2.4, 8.0, "cone", "tree", "#2f5d34"),
    Kind("dead_tree", "Dead tree", "vegetation", 1.8, 7.0, "cone", "tree", "#5b4a3a"),
    Kind("bush", "Bush / brush", "vegetation", 1.4, 1.2, "sphere", "bush", "#3f6b3a", blocks=False),
    Kind("flowers", "Flowers", "vegetation", 0.8, 0.4, "sphere", "dot", "#c084fc", blocks=False),
    Kind("rock", "Rock", "rock", 1.6, 1.5, "sphere", "rock", "#78716c"),
    Kind("cliff", "Cliff rock", "rock", 3.5, 5.0, "box", "rock", "#57534e"),
    Kind("grave", "Gravestone", "decor", 0.6, 1.2, "box", "grave", "#a8a29e"),
    Kind("statue", "Statue", "decor", 1.2, 3.5, "cylinder", "statue", "#d6d3d1"),
    Kind("fence", "Fence segment", "decor", 1.2, 1.4, "box", "fence", "#3f3f46"),
    Kind("dummy", "Dummy / mannequin", "decor", 0.6, 1.8, "cylinder", "statue", "#e8a33d"),
    Kind("crate", "Crate / barrel", "decor", 0.7, 1.0, "box", "crate", "#a16207"),
    Kind("ruin", "Ruin", "building", 3.0, 4.0, "box", "ruin", "#8b8178"),
    Kind("building", "Building", "building", 5.0, 8.0, "box", "building", "#8b5e3c"),
    Kind("lamp", "Lamp post", "light", 0.4, 4.0, "cylinder", "lamp", "#fcd34d"),
    Kind("brazier", "Brazier / fire", "light", 0.8, 1.5, "cylinder", "brazier", "#fb923c"),
    Kind("prop", "Prop", "decor", 1.0, 1.0, "box", "dot", "#a3a3a3"),
]}


def kind(kid: str | None) -> Kind:
    return KINDS.get(kid or "prop") or KINDS["prop"]
