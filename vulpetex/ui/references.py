"""The panel with the bibliography: search, cite, add and edit references."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QMenu

from ..bibtex import Entry
from ..i18n import tr
from ..index import Document
from ..search import folded
from .widgets import DIMMED, SUBTITLE, Panel, TwoLineDelegate, button, label, search_field

_KEY = Qt.ItemDataRole.UserRole


class ReferencesPanel(Panel):
    """Double click cites the reference at the cursor; the menu has the other actions."""

    cited = Signal(str)
    opened = Signal(str)
    edit_requested = Signal(str)
    add_requested = Signal()
    rename_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__(tr("References"))
        self.head.addWidget(button("plus", tr("Add a reference"), self.add_requested.emit))
        self.field = search_field(tr("Search by author, title or key"), self._filter)
        self.add_padded(self.field)
        self.list = QListWidget()
        self.list.setObjectName("side")
        self.list.setItemDelegate(TwoLineDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._open_menu)
        self.list.itemDoubleClicked.connect(lambda item: self.cited.emit(item.data(_KEY)))
        self.body.addWidget(self.list, 1)
        self.empty = label("", "muted", wraps=True)
        self.empty.setContentsMargins(12, 4, 12, 12)
        self.body.addWidget(self.empty)
        self._entries: list[tuple[Entry, bool]] = []

    def show_document(self, document: Document | None) -> None:
        cited = {mention.name for mention, _ in document.citations} if document else set()
        entries = document.entries.values() if document else ()
        found = [(entry, entry.key in cited or "*" in cited) for entry, _ in entries]
        if found != self._entries or not self.list.count():
            self._entries = found
            self._filter()

    def _filter(self, _text: str = "") -> None:
        words = folded(self.field.text()).split()
        chosen = self.list.currentItem().data(_KEY) if self.list.currentItem() else None
        self.list.clear()
        for entry, is_cited in self._entries:
            head = f"{entry.authors or entry.key} ({entry.year})" if entry.year else entry.authors
            searched = folded(f"{entry.key} {head} {entry.title} {entry.plain('author')}")
            if not all(word in searched for word in words):
                continue
            item = QListWidgetItem(entry.title or entry.key)
            item.setData(SUBTITLE, f"{head or entry.key} · {entry.key}")
            item.setData(_KEY, entry.key)
            item.setData(DIMMED, not is_cited)
            state = "" if is_cited else "\n" + tr("Not cited in the document")
            item.setToolTip(f"{entry.title}\n{entry.plain('author')}\n{entry.key}{state}")
            self.list.addItem(item)
            if entry.key == chosen:
                self.list.setCurrentItem(item)
        if not self._entries:
            self.empty.setText(tr("The document has no references yet. Add the first one with +."))
        self.empty.setVisible(not self._entries)

    def _open_menu(self, point: QPoint) -> None:
        item = self.list.itemAt(point)
        if item is None:
            return
        key = item.data(_KEY)
        menu = QMenu(self)
        menu.addAction(tr("Cite"), lambda: self.cited.emit(key))
        menu.addAction(tr("Edit…"), lambda: self.edit_requested.emit(key))
        menu.addAction(tr("Rename “{name}”…", name=key), lambda: self.rename_requested.emit(key))
        menu.addAction(tr("Open in the .bib file"), lambda: self.opened.emit(key))
        menu.exec(self.list.viewport().mapToGlobal(point))
        menu.deleteLater()
