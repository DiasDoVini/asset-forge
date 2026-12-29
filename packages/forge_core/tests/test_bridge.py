"""Connected tools: finding Unreal, what is staged for each asset, and the rules that protect the user's project.
The import itself runs inside Unreal and is not covered here: a stand-in takes the engine's place."""
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from forge_core import Project
from forge_core.bridge import BridgeError, blender, inbox, unreal, unreal_find
from forge_core.bridge.unreal_stage import UnrealOptions, asset_path, stage
from forge_core.config import Settings, get_settings


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FORGE_PROJECTS_DIR", str(tmp_path / "projects"))
    get_settings.cache_clear()
    monkeypatch.setattr(unreal_find, "launcher_engines", lambda path=None: [])
    monkeypatch.setattr(unreal_find, "registry_engines", lambda: [])
    monkeypatch.setattr(unreal_find, "editor_command_lines", lambda: [])
    yield tmp_path
    get_settings.cache_clear()


@pytest.fixture
def forge(home):
    p = Project.create(home / "projects" / "demo", name="Demo")
    src = home / "potion.png"
    Image.new("RGBA", (16, 16), (200, 30, 30, 255)).save(src)
    p.store.import_file(src, slug="potion", modality="2d", kind="image", folder="Items/Drinks")
    return p


def _engine(root: Path, version=(5, 9, 1)) -> Path:
    for name in ("UnrealEditor-Cmd", "UnrealEditor"):
        exe = unreal_find._exe(root, name)
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"")
    (root / "Engine/Build").mkdir(parents=True)
    (root / "Engine/Build/Build.version").write_text(json.dumps(dict(zip(("MajorVersion", "MinorVersion", "PatchVersion"), version))))
    return root


def _game(root: Path, name="My Game", engine="5.9") -> Path:
    (root / name / "Config").mkdir(parents=True)
    f = root / name / f"{name}.uproject"
    f.write_text(json.dumps({"EngineAssociation": engine}))
    return f


def test_launcher_list_only_gives_engines(tmp_path):
    f = tmp_path / "LauncherInstalled.dat"
    f.write_text(json.dumps({"InstallationList": [{"InstallLocation": "D:/UE_5.9", "AppName": "UE_5.9"},
                                                  {"InstallLocation": "D:/Game", "AppName": "SomeGame"}]}))
    assert unreal_find.launcher_engines(f) == ["D:/UE_5.9"]
    assert unreal_find.launcher_engines(tmp_path / "none.dat") == []


def test_engine_must_match_the_project(home):
    unreal_find.add_engine(str(_engine(home / "UE_5.9")))
    assert [e.full for e in unreal_find.engines()] == ["5.9.1"]
    assert unreal_find.engine_for(_game(home)).version == "5.9"
    assert unreal_find.engine_for(_game(home, "Old", "5.4")) is None       # another version would convert the project
    with pytest.raises(BridgeError):
        unreal_find.add_engine(str(home))


def test_projects_are_added_by_the_user_and_found_by_name(home):
    game = _game(home)
    with pytest.raises(BridgeError):
        unreal_find.find_registered("My Game")
    assert unreal_find.add_project(str(game.parent))["name"] == "My Game"      # the folder is enough
    assert unreal_find.find_registered("my game")["path"] == game.as_posix()
    unreal_find.add_project(str(_game(home / "copy")))
    with pytest.raises(BridgeError, match="more than one"):
        unreal_find.find_registered("My Game")
    unreal_find.remove_project(str(game))
    assert game.exists() and len(unreal_find.projects()) == 1


def test_project_settings_are_read_from_repeated_ini_keys(home):
    game = _game(home)
    (game.parent / "Config/DefaultEngine.ini").write_text(
        "[/Script/Engine.RendererSettings]\nr.ForwardShading=False\nr.ForwardShading=True\n"
        "[/Script/PythonScriptPlugin.PythonScriptPluginSettings]\n;bRemoteExecution=True\n")
    assert unreal_find.forward_shading(game.parent) and not unreal_find.remote_execution(game.parent)


def test_paths_in_unreal():
    assert asset_path("Items/Drinks", "red-potion_2") == "Items/Drinks/RedPotion2"
    assert asset_path("", "potion") == "Potion"


def test_stage_keeps_the_place_an_asset_already_has(forge, tmp_path):
    job = json.loads(Path(stage(forge, ["potion"], tmp_path / "a").job).read_text(encoding="utf-8"))
    assert job["root"] == "/Game/AssetForge/Demo" and job["items"][0]["path"] == "Items/Drinks/Potion"
    again = stage(forge, ["potion"], tmp_path / "b", known={"potion": "Old/Potion"})
    assert again.items[0]["path"] == "Old/Potion"
    with pytest.raises(BridgeError):
        stage(forge, [], tmp_path / "c")


def _send(forge, game, monkeypatch, **kw):
    seen = {}

    def run(engine, uproject, job, **_):
        seen["how"] = "headless"
        return {"ok": True, "engine": "5.9.1", "items": [{"ref": "potion@v001", "ok": True, "assets": [], "warnings": []}]}

    monkeypatch.setattr(unreal, "run_headless", run)
    monkeypatch.setattr(unreal, "run_live", lambda *a, **k: {**run(*a), "how": seen.update(how="live")})
    return unreal.send(forge, ["potion"], game, **kw), seen


