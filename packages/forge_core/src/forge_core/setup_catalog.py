"""Catalog of what Asset Forge needs to work, for the Setup screen: tools (Ollama, ffmpeg, git,
uv), accounts (Hugging Face, Claude), ComfyUI instances, per-feature model packs and Ollama LLMs.

Each item can report its own state (`status`) and, when possible, install itself (`install`, a `setup_tasks` task).
The model URLs were checked against the files in use (same size in bytes); the state compares the size of the
local file with the expected one, so an interrupted download without `.part` shows up as incomplete.
"""
from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .i18n import tr
from . import comfy_supervisor as cs
from .map_shape import map_outline_items
from .setup_tasks import TaskManager, hf_token

ROOT = cs.ROOT
HF = "https://huggingface.co"


# ---------------------------------------------------------------- models folder

def models_dir() -> Path:
    """Shared ComfyUI models folder: FORGE_MODELS_DIR, the one used by the 3D instance
    (extra_model_paths.yaml from comfy/install.ps1), the Comfy Desktop one, or the Comfy Desktop default."""
    for env in ("FORGE_MODELS_DIR", "FORGE_COMFY_MODELS_DIR"):
        if os.environ.get(env):
            return Path(os.environ[env])
    for yaml in (ROOT / "comfy/instance/ComfyUI/extra_model_paths.yaml",
                 Path(os.environ.get("APPDATA", "")) / "Comfy Desktop" / "shared_model_paths.yaml"):
        try:
            m = re.search(r"base_path:\s*['\"]?([^'\"\r\n]+)", yaml.read_text(encoding="utf-8-sig"))
        except OSError:
            continue
        if m and Path(m.group(1).strip()).is_dir():
            return Path(m.group(1).strip())
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Comfy-Desktop" / "ComfyUI-Shared" / "models"


@dataclass
class ModelFile:
    folder: str
    name: str
    url: str
    size: int

    def path(self, root: Path) -> Path:
        return root / self.folder / self.name

    def state(self, root: Path) -> str:
        p = self.path(root)
        if p.exists():
            return "ok" if not self.size or p.stat().st_size == self.size else "mismatch"
        return "partial" if Path(str(p) + ".part").exists() else "missing"


def _f(folder: str, name: str, url: str, size: int) -> ModelFile:
    return ModelFile(folder, name, url, size)


_CO = f"{HF}/Comfy-Org"
ZIMAGE = [
    _f("diffusion_models", "z_image_turbo_bf16.safetensors", f"{_CO}/z_image_turbo/resolve/main/split_files/diffusion_models/z_image_turbo_bf16.safetensors", 12309866400),
    _f("text_encoders", "qwen_3_4b.safetensors", f"{_CO}/z_image_turbo/resolve/main/split_files/text_encoders/qwen_3_4b.safetensors", 8044982048),
    _f("vae", "ae.safetensors", f"{_CO}/z_image_turbo/resolve/main/split_files/vae/ae.safetensors", 335304388),
]
QWEN_EDIT = [
    _f("diffusion_models", "qwen_image_edit_2511_fp8mixed.safetensors", f"{_CO}/Qwen-Image-Edit_ComfyUI/resolve/main/split_files/diffusion_models/qwen_image_edit_2511_fp8mixed.safetensors", 20533762817),
    _f("text_encoders", "qwen_2.5_vl_7b_fp8_scaled.safetensors", f"{_CO}/Qwen-Image_ComfyUI/resolve/main/split_files/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors", 9384670680),
    _f("vae", "qwen_image_vae.safetensors", f"{_CO}/Qwen-Image_ComfyUI/resolve/main/split_files/vae/qwen_image_vae.safetensors", 253806246),
    _f("loras", "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors", f"{HF}/lightx2v/Qwen-Image-Edit-2511-Lightning/resolve/main/Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors", 849608296),
]
_QI21 = f"{_CO}/Qwen-Image-2.1/resolve/main"
QI21_SHARED = [
    _f("text_encoders", "qwen3vl_8b_int8_convrot.safetensors", f"{_QI21}/text_encoders/qwen3vl_8b_int8_convrot.safetensors", 9350798360),
    _f("vae", "qwen_image_2.1_vae_bf16.safetensors", f"{_QI21}/vae/qwen_image_2.1_vae_bf16.safetensors", 675509688),
]
QI21_TURBO = [_f("diffusion_models", "qwen_image_2.1_turbo_int8_convrot.safetensors",
                 f"{_QI21}/diffusion_models/qwen_image_2.1_turbo_int8_convrot.safetensors", 7256787829), *QI21_SHARED]
