"""Asset specifications (canvas, pivot, safe area, outline, palette) and palette sets.

Coordinate convention (same as Unity's `.meta`): pivot and safe area in px from the **bottom left**
corner. A pivot (x, y) is a grid point (pixel corner); pixel (x, y) occupies the
square [x, x+1] x [y, y+1]. The `*_rows()` functions convert to image rows (top = 0).

Per-project configuration (project.yaml):

    pixel:
      palette:                      # or "palette: team/art/paletas.json" (path relative to the project)
        core: ["#0b0a12", ...]
        groups:
          personagem/chest: {cores: ["#7e1a2f", ...]}   # also accepts a plain list
      specs:
        torso: {safe_area: [2, 0, 12, 16]}            # overrides fields of a preset
        sword: {kind: weapon, canvas: [8, 30], pivot: [4, 30], outline: required}  # new spec
"""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from forge_core.i18n import tr

OUTLINE_COLOR = "#0b0a12"
_HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")

Kind = Literal["part", "tile", "icon", "enemy", "ui", "fx", "weapon", "wall", "bg", "npc"]
# block shapes (spec-blocos-11px.md §3): full, slope "\" and "/", peak/roof and half block
Shape = Literal["full", "slope_down", "slope_up", "peak", "half"]
SHAPES: tuple[str, ...] = ("full", "slope_down", "slope_up", "peak", "half")


def norm_hex(c: str) -> str:
    """'#ABCDEF' / 'abcdef' -> '#abcdef'. Raises ValueError for an invalid format."""
    m = _HEX.match(str(c).strip())
    if not m:
        raise ValueError(tr("invalid color: {c!r} (use #rrggbb)", c=c))
    return "#" + m.group(1).lower()


# ---------------------------------------------------------------- palette

class PaletteSet(BaseModel):
    """Locked palette: core colors + named groups (personagem/chest, tile/stone, ...)."""

    model_config = ConfigDict(extra="forbid")

    core: list[str] = Field(default_factory=list)
    groups: dict[str, list[str]] = Field(default_factory=dict)
    # True when the project did not declare a palette (only the outline color): the palette check is ignored
    fallback: bool = False

    @field_validator("core")
    @classmethod
    def _core(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(norm_hex(c) for c in v))

    @field_validator("groups")
    @classmethod
    def _groups(cls, v: dict[str, list[str]]) -> dict[str, list[str]]:
        return {k: list(dict.fromkeys(norm_hex(c) for c in cs)) for k, cs in v.items()}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "PaletteSet":
        """Accepts the paletas.json format: {core: [...], groups: {name: {cores: [...]}}} (or plain lists)."""
        groups: dict[str, list[str]] = {}
        for name, g in (d.get("groups") or {}).items():
            if isinstance(g, dict):
                groups[name] = list(g.get("cores") or g.get("colors") or [])
            else:
                groups[name] = list(g or [])
        return cls(core=list(d.get("core") or []), groups=groups, fallback=bool(d.get("fallback", False)))

    @classmethod
    def only_outline(cls, color: str = OUTLINE_COLOR) -> "PaletteSet":
        return cls(core=[color], fallback=True)

    def allowed(self, group: str | None = None) -> set[str]:
        """Core ∪ group colors (group=None: core only). Unknown group raises KeyError.
        Composite group "a+b" = union of approved groups (new enemy whose own group has not been
        approved yet: uses the closest groups, e.g. "inimigo/esqueleto+personagem/legs")."""
        out = set(self.core)
        if group:
            names = [group] if group in self.groups else [g.strip() for g in group.split("+") if g.strip()]
            for g in names:
                if g not in self.groups:
                    raise KeyError(tr("unknown palette group: {g!r}. Available: {groups}", g=g, groups=sorted(self.groups)))
                out |= set(self.groups[g])
        return out


# ---------------------------------------------------------------- spec

class AssetSpec(BaseModel):
    """Rules for an asset type. Everything in px; pivot and safe area with origin at the bottom-left corner."""

    model_config = ConfigDict(extra="forbid")

    name: str
    kind: Kind = "part"
    canvas: tuple[int, int]                                   # (width, height)
    pivot: tuple[float, float] | None = None                  # (x, y) from the bottom-left corner
    safe_area: tuple[int, int, int, int] | None = None        # (x, y, w, h), bottom-left origin
    outline: Literal["required", "none", "optional"] = "optional"
    outline_color: str = OUTLINE_COLOR
    # does the canvas edge count as "outside" for the outline? (False: open joints at the pivot, like the neck)
    outline_edges: bool = False
    alpha: Literal["binary", "allow", "translucent"] = "binary"
    # alpha="translucent" (water, acceptance §8): no 100% transparent pixel, alpha within alpha_range and at most
    # alpha_levels distinct values
    alpha_range: tuple[int, int] = (160, 192)
    alpha_levels: int = 4
    palette_group: str | None = None
    max_colors: int | None = None
    tileable: bool = False
    tile_axes: Literal["both", "x", "y"] = "both"
    tile_tolerance: float = Field(1.5, description="seam ≤ tolerance × mean difference between inner columns")
    opaque: bool = False                                      # no transparent pixel at all (solid tiles)
    coverage: tuple[int, int] | None = None                   # largest dimension of the object (min, max), icons
    min_island: int = 2
    island_connectivity: Literal[4, 8] = 8
    sparkle_colors: list[str] = Field(default_factory=list)   # declared highlights: islands of only these colors pass
    anchor: Literal["bottom", "top", "center", "floor", "none"] = "center"   # fit rule for the fit
    anchor_x: Literal["center", "left", "right"] = "center"
    check_anchor: bool = False                                # validate that an opaque pixel is within ≤ tolerance of the pivot
    anchor_tolerance: int = 1
    name_pattern: str | None = None
    # color by material (copper, iron, soul, wood, leather; other names have no rule) and color tags
    # (danger, blood, castle, vania, life unlock crimson; soul, reward, noble, fire, light unlock gold).
    # The `material`/`tags` parameters of validate() take precedence / are added to these.
    material: str | None = None
    tags: list[str] = Field(default_factory=list)
    # 9-slice (UI): margins (L, B, R, T) as in Unity's Border; validate() runs check_nine_slice
    nine_slice: tuple[int, int, int, int] | None = None
    # logical hitbox of the game (w, h) in px, centered on the pivot x and with its base at the pivot y (EnemyData w×h).
    # Informational only: the art shows it, the collider belongs to the code; it goes into sheet.json and the boards.
    hitbox: tuple[int, int] | None = None
    # block shape (11 px tiles): alpha 0 must form exactly the canonical mask (check_shape)
    shape: Shape | None = None
    # thickness (acceptance §7): minimum number of solid 2x2 blocks; None = 3 (the 11 px tile accepts 2)
    min_blocks: int | None = None
    description: str = ""

    @field_validator("outline_color")
    @classmethod
    def _oc(cls, v: str) -> str:
        return norm_hex(v)

    @field_validator("sparkle_colors")
    @classmethod
    def _sc(cls, v: list[str]) -> list[str]:
        return [norm_hex(c) for c in v]

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(str(t).strip().lower() for t in v if str(t).strip()))

    @field_validator("canvas")
    @classmethod
    def _canvas(cls, v: tuple[int, int]) -> tuple[int, int]:
        if v[0] < 1 or v[1] < 1 or v[0] > 4096 or v[1] > 4096:
            raise ValueError(tr("invalid canvas: {v}", v=v))
        return v

    # ---- coordinate helpers --------------------------------------
    @property
    def width(self) -> int:
        return self.canvas[0]

    @property
    def height(self) -> int:
        return self.canvas[1]

    def pivot_xy(self) -> tuple[float, float]:
        """Effective pivot (center of the canvas when not declared)."""
        return self.pivot if self.pivot is not None else (self.width / 2, self.height / 2)

    def safe_rect(self) -> tuple[int, int, int, int]:
        """Safe area (x, y, w, h) with bottom-left origin; the whole canvas when not declared."""
        return self.safe_area if self.safe_area is not None else (0, 0, self.width, self.height)

    def safe_box_rows(self) -> tuple[int, int, int, int]:
        """Safe area in image coordinates: (x0, row0, x1, row1) exclusive, row 0 = top."""
        x, y, w, h = self.safe_rect()
        return x, self.height - (y + h), x + w, self.height - y

    def resolved_name_pattern(self) -> str | None:
        return self.name_pattern if self.name_pattern is not None else NAME_PATTERNS.get(self.kind)


