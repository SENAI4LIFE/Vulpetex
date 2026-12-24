"""The quick list: type a few letters to run a command or open a file."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtGui import QAction, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMenuBar,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..search import folded
from .widgets import SUBTITLE, TwoLineDelegate

MAX_SHOWN = 80


@dataclass(frozen=True)
class Choice:
    title: str
    subtitle: str
    run: Callable[[], object]
    icon: QIcon | None = None


def rank(wanted: str, title: str) -> int | None:
    """Return how well ``title`` matches, lower being better, or ``None`` when it does not.

    Every word must appear; when they do not, the letters must at least appear in order.
    """
    title, wanted = folded(title), folded(wanted).strip()
    if not wanted:
        return 0
    words = wanted.split()
    if all(word in title for word in words):
        return 0 if title.startswith(wanted) else 1 + title.index(words[0])
    position = -1
    for letter in wanted.replace(" ", ""):
        position = title.find(letter, position + 1)
        if position < 0:
            return None
    return 500 + position


def menu_choices(bar: QMenuBar) -> list[Choice]:
    """Return one choice for each enabled action of the menus."""
    found: list[Choice] = []

    def visit(menu: QMenu, path: str) -> None:
        for action in menu.actions():
            if action.isSeparator() or not action.isEnabled() or not action.isVisible():
                continue
            text = _plain(action.text())
            if inner := action.menu():
                visit(inner, f"{path} › {text}")
                continue
            keys = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
            details = path + (f"  ·  {keys}" if keys else "")
            found.append(Choice(text, details, action.trigger, action.icon()))

    for action in bar.actions():
        if menu := action.menu():
            visit(menu, _plain(action.text()))
    return found


def _plain(text: str) -> str:
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&").rstrip("…")


class Palette(QDialog):
    def __init__(self, parent: QWidget, hint: str, choices: Sequence[Choice]) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self._choices = choices
        self.field = QLineEdit()
        self.field.setPlaceholderText(hint)
        self.field.setAccessibleName(hint)
        self.field.textChanged.connect(self._filter)
        self.field.installEventFilter(self)
        self.list = QListWidget()
        self.list.setItemDelegate(TwoLineDelegate(self.list))
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setMouseTracking(True)
        self.list.itemClicked.connect(self._run)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addWidget(self.field)
        layout.addWidget(self.list, 1)
        self.resize(min(620, parent.width() - 40), min(430, parent.height() - 60))
        corner = QPoint((parent.width() - self.width()) // 2, 46)
        self.move(parent.mapToGlobal(corner))
        self._filter("")
        self.field.setFocus()

    def _filter(self, text: str) -> None:
        ranked = [
            (score, number, choice)
            for number, choice in enumerate(self._choices)
            if (score := rank(text, choice.title)) is not None
        ]
        ranked.sort(key=lambda item: item[:2])
        self.list.clear()
        for _, _, choice in ranked[:MAX_SHOWN]:
            item = QListWidgetItem(choice.title)
            item.setData(SUBTITLE, choice.subtitle)
            item.setData(Qt.ItemDataRole.UserRole, choice)
            if choice.icon is not None and not choice.icon.isNull():
                item.setIcon(choice.icon)
            self.list.addItem(item)
        if not ranked:
            empty = QListWidgetItem(tr("No results"))
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(empty)
        self.list.setCurrentRow(0)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Move in the list with the arrows while the field keeps the focus."""
        if watched is self.field and event.type() == QEvent.Type.KeyPress:
            steps = {
                Qt.Key.Key_Down: 1,
                Qt.Key.Key_Up: -1,
                Qt.Key.Key_PageDown: 8,
                Qt.Key.Key_PageUp: -8,
            }
            if event.key() in steps:
                row = self.list.currentRow() + steps[event.key()]
                self.list.setCurrentRow(max(0, min(row, self.list.count() - 1)))
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._run(self.list.currentItem())
                return True
        return super().eventFilter(watched, event)

    def _run(self, item: QListWidgetItem | None) -> None:
        choice: Choice | None = item.data(Qt.ItemDataRole.UserRole) if item else None
        if choice is not None:
            self.accept()
            choice.run()


def action_text(action: QAction) -> str:
    """Return the text of an action with its shortcut, for a tooltip."""
    keys = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
    return _plain(action.text()) + (f" ({keys})" if keys else "")