QI21_FULL = [_f("diffusion_models", "qwen_image_2.1_int8_convrot.safetensors",
                f"{_QI21}/diffusion_models/qwen_image_2.1_int8_convrot.safetensors", 7256783064), *QI21_SHARED]
LUCIDA = [_f("background_removal", "lucida.safetensors", f"{_CO}/BiRefNet/resolve/main/background_removal/lucida.safetensors", 884878856)]
ENHANCE = [
    _f("upscale_models", "4x-UltraSharp.safetensors", f"{HF}/Kim2091/UltraSharp/resolve/main/4x-UltraSharp.safetensors", 66864028),
    _f("background_removal", "birefnet.safetensors", f"{_CO}/BiRefNet/resolve/main/background_removal/birefnet.safetensors", 444473596),
    _f("diffusion_models", "seedvr2_3b_fp8_e4m3fn.safetensors", f"{_CO}/SeedVR2/resolve/main/diffusion_models/seedvr2_3b_fp8_e4m3fn.safetensors", 3392794232),
    _f("vae", "seedvr2_ema_vae_fp16.safetensors", f"{_CO}/SeedVR2/resolve/main/vae/ema_vae_fp16.safetensors", 501324814),
]
UMT5 = _f("text_encoders", "umt5_xxl_fp8_e4m3fn_scaled.safetensors", f"{_CO}/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors", 6735906897)
_WAN22 = f"{_CO}/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files"
VIDEO_5B = [
    _f("diffusion_models", "wan2.2_ti2v_5B_fp16.safetensors", f"{_WAN22}/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors", 9999658848),
    _f("vae", "wan2.2_vae.safetensors", f"{_WAN22}/vae/wan2.2_vae.safetensors", 1409400960),
    UMT5,
]
VIDEO_14B = [
    _f("diffusion_models", "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors", f"{_WAN22}/diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors", 14294742832),
    _f("diffusion_models", "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors", f"{_WAN22}/diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors", 14294742832),
    _f("loras", "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors", f"{_WAN22}/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors", 1226977424),
    _f("loras", "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors", f"{_WAN22}/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors", 1226977424),
    UMT5,
    _f("vae", "wan_2.1_vae.safetensors", f"{_CO}/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/vae/wan_2.1_vae.safetensors", 253815318),
]
_SA3 = f"{_CO}/stable-audio-3/resolve/main"
_ACE = f"{_CO}/ace_step_1.5_ComfyUI_files/resolve/main/split_files"
AUDIO = [
    _f("checkpoints", "stable_audio_3_small_sfx.safetensors", f"{_SA3}/checkpoints/stable_audio_3_small_sfx.safetensors", 2270384940),
    _f("text_encoders", "t5gemma_b_b_ul2.safetensors", f"{_SA3}/text_encoders/t5gemma_b_b_ul2.safetensors", 1187264003),
    _f("diffusion_models", "acestep_v1.5_turbo.safetensors", f"{_ACE}/diffusion_models/acestep_v1.5_turbo.safetensors", 4787825604),
    _f("text_encoders", "qwen_0.6b_ace15.safetensors", f"{_ACE}/text_encoders/qwen_0.6b_ace15.safetensors", 1191588248),
    _f("text_encoders", "qwen_1.7b_ace15.safetensors", f"{_ACE}/text_encoders/qwen_1.7b_ace15.safetensors", 3708523360),
    _f("vae", "ace_1.5_vae.safetensors", f"{_ACE}/vae/ace_1.5_vae.safetensors", 337431732),
]
AUDIO_HQ = [_f("checkpoints", "stable_audio_3_medium.safetensors", f"{_SA3}/checkpoints/stable_audio_3_medium.safetensors", 9222116660)]
HUNYUAN = [_f("checkpoints", "hunyuan_3d_v2.1.safetensors", f"{_CO}/hunyuan3D_2.1_repackaged/resolve/main/hunyuan_3d_v2.1.safetensors", 7365943290)]
HUNYUAN_MV = [_f("checkpoints", "hunyuan3d-dit-v2-mv_fp16.safetensors", f"{_CO}/hunyuan3D_2.0_repackaged/resolve/main/split_files/hunyuan3d-dit-v2-mv_fp16.safetensors", 4928151562)]
SDXL = [_f("checkpoints", "sd_xl_base_1.0.safetensors", f"{HF}/stabilityai/stable-diffusion-xl-base-1.0/resolve/main/sd_xl_base_1.0.safetensors", 6938078334)]


