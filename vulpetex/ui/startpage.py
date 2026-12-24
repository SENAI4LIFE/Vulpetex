"""The first screen: the projects of the user and the ways to create one."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QFontMetrics, QResizeEvent
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..library import Library, LibraryEntry, clean_tags
from ..templates import Template, available
from . import theme
from .widgets import (
    DIMMED,
    SUBTITLE,
    ComboBox,
    TwoLineDelegate,
    label,
    search_field,
    shown_name,
)

TEMPLATE_ICONS = {
    "article": "newspaper",
    "report": "files",
    "abnt": "graduation-cap",
    "presentation": "presentation",
    "book": "book",
    "exercises": "square-pen",
    "letter": "mail",
    "blank": "file",
}
CARD = QSize(150, 104)
CARD_MARGIN = 9
_FOLDER = Qt.ItemDataRole.UserRole


def in_two_lines(text: str, metrics: QFontMetrics, width: int) -> str:
    """Return ``text`` broken at a space, and cut in the second line, to fit in ``width``."""

    def fits(line: str) -> bool:
        return metrics.horizontalAdvance(line) <= width

    words = text.split()
    count = len(words)
    while count > 1 and not fits(" ".join(words[:count])):
        count -= 1
    lines = (" ".join(words[:count]), " ".join(words[count:]))
    elide = Qt.TextElideMode.ElideRight
    return "\n".join(
        line if fits(line) else metrics.elidedText(line, elide, width) for line in lines if line
    )


def describe_age(moment: float) -> str:
    """Return how long ago ``moment`` was, in days."""
    if not moment:
        return ""
    now, then = time.localtime(), time.localtime(moment)
    days = (time.mktime((*now[:3], 12, 0, 0, 0, 0, -1)) - time.mktime((*then[:3], 12, 0, 0, 0, 0, -1)))
    count = round(days / 86400)
    if count <= 0:
        return tr("today")
    if count == 1:
        return tr("yesterday")
    if count < 30:
        return tr("{count} days ago", count=count)
    return time.strftime("%d/%m/%Y", then)


class StartPage(QWidget):
    opened = Signal(object)
    create_requested = Signal(object)
    open_folder_requested = Signal()
    import_requested = Signal()

    def __init__(self, library: Library) -> None:
        super().__init__()
        self._library = library
        self._cards: list[QToolButton] = []
        inner = QWidget()
        inner.setMaximumWidth(1100)
        column = QVBoxLayout(inner)
        column.setContentsMargins(36, 30, 36, 30)
        column.setSpacing(12)
        column.addLayout(self._heading())
        column.addSpacing(6)
        column.addWidget(label(tr("New document"), "caption"))
        self._grid = QGridLayout()
        self._grid.setSpacing(10)
        column.addLayout(self._grid)
        column.addSpacing(10)
        column.addLayout(self._list_heading())
        self.list = QListWidget()
        self.list.setItemDelegate(TwoLineDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setObjectName("side")
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._open_menu)
        self.list.itemClicked.connect(self._open_item)
        self.list.itemActivated.connect(self._open_item)
        self.list.setMinimumHeight(220)
        column.addWidget(self.list, 1)
        self.empty = label("", "muted", wraps=True)
        column.addWidget(self.empty, 1, Qt.AlignmentFlag.AlignTop)
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)
        row.addWidget(inner, 100)
        row.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(holder)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(scroll)
        self.refresh()

    def _heading(self) -> QHBoxLayout:
        row = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(theme.app_icon().pixmap(QSize(44, 44)))
        row.addWidget(logo)
        name = label("Vulpetex", "title")
        font = name.font()
        font.setPointSize(font.pointSize() + 9)
        name.setFont(font)
        row.addSpacing(6)
        row.addWidget(name)
        row.addStretch(1)
        folder = QPushButton(tr("Open folder…"))
        folder.clicked.connect(self.open_folder_requested)
        archive = QPushButton(tr("Import ZIP…"))
        archive.setToolTip(tr("For example, a project downloaded from Overleaf"))
        archive.clicked.connect(self.import_requested)
        row.addWidget(folder)
        row.addWidget(archive)
        return row

    def _list_heading(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(label(tr("Projects"), "caption"))
        row.addStretch(1)
        self.tag = ComboBox()
        self.tag.setAccessibleName(tr("Tag"))
        self.tag.currentIndexChanged.connect(self._fill)
        self.field = search_field(tr("Search projects"), self._fill)
        self.field.setFixedWidth(240)
        row.addWidget(self.tag)
        row.addWidget(self.field)
        return row

    def refresh(self) -> None:
        """Read the projects and the templates again."""
        self._library.reload()
        chosen = self.tag.currentData()
        self.tag.blockSignals(True)
        self.tag.clear()
        self.tag.addItem(tr("All tags"), "")
        for name in self._library.tags():
            self.tag.addItem(name, name)
        self.tag.setCurrentIndex(max(self.tag.findData(chosen), 0))
        self.tag.setVisible(self.tag.count() > 1)
        self.tag.blockSignals(False)
        self._show_templates()
        self._fill()

    def _show_templates(self) -> None:
        for card in self._cards:
            self._grid.removeWidget(card)
            card.hide()
            card.deleteLater()
        self._cards = [self._card(template) for template in available()]
        self._place_cards()

    def _card(self, template: Template) -> QToolButton:
        card = QToolButton()
        card.setObjectName("template")
        name = TEMPLATE_ICONS.get(template.folder.name, "layout-template")
        if template.is_personal:
            name = "layout-template"
        card.setProperty("icon_name", "")
        card.setIcon(theme.icon(name, theme.current().accent))
        card.setIconSize(QSize(30, 30))
        card.setToolTip(template.description)
        card.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        card.setFixedSize(CARD)
        width = CARD.width() - 2 * CARD_MARGIN
        card.setText(shown_name(in_two_lines(template.name, card.fontMetrics(), width)))
        card.clicked.connect(lambda _checked=False: self.create_requested.emit(template))
        return card

    def _place_cards(self) -> None:
        columns = max((min(self.width(), 1100) - 72) // (CARD.width() + 10), 1)
        for index, card in enumerate(self._cards):
            self._grid.addWidget(card, index // columns, index % columns)
        self._grid.setColumnStretch(columns, 1)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._place_cards()

    def _fill(self, _change: object = None) -> None:
        found = self._library.search(self.field.text(), self.tag.currentData() or "")
        colors = theme.current()
        self.list.clear()
        for entry in found:
            item = QListWidgetItem(entry.name)
            details = [entry.path, describe_age(entry.opened), *(f"#{tag}" for tag in entry.tags)]
            if not entry.exists:
                details[1] = tr("folder not found")
            item.setData(SUBTITLE, "  ·  ".join(part for part in details if part))
            item.setData(DIMMED, not entry.exists)
            item.setData(_FOLDER, entry.path)
            name, color = ("pin", colors.accent) if entry.pinned else ("folder", colors.muted)
            item.setIcon(theme.icon(name, color))
            self.list.addItem(item)
        has_any = bool(self._library.search())
        self.empty.setVisible(not found)
        self.list.setVisible(bool(found))
        self.empty.setText(
            tr("No project matches the search.")
            if has_any
            else tr("Projects you create or open appear here.")
        )

    def refresh_theme(self) -> None:
        self.refresh()

    def _open_item(self, item: QListWidgetItem) -> None:
        self.opened.emit(Path(item.data(_FOLDER)))

    def _open_menu(self, point: QPoint) -> None:
        item = self.list.itemAt(point)
        entry = self._library.find(Path(item.data(_FOLDER))) if item else None
        if entry is None:
            return
        menu = self.menu_for(entry)
        menu.exec(self.list.viewport().mapToGlobal(point))
        menu.deleteLater()

    def menu_for(self, entry: LibraryEntry) -> QMenu:
        menu = QMenu(self)
        menu.addAction(tr("Open"), lambda: self.opened.emit(entry.folder))
        pin = tr("Unpin") if entry.pinned else tr("Pin to the top")
        menu.addAction(pin, lambda: self._update(entry, pinned=not entry.pinned))
        menu.addAction(tr("Edit tags…"), lambda: self._edit_tags(entry))
        menu.addSeparator()
        menu.addAction(tr("Remove from the list"), lambda: self._forget(entry))
        return menu

    def _update(self, entry: LibraryEntry, **changes: object) -> None:
        self._library.update(entry.folder, **changes)
        self.refresh()

    def _edit_tags(self, entry: LibraryEntry) -> None:
        text, accepted = QInputDialog.getText(
            self, tr("Tags"), tr("Tags separated by commas:"), text=", ".join(entry.tags)
        )
        if accepted:
            self._update(entry, tags=clean_tags(text.split(",")))

    def _forget(self, entry: LibraryEntry) -> None:
        """Remove the project from the list only; the files stay where they are."""
        self._library.forget(entry.folder)
        self.refresh()

