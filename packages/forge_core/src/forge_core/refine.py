"""Advanced generation: generate → review (Claude) → adjust loop, until the result is good.

Concepts
- Brief: what is wanted (prompt, reference images, criteria, iteration limit, target score).
- Refiner (per-modality plugin, registered in Modality.refiners): initial action, catalog of allowed adjustment
  actions and the previews (images) the critic sees — in 3D, renders from several angles.
- Iteration: action (pipeline + params) → result (new version of the session asset) → previews → review.
- Critic: "api" (Claude via API, automatic — forge_core.critic) or "manual" (the session pauses at
  awaiting_review and an agent via MCP, or a person in the UI, submits the review).

Placeholders in the action params (resolved by the engine):
    "$current"    result of the last successful iteration (e.g. input_asset of an edit)
    "$best"       result with the highest score so far
    "$reference"  first reference of the brief;  "$references" list of all of them

Storage: <project>/.forge/refine/<id>/session.json and iter_NN/ with the previews.

Contract for modalities:

    class MeshRefiner(Refiner):
        id = "3d.model"
        title = "3D model"
        def initial_action(self, brief): return Action(pipeline="3d.image_to_3d", params={"input_asset": "$reference"})
        def actions(self): return [ActionSpec("3d.ai_edit", "change shape/detail via image edit"), ...]
        def previews(self, ctx): ... renders ctx.asset into ctx.out_dir -> [Preview(path, "front"), ...]
    Modality(name="3d", refiners=[MeshRefiner()])
"""
from __future__ import annotations

import json
import shutil
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, ClassVar, Literal

from pydantic import BaseModel, Field

from .files import replace_file
from .i18n import tr

if TYPE_CHECKING:
    from .assets import AssetVersion
    from .project import Project