# ---------------------------------------------------------------- items

@dataclass
class Item:
    id: str
    group: str
    title: str
    description: str
    needed_for: str = ""
    required: bool = False
    files: list[ModelFile] = field(default_factory=list)
    size: int = 0                                   # approximate bytes (when they are not catalog files)
    check: Callable[[], tuple[str, str]] | None = None   # -> (state, detail)
    install: Callable[[TaskManager, "Item"], Any] | None = None
    link: str | None = None
    manual: str | None = None                       # instruction when it cannot be installed from here
    depends: list[str] = field(default_factory=list)
    install_label: str = "Install"
    license: str = ""
    # "open": commercial use is fine; "restricted": allowed with conditions; "noncommercial": not in a game you sell
    license_use: str = ""
    license_note: str = ""

    def status(self, root: Path) -> dict[str, Any]:
        if self.files:
            states = [f.state(root) for f in self.files]
            have = sum(f.path(root).stat().st_size for f, s in zip(self.files, states) if s == "ok")
            if all(s == "ok" for s in states):
                st, detail = "ok", tr("{count} file(s)", count=len(states))
            elif any(s == "mismatch" for s in states):
                bad = [f.name for f, s in zip(self.files, states) if s == "mismatch"]
                st, detail = "partial", tr("incomplete (wrong size): {bad}", bad=', '.join(bad))
            elif any(s in ("ok", "partial") for s in states):
                st, detail = "partial", tr("{count} of {count2} files", count=states.count('ok'), count2=len(states))
            else:
                st, detail = "missing", ""
            return {"state": st, "detail": detail, "have": have,
                    "files": [{"name": f.name, "folder": f.folder, "size": f.size, "state": s, "url": f.url} for f, s in zip(self.files, states)]}
        if self.check:
            st, detail = self.check()
            return {"state": st, "detail": detail}
        return {"state": "manual", "detail": ""}

    def describe(self, root: Path) -> dict[str, Any]:
        size = sum({f.name: f.size for f in self.files}.values()) or self.size
        return {"id": self.id, "group": self.group, "title": self.title, "description": self.description,
                "needed_for": self.needed_for, "required": self.required, "size": size, "link": self.link,
                "manual": self.manual, "depends": self.depends, "can_install": self.install is not None or bool(self.files),
                "install_label": self.install_label, "license": self.license, "license_use": self.license_use,
                "license_note": self.license_note, **self.status(root)}


def _which(*names: str, extra: list[str] = ()) -> str | None:
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    for pat in extra:
        p = Path(os.path.expandvars(pat))
        if p.exists():
            return str(p)
    return None


def _winget(pkg: str) -> Callable[[TaskManager, Item], Any]:
    def go(tm: TaskManager, it: Item):
        if not shutil.which("winget"):
            raise RuntimeError(tr("winget not found (Windows 10/11 with Microsoft Store's App Installer)"))
        return tm.run_command(it.id, it.title, ["winget", "install", "--id", pkg, "-e", "--silent",
                                                 "--accept-package-agreements", "--accept-source-agreements"])
    return go


def _ps(script: str, *args: str) -> Callable[[TaskManager, Item], Any]:
    def go(tm: TaskManager, it: Item):
        return tm.run_command(it.id, it.title, ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                                 str(ROOT / script), *[a() if callable(a) else a for a in args]], cwd=ROOT)
    return go


def _ollama_check() -> tuple[str, str]:
    from . import local_llm

    exe = _which("ollama", extra=["%LOCALAPPDATA%/Programs/Ollama/ollama.exe"])
    if not exe:
        return "missing", ""
    try:
        v = local_llm._get("/api/version").get("version")
        return "ok", tr("version {v} at {URL}", v=v, URL=local_llm.URL)
    except local_llm.LocalLLMError:
        return "partial", tr("installed, but not running: open the Ollama app")


