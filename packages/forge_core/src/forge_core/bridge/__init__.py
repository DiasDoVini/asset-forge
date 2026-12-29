"""Bridge to the programs around the forge: Unreal Engine, Blender and the rigging/animation tools.

- `unreal_find`: installed engines, the projects the user registered, what each project allows.
- `unreal_stage`: turns forge assets into plain files plus a job description Unreal can import.
- `unreal`: runs the job (headless, or inside an editor that is already open) and reads the result.
- `blender`: finds Blender, runs scripts headless, opens an asset and brings it back as a new version.
- `inbox`: recognises files made in Mixamo, AccuRIG, Cascadeur or Blender and attaches them to the right asset.
"""
from __future__ import annotations


class BridgeError(RuntimeError):
    """A problem the user can act on (the message is already translated)."""
