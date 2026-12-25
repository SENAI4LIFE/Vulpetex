"""Tests for the window as a whole: each one follows a task of the user from start to end."""

from __future__ import annotations

import sys
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QCloseEvent, QDropEvent, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QLabel,
    QProxyStyle,
    QPushButton,
    QStyle,
)

from vulpetex import i18n, settings
from vulpetex.build import BuildResult, Status
from vulpetex.errors import InstallError
from vulpetex.installer import MIKTEX
from vulpetex.problems import Problem, Severity
from vulpetex.process import Cancelled
from vulpetex.symbols import Symbol
from vulpetex.toolchain import Toolchain
from vulpetex.ui import (
    app,
    desktop,
    dialogs,
    editorarea,
    failures,
    fileactions,
    insertions,
    texdialog,
    theme,
    workspace,
)
from vulpetex.ui.mainwindow import MainWindow
from vulpetex.ui.startpage import in_two_lines
from vulpetex.ui.widgets import WheelSteps, confirm
from vulpetex.ui.workspace import Workspace

MAIN = r"""\documentclass{article}
\usepackage{graphicx}
\graphicspath{{figures/}}
\begin{document}
\section{Start}
\label{sec:start}
Text with \ref{sec:start} and \cite{knuth}.
\input{chapters/one}
\bibliographystyle{plain}
\bibliography{refs}
\end{document}
"""
CHAPTER = r"""\section{One}
See \ref{sec:start}, \cite{knuth}.
\includegraphics{plot}
"""
REFERENCES = """@book{knuth,
  author = {Donald E. Knuth},
  title = {The TeXbook},
  year = {1984},
  publisher = {Addison-Wesley},
}
"""
Answers = Callable[..., None]


def make_project(folder: Path) -> Path:
    (folder / "chapters").mkdir(parents=True)
    (folder / "figures").mkdir()
    (folder / "main.tex").write_text(MAIN, encoding="utf-8")
    (folder / "chapters" / "one.tex").write_text(CHAPTER, encoding="utf-8")
    (folder / "refs.bib").write_text(REFERENCES, encoding="utf-8")
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.red)
    image.save(str(folder / "figures" / "plot.png"))
    return folder


@pytest.fixture
def project(qapp: object, tmp_path: Path) -> Path:
    return make_project(tmp_path / "paper").resolve()


@pytest.fixture
def start(qapp: object, wait: Callable[..., None], monkeypatch: pytest.MonkeyPatch) -> object:
    """Return a function that shows a new window, as a start of the program does."""
    windows = []

    def show() -> MainWindow:
        window = MainWindow(Workspace(settings.load(), qapp))
        window.workspace.toolchain = Toolchain("TeX", {"pdflatex": Path("/tex/pdflatex")})
        window.workspace.has_searched_tools = True
        window.show()
        windows.append(window)
        return window

    yield show
    monkeypatch.setattr(editorarea.EditorArea, "_ask_to_save", lambda *_: False)
    for window in windows:
        window.close()
        window.deleteLater()


@pytest.fixture
def window(start: Callable[[], MainWindow], project: Path) -> MainWindow:
    shown = start()
    shown.open_path(project)
    return shown