Status = Literal["ready", "running", "awaiting_review", "done", "failed", "cancelled"]
Verdict = Literal["accept", "revise", "restart"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- models

class Brief(BaseModel):
    prompt: str = Field(..., description="what you want to obtain")
    references: list[str] = Field(default_factory=list, description="reference images (slug@vN or paths)")
    criteria: list[str] = Field(default_factory=list, description="extra acceptance criteria")
    max_iterations: int = Field(6, ge=1, le=30)
    target_score: float = Field(8.0, ge=1, le=10, description="score (0-10) that ends the session as accepted")
    params: dict[str, Any] = Field(default_factory=dict, description="refiner options (e.g. target polycount)")


class Action(BaseModel):
    pipeline: str
    params: dict[str, Any] = Field(default_factory=dict)
    note: str = ""


class Preview(BaseModel):
    path: str           # relative to the session folder
    label: str = ""


class Review(BaseModel):
    score: float = Field(..., ge=0, le=10)
    verdict: Verdict
    summary: str = ""
    issues: list[str] = Field(default_factory=list)
    next_action: Action | None = None
    reviewer: str = "manual"
    created: datetime = Field(default_factory=_now)


class Iteration(BaseModel):
    n: int
    action: Action
    resolved_params: dict[str, Any] = Field(default_factory=dict)
    job_id: str | None = None
    result: str | None = None     # ref of the produced version
    error: str | None = None
    previews: list[Preview] = Field(default_factory=list)
    review: Review | None = None
    started: datetime = Field(default_factory=_now)
    finished: datetime | None = None


class RefineSession(BaseModel):
    id: str
    project: str
    refiner: str
    title: str = ""
    brief: Brief
    critic: Literal["api", "manual"] = "manual"
    asset: str                    # slug where each iteration becomes a version
    status: Status = "ready"
    pending_action: Action | None = None
    iterations: list[Iteration] = Field(default_factory=list)
    best: str | None = None
    final: str | None = None
    error: str | None = None
    message: str | None = None    # progress/human note
    driver: Literal["server", "local"] = "local"
    folder: str | None = None     # organization of the session asset (applied on the 1st iteration)
    category: str | None = None
    created: datetime = Field(default_factory=_now)
    updated: datetime = Field(default_factory=_now)

    def last_result(self) -> str | None:
        for it in reversed(self.iterations):
            if it.result:
                return it.result
        return None

    def best_iteration(self) -> Iteration | None:
        scored = [it for it in self.iterations if it.result and it.review]
        return max(scored, key=lambda it: (it.review.score, it.n)) if scored else None


# ---------------------------------------------------------------- refiner contract

@dataclass
class ActionSpec:
    pipeline: str
    when: str                       # when to use (text for the critic)
    hints: str = ""                 # parameter hints


@dataclass
class PreviewContext:
    project: "Project"
    session: RefineSession
    asset: "AssetVersion"
    out_dir: Path


class Refiner:
    id: ClassVar[str]               # "3d.model", "2d.asset"
    title: ClassVar[str] = ""
    description: ClassVar[str] = ""
    default_criteria: ClassVar[list[str]] = []

    @property
    def modality(self) -> str:
        return self.id.split(".", 1)[0]

    def initial_action(self, brief: Brief) -> Action:
        raise NotImplementedError

    def actions(self) -> list[ActionSpec]:
        raise NotImplementedError

    def previews(self, ctx: PreviewContext) -> list[Preview]:
        """Images the critic sees (write to ctx.out_dir; paths relative to the session folder)."""
        raise NotImplementedError

    def critic_guidance(self) -> str:
        """Domain notes for the critic (what to look at, common pitfalls)."""
        return ""

    def describe(self) -> dict[str, Any]:
        from .pipeline import get_registry

        reg = get_registry()
        acts = []
        for a in self.actions():
            p = reg.pipelines.get(a.pipeline)
            acts.append({"pipeline": a.pipeline, "when": a.when, "hints": a.hints,
                         "title": p.title if p else a.pipeline, "available": p is not None,
                         "params_schema": p.Params.model_json_schema() if p else None})
        return {"id": self.id, "title": self.title or self.id, "description": self.description,
                "modality": self.modality, "default_criteria": self.default_criteria, "actions": acts}


# ---------------------------------------------------------------- persistence

def sessions_dir(project: "Project") -> Path:
    d = project.forge_dir / "refine"
    d.mkdir(parents=True, exist_ok=True)
    return d


def session_dir(project: "Project", sid: str) -> Path:
    return sessions_dir(project) / sid


_locks: dict[str, threading.RLock] = {}


def _lock(sid: str) -> threading.RLock:
    return _locks.setdefault(sid, threading.RLock())


def save_session(project: "Project", s: RefineSession) -> RefineSession:
    s.updated = _now()
    d = session_dir(project, s.id)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "session.json.tmp"
    tmp.write_text(s.model_dump_json(indent=2), encoding="utf-8")
    replace_file(tmp, d / "session.json")
    return s


def load_session(project: "Project", sid: str) -> RefineSession:
    f = session_dir(project, sid) / "session.json"
    if not f.exists():
        raise FileNotFoundError(tr("refinement session not found: {sid}", sid=sid))
    return RefineSession.model_validate_json(f.read_text(encoding="utf-8"))


def list_sessions(project: "Project") -> list[RefineSession]:
    out = []
    for d in sessions_dir(project).iterdir():
        f = d / "session.json"
        if f.exists():
            try:
                out.append(RefineSession.model_validate_json(f.read_text(encoding="utf-8")))
            except ValueError:
                continue
    return sorted(out, key=lambda s: s.created, reverse=True)


# ---------------------------------------------------------------- engine

RunAction = Callable[[RefineSession, Action, dict[str, Any]], tuple[str | None, str | None, str | None]]
"""(session, action, resolved params) -> (result ref, job_id, error)."""


def get_refiner(refiner_id: str) -> Refiner:
    from .pipeline import get_registry

    reg = get_registry()
    try:
        return reg.refiners[refiner_id]
    except KeyError:
        raise KeyError(tr("unknown refiner: {refiner_id}. Available: {refiners}", refiner_id=refiner_id, refiners=sorted(reg.refiners))) from None


def local_runner(project: "Project", source: str = "local") -> RunAction:
    """Runs actions in the process itself (CLI/MCP), recording them in the job history."""
    from .jobstore import record_direct_run
    from .runner import run_pipeline

    def run(s: RefineSession, action: Action, params: dict[str, Any]):
        try:
            av = record_direct_run(
                source, project.slug, action.pipeline, params, s.asset, None, ["refine", s.id],
                lambda logs: run_pipeline(project, action.pipeline, params, asset=s.asset, tags=["refine", s.id],
                                          on_log=logs.append, on_progress=logs.progress))
            return av.ref, None, None
        except Exception as e:  # noqa: BLE001 - the error becomes part of the iteration (the critic decides what to do)
            return None, None, f"{type(e).__name__}: {e}"

    return run


class RefineEngine:
    def __init__(self, project: "Project", run_action: RunAction | None = None,
                 critic: Callable[[RefineSession, Refiner], Review] | None = None):
        self.project = project
        self.run_action = run_action or local_runner(project)
        self._critic = critic

    # -- creation ----------------------------------------------------------
    def create(self, refiner_id: str, brief: Brief, critic: Literal["api", "manual"] = "manual",
               title: str = "", asset: str | None = None, driver: Literal["server", "local"] = "local",
               folder: str | None = None, category: str | None = None) -> RefineSession:
        from .project import slugify

        refiner = get_refiner(refiner_id)
        sid = uuid.uuid4().hex[:10]
        base = slugify(asset or title or " ".join(brief.prompt.split()[:4]) or "refine")
        slug = slugify(asset) if asset else self.project.store.unique_slug(base)
        s = RefineSession(id=sid, project=self.project.slug, refiner=refiner_id, title=title or brief.prompt[:80],
                          brief=brief, critic=critic, asset=slug, driver=driver, folder=folder, category=category,
                          pending_action=refiner.initial_action(brief))
        return save_session(self.project, s)

    # -- running an iteration --------------------------------------
    def resolve(self, s: RefineSession, params: dict[str, Any]) -> dict[str, Any]:
        best = s.best_iteration()
        refs = s.brief.references
        subs = {"$current": s.last_result(), "$best": best.result if best else s.last_result(),
                "$reference": refs[0] if refs else None}

        def r(v: Any) -> Any:
            if isinstance(v, str):
                if v == "$references":
                    return list(refs)
                if v in subs:
                    if subs[v] is None:
                        raise ValueError(tr("{v} unavailable at this step", v=v))
                    return subs[v]
                return v
            if isinstance(v, list):
                out_list: list[Any] = []
                for y in v:
                    if y == "$references":
                        out_list.extend(refs)
                    else:
                        out_list.append(r(y))
                return out_list
            if isinstance(v, dict):
                return {k: r(x) for k, x in v.items()}
            return v

        return {k: r(v) for k, v in params.items()}

    def step(self, sid: str, on_progress: Callable[[str], None] | None = None) -> RefineSession:
        """Runs the pending action, generates previews and (if critic=api) reviews. Blocking."""
        with _lock(sid):
            s = load_session(self.project, sid)
            if s.status not in ("ready",) or s.pending_action is None:
                return s
            refiner = get_refiner(s.refiner)
            action = s.pending_action
            it = Iteration(n=len(s.iterations) + 1, action=action)
            s.status, s.pending_action, s.message = "running", None, tr("iteration {n}: {pipeline}", n=it.n, pipeline=action.pipeline)
            try:
                it.resolved_params = self.resolve(s, action.params)
            except ValueError as e:
                it.error = str(e)
            s.iterations.append(it)
            save_session(self.project, s)

        if on_progress:
            on_progress(s.message or "")
        if it.error is None:
            ref, job_id, err = self.run_action(s, action, it.resolved_params)
            it.result, it.job_id, it.error = ref, job_id, err
        if it.result:
            if len(s.iterations) == 1:
                self._apply_organization(s)
            try:
                av = self.project.store.get(it.result)
                out = session_dir(self.project, s.id) / f"iter_{it.n:02d}"
                out.mkdir(parents=True, exist_ok=True)
                it.previews = refiner.previews(PreviewContext(self.project, s, av, out))
            except Exception as e:  # noqa: BLE001
                it.error = tr("previews failed: {name}: {e}", name=type(e).__name__, e=e)
        it.finished = _now()

        with _lock(sid):
            s.status = "awaiting_review"
            s.message = tr("iteration {n} ready for review", n=it.n)
            save_session(self.project, s)

        if s.critic == "api":
            if on_progress:
                on_progress(tr("Claude is reviewing iteration {n}", n=it.n))
            try:
                review = self.critic(s, refiner)
            except Exception as e:  # noqa: BLE001 - no credit/credential: becomes a manual review
                with _lock(sid):
                    s.message = tr("automatic critic unavailable ({name}: {e}); awaiting manual review", name=type(e).__name__, e=e)
                    s.critic = "manual"
                    save_session(self.project, s)
                return s
            return self.review(sid, review)
        return s

    def critic(self, s: RefineSession, refiner: Refiner) -> Review:
        if self._critic:
            return self._critic(s, refiner)
        from .critic import review_iteration

        return review_iteration(self.project, s, refiner)

    # -- review -----------------------------------------------------------
    def review(self, sid: str, review: Review) -> RefineSession:
        """Records the review of the last iteration and decides: accept, stop at the limit or continue."""
        with _lock(sid):
            s = load_session(self.project, sid)
            if s.status in ("done", "cancelled") or not s.iterations:
                return s
            it = s.iterations[-1]
            it.review = review
            best = s.best_iteration()
            s.best = best.result if best else None
            ok_score = review.score >= s.brief.target_score and it.result is not None
            if review.verdict == "accept" or ok_score:
                s.status, s.final = "done", it.result or s.best
                s.message = tr("accepted at iteration {n} (score {score:g})", n=it.n, score=review.score)
            elif len(s.iterations) >= s.brief.max_iterations:
                s.status, s.final = "done", s.best
                s.message = tr("limit of {max_iterations} iterations reached; best result: {best} ", max_iterations=s.brief.max_iterations, best=s.best)
            elif review.next_action is None:
                s.status = "awaiting_review"
                s.message = tr("review without a next action; provide an action or accept")
            else:
                self._validate_action(s, review.next_action)
                s.pending_action, s.status = review.next_action, "ready"
                s.message = tr("next: {pipeline} — {note}", pipeline=review.next_action.pipeline, note=review.next_action.note)[:300]
            save_session(self.project, s)
            return s

    def _validate_action(self, s: RefineSession, a: Action) -> None:
        from .pipeline import get_registry
        from .runner import validate_params

        refiner = get_refiner(s.refiner)
        allowed = {x.pipeline for x in refiner.actions()}
        if a.pipeline not in allowed:
            raise ValueError(tr("action {pipeline} not allowed for this refiner ({allowed})", pipeline=a.pipeline, allowed=sorted(allowed)))
        # validates with placeholders replaced by plausible values
        probe = {k: ("x@v001" if isinstance(v, str) and v.startswith("$") else v) for k, v in a.params.items()}
        validate_params(get_registry().get(a.pipeline), probe)

    def cancel(self, sid: str) -> RefineSession:
        with _lock(sid):
            s = load_session(self.project, sid)
            if s.status not in ("done",):
                s.status, s.message = "cancelled", tr("cancelled")
                s.final = s.final or s.best
                save_session(self.project, s)
            return s

    # -- organization -------------------------------------------------------
    def _apply_organization(self, s: RefineSession) -> None:
        try:
            if s.folder is not None or s.category is not None:
                self.project.store.set_meta(s.asset, folder=s.folder, category=s.category)
        except FileNotFoundError:
            pass

    def run_until_pause(self, sid: str, on_progress: Callable[[str], None] | None = None,
                        should_stop: Callable[[], bool] | None = None) -> RefineSession:
        """Runs iterations while there is a pending action and the critic is automatic."""
        s = load_session(self.project, sid)
        while s.status == "ready" and not (should_stop and should_stop()):
            s = self.step(sid, on_progress)
            if s.critic != "api":
                break
        return s


def session_view(project: "Project", s: RefineSession, url_prefix: str | None = None,
                 abs_paths: bool = False) -> dict[str, Any]:
    """Dict for API/MCP with URLs or absolute paths of the previews."""
    d = s.model_dump(mode="json")
    base = session_dir(project, s.id)
    for it in d["iterations"]:
        for pv in it["previews"]:
            if url_prefix is not None:
                pv["url"] = f"{url_prefix}/.forge/refine/{s.id}/{pv['path']}"
            if abs_paths:
                pv["abs_path"] = str(base / pv["path"])
    return d


def copy_preview(src: Path, ctx: PreviewContext, name: str, label: str) -> Preview:
    dest = ctx.out_dir / name
    shutil.copy2(src, dest)
    return Preview(path=dest.relative_to(session_dir(ctx.project, ctx.session.id)).as_posix(), label=label)


def preview_from_image(img, ctx: PreviewContext, name: str, label: str) -> Preview:
    dest = ctx.out_dir / name
    img.save(dest)
    return Preview(path=dest.relative_to(session_dir(ctx.project, ctx.session.id)).as_posix(), label=label)


def summarize_history(s: RefineSession, limit: int = 8) -> str:
    lines = []
    for it in s.iterations[-limit:]:
        r = it.review
        lines.append(json.dumps({
            "iteration": it.n, "action": it.action.pipeline, "params": it.resolved_params or it.action.params,
            "action_note": it.action.note, "result": it.result, "error": it.error,
            "score": r.score if r else None, "verdict": r.verdict if r else None,
            "issues": r.issues if r else None}, ensure_ascii=False, default=str))
    return "\n".join(lines)
