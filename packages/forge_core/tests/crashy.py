"""Test modality loaded in the subprocess via FORGE_MODALITIES=crashy:modality."""
import faulthandler
import time

from PIL import Image

from forge_core.pipeline import Modality, OutputFile, Pipeline, PipelineParams


class OkParams(PipelineParams):
    prompt: str = "ok"


class Ok(Pipeline):
    id = "crashy.ok"
    resources = {"cpu"}
    Params = OkParams

    def run(self, ctx, params):
        ctx.log("hello from the worker")
        ctx.progress(0.5, "halfway")
        out = ctx.version_dir / "image.png"
        Image.new("RGB", (4, 4), "red").save(out)
        return [OutputFile(out)]


class Segfault(Pipeline):
    id = "crashy.segfault"
    resources = {"cpu"}

    def run(self, ctx, params):
        (ctx.version_dir / "partial.bin").write_bytes(b"x")
        faulthandler._read_null()  # native access violation (no ctypes SEH)
        return []


class Hang(Pipeline):
    id = "crashy.hang"
    resources = {"cpu"}

    def run(self, ctx, params):
        time.sleep(600)  # ignores cancellation: the parent has to kill the process
        return []


class ComfyHang(Pipeline):
    id = "crashy.comfy_hang"

    def run(self, ctx, params):
        ctx.comfy.queue({"1": {"class_type": "Trellis2ShapeGenerator", "inputs": {}}})
        ctx.log("queued")
        time.sleep(600)  # stuck outside ComfyClient.wait: only the parent can remove the prompt
        return []


class ComfyWait(Pipeline):
    id = "crashy.comfy_wait"

    def run(self, ctx, params):
        ctx.comfy.run_workflow({"1": {"class_type": "Trellis2ShapeGenerator", "inputs": {}}})
        return []


modality = Modality(name="crashy", pipelines=[Ok(), Segfault(), Hang(), ComfyHang(), ComfyWait()])