def _ffmpeg_check() -> tuple[str, str]:
    try:
        from forge_video.ff import FFmpegError, binary
    except ImportError:
        exe = _which("ffmpeg")
        return ("ok", exe) if exe else ("missing", "")
    try:
        return "ok", binary("ffmpeg")
    except FFmpegError:
        return "missing", ""


def _tool(name: str, *extra: str) -> Callable[[], tuple[str, str]]:
    def check() -> tuple[str, str]:
        exe = _which(name, extra=list(extra))
        return ("ok", exe) if exe else ("missing", "")
    return check


def _hf_check() -> tuple[str, str]:
    return ("ok", tr("token configured")) if hf_token() else ("missing", tr("no token (only restricted models need it)"))


def _claude_check() -> tuple[str, str]:
    from .critic import api_available

    ok, how = api_available()
    return ("ok", how) if ok else ("missing", tr("optional: without a credential, use manual mode (Claude Code via MCP)"))


def _instance_check(name: str) -> Callable[[], tuple[str, str]]:
    def check() -> tuple[str, str]:
        inst = cs.get(name)
        if not inst.installed:
            return "missing", ""
        if name == "3d" and not (ROOT / "comfy/instance/ComfyUI/custom_nodes/forge_nodes/__init__.py").exists():
            return "partial", (tr("the forge_nodes node (ForgeLoad3DFile) is gone from the instance: click "
                                  "Reinstall (texture_ai, refine and other 3D pipelines fail without it)"))
        return "ok", tr("running") if cs.port_open(inst.port, 0.3) else tr("installed (stopped: start it in Options > ComfyUI)")
    return check


DESKTOP_COMFY = Path(os.environ.get("LOCALAPPDATA", "")) / "Comfy-Desktop" / "ComfyUI-Installs" / "ComfyUI" / "ComfyUI"
_DESKTOP_YAML = DESKTOP_COMFY / "extra_model_paths.yaml"
_SHARED_FOLDERS = ["checkpoints", "clip_vision", "controlnet", "diffusion_models", "embeddings", "loras", "model_patches",
                   "text_encoders", "upscale_models", "background_removal", "audio_encoders", "frame_interpolation",
                   "vae", "clip", "unet", "latent_upscale_models"]


def desktop_linked() -> bool:
    """Does Comfy Desktop read the Asset Forge models folder? (extra_model_paths.yaml next to its main.py)"""
    try:
        return str(models_dir()) in _DESKTOP_YAML.read_text(encoding="utf-8")
    except OSError:
        return False


def link_desktop_models() -> Path:
    """Makes Comfy Desktop also see the Asset Forge models folder, without touching its own folder (which stays the
    default). ComfyUI reads this file in addition to what the Desktop passes on the command line; it takes effect when the server restarts."""
    if not (DESKTOP_COMFY / "main.py").exists():
        raise RuntimeError(tr("Comfy Desktop not found (open it once to finish the installation)"))
    lines = ["# Generated by Asset Forge: Comfy Desktop also sees the Asset Forge models folder",
             "asset_forge_models:", f"  base_path: '{models_dir()}'"] + [f"  {f}: {f}/" for f in _SHARED_FOLDERS]
    _DESKTOP_YAML.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return _DESKTOP_YAML


def _desktop_check() -> tuple[str, str]:
    st, detail = _instance_check("desktop")()
    if st != "ok":
        return st, detail
    if not desktop_linked():
        return "partial", (tr("does not see the Asset Forge models folder (") + str(models_dir()) + tr("): click Connect models folder and restart Comfy Desktop"))
    if cs.port_open(8188, 0.3):
        try:
            import httpx

            if not httpx.get("http://127.0.0.1:8188/models/diffusion_models", timeout=3).json():
                return "partial", tr("folder connected, but the server has not reloaded yet: restart Comfy Desktop")
        except (httpx.HTTPError, ValueError):
            pass
    return "ok", tr("running and seeing the models") if cs.port_open(8188, 0.3) else tr("installed (stopped)")


def _desktop_link(tm: TaskManager, it: "Item"):
    def fn(t) -> None:
        path = link_desktop_models()
        t.out(tr("wrote {path}", path=path))
        t.out(tr("restart Comfy Desktop (close and reopen the app) so it loads the folder"))
    return tm.run_python(it.id, it.title, fn)


_TRELLIS_MODELS = ROOT / "comfy/instance-trellis/ComfyUI/models"


