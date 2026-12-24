"""Tests for the completion list and for the texts with places to fill in."""

from __future__ import annotations

from pathlib import Path

import pytest

from vulpetex.completion import Context, complete, describe_entry, describe_label
from vulpetex.index import SourceIndex
from vulpetex.snippets import expand, visible
from vulpetex.vocabulary import COMMANDS, ENVIRONMENTS

SOURCE = """\\documentclass{article}
\\graphicspath{{img/}}
\\newcommand{\\vect}[2]{#1#2}
\\newenvironment{proofs}{}{}
\\begin{document}
\\section{Início}\\label{sec:start}
\\begin{figure}\\caption{A fox}\\label{fig:fox}\\end{figure}
\\ref{fig:fox}
\\bibliography{refs}
\\end{document}
"""


@pytest.fixture
def context(tmp_path: Path) -> Context:
    (tmp_path / "main.tex").write_text(SOURCE, encoding="utf-8")
    (tmp_path / "refs.bib").write_text(
        "@book{knuth84, author={Donald Knuth}, title={The TeXbook}, year=1984}\n"
        "@book{jose, author={José Silva}, title={Análise}, year=2001}\n",
        encoding="utf-8",
    )
    files = ["main.tex", "refs.bib", "ch/one.tex", "img/fox.png", "code/x.py"]
    return Context(
        SourceIndex().document(tmp_path / "main.tex"),
        tmp_path,
        [tmp_path / name for name in files],
        ["itemize", "figure"],
    )


def offered(context: Context, before: str, after: str = "") -> list[str]:
    found = complete(before, after, context)
    return [item.label for item in found.items] if found else []


def result(context: Context, before: str, after: str = "", choice: int = 0) -> str:
    """Return the line after choosing an entry, with the default texts in the places."""
    found = complete(before, after, context)
    line = before + after
    return line[: found.start] + visible(found.items[choice].snippet) + line[found.end :]


@pytest.mark.parametrize(
    ("before", "first"),
    [
        ("\\ref{", ["sec:start", "fig:fox"]),
        ("\\ref{fox", ["fig:fox"]),
        ("\\cite{", ["knuth84", "jose"]),
        ("\\cite[p.~3]{knuth84, jo", ["jose"]),
        ("\\cite{SILVA", ["jose"]),
        ("\\cite{analise", ["jose"]),
        ("\\input{", ["main", "ch/one"]),
        ("\\includegraphics[width=2cm]{", ["fox.png"]),
        ("\\bibliography{", ["refs"]),
        ("\\addbibresource{", ["refs.bib"]),
        ("\\lstinputlisting{", ["code/x.py"]),
        ("\\end{", ["itemize", "figure"]),
        ("\\usepackage{amsm", ["amsmath"]),
        ("\\begin{proo", ["proofs", "proof"]),
        ("\\vec", ["\\vect{}{}", "\\vec{x}"]),
    ],
)
def test_the_offer_depends_on_the_place(context: Context, before: str, first: list[str]) -> None:
    assert offered(context, before)[: len(first)] == first


@pytest.mark.parametrize(
    "before", ["text", "% \\ref{", "a \\\\sec", "\\foo{", "{\\ref{a} b", "\\ref{sec:start", "5\\%"]
)
def test_nothing_is_offered(context: Context, before: str) -> None:
    assert offered(context, before) == []


@pytest.mark.parametrize(
    ("before", "after", "line"),
    [
        ("\\ref{fo", "", "\\ref{fig:fox}"),
        ("\\ref{fo", "} text", "\\ref{fig:fox} text"),
        ("\\ref{f", "ig:old} text", "\\ref{fig:fox} text"),
        ("\\cite{jose, kn", ", other}", "\\cite{jose, knuth84, other}"),
        ("\\textb", "", "\\textbf{}"),
        ("\\textb", "{word}", "\\textbf{word}"),
        ("\\sec", "tion{word}", "\\section{word}"),
    ],
)
def test_the_choice_fits_what_is_already_written(
    context: Context, before: str, after: str, line: str
) -> None:
    assert result(context, before, after).startswith(line)


def test_an_environment_is_written_whole(context: Context) -> None:
    found = complete("\\begin{enum", "}", context)
    assert "\\begin{enum}"[found.start : found.end] == "\\begin{enum}"[found.start :]
    assert visible(found.items[0].snippet).endswith("\\end{enumerate}")


def test_descriptions_say_what_is_behind_a_name(context: Context) -> None:
    assert describe_label(context.document, "fig:fox") == "A fox · main.tex, line 7 · used once"
    assert "does not exist" in describe_label(context.document, "no")
    assert describe_entry(context.document, "knuth84") == "Knuth (1984). The TeXbook"
    assert "does not exist" in describe_entry(context.document, "no")


def test_places_are_visited_in_the_order_of_their_numbers() -> None:
    expansion = expand("\\frac{‹1:a›}{‹2›}‹0›")
    assert (expansion.text, expansion.places) == ("\\frac{a}{}", [(6, 1), (9, 0), (10, 0)])
    assert expand("‹2:b› ‹1:a›").places == [(2, 1), (0, 1)]


def test_a_selection_fills_the_first_place() -> None:
    expansion = expand("\\textbf{‹1:text›}‹0›", selection="word")
    assert (expansion.text, expansion.places) == ("\\textbf{word}", [(13, 0)])


def test_lines_follow_the_indentation() -> None:
    expansion = expand("\\begin{a}\n\t‹1›\n\\end{a}", indent="    ", unit="\t")
    assert expansion.text == "\\begin{a}\n    \t\n    \\end{a}"


def test_every_entry_of_the_vocabulary_can_be_inserted() -> None:
    for entry in (*COMMANDS, *ENVIRONMENTS):
        text = expand(entry.snippet).text
        assert not set("‹›") & set(text), entry.name
        assert text.count("{") == text.count("}") or entry.name in ("{", "}"), entry.name
