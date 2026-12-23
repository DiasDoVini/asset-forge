"""map.textures: the prompt of each material (the image model is replaced)."""
from PIL import Image

from forge_2d import pipelines as p2d
from forge_core.project import ProjectRegistry
from forge_core.runner import run_pipeline
from forge_map.doc import MapDoc, Material


def test_materials_are_prompted_without_the_theme(tmp_path, monkeypatch):
    sent = []

    def fake_run(ctx, graph, want, **kw):
        sent.append(next(n["inputs"]["text"] for n in graph.to_dict().values() if n["class_type"] == "CLIPTextEncode"))
        return {want[0]: Image.new("RGB", (256, 256), "#507040")}

    monkeypatch.setattr(p2d, "_run", fake_run)
    monkeypatch.setattr(p2d, "_ensure_comfy", lambda *a, **k: None)
    proj = ProjectRegistry(tmp_path).create("demo", style={"prompt": "hand-painted look"})
    doc = MapDoc(size=(32, 32), theme="pine valley with plank bridges",
                 materials=[Material(id="g", preset="grass", prompt="short grass."), Material(id="m", name="Mud", preset="mud")])
    run_pipeline(proj, "map.build", {"doc": doc.model_dump(mode="json")}, asset="m")
    av = run_pipeline(proj, "map.textures", {"input_asset": "m", "size": 256})
    assert "short grass, continuous" in sent[0] and "Mud ground surface" in sent[1] and len(sent) == 2
    for text in sent:
        low = text.lower()
        assert "hand-painted look" in low and "straight from above" in low
        assert "pine" not in low and "bridge" not in low and "tile" not in low
    assert (proj.store.version_dir("m", av.version) / "textures" / "g.png").exists()
