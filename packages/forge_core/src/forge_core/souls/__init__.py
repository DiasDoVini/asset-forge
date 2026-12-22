"""Creator Souls: reference packs (image RAG + derived style) reusable across projects."""
from .library import Soul, SoulLibrary, SoulManifest, get_library

__all__ = ["Soul", "SoulLibrary", "SoulManifest", "get_library", "soul_context"]


def soul_context(project, modality: str | None = None) -> list[tuple["Soul", float]]:
    """Active Souls of the project (with strength), in the order attached. Missing Souls are ignored."""
    out = []
    lib = get_library()
    for ref in getattr(project.config, "souls", []) or []:
        if not ref.enabled or (modality and ref.modalities and modality not in ref.modalities):
            continue
        try:
            out.append((lib.get(ref.id), ref.strength))
        except KeyError:
            continue
    return out
