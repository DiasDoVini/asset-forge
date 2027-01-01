"""Changing one color, comparison sheets and what should not appear: nothing here needs the GPU."""
import numpy as np
import pytest
from forge_core import Project, run_pipeline
from forge_core.pipeline import Registry, set_registry
from PIL import Image

import forge_2d
from forge_2d import prompts
from forge_2d.pipelines import EditParams
from forge_2d.recolor import ColorRange, recolor
from forge_2d.sheets import sheet


@pytest.fixture
def project(tmp_path):
    reg = Registry()
    reg.add(forge_2d.modality)
    set_registry(reg)
    p = Project.create(tmp_path / "proj", name="Test")
    img = np.zeros((64, 96, 4), np.uint8)
    img[..., 3] = 255
    img[:, :32, :3] = (230, 120, 20)          # orange, lighter on top
    img[32:, :32, :3] = (115, 60, 10)
    img[:, 32:64, :3] = (128, 128, 128)
    img[:, 64:, :3] = (20, 60, 220)
    Image.fromarray(img).save(tmp_path / "flag.png")
    p.store.import_file(tmp_path / "flag.png", slug="flag", modality="2d", kind="image")
    yield p
    set_registry(None)


def pixels(p, av):
    return np.asarray(Image.open(p.store.files_of(av, "primary")[0]).convert("RGB")).astype(int)


def test_recolor_changes_one_hue_and_keeps_the_light(project):
    av = run_pipeline(project, "2d.recolor", {"input_asset": "flag", "range": {"hue": 28, "to": "#20c040"}})
    a = pixels(project, av)
    light, dark = a[8, 10], a[50, 10]
    assert light[1] > 1.5 * light[0] and dark[1] > 1.5 * dark[0]
    assert light.sum() > 1.5 * dark.sum()
    assert tuple(a[8, 48]) == (128, 128, 128) and tuple(a[8, 80]) == (20, 60, 220)
    assert av.slug == "flag" and av.version == 2


def test_recolor_to_gray_and_preview(project):
    img = np.full((4, 4, 3), (230, 120, 20), np.uint8)
    out, mask = recolor(img, ColorRange(color="#e67814"))
    assert mask.min() > 0.9 and np.ptp(out[0, 0].astype(int)) <= 1
    av = run_pipeline(project, "2d.recolor", {"input_asset": "flag", "range": {"hue": 28}, "preview_only": True})
    assert project.store.get("flag").version == 1 or av.slug != "flag"


def test_sheet_numbers_and_sizes():
    tiles = [(f"v{i}", Image.new("RGB", (50, 100), "red")) for i in range(5)]
    img = sheet(tiles, cell=128, number=True)
    assert img.width > 3 * 128 and img.height > 2 * 128


def test_contact_sheet_of_all_versions(project):
    run_pipeline(project, "2d.recolor", {"input_asset": "flag", "range": {"hue": 28, "to": "#20c040"}})
    av = run_pipeline(project, "2d.contact_sheet", {"versions_of": "flag", "cell": 128})
    w, h = Image.open(project.store.files_of(av, "primary")[0]).size
    assert w > 256 and h > 128


def test_negatives_become_words_for_models_without_them():
    assert prompts.without("(blurry:1.2), text", "no text; watermark") == "no blurry, no text, no watermark"
    assert prompts.without("", None) == ""


def test_edit_takes_prompt_or_instruction_and_a_region():
    assert EditParams(prompt="make it red").instruction == "make it red"
    with pytest.raises(ValueError, match="region"):
        EditParams(instruction="x", region=(0.5, 0, 0.2, 1))
