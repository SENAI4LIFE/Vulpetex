"""Tests for the interface texts and for rules that hold in every module."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

import vulpetex
from vulpetex import i18n
from vulpetex.translations_pt_br import TEXTS

PACKAGE = Path(vulpetex.__file__).parent
MODULES = [path for path in PACKAGE.rglob("*.py") if path.name != "translations_pt_br.py"]
FIELD = re.compile(r"\{(\w*)\}")


def used_texts() -> set[str]:
    """Return every text given to ``tr``, ``mark`` and ``plural``, and those of the templates."""
    found = set()
    for path in MODULES:
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            wanted = {"tr": slice(0, 1), "mark": slice(0, 1), "plural": slice(1, 3)}
            arguments = node.args[wanted[node.func.id]] if node.func.id in wanted else []
            found |= {item.value for item in arguments if isinstance(item, ast.Constant)}
    for path in (PACKAGE / "assets" / "templates").rglob("*.*"):
        found |= set(re.findall(r"<<([^<>]+)>>", path.read_text("utf-8")))
    values = {"title", "author", "year", "babel"}
    return {text for text in found - values if not text.startswith("path:")}


def test_every_text_has_a_translation() -> None:
    used = used_texts()
    assert used - set(TEXTS) == set()
    assert set(TEXTS) - used == set()


def test_translations_keep_the_fields() -> None:
    for text, translation in TEXTS.items():
        assert sorted(FIELD.findall(text)) == sorted(FIELD.findall(translation)), text
        assert translation.strip() == translation, text


def test_texts_are_filled_and_chosen_by_language() -> None:
    assert i18n.tr("The path does not exist: {path}", path="{x}") == "The path does not exist: {x}"
    i18n.set_language("pt_BR")
    assert i18n.tr("Save") == "Salvar"
    assert i18n.tr("Not translated {a}") == "Not translated {a}"
    i18n.set_language("xx")
    assert i18n.language() == "en"


@pytest.mark.parametrize(
    ("names", "code"),
    [
        (["pt-BR"], "pt_BR"),
        (["pt_PT.UTF-8"], "pt_BR"),
        (["de-DE", "en-US"], "en"),
        (["fr", "pt"], "pt_BR"),
        (["", "C"], "en"),
        ([], "en"),
    ],
)
def test_the_language_of_the_system(names: list[str], code: str) -> None:
    assert i18n.match_language(names) == code


def imports(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text("utf-8"))):
        if isinstance(node, ast.Import):
            found |= {name.name for name in node.names}
        elif isinstance(node, ast.ImportFrom):
            found.add("." * node.level + (node.module or ""))
    return found


def test_only_the_interface_needs_qt() -> None:
    core = [path for path in MODULES if path.parent == PACKAGE]
    for path in core:
        names = {name for name in imports(path) if name.startswith(("PySide6", ".ui"))}
        assert names <= ({".ui.app"} if path.name == "cli.py" else set()), path.name


def test_every_icon_exists() -> None:
    known = set(json.loads((PACKAGE / "assets" / "icons.json").read_text("utf-8")))
    calls = re.compile(r'\b(?:icon|tool_button|button)\(\s*"([a-z0-9-]+)"')
    used = {name for path in MODULES for name in calls.findall(path.read_text("utf-8"))}
    assert used
    assert used <= known
