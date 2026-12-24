"""The panel that searches and replaces text in every file of the project."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QLineEdit, QPushButton, QTreeWidget, QTreeWidgetItem

from ..errors import UsageError
from ..i18n import plural, tr
from ..latex import LineMap
from ..search import Query
from .findbar import QueryField
from .widgets import Panel, label

SEARCHED_SUFFIXES = (".tex", ".bib", ".sty", ".cls", ".ltx", ".tikz", ".txt", ".md", ".csv")
MAX_SHOWN = 2000
DELAY_MS = 250
_PLACE = Qt.ItemDataRole.UserRole


class SearchPanel(Panel):
    """``read`` returns the current text of a file, including changes not saved yet."""

    opened = Signal(object, int, int, int)
    replace_requested = Signal(object, str, list)

    def __init__(self, read: Callable[[Path], str | None]) -> None:
        super().__init__(tr("Search in the project"))
        self._read = read
        self._files: list[Path] = []
        self._describe: Callable[[Path], str] = str
        self._timer = QTimer(self, singleShot=True, interval=DELAY_MS)
        self._timer.timeout.connect(self.search)
        self.field = QueryField(tr("Search"))
        self.field.changed.connect(self._timer.start)
        self.field.text.returnPressed.connect(self.search)
        self.add_padded(self.field)
        self.new = QLineEdit()
        self.new.setPlaceholderText(tr("Replace with"))
        self.new.setAccessibleName(tr("Replace with"))
        self.replace = QPushButton(tr("Replace all"))
        self.replace.clicked.connect(self._ask_to_replace)
        self.add_padded(self.new, self.replace)
        self.summary = label("", "muted", wraps=True)
        self.add_padded(self.summary)
        self.tree = QTreeWidget()
        self.tree.setObjectName("side")
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setIndentation(12)
        self.tree.itemClicked.connect(self._activated)
        self.tree.itemActivated.connect(self._activated)
        self.body.addWidget(self.tree, 1)
        self._matched: list[Path] = []

    def set_files(self, files: Iterable[Path], describe: Callable[[Path], str]) -> None:
        self._files = [path for path in files if path.suffix.lower() in SEARCHED_SUFFIXES]
        self._describe = describe

    def open(self, text: str) -> None:
        if text and "\n" not in text:
            self.field.text.setText(text)
        self.field.text.setFocus()
        self.field.text.selectAll()

    def search(self) -> None:
        """Fill the list with the results, file by file."""
        self._timer.stop()
        self.tree.clear()
        self._matched = []
        query = self.field.query()
        total = 0
        try:
            for path in self._files if query.text else ():
                text = self._read(path) or ""
                spans = query.spans(text)
                if not spans:
                    continue
                self._matched.append(path)
                if total < MAX_SHOWN:
                    self._add(path, text, spans[: MAX_SHOWN - total])
                total += len(spans)
        except UsageError as error:
            self.summary.setText(str(error))
            self.replace.setEnabled(False)
            return
        self.replace.setEnabled(total > 0)
        self.summary.setText(self._describe_total(query, total))

    def _describe_total(self, query: Query, total: int) -> str:
        if not query.text:
            return ""
        if not total:
            return tr("No results")
        files = plural(len(self._matched), "in {count} file", "in {count} files")
        return plural(total, "{count} result", "{count} results") + " " + files

    def _add(self, path: Path, text: str, spans: list[tuple[int, int]]) -> None:
        parent = QTreeWidgetItem(self.tree, [f"{self._describe(path)} ({len(spans)})"])
        lines = LineMap(text)
        for start, end in spans:
            line = lines.line(start)
            begin = lines.start(line)
            stop = text.find("\n", begin)
            content = text[begin : stop if stop >= 0 else len(text)]
            column = start - begin
            shown = content[max(column - 24, 0) :].strip()
            item = QTreeWidgetItem(parent, [f"{line}: {shown[:160]}"])
            item.setToolTip(0, content.strip()[:400])
            item.setData(0, _PLACE, (path, line, column + 1, end - start))
        parent.setExpanded(True)

    def _activated(self, item: QTreeWidgetItem) -> None:
        if place := item.data(0, _PLACE):
            self.opened.emit(*place)

    def _ask_to_replace(self) -> None:
        self.search()
        if self._matched:
            self.replace_requested.emit(self.field.query(), self.new.text(), self._matched)
