"""The panel with the structure of the document: headings, figures, labels and notes."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

from ..i18n import tr
from ..index import Document, Place
from . import theme
from .widgets import ComboBox, Panel

_PLACE = Qt.ItemDataRole.UserRole
_ICONS = {"figure": "image", "table": "table", "wrapfigure": "image", "wraptable": "table"}


class OutlinePanel(Panel):
    opened = Signal(object, int)

    def __init__(self) -> None:
        super().__init__(tr("Structure"))
        self.choice = ComboBox()
        self.choice.setAccessibleName(tr("What to show"))
        views = (
            (tr("Sections"), self._sections),
            (tr("Figures and tables"), self._floats),
            (tr("Labels"), self._labels),
            (tr("Notes and pending items"), self._notes),
        )
        self._views = [fill for _, fill in views]
        for text, _ in views:
            self.choice.addItem(text)
        self.choice.currentIndexChanged.connect(self._fill)
        self.add_padded(self.choice)
        self.tree = QTreeWidget()
        self.tree.setObjectName("side")
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setIndentation(14)
        self.tree.itemActivated.connect(self._activated)
        self.tree.itemClicked.connect(self._activated)
        self.body.addWidget(self.tree, 1)
        self._document: Document | None = None
        self._shown: tuple = ()

    def show_document(self, document: Document | None) -> None:
        self._document = document
        self._fill()

    def refresh_theme(self) -> None:
        self._shown = ()
        self._fill()

    def _fill(self) -> None:
        """Rebuild the tree only when its content changed, so it does not lose its state."""
        rows = self._views[self.choice.currentIndex()](self._document) if self._document else []
        shown = (self.choice.currentIndex(), tuple(rows))
        if shown == self._shown:
            return
        self._shown = shown
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        parents: list[tuple[int, QTreeWidgetItem]] = []
        for level, text, icon, place in rows:
            while parents and parents[-1][0] >= level:
                parents.pop()
            parent = parents[-1][1] if parents else self.tree.invisibleRootItem()
            item = QTreeWidgetItem(parent, [text])
            item.setData(0, _PLACE, place)
            item.setToolTip(0, f"{place.path.name}:{place.line}")
            if icon:
                item.setIcon(0, theme.icon(icon, theme.current().muted))
            parents.append((level, item))
        if not rows:
            empty = QTreeWidgetItem(self.tree, [tr("Nothing to show yet.")])
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
        self.tree.expandAll()
        self.tree.setUpdatesEnabled(True)

    @staticmethod
    def _sections(document: Document) -> list[tuple[int, str, str, Place]]:
        rows = []
        for item in document.outline:
            icon = "file" if item.kind == "file" else ""
            rows.append((item.level, item.title or tr("(no title)"), icon, item.place))
        return rows

    @staticmethod
    def _floats(document: Document) -> list[tuple[int, str, str, Place]]:
        rows = []
        for item, path in document.floats:
            text = item.caption or item.label or tr("(no caption)")
            icon = _ICONS.get(item.kind.rstrip("*"), "file-code")
            rows.append((0, text, icon, Place(path, item.line)))
        return rows

    @staticmethod
    def _labels(document: Document) -> list[tuple[int, str, str, Place]]:
        return [(0, name, "tag", places[0]) for name, places in document.labels.items()]

    @staticmethod
    def _notes(document: Document) -> list[tuple[int, str, str, Place]]:
        return [
            (0, note.text, "sticky-note", Place(path, note.line)) for note, path in document.notes
        ]

    def _activated(self, item: QTreeWidgetItem) -> None:
        place = item.data(0, _PLACE)
        if place is not None:
            self.opened.emit(place.path, place.line)

    def follow(self, path: Path, line: int) -> None:
        """Select the section that contains the cursor."""
        if self.choice.currentIndex() or self._document is None or not self._shown:
            return
        best = None
        for item in self._all_items():
            place = item.data(0, _PLACE)
            if place is not None and place.path == path and place.line <= line:
                best = item
        if best is not None and best is not self.tree.currentItem():
            self.tree.setCurrentItem(best)

    def _all_items(self) -> list[QTreeWidgetItem]:
        found: list[QTreeWidgetItem] = []
        waiting = [self.tree.topLevelItem(n) for n in range(self.tree.topLevelItemCount())]
        while waiting:
            item = waiting.pop(0)
            found.append(item)
            waiting = [item.child(n) for n in range(item.childCount())] + waiting
        return found
