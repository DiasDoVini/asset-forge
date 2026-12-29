"""Internationalization: English is the source language, and the English text itself is the lookup key.

- `tr("{n} files copied", n=3)` translates a runtime message to the current language.
- `localize(obj)` translates static metadata (pipeline titles, parameter descriptions, catalog entries...) right before
  it reaches a person. Code, MCP schemas and agents always see the English original.

Each package ships `locales/<language>.json` ({"English text": "translated text"}). A missing entry falls back to English.
The language comes from `FORGE_LANG`, then from the Options screen (`settings.json`), then from the operating system.
"""
from __future__ import annotations

import json
import locale
import logging
import os
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
from typing import Any

log = logging.getLogger("forge.i18n")

LANGUAGES: dict[str, str] = {"en": "English", "pt-BR": "Português (Brasil)"}
DEFAULT = "en"
PACKAGES = ("forge_core", "forge_2d", "forge_3d", "forge_audio", "forge_vfx", "forge_video", "forge_pixel", "forge_map")

# Metadata keys whose values are shown to people; everything else (ids, enum values, paths) is left alone.
TEXT_KEYS = frozenset({"title", "description", "help", "hint", "label", "manual", "note", "license_note", "detail", "group",
                       "used_by", "warning", "placeholder", "default_criteria"})


def normalize(tag: str | None) -> str | None:
    """Map any locale tag ("pt_BR.UTF-8", "pt", "en-US") to a supported language, or None."""
    if not tag:
        return None
    base = tag.replace("_", "-").split(".")[0].lower()
    for lang in LANGUAGES:
        if base == lang.lower() or base.split("-")[0] == lang.lower().split("-")[0]:
            return lang
    return None


@lru_cache
def _system_language() -> str:
    tag = os.environ.get("LC_ALL") or os.environ.get("LANG")
    if not tag and os.name == "nt":
        import ctypes

        tag = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage())
    return normalize(tag or locale.getlocale()[0]) or DEFAULT


_cached: tuple[Any, str | None] = (None, None)


def _saved_language() -> str | None:
    """Language chosen on the Options screen; re-read only when settings.json changes."""
    global _cached
    from . import user_settings

    p = user_settings.path()
    try:
        stat = p.stat()
        stamp = (str(p), stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None
    if _cached[0] != stamp:
        _cached = (stamp, normalize(user_settings.get("ui", "language")))
    return _cached[1]


def language() -> str:
    return normalize(os.environ.get("FORGE_LANG")) or _saved_language() or _system_language()


def language_name() -> str:
    """Current language as written in instructions to an LLM ("Answer in ...")."""
    return {"en": "English", "pt-BR": "Brazilian Portuguese"}[language()]


def set_language(tag: str | None) -> str:
    """Save the preferred language (None = follow the operating system) and return the one now in effect."""
    from . import user_settings

    lang = normalize(tag)
    if tag and not lang:
        raise ValueError(f"unsupported language: {tag}. Available: {', '.join(LANGUAGES)}")
    user_settings.update("ui", language=lang)
    return language()


@lru_cache
def catalog(lang: str) -> dict[str, str]:
    out: dict[str, str] = {}
    if lang == DEFAULT:
        return out
    for pkg in PACKAGES:
        spec = find_spec(pkg)
        if spec is None or not spec.origin:
            continue
        path = Path(spec.origin).parent / "locales" / f"{lang}.json"
        try:
            entries = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as e:
            log.warning("could not read %s: %s", path, e)
            continue
        for key, value in entries.items():
            out.setdefault(key, value)
    return out


def tr(text: str, /, **values: Any) -> str:
    """Translate `text` and fill in its `{placeholders}`. Without values the text is returned as is (braces included)."""
    translated = catalog(language()).get(text, text)
    if not values:
        return translated
    try:
        return translated.format(**values)
    except (KeyError, IndexError, ValueError):   # broken translation: the English original always works
        return text.format(**values)


def localize(obj: Any, keys: frozenset[str] = TEXT_KEYS) -> Any:
    """Copy of `obj` (dicts/lists, including JSON schemas) with its human-readable strings translated."""
    entries = catalog(language())
    if not entries:
        return obj

    def walk(o: Any) -> Any:
        if isinstance(o, dict):
            return {k: entries.get(v, v) if isinstance(v, str) and k in keys
                    else [entries.get(x, x) if isinstance(x, str) else walk(x) for x in v] if isinstance(v, list) and k in keys
                    else walk(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [walk(v) for v in o]
        return o

    return walk(obj)