def _trellis_weights_check() -> tuple[str, str]:
    need = {"TRELLIS.2-4B": _TRELLIS_MODELS / "microsoft/TRELLIS.2-4B",
            "DINOv3": _TRELLIS_MODELS / "facebook/dinov3-vitl16-pretrain-lvd1689m/model.safetensors"}
    miss = [k for k, p in need.items() if not p.exists()]
    return ("ok", "") if not miss else ("missing" if len(miss) == len(need) else "partial", tr("missing: ") + ", ".join(miss))


def _paint_check() -> tuple[str, str]:
    root = models_dir()
    files = [root / "diffusion_models/hunyuan3d-paintpbr-v2-1.safetensors", root / "vae/hunyuan3d_paintpbr_v2_1_vae.safetensors"]
    n = sum(p.exists() for p in files)
    return ("ok", "") if n == 2 else ("partial" if n else "missing", "")


def _venv_script(venv: str, script: str) -> Callable[[TaskManager, Item], Any]:
    def go(tm: TaskManager, it: Item):
        py = ROOT / venv / "Scripts" / "python.exe"
        if not py.exists():
            raise RuntimeError(tr("install the instance first ({venv})", venv=venv))
        return tm.run_command(it.id, it.title, [str(py), "-u", str(ROOT / script)], cwd=ROOT)
    return go


