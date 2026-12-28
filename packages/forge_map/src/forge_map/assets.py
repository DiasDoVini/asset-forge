"""Resolves the assets a map uses, including assets of other Asset Forge projects.

References: "slug", "slug@v003" (this project), "other-project:slug" or "other-project:slug@v003" (another project
under the same projects folder) and "file:textures/x.png" (a file inside the map's own version folder).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from forge_core.project import Project

MESH_EXTS = (".glb", ".gltf")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def split_ref(ref: str) -> tuple[str | None, str]:
    """'proj:slug@v2' -> ('proj', 'slug@v2'); 'slug' -> (None, 'slug')."""
    if ":" in ref and not ref.startswith("file:"):
        proj, _, rest = ref.partition(":")
        if len(proj) > 1:  # a Windows drive letter ("C:") is not a project
            return proj, rest
    return None, ref


def is_stand_in(ref: str | None) -> bool:
    """No asset yet, or a base model of a kit (kit/library.py): something to replace with the map's own art."""
    return not ref or ref.startswith("map-kit-")


@dataclass
class ResolvedAsset:
    ref: str
    project: str
    slug: str
    version: int
    modality: str
    kind: str
    name: str
    mesh: Path | None
    image: Path | None
    preview: Path | None
    top: Path | None = None        # seen from above, transparent (kit models): what the 2D map draws
    top_radius: float | None = None     # meters from its center to its border, at scale 1

    @property
    def is_3d(self) -> bool:
        return self.mesh is not None

    def to_dict(self) -> dict:
        return {"ref": self.ref, "project": self.project, "slug": self.slug, "version": self.version,
                "modality": self.modality, "kind": self.kind, "name": self.name, "is_3d": self.is_3d,
                "mesh": str(self.mesh) if self.mesh else None, "image": str(self.image) if self.image else None,
                "preview": str(self.preview) if self.preview else None}


class AssetResolver:
    def __init__(self, project: "Project | None", version_dir: Path | None = None, projects_dir: Path | None = None):
        self.project = project
        self.version_dir = Path(version_dir) if version_dir else None
        self.projects_dir = Path(projects_dir) if projects_dir else (project.root.parent if project else None)
        self._cache: dict[str, ResolvedAsset | None] = {}
        self._projects: dict[str, "Project | None"] = {}

    def _project(self, slug: str | None) -> "Project | None":
        if slug is None or (self.project is not None and slug == self.project.slug):
            return self.project
        if slug not in self._projects:
            from forge_core.project import Project

            try:
                root = (self.projects_dir / slug) if self.projects_dir else None
                self._projects[slug] = Project.load(root) if root and (root / "project.yaml").exists() else None
            except Exception:
                self._projects[slug] = None
        return self._projects[slug]

    def file(self, ref: str) -> Path | None:
        """A path for a texture: 'file:...' in the map folder, or the primary image of an asset."""
        if ref.startswith("file:"):
            if not self.version_dir:
                return None
            p = (self.version_dir / ref[5:]).resolve()
            return p if self.version_dir.resolve() in p.parents and p.exists() else None
        a = self.resolve(ref)
        return (a.image or a.preview) if a else None

    def resolve(self, ref: str | None) -> ResolvedAsset | None:
        if not ref:
            return None
        if ref in self._cache:
            return self._cache[ref]
        proj_slug, rest = split_ref(ref)
        res = None
        proj = self._project(proj_slug)
        if proj is not None:
            try:
                av = proj.store.get(rest)
                files = proj.store.files_of(av)
                prim = proj.store.files_of(av, "primary")
                mesh = next((f for f in prim + files if f.suffix.lower() in MESH_EXTS), None)
                image = next((f for f in prim if f.suffix.lower() in IMAGE_EXTS), None)
                pv = av.preview()
                preview = proj.store.file_path(av, pv) if pv else image
                res = ResolvedAsset(ref, proj.slug, av.slug, av.version, av.modality, av.kind,
                                    av.name or av.slug, mesh, image, preview)
                top = next((f for f in files if f.name == "top.png"), None)
                reach = (av.extra or {}).get("top_radius")
                if mesh and top and reach:
                    res.top, res.top_radius = top, float(reach)
            except (FileNotFoundError, KeyError, ValueError):
                res = None
        self._cache[ref] = res
        return res
