"""Tests for the reading of logs, with excerpts written by real programs."""

from __future__ import annotations

from pathlib import Path

import pytest

from vulpetex import i18n
from vulpetex.advice import advice_for
from vulpetex.logparser import (
    decode_log,
    parse_biber_log,
    parse_bibtex_log,
    parse_index_log,
    parse_latex_log,
)
from vulpetex.problems import Severity

BASE = Path("/work").absolute()
LOG = r"""This is pdfTeX, Version 3.141592653-2.6-1.40.25 (TeX Live 2023/Debian)
(./main.tex
LaTeX2e <2023-11-01> patch level 1
(/usr/share/texlive/texmf-dist/tex/latex/base/article.cls
Document Class: article 2023/05/17 v1.4n Standard LaTeX document class
) (./chapters/one.tex
./chapters/one.tex:3: Undefined control sequence.
l.3 Some text \foo
                  {x}
The control sequence at the end of the top line
of your error message was never \def'ed.

LaTeX Warning: Reference `sec:x' on page 1 undefined on input line 4.

Overfull \hbox (12.3pt too wide) in paragraph at lines 5--6
[]\OT1/cmr/m/n/10 A very long line
 []

)
Package hyperref Warning: Token not allowed in a PDF string (Unicode):
(hyperref)                removing `math shift' on input line 9.

./main.tex:12: LaTeX Error: File `gone.sty' not found.

Type X to quit or <RETURN> to proceed,

l.12 \usepackage
                {gone}

Missing character: There is no ç in font cmr10!
LaTeX Warning: Label(s) may have changed. Rerun to get cross-references right.
)
Output written on build/main.pdf (7 pages, 179598 bytes).
"""


def test_a_latex_log_becomes_problems_with_places() -> None:
    report = parse_latex_log(LOG, BASE)
    chapter, main = BASE / "chapters" / "one.tex", BASE / "main.tex"
    assert report.pages == 7
    assert report.wants_rerun
    found = [(item.severity, item.message, item.path, item.line) for item in report.problems]
    assert found == [
        (Severity.ERROR, "Undefined control sequence: \\foo", chapter, 3),
        (Severity.WARNING, "Reference `sec:x' on page 1 undefined.", chapter, 4),
        (Severity.LAYOUT, "Overfull \\hbox (12.3pt too wide)", chapter, 5),
        (
            Severity.WARNING,
            "hyperref: Token not allowed in a PDF string (Unicode): removing `math shift'.",
            main,
            9,
        ),
        (Severity.ERROR, "LaTeX Error: File `gone.sty' not found.", main, 12),
        (Severity.WARNING, "Missing character: There is no ç in font cmr10.", main, 0),
    ]
    assert "Some text \\foo" in report.problems[0].detail
    assert "tlmgr install" in report.problems[4].advice


def test_a_windows_path_is_part_of_the_place() -> None:
    log = "C:/Users/Ana Souza/tese/main.tex:7: Missing $ inserted.\n<inserted text>\nl.7 a_\n     b\n"
    problem = parse_latex_log(log, BASE).problems[0]
    assert problem.line == 7
    assert problem.message == "Missing $ inserted."
    assert str(problem.path).replace("\\", "/").endswith("C:/Users/Ana Souza/tese/main.tex")


def test_an_error_without_a_file_uses_the_open_one() -> None:
    log = "(./main.tex (./a.tex\n! Undefined control sequence.\nl.8 \\bar\n        \n)\n)"
    problem = parse_latex_log(log, BASE).problems[0]
    assert (problem.path, problem.line) == (BASE / "a.tex", 8)


def test_a_fatal_stop_is_reported_only_when_it_is_alone() -> None:
    stop = "./main.tex:9: Emergency stop.\n<*> main.tex\n\n"
    assert [item.message for item in parse_latex_log(stop, BASE).problems] == ["Emergency stop."]
    both = "./main.tex:2: Undefined control sequence.\nl.2 \\a\n    b\n\n" + stop
    assert len(parse_latex_log(both, BASE).problems) == 1


def test_an_error_of_the_engine_itself_is_reported() -> None:
    log = "(./main.tex)\n!pdfTeX error: pdflatex.exe (file ecrm1000): Font ecrm1000 at 600 not found\n"
    log += " ==> Fatal error occurred, no output PDF file produced!\n"
    problem = parse_latex_log(log, BASE).problems[0]
    assert (problem.severity, problem.path) == (Severity.ERROR, None)
    assert problem.message == "ecrm1000: Font ecrm1000 at 600 not found"
    assert "lmodern" in problem.advice


