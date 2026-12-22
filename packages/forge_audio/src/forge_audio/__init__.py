"""Audio modality of Asset Forge."""
from forge_core.pipeline import Modality

from .exporters import EXPORTERS
from .importers import IMPORTERS
from .pipelines import PIPELINES
from .refiners import REFINERS

modality = Modality(
    name="audio",
    title="Audio",
    description="Sound effects, ambiences, music and retro sounds: generation, variations, editing, mixing and export.",
    pipelines=PIPELINES,
    exporters=EXPORTERS,
    importers=IMPORTERS,
    refiners=REFINERS,
)
