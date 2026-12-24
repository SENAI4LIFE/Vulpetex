"""Tests for colors, word count, folding and search, which read the text as it is typed."""

from __future__ import annotations

import time

import pytest

from vulpetex.errors import UsageError
from vulpetex.folding import matching_boundary, open_environments, regions
from vulpetex.search import Query, folded
from vulpetex.structure import scan
from vulpetex.tokens import Kind, prose, scan_bibtex_line, scan_line
from vulpetex.wordcount import count_words


def kinds(text: str) -> list[tuple[str, Kind]]:
    """Return the text and the kind of every token of ``text``, which may have several lines."""
    found, state = [], 0
    for line in text.split("\n"):
        tokens, state = scan_line(line, state)
        found += [(line[start : start + length], kind) for start, length, kind in tokens]
    return found


def read(text: str) -> str:
    """Return only the prose of ``text``."""
    pieces, state = [], 0
    for line in text.split("\n"):
        tokens, state = scan_line(line, state)
        pieces += [piece for _, piece in prose(line, tokens)]
    return " ".join(" ".join(pieces).split())


@pytest.mark.parametrize(
    ("text", "seen"),
    [
        ("Plain \\textbf{bold} text % not this", "Plain bold text"),
        ("\\section{Title} $x+y$ after \\(a\\) end", "Title after end"),
        ("\\cite[see][p. 3]{knuth} x \\ref{sec:a} \\label{b}", "x"),
        ("\\begin{equation}\na = \\text{b}\n\\end{equation}\nafter", "after"),
        ("\\begin{verbatim}\n\\foo not text %\n\\end{verbatim}\nafter", "after"),
        ("\\verb|not text| and \\lstinline{x} after", "and after"),
        ("\\href{http://a.b}{the link} \\textcolor{red}{word}", "the link word"),
        ("5\\% of all \\\\[2pt] next", "5 of all next"),
        ("\\includegraphics[width=\\textwidth]{img/fox} x", "x"),
        ("$a\n\nafter an unclosed formula", "after an unclosed formula"),
    ],
)
def test_prose_is_what_people_read(text: str, seen: str) -> None:
    assert read(text) == seen


def test_parts_have_their_own_colors() -> None:
    found = dict(kinds("\\section{Title} \\ref{a} $x$ \\begin{b} % c"))
    assert found["\\section"] is Kind.HEADING
    assert found["{Title}"] is Kind.TITLE
    assert found["\\ref"] is Kind.COMMAND
    assert found["{a}"] is Kind.REFERENCE
    assert found["$x$"] is Kind.MATH
    assert found["{b}"] is Kind.ENVIRONMENT
    assert found["% c"] is Kind.COMMENT


def test_tokens_are_in_order_and_inside_the_line() -> None:
    for line in ("\\", "{", "$", "\\begin{", "\\verb|", "\\section{\\textbf{a", "%", "\\[", "é$é"):
        end = 0
        for start, length, _ in scan_line(line)[0]:
            assert start >= end
            assert length > 0
            end = start + length
        assert end <= len(line)


def test_a_database_line_has_colors() -> None:
    assert scan_bibtex_line("@book{knuth84,")[0] == [(0, 5, Kind.HEADING), (6, 7, Kind.REFERENCE)]
    assert scan_bibtex_line("  author = {Knuth, D.},")[0] == [(2, 6, Kind.ENVIRONMENT)]


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("", 0),
        ("one two-three, it's 4", 4),
        ("\\documentclass{a} no \\begin{document} one % no\n\\textbf{two} \\end{document} no", 2),
        ("sem\\'antica fa\\c{c}a cora\\c c\\~ao", 3),
        ("$a+b$ word \\[ x \\] word", 2),
    ],
)
def test_words_of_a_document(text: str, words: int) -> None:
    assert count_words(text) == words


FOLDED = """\\begin{document}
\\section{A}
one

\\subsection{B}
two
\\section{C}
\\begin{itemize}
\\item x
\\end{itemize}
\\end{document}
"""


def test_regions_follow_headings_and_environments() -> None:
    assert regions(FOLDED) == {1: 10, 2: 6, 5: 6, 7: 10, 8: 9}
    assert regions("% \\begin{a}\nx\n\\begin{b}\n\\end{b}\n\\end{c}") == {}


def test_environments_open_at_the_cursor() -> None:
    assert open_environments("\\begin{a}\\begin{b}\\end{b}\\begin{c} % \\end{c}") == ["c", "a"]


def test_the_other_end_of_an_environment() -> None:
    text = "\\begin{a}\\begin{a}\\end{a}\\end{a}"
    assert matching_boundary(text, 0) == ((0, 9), (25, 32))
    assert matching_boundary(text, 27) == ((25, 32), (0, 9))
    assert matching_boundary(text, 20) == ((18, 25), (9, 18))
    assert matching_boundary("\\begin{a}", 0) is None


def test_queries() -> None:
    assert Query("A.").spans("a. ab A.") == [(0, 2), (6, 8)]
    assert Query("a", matches_case=True).spans("A a") == [(2, 3)]
    assert Query("ção", whole_words=True).spans("ação ção") == [(5, 8)]
    assert Query("^x*", is_regex=True).spans("x\ny\nxx") == [(0, 1), (4, 6)]
    assert Query("").spans("abc") == []


def test_replacing() -> None:
    assert Query("a").replace("banana", "\\1") == ("b\\1n\\1n\\1", 3)
    assert Query(r"(\w)-(\w)", is_regex=True).replace("a-b c-d", r"\2-\1") == ("b-a d-c", 2)
    assert Query(r"(?<=\$)(x)(?=\$)", is_regex=True).replace("x $x$", r"\1_1") == ("x $x_1$", 1)
    assert Query("a").replace("a" * 30_000, "b") == ("b" * 30_000, 30_000)
    with pytest.raises(UsageError):
        Query("(", is_regex=True).spans("x")
    with pytest.raises(UsageError):
        Query("a", is_regex=True).replace("a", "\\7")


def test_filters_ignore_capitals_and_accents() -> None:
    assert folded("Ação FÍSICA Straße") == "acao fisica strasse"


def test_thousands_of_open_braces_do_not_stop_the_editor() -> None:
    started = time.monotonic()
    text = "\\section{" * 5000
    scan_line(text)
    assert scan(text + "\n\\section{Last}").headings[-1].title == "Last"
    assert time.monotonic() - started < 5
