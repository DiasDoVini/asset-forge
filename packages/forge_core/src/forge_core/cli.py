"""`forge` CLI. All structured output accepts --json (meant for agents)."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Optional

import typer

from .i18n import localize, tr
from .config import get_settings
from .pipeline import get_registry
from .project import ProjectRegistry, Style


class LocalizedTyper(typer.Typer):
    """Typer app whose help texts (written in English) are translated just before running."""

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        def walk(cmd: Any) -> None:
            for obj in (cmd, *getattr(cmd, "params", ())):
                for attr in ("help", "short_help"):
                    text = getattr(obj, attr, None)
                    if isinstance(text, str) and text:
                        setattr(obj, attr, tr(text.strip()))
            for sub in getattr(cmd, "commands", {}).values():
                walk(sub)

        command = typer.main.get_command(self)
        walk(command)
        return command(*args, **kwargs)


app = LocalizedTyper(help="Asset Forge: local generator of game assets", no_args_is_help=True)
project_app = typer.Typer(help="Projects (global style, references)", no_args_is_help=True)
asset_app = typer.Typer(help="Assets and versions", no_args_is_help=True)
comfy_app = typer.Typer(help="ComfyUI", no_args_is_help=True)
app.add_typer(project_app, name="project")
app.add_typer(asset_app, name="asset")
app.add_typer(comfy_app, name="comfy")

JsonOpt = typer.Option(False, "--json", help="JSON output")
ProjOpt = typer.Option(None, "--project", "-p", envvar="FORGE_PROJECT", help="project slug or path")


def _registry() -> ProjectRegistry:
    return ProjectRegistry(get_settings().projects_dir)


def _project(ref: str | None):
    if not ref:
        _fail(tr("specify the project with -p/--project or FORGE_PROJECT"))
    try:
        return _registry().resolve(ref)
    except FileNotFoundError as e:
        _fail(str(e))


def _out(data: Any, as_json: bool, human: str | None = None) -> None:
    if as_json:
        sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2, default=str) + "\n")
    else:
        typer.echo(human if human is not None else json.dumps(data, ensure_ascii=False, indent=2, default=str))


def _fail(msg: str, as_json: bool = False) -> None:
    if as_json:
        sys.stdout.write(json.dumps({"error": msg}, ensure_ascii=False) + "\n")
    else:
        typer.secho(tr("error: {msg}", msg=msg), fg="red", err=True)
    raise typer.Exit(1)


def _parse_value(raw: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _parse_kv(pairs: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for pair in pairs:
        if "=" not in pair:
            raise typer.BadParameter(tr("expected key=value: {pair}", pair=pair))
        k, v = pair.split("=", 1)
        out[k.strip()] = _parse_value(v)
    return out


def _asset_view(project, av) -> dict[str, Any]:
    d = av.model_dump(mode="json")
    d["ref"] = av.ref
    d["dir"] = str(project.store.version_dir(av.slug, av.version))
    for f in d["files"]:
        f["abs_path"] = str(project.store.version_dir(av.slug, av.version) / f["path"])
    return d


# ---- projects -------------------------------------------------------------
@project_app.command("new")
def project_new(slug: str, name: Optional[str] = typer.Option(None), description: str = "",
                style_prompt: str = typer.Option("", "--style", help="global style prompt"),
                negative: str = typer.Option("", help="negative prompt global"),
                system_prompt: str = typer.Option("", help="instructions for agents/LLMs when writing prompts"),
                palette: Optional[str] = typer.Option(None, help="hex colors separated by commas"),
                as_json: bool = JsonOpt) -> None:
    style = Style(prompt=style_prompt, negative=negative, system_prompt=system_prompt,
                  palette=[c.strip() for c in palette.split(",")] if palette else [])
    try:
        p = _registry().create(slug, name=name, description=description, style=style)
    except FileExistsError as e:
        _fail(str(e), as_json)
    _out(p.summary(), as_json, tr("project created: {root}", root=p.root))


@project_app.command("list")
def project_list(as_json: bool = JsonOpt) -> None:
    ps = [p.summary() for p in _registry().list()]
    _out(ps, as_json, "\n".join(f"{p['slug']:24} {p['name']}" for p in ps) or tr("(no projects)"))


@project_app.command("show")
def project_show(project: Optional[str] = typer.Argument(None, envvar="FORGE_PROJECT"), as_json: bool = JsonOpt) -> None:
    p = _project(project)
    _out(p.summary(), as_json)


@project_app.command("set")
def project_set(assignments: list[str] = typer.Argument(..., help='ex.: style.prompt="pixel art 16-bit" 2d.pixel_size=2'),
                project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    """Changes project.yaml values by dotted path. Values are read as JSON when possible."""
    p = _project(project)
    for k, v in _parse_kv(assignments).items():
        p.set_value(k, v)
    _out(p.summary(), as_json, "ok")


@project_app.command("nsfw")
def project_nsfw(state: str = typer.Argument(..., help="on | off"), project: Optional[str] = ProjOpt,
                 i_am_18: bool = typer.Option(False, "--i-am-18", help="confirms that you are 18 or older"),
                 as_json: bool = JsonOpt) -> None:
    """Turns the project's 18+ mode on/off (adult content; references to minors are always refused)."""
    p = _project(project)
    if state not in ("on", "off"):
        raise typer.BadParameter(tr("use on or off"))
    try:
        p.set_nsfw(state == "on", confirm_adult=i_am_18)
    except PermissionError as e:
        typer.echo(f"{e} (use --i-am-18)", err=True)
        raise typer.Exit(1)
    _out(p.summary(), as_json, f"18+ mode: {state}")