@pytest.fixture
def answer(monkeypatch: pytest.MonkeyPatch) -> Answers:
    """Return a function that prepares what the user answers in the next dialogs."""

    def prepare(*, name: str | None = None, confirms: bool = True, files: tuple = ()) -> None:
        def type_name(dialog: QInputDialog) -> bool:
            dialog.setTextValue(name or "")
            return name is not None

        monkeypatch.setattr(QInputDialog, "exec", type_name)
        for module in (fileactions, editorarea):
            monkeypatch.setattr(module, "confirm", lambda *_: confirms)
        replies = iter(files)
        for method in ("getOpenFileName", "getSaveFileName"):
            monkeypatch.setattr(QFileDialog, method, lambda *_: (str(next(replies)), ""))
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(next(replies)))

    return prepare


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Collect the error dialogs instead of waiting for a click."""
    shown: list[str] = []
    for module in (fileactions, editorarea, insertions):
        monkeypatch.setattr(module, "show_error", lambda _parent, text: shown.append(text))
    monkeypatch.setattr("vulpetex.ui.mainwindow.show_error", lambda _p, text: shown.append(text))
    return shown


@pytest.fixture
def fake_builds(monkeypatch: pytest.MonkeyPatch, pdf_bytes: Callable[..., bytes]) -> list[object]:
    """Replace the compilation; the list holds the results to give, one for each build."""
    results: list[object] = []

    class Builder:
        def __init__(self, _toolchain: object, on_step: Callable, on_output: Callable) -> None:
            self.on_step, self.on_output = on_step, on_output

        def cancel(self) -> None:
            results.append("cancelled")

        def build(self, request: object) -> object:
            self.on_step("pdflatex")
            self.on_output("This is TeX")
            result = results.pop(0)
            if isinstance(result, Exception):
                raise result
            status, problems = result
            folder = request.root.parent / "build"
            folder.mkdir(exist_ok=True)
            pdf = folder / "main.pdf"
            if status is not Status.FAILED:
                pdf.write_bytes(pdf_bytes(["Hello", "World"]))
            return BuildResult(status, pdf, folder / "main.log", 2, 1.5, problems)

    monkeypatch.setattr(workspace, "Builder", Builder)
    return results


def text_of(window: MainWindow, name: str = "") -> str:
    path = window.workspace.project.folder / name if name else None
    editor = window.area.find(path) if path else window.area.current()
    return editor.source()


def put_cursor(window: MainWindow, line: int, column: int = 1) -> None:
    window.area.current().go_to(line, column)


def click_notice(window: MainWindow, name: str) -> None:
    page = window.area.tabs.currentWidget()
    button = next(item for item in page.notice.findChildren(QPushButton) if item.text() == name)
    button.click()


def test_opening_a_folder_shows_its_document(window: MainWindow, project: Path) -> None:
    assert window.area.current().path == project / "main.tex"
    assert window.windowTitle() == "paper - Vulpetex"
    assert window.pages.currentWidget() is window.work
    assert window.build_action.isEnabled()
    assert window.engine.text() == "pdfLaTeX"
    assert window.references.list.count() == 1
    assert "word" in window.words.text()


def test_opening_a_chapter_opens_the_project_around_it(
    start: Callable[[], MainWindow], project: Path
) -> None:
    window = start()
    window.open_path(project / "chapters" / "one.tex")
    assert window.workspace.project.folder == project
    assert window.area.current().path == project / "chapters" / "one.tex"
    assert window.workspace.main_file() == project / "main.tex"


def test_a_missing_folder_is_reported(
    start: Callable[[], MainWindow], errors: list[str], tmp_path: Path
) -> None:
    window = start()
    window.open_path(tmp_path / "gone")
    assert errors
    assert window.workspace.project is None


def test_closing_the_project_returns_to_the_start_page(window: MainWindow, project: Path) -> None:
    assert window.close_project()
    assert window.pages.currentWidget() is window.start
    assert not window.build_action.isEnabled()
    assert window.start.list.item(0).text() == "paper"
    window.start.list.itemClicked.emit(window.start.list.item(0))
    assert window.workspace.project.folder == project


def test_a_compilation_shows_the_pdf(
    window: MainWindow, fake_builds: list[object], wait: Callable[..., None]
) -> None:
    fake_builds.append((Status.SUCCESS, []))
    put_cursor(window, 7)
    QTest.keyClicks(window.area.current(), "New ")
    window.build_action.trigger()
    assert window.workspace.is_building
    assert window.build_button.text() == "Stop"
    wait(lambda: not window.workspace.is_building)
    assert window.pdf.has_pdf()
    assert window.state.text() == "Compiled in 1.5 s, 2 pages"
    assert window.build_button.text() == "Compile"
    assert "New Text" in (window.workspace.project.folder / "main.tex").read_text("utf-8")
    assert "This is TeX" in window.output.text.toPlainText()


def test_errors_open_the_problems_and_f8_visits_them(
    window: MainWindow, project: Path, fake_builds: list[object], wait: Callable[..., None]
) -> None:
    problem = Problem(Severity.ERROR, "Undefined control sequence", project / "chapters/one.tex", 2)
    fake_builds.append((Status.FAILED, [problem]))
    assert not window.bottom.isVisible()
    window.compile()
    wait(lambda: not window.workspace.is_building)
    assert window.bottom.isVisible()
    assert window.counts.text() == "1 / 0"
    window.problems.step(1)
    assert window.area.current().path == project / "chapters" / "one.tex"
    assert window.area.current().position()[0] == 2


def test_saving_compiles_only_when_asked(
    window: MainWindow, fake_builds: list[object], wait: Callable[..., None]
) -> None:
    window.save_action.trigger()
    assert not window.workspace.is_building
    fake_builds.append((Status.SUCCESS, []))
    window.on_save.trigger()
    assert window.on_save.isChecked()
    window.save_action.trigger()
    assert window.workspace.is_building
    wait(lambda: not window.workspace.is_building)


@pytest.mark.parametrize("trusts", [True, False])
def test_lualatex_asks_until_the_project_is_trusted(
    window: MainWindow,
    project: Path,
    fake_builds: list[object],
    wait: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    trusts: bool,
) -> None:
    questions = []

    def answer(_parent: object, title: str, *_: str, enter_accepts: bool) -> bool:
        questions.append((title, enter_accepts))
        return trusts

    monkeypatch.setattr("vulpetex.ui.mainwindow.confirm", answer)
    window.workspace.project.settings.engine = "lualatex"
    fake_builds.extend([(Status.SUCCESS, [])] * 2)
    for _ in range(2):
        window.compile()
        assert window.workspace.is_building is trusts
        wait(lambda: not window.workspace.is_building)
    assert questions == [("Trust this project?", False)] * (1 if trusts else 2)
    assert settings.load().is_trusted(project) is trusts


def test_the_enter_key_accepts_only_when_it_may(window: MainWindow) -> None:
    for enter_accepts in (True, False):
        QTimer.singleShot(
            0, lambda: QTest.keyClick(QApplication.activeModalWidget(), Qt.Key.Key_Return)
        )
        assert confirm(window, "Title", "Text", "Do", enter_accepts=enter_accepts) is enter_accepts


def test_a_save_during_a_compilation_compiles_again(
    window: MainWindow, fake_builds: list[object], wait: Callable[..., None]
) -> None:
    fake_builds.extend([(Status.SUCCESS, [])] * 2)
    window.on_save.trigger()
    window.save_action.trigger()
    QTest.keyClicks(window.area.current(), "x")
    window.save_action.trigger()
    window.save_action.trigger()
    wait(lambda: not window.workspace.is_building and not fake_builds)
    QTest.qWait(50)
    assert not window.workspace.is_building


def test_an_internal_error_ends_the_compilation(
    window: MainWindow,
    fake_builds: list[object],
    wait: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("threading.excepthook", lambda _failure: None)
    fake_builds.append(ZeroDivisionError())
    window.compile()
    wait(lambda: not window.workspace.is_building)
    assert "internal error" in window.state.text()
    assert window.build_button.text() == "Compile"


def test_a_compilation_that_was_stopped_did_not_fail(
    window: MainWindow, fake_builds: list[object], wait: Callable[..., None]
) -> None:
    fake_builds.append((Status.CANCELLED, []))
    window.compile()
    wait(lambda: not window.workspace.is_building)
    assert window.state.text() == "Compilation stopped"
    assert "F5" in window.pdf.message.text()


@pytest.fixture
def tools(window: MainWindow, monkeypatch: pytest.MonkeyPatch) -> dict[str, Toolchain]:
    """Start without TeX; the searches find the value of ``found``."""
    result = {"found": Toolchain()}
    monkeypatch.setattr(workspace, "detect", lambda _folder: result["found"])
    monkeypatch.setattr(texdialog, "distribution", lambda: MIKTEX)
    window.workspace.toolchain = Toolchain()
    return result


TEX = Toolchain("MiKTeX 26.4", {"pdflatex": Path("/tex/pdflatex")})


def test_a_compilation_waits_for_the_search_for_tex(
    window: MainWindow,
    fake_builds: list[object],
    tools: dict[str, Toolchain],
    wait: Callable[..., None],
) -> None:
    window.workspace.has_searched_tools = False
    window.compile()
    assert not window.workspace.is_building
    assert "Looking for TeX" in window.state.text()
    fake_builds.append((Status.SUCCESS, []))
    tools["found"] = TEX
    window.workspace.find_toolchain()
    wait(lambda: not fake_builds and not window.workspace.is_building)
    assert window.pdf.has_pdf()


def test_a_save_without_tex_does_not_interrupt(
    window: MainWindow, tools: dict[str, Toolchain], wait: Callable[..., None]
) -> None:
    window.on_save.trigger()
    window.save_action.trigger()
    QTest.qWait(50)
    assert "TeX was not found" in window.state.text()
    assert window._tex is None


def test_a_save_does_not_ask_for_trust(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("vulpetex.ui.mainwindow.confirm", lambda *_a, **_k: 1 / 0)
    window.workspace.project.settings.engine = "lualatex"
    window.on_save.trigger()
    window.save_action.trigger()
    assert "Press F5" in window.state.text()
    assert not window.workspace.is_building


@pytest.fixture
def installations(
    monkeypatch: pytest.MonkeyPatch, tools: dict[str, Toolchain]
) -> list[Exception | None]:
    """Replace the installer; the list holds how each installation ends, ``None`` when well."""
    outcomes: list[Exception | None] = []

    class Installer:
        def __init__(self, *listeners: Callable) -> None:
            self.listeners = listeners

        def cancel(self) -> None:
            outcomes.insert(0, Cancelled())

        def install(self) -> None:
            for listener, value in zip(self.listeners, ("Downloading", "a.tar", 0.5), strict=True):
                listener(value)
            while not outcomes:
                QTest.qSleep(5)
            if outcome := outcomes.pop(0):
                raise outcome
            tools["found"] = TEX

    monkeypatch.setattr(texdialog, "Installer", Installer)
    return outcomes


def test_compiling_without_tex_offers_to_install_it(
    window: MainWindow,
    installations: list[Exception | None],
    fake_builds: list[object],
    wait: Callable[..., None],
) -> None:
    window.compile()
    wait(lambda: window._tex is not None and window._tex.isVisible())
    dialog = window._tex
    assert "MiKTeX" in dialog.text.text()
    assert not dialog.bar.isVisible()
    dialog.start.click()
    wait(lambda: dialog.bar.value() == 50)
    assert (dialog.step.text(), dialog.detail.text()) == ("Downloading", "a.tar")
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    window.compile()
    assert dialog.isVisible()
    assert "will be compiled when TeX is installed" in window.state.text()
    installations.append(InstallError("no network"))
    wait(lambda: dialog.error.isVisible())
    assert dialog.error.text() == "no network"
    installations.append(None)
    fake_builds.append((Status.SUCCESS, []))
    dialog.start.click()
    wait(lambda: not fake_builds and not window.workspace.is_building)
    assert not dialog.isVisible()
    assert window.pdf.has_pdf()


def test_the_offer_at_the_start_is_not_repeated_after_a_refusal(
    start: Callable[[], MainWindow],
    tools: dict[str, Toolchain],
    project: Path,
    wait: Callable[..., None],
) -> None:
    first = start()
    first.workspace.find_toolchain()
    wait(lambda: first._tex is not None)
    first._tex.later.click()
    assert not first._tex.isVisible()
    second = start()
    second.workspace.find_toolchain()
    wait(lambda: second.workspace.has_searched_tools)
    assert second._tex is None
    first.workspace.find_toolchain()
    QTest.qWait(50)
    assert not first._tex.isVisible()
    second.open_path(project)
    second.compile()
    wait(lambda: second._tex is not None and second._tex.isVisible())


def test_the_offer_returns_when_the_program_ends_without_an_answer(
    start: Callable[[], MainWindow], tools: dict[str, Toolchain], wait: Callable[..., None]
) -> None:
    first = start()
    first.workspace.find_toolchain()
    wait(lambda: first._tex is not None)
    QApplication.closeAllWindows()
    assert not first._tex.isVisible()
    second = start()
    second.workspace.find_toolchain()
    wait(lambda: second._tex is not None)


def test_quitting_stops_the_installation(
    window: MainWindow, installations: list[Exception | None], monkeypatch: pytest.MonkeyPatch
) -> None:
    window._offer_tex(compiles=False)
    window._tex.start.click()
    answers = [False, True]
    monkeypatch.setattr("vulpetex.ui.mainwindow.confirm", lambda *_: answers.pop(0))
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted()
    assert window._tex.is_busy
    event = QCloseEvent()
    window.closeEvent(event)
    assert event.isAccepted()
    assert not window._tex.is_busy
    assert not window._tex._thread.is_alive()


def test_closing_the_project_during_a_build_ignores_its_result(
    window: MainWindow, fake_builds: list[object], project: Path, wait: Callable[..., None]
) -> None:
    fake_builds.append((Status.SUCCESS, []))
    window.compile()
    window.close_project()
    window.open_path(project)
    QTest.qWait(50)
    assert not window.workspace.is_building
    assert window.workspace.last_result is None
    assert window.build_button.text() == "Compile"


def test_renaming_a_file_corrects_the_commands_that_use_it(
    window: MainWindow, project: Path, answer: Answers
) -> None:
    window.area.open(project / "chapters" / "one.tex")
    answer(name="first.tex")
    window.files.rename(project / "chapters" / "one.tex")
    assert (project / "chapters" / "first.tex").is_file()
    assert window.area.current().path == project / "chapters" / "first.tex"
    assert "\\input{chapters/first}" in text_of(window, "main.tex")
    assert window.workspace.document.files == [
        project / "main.tex",
        project / "chapters" / "first.tex",
    ]


def test_moving_a_folder_corrects_files_that_are_not_open(
    window: MainWindow, project: Path, answer: Answers
) -> None:
    window.area.open(project / "main.tex")
    (project / "text").mkdir()
    window.files.move(project / "chapters", project / "text")
    assert "\\input{text/chapters/one}" in text_of(window, "main.tex")
    window.files.move(project / "figures" / "plot.png", project)
    moved = (project / "text" / "chapters" / "one.tex").read_text("utf-8")
    assert "\\includegraphics{" in moved
    assert not [item for item in window.workspace.problems if item.severity is Severity.ERROR]


def test_a_name_that_exists_is_refused(
    window: MainWindow, project: Path, answer: Answers, errors: list[str]
) -> None:
    answer(name="refs.bib")
    window.files.rename(project / "main.tex")
    assert errors
    assert (project / "main.tex").is_file()


def test_creating_a_file_opens_it(window: MainWindow, project: Path, answer: Answers) -> None:
    answer(name="two")
    window.files.create(project / "chapters", False)
    assert window.area.current().path == project / "chapters" / "two.tex"
    answer(name="data")
    window.files.create(project, True)
    assert (project / "data").is_dir()


@pytest.mark.parametrize(
    ("typed", "name"),
    [
        ("intro", "intro.tex"),
        ("2. Method", "2. Method.tex"),
        ("v1.0", "v1.0.tex"),
        ("refs.bib", "refs.bib"),
        ("photo.jp2", "photo.jp2"),
        ("DATA.CSV", "DATA.CSV"),
        (".latexmkrc", ".latexmkrc"),
    ],
)
def test_a_name_without_extension_gets_the_usual_one(typed: str, name: str) -> None:
    assert fileactions.with_extension(typed) == name


def test_a_file_that_is_renamed_keeps_its_extension(
    window: MainWindow, project: Path, answer: Answers
) -> None:
    answer(name="2. Results")
    window.files.rename(project / "chapters" / "one.tex")
    assert (project / "chapters" / "2. Results.tex").is_file()
    answer(name="text.v2")
    window.files.rename(project / "chapters")
    assert (project / "text.v2" / "2. Results.tex").is_file()


def test_names_with_an_ampersand_are_shown(
    start: Callable[[], MainWindow], project: Path, answer: Answers
) -> None:
    folder = project.rename(project.with_name("R&D"))
    window = start()
    window.open_path(folder)
    answer(name="a&b")
    window.files.create(folder, False)
    assert window.area.tabs.tabText(1) == "a&&b.tex"
    window._fill_recent()
    assert window.recent.actions()[0].text() == "R&&D"


def test_one_click_opens_only_texts(
    window: MainWindow, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = []
    monkeypatch.setattr(window, "open_file", None)
    window.files_panel.opened.disconnect()
    window.files_panel.opened.connect(opened.append)
    tree = window.files_panel.tree
    for path in (project / "figures" / "plot.png", project / "refs.bib"):
        window.files_panel.select(path)
        tree.itemClicked.emit(tree.currentItem(), 0)
    assert opened == [project / "refs.bib"]
    window.files_panel.select(project / "figures" / "plot.png")
    tree.itemActivated.emit(tree.currentItem(), 0)
    assert opened[1:] == [project / "figures" / "plot.png"]


def test_deleting_sends_to_the_trash_and_closes_the_tab(
    window: MainWindow, project: Path, answer: Answers, monkeypatch: pytest.MonkeyPatch
) -> None:
    chapter = project / "chapters" / "one.tex"
    window.area.open(chapter)

    def trash(path: Path) -> bool:
        path.unlink()
        return True

    monkeypatch.setattr(fileactions, "move_to_trash", trash)
    answer(confirms=False)
    window.files.delete(chapter)
    assert chapter.exists()
    answer(confirms=True)
    window.files.delete(chapter)
    assert not chapter.exists()
    assert window.area.find(chapter) is None


def test_only_generated_files_are_cleaned(
    window: MainWindow, project: Path, answer: Answers
) -> None:
    build = project / "build"
    build.mkdir()
    for name in ("main.aux", "main.log", "main.pdf"):
        (build / name).write_text("x")
    answer(confirms=True)
    window.files.clean()
    assert not (build / "main.aux").exists()
    assert (project / "refs.bib").exists()
    assert (project / "main.tex").exists()


def test_a_zip_round_trip_keeps_the_sources(
    window: MainWindow, project: Path, answer: Answers, tmp_path: Path
) -> None:
    target = tmp_path / "out.zip"
    answer(files=(target,))
    window.files.export_zip()
    assert "main.tex" in " ".join(zipfile.ZipFile(target).namelist())
    answer(name="copy", files=(target, tmp_path))
    window.files.import_zip()
    assert window.workspace.project.folder == (tmp_path / "copy").resolve()
    assert (tmp_path / "copy" / "chapters" / "one.tex").read_text("utf-8") == CHAPTER


def test_a_symbol_is_inserted_once_where_one_click_opens_files(
    window: MainWindow, wait: Callable[..., None]
) -> None:
    class OneClick(QProxyStyle):
        def styleHint(self, hint: QStyle.StyleHint, *others: object) -> int:
            if hint == QStyle.StyleHint.SH_ItemView_ActivateItemOnSingleClick:
                return 1
            return super().styleHint(hint, *others)

    chosen = []
    panel, style = window.symbols, OneClick()
    panel.chosen.connect(lambda symbol: chosen.append(symbol.command))
    window.show_side_panel(4)
    panel.grid.setStyle(style)
    place = panel.grid.visualItemRect(panel.grid.item(1)).center()
    QTest.mouseClick(panel.grid.viewport(), Qt.MouseButton.LeftButton, pos=place)
    assert chosen == ["\\beta"]
    window.activateWindow()
    panel.grid.setFocus()
    wait(panel.grid.hasFocus)
    QTest.keyClick(panel.grid, Qt.Key.Key_Return)
    assert chosen == ["\\beta"] * 2
    panel.grid.setStyle(None)


def test_a_symbol_gets_dollar_signs_outside_formulas(window: MainWindow) -> None:
    put_cursor(window, 7)
    window.insert.symbol(Symbol("\\alpha", "α"))
    assert "$\\alpha$Text" in text_of(window)
    window.insert.snippet("$‹1›$‹0›")
    window.insert.symbol(Symbol("\\beta", "β"))
    assert "$\\beta $" in text_of(window)


def test_a_missing_package_is_added_on_request(window: MainWindow) -> None:
    put_cursor(window, 7)
    window.insert.environment("align")
    assert "\\begin{align}" in text_of(window)
    click_notice(window, "Add to the preamble")
    lines = text_of(window).split("\n")
    assert lines[1:3] == ["\\usepackage{graphicx}", "\\usepackage{amsmath}"]
    window.insert.need_package("amsmath")
    assert window.area.tabs.currentWidget().notice is None


def test_a_dropped_image_is_copied_and_inserted(
    window: MainWindow, project: Path, tmp_path: Path
) -> None:
    source = tmp_path / "Minha Foto (1).PNG"
    QImage(str(project / "figures" / "plot.png")).save(str(source), "PNG")
    put_cursor(window, 8)
    window.insert.images([source])
    assert (project / "figures" / "minha-foto-1.png").is_file()
    assert "\\includegraphics[width=0.8\\linewidth]{minha-foto-1.png}" in text_of(window)
    window.insert.images([QImage(str(source))])
    assert len(list((project / "figures").glob("image-*.png"))) == 1


def test_files_are_inserted_with_the_command_they_need(window: MainWindow, project: Path) -> None:
    put_cursor(window, 8)
    window.insert.file(project / "chapters" / "one.tex")
    assert text_of(window).count("\\input{chapters/one}") == 2


def test_citing_joins_the_citation_at_the_cursor(window: MainWindow) -> None:
    put_cursor(window, 7, 1)
    window.insert.cite("knuth")
    window.insert.cite("lamport")
    assert text_of(window).split("\n")[6].startswith("\\cite{knuth, lamport}")


def accept_with(monkeypatch: pytest.MonkeyPatch, dialog: type, fill: Callable) -> None:
    """Fill the next dialog of a class and press its main button."""

    def run(self: QDialog) -> int:
        fill(self)
        self.accept()
        assert self.result() == QDialog.DialogCode.Accepted, self.error.text()
        return self.result()

    monkeypatch.setattr(dialog, "exec", run)


def fill_book(dialog: dialogs.EntryDialog) -> None:
    dialog.kind.setCurrentIndex(dialog.kind.findData("book"))
    for name, value in (
        ("author", "Lamport, Leslie"),
        ("title", "LaTeX"),
        ("year", "1994"),
        ("publisher", "Addison-Wesley"),
    ):
        dialog.fields[name].setText(value)
    assert dialog.key.text() == "lamport1994"
    dialog.key.setText("lamport")


def test_a_reference_is_added_to_the_database(
    window: MainWindow, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    accept_with(monkeypatch, dialogs.EntryDialog, fill_book)
    window.insert.add_reference()
    assert "@book{lamport," in (project / "refs.bib").read_text("utf-8")
    assert set(window.workspace.document.entries) == {"knuth", "lamport"}


@pytest.mark.parametrize(("code", "name"), [("en", "references"), ("pt_BR", "referencias")])
def test_the_first_reference_creates_the_database(
    start: Callable[[], MainWindow],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    code: str,
    name: str,
) -> None:
    i18n.set_language(code)
    folder = tmp_path / "new"
    folder.mkdir()
    (folder / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\nText\n\\end{document}\n", encoding="utf-8"
    )
    window = start()
    window.open_path(folder)
    accept_with(monkeypatch, dialogs.EntryDialog, fill_book)
    window.insert.add_reference()
    assert "@book{lamport," in (folder / f"{name}.bib").read_text("utf-8")
    source = window.area.find(folder.resolve() / "main.tex").source()
    assert source.endswith(
        f"Text\n\\bibliographystyle{{plain}}\n\\bibliography{{{name}}}\n\n\\end{{document}}\n"
    )
    assert set(window.workspace.document.entries) == {"lamport"}


@pytest.mark.parametrize("pastes", [False, True])
def test_enter_inserts_the_table_from_its_caption(window: MainWindow, pastes: bool) -> None:
    dialog = dialogs.TableDialog(window)
    dialog.show()
    assert QTest.qWaitForWindowActive(dialog)
    if pastes:
        QApplication.clipboard().setText("Year\tTotal\n2025\t7")
        paste = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Paste cells")
        QTest.mouseClick(paste, Qt.MouseButton.LeftButton)
    QTest.mouseClick(dialog.caption, Qt.MouseButton.LeftButton)
    QTest.keyClicks(dialog.caption, "Totals")
    QTest.keyClick(dialog.caption, Qt.Key.Key_Return)
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert "\\caption{Totals}" in dialog.source()
    assert ("2025 & 7" in dialog.source()) == pastes


def test_changing_the_key_of_a_reference_corrects_the_citations(
    window: MainWindow, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    accept_with(monkeypatch, dialogs.EntryDialog, lambda dialog: dialog.key.setText("knuth84"))
    window.insert.edit_reference("knuth")
    assert "\\cite{knuth84}" in text_of(window, "main.tex")
    assert "\\cite{knuth84}" in (project / "chapters" / "one.tex").read_text("utf-8")
    assert (project / "refs.bib").read_text("utf-8").startswith("@book{knuth84,")


def test_a_label_is_renamed_everywhere(
    window: MainWindow, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_k: ("sec:intro", True))
    window.insert.rename("label", "sec:start")
    assert "\\label{sec:intro}" in text_of(window, "main.tex")
    assert "\\ref{sec:intro}" in (project / "chapters" / "one.tex").read_text("utf-8")


@pytest.mark.parametrize("name", ["with space", "a,b", "sec:start2"])
def test_a_bad_or_repeated_label_is_refused(
    window: MainWindow, errors: list[str], monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    editor = window.area.current()
    editor.replace_all_text(editor.source().replace("Text with", "\\label{sec:start2} Text"))
    editor.settle_now()
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_k: (name, True))
    window.insert.rename("label", "sec:start")
    assert errors
    assert "\\label{sec:start}" in text_of(window)


def test_definitions_are_opened(window: MainWindow, project: Path) -> None:
    window.area.open(project / "chapters" / "one.tex")
    window.go_to_definition("ref", "sec:start")
    assert window.area.current().path == project / "main.tex"
    assert window.area.current().position()[0] == 6
    window.go_to_definition("cite", "knuth")
    assert window.area.current().path == project / "refs.bib"
    window.go_to_definition("input", "chapters/one")
    assert window.area.current().path == project / "chapters" / "one.tex"
    window.go_to_definition("ref", "unknown")
    assert "unknown" in window.state.text()


def test_an_image_is_found_as_latex_finds_it(
    window: MainWindow, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = []
    monkeypatch.setattr(desktop, "open_path", opened.append)
    window.go_to_definition("includegraphics", "plot")
    window.go_to_definition("includegraphics", "plot.png")
    assert opened == [project / "figures" / "plot.png"] * 2


def test_replacing_in_files_changes_open_and_closed_ones(
    window: MainWindow, project: Path, answer: Answers, wait: Callable[..., None]
) -> None:
    window.show_side_panel(2)
    window.search_panel.open("knuth")
    wait(lambda: window.search_panel.tree.topLevelItemCount() == 3)
    window.search_panel.new.setText("donald")
    answer(confirms=True)
    window.search_panel.replace.click()
    assert "\\cite{donald}" in text_of(window, "main.tex")
    assert "\\cite{donald}" in (project / "chapters" / "one.tex").read_text("utf-8")


def test_unsaved_changes_can_cancel_the_exit(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    QTest.keyClicks(window.area.current(), "x")
    monkeypatch.setattr(editorarea.EditorArea, "_ask_to_save", lambda *_: None)
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted()
    assert window.area.tabs.count() == 1
    assert window.area.tabs.tabText(0).endswith("•")


def test_the_layout_of_the_window_is_remembered(
    start: Callable[[], MainWindow], window: MainWindow, project: Path
) -> None:
    window.show_side_panel(3)
    window.pdf_action.trigger()
    window.bottom_action.trigger()
    window.close()
    again = start()
    again.open_path(project)
    assert again.side.currentIndex() == 3
    assert not again.pdf.isVisible()
    assert again.bottom.isVisible()


def test_a_damaged_layout_is_ignored(start: Callable[[], MainWindow], home: Path) -> None:
    personal = settings.load()
    personal.window = {"geometry": "%%%", "columns": 3, "side": "x", "bottom": "yes", "pdf": None}
    settings.save(personal)
    window = start()
    assert window.side.currentIndex() == 0


def test_the_theme_changes_at_once(window: MainWindow) -> None:
    window.set_theme("dark")
    try:
        assert theme.current() is theme.DARK
        assert settings.load().theme == "dark"
    finally:
        window.set_theme("light")
    assert theme.current() is theme.LIGHT


def test_the_settings_dialog_applies_at_once(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fill(dialog: dialogs.SettingsDialog) -> None:
        dialog.font_size.setValue(15)
        dialog.word_wrap.setChecked(False)
        dialog.author.setText("Ana")

    accept_with(monkeypatch, dialogs.SettingsDialog, fill)
    window.open_settings()
    assert window.area.current().font().pointSize() == 15
    assert settings.load().author == "Ana"


def test_trust_is_kept_out_of_the_project(
    window: MainWindow, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    accept_with(
        monkeypatch, dialogs.ProjectDialog, lambda dialog: dialog.trusted.setChecked(True)
    )
    window.open_project_settings()
    assert settings.load().is_trusted(project)
    stored = "".join(path.read_text("utf-8") for path in project.glob("*.json"))
    assert "trust" not in stored


def test_the_engine_is_stored_with_the_project(window: MainWindow, project: Path) -> None:
    window._fill_engines()
    next(item for item in window.engines.actions() if item.text() == "XeLaTeX").trigger()
    assert window.engine.text() == "XeLaTeX"
    window.close_project()
    window.open_path(project)
    assert window.engine.text() == "XeLaTeX"


def test_a_folder_dropped_on_the_window_opens(
    start: Callable[[], MainWindow], project: Path, wait: Callable[..., None]
) -> None:
    window = start()
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(project))])
    copy, left, none = (
        Qt.DropAction.CopyAction,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    window.dropEvent(QDropEvent(QPointF(5, 5), copy, data, left, none))
    wait(lambda: window.workspace.project is not None)
    assert window.workspace.project.folder == project


def test_programs_of_a_project_are_not_started(
    window: MainWindow, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = []
    monkeypatch.setattr(desktop, "_open", lambda url: opened.append(url.toLocalFile()))
    monkeypatch.setattr(desktop, "reveal", lambda path: opened.append(f"folder of {path.name}"))
    for name in ("run.bat", "tool.exe", "data.pdf"):
        (project / name).write_text("x")
        window.open_file(project / name)
    assert opened == ["folder of run.bat", "folder of tool.exe", (project / "data.pdf").as_posix()]


def test_only_web_and_mail_addresses_are_opened(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = []
    monkeypatch.setattr(desktop, "_open", lambda url: opened.append(url.scheme()))
    for address in ("https://a.org", "file:///etc/passwd", "javascript:alert(1)", "mailto:a@b.c"):
        window.pdf.view.link_activated.emit(QUrl(address))
    assert opened == ["https", "mailto"]
    about = dialogs.AboutDialog(window, Toolchain())
    next(item for item in about.findChildren(QLabel) if "href" in item.text()).linkActivated.emit(
        dialogs.HOMEPAGE
    )
    assert opened == ["https", "mailto", "https"]


def test_statistics_count_the_document(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = []
    monkeypatch.setattr(dialogs.StatisticsDialog, "exec", lambda self: rows.append(self))
    window._show_statistics()
    assert rows


def test_every_action_has_a_unique_shortcut(window: MainWindow) -> None:
    seen: dict[str, str] = {}
    for action in window.findChildren(type(window.build_action)):
        for keys in action.shortcuts():
            text = keys.toString()
            assert text not in seen, f"{text}: {seen[text]} and {action.text()}"
            seen[text] = action.text()


def test_errors_of_the_program_are_kept_and_shown_once(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown = []
    monkeypatch.setattr(failures, "show_error", lambda _parent, text: shown.append(text))
    handler = failures.Failures(window)
    for _ in range(2):
        try:
            raise ValueError("broken")
        except ValueError:
            handler.handle(*sys.exc_info())
    QApplication.processEvents()
    assert len(shown) == 1
    assert "ValueError: broken" in shown[0]
    assert str(failures.log_path()) in shown[0]
    assert failures.log_path().read_text("utf-8").count("test_errors_of_the_program") == 2


def test_file_dialogs_do_not_start_in_the_folder_of_the_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program, documents = tmp_path / "Vulpetex", tmp_path / "Documents"
    program.mkdir()
    documents.mkdir()
    monkeypatch.setattr(app.QStandardPaths, "writableLocation", lambda _kind: str(documents))
    monkeypatch.setattr(sys, "executable", str(program / "Vulpetex.exe"))
    monkeypatch.chdir(program)
    app._leave_program_folder()
    assert Path.cwd() == documents.resolve()
    monkeypatch.chdir(tmp_path)
    app._leave_program_folder()
    assert Path.cwd() == tmp_path.resolve()


def test_long_names_of_templates_take_two_lines(window: MainWindow) -> None:
    metrics = window.fontMetrics()
    width = metrics.horizontalAdvance("Trabalho acadêmico")
    assert in_two_lines("Artigo", metrics, width) == "Artigo"
    assert in_two_lines("Trabalho acadêmico (ABNT)", metrics, width) == "Trabalho acadêmico\n(ABNT)"
    first, second = in_two_lines("Trabalho acadêmico " + "muito " * 9, metrics, width).split("\n")
    assert first == "Trabalho acadêmico"
    assert second.endswith("…")


def test_the_wheel_moves_one_step_at_a_time() -> None:
    wheel = WheelSteps()
    assert [wheel.add(40) for _ in range(4)] == [0, 0, 1, 0]
    assert [wheel.add(-120), wheel.add(-240), wheel.add(60), wheel.add(60)] == [-1, -2, 0, 1]