# name patterns by type (acceptance §2): type_biome_name_vNN.png, part_<set>_<part>[_L|_R]_vNN.png
NAME_PATTERNS: dict[str, str] = {
    "part": r"^part_[a-z0-9]+(?:_[a-z0-9]+)+?(?:_[LR])?_v\d{2}\.png$",
    "tile": r"^tile_[a-z0-9]+_[a-z0-9]+(?:_[a-z0-9]+)*_v\d{2}\.png$",
    "wall": r"^wall_[a-z0-9]+_[a-z0-9]+(?:_[a-z0-9]+)*_v\d{2}\.png$",
    # enemy_<biome>_<name>_vNN[_<pose>][_hit] (_hit is the white silhouette of the damage flash)
    "enemy": r"^enemy_[a-z0-9]+_[a-z0-9]+_v\d{2}(?:_[a-z0-9]+)?(?:_hit)?\.png$",
    "icon": r"^icon_[a-z0-9]+(?:_[a-z0-9]+)*_v\d{2}\.png$",
    "weapon": r"^(?:weapon|tool)_[a-z0-9]+(?:_[a-z0-9]+)*_v\d{2}\.png$",   # tool_: tools (pickaxe)
    "ui": r"^ui_[a-z0-9]+(?:_[a-z0-9]+)*_v\d{2}\.png$",
    # fx_<name>_vNN[_<frame>][_hit] (_hit is the white silhouette, as with enemies: dash echo)
    "fx": r"^fx_[a-z0-9]+(?:_[a-z0-9]+)*_v\d{2}(?:_[a-z0-9]+)?(?:_hit)?\.png$",
    "bg": r"^bg_[a-z0-9]+_[a-z0-9]+(?:_[a-z0-9]+)*_v\d{2}\.png$",      # bg_<bioma>_<far|mid|near>_vNN
    # npc_<name>_vNN[_<frame>][_hit] (village refugees: idle/talking)
    "npc": r"^npc_[a-z0-9]+_v\d{2}(?:_[a-z0-9]+)?(?:_hit)?\.png$",
}


def _part(name: str, canvas, pivot, safe, anchor, anchor_x="center", check_anchor=True, desc="") -> dict[str, Any]:
    return dict(name=name, kind="part", canvas=canvas, pivot=pivot, safe_area=safe, outline="required",
                anchor=anchor, anchor_x=anchor_x, check_anchor=check_anchor, description=desc)