@project_app.command("add-ref")
def project_add_ref(files: list[Path], project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    p = _project(project)
    names = [p.add_ref(f) for f in files]
    _out({"refs": names}, as_json, "\n".join(names))


# ---- pipelines ------------------------------------------------------------
@app.command("pipelines")
def pipelines(modality: Optional[str] = typer.Option(None, "--modality", "-m"), as_json: bool = JsonOpt) -> None:
    """Lists the available pipelines (with the parameter schema in --json)."""
    reg = get_registry()
    items = [p.describe() for p in reg.pipelines.values() if not modality or p.modality == modality]
    human = "\n".join(f"{p['id']:24} [{','.join(p['resources'])}] {p['title']}" for p in items)
    if reg.errors:
        human += tr("\n\nmodalities with errors: ") + json.dumps(reg.errors, ensure_ascii=False)
    _out(items, as_json, human or tr("(no pipelines registered)"))


@app.command("describe")
def describe(pipeline_id: str, as_json: bool = JsonOpt) -> None:
    """Shows a pipeline's parameters."""
    try:
        d = get_registry().get(pipeline_id).describe()
    except KeyError as e:
        _fail(str(e), as_json)
    if not as_json:
        d = localize(d)
    if as_json:
        _out(d, True)
        return
    typer.echo(f"{d['id']} — {d['title']}\n{d['description']}\nresources: {d['resources']}\n")
    props = d["params_schema"].get("properties", {})
    required = set(d["params_schema"].get("required", []))
    for name, spec in props.items():
        t = spec.get("type") or "/".join(x.get("type", "?") for x in spec.get("anyOf", []))
        default = "" if name in required else f" = {spec.get('default')!r}"
        typer.echo(f"  {name}: {t}{default}  {spec.get('description', '')}")


@app.command("run")
def run(pipeline_id: str,
        param: list[str] = typer.Option([], "--param", "-P", help="key=value (value as JSON when possible)"),
        params_json: Optional[str] = typer.Option(None, "--params", help="JSON object with all the parameters"),
        input_asset: Optional[str] = typer.Option(None, "--input", "-i", help="slug, slug@v003 or file"),
        asset: Optional[str] = typer.Option(None, "--asset", "-a", help="target slug (new version)"),
        name: Optional[str] = None,
        tag: list[str] = typer.Option([], "--tag"),
        folder: Optional[str] = typer.Option(None, "--folder", "-f", help="asset folder (e.g. Characters/Knight)"),
        category: Optional[str] = typer.Option(None, "--category", "-c", help="category id (character, item...)"),
        project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    """Runs a pipeline and saves the result as a new asset version (recorded in `forge jobs`)."""
    p = _project(project)
    params: dict[str, Any] = json.loads(params_json) if params_json else {}
    params.update(_parse_kv(param))
    if input_asset:
        params["input_asset"] = input_asset
    _run_and_report(p, pipeline_id, params, asset, name, tag, as_json, folder=folder, category=category)


def _run_and_report(p, pipeline_id: str, params: dict[str, Any], asset: str | None, name: str | None,
                    tag: list[str], as_json: bool, retry_of: str | None = None, folder: str | None = None,
                    category: str | None = None) -> None:
    from .jobstore import JobLog, record_direct_run
    from .runner import PipelineError, run_pipeline

    last = {"pct": -1}

    def on_progress(v: float, msg: str | None) -> None:
        pct = int(v * 100)
        if not as_json and pct != last["pct"]:
            last["pct"] = pct
            typer.echo(f"\r{pct:3d}% {msg or ''}".ljust(60), nl=False, err=True)

    def run(logs: JobLog):
        def on_log(line: str) -> None:
            logs.append(line)
            if not as_json:
                typer.echo(f"\n{line}", err=True)

        def news(v: float, msg: str | None) -> None:
            logs.progress(v, msg)
            on_progress(v, msg)

        return run_pipeline(p, pipeline_id, params, asset=asset, name=name, tags=tag,
                            on_progress=news, on_log=on_log, folder=folder, category=category)

    try:
        av = record_direct_run("cli", p.slug, pipeline_id, params, asset, name, tag, run, retry_of=retry_of)
    except (PipelineError, KeyError) as e:
        _fail(str(e).strip("'\""), as_json)
    except Exception as e:
        _fail(f"{type(e).__name__}: {e}", as_json)
    view = _asset_view(p, av)
    human = f"\n{av.ref}\n" + "\n".join(f"  [{f['role']}] {f['abs_path']}" for f in view["files"])
    _out(view, as_json, human)


@app.command("export")
def export(ref: str, exporter_id: Optional[str] = typer.Argument(None, help="e.g. 2d.gif (empty = list the applicable ones)"),
           param: list[str] = typer.Option([], "--param", "-P", help="key=value"),
           params_json: Optional[str] = typer.Option(None, "--params"),
           out: Path = typer.Option(Path("."), "--out", "-o", help="output folder"),
           project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    """Exports an asset version (GIF, sprite sheet, frames...) without creating a new version."""
    from .export import run_export
    from .runner import PipelineError

    p = _project(project)
    if not exporter_id:
        try:
            av = p.store.get(ref)
        except (FileNotFoundError, ValueError) as e:
            _fail(str(e), as_json)
        items = [e.describe() for e in get_registry().exporters_for(av)]
        _out(items, as_json, "\n".join(f"{e['id']:20} {e['title']}" for e in items) or tr("(no exporter for this asset)"))
        return
    params: dict[str, Any] = json.loads(params_json) if params_json else {}
    params.update(_parse_kv(param))
    try:
        files = run_export(p, ref, exporter_id, params, out)
    except (PipelineError, KeyError, FileNotFoundError, ValueError) as e:
        _fail(str(e).strip("'\""), as_json)
    _out({"files": [str(f.resolve()) for f in files]}, as_json, "\n".join(str(f.resolve()) for f in files))



@app.command("jobs")
def jobs_cmd(project: Optional[str] = typer.Option(None, "--project", "-p", help="filter by project"),
             failed: bool = typer.Option(False, "--failed", help="only errors/cancelled"),
             status: Optional[str] = typer.Option(None, help="ex.: error,cancelled"),
             limit: int = 30, as_json: bool = JsonOpt) -> None:
    """Job history (server, CLI and MCP)."""
    from .jobstore import default_store

    rows = default_store().list(project=project, status="error,cancelled" if failed else status, limit=limit)
    for r in rows:
        r.pop("logs", None)
    human = "\n".join(
        f"{r['id']}  {r['created'][:19]}  {r['status']:9} {r['pipeline']:16} {r['project']:12} "
        f"{(r['result'] or r['error'] or '')[:70]}" for r in rows)
    _out(rows, as_json, human or tr("(empty history)"))


@app.command("retry")
def retry_cmd(job_id: str, param: list[str] = typer.Option([], "--param", "-P", help="overrides parameters"),
              new_seed: bool = typer.Option(False, "--new-seed", help="variation: discards the seed"),
              as_json: bool = JsonOpt) -> None:
    """Repeats a job from the history (same pipeline/parameters), optionally changing parameters."""
    from .jobstore import default_store

    old = default_store().get(job_id)
    if not old:
        _fail(tr("job not found: {job_id}", job_id=job_id), as_json)
    req = old["request"]
    params = {**req.get("params", {}), **_parse_kv(param)}
    if new_seed:
        params.pop("seed", None)
    p = _project(req["project"])
    _run_and_report(p, req["pipeline"], params, req.get("asset"), req.get("name"), req.get("tags") or [], as_json,
                    retry_of=job_id)

# ---- assets ---------------------------------------------------------------
@asset_app.command("list")
def asset_list(q: str = typer.Option("", "--q", help="search in name/prompt/tags"),
               modality: Optional[str] = typer.Option(None, "--modality", "-m"),
               kind: Optional[str] = None, tag: Optional[str] = None,
               base: Optional[str] = typer.Option(None, help="only derivatives of this asset (e.g. a character's animations)"),
               folder: Optional[str] = typer.Option(None, "--folder", "-f", help="folder ('' = root)"),
               recursive: bool = typer.Option(False, "--recursive", "-r", help="includes subfolders"),
               category: Optional[str] = typer.Option(None, "--category", "-c"),
               project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    p = _project(project)
    rows = p.store.search(q=q, modality=modality, kind=kind, tag=tag, base=base, folder=folder,
                          recursive=recursive, category=category)
    human = "\n".join(f"{r['ref']:32} {r['modality']:3} {r['kind']:9} {('/' + r['folder']):24} {r['category'] or '':10} {r['prompt'][:40]}" for r in rows)
    _out(rows, as_json, human or tr("(no assets)"))


@asset_app.command("show")
def asset_show(ref: str, versions: bool = typer.Option(False, "--versions", help="all versions"),
               project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    p = _project(project)
    try:
        if versions:
            data: Any = [_asset_view(p, v) for v in p.store.versions(ref.split("@")[0])]
        else:
            data = _asset_view(p, p.store.get(ref))
    except (FileNotFoundError, ValueError) as e:
        _fail(str(e), as_json)
    _out(data, as_json)


@asset_app.command("import")
def asset_import(file: Path, asset: Optional[str] = typer.Option(None, "--asset", "-a"),
                 modality: Optional[str] = typer.Option(None, "--modality", "-m", help="default: by extension"),
                 kind: Optional[str] = typer.Option(None, help="default: by extension"), parent: Optional[str] = None,
                 tag: list[str] = typer.Option([], "--tag"),
                 folder: Optional[str] = typer.Option(None, "--folder", "-f"),
                 category: Optional[str] = typer.Option(None, "--category", "-c"),
                 option: list[str] = typer.Option([], "--option", "-O", help="format option as key=value (JSON), e.g. -O columns=8"),
                 project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    """Imports a file as an asset (new or a new version of --asset). Formats with an importer (.aseprite, animated
    gif, sprite sheet, audio, video...) are converted; `forge asset formats` lists them all."""
    p = _project(project)
    if not file.exists():
        _fail(tr("file does not exist: {file}", file=file), as_json)
    opts: dict = {}
    for kv in option:
        k, _, v = kv.partition("=")
        try:
            opts[k] = json.loads(v)
        except ValueError:
            opts[k] = v
    av = p.store.import_file(file, slug=asset, modality=modality, kind=kind, parent=parent, tags=tag,
                             folder=folder, category=category, options=opts)
    _out(_asset_view(p, av), as_json, av.ref)


@asset_app.command("formats")
def asset_formats(as_json: bool = JsonOpt) -> None:
    """Lists the importable formats (with an importer) and each one's options."""
    data = [i.describe() for i in get_registry().importers.values()]
    lines = [f"{i['id']:<22} {', '.join(i['exts'])}  — {i['title']}" for i in data]
    _out(data, as_json, "\n".join(lines))



@asset_app.command("move")
def asset_move(slugs: list[str], folder: Optional[str] = typer.Option(None, "--folder", "-f", help="destination folder ('' = root)"),
               category: Optional[str] = typer.Option(None, "--category", "-c", help="category ('' removes)"),
               project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    """Organizes assets: moves them to a folder and/or sets the category."""
    p = _project(project)
    out = []
    for s in slugs:
        m = p.store.set_meta(s.split("@")[0], folder=folder, category=category or None,
                             clear_category=category == "")
        out.append({"slug": s, **m.model_dump()})
    if folder:
        _remember_folder(p, folder)
    _out(out, as_json, "\n".join(f"{o['slug']} -> /{o['folder']} [{o['category'] or '-'}]" for o in out))


def _remember_folder(p, folder: str) -> None:
    from .project import normalize_folder

    f = normalize_folder(folder)
    if f and f not in p.config.folders:
        p.config.folders.append(f)
        p.save()


folder_app = typer.Typer(help="Project folders", no_args_is_help=True)
app.add_typer(folder_app, name="folder")


@folder_app.command("list")
def folder_list(project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    p = _project(project)
    counts = p.store.folder_counts()
    paths = sorted(set(p.config.folders) | {f for f in counts if f}, key=str.lower)
    data = [{"path": f, "count": counts.get(f, 0)} for f in paths]
    human = f"/ ({counts.get('', 0)})\n" + "\n".join(f"/{d['path']} ({d['count']})" for d in data)
    _out({"root_count": counts.get("", 0), "folders": data,
          "categories": [c.model_dump() for c in p.config.categories]}, as_json, human)


@folder_app.command("create")
def folder_create(path: str, project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    from .project import normalize_folder

    p = _project(project)
    _remember_folder(p, path)
    _out({"path": normalize_folder(path)}, as_json, "/" + normalize_folder(path))


@folder_app.command("rename")
def folder_rename(old: str, new: str, project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    from .project import normalize_folder

    p = _project(project)
    o, n = normalize_folder(old), normalize_folder(new)
    try:
        moved = p.store.move_folder(o, n)
    except ValueError as e:
        _fail(str(e), as_json)
    p.config.folders = sorted({(n + f[len(o):]) if (f == o or f.startswith(o + "/")) else f
                               for f in p.config.folders} | {n})
    p.save()
    _out({"moved": moved, "path": n}, as_json, tr("{moved} assets moved to /{n}", moved=moved, n=n))


@folder_app.command("remove")
def folder_remove(path: str, project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    """Removes the folder; the assets move up to the parent folder (nothing is deleted)."""
    from .project import normalize_folder

    p = _project(project)
    f = normalize_folder(path)
    parent = f.rsplit("/", 1)[0] if "/" in f else ""
    moved = 0
    for s in p.store.slugs():
        cur = p.store.get_meta(s).folder
        if cur == f or cur.startswith(f + "/"):
            p.store.set_meta(s, folder=parent)
            moved += 1
    p.config.folders = [x for x in p.config.folders if not (x == f or x.startswith(f + "/"))]
    p.save()
    _out({"moved": moved, "to": parent}, as_json, tr("{moved} assets moved to /{parent}", moved=moved, parent=parent))


@asset_app.command("tag")
def asset_tag(ref: str, tags: list[str], project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    p = _project(project)
    av = p.store.get(ref)
    av = p.store.update_meta(av.ref, tags=sorted(set(av.tags) | set(tags)))
    _out(_asset_view(p, av), as_json, f"{av.ref}: {av.tags}")


@asset_app.command("delete")
def asset_delete(ref: str, project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    """Moves to .forge/trash (recoverable)."""
    p = _project(project)
    p.store.delete(ref)
    _out({"deleted": ref}, as_json, tr("moved to trash: {ref}", ref=ref))


@asset_app.command("reindex")
def asset_reindex(project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    p = _project(project)
    _out({"indexed": p.store.reindex()}, as_json)


# ---- comfy / servers ---------------------------------------------------
@comfy_app.command("instances")
def comfy_instances(as_json: bool = JsonOpt) -> None:
    """State of all ComfyUI instances (desktop :8188, 3d :8189, trellis :8190)."""
    from .comfy_supervisor import status

    rows = status()
    human = "\n".join(f"{r['name']:8} :{r['port']}  {'ONLINE ' if r['ready'] else (tr("starting") if r['listening'] else 'offline')}"
                      f"  {'' if r['installed'] else tr("(not installed) ")}{r['title']}" for r in rows)
    _out(rows, as_json, human)


@comfy_app.command("up")
def comfy_up(only: list[str] = typer.Option([], "--only", help="desktop, 3d, trellis (default: all)")) -> None:
    """Starts and monitors the ComfyUI instances (adopts those already running; restarts them if they go down). Ctrl+C exits."""
    from .comfy_supervisor import ComfySupervisor

    sup = ComfySupervisor(names=only or None, log=lambda m: typer.echo(m, err=True))
    try:
        sup.run()
    except KeyboardInterrupt:
        sup.stop_event.set()


@comfy_app.command("start")
def comfy_start(name: str) -> None:
    """Starts an instance in the background (unsupervised)."""
    from .comfy_supervisor import INSTANCES, port_open, start

    inst = next((i for i in INSTANCES if i.name == name), None)
    if inst is None:
        _fail(tr("unknown instance: {name} ({INSTANCES})", name=name, INSTANCES=[i.name for i in INSTANCES]))
    if port_open(inst.port):
        typer.echo(tr("{name} is already running on :{port}", name=name, port=inst.port))
        return
    start(inst, detached=True)
    typer.echo(tr("{name} starting on :{port} (log in .logs/comfy-{name2}.log)", name=name, port=inst.port, name2=name))


@comfy_app.command("status")
def comfy_status(as_json: bool = JsonOpt) -> None:
    from .comfy import ComfyClient

    s = get_settings()
    c = ComfyClient(s.comfy_url)
    data: dict[str, Any] = {"url": s.comfy_url, "online": c.ping()}
    if data["online"]:
        stats = c.system_stats()
        data["system"] = stats.get("system", {})
        data["devices"] = stats.get("devices", [])
    _out(data, as_json, f"{s.comfy_url}: {'online' if data['online'] else 'OFFLINE'}")


@comfy_app.command("models")
def comfy_models(folder: str = typer.Argument("checkpoints"), as_json: bool = JsonOpt) -> None:
    from .comfy import ComfyClient

    ms = ComfyClient(get_settings().comfy_url).models(folder)
    _out(ms, as_json, "\n".join(ms))


RELOAD_EXIT_CODE = 75  # the server exits with this code to ask the supervisor to restart it


@app.command("serve")
def serve(host: Optional[str] = None, port: Optional[int] = None,
          supervise: bool = typer.Option(True, "--supervise/--no-supervise",
                                         help="runs under a supervisor that restarts the server on `forge reload`")) -> None:
    """Starts API + web UI (default http://127.0.0.1:8765). A single instance for all modalities."""
    import os
    import subprocess

    from .server import serve as _serve

    if not supervise or os.environ.get("FORGE_SUPERVISED") == "1":
        _serve(host, port)
        return
    args = [sys.executable, "-m", "forge_core.cli", "serve", "--no-supervise"]
    if host:
        args += ["--host", host]
    if port:
        args += ["--port", str(port)]
    env = {**os.environ, "FORGE_SUPERVISED": "1"}
    while True:
        proc = subprocess.Popen(args, env=env)
        try:
            code = proc.wait()
        except KeyboardInterrupt:
            proc.terminate()
            proc.wait(10)
            return
        if code == RELOAD_EXIT_CODE:
            typer.secho(tr("reloading the server with the current code…"), fg="cyan", err=True)
            continue
        raise typer.Exit(code)


@app.command("reload")
def reload_cmd(force: bool = typer.Option(False, "--force", help="does not wait for running jobs (they are interrupted)"),
               build_web: bool = typer.Option(False, "--build-web", help="rebuilds the UI (npm run build) first"),
               url: Optional[str] = typer.Option(None, help="server URL (default FORGE_HOST/FORGE_PORT)"),
               timeout: float = typer.Option(900, help="seconds to wait for jobs to finish"),
               as_json: bool = JsonOpt) -> None:
    """Reloads the single server with the current code (after a commit). Waits for active jobs to finish."""
    import shutil
    import subprocess
    import time

    import httpx

    base = (url or get_settings().server_url).rstrip("/")
    if build_web:
        web = Path(__file__).resolve().parents[4] / "web"
        npm = shutil.which("npm") or shutil.which("npm.cmd")
        if not npm:
            _fail(tr("npm not found in PATH"), as_json)
        r = subprocess.run([npm, "run", "build", "--prefix", str(web)], capture_output=True, text=True)
        if r.returncode != 0:
            _fail(tr("UI build failed:\n{stdout}\n{stderr}", stdout=r.stdout[-2000:], stderr=r.stderr[-2000:]), as_json)
    try:
        before = httpx.get(f"{base}/api/health", timeout=5).json().get("boot_id")
        r = httpx.post(f"{base}/api/admin/reload", json={"force": force, "timeout": timeout}, timeout=timeout + 30)
    except httpx.HTTPError as e:
        _fail(tr("server did not respond at {base}: {e}", base=base, e=e), as_json)
    if r.status_code != 200:
        _fail(tr("reload refused ({status_code}): {text}", status_code=r.status_code, text=r.text[:500]), as_json)
    for _ in range(120):  # waits for the server to come back with another boot_id
        time.sleep(1)
        try:
            h = httpx.get(f"{base}/api/health", timeout=3).json()
            if h.get("boot_id") and h["boot_id"] != before:
                _out({"reloaded": True, "boot_id": h["boot_id"], "pipelines": h.get("pipelines")}, as_json,
                     tr("server reloaded ({pipelines} pipelines)", pipelines=h.get('pipelines')))
                return
        except httpx.HTTPError:
            continue
    _fail(tr("the server did not come back within 2 min (running without a supervisor? restart manually)"), as_json)


@app.command("up")
def up(host: Optional[str] = None, port: Optional[int] = None,
       comfy: bool = typer.Option(True, "--comfy/--no-comfy", help="also starts/monitors ComfyUI")) -> None:
    """One command for everything: ComfyUI (desktop/3d/trellis, supervised) + supervised Asset Forge server."""
    sup = None
    if comfy:
        from .comfy_supervisor import ComfySupervisor

        sup = ComfySupervisor(log=lambda m: typer.echo(m, err=True))
        sup.run_in_thread()
    try:
        serve(host=host, port=port, supervise=True)
    finally:
        if sup is not None:
            sup.stop_event.set()
            time.sleep(1)


@app.command("mcp")
def mcp() -> None:
    """MCP server over stdio (for Claude Code and other agents)."""
    from .mcp_server import main

    main()


if __name__ == "__main__":
    app()


# ---------------------------------------------------------------- creator souls
soul_app = typer.Typer(help="Creator Souls: reference packs (RAG + derived style) attachable to projects",
                       no_args_is_help=True)
app.add_typer(soul_app, name="soul")


def _soul(sid: str):
    from .souls import get_library

    try:
        return get_library().get(sid)
    except KeyError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1)


def _bar(v: float, msg: str) -> None:
    typer.echo(f"\r[{'#' * int(v * 30):<30}] {v * 100:5.1f}% {msg[:60]:<60}", nl=False)


@soul_app.command("create")
def soul_create(name: str, source: Path = typer.Option(..., "--from", help="folder with the reference images"),
                catalog: Optional[Path] = typer.Option(None, help="CATALOG.md/CSV with names (detected automatically)"),
                include: list[str] = typer.Option([], help="glob patterns, e.g. --include \"Item_*\""),
                exclude: list[str] = typer.Option([]), description: str = "", license: str = "",
                no_describe: bool = typer.Option(False, help="do not use the vision model to describe the style"),
                as_json: bool = JsonOpt) -> None:
    """Creates a Soul from a folder (thumbnails, search index, palette, statistics and style)."""
    from .souls import get_library
    from .souls.ingest import build

    s = get_library().create(name, description=description, license=license)
    build(s, source, include=include or None, exclude=exclude or None, catalog=catalog,
          describe=not no_describe, on_progress=None if as_json else _bar)
    if not as_json:
        typer.echo()
    _out(s.summary(), as_json, tr("soul '{id}': {count} references\nstyle: {prompt}", id=s.id, count=s.manifest.count, prompt=s.manifest.style.prompt))


@soul_app.command("list")
def soul_list(as_json: bool = JsonOpt) -> None:
    from .souls import get_library

    souls = get_library().list()
    _out([s.summary() for s in souls], as_json,
         "\n".join(f"{s.id:24} {s.manifest.status:8} {s.manifest.count:6} refs  {s.manifest.name}" for s in souls))


@soul_app.command("show")
def soul_show(sid: str, as_json: bool = JsonOpt) -> None:
    s = _soul(sid)
    m = s.manifest
    _out(s.summary(), as_json, tr("{name} ({status}, {count} refs)\ncategories: {categories}\npixel: "
                                  "{model_dump}\nstyle: {prompt}", name=m.name, status=m.status, count=m.count, categories=m.categories, model_dump=m.pixel.model_dump(exclude={'sizes'}), prompt=m.style.prompt))


@soul_app.command("search")
def soul_search(sid: str, query: str, k: int = 8, as_json: bool = JsonOpt) -> None:
    res = _soul(sid).retrieve(query, k)
    _out(res, as_json, "\n".join(f"{r['score']:6.2f}  {r['id']}  {r.get('name') or r['stem']}  [{r['category']}]" for r in res))


@soul_app.command("rebuild")
def soul_rebuild(sid: str) -> None:
    from .souls.ingest import build

    s = _soul(sid)
    src = s.manifest.source
    build(s, Path(src["folder"]), include=src.get("include") or None, exclude=src.get("exclude") or None,
          catalog=src.get("catalog"), on_progress=_bar)
    typer.echo(tr("\nok: {count} references", count=s.manifest.count))


@soul_app.command("caption")
def soul_caption(sid: str, limit: Optional[int] = None) -> None:
    """Captions (local vision model) the references without a name in the catalog."""
    from .souls.captions import caption_entries

    n = caption_entries(_soul(sid), limit=limit, on_progress=_bar)
    typer.echo(tr("\n{n} captions", n=n))


@soul_app.command("export")
def soul_export(sid: str, dest: Path = typer.Argument(Path("."))) -> None:
    from .souls.package import export_soul

    typer.echo(str(export_soul(_soul(sid), dest)))


@soul_app.command("import")
def soul_import(file: Path, name: Optional[str] = None) -> None:
    from .souls import get_library
    from .souls.package import import_soul

    s = import_soul(get_library(), file, name)
    typer.echo(tr("imported as '{id}'", id=s.id))


@soul_app.command("delete")
def soul_delete(sid: str) -> None:
    from .project import ProjectRegistry
    from .souls import get_library

    _soul(sid)
    for p in ProjectRegistry(get_settings().projects_dir).list():
        if any(x.id == sid for x in p.config.souls):
            p.detach_soul(sid)
    typer.echo(tr("moved to trash: {delete}", delete=get_library().delete(sid)))


@soul_app.command("attach")
def soul_attach(sid: str, project: Optional[str] = ProjOpt, strength: float = 0.8) -> None:
    p = _project(project)
    try:
        p.attach_soul(sid, strength)
    except (KeyError, PermissionError) as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1)
    typer.echo(tr("'{sid}' attached to {slug} (strength {strength})", sid=sid, slug=p.slug, strength=strength))


@soul_app.command("detach")
def soul_detach(sid: str, project: Optional[str] = ProjOpt) -> None:
    p = _project(project)
    p.detach_soul(sid)
    typer.echo(tr("'{sid}' removed from {slug}", sid=sid, slug=p.slug))


@soul_app.command("add-lora")
def soul_add_lora(sid: str, file: Path, name: str = typer.Option(..., help="e.g. item, projectile, npc"),
                  categories: list[str] = typer.Option(..., "--category", help="Soul categories covered (repeatable)"),
                  template: str = typer.Option("{prompt}", help="training prompt format, e.g. \"mysprite, item, {prompt}\""),
                  base: str = typer.Option("sd_xl_base_1.0.safetensors", help="base checkpoint"),
                  cell_px: int = typer.Option(32, help="px per art pixel on the 1024 training canvas"),
                  guide: bool = typer.Option(False, help="start from the silhouette of the most similar ref (img2img)")) -> None:
    """Attaches a trained LoRA to the Soul (copied into the Soul and exposed to ComfyUI)."""
    from .souls.loras import add_lora

    e = add_lora(_soul(sid), file, name=name, categories=categories, template=template, base=base,
                 cell_px=cell_px, guide=guide)
    typer.echo(tr("LoRA '{name}' ({installed}) covers {categories}", name=name, installed=e['installed'], categories=categories))


@soul_app.command("import-captions")
def soul_import_captions(sid: str, file: Path, category: list[str] = typer.Option([], help="limit to these categories"),
                         overwrite: bool = False) -> None:
    """Merges captions {name: description} (JSON) into the Soul's index."""
    import json

    from .souls.loras import import_captions

    n = import_captions(_soul(sid), json.loads(file.read_text(encoding="utf-8")), category or None, overwrite)
    typer.echo(tr("{n} captioned entries", n=n))


# ---------------------------------------------------------------- maps
map_app = typer.Typer(help="Game maps: generate, fill, validate and export to Godot, Unity and Unreal",
                      no_args_is_help=True)
app.add_typer(map_app, name="map")

ENGINES = {"godot": "map.godot", "unity": "map.unity", "unreal": "map.unreal", "tiled": "map.tiled",
           "topdown": "map.topdown"}


@map_app.command("templates")
def map_templates(as_json: bool = JsonOpt) -> None:
    """Lists the map templates and themes."""
    from forge_map import templates, themes

    data = {"templates": [t.describe() for t in templates.TEMPLATES.values()],
            "themes": [t.describe() for t in themes.THEMES.values()]}
    human = "\n".join([*(f"{t['id']:14} {t['title']} — {t['description']}" for t in data["templates"]), "",
                       *(f"{t['id']:18} {t['title']}" for t in data["themes"])])
    _out(data, as_json, human)


@map_app.command("new")
def map_new(template: str = typer.Argument("moba", help="moba, moba_vr, battle_royale, island, highlands, river_valley, town, arena, blank, shooter, capture, racing, tower_defense, "
                                                       "dungeon, open_world, vr_arena, vr_waves, vr_climb, vr_hub"),
            theme: str = typer.Option("verdant_fantasy", "--theme", "-t"),
            size: Optional[float] = typer.Option(None, help="side in meters"), seed: int = 1,
            lanes: Optional[int] = typer.Option(None, help="moba, moba_vr: number of lanes"),
            shape: str = typer.Option("", help="rectangle, circle, triangle, polygon or ring (empty = a square)"),
            length: Optional[float] = typer.Option(None, help="meters from top to bottom, when it is not a square"),
            sides: int = typer.Option(6, help="polygon: number of sides"),
            outline: Optional[str] = typer.Option(None, help="2D asset whose silhouette is the shape"),
            ready: str = typer.Option("", help="country or state (BRA, BR-SP), when the ready outlines are installed"),
            body: str = typer.Option("", help="none, plate, block (cube, cylinder) or floating"),
            thickness: Optional[float] = typer.Option(None, help="meters of the body"),
            kit: str = typer.Option("", help="model kit: starter, or an installed pack"),
            density: float = 1.0, prompt: str = typer.Option("", help="fill from a prompt after the layout"),
            name: Optional[str] = None, folder: Optional[str] = typer.Option(None, "--folder", "-f"),
            project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    """Generates a map (pipeline map.generate) and saves it as a new asset."""
    params: dict[str, Any] = {"template": template, "theme": theme, "seed": seed, "lanes": lanes,
                              "density": density, "prompt": prompt, "name": name or "", "kit": kit, "shape": shape, "length": length, "sides": sides,
                              "outline_asset": outline, "ready_outline": ready, "body": body, "thickness": thickness}
    if size:
        params["size"] = size
    _run_and_report(_project(project), "map.generate", params, None, name, [], as_json, folder=folder)


@map_app.command("fill")
def map_fill(ref: str, prompt: str, replace: bool = False, use_llm: bool = False,
             project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    """Adds scatter rules and lighting to a map from a prompt (new version of the map)."""
    _run_and_report(_project(project), "map.fill", {"input_asset": ref, "prompt": prompt, "replace": replace,
                                                    "use_llm": use_llm}, None, None, [], as_json)


@map_app.command("validate")
def map_validate(ref: str, project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    """Runs the map validators (generic + genre rules) and prints the report."""
    import forge_map.doc as mdoc
    from forge_map.assets import AssetResolver
    from forge_map.build import build
    from forge_map.validate import validate

    p = _project(project)
    av = p.store.get(ref)
    f = next((f for f in av.files if f.path == "map.json"), None)
    if f is None:
        _fail(tr("asset has no map.json"), as_json)
    d = mdoc.parse(p.store.file_path(av, f).read_text(encoding="utf-8"))
    rep = validate(build(d, AssetResolver(p, p.store.version_dir(av.slug, av.version))))
    _out(rep.to_dict(), as_json, rep.to_markdown())
    if not rep.ok:
        raise typer.Exit(1)


@map_app.command("export")
def map_export(ref: str, engine: list[str] = typer.Option(["all"], "--engine", "-e",
                                                          help="godot, unity, unreal, tiled, topdown or all"),
               out: Path = typer.Option(Path("."), "--out", "-o", help="output folder"),
               no_scatter: bool = typer.Option(False, help="do not place the scatter instances"),
               project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
    """Exports a map to game engines (one folder per engine)."""
    from .export import run_export
    from .runner import PipelineError

    p = _project(project)
    names = list(ENGINES) if "all" in engine else engine
    result: dict[str, list[str]] = {}
    for n in names:
        if n not in ENGINES:
            _fail(tr("unknown engine: {engine}", engine=n), as_json)
        params: dict[str, Any] = {"include_scatter": False} if no_scatter and n in ("godot", "unity", "unreal") else {}
        try:
            files = run_export(p, ref, ENGINES[n], params, out)
        except (PipelineError, KeyError, FileNotFoundError, ValueError) as e:
            _fail(str(e).strip("'\""), as_json)
        result[n] = [str(f.resolve()) for f in files]
        if not as_json:
            typer.echo(tr("{engine}: {count} files", engine=n, count=len(files)))
    _out(result, as_json, str(Path(out).resolve()))


@map_app.command("unreal")
def map_unreal(folder: Path = typer.Argument(..., help="exported package (folder with import_map.py)"),
               uproject: Path = typer.Option(..., "--project", "-p", help="the .uproject, closed in the editor"),
               engine: Optional[str] = typer.Option(None, help="engine folder (empty = the version the project asks for)"),
               as_json: bool = JsonOpt) -> None:
    """Builds an exported map as a level of an Unreal project, without opening the editor."""
    from forge_map.engines.unreal_run import import_package

    try:
        r = import_package(folder, uproject, engine=engine, log=lambda s: None if as_json else typer.echo(s))
    except (OSError, RuntimeError) as e:
        _fail(str(e), as_json)
    _out(r, as_json, "\n".join([r["level"], *(f"{n} {k}" for k, n in r["made"].items()), *(f"! {w}" for w in r["warnings"] + r["errors"])]))
    if not r["ok"]:
        raise typer.Exit(1)


@map_app.command("render")
def map_render(file: Path = typer.Argument(..., help="map document (map.json)"),
               out: Path = typer.Option(Path("map.png"), "--out", "-o"), size: int = 2048,
               labels: bool = False, as_json: bool = JsonOpt) -> None:
    """Renders a map document file to a top-down PNG (no project needed)."""
    import forge_map.doc as mdoc
    from forge_map.build import build
    from forge_map.render import RenderOptions, render

    d = mdoc.parse(file.read_text(encoding="utf-8"))
    render(build(d), RenderOptions(size=size, labels=labels)).save(out)
    _out({"file": str(out.resolve())}, as_json, str(out.resolve()))


# ---------------------------------------------------------------- connected tools (Unreal, Blender, Mixamo...)

from . import bridge_cli  # noqa: E402

bridge_cli.register(app, _project, _out, _fail, _parse_value, ProjOpt, JsonOpt)
