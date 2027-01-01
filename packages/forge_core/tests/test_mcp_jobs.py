"""Jobs an agent starts over MCP: waiting, leaving, batches, cancelling; and clear answers when something is wrong."""
import asyncio
import json
import threading

import pytest
from forge_core import ip_terms, mcp_jobs, mcp_server
from forge_core.mcp_server import ToolError
from forge_core.pipeline import Modality, OutputFile, Pipeline, PipelineParams, Registry, set_registry
from forge_core.project import ProjectRegistry
from forge_core.runner import run_pipeline
from pydantic import Field

gate = threading.Event()


class P(PipelineParams):
    prompt: str = ""
    steps: int = Field(4, ge=1, le=50)
    hold: bool = False
    fail: bool = False


class Note(Pipeline):
    id = "t.note"
    title = "Note"
    kind = "note"
    resources = {"cpu"}
    Params = P

    def run(self, ctx, p):
        ctx.progress(0.5, "half way")
        while p.hold and not gate.wait(0.02):
            ctx.check_cancelled()
        if p.fail:
            raise RuntimeError("the pencil broke")
        f = ctx.version_dir / "note.txt"
        f.write_text(p.prompt or "-")
        return [OutputFile(f)]


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_PROJECTS_DIR", str(tmp_path / "projects"))
    reg = Registry()
    reg.add(Modality(name="t", title="T", pipelines=[Note()]))
    set_registry(reg)
    gate.clear()

    def here(project, pipeline, params, *, asset=None, name=None, tags=None, on_log=None, on_progress=None, cancel=None, **_):
        return run_pipeline(project, pipeline, params, asset=asset, name=name, tags=tags, on_log=on_log, on_progress=on_progress, cancel=cancel)

    monkeypatch.setattr(mcp_server, "_run", here)          # the real one is a new process, which would not know this pipeline
    yield ProjectRegistry(tmp_path / "projects").create("demo")
    gate.set()
    set_registry(None)


def call(name, **args):
    return asyncio.run(getattr(mcp_server, name)(**args))


def told(tool, args) -> str:
    """What the agent reads when the call fails."""
    with pytest.raises(ToolError) as e:
        asyncio.run(mcp_server.mcp.call_tool(tool, args))
    return str(e.value)


def first(out):
    return json.loads(out[0])


def test_run_waits_for_the_asset(demo):
    out = first(call("run_pipeline_tool", project="demo", pipeline="t.note", params={"prompt": "hi"}, asset="memo"))
    assert "memo" in json.dumps(out)
    assert demo.store.get("memo").version == 1


def test_long_job_is_left_and_found_again(demo):
    out = first(call("run_pipeline_tool", project="demo", pipeline="t.note", params={"hold": True}, asset="slow", wait=0))
    job = out["job_id"]
    assert first(call("job_status", job_id=job))["status"] in ("queued", "running")
    gate.set()
    assert "slow" in json.dumps(first(call("job_status", job_id=job, wait=20)))
    assert mcp_jobs.status(job)["status"] == "done"


def test_batch_goes_on_after_a_failure(demo):
    jobs = mcp_server.run_batch("demo", [{"pipeline": "t.note", "params": {"fail": True}, "asset": "a"}, {"pipeline": "t.note", "asset": "b"}])
    rows = json.loads(call("job_status", job_id=[j["job_id"] for j in jobs], wait=20)[0])
    assert [r["status"] for r in rows] == ["error", "done"]
    assert "pencil" in json.dumps(rows[0])
    assert "run 1" in told("run_batch", {"project": "demo", "runs": [{"pipeline": "t.note", "parameters": {}}]})


def test_cancel(demo):
    job = first(call("run_pipeline_tool", project="demo", pipeline="t.note", params={"hold": True}, wait=0))["job_id"]
    assert mcp_server.cancel_job(job)["status"] == "cancelled"


def test_failures_say_why(demo):
    assert "the pencil broke" in told("run_pipeline", {"project": "demo", "pipeline": "t.note", "params": {"fail": True}})
    text = told("run_pipeline", {"project": "demo", "pipeline": "t.note", "params": {"promt": "x", "steps": 99}})
    assert "promt" in text and "did you mean prompt" in text and "hold" in text        # the name and what is accepted
    assert "steps" in text and "99" in text and "50" in text                              # the value and the limit


def test_risky_terms_are_told(demo):
    found = ip_terms.check({"prompt": "a soldier with a lightsaber", "code": "lightsaber", "steps": 3})
    assert [f["term"] for f in found] == ["lightsaber"] and found[0]["instead"]
    assert ip_terms.check({"prompt": "a wooden chair"}) == []
    assert "lightsaber" in ip_terms.warning(found)
