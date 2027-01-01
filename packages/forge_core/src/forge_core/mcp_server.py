"""MCP server (stdio). Register it in Claude Code with:

    claude mcp add asset-forge -- uv run --directory "<monorepo root>" forge mcp

Generation results include an image thumbnail so the agent can see what was created.
"""
from __future__ import annotations

import asyncio
import functools
import inspect
import io
import json
import logging
import threading
from pathlib import Path
from typing import Any

from mcp import MCPError
from mcp.server.mcpserver import Context, Image, MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError

from .i18n import tr
from .config import get_settings
from .pipeline import Cancelled, get_registry
from .project import ProjectRegistry, Style


class JobFailed(RuntimeError):
    """A job ended with an error; the message is the one of the job."""


def _run(project, pipeline: str, params: dict[str, Any], *, asset: str | None = None, name: str | None = None,
         tags: list[str] | None = None, on_log=None, folder: str | None = None, category: str | None = None,
         on_progress=None, cancel: threading.Event | None = None):
    """Runs the pipeline in a subprocess, like the server: each job loads the current code (the MCP process lives for the
    agent's session and would keep the code from when it opened) and a native crash does not take MCP down."""
    from .worker import WorkerRequest, describe_exit, run_isolated

    res = run_isolated(WorkerRequest(str(project.root), pipeline, params, asset, name, tags or [], None, folder, category),
                       on_log=on_log, on_progress=on_progress, cancel=cancel)
    if res.ref is None:
        if res.reserved:  # worker died midway: collect the incomplete version
            project.store.sweep_incomplete(only=res.reserved)
        if res.cancelled:
            raise Cancelled()
        raise JobFailed(res.error or tr("worker failure ({describe_exit})", describe_exit=describe_exit(res.exitcode)))
    return project.store.get(res.ref)


def _reason(e: Exception) -> str:
    """What the agent reads: our own errors already are sentences; others keep their type."""
    text = str(e).strip()
    if isinstance(e, Cancelled):
        return tr("the job was cancelled")
    if isinstance(e, KeyError) and len(e.args) == 1:
        text = str(e.args[0])
    if not text:
        return type(e).__name__
    plain = isinstance(e, (JobFailed, ValueError, KeyError, FileNotFoundError)) or type(e).__module__.startswith("forge_")
    return text if plain else f"{type(e).__name__}: {text}"


class ForgeMCP(MCPServer):
    """An MCP server hides what an exception says unless it is a ToolError; here the agent needs it to correct the call."""

    def tool(self, *args: Any, **kw: Any):
        register = super().tool(*args, **kw)

        def decorate(fn):
            if inspect.iscoroutinefunction(fn):
                @functools.wraps(fn)
                async def call(*a: Any, **k: Any) -> Any:
                    try:
                        return await fn(*a, **k)
                    except (ToolError, ResourceError, MCPError):
                        raise
                    except Exception as e:
                        logging.getLogger("forge.mcp").info("%s failed", fn.__name__, exc_info=True)
                        raise ToolError(_reason(e)) from e
            else:
                @functools.wraps(fn)
                def call(*a: Any, **k: Any) -> Any:
                    try:
                        return fn(*a, **k)
                    except (ToolError, ResourceError, MCPError):
                        raise
                    except Exception as e:
                        logging.getLogger("forge.mcp").info("%s failed", fn.__name__, exc_info=True)
                        raise ToolError(_reason(e)) from e
            register(call)
            return fn
        return decorate


mcp = ForgeMCP(
    "asset-forge",
    instructions=(
        "Asset Forge generates and edits 2D/3D assets, audio (SFX, music, retro sounds), VFX (shaders, particles) "
        "and video (Wan 2.2: generate, animate, extend, regenerate segments, edit) for games locally (ComfyUI). "
        "Flow: list_projects/create_project -> get_project (read style.system_prompt and follow it when writing "
        "prompts) -> list_pipelines -> run_pipeline. Assets are referenced as 'slug' or 'slug@v003'; use input_asset "
        "in params to edit/derive from an existing asset (edits save a new version of the same asset; for a separate "
        "variation pass asset='<new-slug>'). Organize with folders/categories (list_folders, organize_assets). For "
        "demanding results use advanced generation (list_refiners, refine_start, refine_review): generate, evaluate "
        "the previews and ask for adjustments until it is good. The project style is applied automatically by the "
        "pipelines; describe only the content in the prompt. Long jobs: run_pipeline with wait=0 (or run_batch) answers with a "
        "job_id, then job_status waits for it. VFX: you can write the shader yourself (vfx.shader with "
        "code = GLSL 'vec4 effect(vec2 uv)' + uniform_defs; the server compiles it and returns the error per line) "
        "or the particle system (vfx.particles with definition = JSON). Audio: audio.sfx/audio.music need the models "
        "downloaded; audio.retro (sfxr) and audio.edit run on CPU. 3d.cloud_* spend credits of the user's paid Meshy or "
        "Tripo account: run them only when the user asks for that service. Projects marked 18+ (nsfw) do not send previews "
        "to the agent and only the user can change this mode. Creator Souls (list_souls, soul_search, attach_soul) "
        "bring the style and references of a collection: with a Soul attached, prefer 2d.soul to generate in its "
        "style. Exact pixel art (locked canvas/pivot/palette): pixel_config → write a pixel map → run_pipeline "
        "pixel.map (or pixel.fit to fit an image) → read extra.validation / pixel_validate until it passes. "
        "Game maps (top-down, terrain + paths + regions + objects + rule-based scatter): map_catalog → run_pipeline "
        "map.generate (template + theme, optional fill prompt) → map_get to read/edit the document → run_pipeline "
        "map.build with doc (or map.fill with a prompt, map.link to use assets, also from other projects as "
        "'other-project:slug') → map_asset_plan to generate the missing props in the project style → export_asset "
        "with map.godot, map.unity, map.unreal or map.tiled. "
        "Hard-surface 3D (props, furniture, architecture, mechanical parts): model it yourself, exactly and without a GPU: "
        "modeling_guide -> run_pipeline 3d.script with code = the script -> look at the preview, fix and run again with "
        "input_asset (new version); asset('slug') in the script uses a model of the project. Organic shapes: 3d.image_to_3d; describe "
        "how many pieces there are and where each one is, not only the number, and use `remove` for things the character is holding. "
        "Fixing a model without generating again: 3d.cut (take a piece off), 3d.flatten (remove a lump the AI invented), 3d.recolor "
        "and 2d.recolor (one color, try preview_only first). 2d.contact_sheet puts versions side by side to choose. Unreal: export "
        "with 3d.fbx (purpose unreal_static: front, pivot and sockets) or 3d.unreal_kit for a scene of repeated pieces. "
        "Before generating a common object, material or sky, look for a free ready-made one with library_search and add it with "
        "library_add; generate only what is missing. license_report lists the sources, licenses and credits of a project."
    ),
)