# table from guia-de-partes.md / aceite-assetforge.md (reference game, 16 PPU).
# Enemies already carry the "danger" tag (crimson = danger, attack telegraphing).
DEFAULT_SPEC_DATA: dict[str, dict[str, Any]] = {
    "head": _part("head", (20, 20), (10, 0), (2, 0, 16, 15), "bottom", desc="head: the neck ends at the pivot"),
    "hair": _part("hair", (20, 20), (10, 0), (2, 0, 16, 15), "bottom", check_anchor=False,
                  desc="hair: overlaps the head, same canvas"),
    "hat": _part("hat", (20, 20), (10, 0), (2, 0, 16, 15), "bottom", check_anchor=False,
                 desc="hat/hood: covers the head without changing the canvas"),
    "torso": _part("torso", (16, 18), (8, 0), (2, 0, 12, 16), "bottom",
                   desc="from the hips to the neck (the coat collar reaches y=15)"),
    "pelvis": _part("pelvis", (14, 8), (7, 4), (2, 0, 10, 8), "center", desc="waist and top of the legs"),
    "limb": _part("limb", (8, 12), (4, 10), (1, 2, 6, 9), "top",
                  desc="upper/lower arm, thigh, shin: 6 px segment hanging from the pivot (top)"),
    "limb_metal": _part("limb_metal", (8, 12), (4, 10), (1, 2, 7, 10), "top",
                        desc="upper arm of metal armor (pauldron): like limb, safe area 1 px larger on the right and at the top"),
    "hand": _part("hand", (8, 8), (4, 6), (2, 1, 5, 6), "top", desc="fist; weapon socket 1 px below the pivot"),
    "boot": _part("boot", (12, 12), (4, 10), (1, 0, 10, 8), "floor", check_anchor=False,
                  desc="boot: foot pointing right, sole at y=1; the shaft covers the end of the shin"),
    "cape": _part("cape", (12, 14), (9, 12), (2, 0, 9, 13), "top", anchor_x="right",
                  desc="cape: hangs from the pivot (shoulder, top right corner), falls to the left"),
    "back": _part("back", (12, 16), (8, 8), (2, 1, 6, 15), "center", desc="back item (quiver)"),
    "sword": dict(name="sword", kind="weapon", canvas=(8, 30), pivot=(4, 30), outline="required", anchor="top",
                  description="sword in hand: pivot at the grip, blade pointing down"),
    "dagger": dict(name="dagger", kind="weapon", canvas=(6, 16), pivot=(3, 16), outline="required", anchor="top",
                   description="dagger in hand: pivot at the grip"),
    "pickaxe": dict(name="pickaxe", kind="weapon", canvas=(16, 30), pivot=(8, 30), outline="required", anchor="top",
                    description="pickaxe in hand: pivot at the top of the handle"),
    "icon": dict(name="icon", kind="icon", canvas=(16, 16), pivot=(8, 8), outline="required", coverage=(11, 16),
                 max_colors=8, palette_group="icons", anchor="center", description="16x16 item icon"),
    "tile": dict(name="tile", kind="tile", canvas=(16, 16), pivot=(8, 8), outline="none", tileable=True,
                 opaque=True, max_colors=8, anchor="center", description="16x16 tileable solid tile"),
    "tile_top": dict(name="tile_top", kind="tile", canvas=(16, 16), pivot=(8, 8), outline="none", tileable=True,
                     tile_axes="x", opaque=True, max_colors=12, anchor="center",
                     description="top edge: tileable only horizontally, up to 12 colors (grass/moss + material)"),
    "tile_edge": dict(name="tile_edge", kind="tile", canvas=(16, 16), pivot=(8, 8), outline="none", tileable=False,
                      opaque=True, max_colors=12, anchor="center",
                      description="autotile variant with an exposed side (top_l, top_r, _m00.._m13): does not repeat "
                                  "on the exposed side (coherence is up to check_autotile), up to 12 colors"),
    "tile_open": dict(name="tile_open", kind="tile", canvas=(16, 16), pivot=(8, 8), outline="optional",
                      tileable=True, tile_axes="x", opaque=False, max_colors=8, anchor="center",
                      description="tile with declared transparency (platform, spike, torch, surface water)"),
    "tile_water": dict(name="tile_water", kind="tile", canvas=(16, 16), pivot=(8, 8), outline="none",
                       tileable=True, opaque=False, alpha="translucent", max_colors=8, anchor="center",
                       description="water (acceptance §8): translucent, alpha 160..192 in up to 4 levels, no empty pixel"),
    "tile_water_surface": dict(name="tile_water_surface", kind="tile", canvas=(16, 16), pivot=(8, 8),
                               outline="none", tileable=True, tile_axes="x", opaque=False, alpha="translucent",
                               max_colors=8, anchor="center",
                               description="water surface (acceptance §8): like tile_water, repeats only in x"),
    "wall": dict(name="wall", kind="wall", canvas=(16, 16), pivot=(8, 8), outline="none", tileable=True,
                 opaque=True, max_colors=8, palette_group="parede/catacumba", anchor="center",
                 description="tileable background wall, darker and with low contrast"),
    "enemy": dict(name="enemy", kind="enemy", canvas=(40, 60), pivot=(10, 0), outline="required", anchor="bottom",
                  tags=["danger"],
                  description="ground enemy (skeleton): feet on the ground"),
    # Catacomb skeleton: .meta pivot (0.25, 0) = (10, 0) px; the lowest foot touches y=0 and some opaque pixel is
    # within ≤ 1 px of the pivot in every pose. Safe area: 1 px free on the sides and top (the outline does not touch
    # the canvas edge; the attack reaches x=38).
    "enemy_skeleton": dict(name="enemy_skeleton", kind="enemy", canvas=(40, 60), pivot=(10, 0),
                           safe_area=(1, 0, 38, 59), outline="required", anchor="bottom", check_anchor=True,
                           palette_group="inimigo/esqueleto", tags=["danger"],
                           description="Catacomb skeleton 40x60: pivot (10, 0) = (0.25, 0) of the .meta, feet at "
                                       "y=0, faces right; poses by class (locomotion, attack, damage, death)"),
    "enemy_flyer":dict(name="enemy_flyer", kind="enemy", canvas=(32, 24), pivot=(16, 12), outline="required",
                        tags=["danger"],
                        anchor="center", description="flying enemy (bat): pivot at the center"),
    # enemies of the 1st wing (enemy briefing): suggested canvas and pivot,
    # EnemyData hitbox, ≤ 13 colors per frame. The inimigo/<name> groups have not been approved yet:
    # the palette_group is the union of the closest approved groups (see PROVISIONAL_ENEMY_GROUPS).
    **{k: dict(name=k, kind="enemy", canvas=cv, pivot=pv, safe_area=(1, 0, cv[0] - 2, cv[1] - 1), outline="required",
               # hound: quadruped with the body centered on the pivot (12, 0) = middle of the 24x16 hitbox; the pivot falls between
               # the paws in the gallop, so only the ground line (check_pose_set) counts as an anchor
               anchor="bottom", check_anchor=(k != "enemy_hound"), palette_group=grp, max_colors=13, tags=tg,
               hitbox=hb,
               description=desc)
       for k, cv, pv, hb, grp, tg, desc in (
           ("enemy_zombie", (40, 60), (10, 0), (12, 32), "inimigo/esqueleto+personagem/legs", ["danger"],
            "Catacomb zombie 40x60, pivot (10, 0), hitbox 12x32; gray-green flesh, rags and skeleton bone"),
           ("enemy_hound", (48, 32), (12, 0), (24, 16), "inimigo/esqueleto+personagem/back", ["danger"],
            "Catacomb hound 48x32, pivot (12, 0), hitbox 24x16; low, long body, leather and bone"),
           ("enemy_archer", (40, 60), (10, 0), (10, 32), "inimigo/esqueleto+personagem/back", ["danger"],
            "skeleton archer 40x60, pivot (10, 0), hitbox 10x32; leather hood and bow (arrow separate)"),
           ("enemy_armor", (48, 64), (12, 0), (14, 36), "personagem/gloves", ["danger"],
            "empty armor 48x64, pivot (12, 0), hitbox 14x36; darkened steel, faint crimson glow in the helm"),
           ("enemy_knight", (56, 64), (14, 0), (14, 38), "personagem/chest", ["danger", "vania", "noble"],
            "Vania knight 56x64, pivot (14, 0), hitbox 14x38; steel + crimson and gold Vania coat"),
       )},
    # enemy projectile (archer's arrow, ~8x3 + outline): bright white with a crimson tip (danger tag)
    "fx_projectile": dict(name="fx_projectile", kind="fx", canvas=(10, 5), pivot=(5, 2.5), outline="required",
                          palette_group="fx", tags=["danger"], anchor="center", max_colors=6, hitbox=(8, 3),
                          description="enemy projectile 8x3 + outline (10x5), pivot at the center; points right"),
    "crack": dict(name="crack", kind="fx", canvas=(16, 16), pivot=(8, 8), outline="optional", palette_group="fx",
                  anchor="center",
                  description="mining crack (cumulative dark core between stages; the light reflection may change; a "
                              "1 px dark core is not an outline)"),
    # attack alert (skeleton v02 acceptance, 13 Oct 2026): the "!" leaves the enemy sprite and becomes a separate
    # effect, hooked up by the game on the "preparing" frame. Core crimson (danger tag), 1 px outline.
    "fx_alert": dict(name="fx_alert", kind="fx", canvas=(5, 10), pivot=(2.5, 0), outline="required",
                     palette_group="fx", tags=["danger"], anchor="bottom",
                     description="alert \"!\" 3x8 + outline (5x10), pivot at the center of the base; the game "
                                 "positions it above the enemy's head"),
    # parallax backgrounds (delivery 6): the whole camera window (640x360 @ 16 PPU), repeats only in x,
    # no outline. The far one (sky) is opaque; the middle and near ones have binary transparency.
    "parallax": dict(name="parallax", kind="bg", canvas=(640, 360), pivot=(320, 0), outline="none", tileable=True,
                     tile_axes="x", opaque=True, max_colors=24, anchor="none",
                     description="opaque 640x360 parallax layer (the far one, with the sky), repeats horizontally"),
    "parallax_open": dict(name="parallax_open", kind="bg", canvas=(640, 360), pivot=(320, 0), outline="none",
                          tileable=True, tile_axes="x", opaque=False, max_colors=24, anchor="none",
                          description="640x360 parallax layer with binary transparency (middle/near), repeats in x"),
    # village NPCs: full 32x48 frame (2x3 tiles), pivot (16, 0) = sole on the
    # ground, faces right. Fits the player assembled by the rig (42 px tall, x −11..8 around the root)
    # with room for hat/hood and accessories. 1 px free on the sides and top (the outline does not touch).
    "npc": dict(name="npc", kind="npc", canvas=(32, 48), pivot=(16, 0), safe_area=(1, 0, 30, 47),
                outline="required", anchor="bottom", check_anchor=True, palette_group="personagem/npc",
                description="village NPC 32x48, pivot (16, 0) = sole; idle/talking poses with a stable ground"),
    "cursor": dict(name="cursor", kind="ui", canvas=(18, 18), pivot=(9, 9), outline="none", anchor="center",
                   sparkle_colors=["#ffffff"],
                   description="mining cursor 18x18, pure white (dashed ring: declared white strokes)"),
}


