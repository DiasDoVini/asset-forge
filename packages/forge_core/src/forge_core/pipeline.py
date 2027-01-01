"""Pipeline contract and modality registry.

A modality (package forge_2d, forge_3d, ...) exposes, in the entry point group "forge.modalities",
a `Modality` object (or a callable that returns it):

    # package pyproject.toml
    [project.entry-points."forge.modalities"]
    3d = "forge_3d:modality"

    # forge_3d/__init__.py
    from forge_core.pipeline import Modality, Pipeline, PipelineParams, OutputFile

    class SimplifyParams(PipelineParams):
        target_faces: int = 5000

    class Simplify(Pipeline):
        id = "3d.simplify"
        title = "Simplify mesh"
        resources = {"cpu"}
        kind = "mesh"
        Params = SimplifyParams
        requires_input = True

        def run(self, ctx, params):
            src = ctx.input_files("primary")[0]
            out = ctx.version_dir / "model.glb"
            ...
            return [OutputFile(out, "primary")]

    modality = Modality(name="3d", title="3D", pipelines=[Simplify()])
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from .i18n import tr

if TYPE_CHECKING:
    from .assets import AssetVersion
    from .comfy import ComfyClient
    from .project import Project

log = logging.getLogger("forge")

Resource = Literal["gpu", "cpu"]
Role = Literal["primary", "preview", "texture", "print", "part", "report", "mask", "source"]


class Cancelled(Exception):
    """Raised by ctx.check_cancelled() when the job was cancelled."""


class PipelineParams(BaseModel):
    """Base of the params. `input_asset` accepts "slug", "slug@v003" or a file path."""

    model_config = ConfigDict(extra="forbid")

    input_asset: str | None = Field(default=None, description="input asset: slug, slug@v003 or file path")


@dataclass
class OutputFile:
    path: Path
    role: Role = "primary"
    mime: str | None = None


@dataclass
class Context:
    """Everything a pipeline needs. Created by the runner; pipelines do not create version folders."""

    project: "Project"
    pipeline: "Pipeline"
    version_dir: Path
    slug: str
    version: int
    input: "AssetVersion | None" = None
    input_path: Path | None = None  # when input_asset was a loose file
    comfy_url: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)  # prompt/seed/workflow/extra -> asset.json
    _on_log: Callable[[str], None] | None = None
    _on_progress: Callable[[float, str | None], None] | None = None
    _cancel: threading.Event = field(default_factory=threading.Event)
    _comfy: "ComfyClient | None" = None

    # ---- input ---------------------------------------------------------
    def input_files(self, role: str | None = None) -> list[Path]:
        if self.input is not None:
            return self.project.store.files_of(self.input, role)
        if self.input_path is not None and role in (None, "primary"):
            return [self.input_path]
        return []

    def style(self, modality: str | None = None) -> dict[str, Any]:
        return self.project.style_for(modality or self.pipeline.modality)

    # ---- services ------------------------------------------------------
    @property
    def comfy(self) -> "ComfyClient":
        if self._comfy is None:
            from .comfy import ComfyClient
            from .config import get_settings

            self._comfy = ComfyClient(self.comfy_url or get_settings().comfy_url, cancel_event=self._cancel)
            self._comfy.meta = {"project": self.project.slug, "pipeline": self.pipeline.id, "asset": self.slug,
                                "version": self.version}
            from .content import is_nsfw

            if is_nsfw(self.project):
                from .safety import apply_to_graph

                self._comfy.graph_filter = apply_to_graph
        return self._comfy

    def log(self, msg: str) -> None:
        log.info("[%s] %s", self.pipeline.id, msg)
        if self._on_log:
            self._on_log(msg)

    def progress(self, value: float, message: str | None = None) -> None:
        if self._on_progress:
            self._on_progress(max(0.0, min(1.0, float(value))), message)

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def check_cancelled(self) -> None:
        if self._cancel.is_set():
            raise Cancelled()


class Pipeline:
    id: ClassVar[str]                      # "2d.text2d", "3d.simplify"
    title: ClassVar[str] = ""
    description: ClassVar[str] = ""
    resources: ClassVar[set[str]] = {"gpu"}
    kind: ClassVar[str] = "image"          # kind of the produced asset: image, sprite, mesh, ...
    Params: ClassVar[type[PipelineParams]] = PipelineParams
    requires_input: ClassVar[bool] = False
    # uses input_asset when given (default: same as requires_input). The UI only shows the selector if True.
    accepts_input: ClassVar[bool | None] = None
    # True: the output becomes a new version of the input asset (edit). False: new asset.
    same_asset: ClassVar[bool] = False

    @property
    def modality(self) -> str:
        return self.id.split(".", 1)[0]

    def run(self, ctx: Context, params: PipelineParams) -> list[OutputFile]:
        raise NotImplementedError

    def default_slug(self, params: PipelineParams) -> str:
        """Base name of the new asset. Uses `prompt` by default if it exists."""
        prompt = getattr(params, "prompt", None)
        if prompt:  # first meaningful words: "a frost sword with..." -> "frost-sword-with-glowing"
            words = [w for w in prompt.replace(",", " ").split() if w.lower() not in {"a", "an", "the", "of"}]
            return " ".join(words[:4])
        return self.id.split(".", 1)[-1]

    def edits_input(self, params: PipelineParams) -> bool:
        """Whether this run saves a new version of the input (see `same_asset`)."""
        return self.same_asset

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "modality": self.modality,
            "title": self.title or self.id,
            "description": self.description,
            "resources": sorted(self.resources),
            "kind": self.kind,
            "requires_input": self.requires_input,
            "accepts_input": self.requires_input if self.accepts_input is None else self.accepts_input,
            "same_asset": self.same_asset,
            "params_schema": self.Params.model_json_schema(),
        }


class ExportParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass
class ExportContext:
    """Export does not create a version: it writes files to out_dir (temporary or chosen by the user)."""

    project: "Project"
    asset: "AssetVersion"
    out_dir: Path

    @property
    def version_dir(self) -> Path:
        return self.project.store.version_dir(self.asset.slug, self.asset.version)

    def files(self, role: str | None = None) -> list[Path]:
        return self.project.store.files_of(self.asset, role)

    def style(self, modality: str | None = None) -> dict[str, Any]:
        return self.project.style_for(modality or self.asset.modality)


class Exporter:
    """Converts an asset version into files for download (GIF, sprite sheet, STL...)."""

    id: ClassVar[str]                          # "2d.gif"
    title: ClassVar[str] = ""
    description: ClassVar[str] = ""
    kinds: ClassVar[set[str] | None] = None    # accepted kinds (None = any)
    # by default only assets of the modality itself (kinds may coincide across modalities, e.g. animation)
    any_modality: ClassVar[bool] = False
    # False = only used by specific UIs (e.g. needs data generated in the browser)
    show_in_dialog: ClassVar[bool] = True
    Params: ClassVar[type[ExportParams]] = ExportParams

    @property
    def modality(self) -> str:
        return self.id.split(".", 1)[0]

    def accepts(self, asset: "AssetVersion") -> bool:
        if not self.any_modality and asset.modality != self.modality:
            return False
        return self.kinds is None or asset.kind in self.kinds

    def run(self, ctx: ExportContext, params: ExportParams) -> list[Path]:
        raise NotImplementedError

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title or self.id, "description": self.description,
                "kinds": sorted(self.kinds) if self.kinds else None, "show_in_dialog": self.show_in_dialog,
                "params_schema": self.Params.model_json_schema()}


class NotApplicable(Exception):
    """Raised by an Importer when the file is not in its format (e.g. any JSON): the import
    falls through to the next importer or to the raw copy."""


@dataclass
class ImportContext:
    """Input of an Importer: the external file and the (already reserved) version folder to write the output to."""

    project: "Project"
    src: Path
    version_dir: Path
    slug: str
    version: int
    name: str = ""
    options: dict[str, Any] = field(default_factory=dict)  # format options (e.g. sprite sheet grid)
    meta: dict[str, Any] = field(default_factory=dict)     # kind / modality / extra / name -> asset.json

    def extra(self) -> dict[str, Any]:
        return self.meta.setdefault("extra", {})


class Importer:
    """Converts an external file (aseprite, animated gif, audio, video...) into an asset of the modality, writing
    the same files that its pipelines write (so the viewer/exporters work the same)."""

    id: ClassVar[str]                      # "2d.aseprite"
    title: ClassVar[str] = ""
    description: ClassVar[str] = ""
    exts: ClassVar[set[str]] = set()       # extensions (lowercase, with dot) it handles
    kind: ClassVar[str] = "image"          # default kind; ctx.meta["kind"] overrides
    priority: ClassVar[int] = 0            # the highest wins when more than one importer handles the extension
    Options: ClassVar[type[BaseModel] | None] = None  # options accepted in ctx.options (schema for the UI)

    @property
    def modality(self) -> str:
        return self.id.split(".", 1)[0]

    def accepts(self, path: Path) -> bool:
        return path.suffix.lower() in self.exts

    def run(self, ctx: ImportContext) -> list[OutputFile]:
        raise NotImplementedError

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "modality": self.modality, "title": self.title or self.id,
                "description": self.description, "exts": sorted(self.exts), "kind": self.kind,
                "options_schema": self.Options.model_json_schema() if self.Options else None}


@dataclass
class Modality:
    name: str
    title: str = ""
    pipelines: list[Pipeline] = field(default_factory=list)
    description: str = ""
    exporters: list[Exporter] = field(default_factory=list)
    importers: list[Importer] = field(default_factory=list)
    refiners: list[Any] = field(default_factory=list)   # forge_core.refine.Refiner (advanced generation)
    # (version folder, files, kind) -> extra files: draws the picture of an asset that came without one
    previewer: Callable[[Path, list[OutputFile], str], list[OutputFile]] | None = None


class Registry:
    def __init__(self) -> None:
        self.modalities: dict[str, Modality] = {}
        self.pipelines: dict[str, Pipeline] = {}
        self.exporters: dict[str, Exporter] = {}
        self.importers: dict[str, Importer] = {}
        self.refiners: dict[str, Any] = {}
        self.errors: dict[str, str] = {}

    def add(self, modality: Modality) -> None:
        self.modalities[modality.name] = modality
        for p in [*modality.pipelines, *modality.exporters, *modality.importers, *modality.refiners]:
            if not p.id.startswith(modality.name + "."):
                raise ValueError(tr("{id} must start with '{name}.'", id=p.id, name=modality.name))
        for p in modality.pipelines:
            self.pipelines[p.id] = p
        for e in modality.exporters:
            self.exporters[e.id] = e
        for i in modality.importers:
            self.importers[i.id] = i
        for r in modality.refiners:
            self.refiners[r.id] = r

    def preview(self, modality: str, folder: Path, outputs: list[OutputFile], kind: str,
                log: Callable[[str], None] | None = None) -> list[OutputFile]:
        """Missing preview of a new asset; a picture that fails never loses the asset."""
        m = self.modalities.get(modality)
        if m is None or m.previewer is None:
            return []
        try:
            return m.previewer(folder, outputs, kind)
        except Exception as e:  # noqa: BLE001
            if log:
                log(tr("no preview: {error}", error=f"{type(e).__name__}: {e}"))
            return []

    def importers_for(self, path: Path) -> list[Importer]:
        """Importers that handle the file, from highest to lowest priority."""
        found = [i for i in self.importers.values() if i.accepts(Path(path))]
        return sorted(found, key=lambda i: -i.priority)

    def exporter(self, exporter_id: str) -> Exporter:
        try:
            return self.exporters[exporter_id]
        except KeyError:
            raise KeyError(tr("unknown exporter: {exporter_id}. Available: {exporters}", exporter_id=exporter_id, exporters=sorted(self.exporters))) from None

    def exporters_for(self, asset: "AssetVersion") -> list[Exporter]:
        return [e for e in self.exporters.values() if e.accepts(asset)]

    def load_entry_points(self) -> None:
        """Entry points "forge.modalities" + FORGE_MODALITIES="package.module:attr,..." (local plugins/tests)."""
        import importlib
        import os

        sources: list[tuple[str, Callable[[], Any]]] = [(ep.name, ep.load) for ep in entry_points(group="forge.modalities")]
        for spec in filter(None, (s.strip() for s in os.environ.get("FORGE_MODALITIES", "").split(","))):
            mod_name, _, attr = spec.partition(":")
            sources.append((spec, lambda m=mod_name, a=attr: getattr(importlib.import_module(m), a or "modality")))
        sources.append(("library", lambda: importlib.import_module("forge_core.library.pipelines").modality))
        for name, load in sources:
            try:
                obj = load()
                mod = obj() if callable(obj) and not isinstance(obj, Modality) else obj
                self.add(mod)
            except Exception as e:  # a broken modality does not take down the others
                log.exception(tr("failed to load modality %s"), name)
                self.errors[name] = f"{type(e).__name__}: {e}"

    def get(self, pipeline_id: str) -> Pipeline:
        try:
            return self.pipelines[pipeline_id]
        except KeyError:
            raise KeyError(tr("unknown pipeline: {pipeline_id}. Available: {pipelines}", pipeline_id=pipeline_id, pipelines=sorted(self.pipelines))) from None

    def describe(self) -> list[dict[str, Any]]:
        return [
            {"name": m.name, "title": m.title or m.name, "description": m.description,
             "pipelines": [p.describe() for p in m.pipelines],
             "exporters": [e.describe() for e in m.exporters],
             "importers": [i.describe() for i in m.importers],
             "refiners": [r.describe() for r in m.refiners]}
            for m in self.modalities.values()
        ]


_registry: Registry | None = None


def get_registry() -> Registry:
    global _registry
    if _registry is None:
        _registry = Registry()
        _registry.load_entry_points()
    return _registry


def set_registry(reg: Registry) -> None:
    """For tests."""
    global _registry
    _registry = reg