ITEMS: list[Item] = [
    # ---- tools
    Item("ollama", "tools", "Ollama", "Runs local LLMs: prompt assistant, translation in Souls and the visual check of 18+ projects.",
         "prompt assistant (✨), 18+ projects", required=True, size=1_200_000_000, check=_ollama_check, install=_winget("Ollama.Ollama"),
         link="https://ollama.com/download"),
    Item("ffmpeg", "tools", "FFmpeg", "Encodes and reads video (MP4/WebM, frames) and audio from videos.", "video, export animation as video",
         required=True, size=200_000_000, check=_ffmpeg_check, install=_winget("Gyan.FFmpeg"), link="https://ffmpeg.org/download.html"),
    Item("git", "tools", "Git", "Downloads ComfyUI and the nodes into the 3D instance installations.", "install the 3D instances",
         size=350_000_000, check=_tool("git", "%ProgramFiles%/Git/cmd/git.exe"), install=_winget("Git.Git")),
    Item("uv", "tools", "uv", "Python manager used by the 3D instances (isolated environments with the right PyTorch).",
         "install the 3D instances", size=40_000_000, check=_tool("uv", "%USERPROFILE%/.local/bin/uv.exe"), install=_winget("astral-sh.uv")),
    Item("huggingface", "tools", "Hugging Face account", "Access token for restricted models (TRELLIS's DINOv3) and more stable downloads.",
         "TRELLIS.2 weights", check=_hf_check, link="https://huggingface.co/settings/tokens",
         manual="Create a read token at huggingface.co/settings/tokens and paste it below; for DINOv3, accept the "
                "license at huggingface.co/facebook/dinov3-vitl16-pretrain-lvd1689m."),
    Item("claude", "tools", "Claude (Anthropic API)", "Advanced generation critic, AI-written shaders/particles and the 3D animation planner.",
         "advanced generation, AI VFX, 3d.animate", check=_claude_check, link="https://console.anthropic.com/",
         manual="Optional. Set ANTHROPIC_API_KEY before starting Asset Forge or run `ant auth login`. Without it, "
                "Claude Code plays these roles through MCP."),
    # ---- ComfyUI
    Item("comfy-desktop", "comfy", "Comfy Desktop (2D instance, :8188)", "Official ComfyUI: images, editing, video, upscale and audio.",
         "2D, video, audio", required=True, size=5_000_000_000, check=_desktop_check, link="https://www.comfy.org/download",
         install=_desktop_link, install_label="Connect models folder",
         manual="Download and install it from the website and open it once to finish. Then click Connect models "
                "folder: when restarted, the Desktop will also see the Asset Forge models (without duplicating "
                "anything). Meanwhile, pipelines use another running instance that has the models."),
    Item("comfy-3d", "comfy", "Hunyuan3D instance (:8189)", "Dedicated ComfyUI with the Hunyuan3D 2.1 nodes (shape + PBR "
                                                             "texture), using the same models folder.", "3D: image→mesh, AI texturing", size=9_000_000_000, check=_instance_check("3d"),
         install=_ps("comfy/install.ps1", "-SharedModels", lambda: str(models_dir())), depends=["git", "uv"]),
    Item("comfy-trellis", "comfy", "TRELLIS.2 instance (:8190)", "Separate ComfyUI with PyTorch 2.10 and TRELLIS.2 (sharp edges, small parts).",
         "3D with TRELLIS.2", size=10_000_000_000, check=_instance_check("trellis"), install=_ps("comfy/install_trellis.ps1", "-SharedModels", lambda: str(models_dir())),
         depends=["git", "uv"]),
    Item("trellis-weights", "comfy", "TRELLIS.2 + DINOv3 weights", "TRELLIS.2-4B (~16 GB) and DINOv3 (restricted: accept the "
                                                                    "license and set the Hugging Face token first).", "3D with TRELLIS.2", size=17_500_000_000, check=_trellis_weights_check,
         license="MIT, DINOv3", license_use="open", license_note="TRELLIS.2 is MIT; DINOv3 has its own license, accepted on Hugging Face.",
         install=_venv_script("comfy/instance-trellis/ComfyUI/.venv", "comfy/download_trellis_models.py"), depends=["comfy-trellis", "huggingface"],
         install_label="Download"),
    Item("hunyuan-paint", "comfy", "Hunyuan3D 2.1 PBR texture", "Downloads Tencent's official weights and converts them for ComfyUI (~4 GB).",
         "3d.texture_ai", size=4_300_000_000, check=_paint_check, license="Tencent Hunyuan Community", license_use="restricted",
         license_note="Commercial use is allowed, but the license does not apply in the European Union, the United Kingdom and South Korea.",
         install=_venv_script("comfy/instance/ComfyUI/.venv", "comfy/convert_hunyuan_paint.py"), depends=["comfy-3d"], install_label="Download and convert"),
    # ---- models (shared folder)
    Item("models-image", "models", "2D images — Z-Image Turbo", "Generates sprites, icons and textures from text.",
         "2d.text2d, pixel art, Souls, VFX textures, text→3D", required=True, license="Apache-2.0", license_use="open", files=ZIMAGE),
    Item("models-qwen-image", "models", "2D images — Qwen-Image 2.1 Turbo (new)",
         "Alibaba's latest image model (Sep/Oct 2026): great with text written in the image, composition and "
         "portraits; 8 steps, int8 (~7 GB) + Qwen3-VL 8B encoder. Runs on ComfyUI 0.38+ (the TRELLIS instance "
         "qualifies).",
         "2d.text2d / text2pixel with engine=qwen-image-2.1", license="Qwen Research", license_use="noncommercial", 
         license_note="The license only allows research and evaluation. For assets of a game you sell, use Z-Image Turbo or get a separate license from the author.",
         files=QI21_TURBO),
    Item("models-qwen-image-full", "models", "2D images — Qwen-Image 2.1 full", "The base version (25 steps): slower, a bit more faithful; "
                                                                                     "shares the encoder and the VAE with the Turbo.", "engine=qwen-image-2.1-full", license="Qwen Research", license_use="noncommercial", 
         license_note="The license only allows research and evaluation. For assets of a game you sell, use Z-Image Turbo or get a separate license from the author.",
         files=QI21_FULL,
         depends=["models-qwen-image"]),
    Item("models-edit", "models", "Editing — Qwen-Image-Edit 2511", "Edits by instruction, generates animation frames and views; Lightning LoRA (4 steps).",
         "2d.edit, image2d, frame-by-frame animation, 3d.ai_edit", required=True, license="Apache-2.0", license_use="open", files=QWEN_EDIT),
    Item("models-enhance", "models", "Upscale and background removal", "4x-UltraSharp, SeedVR2 3B (faithful upscale) and BiRefNet (background cutout).",
         "2d.enhance, 2d.remove_bg, remove_bg in all pipelines", required=True, license="Apache-2.0, MIT, CC BY-NC-SA 4.0", license_use="restricted", 
         license_note="SeedVR2 (Apache-2.0) and BiRefNet (MIT) are free for commercial use; 4x-UltraSharp (CC BY-NC-SA 4.0) is not. The automatic upscale uses SeedVR2.",
         files=ENHANCE),
    Item("models-lucida", "models", "Background removal for illustrations — Lucida",
         "Second cutout model (Jul 2026): better with drawings, effects, glass and smoke. BiRefNet is still better with "
         "hair and thin parts.", "2d.remove_bg with model=lucida", files=LUCIDA, license="MIT", license_use="open"),
    Item("models-video", "models", "Video — Wan 2.2 TI2V 5B", "Text/image → 720p video, lightweight.", "video.generate/animate/extend", license="Apache-2.0", license_use="open", files=VIDEO_5B),
    Item("models-video-14b", "models", "Animation — Wan 2.2 I2V 14B", "Image → video with end frame; heavier and more precise (4-step LoRA).",
         "2d.animate, video with end frame, regen_segment", license="Apache-2.0", license_use="open", files=VIDEO_14B),
    Item("models-audio", "models", "Audio — Stable Audio 3 + ACE-Step 1.5", "Sound effects and music (with or without lyrics).",
         "audio.sfx, audio.music, audio.variation", license="Stability AI Community, MIT", license_use="restricted", 
         license_note="Stable Audio 3 is free for commercial use below a yearly revenue limit set by Stability AI; ACE-Step (music) is MIT.",
         files=AUDIO),
    Item("models-audio-hq", "models", "HQ audio — Stable Audio 3 medium", "Effects and ambiences in higher quality.", "audio.sfx (high quality)",
         license="Stability AI Community", license_use="restricted",
         license_note="Stable Audio 3 is free for commercial use below a yearly revenue limit set by Stability AI.", files=AUDIO_HQ, depends=["models-audio"]),
    Item("models-3d", "models", "3D — Hunyuan3D 2.1", "Image → 3D mesh.", "3d.image_to_3d, text_to_3d, ai_edit", license="Tencent Hunyuan Community", license_use="restricted", 
         license_note="Commercial use is allowed, but the license does not apply in the European Union, the United Kingdom and South Korea.",
         files=HUNYUAN, depends=["comfy-3d"]),
    Item("models-3d-mv", "models", "Multi-view 3D — Hunyuan3D 2.0 MV", "Front/side/back → mesh.", "3D from multiple views",
         license="Tencent Hunyuan Community", license_use="restricted",
         license_note="Commercial use is allowed, but the license does not apply in the European Union, the United Kingdom and South Korea.",
         files=HUNYUAN_MV, depends=["comfy-3d"]),
    Item("models-sdxl", "models", "SDXL base 1.0", "Base checkpoint for Creator Soul LoRAs (LoRA mode) and 2d.checkpoint.",
         "Souls with LoRA, 2d.checkpoint", license="OpenRAIL++-M", license_use="open", 
         license_note="Commercial use is allowed, with rules about harmful content.",
         files=SDXL),
]


