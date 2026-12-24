"""The list of suggestions that opens below the cursor.

It is a child of the main window and never takes the focus, so typing continues in the editor,
which forwards the keys that move in the list.
"""

from __future__ import annotations

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QListView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QWidget,
)

from ..completion import Completion, Item
from . import theme

MAX_VISIBLE_ROWS = 9
MIN_WIDTH, MAX_WIDTH = 260, 620
_PADDING = 8


class _Model(QAbstractListModel):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.items: list[Item] = []

    def fill(self, items: list[Item]) -> None:
        self.beginResetModel()
        self.items = items
        self.endResetModel()

    def rowCount(self, _parent: QModelIndex | None = None) -> int:
        return len(self.items)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> object:
        if role == Qt.ItemDataRole.DisplayRole and index.isValid():
            return self.items[index.row()].label
        return None


class _Delegate(QStyledItemDelegate):
    """Draws the label in the font of the code and the detail, dimmed, on the right."""

    def paint(
        self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex
    ) -> None:
        colors = theme.current()
        item: Item = index.model().items[index.row()]
        painter.save()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor(colors.selection))
        area = option.rect.adjusted(_PADDING, 0, -_PADDING, 0)
        painter.setFont(option.font)
        painter.setPen(QColor(colors.text))
        metrics = QFontMetrics(option.font)
        width = min(metrics.horizontalAdvance(item.label), area.width())
        middle = Qt.AlignmentFlag.AlignVCenter
        label = metrics.elidedText(item.label, Qt.TextElideMode.ElideRight, area.width())
        painter.drawText(area, middle | Qt.AlignmentFlag.AlignLeft, label)
        detail = item.detail or item.package
        rest = area.adjusted(width + 2 * _PADDING, 0, 0, 0)
        if detail and rest.width() > 40:
            painter.setFont(_detail_font(self.parent()))
            painter.setPen(QColor(colors.muted))
            shown = painter.fontMetrics().elidedText(
                detail, Qt.TextElideMode.ElideRight, rest.width()
            )
            painter.drawText(rest, middle | Qt.AlignmentFlag.AlignRight, shown)
        painter.restore()

    def sizeHint(self, option: QStyleOptionViewItem, _index: QModelIndex) -> QSize:
        return QSize(0, QFontMetrics(option.font).height() + 7)


def _detail_font(widget: QWidget) -> QFont:
    """Return the font of the window with every attribute set.

    A painter completes what a font leaves open with the font of the widget, here the code font.
    """
    font = QFont(widget.window().font())
    font.setFamilies(font.families())
    font.setPointSizeF(font.pointSizeF())
    return font


class Suggestions(QListView):
    chosen = Signal(object)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setItemDelegate(_Delegate(self))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self._model = _Model(self)
        self.setModel(self._model)
        self.completion: Completion | None = None
        self.clicked.connect(lambda index: self.chosen.emit(self._model.items[index.row()]))
        self.hide()

    def open(self, completion: Completion, font: QFont, anchor: QRect) -> None:
        """Show ``completion`` next to ``anchor``, the cursor in the coordinates of the parent."""
        self.completion = completion
        self.setFont(font)
        self._model.fill(completion.items)
        self.setCurrentIndex(self._model.index(0))
        metrics, small = QFontMetrics(font), QFontMetrics(_detail_font(self))
        widest = max(
            metrics.horizontalAdvance(item.label)
            + small.horizontalAdvance((item.detail or item.package)[:60])
            for item in completion.items[:60]
        )
        width = max(MIN_WIDTH, min(widest + 5 * _PADDING + 14, MAX_WIDTH))
        rows = min(len(completion.items), MAX_VISIBLE_ROWS)
        height = rows * self.sizeHintForRow(0) + 2 * self.frameWidth() + 2
        room = self.parentWidget().rect()
        x = max(min(anchor.left() - _PADDING, room.width() - width - 4), 4)
        below = anchor.bottom() + 4
        y = below if below + height < room.height() else anchor.top() - height - 4
        self.setGeometry(QRect(QPoint(x, max(y, 0)), QSize(width, height)))
        self.show()
        self.raise_()

    def close_list(self) -> None:
        self.completion = None
        self.hide()

    def current(self) -> Item | None:
        index = self.currentIndex()
        return self._model.items[index.row()] if index.isValid() else None

    def step(self, amount: int) -> None:
        """Move the selection; one step past an end goes to the other end."""
        count = self._model.rowCount()
        row = self.currentIndex().row() + amount
        row = row % count if abs(amount) == 1 else max(0, min(row, count - 1))
        self.setCurrentIndex(self._model.index(row))

    def paintEvent(self, event: object) -> None:
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        painter.setPen(QPen(QColor(theme.current().border)))
        painter.drawRect(self.viewport().rect().adjusted(0, 0, -1, -1))
