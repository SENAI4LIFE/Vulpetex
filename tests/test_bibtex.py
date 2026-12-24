"""Tests for the BibTeX reader and writer."""

from __future__ import annotations

import time

import pytest

from vulpetex import bibtex

SOURCE = """Text outside entries is a comment.
@string{aw = "Addison-Wesley"}
@Book{knuth1984,
  Author    = {Donald E. Knuth},
  title     = "The {\\TeX}book",
  publisher = aw # ", Reading",
  year      = 1984,
  month     = jan,
}

@article(lamport,
  author = {Leslie Lamport and Jos{\\'e} da Silva and others},
  title  = {Braces {inside} braces}
)
@comment{ignored{}}
@preamble{"\\newcommand{\\x}{y}"}
"""


def test_entries_are_read_as_bibtex_does() -> None:
    found = bibtex.parse(SOURCE)
    assert found.defects == []
    book, article = found.entries
    assert (book.kind, book.key, book.line) == ("book", "knuth1984", 3)
    assert book.title == "The TeXbook"
    assert book.plain("publisher") == "Addison-Wesley, Reading"
    assert (book.year, book.authors) == ("1984", "Knuth")
    assert article.authors == "Lamport et al."
    assert SOURCE[book.start : book.end] == "knuth1984"
    assert SOURCE[slice(*book.span)].startswith("@Book{")
    assert SOURCE[slice(*book.span)].endswith("}")
    assert SOURCE[slice(*article.span)].endswith(")")


def test_a_key_may_have_parentheses() -> None:
    """The DOI of an article is a common key."""
    found = bibtex.parse("@article{10.1016/S0140-6736(20)30183-5,\n title = {A}}\n@book(b(1), x=1)")
    assert [entry.key for entry in found.entries] == ["10.1016/S0140-6736(20)30183-5"]
    assert [defect.line for defect in found.defects] == [3]


def test_thousands_of_open_entries_are_read_quickly() -> None:
    started = time.monotonic()
    source = "\n".join(f"@book{{b{number}, title = {{x" for number in range(8000))
    found = bibtex.parse(source + "\n@book{last, title = {y}}")
    assert [entry.key for entry in found.entries] == ["last"]
    assert len(found.defects) == 8000
    assert time.monotonic() - started < 5


@pytest.mark.parametrize(
    ("source", "keys", "line"),
    [
        ("@book{a,\n title = {x\n}\n@book{b, title={y}}", ["b"], 1),
        ("@book{a\n title = {x}}\n@book{b, title={y}}", ["b"], 1),
        ("@book{a, title {x}}\n@book{b, title={y}}", ["b"], 1),
        ('@book{a, title = "x}\n@book{b, title={y}}', ["b"], 1),
        ("@book{,title={x}}\n@book{b, title={y}}", ["b"], 1),
    ],
)
def test_one_mistake_does_not_hide_the_other_entries(
    source: str, keys: list[str], line: int
) -> None:
    found = bibtex.parse(source)
    assert [entry.key for entry in found.entries][-1:] == keys
    assert found.defects
    assert found.defects[0].line >= line


def test_names_are_shortened() -> None:
    names = "Knuth, Donald E. and Leslie Lamport and {Barnes and Noble} and Ana Maria da Silva"
    assert bibtex.surnames(names) == ["Knuth", "Lamport", "Barnes and Noble", "Silva"]


def test_keys_are_suggested_without_repeating() -> None:
    assert bibtex.suggest_key("Donald Knuth", "1984", "The TeXbook", []) == "knuth1984"
    assert bibtex.suggest_key("Donald Knuth", "1984", "x", ["Knuth1984"]) == "knuth1984b"
    assert bibtex.suggest_key("José da Conceição", "2001", "x", []).isascii()
    assert bibtex.suggest_key("", "", "A study of foxes", [])


@pytest.mark.parametrize("key", ["", "a b", "a,b", "a}b", "a#b", "a%b", "a\\b", "a~b"])
def test_bad_keys_are_refused(key: str) -> None:
    assert not bibtex.is_valid_key(key)


def test_a_written_entry_is_read_back() -> None:
    fields = {"author": "Silva, Ana", "title": "{LaTeX} e você", "year": "2020", "note": ""}
    text = bibtex.format_entry("article", "silva2020", fields)
    entry = bibtex.parse(text).entries[0]
    assert (entry.kind, entry.key) == ("article", "silva2020")
    assert dict(entry.fields) == {key: value for key, value in fields.items() if value}
