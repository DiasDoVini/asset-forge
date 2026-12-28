"""Keys of the paid 3D services: checked before saving, kept in settings.json, never sent back or to another host."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from forge_core import cloud3d
from forge_core.config import Settings, get_settings

KEY = "msy_test-only-0123456789"


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_PROJECTS_DIR", str(tmp_path / "projects"))
    get_settings.cache_clear()          # settings.json must be the one in tmp_path
    for cls in cloud3d.PROVIDERS.values():
        monkeypatch.delenv(cls.env, raising=False)
    from forge_core.server import create_app

    def answer(req: httpx.Request) -> httpx.Response:
        good = req.headers.get("authorization") == f"Bearer {KEY}"
        if not good:
            return httpx.Response(401, json={"code": "api_key_invalid", "message": "no"})
        return httpx.Response(200, json={"balance": 12, "code": 0, "data": {"balance": 34}, "plan": "pro"})

    monkeypatch.setattr(cloud3d, "_transport", httpx.MockTransport(answer))
    settings = Settings(projects_dir=tmp_path / "projects", comfy_url="http://127.0.0.1:9", host="127.0.0.1", port=8765, web_dist=None)
    with TestClient(create_app(settings, isolate_jobs=False), base_url="http://127.0.0.1:8765") as c:
        yield c, tmp_path
    get_settings.cache_clear()


def test_key_is_checked_saved_hidden_and_removed(web):
    c, root = web
    assert [s["available"] for s in c.get("/api/cloud3d").json()] == [False, False]
    assert c.put("/api/cloud3d/meshy/key", json={"key": "msy_wrong-one-123"}).status_code == 400
    assert not (root / "settings.json").exists() or "wrong" not in (root / "settings.json").read_text()
    r = c.put("/api/cloud3d/meshy/key", json={"key": f"  {KEY} "})
    assert r.status_code == 200 and r.json()["balance"] == 12 and r.json()["key_saved"]
    assert json.loads((root / "settings.json").read_text())["cloud3d"]["meshy_key"] == KEY
    assert KEY not in r.text and KEY not in c.get("/api/cloud3d").text and KEY not in c.get("/api/system").text
    assert c.delete("/api/cloud3d/meshy/key").json()["available"] is False
    assert KEY not in (root / "settings.json").read_text()


@pytest.mark.parametrize("key", ["", "two words", "line\nbreak", "chavé"])
def test_malformed_key(web, key):
    assert web[0].put("/api/cloud3d/tripo/key", json={"key": key}).status_code == 400


def test_unknown_service(web):
    assert web[0].put("/api/cloud3d/other/key", json={"key": KEY}).status_code == 404
    assert web[0].delete("/api/cloud3d/other/key").status_code == 404


def test_estimate(web):
    def ask(**params):
        return web[0].post("/api/cloud3d/estimate", json={"pipeline": "3d.cloud_text_to_3d", "params": {"prompt": "x", **params}}).json()

    assert ask() == {"credits": 30, "error": None}
    assert ask(provider="tripo", tripo={"model": "v3.1-20260211"})["credits"] == 20
    assert ask(resume_task="abc")["credits"] == 0
    bad = ask(provider="tripo", tripo={"smart_low_poly": True})
    assert bad["credits"] is None and bad["error"] and "Value error" not in bad["error"]
