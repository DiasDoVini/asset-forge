"""VFX modality of Asset Forge."""
from forge_core.pipeline import Modality

from .exporters import EXPORTERS
from .importers import IMPORTERS
from .pipelines import PIPELINES
from .refiners import REFINERS

modality = Modality(
    name="vfx",
    title="VFX",
    description="Portable shaders (Godot, Unity, XNA, GLSL) and particle systems with preview, flipbook and export.",
    pipelines=PIPELINES,
    exporters=EXPORTERS,
    importers=IMPORTERS,
    refiners=REFINERS,
)
