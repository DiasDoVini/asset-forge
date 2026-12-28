import os

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from forge_core.config import Settings
from forge_core.pipeline import Modality, OutputFile, Pipeline, PipelineParams, Registry, set_registry
from forge_core.project import Project
from forge_core.runner import run_pipeline
from forge_core.server import create_app


class P(PipelineParams):
    size: int = 1200
    ext: str = "png"
    color: str = "red"


class Draw(Pipeline):
    id = "fake.draw"
    resources = {"cpu"}
    Params = P

    def run(self, ctx, p):
        out = ctx.version_dir / f"image.{p.ext}"
        Image.new("RGB", (p.size, p.size // 2), p.color).save(out)
        return [OutputFile(out)]


@pytest.fixture
def client(tmp_path):
    r = Registry()
    r.add(Modality(name="fake", pipelines=[Draw()]))
    set_registry(r)
    settings = Settings(projects_dir=tmp_path, comfy_url="http://127.0.0.1:1", host="127.0.0.1", port=8765, web_dist=None)
    with TestClient(create_app(settings, isolate_jobs=False), base_url="http://127.0.0.1:8765") as c:
        c.project = Project.create(tmp_path / "sample")
        yield c
    set_registry(None)


def make(client, **params):
    av = run_pipeline(client.project, "fake.draw", params, asset=params.pop("asset", None) or "royal-knight")
    row = next(r for r in client.get("/api/projects/sample/assets").json() if r["slug"] == av.slug)
    return av, row


def cached(client):
    return sorted((client.project.root / ".forge" / "thumbs").glob("*.webp"))


def test_small_copy_is_made_once(client, tmp_path):
    _, row = make(client)
    r = client.get(row["thumb_url"], params={"side": 256})
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    (tmp_path / "t.webp").write_bytes(r.content)
    assert Image.open(tmp_path / "t.webp").size == (256, 128)
    before = [f.stat().st_mtime_ns for f in cached(client)]
    assert client.get(row["thumb_url"], params={"side": 256}).content == r.content
    assert [f.stat().st_mtime_ns for f in cached(client)] == before and len(before) == 1
    again = client.get(row["thumb_url"], params={"side": 256}, headers={"If-None-Match": r.headers["etag"]})
    assert again.status_code == 304 and not again.content


def test_new_version_and_rewritten_file(client):
    av, first = make(client)
    one = client.get(first["thumb_url"])
    f = client.project.root / "assets" / av.slug / "v001" / "image.png"
    Image.new("RGB", (900, 900), "blue").save(f)
    os.utime(f, ns=(1, 1))
    two = client.get(first["thumb_url"], headers={"If-None-Match": one.headers["etag"]})
    assert two.status_code == 200 and two.content != one.content
    assert len(cached(client)) == 1   # the outdated copy is gone
    _, second = make(client, color="green")
    assert second["version"] == 2 and second["thumb_url"] != first["thumb_url"]


def test_originals_when_there_is_nothing_to_gain(client):
    _, small = make(client, size=64)
    assert client.get(small["thumb_url"]).headers["content-type"] == "image/png"
    _, gif = make(client, ext="gif", asset="spinning-coin")
    assert gif["thumb_url"] is None and gif["preview_url"].endswith(".gif")


def test_unreadable_picture_falls_back(client):
    av, row = make(client)
    f = client.project.root / "assets" / av.slug / "v001" / "image.png"
    f.write_bytes(b"not a picture")
    assert client.get(row["thumb_url"]).content == b"not a picture"


@pytest.mark.parametrize("path", ["royal-knight/v001/missing.png", "%2e%2e/project.yaml", "%2e%2e/.forge/index.png", "royal-knight/v001/asset.json"])
def test_only_pictures_of_assets(client, path):
    make(client)
    assert client.get(f"/api/projects/sample/thumbs/{path}").status_code == 404


def test_rejects_other_sizes_and_projects(client):
    _, row = make(client)
    assert client.get(row["thumb_url"], params={"side": 5000}).status_code == 404
    assert client.get(row["thumb_url"].replace("/sample/", "/nothing/")).status_code == 404
