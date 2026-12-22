"""Pixel art modality of Asset Forge: a deterministic pixel art studio, with no ComfyUI or AI.

Modules:
    spec        AssetSpec / PaletteSet / reference presets (default_specs)
    pixelmap    "asset-forge-pixelmap/1" format (ASCII map + legend), render, outline, _L side
    palette     OKLab, exact quantization without dithering, ramps, darken
    fit         fit_to_spec: any image -> the spec's canvas/pivot/palette/outline
    validators  acceptance validators (Report with to_markdown), including the tile ones (autotile, wall, ore)
    autotile    4-bit cardinal mask, the 16 edge variants, minimal set, test map and atlas
    preview     zoom_preview, contact_sheet, side_by_side
    poses       pose_sheet (sheet + JSON with rectangles, pivot and classes), hit_silhouette, onion_skin
    api         validate_asset(project, ref, spec, references) for the server/MCP
    rig         bone-based character assembly (RigLayout/ClipFactory data) and part joint test
"""
from forge_core.pipeline import Modality

from .pipelines import PIPELINES

modality = Modality(
    name="pixel",
    title="Pixel art",
    description=("Deterministic pixel art: sprites with exact canvas, pivot and safe area, locked palette, automatic "
                 "1 px outline and acceptance validators. Draw with a pixel map or fit an image."),
    pipelines=PIPELINES,
)
