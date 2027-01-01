"""Previews of 3D assets that come without one: called by forge_core after any job or import (see Modality.previewer)."""
from __future__ import annotations

from pathlib import Path

from forge_core import OutputFile

from . import geometry as g

SKIP_KINDS = {"print", "hdri", "material"}


def add_preview(folder: Path, outputs: list[OutputFile], kind: str) -> list[OutputFile]:
    """[the preview] of the main model, or [] when there is one already or nothing to draw."""
    if kind in SKIP_KINDS or any(o.role == "preview" for o in outputs):
        return []
    main = next((Path(o.path) for o in outputs if o.role == "primary"), None)
    if main is None or main.suffix.lower() not in (".glb", ".gltf", ".obj"):
        return []
    path = folder / "preview.png"
    if path.exists():
        return []
    g.preview_sheet(g.load_mesh(main)).save(path)
    return [OutputFile(path, "preview", "image/png")]
