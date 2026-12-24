"""Small pieces shared by the panels and dialogs."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QModelIndex, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionButton,
    QStyleOptionViewItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from . import theme

SUBTITLE = Qt.ItemDataRole.UserRole + 20
DIMMED = Qt.ItemDataRole.UserRole + 21


class TwoLineDelegate(QStyledItemDelegate):
    """Draws the text of an item and, dimmed below it, the text in the role ``SUBTITLE``."""

    def paint(
        self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex
    ) -> None:
        colors = theme.current()
        painter.save()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor(colors.selection))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(option.rect, QColor(colors.hover))
        area = option.rect.adjusted(10, 5, -8, -5)
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if icon is not None:
            icon.paint(painter, QRect(area.left(), area.top() + 1, 18, 18))
            area.setLeft(area.left() + 28)
        metrics = QFontMetrics(option.font)
        elide = Qt.TextElideMode.ElideRight
        painter.setFont(option.font)
        painter.setPen(QColor(colors.muted if index.data(DIMMED) else colors.text))
        title = metrics.elidedText(str(index.data() or ""), elide, area.width())
        painter.drawText(area.left(), area.top() + metrics.ascent(), title)
        painter.setPen(QColor(colors.muted))
        subtitle = metrics.elidedText(str(index.data(SUBTITLE) or ""), elide, area.width())
        painter.drawText(area.left(), area.top() + metrics.height() + 2 + metrics.ascent(), subtitle)
        painter.restore()

    def sizeHint(self, option: QStyleOptionViewItem, _index: QModelIndex) -> QSize:
        return QSize(0, 2 * QFontMetrics(option.font).height() + 14)


def button(
    icon: str, tip: str, action: Callable[[], object] | None = None, *, checkable: bool = False
) -> QToolButton:
    """Return a flat button with an icon; ``tip`` also names it for screen readers."""
    result = QToolButton()
    result.setProperty("icon_name", icon)
    result.setIcon(theme.icon(icon))
    result.setIconSize(QSize(18, 18))
    result.setToolTip(tip)
    result.setAccessibleName(tip)
    result.setCheckable(checkable)
    result.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    if action is not None:
        result.clicked.connect(lambda _checked=False: action())
    return result


class ComboBox(QComboBox):
    """A combo box with the arrow of the theme, which a style sheet would remove."""

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        colors = theme.current()
        area = QRect(self.width() - 22, (self.height() - 16) // 2, 16, 16)
        color = colors.muted if self.isEnabled() else colors.disabled
        theme.icon("chevron-down", color).paint(QPainter(self), area)


class CheckBox(QCheckBox):
    """A check box with the mark of the theme, which a style sheet would remove."""

    def __init__(self, text: str, is_checked: bool) -> None:
        super().__init__(text)
        self.setChecked(is_checked)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self.isChecked():
            option = QStyleOptionButton()
            self.initStyleOption(option)
            box = QStyle.SubElement.SE_CheckBoxIndicator
            area = self.style().subElementRect(box, option, self)
            theme.icon("check", theme.current().on_accent).paint(QPainter(self), area)


class SpinBox(QSpinBox):
    """A number field with the arrows of the theme, which a style sheet would remove."""

    def __init__(self, lowest: int, highest: int, value: int) -> None:
        super().__init__()
        self.setRange(lowest, highest)
        self.setValue(value)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        color, middle = theme.current().muted, self.height() // 2
        painter = QPainter(self)
        theme.icon("chevron-up", color).paint(painter, self.width() - 19, middle - 12, 12, 12)
        theme.icon("chevron-down", color).paint(painter, self.width() - 19, middle, 12, 12)


def refresh_icons(root: QWidget) -> None:
    """Draw the icons of the buttons below ``root`` again, after a change of theme."""
    for item in root.findChildren(QToolButton):
        if name := item.property("icon_name"):
            item.setIcon(theme.icon(name))


class WheelSteps:
    """Turns the movement of the wheel into steps; a touchpad sends many small movements."""

    STEP = 120

    def __init__(self) -> None:
        self._rest = 0

    def add(self, movement: int) -> int:
        """Return how many steps are complete: positive away from the person."""
        if movement * self._rest < 0:
            self._rest = 0
        steps = int((self._rest + movement) / self.STEP)
        self._rest += movement - steps * self.STEP
        return steps


def shown_name(text: str) -> str:
    """Return ``text`` for a menu, tab or button, where ``&`` marks the letter of a shortcut."""
    return text.replace("&", "&&")


def label(text: str = "", kind: str = "", *, wraps: bool = False) -> QLabel:
    """Return a label that never reads its text as HTML; ``kind`` selects the style."""
    result = QLabel(text)
    result.setTextFormat(Qt.TextFormat.PlainText)
    result.setObjectName(kind)
    result.setWordWrap(wraps)
    return result


def line() -> QFrame:
    """Return a thin horizontal separator."""
    result = QFrame()
    result.setObjectName("line")
    result.setFixedHeight(1)
    return result


def search_field(hint: str, changed: Callable[[str], object]) -> QLineEdit:
    result = QLineEdit()
    result.setPlaceholderText(hint)
    result.setClearButtonEnabled(True)
    result.setAccessibleName(hint)
    result.textChanged.connect(changed)
    return result


def spacer() -> QWidget:
    """Return a widget that takes the free space of a toolbar."""
    result = QWidget()
    result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    return result


class Panel(QWidget):
    """A panel of the side bar: a title, its buttons and a body."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(0)
        head = QWidget()
        head.setMinimumHeight(40)
        self.head = QHBoxLayout(head)
        self.head.setContentsMargins(12, 6, 6, 4)
        self.head.setSpacing(1)
        self.title = label(title, "caption")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.head.addWidget(self.title, 1)
        self.body.addWidget(head)

    def add_padded(self, *widgets: QWidget) -> None:
        """Add widgets in one row with a margin around it."""
        row = QHBoxLayout()
        row.setContentsMargins(10, 2, 8, 6)
        for widget in widgets:
            row.addWidget(widget)
        self.body.addLayout(row)


def confirm(
    parent: QWidget, title: str, text: str, action: str, *, enter_accepts: bool = True
) -> bool:
    """Ask before something that is hard to undo; the button is named after the action.

    A question that may appear while someone types must not take the Enter key for a yes.
    """
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    accept = box.addButton(action, QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(accept if enter_accepts else cancel)
    box.exec()
    return box.clickedButton() is accept


def show_error(parent: QWidget, text: str) -> None:
    box = QMessageBox(QMessageBox.Icon.Warning, "Vulpetex", text, parent=parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.exec()