def test_notices_for_the_author_of_a_package_are_left_out() -> None:
    notice = (
        "\nPackage babel Warning: Name 'brazil' is deprecated. Use 'brazilian' instead.\n"
        "(babel)                Reported on input line 4330.\n)"
    )
    installed = f"(./main.tex (/usr/share/texlive/babel.sty{notice})"
    assert parse_latex_log(installed, BASE).problems == []
    own = parse_latex_log(f"(./main.tex (./mine.sty{notice})", BASE).problems
    assert [(item.path, item.line) for item in own] == [(BASE / "mine.sty", 4330)]


def test_lines_folded_by_tex_are_joined() -> None:
    message = "LaTeX Warning: Citation `a-very-long-key-that-does-not-fit-in-a-line-of-the-log' "
    message += "on page 1 undefined on input line 21."
    folded = "\n".join(message[start : start + 79] for start in range(0, len(message), 79))
    problem = parse_latex_log(f"(./main.tex\n{folded}\n\n)", BASE).problems[0]
    assert problem.line == 21
    assert "does-not-fit-in-a-line" in problem.message


@pytest.mark.parametrize("shift", range(6))
def test_lines_folded_by_luatex_between_accents_are_joined(shift: int) -> None:
    label = "x" * shift + "é-ü☃" * 30
    first = "This is LuaHBTeX, Version 1.24.0 (MiKTeX 26.5)  (format=lualatex 2026.12.24)  24 DEC 2026"
    folded, used = "", 0
    for character in f"LaTeX Warning: Reference `{label}' on page 1 undefined on input line 3.":
        size = len(character.encode())
        if used >= 79 or (size > 1 and used + size >= 79):
            folded, used = folded + "\n", 0
        folded, used = folded + character, used + size
    problem = parse_latex_log(f"{first}\n(./main.tex\n{folded}\n\n)", BASE).problems[0]
    assert problem.line == 3
    assert label in problem.message


def test_a_line_with_the_width_of_a_fold_stays_whole_in_other_logs() -> None:
    notice = "Package: " + "x" * 70
    log = f"{'y' * 120}\n(./main.tex\n{notice}\nLaTeX Warning: Reference `a' undefined on input line 3.\n\n)"
    assert [problem.line for problem in parse_latex_log(log, BASE).problems] == [3]


def test_a_log_in_a_latin_encoding_is_read() -> None:
    assert "ação é ótima" in decode_log("ação é ótima, não?\r\n".encode("cp1252"))
    assert decode_log(b"a\r\nb") == "a\nb"
    assert decode_log(b"introdu^^c3^^a7^^c3^^a3o ^^M") == "introdução ^^M"


def test_bibtex_problems() -> None:
    log = (
        "Database file #1: refs.bib\n"
        "Warning--empty journal in knuth\n"
        'Warning--I didn\'t find a database entry for "lamport"\n'
        "I was expecting a `,' or a `}'---line 5 of file refs.bib\n"
        " :   title\n"
        "I couldn't open database file gone.bib\n"
    )
    found = [(item.severity, item.path, item.line) for item in parse_bibtex_log(log, BASE)]
    assert found == [
        (Severity.WARNING, None, 0),
        (Severity.WARNING, None, 0),
        (Severity.ERROR, BASE / "refs.bib", 5),
        (Severity.ERROR, None, 0),
    ]


def test_biber_problems_point_at_the_original_database() -> None:
    log = (
        "[1] Biber.pm:131> INFO - This is Biber 2.19\n"
        "[2] Utils.pm:410> WARN - I didn't find a database entry for 'x' (section 0)\n"
        "[3] Utils.pm:410> ERROR - BibTeX subsystem: /tmp/abc/refs.bib_4242.utf8, line 7, syntax "
        'error: found "title"\n'
    )
    warning, error = parse_biber_log(log, BASE, [BASE / "refs.bib"])
    assert warning.severity is Severity.WARNING
    assert (error.severity, error.path, error.line) == (Severity.ERROR, BASE / "refs.bib", 7)


def test_index_problems() -> None:
    log = "!! Input index error (file = main.idx, line = 2):\n   -- Extra `!' at position 4\n"
    assert "Extra `!'" in parse_index_log(log)[0].message


@pytest.mark.parametrize(
    ("message", "words"),
    [
        ("LaTeX Error: File `tikz.sty' not found.", "not installed"),
        ("LaTeX Error: File `img.png' not found.", "name, the folder"),
        ("Undefined control sequence: \\foo", "does not know this command"),
        ("Missing $ inserted.", "outside a formula"),
        ("Extra alignment tab has been changed to \\cr.", "more columns"),
        ("I couldn't open database file refs.bib", "name"),
        ("I couldn't open database file referências.bib", "accents"),
        ("LaTeX Error: Environment foo undefined.", "this environment"),
        ("LaTeX Error: Unicode character → (U+2192)", "XeLaTeX"),
        ("Something nobody has seen", ""),
    ],
)
def test_common_messages_are_explained(message: str, words: str) -> None:
    assert words in advice_for(message)
    i18n.set_language("pt_BR")
    assert bool(advice_for(message)) is bool(words)
