"""The bar that finds and replaces text in the current file."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLineEdit, QPushButton, QWidget

from ..errors import UsageError
from ..i18n import tr
from ..search import Query
from .editor import CodeEditor
from .highlighter import characters
from .widgets import button, label


class QueryField(QWidget):
    """A field with the options of a search inside it."""

    changed = Signal()

    def __init__(self, hint: str) -> None:
        super().__init__()
        self.text = QLineEdit()
        self.text.setPlaceholderText(hint)
        self.text.setAccessibleName(hint)
        self.case = button("case-sensitive", tr("Match case"), checkable=True)
        self.words = button("whole-word", tr("Whole words"), checkable=True)
        self.regex = button("regex", tr("Regular expression"), checkable=True)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        row.addWidget(self.text, 1)
        for option in (self.case, self.words, self.regex):
            row.addWidget(option)
            option.toggled.connect(self.changed)
        self.text.textChanged.connect(self.changed)

    def query(self) -> Query:
        return Query(
            self.text.text(),
            is_regex=self.regex.isChecked(),
            matches_case=self.case.isChecked(),
            whole_words=self.words.isChecked(),
        )


class FindBar(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._editor: CodeEditor | None = None
        self._spans: list[tuple[int, int]] = []
        self.field = QueryField(tr("Find"))
        self.field.changed.connect(self._search_from_here)
        self.count = label("", "muted")
        self.count.setMinimumWidth(90)
        self.new = QLineEdit()
        self.new.setPlaceholderText(tr("Replace with"))
        self.new.setAccessibleName(tr("Replace with"))
        self.one = QPushButton(tr("Replace"))
        self.one.clicked.connect(self.replace_current)
        self.all = QPushButton(tr("Replace all"))
        self.all.clicked.connect(self.replace_all)
        grid = QGridLayout(self)
        grid.setContentsMargins(10, 6, 6, 6)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(5)
        moves = QHBoxLayout()
        moves.setSpacing(2)
        moves.addWidget(self.count)
        moves.addWidget(button("chevron-up", tr("Previous result"), lambda: self.step(-1)))
        moves.addWidget(button("chevron-down", tr("Next result"), lambda: self.step(1)))
        moves.addStretch(1)
        moves.addWidget(button("x", tr("Close"), self.close_bar))
        grid.addWidget(self.field, 0, 0)
        grid.addLayout(moves, 0, 1)
        grid.addWidget(self.new, 1, 0)
        changes = QHBoxLayout()
        changes.addWidget(self.one)
        changes.addWidget(self.all)
        changes.addStretch(1)
        grid.addLayout(changes, 1, 1)
        grid.setColumnStretch(0, 1)
        self.hide()

    def attach(self, editor: CodeEditor | None) -> None:
        """Work on another editor, for example after a change of tab."""
        if editor is self._editor:
            return
        if self._editor is not None:
            self._editor.set_found([])
            self._editor.settled.disconnect(self.refresh)
        self._editor = editor
        if editor is not None:
            editor.settled.connect(self.refresh)
        self.refresh()

    def forget(self, editor: CodeEditor) -> None:
        """Stop using an editor that is being closed."""
        if editor is self._editor:
            self._editor = None
            self._spans = []

    def open(self, *, replaces: bool) -> None:
        """Show the bar with the selected text, when it is a piece of one line."""
        selected = self._editor.selection() if self._editor else ""
        if selected and "\n" not in selected:
            self.field.text.setText(selected)
        for item in (self.new, self.one, self.all):
            item.setVisible(replaces)
        self.show()
        self.field.text.setFocus()
        self.field.text.selectAll()
        self.refresh()

    def close_bar(self) -> None:
        self.hide()
        if self._editor is not None:
            self._editor.set_found([])
            self._editor.setFocus()

    def refresh(self) -> None:
        """Search again without moving the cursor."""
        self._spans = []
        if self._editor is None or not self.isVisible():
            return
        try:
            self._spans = self.field.query().spans(self._editor.source())
            self.field.text.setToolTip("")
        except UsageError as error:
            self.field.text.setToolTip(str(error))
            self.count.setText(tr("Invalid"))
            self._editor.set_found([])
            return
        self._editor.set_found(self._spans)
        self._count()

    def _count(self) -> None:
        if not self._spans:
            self.count.setText(tr("No results") if self.field.text.text() else "")
            return
        selected = self._selected()
        total = len(self._spans)
        if selected in self._spans:
            number = self._spans.index(selected) + 1
            self.count.setText(tr("{number} of {total}", number=number, total=total))
        else:
            self.count.setText(tr("{total} found", total=total))

    def _selected(self) -> tuple[int, int]:
        """Return the selection as offsets in characters."""
        cursor = self._editor.textCursor()
        text = self._editor.source()
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        return characters(text, start), characters(text, end)

    def _search_from_here(self) -> None:
        """Search while the user types, staying at the first result after the cursor."""
        self.refresh()
        if self._spans:
            start = self._selected()[0]
            span = next((item for item in self._spans if item[0] >= start), self._spans[0])
            self._show(span)

    def step(self, amount: int) -> None:
        self.refresh()
        if not self._spans:
            return
        start, end = self._selected()
        if amount > 0:
            following = [item for item in self._spans if item[0] >= end and item != (start, end)]
            span = following[0] if following else self._spans[0]
        else:
            preceding = [item for item in self._spans if item[1] <= start]
            span = preceding[-1] if preceding else self._spans[-1]
        self._show(span)

    def _show(self, span: tuple[int, int]) -> None:
        self._editor.select(*span)
        self._count()

    def replace_current(self) -> None:
        """Replace the selected result and go to the next one."""
        self.refresh()
        selected = self._selected() if self._editor else (0, 0)
        if selected not in self._spans:
            self.step(1)
            return
        try:
            found = self.field.query().changes(self._editor.source(), self.new.text())
        except UsageError as error:
            self.count.setText(str(error))
            return
        self._editor.replace(*selected, next(new for *span, new in found if tuple(span) == selected))
        cursor = self._editor.textCursor()
        cursor.clearSelection()
        self._editor.setTextCursor(cursor)
        self.step(1)

    def replace_all(self) -> None:
        if self._editor is None:
            return
        try:
            text, count = self.field.query().replace(self._editor.source(), self.new.text())
        except UsageError as error:
            self.count.setText(str(error))
            return
        self._editor.replace_all_text(text)
        self.refresh()
        self.count.setText(tr("{total} replaced", total=count))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_bar()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.new.hasFocus():
                self.replace_current()
            else:
                shift = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                self.step(-1 if shift else 1)
        else:
            super().keyPressEvent(event)