def _ui(name: str, canvas, border: int | None = None, outline: str = "optional", desc: str = "", **kw) -> dict[str, Any]:
    """UI piece (Vera's batch 2): palette group "ui", pivot at the center; `border` = symmetric 9-slice."""
    d = dict(name=name, kind="ui", canvas=canvas, outline=outline, palette_group="ui", anchor="center",
             description=desc, **kw)
    if border is not None:
        d["nine_slice"] = (border,) * 4
    return d


# UI, batch 2 (Vera's specification, delivery 7): 9-slices with a symmetric border, states as separate files
UI_SPEC_DATA: dict[str, dict[str, Any]] = {
    "ui_row": _ui("ui_row", (16, 16), 2, desc="9-slice menu row (normal/focus/pressed)"),
    "ui_slot_icon": _ui("ui_slot_icon", (16, 16), outline="required", max_colors=4, coverage=(9, 16),
                        desc="monochrome silhouette of an empty equipment slot"),
    "ui_heal_ring": _ui("ui_heal_ring", (22, 22), max_colors=4, desc="cooldown ring (radial Image, tinted)"),
    "ui_cooldown_fill": _ui("ui_cooldown_fill", (16, 16), opaque=True, max_colors=1,
                            desc="white square for the radial cooldown fill"),
    "ui_minimap_frame": _ui("ui_minimap_frame", (16, 16), 2, desc="9-slice minimap frame (64x40)"),
    "ui_mapcell": _ui("ui_mapcell", (6, 4), min_island=1, desc="minimap cell (with a 1 px gap on the right/bottom)"),
    "ui_mapcell_lg": _ui("ui_mapcell_lg", (12, 8), min_island=1, desc="Map screen cell"),
    "ui_room_icon": _ui("ui_room_icon", (8, 8), outline="required", max_colors=6, desc="8x8 room icon"),
    "ui_boss_frame": _ui("ui_boss_frame", (8, 8), 2, desc="9-slice frame of the boss bar (200x8)"),
    "ui_boss_poise_fill": _ui("ui_boss_poise_fill", (1, 2), opaque=True, desc="boss poise (amber, 1x2)"),
    "ui_slider": _ui("ui_slider", (8, 6), 2, desc="9-slice slider track/fill"),
    "ui_slider_knob": _ui("ui_slider_knob", (8, 12), desc="slider knob"),
    "ui_toggle": _ui("ui_toggle", (24, 12), desc="on/off switch"),
    "ui_toast": _ui("ui_toast", (16, 16), 3, desc="9-slice notice (toast)"),
    "ui_tooltip": _ui("ui_tooltip", (16, 16), 2, desc="9-slice hint (tooltip)"),
    "ui_scroll": _ui("ui_scroll", (6, 6), 2, desc="9-slice scrollbar (track/thumb)"),
    "ui_stepper": _ui("ui_stepper", (16, 16), desc="stepper −/+ button"),
    "ui_cursor_pointer": _ui("ui_cursor_pointer", (12, 12), outline="required", desc="mouse cursor (arrow/hand)"),
    "ui_divider": _ui("ui_divider", (3, 3), 1, desc="9-slice divider (line)"),
    # batch 3 (Platform mode)
    "ui_panel_stone": _ui("ui_panel_stone", (16, 16), 4, desc="9-slice stone panel (Platform mode), dark center"),
    "ui_slot_tall": _ui("ui_slot_tall", (40, 88), desc="tall hands slot (weapon), normal/focus/locked"),
    "ui_preset_tab": _ui("ui_preset_tab", (40, 40), desc="preset tab (normal/focus/active) and the \"+\""),
}
DEFAULT_SPEC_DATA.update(UI_SPEC_DATA)


