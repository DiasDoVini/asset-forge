"""Running exporters (without creating a version)."""
from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .i18n import tr
from .pipeline import ExportContext, ExportParams, get_registry
from .project import Project
from .runner import PipelineError, explain


def run_export(project: Project, ref: str, exporter_id: str, params: dict[str, Any] | None = None,
               out_dir: str | Path | None = None) -> list[Path]:
    exporter = get_registry().exporter(exporter_id)
    asset = project.store.get(ref)
    if not exporter.accepts(asset):
        raise PipelineError(tr("{exporter_id} does not apply to assets of type '{kind}' (accepts {kinds})", exporter_id=exporter_id, kind=asset.kind, kinds=sorted(exporter.kinds or [])))
    try:
        p: ExportParams = exporter.Params.model_validate(params or {})
    except ValidationError as e:
        raise PipelineError(tr("invalid parameters for {exporter_id}:\n{e}", exporter_id=exporter_id, e=explain(e, exporter.Params))) from None
    out = Path(out_dir) if out_dir else Path(tempfile.mkdtemp(prefix="forge-export-"))
    out.mkdir(parents=True, exist_ok=True)
    files = exporter.run(ExportContext(project=project, asset=asset, out_dir=out), p)
    if not files:
        raise PipelineError(tr("{exporter_id} produced no files", exporter_id=exporter_id))
    from .library.register import add_to_export

    return add_to_export(project, asset, files, out)


def zip_files(files: list[Path], dest: Path) -> Path:
    base = Path(*Path(files[0]).parts[:-1]) if len(files) == 1 else Path(_common(files))
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, Path(f).relative_to(base).as_posix())
    return dest


def _common(files: list[Path]) -> str:
    import os

    return os.path.commonpath([str(Path(f).parent) for f in files])
