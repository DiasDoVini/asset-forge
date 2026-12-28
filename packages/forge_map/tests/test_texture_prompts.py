"""map.textures: the prompt of each material (the image model is replaced)."""
import numpy as np
from PIL import Image

from forge_2d import pipelines as p2d
from forge_core.comfy import ComfyClient
from forge_core.project import ProjectRegistry
from forge_core.runner import run_pipeline
from forge_map.doc import MapDoc, Material


def test_materials_are_prompted_without_the_theme(tmp_path, monkeypatch):
    sent, starts, steps = [], [], []

    def upload(self, path, *a, **k):
        starts.append(np.asarray(Image.open(path).convert("RGB")).reshape(-1, 3).mean(0))
        return "start.png"

    monkeypatch.setattr(ComfyClient, "upload_image", upload)

    def fake_run(ctx, graph, want, **kw):
        sent.append(next(n["inputs"]["text"] for n in graph.to_dict().values() if n["class_type"] == "CLIPTextEncode"))
        steps.append(next(n["inputs"]["denoise"] for n in graph.to_dict().values() if n["class_type"] == "KSampler"))
        return {want[0]: Image.new("RGB", (256, 256), "#507040")}

    monkeypatch.setattr(p2d, "_run", fake_run)
    monkeypatch.setattr(p2d, "_ensure_comfy", lambda *a, **k: None)
    proj = ProjectRegistry(tmp_path).create("demo", style={"prompt": "hand-painted look"})
    doc = MapDoc(size=(32, 32), theme="pine valley with plank bridges",
                 materials=[Material(id="g", preset="grass", color="#40a030", prompt="short grass."),
                            Material(id="m", name="Mud", preset="mud"), Material(id="p", preset="planks", prompt="old boards")])
    run_pipeline(proj, "map.build", {"doc": doc.model_dump(mode="json")}, asset="m")
    av = run_pipeline(proj, "map.textures", {"input_asset": "m", "size": 256})
    assert "short grass, continuous" in sent[0] and "Mud ground surface" in sent[1] and len(sent) == 3
    # loose ground starts from noise in its color, without asking for a pattern; planks are laid out by the prompt
    assert "pattern" not in sent[0] + sent[1] and "pattern, old boards" in sent[2]
    assert len(starts) == 2 and np.abs(starts[0] - (0x40, 0xA0, 0x30)).max() < 3
    assert steps == [0.8, 0.8, 1.0]
    for text in sent:
        low = text.lower()
        assert "hand-painted look" in low and "straight from above" in low
        assert "pine" not in low and "bridge" not in low and "tile" not in low
    folder = proj.store.version_dir("m", av.version)
    saved = MapDoc.model_validate_json((folder / "map.json").read_text(encoding="utf-8"))
    for mat in saved.materials:
        assert mat.texture.startswith("file:textures/") and (folder / mat.texture[5:]).exists()
