"""Tests for the reading of LaTeX source: masking, arguments and the structure of one file."""

from __future__ import annotations

import pytest

from vulpetex import latex, structure


@pytest.mark.parametrize(
    ("source", "visible"),
    [
        (r"a % \ref{x}", "a"),
        (r"50\% \ref{x}", r"50\% \ref{x}"),
        (r"\\% \ref{x}", r"\\"),
        (r"\verb|\ref{x}| b", "b"),
        (r"\verb*+%+ b", "b"),
        (r"\url{http://a.org/%20x} b", "b"),
        (r"\lstinline!\ref{x}! b", "b"),
        ("\\begin{verbatim}\n\\ref{x}\n\\end{verbatim} b", "b"),
        ("\\begin{comment}\n\\ref{x}\n\\end{comment} b", "b"),
    ],
)
def test_what_tex_does_not_read_is_masked(source: str, visible: str) -> None:
    masked = latex.mask(source)
    assert len(masked) == len(source)
    assert masked.count("\n") == source.count("\n")
    assert "\\ref" not in masked or "\\ref" in visible
    assert masked.strip().endswith(visible.rstrip())


def test_groups_are_matched_with_their_nesting() -> None:
    text = r"\cmd [a{]}b] {x{y}\}z}"
    option = latex.optional_at(text, 4)
    assert text[slice(*option)] == "a{]}b"
    argument = latex.group_at(text, option[1] + 1)
    assert text[slice(*argument)] == r"x{y}\}z"
    assert latex.group_at("{open", 0) is None
    assert latex.group_at("\n\n{x}", 0) is None


@pytest.mark.parametrize(
    ("source", "plain"),
    [
        (r"Introdu\c{c}\~ao", "Introdução"),
        (r"{\'E}cole", "École"),
        (r"\emph{The} \textbf{\LaTeX} book", "The LaTeX book"),
        (r"a~b--c", "a b–c"),
        (r"R\$ 5 \& 10\%", "R$ 5 & 10%"),
        (r"Schr\"{o}dinger", "Schrödinger"),
    ],
)
def test_headings_become_readable_text(source: str, plain: str) -> None:
    assert latex.to_plain(source) == plain


def test_lines_are_found_from_offsets() -> None:
    lines = latex.LineMap("a\nbb\n\nc")
    assert [lines.line(offset) for offset in (0, 1, 2, 4, 5, 6)] == [1, 1, 2, 2, 3, 4]
    assert [lines.start(line) for line in (1, 2, 3, 4, 99)] == [0, 2, 5, 6, 6]


SOURCE = r"""\documentclass[12pt]{report}
\usepackage{amsmath, graphicx}
\graphicspath{{figures/}{more/}}
\newcommand{\hello}[2][x]{Hello #1 #2}
\newtheorem{theorem}{Theorem}
\begin{document}
\chapter[Short]{A long title}\label{ch:one}
See \ref{ch:one}, \cref{a, b} and \cite[p.~3]{knuth, lamport}.
% TODO: finish
\todo{Check this}
\input{chapters/two}
\begin{figure}
  \includegraphics[width=2cm]{plot}
  \caption{A \emph{plot}}
  \label{fig:plot}
\end{figure}
\addbibresource{refs.bib}
\end{document}
"""


def test_the_structure_of_a_file() -> None:
    found = structure.scan(SOURCE)
    assert found.document_class == "report"
    assert found.has_document
    assert found.packages == ["amsmath", "graphicx"]
    assert found.graphics_folders == ["figures/", "more/"]
    assert [(item.title, item.level, item.line) for item in found.headings] == [
        ("A long title", 0, 7)
    ]
    assert [item.name for item in found.labels] == ["ch:one", "fig:plot"]
    assert [item.name for item in found.references] == ["ch:one", "a", "b"]
    assert [item.name for item in found.citations] == ["knuth", "lamport"]
    assert [SOURCE[item.start : item.end] for item in found.citations] == ["knuth", "lamport"]
    assert [item.name for item in found.texts] == ["chapters/two"]
    assert [item.name for item in found.graphics] == ["plot"]
    assert [item.name for item in found.bibliographies] == ["refs.bib"]
    assert [(item.text, item.line) for item in found.notes] == [("finish", 9), ("Check this", 10)]
    assert [(item.kind, item.caption, item.label) for item in found.floats] == [
        ("figure", "A plot", "fig:plot")
    ]
    assert [(item.name, item.is_environment, item.arguments) for item in found.definitions] == [
        ("hello", False, 1),
        ("theorem", True, 0),
    ]
    assert found.unbalanced == []


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("\\begin{a}\n\\begin{b}\n\\end{a}", [("b", 2, "a", 3)]),
        ("\\begin{a}\n", [("a", 1, "", 0)]),
        ("x\n\\end{a}", [("", 2, "a", 2)]),
        ("% \\begin{a}\n\\begin{b}\\end{b}", []),
        ("\\newenvironment{x}{\\begin{y}}{\\end{y}}", []),
    ],
)
def test_open_environments_are_found(source: str, expected: list[tuple]) -> None:
    found = structure.scan(source).unbalanced
    assert [(item.name, item.line, item.closes, item.closing_line) for item in found] == expected


def test_slides_appear_in_the_outline() -> None:
    source = "\\begin{frame}{First}\n\\end{frame}\n\\begin{frame}\n\\frametitle{Second}\n\\end{frame}"
    assert [item.title for item in structure.scan(source).headings] == ["First", "Second"]
