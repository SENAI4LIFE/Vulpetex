"""Tests for documents made of several files and for the checks on them."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from vulpetex import checks
from vulpetex.index import SourceIndex
from vulpetex.problems import Problem, Severity


@pytest.fixture
def thesis(tmp_path: Path) -> Path:
    """Return the root file of a document with one chapter, one figure and one database."""
    files = {
        "main.tex": (
            "\\documentclass{book}\n\\graphicspath{{img/}}\n\\begin{document}\n"
            "\\chapter{One}\\label{one}\n\\include{ch/two}\n\\bibliography{refs}\n\\end{document}\n"
        ),
        "ch/two.tex": (
            "\\chapter{Two}\n\\section{Inside}\n\\includegraphics{fox}\n\\cite{a}\n\\ref{one}\n"
        ),
        "refs.bib": "@misc{a, title={A}}\n@misc{A, title={B}}\n",
        "img/fox.png": "",
    }
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path / "main.tex"


def test_a_document_joins_its_files_in_reading_order(thesis: Path) -> None:
    document = SourceIndex().document(thesis)
    folder = thesis.parent
    assert document.files == [thesis, folder / "ch" / "two.tex"]
    assert [item.title for item in document.outline] == ["One", "Two", "Inside"]
    assert document.graphics == [folder / "img" / "fox.png"]
    assert document.bibliographies == [folder / "refs.bib"]
    assert document.include_folders == {"ch"}
    assert set(document.entries) == {"a"}
    assert [entry.key for entry, _ in document.duplicate_entries] == ["A"]
    assert document.missing == []


def test_unsaved_text_counts(thesis: Path) -> None:
    index = SourceIndex()
    index.set_open_text(thesis, "\\documentclass{article}\\section{New}")
    assert [item.title for item in index.document(thesis).outline] == ["New"]
    index.set_open_text(thesis, None)
    assert len(index.document(thesis).outline) == 3


def test_a_document_is_joined_again_only_when_something_changes(thesis: Path) -> None:
    index = SourceIndex()
    first = index.document(thesis)
    assert index.document(thesis) is first
    figure = thesis.parent / "img" / "fox.png"
    figure.rename(figure.with_name("wolf.png"))
    os.utime(figure.parent, (1, 1))
    assert [item.name for item in index.document(thesis).missing] == ["fox"]
    chapter = thesis.parent / "ch" / "two.tex"
    chapter.write_text("\\chapter{Changed title}", encoding="utf-8")
    assert [item.title for item in index.document(thesis).outline] == ["One", "Changed title"]


def test_files_that_include_each_other_end(tmp_path: Path) -> None:
    (tmp_path / "a.tex").write_text("\\input{b}")
    (tmp_path / "b.tex").write_text("\\input{a}")
    assert len(SourceIndex().document(tmp_path / "a.tex").files) == 2


def messages(path: Path) -> list[tuple[str, int]]:
    index = SourceIndex()
    return [(item.message, item.line) for item in checks.check(index.document(path), index)]


def test_a_correct_document_has_no_problems_but_repeated_keys(thesis: Path) -> None:
    assert messages(thesis) == [("The key “A” is used by more than one entry.", 2)]


def test_mistakes_are_found_without_compiling(tmp_path: Path) -> None:
    path = tmp_path / "main.tex"
    path.write_text(
        "\\documentclass{article}\n\\begin{document}\n\\label{x}\\label{x}\n\\ref{y} \\cite{z}\n"
        "\\input{gone}\n\\includegraphics{no}\n\\begin{itemize}\n\\bibliography{refs}\n"
        "\\end{document}\n",
        encoding="utf-8",
    )
    (tmp_path / "refs.bib").write_text("@misc{a, title={A}}")
    found = messages(path)
    lines = {line: message for message, line in found}
    assert "“x” already exists" in lines[3]
    assert {message for message, line in found if line == 4} == {
        "Reference to a label that does not exist: “y”.",
        "Citation of an entry that does not exist: “z”.",
    }
    assert "“gone”" in lines[5]
    assert "“no”" in lines[6]
    assert "“itemize”" in lines[7]


def test_names_built_by_commands_are_not_reported(tmp_path: Path) -> None:
    path = tmp_path / "main.tex"
    path.write_text(
        "\\documentclass{article}\\begin{document}\\input{\\folder/x}\\includegraphics{\\name}"
        "\\cite{*}\\end{document}"
    )
    assert messages(path) == []


def test_log_messages_that_a_check_explains_are_dropped(tmp_path: Path) -> None:
    path = tmp_path / "main.tex"
    found = [
        Problem(Severity.WARNING, "Reference to a label that does not exist: “y”.", path, 4),
        Problem(Severity.ERROR, "Environment “itemize” is not closed", path, 7),
    ]
    other = Problem(Severity.ERROR, "Undefined control sequence: \\x", path, 4)
    from_log = [
        Problem(Severity.WARNING, "LaTeX Warning: Reference `y' on page 1 undefined", path, 4),
        Problem(
            Severity.ERROR, "\\begin{itemize} on input line 7 ended by \\end{document}.", path, 8
        ),
        other,
    ]
    kept = checks.only_in_log(from_log, found)
    assert kept == [other]
    assert checks.merge(kept, found) == [other, found[1], found[0]]


def test_the_same_error_appears_once(tmp_path: Path) -> None:
    path = tmp_path / "main.tex"
    from_log = Problem(Severity.ERROR, "Extra \\end", path, 3)
    found = Problem(Severity.ERROR, "\\end{a} has no matching \\begin.", path, 3)
    warning = Problem(Severity.WARNING, "x", path, 3)
    assert checks.merge([from_log], [found, warning]) == [from_log, warning]