def _fx_soul(name: str, canvas, pivot, outline: str = "none", sparkle: tuple[str, ...] = (), desc: str = "",
             **kw) -> dict[str, Any]:
    """Offensive soul effect (fx-almas-ofensivas.md): palette group fx/alma (outline,
    dark/medium crimson, hot core, white), soul tag (unlocks crimson), at most 6 colors, binary alpha
    (acceptance §2/§8: "translucent" is done with tones, not with alpha). `sparkle`: declared sparks (1 px islands)."""
    return dict(name=name, kind="fx", canvas=canvas, pivot=pivot, outline=outline, palette_group="fx/alma",
                tags=["soul"], max_colors=6, anchor="center", sparkle_colors=list(sparkle), description=desc, **kw)


_SPARK = ("#ffffff", "#ff8a96")
# effects of the 6 offensive souls + 3 common pieces (fx-almas-ofensivas.md). Projectiles (body
# that the player must read by its silhouette) get a 1 px outline; trails, auras and bursts do not (acceptance §2:
# effect without outline). Trails: pivot at the right tip (touches the projectile, which flies to the right).
FX_SOUL_SPEC_DATA: dict[str, dict[str, Any]] = {
    "fx_alma_conjuracao": _fx_soul("fx_alma_conjuracao", (24, 24), (12, 12), sparkle=_SPARK,
                                   desc="casting aura on the hand (grows, pulses, releases), 6 frames"),
    "fx_alma_impacto": _fx_soul("fx_alma_impacto", (32, 32), (16, 16), sparkle=_SPARK,
                                desc="crimson burst at the hit point, 5 frames"),
    "fx_alma_brasa": _fx_soul("fx_alma_brasa", (3, 3), (1.5, 1.5), min_island=1,
                              desc="loose ember: atlas of 3 sizes (1, 2 and 3 px)"),
    "fx_alma_morcego_voo": _fx_soul("fx_alma_morcego_voo", (16, 12), (8, 6), outline="required",
                                    desc="crimson bat (projectile), 3 wing-flap frames"),
    "fx_alma_morcego_rastro": _fx_soul("fx_alma_morcego_rastro", (8, 6), (8, 3), sparkle=_SPARK,
                                       desc="8 px tail behind the bat"),
    "fx_alma_flecha": _fx_soul("fx_alma_flecha", (16, 5), (8, 2.5), outline="required",
                               desc="spectral arrow 16x5 (ghost shaft and feather), 2 glow frames"),
    "fx_alma_flecha_rastro": _fx_soul("fx_alma_flecha_rastro", (24, 3), (24, 1.5),
                                      desc="line that fades out behind the arrow, 24x3"),
    "fx_alma_investida_eco": _fx_soul("fx_alma_investida_eco", (36, 40), (18, 5), outline="required",
                                      desc="crimson echo of the player in the dash pose (rig, cape at -60°); pivot = "
                                           "character root (feet)"),
    "fx_alma_investida_vento": _fx_soul("fx_alma_investida_vento", (24, 16), (12, 8),
                                        desc="3 speed lines of the charge, 3 frames in a loop"),
    "fx_alma_machado": _fx_soul("fx_alma_machado", (16, 16), (8, 8), outline="required",
                                desc="spinning double axe (projectile), 4 spin frames"),
    "fx_alma_machado_arco": _fx_soul("fx_alma_machado_arco", (32, 32), (16, 16),
                                     desc="curved trail of the axe, 4 frames"),
    "fx_alma_fatuo": _fx_soul("fx_alma_fatuo", (12, 12), (6, 6), outline="required",
                              desc="will-o'-the-wisp (homing sphere), 4 flame frames"),
    "fx_alma_fatuo_explosao": _fx_soul("fx_alma_fatuo_explosao", (48, 48), (24, 24), sparkle=_SPARK,
                                       desc="explosion with a 24 px radius (level III), 6 frames"),
    "fx_alma_corte_onda": _fx_soul("fx_alma_corte_onda", (96, 24), (48, 12), outline="required",
                                   desc="crescent blade wave 96x24 (6 tiles), 5 frames: emerges, opens, thins out"),
    "fx_alma_corte_centelha": _fx_soul("fx_alma_corte_centelha", (8, 8), (4, 4), sparkle=_SPARK,
                                       desc="spark at the edge of the wave"),
}
DEFAULT_SPEC_DATA.update(FX_SOUL_SPEC_DATA)

# ---------------------------------------------------------------- 11 px blocks (spec-blocos-11px.md)
# Tile = 11x11, PPU 16, pivot at the center (5.5, 5.5). Base ≤ 8 colors, top ≤ 10; thickness ≥ 2 blocks of 2x2.
# Names: tile_<biome>_<mat>_<shape>[_<var>]_vNN.png; autotile only for full (_full_mNN, _full_top[_l|_r|_b]).
TILE11 = 11
_T11 = (TILE11, TILE11)
_P11 = (TILE11 / 2, TILE11 / 2)
_MAT = r"[a-z0-9]+(?:_[a-z0-9]+)*?"            # material (may contain _: ore_copper)
_VAR = r"(?:_[bcd])?"                           # variation b/c (d = calm stone of the ores)
SHAPE_PATTERN = re.compile(r"_(full|slope_down|slope_up|peak|half)(?:_|$)")


def _tile11(name: str, desc: str, **kw: Any) -> dict[str, Any]:
    d = dict(name=name, kind="tile", canvas=_T11, pivot=_P11, outline="none", anchor="center", min_blocks=2,
             description=desc)
    d.update(kw)
    return d