def _projects() -> ProjectRegistry:
    s = get_settings()
    s.projects_dir.mkdir(parents=True, exist_ok=True)
    return ProjectRegistry(s.projects_dir)


def _asset_view(project, av) -> dict[str, Any]:
    d = av.model_dump(mode="json", exclude={"params"})
    d["ref"] = av.ref
    vdir = project.store.version_dir(av.slug, av.version)
    d["files"] = [{"path": str(vdir / f["path"]), "role": f["role"], "mime": f["mime"]} for f in d["files"]]
    return d


def _thumb(path: Path, max_side: int = 512) -> Image | None:
    try:
        from PIL import Image as PILImage

        im = PILImage.open(path)
        im.load()
        w, h = im.size
        if max(w, h) < 256:  # small pixel art: upscale without smoothing to stay legible
            k = max(1, 256 // max(w, h))
            im = im.resize((w * k, h * k), PILImage.NEAREST)
        else:
            im.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return Image(data=buf.getvalue(), format="png")
    except Exception:
        return None


def _with_preview(project, av, include_image: bool = True) -> list[Any]:
    from .content import is_nsfw

    out: list[Any] = [json.dumps(_asset_view(project, av), ensure_ascii=False, indent=2)]
    if is_nsfw(project):  # 18+ project: the agent does not receive images
        include_image = False
        out.append("(18+ project: previews are not sent to the agent; see them in the UI)")
    if (av.extra or {}).get("ip_terms"):
        from . import ip_terms

        out.append(ip_terms.warning(av.extra["ip_terms"]))
    if include_image:
        pv = av.preview()
        if pv:
            # sheets with several views need more pixels to be judged
            img = _thumb(project.store.file_path(av, pv), 896 if av.modality == "3d" or av.pipeline == "2d.contact_sheet" else 512)
            if img:
                out.append(img)
    return out


@mcp.tool()
def list_projects() -> list[dict[str, Any]]:
    """Lists projects (slug, name, style)."""
    return [p.summary() for p in _projects().list()]


@mcp.tool()
def create_project(slug: str, name: str = "", description: str = "", style_prompt: str = "",
                   negative_prompt: str = "", system_prompt: str = "", palette: list[str] | None = None,
                   modality_settings: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Creates a project. style_prompt is appended to every generation; system_prompt guides agents when writing prompts;
    palette (hex) forces the colors in the pixelizer; modality_settings e.g.: {"2d": {"size": 64, "pixel_art": true}}."""
    style = Style(prompt=style_prompt, negative=negative_prompt, system_prompt=system_prompt, palette=palette or [])
    p = _projects().create(slug, name=name or slug, description=description, style=style, **(modality_settings or {}))
    return p.summary()


@mcp.tool()
def get_project(project: str) -> dict[str, Any]:
    """Full project configuration (global style and per-modality blocks)."""
    return _projects().resolve(project).summary()


@mcp.tool()
def update_project(project: str, values: dict[str, Any]) -> dict[str, Any]:
    """Changes project.yaml by dotted path, e.g. {"style.prompt": "...", "2d.size": 32}."""
    p = _projects().resolve(project)
    for k, v in values.items():
        p.set_value(k, v)
    return p.summary()


@mcp.tool()
def add_reference(project: str, file_path: str) -> dict[str, Any]:
    """Copies an image into the project's refs/ and adds it to the style references."""
    p = _projects().resolve(project)
    return {"ref": p.add_ref(Path(file_path)), "refs": p.config.style.refs}


@mcp.tool()
def list_pipelines(modality: str | None = None) -> list[dict[str, Any]]:
    """Available pipelines with the JSON schema of the parameters."""
    reg = get_registry()
    return [p.describe() for p in reg.pipelines.values() if not modality or p.modality == modality]


def _job(project, pipeline: str, params: dict[str, Any], asset: str | None = None, name: str | None = None,
         tags: list[str] | None = None, folder: str | None = None, category: str | None = None, retry_of: str | None = None):
    request = {"project": project.slug, "pipeline": pipeline, "params": params, "asset": asset, "name": name, "tags": tags,
               "retry_of": retry_of}
    return request, lambda r: _run(project, pipeline, params, asset=asset, name=name, tags=tags, on_log=r.log.append,
                                   on_progress=r.log.progress, cancel=r.cancel, folder=folder, category=category)


async def _result(job_id: str, wait: float, ctx: Context | None, include_image: bool) -> list[Any]:
    """Waits up to `wait` seconds telling the progress; the asset when it ended, the state of the job otherwise."""
    from . import mcp_jobs

    loop = asyncio.get_running_loop()

    def news(value: float, message: str) -> None:
        if ctx is not None:
            asyncio.run_coroutine_threadsafe(ctx.report_progress(round(100 * value, 1), 100, message or None), loop)

    ended = await asyncio.to_thread(mcp_jobs.wait, job_id, max(0.0, wait), news)
    r = mcp_jobs.get(job_id)
    if ended and r is not None:
        if r.error is not None:
            raise r.error
        return _with_preview(_projects().resolve(mcp_jobs.status(job_id)["project"]), r.asset, include_image)
    state = mcp_jobs.status(job_id)
    if state["status"] == "done" and state.get("result"):
        p = _projects().resolve(state["project"])
        return [json.dumps(state, ensure_ascii=False, indent=2), *_with_preview(p, p.store.get(state["result"]), include_image)]
    if state["status"] in ("queued", "running"):
        state["next"] = "still working: call job_status with this job_id to wait for it, or cancel_job to stop it"
    return [json.dumps(state, ensure_ascii=False, indent=2)]


@mcp.tool(name="run_pipeline", structured_output=False)
async def run_pipeline_tool(project: str, pipeline: str, params: dict[str, Any] | None = None,
                            asset: str | None = None, name: str | None = None,
                            tags: list[str] | None = None, include_image: bool = True,
                            folder: str | None = None, category: str | None = None, wait: float = 1500,
                            ctx: Context | None = None) -> list[Any]:
    """Runs a pipeline (e.g. "2d.text2d") and returns the new version (files + thumbnail).
    params follows the schema from list_pipelines; params.input_asset = "slug" or "slug@v003" uses an asset as input.

    LONG JOBS: wait = seconds to stay in the call. wait=0 answers at once with a job_id; when the time is over the job goes on and
    the answer is its job_id too. Follow it with job_status, stop it with cancel_job. If your program gives up on a call, the job
    is still running: find it with list_jobs instead of starting it again. Jobs end when this agent session closes.

    WHERE THE RESULT IS SAVED:
    - Pipelines with same_asset=true (2d.edit, 2d.enhance, 2d.remove_bg, 2d.pixelize, 2d.anim_edit...) save by
      default a NEW VERSION of the input asset — right for corrections/adjustments of the same asset.
    - For a DERIVED variation (another pose, close-up, another object from this one), pass `asset` with a new
      slug (e.g. asset="royal-knight-sitting-pose"): creates a separate asset, with parent = input and the same
      folder/category as the input.
    - Pipelines with same_asset=false (text2d, image2d, animate, view...) always create a new asset; `asset` only
      chooses the name (if the slug already exists, it becomes a new version of it).
    folder/category organize the asset (default: inherits from the input)."""
    from . import mcp_jobs

    p = _projects().resolve(project)
    job, = mcp_jobs.start([_job(p, pipeline, params or {}, asset, name, tags, folder, category)])
    return await _result(job.id, wait, ctx, include_image)


@mcp.tool()
def run_batch(project: str, runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Queues several pipeline runs at once and answers right away with a job_id for each: many pieces of a set, seeds of an
    image, scripts of a level kit. They run one after the other; one that fails does not stop the others. Each run:
    {"pipeline": "...", "params": {...}, "asset": "slug", "name", "tags", "folder", "category"} (as in run_pipeline).
    Follow them with job_status."""
    from . import mcp_jobs

    p = _projects().resolve(project)
    known = {"pipeline", "params", "asset", "name", "tags", "folder", "category"}
    if not runs:
        raise ValueError(tr("the list of runs is empty"))
    for i, run in enumerate(runs):
        if not run.get("pipeline") or set(run) - known:
            raise ValueError(tr("run {n}: needs pipeline and accepts only {names}", n=i + 1, names=", ".join(sorted(known))))
        get_registry().get(run["pipeline"])
    jobs = mcp_jobs.start([_job(p, r["pipeline"], r.get("params") or {}, r.get("asset"), r.get("name"), r.get("tags"), r.get("folder"),
                                r.get("category")) for r in runs])
    return [{"job_id": j.id, "pipeline": r["pipeline"], "asset": r.get("asset")} for j, r in zip(jobs, runs)]


@mcp.tool(structured_output=False)
async def job_status(job_id: str | list[str], wait: float = 0, include_image: bool = True, ctx: Context | None = None) -> list[Any]:
    """State of a job from run_pipeline, run_batch, the UI or the CLI: progress, last log lines and, when it is done, the asset
    with its preview. wait = seconds to wait for it to end (up to 1500). With a list of ids: a summary of each, without pictures,
    waiting for all of them."""
    from . import mcp_jobs

    wait = min(wait, mcp_jobs.WAIT)
    if isinstance(job_id, list):
        end = asyncio.get_running_loop().time() + wait
        for j in job_id:
            left = end - asyncio.get_running_loop().time()
            if left > 0:
                await _wait(j, left, ctx)
        return [json.dumps([mcp_jobs.status(j) for j in job_id], ensure_ascii=False, indent=2)]
    return await _result(job_id, wait, ctx, include_image)


async def _wait(job_id: str, seconds: float, ctx: Context | None) -> None:
    from . import mcp_jobs

    loop = asyncio.get_running_loop()
    await asyncio.to_thread(mcp_jobs.wait, job_id, seconds, lambda v, m: ctx and asyncio.run_coroutine_threadsafe(
        ctx.report_progress(round(100 * v, 1), 100, m or None), loop))


@mcp.tool()
def cancel_job(job_id: str) -> dict[str, Any]:
    """Stops a job started in this session with run_pipeline or run_batch."""
    from . import mcp_jobs

    if not mcp_jobs.cancel(job_id):
        state = mcp_jobs.status(job_id)
        if state["status"] in ("queued", "running"):
            raise ValueError(tr("this job belongs to another program: cancel it where it was started"))
        return state
    mcp_jobs.wait(job_id, 20)
    return mcp_jobs.status(job_id)


@mcp.tool()
def list_jobs(project: str | None = None, failed_only: bool = False, limit: int = 20) -> list[dict[str, Any]]:
    """Job history (UI, CLI and MCP) with parameters and error — use it to repeat something that failed."""
    from .jobstore import default_store

    rows = default_store().list(project=project, status="error,cancelled" if failed_only else None, limit=limit)
    for r in rows:
        r["log_tail"] = r.pop("logs")[-10:]
    return rows


@mcp.tool(structured_output=False)
async def retry_job(job_id: str, params: dict[str, Any] | None = None, new_seed: bool = False,
                    include_image: bool = True, wait: float = 1500, ctx: Context | None = None) -> list[Any]:
    """Repeats a job from the history with the same parameters; `params` overrides fields; new_seed=True generates a variation.
    wait: as in run_pipeline."""
    from . import mcp_jobs
    from .jobstore import default_store

    old = default_store().get(job_id)
    if not old:
        raise ValueError(tr("job not found: {job_id}", job_id=job_id))
    req = old["request"]
    merged = {**req.get("params", {}), **(params or {})}
    if new_seed:
        merged.pop("seed", None)
    p = _projects().resolve(req["project"])
    job, = mcp_jobs.start([_job(p, req["pipeline"], merged, req.get("asset"), req.get("name"), req.get("tags"), retry_of=job_id)])
    return await _result(job.id, wait, ctx, include_image)


@mcp.tool()
def list_assets(project: str, query: str = "", modality: str | None = None, kind: str | None = None,
                tag: str | None = None, base: str | None = None, folder: str | None = None,
                recursive: bool = True, category: str | None = None) -> list[dict[str, Any]]:
    """Lists the latest version of each asset (search in name/prompt/tags). base="knight" lists the
    derivatives of another asset, e.g. a character's animations (kind="animation")."""
    p = _projects().resolve(project)
    rows = p.store.search(q=query, modality=modality, kind=kind, tag=tag, base=base, folder=folder,
                          recursive=recursive, category=category)
    for r in rows:
        vdir = p.store.version_dir(r["slug"], r["version"])
        r["primary_path"] = str(vdir / r["primary_file"]) if r.get("primary_file") else None
    return rows


@mcp.tool(structured_output=False)
def get_asset(project: str, ref: str, include_image: bool = True, all_versions: bool = False) -> list[Any]:
    """Metadata and files of an asset (ref = slug or slug@v003), with thumbnail."""
    p = _projects().resolve(project)
    if all_versions:
        return [json.dumps([_asset_view(p, v) for v in p.store.versions(ref.split("@")[0])], ensure_ascii=False, indent=2)]
    return _with_preview(p, p.store.get(ref), include_image)


@mcp.tool()
def export_asset(project: str, ref: str, exporter: str | None = None, params: dict[str, Any] | None = None,
                 out_dir: str | None = None) -> dict[str, Any]:
    """Exports an asset without creating a version (e.g. "2d.gif", "2d.sheet" with Aseprite JSON, "2d.frames").
    Without `exporter`, lists the applicable exporters with their parameters. Returns the generated paths."""
    from .export import run_export

    p = _projects().resolve(project)
    if not exporter:
        return {"exporters": [e.describe() for e in get_registry().exporters_for(p.store.get(ref))]}
    files = run_export(p, ref, exporter, params or {}, out_dir)
    return {"files": [str(f) for f in files]}


@mcp.tool()
def import_file(project: str, file_path: str, asset: str | None = None, modality: str | None = None,
                kind: str | None = None, tags: list[str] | None = None, folder: str | None = None,
                category: str | None = None, name: str | None = None,
                options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Imports a local file as an asset (new, or a new version of `asset`). modality/kind are
    inferred from the extension if omitted (meshes -> 3d/mesh, images -> 2d/image). Formats with an importer are
    converted: .aseprite/.ase, animated GIF/APNG/WebP, grid sprite sheet (`options`: columns, rows,
    cell_width, cell_height, margin, spacing, fps...), audio (waveform), video (poster), JSON particles...
    `list_import_formats` shows each one's options.
    Pass `asset` (slug, e.g. "royal-knight-concept") — recommended. Without it the slug comes from the file name, or from the
    source folder when the name is generic (image.png, ComfyUI_0001_.png). `name` is the display name."""
    p = _projects().resolve(project)
    av = p.store.import_file(Path(file_path), slug=asset, modality=modality, kind=kind, tags=tags,
                             folder=folder, category=category, name=name or "", options=options)
    return _asset_view(p, av)


@mcp.tool()
def list_import_formats() -> list[dict[str, Any]]:
    """Formats importable by `import_file`: importer id, extensions, modality and options schema."""
    return [i.describe() for i in get_registry().importers.values()]


@mcp.tool()
def tag_asset(project: str, ref: str, tags: list[str], name: str | None = None, notes: str | None = None) -> dict[str, Any]:
    """Adds tags (and optionally name/notes) to a version."""
    p = _projects().resolve(project)
    av = p.store.get(ref)
    av = p.store.update_meta(av.ref, tags=sorted(set(av.tags) | set(tags)), name=name, notes=notes)
    return _asset_view(p, av)


@mcp.tool()
def modeling_guide(topic: str = "") -> str:
    """The language of 3d.script (Sculta), to model 3D objects by writing a script: no Blender, no GPU. Read it once without a
    topic; "patterns" shows how to build detailed objects. Topics: patterns, deform, curves, uv, remesh, scene, stdlib, limits.
    Then: run_pipeline("3d.script", {"code": "<script>"}, asset="<name>") (or code_file with a path; asset("slug") inside the script uses
    a model of the project); every named part is exported, z is up, the model stands on
    z=0. An invalid script fails with the reason. Look at the preview and refine 2-3 times, sending the complete script with input_asset."""
    from forge_3d import sculta

    return sculta.spec(topic) if topic else f"{sculta.GUIDE}\n{sculta.spec()}"


@mcp.tool()
def list_folders(project: str) -> dict[str, Any]:
    """Project folders (with number of assets) and available categories (id, name, color)."""
    p = _projects().resolve(project)
    counts = p.store.folder_counts()
    paths = sorted(set(p.config.folders) | {f for f in counts if f}, key=str.lower)
    return {"root_count": counts.get("", 0), "folders": [{"path": f, "count": counts.get(f, 0)} for f in paths],
            "categories": [c.model_dump() for c in p.config.categories]}


@mcp.tool()
def organize_assets(project: str, slugs: list[str], folder: str | None = None, category: str | None = None,
                    clear_category: bool = False) -> list[dict[str, Any]]:
    """Moves assets to a folder (e.g. "Characters/Knight"; "" = root) and/or sets the category
    (id from list_folders.categories). Use it to group everything of the same character/object."""
    from .project import normalize_folder

    p = _projects().resolve(project)
    out = [{"slug": s, **p.store.set_meta(s.split("@")[0], folder=folder, category=category,
                                          clear_category=clear_category).model_dump()} for s in slugs]
    f = normalize_folder(folder) if folder else ""
    if f and f not in p.config.folders:
        p.config.folders.append(f)
        p.save()
    return out


# ---- advanced generation (generate -> evaluate -> adjust loop) ------------------

def _refine_out(project, s, include_images: bool = True) -> list[Any]:
    from .refine import session_dir, session_view

    from .content import is_nsfw

    v = session_view(project, s, abs_paths=True)
    out: list[Any] = [json.dumps(v, ensure_ascii=False, indent=2, default=str)]
    if is_nsfw(project):
        include_images = False
    if include_images and s.iterations:
        it = s.iterations[-1]
        for pv in it.previews[:6]:
            img = _thumb(session_dir(project, s.id) / pv.path, 768)
            if img:
                out += [f"preview — {pv.label}", img]
    if s.status == "awaiting_review":
        out.append("NEXT STEP: evaluate the previews against the brief and call refine_review (verdict accept, or "
                   "revise/restart with next_pipeline + next_params from the catalog in list_refiners).")
    return out


@mcp.tool()
def list_refiners() -> dict[str, Any]:
    """Advanced generation refiners (e.g. "2d.asset", "3d.model") with the catalog of adjustment actions
    and each one's schema. Also says whether the automatic critic (Claude API) is available."""
    from .critic import api_available

    ok, why = api_available()
    return {"refiners": [r.describe() for r in get_registry().refiners.values()],
            "api_critic": {"available": ok, "detail": why}}


@mcp.tool(structured_output=False)
async def refine_start(project: str, refiner: str, prompt: str, references: list[str] | None = None,
                       criteria: list[str] | None = None, max_iterations: int = 6, target_score: float = 8.0,
                       critic: str = "agent", title: str = "", asset: str | None = None,
                       folder: str | None = None, category: str | None = None,
                       options: dict[str, Any] | None = None) -> list[Any]:
    """Starts an advanced generation: generates, evaluates and refines until satisfactory.
    critic="agent" (default): YOU are the critic — this call runs the 1st iteration and returns the previews; evaluate and
    call refine_review until you accept. critic="api": Claude via API evaluates on its own in the background (needs
    credentials); follow with refine_status. references: images (slug@vN or paths). Each iteration becomes a
    version of the same asset."""
    import threading

    from .refine import Brief, RefineEngine

    p = _projects().resolve(project)
    eng = RefineEngine(p)
    brief = Brief(prompt=prompt, references=references or [], criteria=criteria or [],
                  max_iterations=max_iterations, target_score=target_score, params=options or {})
    s = eng.create(refiner, brief, critic="api" if critic == "api" else "manual", title=title, asset=asset,
                   folder=folder, category=category)
    if critic == "api":
        threading.Thread(target=eng.run_until_pause, args=(s.id,), daemon=True).start()
        return [json.dumps({"id": s.id, "asset": s.asset, "status": "running",
                            "next": "use refine_status(project, id) to follow along"}, ensure_ascii=False)]
    s = await asyncio.to_thread(eng.step, s.id)
    return _refine_out(p, s)


@mcp.tool(structured_output=False)
async def refine_review(project: str, session_id: str, score: float, verdict: str, summary: str = "",
                        issues: list[str] | None = None, next_pipeline: str | None = None,
                        next_params: dict[str, Any] | None = None, note: str = "") -> list[Any]:
    """Evaluates the last iteration and (if not accepting) already runs the next one. verdict: "accept" ends;
    "revise" adjusts from the result ("$current" as input_asset); "restart" generates again (use "$reference").
    next_pipeline/next_params: an action from the refiner's catalog; placeholders "$current", "$best",
    "$reference", "$references". Returns the new previews."""
    from .refine import Action, RefineEngine, Review

    p = _projects().resolve(project)
    eng = RefineEngine(p)
    action = Action(pipeline=next_pipeline, params=next_params or {}, note=note) if next_pipeline else None
    s = eng.review(session_id, Review(score=score, verdict=verdict, summary=summary, issues=issues or [],
                                      next_action=action, reviewer="agent"))
    if s.status == "ready":
        s = await asyncio.to_thread(eng.step, session_id)
    return _refine_out(p, s)


@mcp.tool(structured_output=False)
def refine_status(project: str, session_id: str, include_images: bool = True) -> list[Any]:
    """State of an advanced generation session (iterations, notes, issues, previews of the last iteration)."""
    from .refine import load_session

    p = _projects().resolve(project)
    return _refine_out(p, load_session(p, session_id), include_images)


@mcp.tool()
def refine_list(project: str) -> list[dict[str, Any]]:
    """The project's advanced generation sessions (most recent first)."""
    from .refine import list_sessions

    p = _projects().resolve(project)
    return [{"id": s.id, "title": s.title, "refiner": s.refiner, "status": s.status, "critic": s.critic,
             "iterations": len(s.iterations), "best": s.best, "final": s.final, "message": s.message}
            for s in list_sessions(p)]


@mcp.tool()
def refine_cancel(project: str, session_id: str) -> dict[str, Any]:
    """Cancels a session (keeps the versions already generated)."""
    from .refine import RefineEngine

    s = RefineEngine(_projects().resolve(project)).cancel(session_id)
    return {"id": s.id, "status": s.status, "final": s.final}


@mcp.tool(structured_output=False)
def character_build(project: str, name: str | None = None, include_images: bool = True) -> list[Any]:
    """State of a character being built by parts (pipeline 3d.character_parts): every step with its status, asset and
    preview image, what waits for your review and what runs next. Without a name: the project's builds.

    To start: run_pipeline("3d.character_parts", {"input_asset": "<concept>", "items": [...], "cape": {...}}, asset="<name>").
    Then look at the previews here and go on with run_pipeline("3d.character_parts", {"approve": ["head_ref"], "redo":
    ["body_ref"]}, asset="<name>") until finished. Check: the face is the concept's face; empty hands with separate fingers; no
    neck gap; items at the right size and place (adjust items[].placement, head_fit); the poses do not tear."""
    from forge_3d.character_parts import flow

    from .content import is_nsfw

    p = _projects().resolve(project)
    if not name:
        return [json.dumps([{k: v[k] for k in ("name", "concept", "waiting", "finished")} for v in map(flow.view, flow.listed(p))],
                           ensure_ascii=False)]
    try:
        v = flow.view(flow.load(p, name))
    except KeyError:
        raise ValueError(tr("character build not found: {name}", name=name))
    out: list[Any] = [json.dumps(v, ensure_ascii=False, default=str)]
    if include_images and not is_nsfw(p):
        wanted = v["waiting"] or [s["id"] for s in v["steps"] if s["preview"]][-1:]
        for s in v["steps"]:
            img = _thumb(flow.folder(p) / s["preview"], 1024) if s["id"] in wanted and s["preview"] else None
            if img:
                out += [s["id"], img]
    return out


# ---------------------------------------------------------------- creator souls

@mcp.tool()
def list_souls() -> list[dict[str, Any]]:
    """Library Creator Souls (reference packs with derived style) and which projects they are attached to."""
    from .souls import get_library

    attached: dict[str, list[str]] = {}
    for p in _projects().list():
        for ref in p.config.souls:
            attached.setdefault(ref.id, []).append(p.slug)
    return [{"id": s.id, "name": s.manifest.name, "status": s.manifest.status, "count": s.manifest.count,
             "categories": s.manifest.categories, "style": s.manifest.style.prompt, "nsfw": s.manifest.nsfw,
             "projects": attached.get(s.id, [])} for s in get_library().list()]


@mcp.tool(structured_output=False)
def soul_search(query: str, soul: str | None = None, project: str | None = None, k: int = 4,
                include_images: bool = True) -> list[Any]:
    """Searches references in a Soul (or in the Souls attached to the project). Each result has `ref` (soul:<id>/<ref>),
    which can go in reference_assets / input_asset of any pipeline (e.g. 2d.image2d, 2d.edit, 2d.soul)."""
    from .souls import get_library, soul_context

    if soul:
        pairs = [(get_library().get(soul), 1.0)]
    elif project:
        pairs = soul_context(_projects().resolve(project))
    else:
        raise ValueError(tr("provide soul or project"))
    out: list[Any] = []
    for s, _ in pairs:
        res = s.retrieve(query, k)
        rows = [{"ref": f"soul:{s.id}/{r['id']}", "name": r.get("name") or r["stem"], "category": r["category"],
                 "size": [r.get("fw"), r.get("fh")], "score": r["score"]} for r in res]
        out.append(json.dumps({"soul": s.id, "results": rows}, ensure_ascii=False, indent=2))
        if include_images and not s.manifest.nsfw:
            for r in res:
                img = _thumb(s.ref_path(r["id"]), 256)
                if img:
                    out += [f"{r.get('name') or r['stem']} ({r['category']})", img]
    return out


@mcp.tool()
def attach_soul(project: str, soul: str, strength: float = 0.8) -> dict[str, Any]:
    """Attaches a Creator Soul to the project (style + palette + automatic references). strength 0..1."""
    p = _projects().resolve(project)
    p.attach_soul(soul, strength)
    return {"project": p.slug, "souls": [s.model_dump() for s in p.config.souls]}


# ---------------------------------------------------------------- pixel studio

@mcp.tool()
def pixel_config(project: str) -> dict[str, Any]:
    """Locked palette (core + groups) and asset specs (canvas, pivot from the BOTTOM-left corner, safe
    area, outline, limits) of the project. Use before writing a pixel map for pixel.map."""
    from forge_pixel import config

    p = _projects().resolve(project)
    pal = config.load_palette(p)
    return {"palette": {"core": pal.core, "groups": pal.groups},
            "specs": {k: s.model_dump(mode="json") for k, s in config.load_specs(p).items()},
            "pixel_map_format": {"format": "asset-forge-pixelmap/1", "width": "W", "height": "H",
                                 "legend": {"k": "#0b0a12"}, "rows": "H strings of W chars, top to bottom; '.' = transparent",
                                 "outline": {"auto": True, "color": "#0b0a12"}, "side": "null|L|R", "shade_L": 0.78}}


@mcp.tool()
def pixel_validate(project: str, asset: str, spec: str | None = None, references: list[str] | None = None,
                   material: str | None = None, tags: list[str] | None = None, autotile: bool = False) -> str:
    """Runs the Pixel Studio validators on an asset (canvas, binary alpha, palette, outline, islands, safe area,
    anchor, tileable, colors, coverage, name, L/R pair, material color, per-tag rules) and returns the report in
    markdown. autotile=True validates a pixel.autotile set (16 masks: seams and test map)."""
    from forge_pixel.api import validate_asset, validate_autotile_asset

    p = _projects().resolve(project)
    if autotile:
        return validate_autotile_asset(p, asset).to_markdown()
    rep = validate_asset(p, asset, spec, references, material=material, tags=tags)
    return rep.to_markdown()


@mcp.tool()
def map_catalog() -> dict[str, Any]:
    """Map templates (moba, moba_vr, battle_royale, island, highlands, river_valley, town, arena, blank), themes (materials, lighting,
    scatter, names, asset prompts), shapes and bodies (any outline, see map.shape), object kinds, material presets, fill presets and model kits (map.kit), plus the document format.
    Use before run_pipeline map.generate / map.build."""
    from forge_map import fill, kinds, materials, outline, templates, themes
    from forge_map.kit import KITS, installed

    from .config import get_settings

    return {"templates": [t.describe() for t in templates.TEMPLATES.values()],
            "themes": [t.describe() for t in themes.THEMES.values()],
            "kinds": [k.to_dict() for k in kinds.KINDS.values()],
            "kits": [{"id": k.id, "title": k.title, "installed": installed(k, get_settings().projects_dir), "license": k.license,
                      "project": k.project} for k in KITS.values()],
            "materials": sorted(materials.PRESETS),
            "fill_presets": {p.id: list(p.keywords[:5]) for p in fill.PRESETS.values()},
            **outline.described(),
            "shape_params": "map.generate and map.shape take shape, length, rings (points of any drawing), outline_asset (silhouette "
                            "of a 2D asset), ready_outline (country or state), body, thickness, side_material, around",
            "document": {"format": "asset-forge-map/1", "units": "meters; origin top-left, x right, y down",
                         "rotation": "degrees clockwise seen from above",
                         "sections": ["outline", "body", "terrain", "materials", "paint", "paths", "regions", "objects", "scatter",
                                      "layers", "teams", "look"],
                         "edit": "map_get -> change the JSON -> run_pipeline map.build {input_asset, doc}"}}


@mcp.tool()
def map_get(project: str, ref: str, include_image: bool = True) -> list[Any]:
    """The editable document (asset-forge-map/1) of a map asset, its validation report and the top-down render."""
    p = _projects().resolve(project)
    av = p.store.get(ref)
    files = {f.path: p.store.file_path(av, f) for f in av.files}
    out: list[Any] = []
    if "map.json" in files:
        out.append(files["map.json"].read_text(encoding="utf-8"))
    if "report.md" in files:
        out.append(files["report.md"].read_text(encoding="utf-8"))
    return out + _with_preview(p, av, include_image)[1:]


@mcp.tool()
def map_asset_plan(project: str, ref: str, target: str = "auto", kinds: list[str] | None = None,
                   concepts: bool = False) -> dict[str, Any]:
    """Generation jobs (pipeline + params) for the object kinds of a map that still have no asset, in the project
    style (2d.soul when a Creator Soul is attached). target: auto | 2d | 3d. Run each job with run_pipeline, then
    run_pipeline map.link {input_asset: ref, assets: {kind: new-asset}}. concepts=true plans 3D models in two steps for
    each kind: run `concept` (a picture; review it, run again if it is wrong), then `model` with input_asset = that
    picture's asset. An item with depends_on edits that item's picture (input_asset = it)."""
    import forge_map.doc as mdoc
    from forge_map import asset_plan

    p = _projects().resolve(project)
    av = p.store.get(ref)
    f = next(f for f in av.files if f.path == "map.json")
    d = mdoc.parse(p.store.file_path(av, f).read_text(encoding="utf-8"))
    souls = bool(getattr(p.config, "souls", None))
    if concepts:
        return {"souls": souls, "items": asset_plan.batch(d, souls=souls, kinds=kinds)}
    return {"souls": souls, "jobs": asset_plan.plan(d, souls=souls, target=target, kinds=kinds)}  # type: ignore[arg-type]


@mcp.tool()
def library_search(query: str = "", type: str = "", style: str = "", source: str = "", collection: str = "", limit: int = 12,
                   offset: int = 0) -> dict[str, Any]:
    """Searches free, ready-made assets (CC0) that can be added to a project: 3D models, PBR materials, HDRI skies and packs.
    USE IT BEFORE GENERATING: a good ready asset is faster and more consistent than a generated one; generate only the gaps.
    query in English, 1-3 words ("barrel", "mossy rock"). type: model, material, hdri or pack. style: lowpoly (KayKit) or
    realistic (Poly Haven, ambientCG): keep to one style per project. source: polyhaven, ambientcg or kaykit.
    collection: a set that matches visually. A search without query and collection also returns the collections (each with a
    style_prompt for what you generate to fill the gaps) and the sources where the user has to download by hand.
    Add a result with library_add(item=id)."""
    from .library import service

    r = service.search(query, type, style, source, "", collection, "", max(0, offset), max(1, min(40, limit)))
    keep = ("id", "type", "title", "author", "style", "group", "count", "polygons", "size_mm", "url")
    out: dict[str, Any] = {"items": [{**{k: i[k] for k in keep if i[k]}, "license": i["license"]["name"], "tags": i["tags"][:8]}
                                     for i in r["items"]], "total": r["total"], "more": r["more"], "errors": r["errors"]}
    if not query and not collection:
        s = service.sources()
        out["collections"] = [{k: c[k] for k in ("id", "title", "description", "style", "style_prompt")} for c in s["collections"]]
        out["download_by_hand"] = [{k: x[k] for k in ("title", "home", "description", "why")} for x in s["import"]]
    return out


@mcp.tool(structured_output=False)
async def library_add(project: str, item: str, variant: str | None = None, name: str | None = None, folder: str | None = None,
                      category: str | None = None, include_image: bool = True, asset: str | None = None, wait: float = 1500,
                      ctx: Context | None = None) -> list[Any]:
    """Downloads an item found with library_search and saves it as an asset of the project, with source and license recorded.
    asset: slug of the new asset (default: made from `name`, or from the item when there is no name).
    variant: resolution or version ("1k", "2k", "4k", "1K-JPG"...); empty = a balanced one. A pack (type "pack") becomes one asset
    per piece, in `folder`. A pack the user already downloaded as a .zip goes through run_pipeline library.import_pack
    (params.file). A material can cover a model with run_pipeline library.apply_material. wait: as in run_pipeline."""
    from . import mcp_jobs
    from .project import slugify

    p = _projects().resolve(project)
    params = {"item": item, "variant": variant, "folder": folder or ""}
    slug = asset or (p.store.unique_slug(slugify(name)) if name else None)
    job, = mcp_jobs.start([_job(p, "library.add", params, slug, name, ["library"], folder, category)])
    return await _result(job.id, wait, ctx, include_image)


@mcp.tool()
def license_report(project: str, credits: bool = False) -> dict[str, Any]:
    """Where the third-party assets of a project came from, their licenses and what they ask for, plus the AI models used:
    warnings (non-commercial, no license recorded, needs credit) and one row per asset. credits=true also returns the text of
    the credits file. Check it before publishing a game."""
    from .library import register

    p = _projects().resolve(project)
    r = register.report(p)
    rows = [{"ref": a["ref"], "name": a["name"], "flags": a["flags"], "ai": [x["model"] for x in a["ai"]],
             "sources": [{k: s.get(k) for k in ("title", "author", "license_name", "url")} for s in a["sources"]]} for a in r["assets"]]
    return {"warnings": r["warnings"], "counts": r["counts"], "assets": rows, **({"credits": register.project_credits(p)} if credits else {})}


@mcp.tool()
def engine_status() -> dict[str, Any]:
    """Connected tools: installed Unreal versions, the Unreal projects the user allowed to receive assets (and whether each is
    open), the Blender in use, and the rigging tools (Mixamo, AccuRIG, Cascadeur) with their manual steps."""
    from .bridge.status import status

    return status()


@mcp.tool()
def send_to_engine(project: str, refs: list[str], engine_project: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Imports assets into an Unreal project (meshes, characters with animations, materials, sounds, sprites, effects), all under
    /Game/AssetForge; sending again updates in place. engine_project = name or .uproject path from engine_status: always ask the
    user which one, there is no default. options: collision auto|none|box|convex|mesh, nanite auto|on|off, lods, scale, ik_rig,
    character none|third_person|vr|both (a playable Blueprint for a rigged character), mannequin_animations. Takes minutes."""
    from .bridge.status import send_to_engine as send

    return send(_projects().resolve(project), refs, engine_project, options)


@mcp.tool()
def open_in_blender(project: str, ref: str, action: str = "open") -> dict[str, Any]:
    """action=open: opens a 3D asset in the user's Blender (side panel "Asset Forge" > Send back). action=bring_back: saves what
    the user sent back as a new version of the asset."""
    from .bridge import blender

    p = _projects().resolve(project)
    return _asset_view(p, blender.bring_back(p, ref)) if action == "bring_back" else blender.open_asset(p, ref)


@mcp.tool()
def rig_hand_off(project: str, ref: str | None = None, tool: str = "mixamo", attach_file: str | None = None,
                 options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Manual loop with Mixamo, AccuRIG or Cascadeur, done by the user. ref: writes the FBX the tool accepts, opens the tool and
    returns the steps to tell the user. Without ref: lists files that came back. attach_file (one of those): attaches the rig or
    animation to the character (options: mode auto|animations|replace, in_place, loop). Never automate those sites."""
    from .bridge import inbox

    p = _projects().resolve(project)
    if attach_file:
        return _asset_view(p, inbox.attach(p, attach_file, ref, options))
    if ref:
        return inbox.hand_off(p, ref, tool)
    return {"open": inbox.open_handoffs(p.slug), "files": inbox.scan(p.slug)}


def main() -> None:
    mcp.run()
