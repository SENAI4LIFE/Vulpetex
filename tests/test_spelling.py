"""Tests for the Hunspell reader, with a small dictionary and with the bundled ones."""

from __future__ import annotations

from pathlib import Path

import pytest

from vulpetex import spelling
from vulpetex.errors import DictionaryError
from vulpetex.spelling import Dictionary, Speller, document_languages, languages_for

AFFIXES = """SET UTF-8
FLAG long
TRY aeiosrntção
MAP 2
MAP cç
MAP aáã
REP 1
REP ss ç
FORBIDDENWORD XX
NOSUGGEST NS
SFX Pl Y 2
SFX Pl 0 s [^m]
SFX Pl m ns m
PFX Re Y 1
PFX Re 0 re .
SFX Ed N 1
SFX Ed 0 ed .
"""
WORDS = """8
casa/PlRe
homem/Pl
walk/Ed
praça
coração
feio/NS
ruim/XX
José
"""


@pytest.fixture
def small(tmp_path: Path) -> Dictionary:
    (tmp_path / "x.aff").write_text(AFFIXES, encoding="utf-8")
    (tmp_path / "x.dic").write_text(WORDS, encoding="utf-8")
    return Dictionary(tmp_path / "x.aff", tmp_path / "x.dic")


@pytest.mark.parametrize(
    ("word", "is_right"),
    [
        ("casa", True),
        ("casas", True),
        ("recasas", True),
        ("homens", True),
        ("homems", False),
        ("walked", True),
        ("rewalked", False),
        ("Casa", True),
        ("CASA", True),
        ("José", True),
        ("josé", False),
        ("ruim", False),
        ("feio", True),
        ("casa-praça", True),
        ("casa-xyz", False),
        ("H2O", True),
        ("LaTeX", True),
        ("xyz", False),
    ],
)
def test_words_and_rules(small: Dictionary, word: str, is_right: bool) -> None:
    assert small.check(word) is is_right


@pytest.mark.parametrize(
    ("wrong", "right"),
    [
        ("prassa", "praça"),
        ("praca", "praça"),
        ("coracao", "coração"),
        ("csaa", "casa"),
        ("caza", "casa"),
        ("cas", "casa"),
        ("Praca", "Praça"),
        ("casapraça", "casa praça"),
    ],
)
def test_suggestions(small: Dictionary, wrong: str, right: str) -> None:
    assert right in small.suggest(wrong)


def test_words_marked_as_rude_are_not_suggested(small: Dictionary) -> None:
    assert "feio" not in small.suggest("feo")


def test_a_damaged_dictionary_is_reported(tmp_path: Path) -> None:
    (tmp_path / "x.aff").write_bytes(b"SET no-such-encoding\n")
    (tmp_path / "x.dic").write_bytes(b"1\na\n")
    with pytest.raises(DictionaryError):
        Dictionary(tmp_path / "x.aff", tmp_path / "x.dic")
    with pytest.raises(DictionaryError):
        Dictionary(tmp_path / "no.aff", tmp_path / "no.dic")


def test_the_dictionaries_of_the_program() -> None:
    speller = Speller()
    assert not speller.is_misspelled("anything")
    speller.use(["pt_BR", "en_US", "xx_XX"], ["Vulpetex"])
    right = "ação programação fizéssemos guarda-chuva the running wasn't children vulpetex"
    assert [word for word in right.split() if speller.is_misspelled(word)] == []
    wrong = "açao programacão fizesemos teh runing"
    assert [word for word in wrong.split() if not speller.is_misspelled(word)] == []
    assert speller.suggest("programacao")[0] == "programação"
    assert "the" in speller.suggest("teh")


def test_the_document_chooses_the_languages() -> None:
    installed = {"pt_BR", "en_US"}
    babel = "\\usepackage[english, main=brazil]{babel} % \\usepackage[french]{babel}"
    assert document_languages(babel) == ["brazil", "english"]
    assert document_languages("\\documentclass[brazilian]{abntex2}") == ["brazilian"]
    assert document_languages("\\setmainlanguage{portuguese}") == ["portuguese"]
    assert languages_for(["brazil", "english"], installed, ["en_US"]) == ["pt_BR", "en_US"]
    assert languages_for(["portuguese", "british"], installed, []) == ["pt_BR", "en_US"]
    assert languages_for([], installed, ["pt_BR", "en_US"]) == ["pt_BR", "en_US"]
    assert languages_for(["klingon"], installed, ["en_US"]) == ["en_US"]
    assert languages_for([], installed, ["xx"]) == []


def test_nothing_is_checked_without_the_dictionary_of_the_main_language() -> None:
    installed = {"pt_BR", "en_US"}
    assert languages_for(["french", "english"], installed, ["en_US"]) == []
    assert languages_for(["english", "french"], installed, ["pt_BR"]) == ["en_US"]


def test_a_dictionary_of_the_user_wins(home: Path) -> None:
    folder = spelling.userdirs.data_dir() / "dictionaries"
    folder.mkdir(parents=True)
    (folder / "en-US.aff").write_text("SET UTF-8\n")
    (folder / "en-US.dic").write_text("1\nzzz\n")
    assert spelling.available()["en_US"][0].parent == folder
