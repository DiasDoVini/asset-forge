"""Collections that match visually, so that a game keeps one art style. Each one also describes its look in words: the
user can make it the style of the project, and what is generated with AI for the gaps comes out close to it."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .model import Query

PH, ACG, KK = "polyhaven", "ambientcg", "kaykit"
_LOW = ("stylized low-poly game asset, simple chunky shapes, flat gradient colors, no photo textures, soft bevels, "
        "clean silhouette")
_REAL = "photo-realistic game asset, natural materials, PBR textures, realistic proportions and wear"


@dataclass(frozen=True)
class Collection:
    id: str
    title: str
    description: str
    style: str
    style_prompt: str
    parts: tuple[tuple[str, Query], ...]
    cover: str                          # item whose picture represents it

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "description": self.description, "style": self.style,
                "style_prompt": self.style_prompt, "cover": f"/api/library/thumb/{self.cover}",
                "sources": sorted({p for p, _ in self.parts})}


def _packs(*ids: str) -> tuple[tuple[str, Query], ...]:
    return tuple((KK, Query(group=i)) for i in ids)


COLLECTIONS: dict[str, Collection] = {c.id: c for c in [
    Collection("lowpoly-fantasy", "Low-poly fantasy", "Village, dungeon, heroes and skeletons by the same artist: one palette, "
               "one level of detail.", "lowpoly", f"{_LOW}, medieval fantasy", _packs("medieval", "dungeon", "adventurers", "skeletons"), "kaykit:dungeon"),
    Collection("lowpoly-horror", "Low-poly horror", "Graveyard, crypts, dungeon and undead with the same look.", "lowpoly",
               f"{_LOW}, spooky autumn night mood", _packs("halloween", "skeletons", "dungeon"), "kaykit:halloween"),
    Collection("lowpoly-scifi", "Low-poly sci-fi", "Space base and grey-box pieces for a colony or a prototype.", "lowpoly",
               f"{_LOW}, science fiction space colony", _packs("space", "prototype"), "kaykit:space"),
    Collection("lowpoly-city", "Low-poly city and interiors", "Streets, houses, furniture and kitchens that fit together.", "lowpoly",
               f"{_LOW}, cozy modern city", _packs("city", "furniture", "restaurant"), "kaykit:city"),
    Collection("realistic-forest", "Realistic forest", "Trees, ferns, trunks, mossy rocks and ground scanned from nature.", "realistic",
               f"{_REAL}, temperate forest, moss and damp ground",
               ((PH, Query(group="pine_forest")), (PH, Query(group="verdant_trail")),
                (ACG, Query(text="forest", type="material"))), "polyhaven:fir_tree_01"),
    Collection("realistic-coast", "Realistic coast and pirates", "Pier, crates, cannons, coastal rocks and sand.", "realistic",
               f"{_REAL}, old wooden harbor, sea-worn wood and rope",
               ((PH, Query(group="smugglers_cove")), (PH, Query(group="project_lighthouse"))), "polyhaven:cannon_01"),
    Collection("realistic-desert", "Realistic desert", "Rocks, cliffs, dry plants and ground of the Namaqualand region.", "realistic",
               f"{_REAL}, arid rocky desert, warm sunlight",
               ((PH, Query(group="namaqualand")), (ACG, Query(text="sand", type="material"))), "polyhaven:namaqualand_boulder_02"),
    Collection("realistic-urban", "Realistic industrial and urban", "Alley, workshop, tools, brick and concrete.", "realistic",
               f"{_REAL}, worn industrial district, brick, rust and concrete",
               ((PH, Query(group="hidden_alley")), (PH, Query(group="the_shed")),
                (ACG, Query(text="concrete", type="material"))), "polyhaven:Barrel_01"),
    Collection("realistic-medieval", "Realistic medieval", "Weapons, wooden furniture, barrels, castle walls and cobblestone.", "realistic",
               f"{_REAL}, medieval castle, aged oak, iron and stone",
               ((PH, Query(type="model", ids=("antique_estoc", "kite_shield", "ornate_medieval_dagger", "ornate_medieval_mace",
                                              "ornate_war_hammer", "wooden_axe", "wooden_axe_02", "wooden_axe_03", "wooden_barrels_01",
                                              "wooden_bucket_01", "wooden_bucket_02", "wooden_candlestick", "wooden_crate_01", "wooden_crate_02",
                                              "wooden_lantern_01", "wooden_stool_01", "wooden_table_02", "wooden_ladder", "gothic_statue"))),
                (PH, Query(type="material", ids=("castle_brick_01", "castle_brick_07", "castle_brick_broken_06", "castle_wall_slates",
                                                 "medieval_blocks_02", "medieval_blocks_03", "medieval_blocks_05", "medieval_red_brick",
                                                 "medieval_wall_01", "medieval_wall_02", "medieval_wood", "mossy_cobblestone",
                                                 "cobblestone_floor_04", "cobblestone_square")))), "polyhaven:kite_shield"),
]}
