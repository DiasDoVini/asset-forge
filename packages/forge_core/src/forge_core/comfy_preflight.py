"""Checks a workflow against what its ComfyUI has (nodes and model files) and explains what is missing.

`missing_in()` compares the graph with the instance's `/object_info` before submitting; `explain_rejection()` turns the
validation errors ComfyUI answers with into the same kind of message.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .i18n import tr

TTL = 60.0
MODEL_FILES = (".safetensors", ".sft", ".ckpt", ".pt", ".pth", ".gguf", ".bin", ".onnx")
_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_lock = threading.Lock()


@dataclass
class Missing:
    nodes: set[str] = field(default_factory=set)
    files: set[str] = field(default_factory=set)
    values: set[str] = field(default_factory=set)    # options that are not files, e.g. a sampler name
    other: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.nodes or self.files or self.values or self.other)

    def add_value(self, node: str, name: str, value: Any) -> None:
        if isinstance(value, str) and value.lower().endswith(MODEL_FILES):
            self.files.add(value)
        else:
            self.values.add(f"{node}.{name} = {value}")

    def message(self, url: str) -> str:
        parts = [tr("The ComfyUI at {url} cannot run this workflow.", url=url)]
        if self.nodes:
            parts.append(tr("Missing nodes: {items}.", items=", ".join(sorted(self.nodes))))
        if self.files:
            parts.append(tr("Missing model files: {items}.", items=", ".join(sorted(self.files))))
        if self.values:
            parts.append(tr("Unavailable options: {items}.", items=", ".join(sorted(self.values))))
        parts += self.other
        if self.nodes or self.files:
            parts.append(tr("Install what is missing in Setup, or update this ComfyUI."))
        return " ".join(parts)


def _choices(spec: Any) -> list[Any] | None:
    """Values an input accepts; None if it is not a fixed list. File inputs with an upload button are left out: their
    list is from before the upload."""
    if not isinstance(spec, (list, tuple)) or not spec:
        return None
    opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    if opts.get("remote") or any(v and k.endswith("_upload") for k, v in opts.items()):
        return None
    values = spec[0] if isinstance(spec[0], list) else opts.get("options") if spec[0] == "COMBO" else None
    return values if isinstance(values, list) else None


def compare(graph: dict[str, Any], info: dict[str, Any], uploaded: set[str] = frozenset()) -> Missing:
    out = Missing()
    for node in graph.values():
        cls = node.get("class_type") if isinstance(node, dict) else None
        if not cls:
            continue
        if cls not in info:
            out.nodes.add(cls)
            continue
        groups = (info[cls] or {}).get("input") or {}
        for group in ("required", "optional"):
            for name, spec in (groups.get(group) or {}).items():
                value = (node.get("inputs") or {}).get(name)
                if value is None or isinstance(value, (list, dict)) or value in uploaded:   # absent, link, multiple choice
                    continue
                choices = _choices(spec)
                if choices is not None and value not in choices and str(value) not in map(str, choices):
                    out.add_value(cls, name, value)
    return out


def missing_in(url: str, graph: dict[str, Any], fetch: Callable[[], dict[str, Any]], uploaded: set[str] = frozenset()) -> Missing:
    """`fetch` returns the whole object_info. If it cannot be read, nothing is missing: ComfyUI validates again anyway."""
    def load() -> dict[str, Any] | None:
        try:
            info = fetch()
        except Exception:  # noqa: BLE001 - busy, old or unusual server
            return None
        if not isinstance(info, dict) or not info:
            return None
        with _lock:
            _cache[url] = (time.monotonic(), info)
        return info

    with _lock:
        at, info = _cache.get(url, (0.0, None))
    cached = info is not None and time.monotonic() - at < TTL
    if not cached:
        info = load()
    if info is None:
        return Missing()
    out = compare(graph, info, uploaded)
    if out and cached:    # it may have been installed since
        info = load()
        return compare(graph, info, uploaded) if info else Missing()
    return out


def explain_rejection(url: str, detail: Any) -> str | None:
    """Readable version of the JSON from a refused POST /prompt, or None if it is in an unknown format."""
    if not isinstance(detail, dict):
        return None
    out = Missing()
    err = detail.get("error")
    if isinstance(err, dict) and err.get("type") == "missing_node_type":
        cls = (err.get("extra_info") or {}).get("class_type")
        if cls:
            out.nodes.add(cls)
    node_errors = detail.get("node_errors")
    for node in (node_errors.values() if isinstance(node_errors, dict) else ()):
        cls = node.get("class_type", "?")
        for e in node.get("errors") or []:
            extra = e.get("extra_info") or {}
            if e.get("type") == "value_not_in_list" and "received_value" in extra:
                out.add_value(cls, extra.get("input_name", "?"), extra["received_value"])
            else:
                out.other.append(f"{cls}: {e.get('message', '')} ({e.get('details', '')})")
    return out.message(url) if out else None
