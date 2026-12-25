"""Tests for the source editor, driven with the keys a person would press."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, Qt, QUrl
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest

from vulpetex.completion import Context
from vulpetex.index import SourceIndex
from vulpetex.problems import Problem, Severity
from vulpetex.settings import Settings
from vulpetex.textfile import TextFormat
from vulpetex.ui.editor import CodeEditor
from vulpetex.ui.highlighter import characters, units

Make = Callable[..., CodeEditor]


@pytest.fixture
def make(qapp: object, tmp_path: Path) -> Make:
    editors = []

    def build(text: str, name: str = "main.tex", **settings: object) -> CodeEditor:
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        document = SourceIndex().document(path) if name.endswith(".tex") else None
        context = Context(document, tmp_path, [path], ["itemize"])
        editor = CodeEditor(path, text, TextFormat(), Settings(**settings), lambda: context)
        editor.resize(700, 400)
        editor.show()
        editors.append(editor)
        return editor

    return build


def place(editor: CodeEditor, marked: str) -> None:
    """Set the text and put the cursor where ``|`` is."""
    editor.setPlainText(marked.replace("|", ""))
    cursor = editor.textCursor()
    cursor.setPosition(units(marked[: marked.index("|")]))
    editor.setTextCursor(cursor)


def shown(editor: CodeEditor) -> str:
    """Return the text with ``|`` at the cursor."""
    text = editor.source()
    at = characters(text, editor.textCursor().position())
    return text[:at] + "|" + text[at:]


@pytest.mark.parametrize(
    ("before", "keys", "after"),
    [
        ("|", "{", "{|}"),
        ("|", "$", "$|$"),
        ("a|b", "{", "a{|b"),
        ("{|}", "}", "{}|"),
        ("$x|$", "$", "$x$|"),
        ("\\|", "{", "\\{|"),
        ("|", '"', "``|"),
        ("word|", '"', "word''|"),
        ("$|$", '"', '$"|$'),
        ("% |", '"', '% "|'),
    ],
)
def test_typing_closes_pairs_and_writes_latex_quotes(
    make: Make, before: str, keys: str, after: str
) -> None:
    editor = make("")
    place(editor, before)
    QTest.keyClicks(editor, keys)
    assert shown(editor) == after


def test_pairs_and_quotes_can_be_turned_off(make: Make) -> None:
    editor = make("", auto_close=False)
    QTest.keyClicks(editor, '{"')
    assert shown(editor) == '{"|'


def test_typing_a_bracket_wraps_the_selection(make: Make) -> None:
    editor = make("one two")
    editor.select(4, 7)
    QTest.keyClicks(editor, "{")
    assert editor.source() == "one {two}"
    assert editor.selection() == "two"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("  text|", "  text\n  |"),
        ("\\begin{center}|", "\\begin{center}\n  |\n\\end{center}"),
        ("\\begin{itemize}|", "\\begin{itemize}\n  \\item |\n\\end{itemize}"),
        ("\\begin{a}|\n\\end{a}", "\\begin{a}\n  |\n\\end{a}"),
        ("  \\item one|", "  \\item one\n  \\item |"),
        ("  \\item |", "  |"),
        ("\\foo{|}", "\\foo{\n  |\n}"),
    ],
)
def test_enter_indents_and_continues(make: Make, before: str, after: str) -> None:
    editor = make("")
    place(editor, before)
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert shown(editor) == after


def test_shift_enter_never_adds_an_item(make: Make) -> None:
    editor = make("")
    place(editor, "\\item one|")
    QTest.keyClick(editor, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert shown(editor) == "\\item one\n|"


def test_enter_is_one_step_to_undo(make: Make) -> None:
    editor = make("")
    place(editor, "\\begin{center}|")
    QTest.keyClick(editor, Qt.Key.Key_Return)
    editor.undo()
    assert editor.source() == "\\begin{center}"


def test_backspace_removes_an_empty_pair(make: Make) -> None:
    editor = make("")
    place(editor, "a{|}b")
    QTest.keyClick(editor, Qt.Key.Key_Backspace)
    assert shown(editor) == "a|b"


def test_tab_indents_the_selection_and_backtab_reverts_it(make: Make) -> None:
    editor = make("a\n\nb")
    editor.selectAll()
    QTest.keyClick(editor, Qt.Key.Key_Tab)
    assert editor.source() == "  a\n\n  b"
    QTest.keyClick(editor, Qt.Key.Key_Backtab)
    assert editor.source() == "a\n\nb"


def test_comment_toggles_both_ways(make: Make) -> None:
    editor = make("  a\n\n    b")
    editor.selectAll()
    editor.toggle_comment()
    assert editor.source() == "  % a\n\n  %   b"
    editor.selectAll()
    editor.toggle_comment()
    assert editor.source() == "  a\n\n    b"


def test_lines_move_and_duplicate(make: Make) -> None:
    editor = make("one\ntwo\nthree")
    editor.go_to(2)
    editor.move_lines(up=True)
    assert editor.source() == "two\none\nthree"
    assert editor.position() == (1, 1)
    editor.move_lines(up=False)
    editor.move_lines(up=False)
    assert editor.source() == "one\nthree\ntwo"
    editor.move_lines(up=False)
    assert editor.source() == "one\nthree\ntwo"
    editor.duplicate_lines()
    assert editor.source() == "one\nthree\ntwo\ntwo"


def test_snippet_visits_its_places_with_tab(make: Make) -> None:
    editor = make("")
    editor.insert_snippet("\\frac{‹1:a›}{‹2›}‹0›")
    assert editor.selection() == "a"
    QTest.keyClicks(editor, "x")
    QTest.keyClick(editor, Qt.Key.Key_Tab)
    QTest.keyClicks(editor, "y")
    QTest.keyClick(editor, Qt.Key.Key_Tab)
    assert shown(editor) == "\\frac{x}{y}|"
    QTest.keyClick(editor, Qt.Key.Key_Tab)
    assert editor.source() != "\\frac{x}{y}"


def test_snippet_wraps_the_selection(make: Make) -> None:
    editor = make("some word")
    editor.select(5, 9)
    editor.insert_snippet("\\textbf{‹1›}")
    assert editor.source() == "some \\textbf{word}"


def test_suggestions_are_offered_and_accepted(make: Make) -> None:
    editor = make("\\label{fig:one}\n")
    editor.go_to(2)
    QTest.keyClicks(editor, "\\re")
    assert editor._suggestions.isVisible()
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert editor.source().endswith("\\ref{}")
    assert editor._suggestions.isVisible()
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert shown(editor).endswith("\\ref{fig:one}|")
    assert not editor._suggestions.isVisible()


def test_escape_closes_the_suggestions(make: Make) -> None:
    editor = make("")
    QTest.keyClicks(editor, "\\se")
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    assert not editor._suggestions.isVisible()
    assert editor.source() == "\\se"


def test_text_keeps_no_break_spaces_and_wide_characters(make: Make) -> None:
    text = "a\u00a0b 😀 c\n𝔸 end"
    editor = make(text)
    assert editor.source() == text
    editor.select(text.index("c"), text.index("c") + 1)
    assert editor.selection() == "c"
    editor.replace_all_text(text.replace("end", "fim"))
    assert editor.source() == "a\u00a0b 😀 c\n𝔸 fim"
    editor.go_to(1, 7)
    assert editor.position() == (1, 7)
    assert editor.textCursor().position() == 7


def test_replacing_the_text_is_one_step_to_undo(make: Make) -> None:
    editor = make("one two three")
    editor.replace_all_text("one 2 three")
    editor.undo()
    assert editor.source() == "one two three"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("|one\ntwo\none\n", "|three\ntwo\nthree\n"),
        ("one\nt|wo\none\n", "three\nt|wo\nthree\n"),
        ("one 😀 one, t|wo\none\n", "three 😀 three, t|wo\nthree\n"),
        ("one\ntwo\none|\ntwo\n", "three\ntwo\nthree|\ntwo\n"),
        ("one\ntwo\none\nt|wo\n", "three\ntwo\nthree\nt|wo\n"),
    ],
)
def test_replacing_the_text_keeps_the_cursor(make: Make, before: str, after: str) -> None:
    editor = make("")
    place(editor, before)
    editor.replace_all_text(editor.source().replace("one", "three"))
    assert shown(editor) == after


def test_replacing_the_text_does_not_scroll_to_the_cursor(make: Make) -> None:
    text = "one\n" * 200
    editor = make(text)
    editor.go_to(5)
    editor.verticalScrollBar().setValue(100)
    editor.replace_all_text(text.replace("one", "two"))
    assert editor.position() == (5, 1)
    assert editor.verticalScrollBar().value() == 100


def test_a_selection_does_not_grow_over_the_text_that_is_replaced(make: Make) -> None:
    text = "\\label{eq:old}\nA line.\n\\ref{eq:old}\n\nThe end.\n"
    editor = make(text)
    editor.select(text.index("eq:old"), text.index("}"))
    editor.replace_all_text(text.replace("eq:old", "eq:new"))
    assert editor.selection() == ""
    assert editor.position() == (1, 14)
    editor.select(text.index("The"), text.index("end"))
    editor.replace_all_text(text)
    assert editor.selection() == "The "


FOLDING = "\\begin{document}\n\\section{A}\na\nb\n\n\\section{B}\nc\n\\end{document}\n"


def test_folding_hides_and_shows_lines(make: Make) -> None:
    editor = make(FOLDING)

    def visible() -> list[int]:
        document = editor.document()
        numbers = range(document.blockCount())
        return [n + 1 for n in numbers if document.findBlockByNumber(n).isVisible()]

    editor.toggle_fold(2)
    assert visible() == [1, 2, 5, 6, 7, 8, 9]
    editor.toggle_fold(2)
    assert visible() == list(range(1, 10))
    editor.fold_all()
    assert visible() == [1, 2, 5, 6, 8, 9]
    editor.go_to(3)
    assert 3 in visible()
    editor.unfold_all()
    assert visible() == list(range(1, 10))
    assert editor.source() == FOLDING


def test_wrong_words_are_marked_only_in_prose(make: Make) -> None:
    editor = make("wrong \\wrong{x} $wrong$ % wrong\ninforma\\c{c}\\~ao wrong")
    editor.is_misspelled = lambda word: word in ("wrong", "informa", "ao")
    editor._settle()
    places = [(mark.cursor.blockNumber(), mark.cursor.selectedText()) for mark in editor._marks]
    assert places == [(0, "wrong"), (1, "wrong")]


def test_problems_are_kept_by_line(make: Make) -> None:
    editor = make("a\nb")
    problem = Problem(Severity.ERROR, "Bad", line=2)
    editor.set_problems([problem])
    assert editor.problems_at(2) == [problem]
    assert editor.problems_at(1) == []


def test_name_under_the_cursor(make: Make) -> None:
    editor = make("see \\cite[p. 1]{one, two} and \\ref{x}")
    cursor = QTextCursor(editor.document())
    cursor.setPosition(editor.source().index("two") + 1)
    assert editor.name_at(cursor) == ("cite", "two")
    cursor.setPosition(1)
    assert editor.name_at(cursor) is None


def test_dropped_images_are_handed_over(make: Make, tmp_path: Path) -> None:
    editor = make("")
    received = []
    editor.images_received.connect(received.extend)
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(tmp_path / "a.png")), QUrl("https://x.org/b.png")])
    editor.insertFromMimeData(data)
    assert received == [tmp_path / "a.png"]
    assert editor.source() == ""


def test_files_that_are_not_images_are_left_to_the_window(make: Make, tmp_path: Path) -> None:
    editor = make("")
    received = []
    editor.images_received.connect(received.append)
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(tmp_path / "main.tex"))])
    data.setText(data.urls()[0].toString())
    assert not editor.canInsertFromMimeData(data)
    editor.insertFromMimeData(data)
    assert editor.source() == ""
    data = QMimeData()
    data.setUrls([QUrl("https://a.org/x")])
    data.setText("https://a.org/x")
    editor.insertFromMimeData(data)
    assert editor.source() == "https://a.org/x"
    assert received == []


def test_painting_works_in_both_themes(make: Make, qapp: object) -> None:
    from vulpetex.ui import theme

    editor = make(FOLDING)
    editor.toggle_fold(2)
    editor.set_problems([Problem(Severity.WARNING, "x", line=6)])
    for colors in (theme.DARK, theme.LIGHT):
        theme.apply(colors)
        editor.refresh_theme()
        assert not editor.grab().isNull()
    assert not editor.document().isModified()
