"""3d.script: a model written as a short script and built by Sculta (see sculta.py), without Blender or GPU.

Whoever writes the script can be an agent (``code``, through MCP) or the AI chosen in Options (``prompt``). The script
stays with the asset, so the model can be changed later by instruction or by editing the code.
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any, Literal

import numpy as np
import trimesh
from forge_core import Context, OutputFile, Pipeline, PipelineParams
from forge_core.i18n import tr
from pydantic import Field

from . import geometry as g
from . import sculta
from .pipelines import Y_UP_TO_Z_UP, jsonable, up_axis, write_report

SCRIPT = "model.sculta"
ATTEMPTS = 3

SYSTEM = """You are a senior 3D artist who models props for games by writing scripts for the Sculta engine.
Answer with the COMPLETE script in one fenced code block and nothing else.
Rules:
- Use only the language described below. Z is up, the model stands on z=0 and is centered on x=0, y=0. Unit: {unit}.
- Use real-world sizes. Give each material or moving piece its own named part with mat(...); prefix helpers with "_".
- Break the object into the parts it really has and add secondary detail (bevels, rims, bolts, handles): a pile of plain
  boxes is not enough. Parts that belong together must touch or overlap slightly; do not leave pieces floating.
- Do not load or import files.

{spec}

{patterns}"""


def ask(system: str, history: list[dict[str, Any]]) -> str:
    """One answer of the AI chosen for the project chat (Claude or a local model)."""
    from forge_core import ai_providers as ai

    out = ai.complete(ai.settings("chat"), system, history)
    if out["stop"] in ("refusal", "max_tokens"):
        raise ValueError(out["text"][-300:])
    history.append({"role": "assistant", "text": out["text"], "tool_calls": [], "raw": out["raw"]})
    return out["text"]


ASSET = re.compile(r"\basset\(\s*(['\"])([^'\"]+)\1")


def bring_assets(ctx: Context, code: str, out: Path, unit: str) -> tuple[str, list[str], dict[int, trimesh.Trimesh]]:
    """Copies the project models a script asks for with asset("name") next to it: (script that loads the copies, their refs,
    the models that go in as stand-ins).

    The engine only takes clean solids of moderate size. What it refuses (most generated models) is replaced by its bounding box
    while the script runs, and put back by ``put_back``. The copies stay in meters: load() turns them into the unit of the script."""
    used: dict[str, str] = {}
    refs: list[str] = []
    later: dict[int, trimesh.Trimesh] = {}

    def bring(m: re.Match) -> str:
        name = m.group(2)
        if name not in used:
            store = ctx.project.store
            try:
                av = store.get(name)
            except (FileNotFoundError, ValueError, KeyError) as e:
                raise ValueError(tr('asset("{name}"): there is no such model in this project', name=name)) from e
            path = next((f for f in store.files_of(av, "primary") if f.suffix.lower() in g.MESH_EXTENSIONS), None)
            if path is None:
                raise ValueError(tr('asset("{name}") is not a 3D model', name=name))
            mesh = g.load_mesh(path)
            if up_axis(path) == 2:
                mesh.apply_transform(np.linalg.inv(Y_UP_TO_Z_UP))
            n = len(used) + 1
            used[name] = f"asset_{n}.glb"
            if not _accepted(mesh, out / used[name], unit):
                later[n] = mesh
                g.save_mesh(stand_in(mesh, n), out / used[name])
            refs.append(av.ref)
        return f'load("{used[name]}"'

    return ASSET.sub(bring, code), refs, later


def _accepted(mesh: trimesh.Trimesh, path: Path, unit: str) -> bool:
    if len(mesh.faces) > 60_000:
        return False
    g.save_mesh(mesh, path)
    with tempfile.TemporaryDirectory(prefix="forge-script-") as tmp:
        (Path(tmp) / path.name).write_bytes(path.read_bytes())
        try:
            sculta.build(f'_a = load("{path.name}")\nx = inst(_a, at=[(0,0,0)])', Path(tmp), unit=unit, models=True, size=64)
            return True
        except sculta.ScultaError:
            return False


def stand_in(mesh: trimesh.Trimesh, number: int) -> trimesh.Trimesh:
    """The bounding box of a model. Each corner has its own UV, by which it is recognized after the script has moved it."""
    from PIL import Image

    box = trimesh.creation.box(bounds=mesh.bounds)
    box.visual = trimesh.visual.TextureVisuals(uv=_codes(number), material=trimesh.visual.material.PBRMaterial(
        name=f"forge_asset_{number}", baseColorTexture=Image.new("RGB", (4, 4), (170, 172, 178)), metallicFactor=0.0, roughnessFactor=0.8))
    return box


def _codes(number: int) -> np.ndarray:
    return np.stack([(np.arange(8) + 0.5) / 8, np.full(8, (number + 0.5) / 512)], 1)


def put_back(glb: Path, models: dict[int, trimesh.Trimesh]) -> trimesh.Scene:
    """Swaps the stand-ins of an exported scene for the real models, with the moves, turns and scales the script gave them."""
    scene = trimesh.load(glb, force="scene", process=False)
    found = set()
    for key, geo in list(scene.geometry.items()):
        name = str(getattr(getattr(geo.visual, "material", None), "name", "") or "")
        m = re.match(r"forge_asset_(\d+)", name)
        if not m:
            continue
        number = int(m.group(1))
        uv, codes = getattr(geo.visual, "uv", None), _codes(number)
        if uv is None or len(uv) != len(geo.vertices):            # cutting or joining it dropped the marks
            raise ValueError(tr("a model used with asset() is not a clean solid, so it can be placed, turned and scaled, but not cut or joined"))
        uv = np.asarray(uv)
        which = np.argmin(np.abs(uv[:, None, 0] - codes[None, :, 0]), axis=1)
        corners = np.asarray(trimesh.creation.box(bounds=models[number].bounds).vertices)
        known = np.column_stack([corners[which], np.ones(len(which))])
        move, *_ = np.linalg.lstsq(known, np.asarray(geo.vertices), rcond=None)
        off = np.abs(known @ move - geo.vertices).max() / max(float(np.ptp(geo.vertices, axis=0).max()), 1e-9)
        if off > 1e-3 or np.abs(uv[:, 0] - codes[which, 0]).max() > 1e-3 or len(geo.faces) != 12:
            raise ValueError(tr("a model used with asset() is not a clean solid, so it can be placed, turned and scaled, but not cut or joined"))
        real = models[number].copy()
        t = np.eye(4)
        t[:3] = move.T
        real.apply_transform(t)
        scene.geometry[key] = real
        found.add(number)
    if found != set(models):
        raise ValueError(tr("a model used with asset() is not a clean solid, so it can be placed, turned and scaled, but not cut or joined"))
    return scene


def code_of(answer: str) -> str:
    blocks = re.findall(r"```[^\n`]*\n(.*?)```", answer, flags=re.S)
    return (max(blocks, key=len) if blocks else answer).strip()


class ScriptParams(PipelineParams):
    prompt: str = Field("", description="the object, or what to change in the input asset: \"wooden barrel with iron hoops\", "
                                        "\"make it taller and add a tap\"")
    code: str | None = Field(None, description="ready-made Sculta script (agents: read modeling_guide first); it is used as it is")
    code_file: str | None = Field(None, description="instead of code: path of a text file with the script (long scripts)")
    unit: Literal["m", "cm", "mm"] = Field("m", description="unit of the numbers in the script; the model is always saved in meters")
    review: int = Field(1, ge=0, le=3, description="how many times the AI looks at the preview and improves the model (only with a "
                                                  "description)")
    smooth: float = Field(35, ge=0, le=180, description="edges softer than this angle look smooth; 0 = faceted")


class Script(Pipeline):
    id = "3d.script"
    title = "Model from a script"
    description = ("Models hard-surface objects (props, furniture, architecture, mechanical parts) as exact closed solids with "
                   "materials, from a description or a Sculta script. Needs no GPU and no Blender. The script is kept: use the "
                   "asset as input to change it. Not for organic shapes such as characters.")
    resources = {"cpu"}
    kind = "mesh"
    accepts_input = True
    same_asset = True
    Params = ScriptParams

    def run(self, ctx: Context, params: ScriptParams) -> list[OutputFile]:
        sculta.require()
        before = next((f.read_text(encoding="utf-8") for f in ctx.input_files("source") if f.name == SCRIPT), None)
        if ctx.input is not None and before is None:
            raise ValueError(tr("this model was not made from a script: only models made with this tool can be changed here"))
        given = (params.code or "").strip()
        if params.code_file:
            path = Path(params.code_file)
            if not path.is_file() or path.stat().st_size > 1_000_000:
                raise ValueError(tr("the script file was not found or is too large: {path}", path=path))
            given = path.read_text(encoding="utf-8-sig").strip()
        if not given and not params.prompt.strip():
            raise ValueError(tr("describe the object or send a script"))
        with tempfile.TemporaryDirectory(prefix="forge-script-") as tmp:
            if given:
                code, out = given, Path(tmp)
                ctx.progress(0.3, tr("building the model"))
                report = self._build(ctx, code, out, params)
            else:
                code, out, report = self._write(ctx, params, before, Path(tmp))
            ctx.check_cancelled()
            files = []
            for name, role, mime in (("model.glb", "primary", "model/gltf-binary"), ("preview.png", "preview", "image/png")):
                if (out / name).is_file():
                    (ctx.version_dir / name).write_bytes((out / name).read_bytes())
                    files.append(OutputFile(ctx.version_dir / name, role, mime))
        source = ctx.version_dir / SCRIPT
        source.write_text(code + "\n", encoding="utf-8")
        ctx.meta["kind"] = "mesh"
        ctx.meta["prompt"] = params.prompt or (ctx.input.prompt if ctx.input is not None else None)
        ctx.meta["extra"] = jsonable({"stats": {"after": g.mesh_stats(g.load_mesh(ctx.version_dir / "model.glb"))},
                                      "script": {"engine": f"sculta {sculta.VERSION}", "parts": sorted(report.get("parts") or {}),
                                                 "copies": report.get("copies") or {}, "warnings": report.get("warnings") or [], "summary": report.get("text", "")}})
        if report.get("uses"):
            ctx.meta["extra"]["uses"] = report["uses"]
        return [*files, OutputFile(source, "source", "text/plain"), write_report(ctx, report)]

    def _build(self, ctx: Context, code: str, out: Path, params: ScriptParams) -> dict[str, Any]:
        ready, uses, later = bring_assets(ctx, code, out, params.unit)
        report = sculta.build(ready, out, unit=params.unit, smooth=params.smooth, cancel=ctx._cancel, models=bool(uses))
        report["uses"] = uses
        if later:
            g.save_mesh(put_back(out / "model.glb", later), out / "model.glb")
            g.preview_sheet(g.load_mesh(out / "model.glb")).save(out / "preview.png")
        ctx.log(report.get("text", "").strip())
        if report["copies"]:
            ctx.log("copies: " + ", ".join(f"{n} x{k}" for n, k in report["copies"].items()))
        return report

    def _write(self, ctx: Context, params: ScriptParams, before: str | None, tmp: Path) -> tuple[str, Path, dict[str, Any]]:
        from forge_core.content import is_nsfw

        system = SYSTEM.format(unit=params.unit, spec=sculta.spec(), patterns=sculta.spec("patterns"))
        style = (ctx.style("3d").get("prompt") or "").strip()
        request = f"Object: {params.prompt}" if before is None else (
            f"Current script:\n```\n{before}\n```\nChange it as asked and keep everything else as it is: {params.prompt}")
        history: list[dict[str, Any]] = [{"role": "user", "text": request + (f"\nStyle of the project: {style}" if style else "")}]
        best: tuple[str, Path, dict[str, Any]] | None = None
        rounds = 1 + (0 if is_nsfw(ctx.project) else params.review)   # the review sends the picture to the AI
        for r in range(rounds):
            for attempt in range(ATTEMPTS):
                ctx.check_cancelled()
                ctx.progress(0.05 + 0.85 * (r + attempt / ATTEMPTS) / rounds,
                             tr("the AI is improving the model") if r else tr("the AI is writing the model"))
                answer = ask(system, history)
                if best and answer.strip().strip("`.").upper() == "KEEP":
                    return best
                code, out = code_of(answer), tmp / f"{r}-{attempt}"
                out.mkdir()
                try:
                    best = code, out, self._build(ctx, code, out, params)
                    break
                except sculta.ScultaError as e:
                    ctx.log(tr("attempt {attempt} failed: {err}", attempt=attempt + 1, err=str(e)[:400]))
                    history.append({"role": "user", "text": f"The engine refused the script:\n{str(e)[:3000]}\nSend the complete corrected script."})
            else:
                if best:   # a failed improvement does not lose the model that already worked
                    return best
                raise ValueError(tr("the AI could not write a valid model in {n} attempts; describe a simpler object or try another "
                                    "model in Options", n=ATTEMPTS))
            if r + 1 < rounds:
                history.append({"role": "user", "images": [str(best[1] / "preview.png")], "text": (
                    f"It was built. Report:\n{str(best[2].get('text', ''))[:3000]}\nThe picture shows front, right, top and an angle. "
                    f"Compare it with the request ({params.prompt}): silhouette, proportions, floating or missing parts, detail, "
                    "materials. If it is good, answer only KEEP. Otherwise send the complete improved script.")})
        assert best is not None
        return best


SCRIPT_PIPELINES = [Script()]
