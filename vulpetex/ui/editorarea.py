"""The open files: tabs, saving, changes made by other programs and recovered text."""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QTabBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import folding, recovery
from ..completion import Context
from ..errors import DocumentError
from ..i18n import tr
from ..index import normalized
from ..refactor import Edit, apply
from ..textfile import TextFormat, read_text, write_text
from .editor import CodeEditor
from .findbar import FindBar
from .highlighter import characters
from .widgets import button, confirm, label, show_error, shown_name
from .workspace import Workspace

RECOVERY_INTERVAL_MS = 5000
CHANGE_DELAY_MS = 200


class _Page(QWidget):
    """An editor with the notices about its file above it."""

    def __init__(self, editor: CodeEditor) -> None:
        super().__init__()
        self.editor = editor
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self._layout.addWidget(editor, 1)
        self.notice: QFrame | None = None

    def show_notice(self, text: str, actions: list[tuple[str, Callable[[], object]]]) -> None:
        """Show a message with buttons; any of them also closes the message."""
        self.close_notice()
        frame = QFrame()
        frame.setObjectName("notice")
        row = QHBoxLayout(frame)
        row.setContentsMargins(12, 6, 8, 6)
        row.addWidget(label(text, wraps=True), 1)
        for name, action in actions:
            choice = QPushButton(name)
            choice.clicked.connect(self.close_notice)
            choice.clicked.connect(lambda _checked=False, run=action: run())
            row.addWidget(choice)
        self._layout.insertWidget(0, frame)
        self.notice = frame

    def close_notice(self) -> None:
        if self.notice is not None:
            self.notice.hide()
            self.notice.deleteLater()
            self.notice = None


class _TabBar(QTabBar):
    """Tabs that also close with the middle button of the mouse."""

    closed = Signal(int)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        index = self.tabAt(event.position().toPoint())
        if event.button() == Qt.MouseButton.MiddleButton and index >= 0:
            self.closed.emit(index)
        else:
            super().mouseReleaseEvent(event)