TILE11_SPEC_DATA: dict[str, dict[str, Any]] = {
    "tile11": _tile11("tile11", "11x11 tileable full block (base, _b/_c, mask 15), up to 8 colors",
                      tileable=True, opaque=True, max_colors=8, shape="full",
                      name_pattern=rf"^tile_[a-z0-9]+_{_MAT}_full{_VAR}(?:_m15)?_v\d{{2}}\.png$"),
    "tile11_top": _tile11("tile11_top", "top of the 11x11 full block (_full_top, _full_top_b, mask 14): tileable "
                                        "only horizontally, up to 10 colors (crust + material)",
                          tileable=True, tile_axes="x", opaque=True, max_colors=10, shape="full",
                          name_pattern=rf"^tile_[a-z0-9]+_{_MAT}_full{_VAR}(?:_top(?:_b)?|_m14)_v\d{{2}}\.png$"),
    "tile11_edge": _tile11("tile11_edge", "11x11 autotile variant with an exposed side (_full_top_l/_r, _full_mNN): "
                                          "does not repeat on the exposed side (coherence in check_autotile), up to "
                                          "10 colors",
                           tileable=False, opaque=True, max_colors=10,
                           name_pattern=rf"^tile_[a-z0-9]+_{_MAT}_full{_VAR}(?:_top_[lr]|_m\d{{2}})_v\d{{2}}\.png$"),
    "wall11": _tile11("wall11", "11x11 tileable background wall, darker and with low contrast",
                      kind="wall", tileable=True, opaque=True, max_colors=8, palette_group="parede/catacumba"),
    **{f"tile11_{s}": _tile11(f"tile11_{s}", desc, tileable=False, opaque=False, max_colors=10, shape=s,
                              name_pattern=rf"^tile_[a-z0-9]+_{_MAT}_{s}(?:_[bc])?_v\d{{2}}\.png$")
       for s, desc in (
           ("slope_down", "slope descending to the right (\\) 11x11: right angle at the bottom left, crust on the hypotenuse"),
           ("slope_up", "slope rising to the right (/) 11x11: right angle at the bottom right, crust on the hypotenuse"),
           ("peak", "peak/roof 11x11: vertex at the top center (column 5), full base, crust on the 2 hypotenuses"),
           ("half", "half block 11x11: rectangle in the bottom rows (see HALF_ROWS), crust on top"),
       )},
}
DEFAULT_SPEC_DATA.update(TILE11_SPEC_DATA)


# ---------------------------------------------------------------- wood and trees (spec-blocos-11px.md §6)
# Art decision: the tree is assembled from 11x11 TILES (trunk 1 block wide), as the seeded
# world already places the trunk (id 17), leaf (id 18) and wood (id 9) blocks. No outline, binary alpha
# (the "translucent" leaf is made of alpha 0 holes between the clusters), no crimson and no gold.
TREE11_SPEC_DATA: dict[str, dict[str, Any]] = {
    "tile11_trunk": _tile11("tile11_trunk", "11x11 trunk (_b/_c): bark that repeats vertically; transparent margin "
                                            "on the sides (the trunk does not fill the whole block)",
                            tileable=True, tile_axes="y", opaque=False, max_colors=8,
                            name_pattern=rf"^tile_[a-z0-9]+_trunk(?:_[bc])?_v\d{{2}}\.png$"),
    "tile11_tree": _tile11("tile11_tree", "11x11 tree piece that does not repeat: base with roots, top of the trunk, "
                                          "branches _l/_r (tip inside the tile)",
                           tileable=False, opaque=False, max_colors=8,
                           name_pattern=rf"^tile_[a-z0-9]+_(?:trunk_base|trunk_top|branch_[lr])_v\d{{2}}\.png$"),
    "tile11_leaf": _tile11("tile11_leaf", "11x11 leaf (_b/_c): clusters with alpha 0 holes; repeats in all 4 "
                                          "directions (canopies of several tiles)",
                           tileable=True, opaque=False, max_colors=8,
                           name_pattern=rf"^tile_[a-z0-9]+_leaf(?:_[bc])?_v\d{{2}}\.png$"),
    "tile11_platform": _tile11("tile11_platform", "11x4 wooden platform, passable from below; repeats in x",
                               canvas=(TILE11, 4), pivot=(TILE11 / 2, 2), tileable=True, tile_axes="x",
                               opaque=False, max_colors=8,
                               name_pattern=rf"^tile_[a-z0-9]+_{_MAT}_platform(?:_[bc])?_v\d{{2}}\.png$"),
    # tiles with transparency and water at 11 px (redraw of the 16 px ones: sand/gravel are plain tile11)
    "tile11_open": _tile11("tile11_open", "11x11 tile with declared transparency (torch, spike)", outline="optional",
                           tileable=True, tile_axes="x", opaque=False, max_colors=8),
    "tile11_water": _tile11("tile11_water", "11x11 water (acceptance §8): translucent, alpha 160..192 in up to 4 "
                                            "levels, no empty pixel", tileable=True, opaque=False, alpha="translucent",
                            max_colors=8),
    "tile11_water_surface": _tile11("tile11_water_surface", "11x11 water surface (acceptance §8): like tile11_water, "
                                                            "repeats only in x", tileable=True, tile_axes="x",
                                    opaque=False, alpha="translucent", max_colors=8),
    "tile11_door": _tile11("tile11_door", "11x33 door (1x3 blocks), closed or open (_open); pivot at the bottom center",
                           canvas=(TILE11, 33), pivot=(TILE11 / 2, 0), tileable=False, opaque=False, max_colors=10,
                           anchor="bottom",
                           name_pattern=rf"^tile_[a-z0-9]+_{_MAT}_door(?:_open)?_v\d{{2}}\.png$"),
}
DEFAULT_SPEC_DATA.update(TREE11_SPEC_DATA)

# file name prefix -> UI preset (longest first)
UI_FILE_PREFIXES: tuple[tuple[str, str], ...] = (
    ("ui_slot_empty_", "ui_slot_icon"), ("ui_heal_ring", "ui_heal_ring"), ("ui_cooldown_fill", "ui_cooldown_fill"),
    ("ui_minimap_frame", "ui_minimap_frame"), ("ui_mapcell_lg_", "ui_mapcell_lg"), ("ui_mapcell_", "ui_mapcell"),
    ("ui_room_", "ui_room_icon"), ("ui_boss_frame", "ui_boss_frame"), ("ui_boss_poise_fill", "ui_boss_poise_fill"),
    ("ui_slider_knob_", "ui_slider_knob"), ("ui_slider_", "ui_slider"), ("ui_toggle_", "ui_toggle"),
    ("ui_toast", "ui_toast"), ("ui_tooltip", "ui_tooltip"), ("ui_scroll_", "ui_scroll"), ("ui_stepper_", "ui_stepper"),
    ("ui_cursor_arrow", "ui_cursor_pointer"), ("ui_cursor_hand", "ui_cursor_pointer"), ("ui_divider", "ui_divider"),
    ("ui_row_", "ui_row"), ("ui_panel_stone", "ui_panel_stone"), ("ui_slot_tall_", "ui_slot_tall"),
    ("ui_preset_tab_", "ui_preset_tab"), ("ui_preset_plus", "ui_preset_tab"),
)