def _llm_items() -> list[Item]:
    from . import local_llm

    def check_for(mid: str) -> Callable[[], tuple[str, str]]:
        def check() -> tuple[str, str]:
            try:
                ms = local_llm.models()
            except local_llm.LocalLLMError:
                return "missing", tr("Ollama is stopped")
            return ("ok", "") if any(local_llm._same(m, mid) for m in ms) else ("missing", "")
        return check

    def pull(mid: str) -> Callable[[TaskManager, Item], Any]:
        return lambda tm, it: tm.ollama_pull(it.id, it.title, mid)

    return [Item(f"ollama:{c['id']}", "llm", c["title"], c["description"], "prompt assistant" + (" (+18)" if c.get("nsfw") else ""),
                 required=bool(c.get("recommended")), size=int(c["size_gb"] * 1e9), check=check_for(c["id"]), install=pull(c["id"]),
                 depends=["ollama"], install_label=tr("Download")) for c in local_llm.CATALOG]


def _kit_items() -> list[Item]:
    """Free model packs for maps (forge_map.kit), each installed as a library project."""
    try:
        from forge_map.kit import KITS, install_zip, installed
    except ImportError:
        return []
    from .config import get_settings

    def check_for(kit) -> Callable[[], tuple[str, str]]:
        return lambda: ("ok", kit.license) if installed(kit, get_settings().projects_dir) else ("missing", kit.license)

    def install_for(kit) -> Callable[[TaskManager, Item], Any]:
        def fn(t) -> None:
            import tempfile

            import httpx

            from .setup_tasks import _download

            with tempfile.TemporaryDirectory(prefix="forge-pack-") as tmp:
                archive = Path(tmp) / f"{kit.id}.zip"
                t.total = kit.size
                t.out(tr("downloading {name} → {parent}", name=kit.source, parent=kit.project))
                with httpx.Client(timeout=60, follow_redirects=True) as c:
                    _download(c, kit.url, archive, t, 0)
                t.done = t.total = archive.stat().st_size
                n = install_zip(kit, archive, get_settings().projects_dir, on=lambda _, name: t.out(name),
                                cancelled=t.cancel.is_set)
            t.out(tr("{n} models installed in the project {project}", n=n, project=kit.project))
        return lambda tm, it: tm.run_python(it.id, it.title, fn)

    return [Item(f"kit:{k.id}", "maps", k.title, k.description, "map editor, starting models", size=k.size,
                 check=check_for(k), install=install_for(k), link=k.source, install_label="Download")
            for k in KITS.values() if k.is_pack]


