"""Catalogs and code must agree: constant keys, a translation for every tr() text and matching placeholders."""
import ast
import json
import re
from pathlib import Path

import pytest

from forge_core import i18n

ROOT = Path(__file__).resolve().parents[3]
SOURCES = sorted((ROOT / "packages").glob("*/src/**/*.py"))
WEB = ROOT / "web" / "src"
TRANSLATIONS = [lang for lang in i18n.LANGUAGES if lang != i18n.DEFAULT]


def placeholders(text: str) -> set[str]:
    return set(re.findall(r"\{(\w+)[^{}]*\}", text.replace("{{", "").replace("}}", "")))


def python_calls():
    for path in SOURCES:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr" and node.args:
                yield f"{path.name}:{node.lineno}", node


def web_keys():
    literal = re.compile(r"""\btr\(\s*(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")""")
    for path in sorted(WEB.rglob("*.ts*")):
        for m in literal.finditer(path.read_text(encoding="utf-8")):
            raw = m[1] if m[1] is not None else m[2]
            yield path.name, re.sub(r"\\(.)", lambda e: {"n": "\n", "t": "\t"}.get(e[1], e[1]), raw)


def web_catalog(lang: str) -> dict[str, str]:
    return json.loads((WEB / "core" / "i18n" / "locales" / f"{lang}.json").read_text(encoding="utf-8"))


def test_python_tr_uses_constant_keys_with_their_values():
    for where, call in python_calls():
        key = call.args[0]
        if isinstance(key, ast.JoinedStr):
            pytest.fail(f"{where}: tr() needs a constant text, not an f-string")
        if isinstance(key, ast.Constant) and call.keywords and all(k.arg for k in call.keywords):
            assert placeholders(key.value) == {k.arg for k in call.keywords}, where


@pytest.mark.parametrize("lang", TRANSLATIONS)
def test_catalog_placeholders_match(lang):
    for catalog in (i18n.catalog(lang), web_catalog(lang)):
        assert len(catalog) > 100
        for key, value in catalog.items():
            assert value.strip(), key
            assert placeholders(key) == placeholders(value), key


@pytest.mark.parametrize("lang", TRANSLATIONS)
def test_every_translatable_text_is_known(lang):
    """New tr() texts must be added to the catalog, unless they read the same in every language."""
    same = set(json.loads((Path(__file__).parent / "i18n_same_text.json").read_text(encoding="utf-8")))
    used = {c.args[0].value for _, c in python_calls() if isinstance(c.args[0], ast.Constant)}
    assert sorted(used - set(i18n.catalog(lang)) - same) == []
    assert sorted({k for _, k in web_keys()} - set(web_catalog(lang)) - same) == []


@pytest.fixture
def settings_dir(tmp_path, monkeypatch):
    from forge_core import user_settings

    monkeypatch.delenv("FORGE_LANG", raising=False)
    monkeypatch.setattr(user_settings, "path", lambda: tmp_path / "settings.json")


def test_language_selection(settings_dir, monkeypatch):
    monkeypatch.setattr(i18n, "_system_language", lambda: "en")
    assert i18n.language() == "en"
    assert i18n.set_language("pt_BR.UTF-8") == "pt-BR"
    assert i18n.language() == "pt-BR"
    monkeypatch.setenv("FORGE_LANG", "en")          # the environment wins
    assert i18n.language() == "en"
    monkeypatch.delenv("FORGE_LANG")
    assert i18n.set_language(None) == "en"          # back to the operating system
    with pytest.raises(ValueError):
        i18n.set_language("xx")


def test_tr_and_localize(monkeypatch):
    monkeypatch.setenv("FORGE_LANG", "pt-BR")
    monkeypatch.setattr(i18n, "catalog", lambda lang: {"Seed": "Semente", "{n} files": "{n} arquivos", "bad {n}": "ruim {m}"})
    assert i18n.tr("{n} files", n=2) == "2 arquivos"
    assert i18n.tr("not in the catalog {x}") == "not in the catalog {x}"
    assert i18n.tr("bad {n}", n=1) == "bad 1"       # broken translation falls back to English
    schema = {"properties": {"seed": {"title": "Seed", "default": "Seed", "enum": ["Seed"]}}}
    assert i18n.localize({"default_criteria": ["Seed", "x"], "ids": ["Seed"]}) == {"default_criteria": ["Semente", "x"], "ids": ["Seed"]}
    assert i18n.localize(schema)["properties"]["seed"] == {"title": "Semente", "default": "Seed", "enum": ["Seed"]}
