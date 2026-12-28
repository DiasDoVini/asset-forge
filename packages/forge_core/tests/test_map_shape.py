"""Routes for the shape of a map, and the download of the ready outlines (from a local mock)."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from forge_core.config import Settings
from forge_core.server import create_app

COUNTRY = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"ADM0_A3": "TST", "NAME_EN": "Testland",
           "NAME_PT": "Testelândia"}, "geometry": {"type": "MultiPolygon", "coordinates": [
               [[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]], [[[80, 0], [82, 0], [82, 2], [80, 2], [80, 0]]]]}}]}
STATES = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"iso_3166_2": "TS-A", "name": "Alpha",
          "admin": "Testland"}, "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [5, 0], [5, 10], [0, 0]]]}}]}


@pytest.fixture
def api(tmp_path):
    settings = Settings(projects_dir=tmp_path / "projects", comfy_url="http://127.0.0.1:9", host="127.0.0.1", port=8765, web_dist=None)
    with TestClient(create_app(settings, isolate_jobs=False), base_url="http://127.0.0.1:8765") as c:
        assert c.post("/api/projects", json={"slug": "demo"}).status_code == 201
        yield c, settings.projects_dir


def test_trace_shape_and_edge(api):
    c, _ = api
    im = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((20, 20, 180, 80), fill="red")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    data = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    t = c.post("/api/projects/demo/map/outline/trace", json={"data": data, "name": "egg.png"}).json()
    assert t["pieces"] == 1 and 2.4 < t["ratio"] < 2.9 and t["outline"]["source"] == "egg.png"
    assert c.post("/api/projects/demo/map/outline/trace", json={"data": "bm9wZQ=="}).status_code == 422
    r = c.post("/api/projects/demo/map/template", json={"template": "blank", "size": 120, "length": 60, "outline": t["outline"],
                                                        "body": {"kind": "plate"}, "resolution": 65})
    doc = r.json()["doc"]
    assert doc["size"] == [120, 60] and doc["body"]["kind"] == "plate"
    e = c.post("/api/projects/demo/map/edge.bin", json={"doc": doc})
    h = c.post("/api/projects/demo/map/heights.bin", json={"doc": doc})
    assert (e.headers["x-rows"], e.headers["x-cols"]) == (h.headers["x-rows"], h.headers["x-cols"])
    d = np.frombuffer(e.content, "<f4")
    assert d.min() < 0 < d.max()
    v = c.post("/api/projects/demo/map/volumes", json={"doc": doc}).json()
    assert [x["kind"] for x in v["volumes"]] == ["body"]
    doc["objects"] = [{"id": "lost", "kind": "crate", "x": 1, "y": 1}]
    got = c.post("/api/projects/demo/map/shape", json={"doc": doc, "outline": {"shape": "circle"}}).json()
    assert got["info"]["outside"] == {"objects": ["lost"]} and got["doc"]["objects"]
    got = c.post("/api/projects/demo/map/shape", json={"doc": doc, "remove_outside": True}).json()
    assert got["info"]["outside"] and not got["doc"]["objects"]
    got = c.post("/api/projects/demo/map/shape", json={"doc": doc, "size": [240, 120]}).json()
    assert got["doc"]["size"] == [240, 120] and got["info"]["outside"] == {}
    plain = {**doc, "outline": None}
    assert c.post("/api/projects/demo/map/edge.bin", json={"doc": plain}).status_code == 204
    r = c.post("/api/projects/demo/map/template", json={"template": "moba", "size": 100, "outline": {"shape": "ring", "hole": 0.8}})
    assert r.status_code == 422


def test_ready_outlines_download_and_use(api, tmp_path, monkeypatch):
    from forge_core import map_shape
    from forge_map import ready_outlines as ro

    c, root = api
    assert c.get("/api/projects/demo/map/outline/ready").json()["entries"] == []
    assert c.post("/api/projects/demo/map/outline/trace", json={"ready": "TST"}).status_code == 422
    content = {"a.geojson": json.dumps(COUNTRY).encode(), "b.geojson": json.dumps(STATES).encode()}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = content[self.path[1:]]
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    class Local(ro.DataFile):
        @property
        def url(self):
            return f"http://127.0.0.1:{server.server_port}/{self.name}"

    def blob(b: bytes) -> str:
        return hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()

    task = SimpleNamespace(out=lambda s: None, total=0, done=0, cancel=threading.Event())
    monkeypatch.setattr(ro, "FILES", tuple(Local(n, len(b), "0" * 40) for n, b in content.items()))
    with pytest.raises(RuntimeError):                  # another content than expected is thrown away
        map_shape.install_outlines(task, root)
    assert not ro.installed(root)
    monkeypatch.setattr(ro, "FILES", tuple(Local(n, len(b), blob(b)) for n, b in content.items()))
    map_shape.install_outlines(task, root)
    server.shutdown()
    ready = c.get("/api/projects/demo/map/outline/ready").json()
    assert ready["installed"] and {e["id"] for e in ready["entries"]} == {"TST", "TS-A"}
    t = c.post("/api/projects/demo/map/outline/trace", json={"ready": "testland"}).json()
    assert t["pieces"] == 1 and t["ratio"] == pytest.approx(1, rel=0.02)       # the far island stays out


def test_setup_lists_the_outlines():
    from forge_core import setup_catalog

    it = setup_catalog.get("map:outlines")
    assert it is not None and it.size > 5_000_000 and it.license
