"""`forge unreal`, `forge blender` and `forge handoff`: the connected tools from the command line."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer

from .bridge import BridgeError, blender, inbox, unreal, unreal_find
from .i18n import tr


def register(app, project_of, out, fail, parse_value, ProjOpt, JsonOpt) -> None:
    unreal_app = typer.Typer(help="Send assets to Unreal projects", no_args_is_help=True)
    blender_app = typer.Typer(help="Edit assets in Blender and bring them back", no_args_is_help=True)
    hand_app = typer.Typer(help="Rig and animate in Mixamo, AccuRIG or Cascadeur and attach the result", no_args_is_help=True)
    app.add_typer(unreal_app, name="unreal")
    app.add_typer(blender_app, name="blender")
    app.add_typer(hand_app, name="handoff")

    def guard(as_json, fn, *args, **kw):
        try:
            return fn(*args, **kw)
        except (BridgeError, FileNotFoundError, ValueError) as e:
            fail(str(e), as_json)

    @unreal_app.command("status")
    def unreal_status(as_json: bool = JsonOpt) -> None:
        """Installed Unreal versions and the projects that can receive assets."""
        engines, projects = unreal_find.engines(), unreal_find.projects()
        lines = [f"Unreal {e.full}  {e.dir}" for e in engines] or [tr("no Unreal Engine was found")]
        lines += [f"- {p['name']} ({p.get('engine') or '?'})  {p['path']}" for p in projects] or [tr("no project yet: forge unreal add <file.uproject>")]
        out({"engines": [e.model_dump() for e in engines], "projects": projects}, as_json, "\n".join(lines))

    @unreal_app.command("add")
    def unreal_add(uproject: Path = typer.Argument(..., help=".uproject file or its folder"), as_json: bool = JsonOpt) -> None:
        """Allows a project to receive assets (nothing is written to it yet)."""
        info = guard(as_json, unreal_find.add_project, str(uproject))
        out(info, as_json, f"{info['name']}  {info['path']}")

    @unreal_app.command("remove")
    def unreal_remove(uproject: str, as_json: bool = JsonOpt) -> None:
        """Forgets a project (its files stay as they are)."""
        row = guard(as_json, unreal_find.find_registered, uproject)
        unreal_find.remove_project(row["path"])
        out({"removed": row["path"]}, as_json, row["path"])

    @unreal_app.command("live")
    def unreal_live(uproject: str, on: bool = typer.Option(True, "--on/--off", help="send into the editor while the project is open"),
                    as_json: bool = JsonOpt) -> None:
        """Allows sending into the open editor (the project also needs Unreal's Python remote execution turned on)."""
        row = guard(as_json, unreal_find.find_registered, uproject)
        info = guard(as_json, unreal_find.set_live, row["path"], on)
        out(info, as_json, f"{info['name']}: live={info['live']}")

    @unreal_app.command("send")
    def unreal_send(refs: list[str] = typer.Argument(..., help="assets: slug or slug@v003"),
                    to: str = typer.Option(..., "--to", "-t", help="project name or .uproject path (required)"),
                    option: list[str] = typer.Option([], "--option", "-O", help="name=value (character=third_person, nanite=off, collision=mesh...)"),
                    mode: str = typer.Option("auto", help="auto, headless or live"),
                    project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
        """Imports assets into an Unreal project; sending again updates them in place."""
        opts = {k: parse_value(v) for k, _, v in (o.partition("=") for o in option)}
        log = (lambda s: None) if as_json else typer.echo
        res = guard(as_json, unreal.send, project_of(project), refs, to, opts, mode=mode, log=log)
        lines = []
        for i in res["items"]:
            lines.append(("OK  " if i["ok"] else tr("error: {msg}", msg="")) + i["ref"] + (f"  {i['error']}" if i.get("error") else ""))
            lines += [f"    {a['path']}" for a in i["assets"]] + [f"    ! {w}" for w in i.get("warnings") or []]
        out(res, as_json, "\n".join(lines))
        if not res["ok"]:
            raise typer.Exit(1)

    @unreal_app.command("open")
    def unreal_open(uproject: str, as_json: bool = JsonOpt) -> None:
        """Opens the project in the editor."""
        res = guard(as_json, unreal.open_editor, uproject)
        out(res, as_json, res["project"])

    @blender_app.command("status")
    def blender_status(as_json: bool = JsonOpt) -> None:
        """The Blender in use."""
        b = blender.find()
        out(b, as_json, f"Blender {b['version']}  {b['path']}" if b else tr("Blender was not found"))

    @blender_app.command("open")
    def blender_open(ref: str, project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
        """Opens an asset in Blender, with a panel to send it back."""
        res = guard(as_json, blender.open_asset, project_of(project), ref)
        out(res, as_json, res["blend"])

    @blender_app.command("back")
    def blender_back(slug: str, project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
        """Saves what was sent back from Blender as a new version."""
        av = guard(as_json, blender.bring_back, project_of(project), slug)
        out({"ref": av.ref}, as_json, av.ref)

    @hand_app.command("start")
    def hand_start(ref: str, tool: str = typer.Argument(..., help="mixamo, accurig or cascadeur"),
                   launch: bool = typer.Option(True, "--open/--no-open", help="open the tool and the folder"),
                   project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
        """Writes the file the tool accepts and opens the tool."""
        res = guard(as_json, inbox.hand_off, project_of(project), ref, tool, launch=launch)
        out(res, as_json, "\n".join([res["file"], *(f"{n}. {s}" for n, s in enumerate(res["steps"], 1)), res["return"]]))

    @hand_app.command("list")
    def hand_list(project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
        """Files that came back and can be attached."""
        p = project_of(project)
        rows = inbox.scan(p.slug)
        out({"open": inbox.open_handoffs(p.slug), "files": rows}, as_json, "\n".join(f"{r['file']} -> {r['slug']}" for r in rows) or tr("nothing came back yet"))

    @hand_app.command("attach")
    def hand_attach(file: Path, to: Optional[str] = typer.Option(None, "--to", "-t", help="character (default: the one that was sent)"),
                    option: list[str] = typer.Option([], "--option", "-O", help="name=value (mode=replace, in_place=true...)"),
                    project: Optional[str] = ProjOpt, as_json: bool = JsonOpt) -> None:
        """Attaches a returned rig or animation to the character, as a new version."""
        opts = {k: parse_value(v) for k, _, v in (o.partition("=") for o in option)}
        av = guard(as_json, inbox.attach, project_of(project), str(file), to, opts)
        out({"ref": av.ref, **(av.extra.get("rig_import") or {})}, as_json, av.ref)
