"""Map modality of Asset Forge: top-down game map generator and editor, exportable to Godot, Unity and Unreal.

Modules:
    doc         the map document "asset-forge-map/1" (terrain, materials, paths, regions, objects, scatter, look)
    templates   layout templates (MOBA, island, highlands, river valley, town, arena)
    themes      theme presets (materials, lighting, scatter items, names and asset prompts by role)
    terrain     height field: generator, erosion, leveled regions, sculpt ops, paths
    materials   procedural seamless textures and splat weights
    scatter     rule-based scatter (Poisson disk + region/material/height/slope/path rules, rows along paths)
    fill        fill from a prompt (keywords in English/Portuguese, optional local LLM)
    build       evaluates a document once for render, validators and exports
    render      top-down render
    mesh        terrain glTF mesh
    validate    generic and MOBA validators
    asset_plan  generation jobs for the assets a map still needs (project style / Creator Souls)
    assets      asset references, including other projects (other-project:slug@v003)
    engines     Godot, Unity, Unreal and Tiled packages
"""
from forge_core.pipeline import Modality

from .exporters import EXPORTERS
from .pipelines import PIPELINES

modality = Modality(name="map", title="Maps", pipelines=PIPELINES, exporters=EXPORTERS)