PART_SPEC_ALIASES: dict[str, str] = {
    "arm_up": "limb", "arm_low": "limb", "thigh": "limb", "shin": "limb", "forearm": "limb", "upper_arm": "limb",
    "boots": "boot", "quiver": "back", "hood": "hat", "ironhelm": "hat", "helm": "hat",
}


def make_specs(overrides: dict[str, Any] | None = None, base: dict[str, dict[str, Any]] | None = None) -> dict[str, AssetSpec]:
    """Presets + project overrides. An existing key merges fields; a new one creates a spec."""
    data = {k: dict(v) for k, v in (base or DEFAULT_SPEC_DATA).items()}
    for name, ov in (overrides or {}).items():
        if not isinstance(ov, dict):
            raise ValueError(tr("spec {name!r} must be an object", name=name))
        merged = {**data.get(name, {}), **ov}
        merged.setdefault("name", name)
        data[name] = merged
    return {k: AssetSpec.model_validate(v) for k, v in data.items()}


def default_specs() -> dict[str, AssetSpec]:
    return make_specs()


def resolve_spec(spec: str | dict[str, Any] | AssetSpec | None, specs: dict[str, AssetSpec] | None = None,
                 canvas: tuple[int, int] | None = None) -> AssetSpec:
    """Preset name, inline dict ({"base": "limb", ...} inherits from a preset) or AssetSpec.
    None + canvas = free generic spec (optional outline, no safe area)."""
    specs = specs or default_specs()
    if isinstance(spec, AssetSpec):
        return spec
    if spec is None:
        if canvas is None:
            raise ValueError(tr("missing spec and no canvas for a generic spec"))
        return AssetSpec(name="custom", kind="ui", canvas=canvas, outline="optional")
    if isinstance(spec, str):
        key = PART_SPEC_ALIASES.get(spec, spec)
        if key not in specs:
            raise KeyError(tr("unknown spec: {spec!r}. Available: {specs}", spec=spec, specs=sorted(specs)))
        return specs[key]
    d = dict(spec)
    base = d.pop("base", None)
    if base:
        b = resolve_spec(str(base), specs)
        d = {**b.model_dump(), **d}
    d.setdefault("name", "custom")
    return AssetSpec.model_validate(d)


# ---------------------------------------------------------------- inference from the file name

# enemies of the 1st wing: name in the file (enemy_catacumba_<name>_vNN) -> preset
ENEMY_FILE_PRESETS: dict[str, str] = {"zumbi": "enemy_zombie", "cao": "enemy_hound", "arqueiro": "enemy_archer",
                                      "armadura": "enemy_armor", "cavaleiro": "enemy_knight"}
# provisional palette group while art direction does not approve inimigo/<name> (briefing: "I approve in the first
# delivery"): union of the closest approved groups. Once approved, delete the line and the preset uses the group.
PROVISIONAL_ENEMY_GROUPS: dict[str, str] = {
    "zumbi": "inimigo/esqueleto+personagem/legs",      # skeleton bone/rags/leather + gray-green of the pants
    "cao": "inimigo/esqueleto+personagem/back",        # skeleton bone + brown leather of the quiver
    "arqueiro": "inimigo/esqueleto+personagem/back",   # skeleton + leather hood and quiver
    "armadura": "personagem/gloves",                   # darkened steel (gauntlets); core crimson
    "cavaleiro": "personagem/chest",                   # steel + crimson/gold of the Vania coat
}

def tile11_spec_for_name(n: str) -> str | None:
    """New name with a shape (tile_<biome>_<mat>_<shape>[_<var>]_vNN, without .png) -> 11 px preset; None if the
    name has no shape (old 16 px names)."""
    m = SHAPE_PATTERN.search(n)
    if not n.startswith("tile_") or not m:
        return None
    shape = m.group(1)
    if shape != "full":
        return f"tile11_{shape}"
    mm = re.search(r"_m(\d{2})_v\d{2}$", n)
    if mm:
        return {15: "tile11", 14: "tile11_top"}.get(int(mm.group(1)), "tile11_edge")
    if re.search(r"_top_[lr]_v\d{2}$", n):
        return "tile11_edge"
    if re.search(r"_top(_b)?_v\d{2}$", n):
        return "tile11_top"
    return "tile11"


