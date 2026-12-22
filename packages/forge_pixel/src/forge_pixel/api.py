"""API for the server/MCP: validate an existing asset (or a loose file) without creating a version.

    from forge_pixel.api import validate_asset
    report = validate_asset(project, "torso-coat@v002", spec="torso")
    report.ok, report.to_markdown(), report.model_dump()
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Sequence

from PIL import Image

from forge_core.i18n import tr
from .config import load_palette, load_specs
from .spec import AssetSpec, palette_group_for_file, resolve_spec, side_of_file, spec_name_for_file
from .validators import Report, validate

if TYPE_CHECKING:
    from forge_core.assets import AssetVersion
    from forge_core.project import Project


def _resolve_file(project: "Project", ref: str) -> tuple["AssetVersion | None", Path]:
    from forge_core.runner import resolve_input

    av, path = resolve_input(project, ref)
    if av is not None:
        files = project.store.files_of(av, "primary") or project.store.files_of(av)
        pngs = [f for f in files if f.suffix.lower() == ".png"] or files
        if not pngs:
            raise FileNotFoundError(tr("asset has no file: {ref}", ref=ref))
        return av, pngs[0]
    if path is None:
        raise FileNotFoundError(tr("empty reference: {ref!r}", ref=ref))
    return None, path


def validate_asset(project: "Project", ref: str, spec: str | dict[str, Any] | AssetSpec | None = None,
                   references: Sequence[str] | None = None, *, palette_group: str | None = None,
                   name: str | None = None, material: str | None = None,
                   tags: Sequence[str] | None = None) -> Report:
    """Validates the primary PNG of `ref` ("slug", "slug@v003" or file path).

    spec: preset/dict/AssetSpec; empty = the spec stored in the asset (extra.spec), otherwise deduced from the file
          name in the game's pattern (part_..._R_v01.png -> limb), otherwise generic for the image size.
    references: other assets/files of the same category. If the asset is an _L side and a reference is
          the matching _R, runs the pair check (same shape, 78%); the others are checked for canvas.
    name: final file name in the game (name check); empty = extra.pixel.file_name or the loose file's name.
    material: copper/iron/soul/wood/leather (color by material); empty = extra.pixel.material or the spec's.
    tags: color tags (crimson/gold); empty (None) = extra.pixel.tags.
    """
    av, path = _resolve_file(project, ref)
    extra = dict(av.extra) if av is not None else {}
    pix = extra.get("pixel") or {}
    if name is None:
        name = pix.get("file_name") or (path.name if av is None else None)
    with Image.open(path) as im:
        img = im.convert("RGBA")
    specs = load_specs(project)
    if spec is None:
        if isinstance(extra.get("spec"), dict):
            spec = extra["spec"]
        else:
            guess = spec_name_for_file(name or path.name, canvas=img.size)
            spec = guess if guess in specs else None
    sp = resolve_spec(spec, specs, canvas=img.size)
    side = side_of_file(name) if name else None
    if side is None and pix.get("side") in ("L", "R"):
        side = pix["side"]
    palette = load_palette(project)
    group = palette_group or pix.get("palette_group") or sp.palette_group
    if group is None and name:
        g = palette_group_for_file(name)
        group = g if g in palette.groups else None

    pair = None
    refs: list[Image.Image] = []
    for r in references or []:
        rav, rpath = _resolve_file(project, r)
        with Image.open(rpath) as rim:
            rimg = rim.convert("RGBA")
        rname = ((rav.extra.get("pixel") or {}).get("file_name") if rav is not None else None) or rpath.name
        rside = side_of_file(rname) or ((rav.extra.get("pixel") or {}).get("side") if rav is not None else None)
        if side == "L" and rside == "R" and pair is None:
            pair = rimg
        else:
            refs.append(rimg)
    if material is None:
        material = pix.get("material")
    if tags is None:
        tags = pix.get("tags") or []
    return validate(img, sp, palette, name=name, side=side, pair=pair, palette_group=group, references=refs or None,
                    material=material, tags=list(tags))


def validate_autotile_asset(project: "Project", ref: str) -> Report:
    """Validates a set written by pixel.autotile ("slug" or "slug@v002"): reads the version's
    `*_mNN_vNN.png` files and runs `check_autotile` (Report with spec "autotile")."""
    import re

    from forge_core.runner import resolve_input

    from .validators import autotile_report

    av, _ = resolve_input(project, ref)
    if av is None:
        raise FileNotFoundError(tr("asset not found: {ref}", ref=ref))
    tiles: dict[int, Image.Image] = {}
    for f in project.store.files_of(av, "part"):
        m = re.search(r"_m(\d{2})_v\d{2}\.png$", f.name)
        if m:
            with Image.open(f) as im:
                tiles[int(m.group(1))] = im.convert("RGBA")
    if not tiles:
        raise ValueError(tr("{ref}: no _mNN file (did the asset come from pixel.autotile with set full16/both?)", ref=ref))
    return autotile_report(tiles, name=av.ref)     # tile size (16 or 11) comes from the base itself (15)