class EditorArea(QWidget):
    """``editor_added`` lets the window connect to the signals of each new editor."""

    editor_added = Signal(object)
    current_changed = Signal()
    cursor_moved = Signal()
    settled = Signal()
    saved = Signal()

    def __init__(self, workspace: Workspace) -> None:
        super().__init__()
        self.workspace = workspace
        bar = _TabBar()
        bar.closed.connect(self.close_tab)
        self.tabs = QTabWidget()
        self.tabs.setTabBar(bar)
        self.tabs.setDocumentMode(True)
        self.tabs.setMovable(True)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.find_bar = FindBar()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.find_bar)
        self._kept: dict[Path, int] = {}
        self._recovery = QTimer(self, interval=RECOVERY_INTERVAL_MS)
        self._recovery.timeout.connect(self.keep_copies)
        self._recovery.start()
        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(self._disk_changed)
        self._changed: set[str] = set()
        self._change_timer = QTimer(self, singleShot=True, interval=CHANGE_DELAY_MS)
        self._change_timer.timeout.connect(self._check_changes)
        workspace.problems_changed.connect(self.show_problems)
        workspace.speller_ready.connect(self.apply_spelling)

    def pages(self) -> list[_Page]:
        return [self.tabs.widget(index) for index in range(self.tabs.count())]

    def editors(self) -> list[CodeEditor]:
        return [page.editor for page in self.pages()]

    def current(self) -> CodeEditor | None:
        page = self.tabs.currentWidget()
        return page.editor if page is not None else None

    def find(self, path: Path) -> CodeEditor | None:
        return next((editor for editor in self.editors() if editor.path == path), None)

    def open(self, path: Path, line: int = 0, column: int = 1, length: int = 0) -> CodeEditor | None:
        """Show ``path`` in a tab, new or existing, and go to ``line`` when it is given."""
        path = normalized(path)
        editor = self.find(path)
        if editor is None:
            try:
                text, form = read_text(path)
            except DocumentError as error:
                show_error(self.window(), str(error))
                return None
            editor = self._add(path, text, form)
        self.tabs.setCurrentWidget(editor.parentWidget())
        if line:
            editor.go_to(line, column, length)
        else:
            editor.setFocus()
        return editor

    def _add(self, path: Path, text: str, form: TextFormat) -> CodeEditor:
        editor = CodeEditor(path, text, form, self.workspace.settings, lambda: Context(None, path.parent))
        editor.context = lambda: self._context(editor)
        page = _Page(editor)
        self._connect(editor)
        index = self.tabs.addTab(page, shown_name(path.name))
        self.tabs.setTabToolTip(index, str(path))
        close = button("x", tr("Close"), lambda: self.close_tab(self.tabs.indexOf(page)))
        close.setObjectName("close")
        close.setIconSize(QSize(14, 14))
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tabs.tabBar().setTabButton(index, QTabBar.ButtonPosition.RightSide, close)
        self._watcher.addPath(str(path))
        self._show_problems_in(editor)
        self._use_speller(editor)
        copy = recovery.find(path)
        if copy is not None and copy.text != text:
            when = time.strftime("%d/%m/%Y %H:%M", time.localtime(copy.saved))
            page.show_notice(
                tr("Changes that were not saved on {when} can be recovered.", when=when),
                [
                    (tr("Recover"), lambda: editor.replace_all_text(copy.text)),
                    (tr("Discard"), lambda: recovery.discard(path)),
                ],
            )
        self.editor_added.emit(editor)
        return editor

    def _connect(self, editor: CodeEditor) -> None:
        editor.modificationChanged.connect(lambda _state: self._name_tab(editor))
        editor.cursorPositionChanged.connect(self.cursor_moved)
        editor.settled.connect(lambda: self._text_settled(editor))
        editor.zoom_requested.connect(self.zoom)
        editor.word_learned.connect(self.workspace.learn)

    def _context(self, editor: CodeEditor) -> Context:
        """Return what is known about the document, with the environments open at the cursor."""
        context = self.workspace.context()
        cursor = editor.textCursor()
        text = editor.source()
        line = cursor.block().text()[: cursor.positionInBlock()]
        opened = ()
        if "\\end" in line:
            opened = folding.open_environments(text[: characters(text, cursor.position())])
        return Context(context.document, context.base, context.files, opened)

    def _text_settled(self, editor: CodeEditor) -> None:
        self.workspace.sources.set_open_text(editor.path, editor.source())
        self.settled.emit()

    def _name_tab(self, editor: CodeEditor) -> None:
        index = self.tabs.indexOf(editor.parentWidget())
        mark = " •" if editor.document().isModified() else ""
        self.tabs.setTabText(index, shown_name(editor.path.name) + mark)

    def _tab_changed(self) -> None:
        self.find_bar.attach(self.current())
        self.current_changed.emit()

    def close_tab(self, index: int) -> bool:
        """Close a tab, asking first when it has changes; return whether it was closed."""
        page = self.tabs.widget(index)
        editor = page.editor
        if editor.document().isModified():
            self.tabs.setCurrentIndex(index)
            answer = self._ask_to_save([editor])
            if answer is None or (answer and not self.save(editor)):
                return False
        self._remove(page)
        return True

    def _remove(self, page: _Page) -> None:
        editor = page.editor
        recovery.discard(editor.path)
        self._kept.pop(editor.path, None)
        self._watcher.removePath(str(editor.path))
        self.find_bar.forget(editor)
        self.tabs.removeTab(self.tabs.indexOf(page))
        self.workspace.sources.set_open_text(editor.path, None)
        page.deleteLater()
        self.settled.emit()

    def close_all(self) -> bool:
        """Close every tab, asking once about the changes; return whether it was accepted."""
        modified = [editor for editor in self.editors() if editor.document().isModified()]
        if modified:
            answer = self._ask_to_save(modified)
            if answer is None:
                return False
            if answer and not all(self.save(editor) for editor in modified):
                return False
        for page in self.pages():
            self._remove(page)
        return True

    def _ask_to_save(self, editors: list[CodeEditor]) -> bool | None:
        """Return whether to save the changes, or ``None`` when the user cancels."""
        names = ", ".join(editor.path.name for editor in editors)
        box = QMessageBox(self.window())
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("Unsaved changes"))
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(tr("Save the changes made to {names}?", names=names))
        save = box.addButton(tr("Save"), QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton(tr("Do not save"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save)
        box.exec()
        if box.clickedButton() is save:
            return True
        return False if box.clickedButton() is discard else None

    def save(self, editor: CodeEditor) -> bool:
        """Write the file; offer UTF-8 when its encoding lacks a character of the text."""
        text = editor.source()
        try:
            write_text(editor.path, text, editor.form)
        except DocumentError as error:
            if editor.form.encoding.startswith("utf-8"):
                show_error(self.window(), str(error))
                return False
            question = f"{error}\n\n" + tr("Save the file in UTF-8 instead?")
            if not confirm(self.window(), tr("Encoding"), question, tr("Save in UTF-8")):
                return False
            editor.form = TextFormat("utf-8", newline=editor.form.newline)
            return self.save(editor)
        editor.document().setModified(False)
        recovery.discard(editor.path)
        self._kept.pop(editor.path, None)
        if str(editor.path) not in self._watcher.files():
            self._watcher.addPath(str(editor.path))
        return True

    def save_current(self) -> bool:
        editor = self.current()
        if editor is None or not self.save(editor):
            return False
        self.saved.emit()
        return True

    def save_all(self) -> bool:
        """Save every modified file; return ``False`` when one of them failed."""
        for editor in self.editors():
            editor.settle_now()
            if editor.document().isModified() and not self.save(editor):
                return False
        return True

    def keep_copies(self) -> None:
        """Store the text of the files with unsaved changes, for a crash or a power cut."""
        for editor in self.editors():
            revision = editor.document().revision()
            if not editor.document().isModified() or self._kept.get(editor.path) == revision:
                continue
            try:
                recovery.keep(editor.path, editor.source())
            except DocumentError as error:
                self.workspace.failed.emit(str(error))
                return
            self._kept[editor.path] = revision

    def _disk_changed(self, path: str) -> None:
        self._changed.add(path)
        self._change_timer.start()

    def _check_changes(self) -> None:
        """Take what other programs wrote; ask when the editor also has changes."""
        paths, self._changed = self._changed, set()
        for name in paths:
            editor = self.find(Path(name))
            if editor is None:
                continue
            if Path(name).exists() and name not in self._watcher.files():
                self._watcher.addPath(name)
            try:
                text, form = read_text(Path(name))
            except DocumentError:
                editor.document().setModified(True)
                continue
            if text == editor.source():
                continue
            if not editor.document().isModified():
                self._reload(editor, text, form)
                continue
            editor.parentWidget().show_notice(
                tr("Another program changed this file."),
                [
                    (tr("Load the other version"), lambda e=editor, t=text, f=form: self._reload(e, t, f)),
                    (tr("Keep mine"), lambda: None),
                ],
            )

    @staticmethod
    def _reload(editor: CodeEditor, text: str, form: TextFormat) -> None:
        editor.replace_all_text(text)
        editor.form = form
        editor.document().setModified(False)

    @contextlib.contextmanager
    def unwatched(self) -> Iterator[None]:
        """Stop watching the open files, because Windows does not rename a watched folder."""
        if paths := self._watcher.files():
            self._watcher.removePaths(paths)
        try:
            yield
        finally:
            for editor in self.editors():
                if editor.path.exists():
                    self._watcher.addPath(str(editor.path))

    def renamed(self, old: Path, new: Path) -> None:
        """Follow a file or folder that was moved."""
        for editor in self.editors():
            if editor.path == old or editor.path.is_relative_to(old):
                recovery.discard(editor.path)
                self.workspace.sources.set_open_text(editor.path, None)
                editor.path = new / editor.path.relative_to(old) if editor.path != old else new
                self.workspace.sources.set_open_text(editor.path, editor.source())
                self._name_tab(editor)
                index = self.tabs.indexOf(editor.parentWidget())
                self.tabs.setTabToolTip(index, str(editor.path))

    def removed(self, path: Path) -> None:
        """Close the tabs of a file or folder that was deleted."""
        for page in self.pages():
            if page.editor.path == path or page.editor.path.is_relative_to(path):
                self._remove(page)

    def apply_edits(self, edits: Iterable[Edit]) -> int:
        """Apply changes to open editors, where they can be undone, and to the other files.

        Returns how many files changed; raises ``DocumentError`` when one cannot be written.
        """
        by_path: dict[Path, list[Edit]] = {}
        for edit in edits:
            by_path.setdefault(edit.path, []).append(edit)
        for path, changes in by_path.items():
            editor = self.find(path)
            if editor is not None:
                editor.replace_all_text(apply(editor.source(), changes))
                editor.settle_now()
            else:
                text, form = read_text(path)
                write_text(path, apply(text, changes), form)
        return len(by_path)

    def show_problems(self) -> None:
        for editor in self.editors():
            self._show_problems_in(editor)

    def _show_problems_in(self, editor: CodeEditor) -> None:
        editor.set_problems(
            problem
            for problem in self.workspace.problems
            if problem.path == editor.path and problem.line
        )

    def apply_spelling(self) -> None:
        for editor in self.editors():
            self._use_speller(editor)

    def _use_speller(self, editor: CodeEditor) -> None:
        speller = self.workspace.speller
        is_on = self.workspace.settings.spelling and speller.is_ready
        editor.is_misspelled = speller.is_misspelled if is_on else None
        editor.suggest = speller.suggest
        editor.refresh_spelling()

    def apply_settings(self) -> None:
        for editor in self.editors():
            editor.apply_settings()
        self.apply_spelling()

    def refresh_theme(self) -> None:
        for editor in self.editors():
            editor.refresh_theme()

    def zoom(self, step: int) -> None:
        """Change the size of the text in every editor; 0 returns to the default."""
        personal = self.workspace.settings
        size = 11 if not step else max(6, min(personal.font_size + step, 40))
        if size != personal.font_size:
            personal.font_size = size
            self.workspace.save_settings()
            for editor in self.editors():
                editor.apply_settings()
