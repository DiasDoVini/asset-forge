"""Protection of the local API against other websites (CSRF, DNS rebinding)."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from forge_core.config import Settings
from forge_core.server import create_app


def client(tmp_path, monkeypatch, host="127.0.0.1", allowed="", base="http://127.0.0.1:8765"):
    monkeypatch.setenv("FORGE_ALLOWED_HOSTS", allowed)
    s = Settings(projects_dir=tmp_path, comfy_url="http://127.0.0.1:1", host=host, port=8765, web_dist=None)
    return TestClient(create_app(s, isolate_jobs=False, persist_jobs=False), base_url=base)


@pytest.mark.parametrize("host,ok", [
    ("localhost:8765", True), ("127.0.0.1", True), ("[::1]:8765", True), ("LOCALHOST:5173", True), ("localhost.", True),
    ("evil.example:8765", False), ("localhost.evil.example", False), ("127.0.0.1.evil.example", False),
    ("192.168.0.9:8765", False), ("[::1", False), ("evil.example@localhost", False), ("localhost@evil.example", False),
])
def test_host(tmp_path, monkeypatch, host, ok):
    r = client(tmp_path, monkeypatch).get("/api/projects", headers={"Host": host})
    assert r.status_code == (200 if ok else 403)
    if not ok:
        assert "FORGE_ALLOWED_HOSTS" in r.json()["detail"]


def test_host_with_other_bind_addresses(tmp_path, monkeypatch):
    def status(c, host):
        return c.get("/api/projects", headers={"Host": host}).status_code

    c = client(tmp_path, monkeypatch, host="0.0.0.0", allowed="Forge.Lan, other.test:9000")
    assert [status(c, h) for h in ("192.168.0.9:8765", "forge.lan", "other.test", "evil.example")] == [200, 200, 200, 403]
    c = client(tmp_path, monkeypatch, host="192.168.0.9")
    assert [status(c, h) for h in ("192.168.0.9:8765", "localhost:8765", "192.168.0.10")] == [200, 200, 403]


@pytest.mark.parametrize("headers,ok", [
    ({}, True),                                                              # CLI, MCP, curl
    ({"Origin": "http://127.0.0.1:8765", "Sec-Fetch-Site": "same-origin"}, True),
    ({"Origin": "http://localhost:5173", "Sec-Fetch-Site": "cross-site"}, True),    # dev server calling the API directly
    ({"Host": "localhost:5174", "Origin": "http://localhost:5174"}, True),   # through the Vite proxy, on any port
    ({"Host": "localhost", "Origin": "http://localhost"}, True),
    ({"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}, False),
    ({"Origin": "http://127.0.0.1:3000", "Sec-Fetch-Site": "same-site"}, False),
    ({"Origin": "null"}, False),
    ({"Sec-Fetch-Site": "cross-site"}, False),
    ({"Sec-Fetch-Site": "none"}, True),
])
def test_origin(tmp_path, monkeypatch, headers, ok):
    c = client(tmp_path, monkeypatch)
    assert c.post("/api/projects", json={"slug": "demo"}, headers=headers).status_code == (201 if ok else 403)
    assert c.get("/api/projects", headers=headers).status_code == 200
    if ok:
        with c.websocket_connect("ws://127.0.0.1:8765/api/events", headers=headers):
            pass
    elif "Origin" in headers:
        with pytest.raises(WebSocketDisconnect), c.websocket_connect("ws://127.0.0.1:8765/api/events", headers=headers):
            pass


def test_origin_behind_a_proxy(tmp_path, monkeypatch):
    c = client(tmp_path, monkeypatch, allowed="forge.example")
    assert c.post("/api/projects", json={"slug": "a"}, headers={"Origin": "https://forge.example"}).status_code == 201


def test_cors_preflight_of_the_dev_server(tmp_path, monkeypatch):
    c = client(tmp_path, monkeypatch)
    h = {"Access-Control-Request-Method": "POST"}
    r = c.options("/api/projects", headers={**h, "Origin": "http://localhost:5173"})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-origin" not in c.options("/api/projects", headers={**h, "Origin": "https://evil.example"}).headers
