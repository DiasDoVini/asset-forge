import pytest
from fastapi.testclient import TestClient
from PIL import Image

from forge_core.config import Settings
from forge_core.pipeline import Modality, OutputFile, Pipeline, PipelineParams, Registry, set_registry
from forge_core.project import Project, normalize_folder
from forge_core.runner import run_pipeline


class P(PipelineParams):
    prompt: str = "x"


class Make(Pipeline):
    id = "fake.make"
    resources = {"cpu"}
    Params = P

    def run(self, ctx, p):
        out = ctx.version_dir / "image.png"
        Image.new("RGB", (4, 4)).save(out)
        return [OutputFile(out)]


class Derive(Make):
    id = "fake.derive"
    requires_input = True


@pytest.fixture(autouse=True)
def reg():
    r = Registry()
    r.add(Modality(name="fake", pipelines=[Make(), Derive()]))
    set_registry(r)
    yield
    set_registry(None)


@pytest.fixture
def project(tmp_path):
    return Project.create(tmp_path / "p")


def test_normalize():
    assert normalize_folder(" Characters//Knight/ ") == "Characters/Knight"
    assert normalize_folder("../a/./b") == "a/b"
    assert normalize_folder(None) == ""


def test_inheritance_and_filters(project):
    run_pipeline(project, "fake.make", {"prompt": "knight"}, folder="Characters/Knight", category="character")
    run_pipeline(project, "fake.make", {"prompt": "sword"}, category="weapon")
    # derived (new slug) inherits folder and category from the input
    d = run_pipeline(project, "fake.derive", {"input_asset": "knight", "prompt": "knight walk"})
    assert project.store.get_meta(d.slug).folder == "Characters/Knight"
    assert project.store.get_meta(d.slug).category == "character"
    # explicit beats inheritance
    e = run_pipeline(project, "fake.derive", {"input_asset": "knight", "prompt": "boss"}, folder="Enemies")
    assert project.store.get_meta(e.slug).folder == "Enemies"

    s = project.store
    assert {r["slug"] for r in s.search(folder="Characters/Knight")} == {"knight", d.slug}
    assert {r["slug"] for r in s.search(folder="Characters", recursive=True)} == {"knight", d.slug}
    assert s.search(folder="Characters") == []
    assert [r["slug"] for r in s.search(folder="")] == ["sword"]
    assert [r["slug"] for r in s.search(category="weapon")] == ["sword"]
    assert s.search(q="Knight")  # search also matches by folder
    assert s.folder_counts() == {"Characters/Knight": 2, "": 1, "Enemies": 1}


def test_move_folder_and_reindex(project, tmp_path):
    src = tmp_path / "a.png"
    Image.new("RGB", (2, 2)).save(src)
    project.store.import_file(src, slug="a", folder="Chars/Hero/Anims")
    project.store.import_file(src, slug="b", folder="Chars/Hero")
    project.store.import_file(src, slug="c", folder="Chars/Heroine")
    assert project.store.move_folder("Chars/Hero", "Characters/Hero") == 2
    assert project.store.get_meta("a").folder == "Characters/Hero/Anims"
    assert project.store.get_meta("c").folder == "Chars/Heroine"  # similar prefix is not affected
    with pytest.raises(ValueError):
        project.store.move_folder("Characters", "Characters/x")
    # index is regenerable from _meta.json
    project.store.reindex()
    assert {r["slug"] for r in project.store.search(folder="Characters", recursive=True)} == {"a", "b"}


def test_api(tmp_path):
    from forge_core.server import create_app

    settings = Settings(projects_dir=tmp_path, comfy_url="http://127.0.0.1:1", host="127.0.0.1", port=0, web_dist=None)
    with TestClient(create_app(settings, isolate_jobs=False)) as c:
        c.post("/api/projects", json={"slug": "demo"})
        cats = c.get("/api/projects/demo").json()["categories"]
        assert any(x["id"] == "character" for x in cats)
        for name in ("k1", "k2", "s1"):
            c.post("/api/projects/demo/assets", files={"file": (f"{name}.png", _png(), "image/png")}, data={"asset": name})
        assert c.post("/api/projects/demo/folders", json={"path": "Empty"}).status_code == 201
        r = c.post("/api/projects/demo/assets/organize", json={"slugs": ["k1", "k2"], "folder": "Characters/K", "category": "character"})
        assert r.json()["updated"] == ["k1", "k2"]
        tree = c.get("/api/projects/demo/folders").json()
        paths = {f["path"]: f for f in tree["folders"]}
        assert paths["Characters"]["total"] == 2 and paths["Characters/K"]["count"] == 2 and "Empty" in paths
        assert tree["root_count"] == 1
        rows = c.get("/api/projects/demo/assets", params={"folder": "Characters", "recursive": True}).json()
        assert {r["slug"] for r in rows} == {"k1", "k2"} and rows[0]["category"] == "character"
        assert c.get("/api/projects/demo/assets/k1/1").json()["folder"] == "Characters/K"
        c.post("/api/projects/demo/folders/rename", json={"old": "Characters/K", "new": "Heroes/K"})
        assert {r["slug"] for r in c.get("/api/projects/demo/assets", params={"folder": "Heroes/K"}).json()} == {"k1", "k2"}
        c.delete("/api/projects/demo/folders", params={"path": "Heroes"})
        assert len(c.get("/api/projects/demo/assets", params={"folder": ""}).json()) == 3
        assert "Heroes" not in c.get("/api/projects/demo").json()["folders"]


def _png() -> bytes:
    import io

    b = io.BytesIO()
    Image.new("RGB", (2, 2)).save(b, "PNG")
    return b.getvalue()
