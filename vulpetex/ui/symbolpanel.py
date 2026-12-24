"""The panel with mathematical symbols, which are inserted with a click."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import QListView, QListWidget, QListWidgetItem

from ..i18n import tr
from ..symbols import CATEGORIES, Symbol
from .widgets import ComboBox, Panel, search_field

_SYMBOL = Qt.ItemDataRole.UserRole


class SymbolsPanel(Panel):
    chosen = Signal(object)

    def __init__(self) -> None:
        super().__init__(tr("Symbols"))
        self.field = search_field(tr("Search by name"), self._filter)
        self.add_padded(self.field)
        self.choice = ComboBox()
        self.choice.setAccessibleName(tr("Category"))
        for name, _ in CATEGORIES:
            self.choice.addItem(tr(name))
        self.choice.currentIndexChanged.connect(self._filter)
        self.add_padded(self.choice)
        self.grid = QListWidget()
        self.grid.setObjectName("side")
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setGridSize(QSize(42, 40))
        font = QFont(self.grid.font())
        font.setPointSize(font.pointSize() + 5)
        self.grid.setFont(font)
        self.grid.itemClicked.connect(self._choose)
        enter = QShortcut(self.grid)
        enter.setKeys([QKeySequence(Qt.Key.Key_Return), QKeySequence(Qt.Key.Key_Enter)])
        enter.setContext(Qt.ShortcutContext.WidgetShortcut)
        enter.activated.connect(lambda: self._choose(self.grid.currentItem()))
        self.body.addWidget(self.grid, 1)
        self._filter()

    def _filter(self, _change: object = None) -> None:
        wanted = self.field.text().strip().lower().lstrip("\\")
        self.choice.setEnabled(not wanted)
        if wanted:
            found = [
                symbol
                for _, symbols in CATEGORIES
                for symbol in symbols
                if wanted in symbol.command.lower() or wanted == symbol.character
            ]
        else:
            found = list(CATEGORIES[self.choice.currentIndex()][1])
        self.grid.clear()
        for symbol in found:
            self.grid.addItem(self._item(symbol))

    @staticmethod
    def _item(symbol: Symbol) -> QListWidgetItem:
        item = QListWidgetItem(symbol.character)
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        item.setData(_SYMBOL, symbol)
        tip = symbol.command
        if symbol.package:
            tip += "\n" + tr("Needs the package {name}", name=symbol.package)
        item.setToolTip(tip)
        item.setData(Qt.ItemDataRole.AccessibleTextRole, symbol.command)
        return item

    def _choose(self, item: QListWidgetItem | None) -> None:
        if item is not None:
            self.chosen.emit(item.data(_SYMBOL))
