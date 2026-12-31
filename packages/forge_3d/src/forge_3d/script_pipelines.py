"""3d.script: a model written as a short script and built by Sculta (see sculta.py), without Blender or GPU.

Whoever writes the script can be an agent (``code``, through MCP) or the AI chosen in Options (``prompt``). The script
stays with the asset, so the model can be changed later by instruction or by editing the code.
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any, Literal

from forge_core import Context, OutputFile, Pipeline, PipelineParams
from forge_core.i18n import tr
from pydantic import Field

from . import geometry as g
from . import sculta
from .pipelines import jsonable, write_report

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


def code_of(answer: str) -> str:
    blocks = re.findall(r"```[^\n`]*\n(.*?)```", answer, flags=re.S)
    return (max(blocks, key=len) if blocks else answer).strip()


class ScriptParams(PipelineParams):
    prompt: str = Field("", description="the object, or what to change in the input asset: \"wooden barrel with iron hoops\", "
                                        "\"make it taller and add a tap\"")
    code: str | None = Field(None, description="ready-made Sculta script (agents: read modeling_guide first); it is used as it is")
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
        if not params.code and not params.prompt.strip():
            raise ValueError(tr("describe the object or send a script"))
        with tempfile.TemporaryDirectory(prefix="forge-script-") as tmp:
            if params.code:
                code, out = params.code.strip(), Path(tmp)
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
                                                 "warnings": report.get("warnings") or [], "summary": report.get("text", "")}})
        return [*files, OutputFile(source, "source", "text/plain"), write_report(ctx, report)]

    def _build(self, ctx: Context, code: str, out: Path, params: ScriptParams) -> dict[str, Any]:
        report = sculta.build(code, out, unit=params.unit, smooth=params.smooth, cancel=ctx._cancel)
        ctx.log(report.get("text", "").strip())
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
