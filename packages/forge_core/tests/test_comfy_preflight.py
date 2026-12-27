"""What is missing in ComfyUI is explained before the workflow is queued."""
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parent))

from fake_comfy import FakeComfy  # noqa: E402
from forge_core import comfy_preflight  # noqa: E402
from forge_core.comfy import ComfyClient, ComfyError, ComfyOffline  # noqa: E402

INFO = {
    "UNETLoader": {"input": {"required": {"unet_name": [["a.safetensors"]], "weight_dtype": [["default", "fp8"], {}]}}},
    "KSampler": {"input": {"required": {"steps": ["INT", {}], "sampler_name": ["COMBO", {"options": ["euler"]}],
                                        "model": ["MODEL"]}}},
    "LoadImage": {"input": {"required": {"image": [["old.png"], {"image_upload": True}]}}},
    "LoadMesh": {"input": {"required": {"file": [["old.glb"]]}}},
}


def graph(unet="a.safetensors", sampler="euler"):
    return {"1": {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}},
            "2": {"class_type": "KSampler", "inputs": {"steps": 4, "sampler_name": sampler, "model": ["1", 0]}},
            "3": {"class_type": "LoadImage", "inputs": {"image": "forge/just_uploaded.png"}}}


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(comfy_preflight, "_cache", {})
    s = FakeComfy()
    s.object_info = INFO
    yield s
    s.close()


def test_complete_workflow_is_queued_and_the_info_is_cached(server):
    for _ in range(3):
        ComfyClient(server.url).queue(graph())
    assert server.count == 3 and server.info_requests == 1


def test_message_names_what_is_missing(server):
    g = {**graph("big_model.safetensors", "res_3s"), "4": {"class_type": "Trellis2LoadModel", "inputs": {}}}
    with pytest.raises(ComfyError) as e:
        ComfyClient(server.url).queue(g)
    msg = str(e.value)
    assert "Missing nodes: Trellis2LoadModel." in msg and "Missing model files: big_model.safetensors." in msg
    assert "KSampler.sampler_name = res_3s" in msg and "Setup" in msg and "{" not in msg
    assert server.count == 0


def test_model_installed_after_the_cache_is_seen(server):
    c = ComfyClient(server.url)
    c.queue(graph())
    server.object_info = {**INFO, "UNETLoader": {"input": {"required": {"unet_name": [["a.safetensors", "new.safetensors"]]}}}}
    c.queue(graph("new.safetensors"))
    assert server.count == 2 and server.info_requests == 2


def test_uploaded_files_are_not_checked(server):
    c = ComfyClient(server.url)
    c._uploaded.add("forge/mesh.glb")
    c.queue({"1": {"class_type": "LoadMesh", "inputs": {"file": "forge/mesh.glb"}}})
    assert server.count == 1


@pytest.mark.parametrize("info", [None, {}])
def test_without_object_info_comfy_decides(server, info):
    server.object_info = info
    c = ComfyClient(server.url)
    c.queue(graph("whatever.safetensors"))
    assert server.count == 1
    server.reject = {"error": {"type": "prompt_outputs_failed_validation", "message": "Prompt outputs failed validation"},
                     "node_errors": {"1": {"class_type": "UNETLoader", "errors": [
                         {"type": "value_not_in_list", "message": "Value not in list", "details": "unet_name: 'x' not in []",
                          "extra_info": {"input_name": "unet_name", "received_value": "x.safetensors"}},
                         {"type": "required_input_missing", "message": "Required input is missing", "details": "weight_dtype"}]}}}
    with pytest.raises(ComfyError) as e:
        c.queue(graph())
    assert "Missing model files: x.safetensors." in str(e.value)
    assert "UNETLoader: Required input is missing (weight_dtype)" in str(e.value)
    server.reject = {"error": {"type": "missing_node_type", "message": "Node 'Foo' not found.", "extra_info": {"class_type": "Foo"}},
                     "node_errors": {}}
    with pytest.raises(ComfyError, match="Missing nodes: Foo"):
        c.queue(graph())
    server.reject = {"error": "something else"}
    with pytest.raises(ComfyError, match="something else"):
        c.queue(graph())


def test_offline_is_readable(tmp_path):
    c = ComfyClient("http://127.0.0.1:1")
    assert c.ping() is False
    f = tmp_path / "a.png"
    f.write_bytes(b"x")
    for call in (lambda: c.queue(graph()), lambda: c.upload_image(f), lambda: c.models("vae"),
                 lambda: c.run_workflow(graph())):
        with pytest.raises(ComfyOffline, match=r"offline at http://127.0.0.1:1\. Start it in Options") as e:
            call()
        assert isinstance(e.value, httpx.HTTPError)
