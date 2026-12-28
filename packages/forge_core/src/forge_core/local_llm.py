"""Local LLM (Ollama) to write/expand prompts — works offline and in 18+ projects.

Model choice, in this order: FORGE_LOCAL_LLM; the one chosen in the Options screen (settings.json, local_llm section);
otherwise, among the installed ones, an "abliterated"/uncensored one in 18+ projects and, in the others, the first in the catalog
(Qwen3.8 first); finally, the first installed. FORGE_OLLAMA_URL changes the address (default http://127.0.0.1:11434).
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Iterator

import httpx

from .i18n import tr
from . import user_settings
from .content import ADULT_SYSTEM_RULE, check_texts

URL = os.environ.get("FORGE_OLLAMA_URL", "http://127.0.0.1:11434")
PREFERRED_NSFW = ("abliterated", "uncensored")

# Models suggested in the Options/Setup screen (tags from Ollama's official library or from known authors).
CATALOG: list[dict[str, Any]] = [
    {"id": "qwen3.8:27b", "title": "Qwen3.8 27B", "size_gb": 18, "recommended": True,
     "capabilities": ["vision", "tools", "thinking"], "released": "2026-08",
     "description": "The latest Qwen that runs locally (Alibaba, Aug/2026, Apache-2.0): dense, 256K context, "
                    "understands image and video. With 16 GB of VRAM part stays in RAM (slower, but it fits)."},
    {"id": "gemma4:12b", "title": "Gemma 4 12B", "size_gb": 7.7, "capabilities": ["vision", "tools", "thinking"], "released": "2026",
     "description": "Google, Apache-2.0: understands images and fits entirely on 16 GB GPUs. The faster choice when "
                    "Qwen3.8 27B does not fit."},
    {"id": "qwen3:8b", "title": "Qwen3 8B", "size_gb": 5.2, "capabilities": ["tools", "thinking"], "released": "2025-04",
     "description": "Light and fast: fits entirely on 8 GB GPUs. Good for rewriting short prompts."},
    {"id": "huihui_ai/qwen3-abliterated:8b", "title": "Qwen3 8B abliterated", "size_gb": 5.0, "nsfw": True,
     "capabilities": ["tools", "thinking"], "released": "2025-05",
     "description": "No refusals (abliterated): used in 18+ projects, where the regular model refuses to describe."},
]
_ORDER = [m["id"] for m in CATALOG]


class LocalLLMError(RuntimeError):
    pass


def _get(path: str, timeout: float = 3) -> dict[str, Any]:
    try:
        r = httpx.get(f"{URL}{path}", timeout=timeout)
        r.raise_for_status()
        return r.json()
    except httpx.HTTPError as e:
        raise LocalLLMError(tr("Ollama unavailable at {URL} ({name}). Open Ollama.", URL=URL, name=e.__class__.__name__)) from None


def installed() -> list[dict[str, Any]]:
    """Models downloaded in Ollama: name, size in bytes, family, quantization."""
    return [{"name": m["name"], "size": m.get("size", 0), "modified": m.get("modified_at"),
             "family": (m.get("details") or {}).get("family"), "params": (m.get("details") or {}).get("parameter_size"),
             "quant": (m.get("details") or {}).get("quantization_level")} for m in _get("/api/tags").get("models", [])]


def models() -> list[str]:
    return [m["name"] for m in installed()]


def _same(a: str, b: str) -> bool:
    return a == b or a == f"{b}:latest" or b == f"{a}:latest"


def chosen() -> str | None:
    """The pinned model (environment variable or Options screen), if any."""
    return os.environ.get("FORGE_LOCAL_LLM") or user_settings.get("local_llm", "model")


def pick_model(nsfw: bool = False) -> str:
    ms = models()
    want = chosen()
    if want:
        hit = next((m for m in ms if _same(m, want)), None)
        if hit is None:
            raise LocalLLMError(tr("the chosen model ({want}) is not downloaded in Ollama (available: {ms}). "
                                   "Download it in Options > Models or choose another.", want=want, ms=ms))
        return hit
    if not ms:
        raise LocalLLMError(tr("no model in Ollama: download one in Options > Models (suggestion: qwen3.8:27b)"))
    if nsfw:
        hit = next((m for m in ms if any(k in m for k in PREFERRED_NSFW)), None)
        if hit:
            return hit
    for cid in _ORDER:
        hit = next((m for m in ms if _same(m, cid) and not (not nsfw and any(k in m for k in PREFERRED_NSFW))), None)
        if hit:
            return hit
    return next((m for m in ms if not any(k in m for k in PREFERRED_NSFW)), ms[0])


def status() -> dict[str, Any]:
    try:
        return {"available": True, "model": pick_model(), "url": URL}
    except LocalLLMError as e:
        return {"available": False, "detail": str(e), "url": URL}


def details() -> dict[str, Any]:
    """Everything for the Options screen: Ollama version, downloaded, loaded in memory, catalog and current choice."""
    out: dict[str, Any] = {"url": URL, "env_model": os.environ.get("FORGE_LOCAL_LLM"),
                           "chosen": user_settings.get("local_llm", "model"), "catalog": CATALOG}
    try:
        out["version"] = _get("/api/version").get("version")
        out["installed"] = installed()
        out["running"] = [{"name": m["name"], "size": m.get("size", 0), "vram": m.get("size_vram", 0),
                           "expires": m.get("expires_at")} for m in _get("/api/ps").get("models", [])]
        out["online"] = True
        try:
            out["active"] = pick_model()
        except LocalLLMError as e:
            out["active"], out["detail"] = None, str(e)
    except LocalLLMError as e:
        out.update(online=False, detail=str(e), installed=[], running=[])
    return out


def pull(model: str) -> Iterator[dict[str, Any]]:
    """Downloads a model through Ollama, yielding progress ({status, total, completed}) line by line."""
    try:
        with httpx.stream("POST", f"{URL}/api/pull", json={"model": model, "stream": True}, timeout=None) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if line.strip():
                    msg = json.loads(line)
                    if msg.get("error"):
                        raise LocalLLMError(msg["error"])
                    yield msg
    except httpx.HTTPError as e:
        raise LocalLLMError(tr("failed to download {model}: {e}", model=model, e=e)) from None


def delete(model: str) -> None:
    try:
        r = httpx.request("DELETE", f"{URL}/api/delete", json={"model": model}, timeout=30)
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise LocalLLMError(tr("failed to delete {model}: {e}", model=model, e=e)) from None


def unload(model: str) -> None:
    """Unloads the model from memory (frees VRAM for ComfyUI)."""
    try:
        httpx.post(f"{URL}/api/generate", json={"model": model, "keep_alive": 0}, timeout=30).raise_for_status()
    except httpx.HTTPError as e:
        raise LocalLLMError(tr("failed to unload {model}: {e}", model=model, e=e)) from None


TARGETS = {
    "image": "a text-to-image prompt for a game asset (subject, pose, outfit, materials, lighting, framing); one paragraph, comma-separated details",
    "video": "a text-to-video prompt: subject, action and motion over time, camera movement, mood; one paragraph",
    "sfx": "a sound-effect prompt: the sound source, material, action, acoustic space, length; one sentence",
    "music": "music style tags: genre, instruments, mood, tempo; comma-separated",
    "edit": "a short, precise image-editing instruction (what to change, keep the rest)",
    "tags": "a concise English comma-separated visual description of the single object: what it is, shape, "
            "orientation, materials and colors (no style, quality or art-medium words, max 25 words)",
}


def assist(prompt: str, *, target: str = "image", nsfw: bool = False, style: str = "", language: str = "en") -> str:
    """Rewrites/expands `prompt` for the generator. In 18+ projects it allows adult content between adults."""
    if target not in TARGETS:
        target = "image"
    rules = [f"You write prompts for a game-asset generator. Rewrite the user's idea as {TARGETS[target]}.",
             f"Write in {'English' if language == 'en' else language}. Output ONLY the prompt text, no preamble, no quotes."]
    if style:
        rules.append(f"The project's global style is applied automatically; do not repeat it: {style[:300]}")
    if nsfw:
        rules.append("Adult content between consenting adults is allowed in this project; be explicit only if the user asks.")
        rules.append(ADULT_SYSTEM_RULE)
    else:
        rules.append("Keep it suitable for a general audience (no sexual content).")
    check_texts([prompt], nsfw)
    model = pick_model(nsfw)
    try:
        # think=False: Qwen3/3.8 answer directly (without the reasoning phase), as the non-thinking mode asks
        r = httpx.post(f"{URL}/api/chat", timeout=300, json={
            "model": model, "stream": False, "think": False,
            "options": {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "num_predict": 400},
            "messages": [{"role": "system", "content": "\n".join(rules)}, {"role": "user", "content": prompt}],
        })
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise LocalLLMError(tr("Ollama failure: {e}", e=e)) from None
    text = r.json().get("message", {}).get("content", "")
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip().strip('"').strip()
    check_texts([text], nsfw)  # the output also goes through the policy (minors: always refused)
    return text
