"""3D importer: GLB, glTF, OBJ, STL, PLY, OFF and 3MF.

Checks that there is geometry, converts to `model.glb` (the base format of all 3D pipelines and of the viewer) and
keeps the original file as the source. Records the topology analysis (watertight, components, bounds) in `extra.mesh`.
"""
from __future__ import annotations

import shutil

from pydantic import BaseModel, ConfigDict, Field

from forge_core import ImportContext, Importer, OutputFile

from .geometry.analyze import mesh_stats
from .geometry.io import MESH_EXTENSIONS, load_mesh, save_mesh
from .rig_import import RiggedImporter


class MeshOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    keep_source: bool = Field(True, description="keep the original file as the source when it is converted")


class MeshImporter(Importer):
    id = "3d.mesh"
    title = "3D mesh (GLB, glTF, OBJ, STL, PLY, OFF, 3MF)"
    description = ("Loads the mesh, checks that it has triangles, converts to GLB (smooth normals on smooth corners) "
                   "and records the topology. GLB comes in unchanged (materials and textures preserved).")
    exts = set(MESH_EXTENSIONS)
    kind = "mesh"
    Options = MeshOptions

    def run(self, ctx: ImportContext) -> list[OutputFile]:
        o = MeshOptions.model_validate(ctx.options or {})
        mesh = load_mesh(ctx.src)          # ValueError with a clear message if there is no geometry
        out = ctx.version_dir / "model.glb"
        files: list[OutputFile] = []
        if ctx.src.suffix.lower() == ".glb":
            shutil.copyfile(ctx.src, out)
        else:
            save_mesh(mesh, out)
            if o.keep_source:
                keep = ctx.version_dir / ("source" + ctx.src.suffix.lower())
                shutil.copyfile(ctx.src, keep)
                files.append(OutputFile(keep, "source"))
        ctx.extra().update({"mesh": mesh_stats(mesh), "original_format": ctx.src.suffix.lstrip(".").upper()})
        return [OutputFile(out, "primary", "model/gltf-binary"), *files]


IMPORTERS = [MeshImporter(), RiggedImporter()]
