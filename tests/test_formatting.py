"""Tests for the tidy command and for writing tables."""

from __future__ import annotations

import pytest

from vulpetex.formatting import align_columns, tidy
from vulpetex.tables import escape_cell, parse_cells, table_source

MESSY = """\\begin{document}
  \\section{A}
\\begin{itemize}
\\item one
continued
\\begin{enumerate}
\\item inner
\\end{enumerate}
    \\item two
\\end{itemize}   \n\n\n
\\newcommand{\\x}{%
long
}
\\begin{verbatim}
   kept   \n\n\n  as it is
 \\end{verbatim}
\\end{document}
"""

TIDY = """\\begin{document}
\\section{A}
\\begin{itemize}
  \\item one
    continued
    \\begin{enumerate}
      \\item inner
    \\end{enumerate}
  \\item two
\\end{itemize}

\\newcommand{\\x}{%
  long
}
\\begin{verbatim}
   kept   \n\n\n  as it is
 \\end{verbatim}
\\end{document}
"""


def test_only_ignored_white_space_changes() -> None:
    assert tidy(MESSY) == TIDY
    assert tidy(TIDY) == TIDY


@pytest.mark.parametrize(
    ("line", "result"),
    [
        ("word\\ ", "word\\ "),
        ("word\\\\  ", "word\\\\"),
        ("100\\% {  ", "100\\% {"),
        ("% {  ", "% {"),
        ("\u00a0x", "\u00a0x"),
    ],
)
def test_the_end_of_a_line_keeps_its_meaning(line: str, result: str) -> None:
    assert tidy(line) == result


def test_braces_in_comments_and_verbatim_do_not_indent() -> None:
    source = "% {\na\n\\verb|{|\nb\n\\{\nc"
    assert tidy(source) == source


def test_columns_are_aligned() -> None:
    block = "a & bbb & c \\\\\n\\hline\n  long & {x & y} & \\& \\\\[2pt]\n1 & 2 % & 3"
    assert align_columns(block) == (
        "a    & bbb     & c  \\\\\n\\hline\n  long & {x & y} & \\& \\\\[2pt]\n1 & 2 % & 3"
    )


@pytest.mark.parametrize(
    ("text", "rows"),
    [
        ("a\tb\n1\t2\n", [["a", "b"], ["1", "2"]]),
        ("a;b\n1,5;2", [["a", "b"], ["1,5", "2"]]),
        ('a,b\n"x, y",', [["a", "b"], ["x, y", ""]]),
        ('a\tb\n"two\nlines"\t2', [["a", "b"], ["two lines", "2"]]),
        ("a\tb\n\n1", [["a", "b"], ["1", ""]]),
        ("a\tb\r\n1\t2\r3\t4\r", [["a", "b"], ["1", "2"], ["3", "4"]]),
        ("  \n", []),
    ],
)
def test_cells_of_a_spreadsheet(text: str, rows: list[list[str]]) -> None:
    assert parse_cells(text) == rows


def test_a_quotation_mark_that_never_closes_is_plain_text() -> None:
    rows = parse_cells('a\t"b\n' + "1\t2\n" * 50_000)
    assert rows[:2] == [["a", '"b'], ["1", "2"]]
    assert len(rows) == 50_001


@pytest.mark.parametrize(
    ("cell", "source"),
    [
        ("A & B: 5% of $x_1$ #2 \\%", "A \\& B: 5\\% of $x_1$ \\#2 \\%"),
        ("R$ 5,00", "R\\$ 5,00"),
        ("R$ 5 / R$ 10", "R\\$ 5 / R\\$ 10"),
        ("$5 and $10", "\\$5 and \\$10"),
        ("\\$5 $x$", "\\$5 $x$"),
        ("$ x_1 $", "$ x_1 $"),
        ("$x$, $y_2$", "$x$, $y_2$"),
    ],
)
def test_special_characters_of_a_cell(cell: str, source: str) -> None:
    assert escape_cell(cell) == source


def test_a_table_is_complete() -> None:
    source = table_source([["Item", "R$"], ["Tea", "5"]], "lr", caption="Cost", label="tab:c")
    assert source == (
        "\\begin{table}[htbp]\n\t\\centering\n\t\\caption{Cost}\n\t\\label{tab:c}\n"
        "\t\\begin{tabular}{lr}\n\t\t\\toprule\n\t\tItem & R\\$ \\\\\n\t\t\\midrule\n"
        "\t\tTea  & 5   \\\\\n\t\t\\bottomrule\n\t\\end{tabular}\n\\end{table}"
    )
    plain = table_source([["a"]], "l", uses_booktabs=False)
    assert plain == "\\begin{tabular}{l}\n\t\\hline\n\ta \\\\\n\t\\hline\n\\end{tabular}"