def test_send_rules(forge, home, monkeypatch):
    unreal_find.add_engine(str(_engine(home / "UE_5.9")))
    game = _game(home)
    before = game.read_bytes()
    with pytest.raises(BridgeError):
        _send(forge, "", monkeypatch)                                     # no default project
    with pytest.raises(BridgeError):
        _send(forge, str(game), monkeypatch)                              # never added by the user
    unreal_find.add_project(str(game))
    res, seen = _send(forge, "My Game", monkeypatch)
    assert res["ok"] and seen["how"] == "headless"

    monkeypatch.setattr(unreal_find, "editor_command_lines", lambda: [f'UnrealEditor.exe "{game}"'])
    with pytest.raises(BridgeError, match="open in Unreal"):
        _send(forge, "My Game", monkeypatch)                              # open and not allowed
    unreal_find.set_live(str(game), True)
    assert _send(forge, "My Game", monkeypatch)[1]["how"] == "live"
    with pytest.raises(BridgeError):
        _send(forge, "My Game", monkeypatch, mode="headless")             # two Unreals on one project would lose work
    assert game.read_bytes() == before


def test_headless_reports_what_unreal_said(home, monkeypatch):
    engine = unreal_find.read_engine(_engine(home / "UE_5.9"), "setting")
    job = home / "job"
    job.mkdir()
    (job / "job.json").write_text("{}")

    def command(code):
        return lambda *a: [sys.executable, "-c", code]

    done = "print('LogPython: Asset Forge: mesh ready'); print('x: Asset Forge: mesh ready'); " \
           f"open({(job / 'result.json').as_posix()!r}, 'w').write('{{\"ok\": true}}')"
    monkeypatch.setattr(unreal, "_command", command(done))
    said = []
    assert unreal.run_headless(engine, home / "G.uproject", job / "job.json", log=said.append)["ok"]
    assert said.count("mesh ready") == 1
    (job / "result.json").unlink()
    monkeypatch.setattr(unreal, "_command", command("print('LogInit: Error: something broke')"))
    with pytest.raises(BridgeError, match="something broke"):
        unreal.run_headless(engine, home / "G.uproject", job / "job.json")


def test_options_are_checked():
    with pytest.raises(ValueError):
        UnrealOptions.model_validate({"collision": "maybe"})


def test_blender_scripts_run_without_autoexec(home, monkeypatch):
    """Files from the internet may carry scripts: Blender must never run them."""
    seen = {}

    class Done:
        returncode, stdout, stderr = 0, "", ""

    monkeypatch.setattr(blender, "require", lambda: "blender")
    monkeypatch.setattr(blender.subprocess, "run", lambda cmd, **k: seen.update(cmd=cmd) or Done())
    blender.run_script(blender.SCRIPTS / "convert.py", {"src": "a"})
    assert {"--background", "--factory-startup", "--disable-autoexec"} <= set(seen["cmd"])


def test_watched_folders_are_opt_in(home):
    assert inbox.watched() == []
    with pytest.raises(BridgeError):
        inbox.set_watched([str(home / "nope")])
    assert inbox.set_watched([str(home), str(home)]) == [home.resolve().as_posix()]


def test_routes(forge, home, monkeypatch):
    from forge_core.server import create_app

    monkeypatch.setattr(blender, "find", lambda: None)
    settings = Settings(projects_dir=home / "projects", comfy_url="http://127.0.0.1:9", host="127.0.0.1", port=8765, web_dist=None)
    game = _game(home)
    with TestClient(create_app(settings, isolate_jobs=False), base_url="http://127.0.0.1:8765") as c:
        assert c.get("/api/bridge").json()["unreal"] == {"engines": [], "projects": []}
        assert c.post("/api/bridge/unreal/projects", json={"path": str(home / "x.uproject")}).status_code == 400
        assert c.post("/api/bridge/unreal/projects", json={"path": str(game)}).json()["engine_installed"] is False
        send = "/api/projects/demo/bridge/unreal/send"
        assert c.post(send, json={"refs": ["potion"], "uproject": "Other"}).status_code == 400
        assert c.post(send, json={"refs": ["potion"], "uproject": "My Game", "options": {"nanite": "x"}}).status_code == 400
        monkeypatch.setattr(unreal, "send", lambda p, refs, up, opts, **k: {"ok": True, "items": [{"ref": refs[0], "ok": True, "assets": []}]})
        t = c.post(send, json={"refs": ["potion"], "uproject": "My Game"}).json()
        for _ in range(100):
            t = c.get(f"/api/bridge/tasks/{t['id']}").json()
            if t["status"] == "done":
                break
        assert t["result"]["ok"] and "1" in t["message"]
        assert c.post("/api/projects/demo/bridge/blender/open", json={"ref": "potion"}).status_code == 400
        assert c.get("/api/projects/demo/bridge/inbox").json() == {"open": [], "files": []}


@pytest.mark.parametrize("alphas, expect", [((255, 255), ""), ((0, 255), "mask"), ((128, 255), "blend")])
def test_transparency_is_measured(alphas, expect):
    from forge_core.bridge.glb import _transparency

    im = Image.new("RGBA", (8, 8), (9, 9, 9, alphas[0]))
    im.paste((9, 9, 9, alphas[1]), (0, 0, 4, 8))
    assert _transparency(im) == expect
    assert _transparency(im.convert("RGB")) == "" and _transparency(None) == ""