def _sculta_items() -> list[Item]:
    """The modeling engine of 3d.script (forge_3d.sculta)."""
    try:
        from forge_3d import sculta
    except ImportError:
        return []

    def check() -> tuple[str, str]:
        p = sculta.find()
        return ("ok", str(p)) if p else ("missing", "")

    rel = sculta.release()
    return [Item("sculta", "tools", "Sculta (modeling by script)", "Small 3D modeling engine for AI: builds exact objects from a "
                 "short script, without Blender or a graphics card.", "3D model from a script", size=rel.size if rel else 0,
                 check=check, install=(lambda tm, it: tm.run_python(it.id, it.title, sculta.install)) if rel else None,
                 link=sculta.HOME, license=sculta.LICENSE, license_use="open")]


def items() -> list[Item]:
    return ITEMS + _sculta_items() + _llm_items() + _kit_items() + map_outline_items(Item)


def get(item_id: str) -> Item:
    it = next((i for i in items() if i.id == item_id), None)
    if it is None:
        raise KeyError(tr("unknown item: {item_id}", item_id=item_id))
    return it


GROUPS = [
    {"id": "tools", "title": "Tools and accounts", "description": "Programs that Asset Forge calls and optional credentials."},
    {"id": "comfy", "title": "ComfyUI", "description": "The generation servers (each with its own dependencies)."},
    {"id": "models", "title": "Models by feature", "description": "Weights downloaded to the shared ComfyUI models folder."},
    {"id": "maps", "title": "Map models", "description": "Free 3D model packs (CC0: any use, also commercial, no credit "
                                                         "required) to start maps with. The starter kit needs no download."},
    {"id": "llm", "title": "Local LLMs (Ollama)", "description": "Language models that run outside ComfyUI."},
]


def overview() -> dict[str, Any]:
    root = models_dir()
    its = [i.describe(root) for i in items()]
    try:
        free = shutil.disk_usage(root if root.exists() else root.anchor).free
    except OSError:
        free = None
    return {"models_dir": str(root), "models_dir_exists": root.exists(), "disk_free": free, "groups": GROUPS, "items": its,
            "winget": bool(shutil.which("winget"))}


def install(tm: TaskManager, item_id: str):
    it = get(item_id)
    if it.files:
        root = models_dir()
        todo = []
        for f in it.files:
            st, p = f.state(root), f.path(root)
            if st == "ok":
                continue
            if st == "mismatch":   # interrupted download without .part: resumes where it stopped (or restarts if larger)
                part = Path(str(p) + ".part")
                if p.stat().st_size < f.size and not part.exists():
                    p.replace(part)
                else:
                    p.unlink()
            todo.append((f.url, p))
        return tm.download_files(it.id, it.title, todo)
    if it.install is None:
        raise ValueError(tr("{title} cannot be installed from here: {manual}", title=it.title, manual=it.manual or it.link or ''))
    return it.install(tm, it)


def save_hf_token(token: str) -> dict[str, Any]:
    """Checks the token on Hugging Face and writes it where the `huggingface_hub` library looks (HF_HOME/token)."""
    import httpx

    token = token.strip()
    r = httpx.get(f"{HF}/api/whoami-v2", headers={"Authorization": f"Bearer {token}"}, timeout=15)
    if r.status_code != 200:
        raise ValueError(tr("token rejected by Hugging Face"))
    p = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "token"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(token, encoding="utf-8")
    return {"user": r.json().get("name"), "path": str(p)}

