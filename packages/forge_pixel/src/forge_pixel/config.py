"""Reads the `pixel` block of project.yaml: locked palette and specs (presets + overrides).

    pixel:
      palette: {core: [...], groups: {personagem/chest: {cores: [...]}, ...}}
      # or: palette: team/art/paletas.json   (path relative to the project root, or absolute)
      specs: {torso: {safe_area: [2, 0, 12, 16]}, sword: {...}}

No palette declared: PaletteSet with only the outline color, marked `fallback` (the palette check is
ignored and quantization uses the spec's color limit).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from forge_core.i18n import tr
from .spec import OUTLINE_COLOR, AssetSpec, PaletteSet, make_specs

if TYPE_CHECKING:
    from forge_core.project import Project


def pixel_block(project: "Project | None") -> dict[str, Any]:
    if project is None:
        return {}
    try:
        return project.config.modality("pixel")
    except AttributeError:
        return {}


def palette_from_block(block: dict[str, Any], root: Path | None = None) -> PaletteSet:
    pal = block.get("palette") or block.get("palette_file")
    if isinstance(pal, PaletteSet):
        return pal
    if isinstance(pal, str):
        p = Path(pal)
        if not p.is_absolute() and root is not None:
            p = root / p
        if not p.exists():
            raise FileNotFoundError(tr("palette not found: {p}", p=p))
        pal = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(pal, dict) and (pal.get("core") or pal.get("groups")):
        return PaletteSet.from_dict(pal)
    return PaletteSet.only_outline(OUTLINE_COLOR)


def load_palette(project: "Project | None") -> PaletteSet:
    return palette_from_block(pixel_block(project), getattr(project, "root", None))


def load_specs(project: "Project | None") -> dict[str, AssetSpec]:
    return make_specs(pixel_block(project).get("specs") or {})