def spec_name_for_file(filename: str, canvas: tuple[int, int] | None = None) -> str | None:
    """Preset from the table based on the name in the game's pattern (part_body_arm_up_R_v01.png -> 'limb').
    Tiles with a shape in the name (`_full`, `_slope_down`...) are the 11 px ones; `canvas` (w, h) breaks ties where the
    name does not say (wall_<biome>_<mat>_v01 of 11x11 -> 'wall11')."""
    n = filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].lower()
    n = re.sub(r"\.png$", "", n)
    if n.startswith("tile_") and re.search(r"_platform(_[bc])?_v\d{2}$", n):
        return "tile11_platform"
    if n.startswith("tile_") and re.search(r"_door(_open)?_v\d{2}$", n):
        return "tile11_door"
    is11 = canvas is not None and tuple(canvas) == _T11
    if n.startswith("tile_") and "_water" in n and ("_full" in n or is11):   # 11 px water (acceptance §8)
        return "tile11_water_surface" if "_surface" in n else "tile11_water"
    if n.startswith("tile_") and is11 and re.search(r"_(plank|spike|torch)", n):
        return "tile11_open"
    if n.startswith("tile_"):                           # tree in 11 px tiles (spec-blocos-11px.md §6)
        if re.search(r"_(trunk_base|trunk_top|branch_[lr])_v\d{2}$", n):
            return "tile11_tree"
        if re.search(r"_trunk(_[bc])?_v\d{2}$", n):
            return "tile11_trunk"
        if re.search(r"_leaf(_[bc])?_v\d{2}$", n):
            return "tile11_leaf"
    t11 = tile11_spec_for_name(n)
    if t11:
        return t11
    if n.startswith("wall_") and canvas is not None and tuple(canvas) == _T11:
        return "wall11"
    if n.startswith("part_"):
        body = re.sub(r"(_[lr])?_v\d{2}$", "", n[5:])
        if body.startswith("cape_"):
            return "cape"
        if body.startswith("back_"):
            return "back"
        if body.startswith("boots_"):
            return "boot"
        if body.startswith("hat_"):
            return "hat"
        if body.endswith("_arm_up") and "steelplate" in body:   # metal pauldron: larger safe area
            return "limb_metal"
        for suffix, spec in (("arm_up", "limb"), ("arm_low", "limb"), ("thigh", "limb"), ("shin", "limb"),
                             ("hand", "hand"), ("boot", "boot"), ("torso", "torso"), ("pelvis", "pelvis"),
                             ("head", "head"), ("hair", "hair"), ("hat", "hat")):
            if body.endswith("_" + suffix) or body == suffix:
                return spec
        return None
    if n.startswith("weapon_"):
        for w in ("sword", "dagger", "pickaxe"):
            if f"_{w}" in n:
                return w
        return None
    # tools in hand (gen-mining.js): pickaxe, and axe/hammer of spec-blocos-11px.md §7, which use the same
    # 16x30 canvas with the pivot at the top of the handle
    if n.startswith("tool_") and re.search(r"_(picareta|pickaxe|machado|axe|martelo|hammer)", n):
        return "pickaxe"
    if n.startswith("tile_"):
        if "_water" in n:                                 # translucent water (acceptance §8)
            return "tile_water_surface" if "_surface" in n else "tile_water"
        if re.search(r"_(plank|spike|torch)", n):
            return "tile_open"
        m = re.search(r"_m(\d{2})_v\d{2}$", n)          # autotile: cardinal mask (see autotile.py)
        if m:
            return {15: "tile", 14: "tile_top"}.get(int(m.group(1)), "tile_edge")
        if re.search(r"_top_[lr](_[bc])?_v\d{2}$", n):
            return "tile_edge"
        return "tile_top" if re.search(r"_top(_b)?(_[bc])?_v\d{2}$", n) else "tile"
    if n.startswith("wall_"):
        return "wall"
    if n.startswith("icon_"):
        return "icon"
    if n.startswith("fx_alma_"):                        # offensive souls: fx_alma_<part>_vNN[_<frame>][_hit]
        piece = "fx_alma_" + re.sub(r"_v\d{2}(_[a-z0-9]+)?(_hit)?$", "", n[8:])
        return piece if piece in FX_SOUL_SPEC_DATA else None
    if n.startswith("fx_") and "crack" in n:
        return "crack"
    if n.startswith("fx_") and ("alerta" in n or "alert" in n):
        return "fx_alert"
    if n.startswith("fx_") and ("flecha" in n or "arrow" in n):      # archer's projectile
        return "fx_projectile"
    if n.startswith("ui_"):
        for prefix, spec in UI_FILE_PREFIXES:
            if n.startswith(prefix):
                return spec
    if n.startswith("ui_") and "cursor" in n:
        return "cursor"
    if n.startswith("bg_"):
        return "parallax" if "_far" in n else "parallax_open"     # only the far one is opaque (the sky)
    if n.startswith("enemy_"):
        if "_esqueleto_" in n:
            return "enemy_skeleton"
        if "_morcego_" in n:
            return "enemy_flyer"
        for name_part, preset in ENEMY_FILE_PRESETS.items():
            if f"_{name_part}_" in n:
                return preset
        return "enemy"
    if n.startswith("npc_"):                            # village refugees (delivery 9)
        return "npc"
    return None


def palette_group_for_file(filename: str) -> str | None:
    """Palette group following the art/tools/gen-palettes.js pattern (personagem/<set>, tile/<material>, ...)."""
    n = filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if n.startswith("part_"):
        m = re.match(r"^part_([a-z]+)_", n)
        return "personagem/" + (m.group(1) if m else n.split("_")[0])
    if n.startswith("weapon_"):
        return "personagem/weapon"
    if n.startswith("tool_"):
        return "personagem/tool"
    if n.startswith("tile_") and re.search(r"_branch_[lr]_v\d{2}\.png$", n):
        return "tile/wood+tile/leaves"                  # branch: wood with the leaf tuft at the tip
    if n.startswith("tile_") and re.search(r"_(platform|door|trunk|trunk_base|trunk_top)"
                                           r"(_[a-z0-9]+)?_v\d{2}\.png$", n):
        return "tile/wood"                              # trunk, platform and door: tile/wood group
    if n.startswith("tile_") and re.search(r"_leaf(_[bc])?_v\d{2}\.png$", n):
        return "tile/leaves"                            # PROPOSED group (3 grass greens), pending approval
    if n.startswith("tile_"):
        g = re.sub(r"^tile_[a-z0-9]+?_", "", n)
        # new name (11 px): everything comes from the shape (tile_hesperia_ore_copper_full_v01 -> tile/ore_copper)
        g = re.sub(r"_(full|slope_down|slope_up|peak|half)(_[a-z0-9]+)*_v\d{2}\.png$", "", g)
        # variation (_b/_c/_d) before or after the mask/top: stone_b_m03, stone_b_top_l, dirt_top_b, stone_d
        g = re.sub(r"(_[bcd])?(_m\d{2})?(_top)?(_[lrb])?(_[bcd])?_v\d{2}\.png$", "", g)
        g = re.sub(r"_surface$", "", g)
        return "tile/" + g
    if n.startswith("enemy_"):
        parts = n.split("_")
        if len(parts) > 2 and parts[2] in PROVISIONAL_ENEMY_GROUPS:     # own group not yet approved
            return PROVISIONAL_ENEMY_GROUPS[parts[2]]
        return "inimigo/" + parts[2] if len(parts) > 2 else None
    if n.startswith("wall_"):
        return "parede/catacumba"
    if n.startswith("npc_"):
        return "personagem/npc"
    m = re.match(r"^icon_(vania_brick|spikes|platform|sand|gravel|wood|trunk|leaf|door)_v\d{2}\.png$", n)
    if m:                                               # block icon = colors of the material's tile (delivery 13)
        return {"vania_brick": "tile/brick", "spikes": "tile/spike", "sand": "tile/sand", "gravel": "tile/gravel",
                "leaf": "tile/leaves"}.get(m.group(1), "tile/wood")
    if n.startswith("icon_soul_"):                      # souls: final colors by type (acceptance of 13 Oct)
        return "icons/almas"
    m = re.match(r"^icon_(hat|chest|legs|boots|gloves|cape|back)_", n)
    if m:                                               # item icon = colors of the approved part of the same slot
        return "personagem/" + m.group(1)
    if n.startswith("icon_"):
        return "icons"
    if n.startswith("fx_alma_"):                        # effects of the offensive souls (final crimson)
        return "fx/alma"
    if n.startswith("fx_") or n.startswith("ui_"):
        return "fx"
    return None


def side_of_file(filename: str) -> str | None:
    m = re.search(r"_([LR])_v\d{2}", filename)
    return m.group(1) if m else None
