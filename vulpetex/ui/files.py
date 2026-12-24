"""The panel with the files of the project.

The panel only shows files and says what the user asked for; the window carries it out, because
a rename also changes the files that mention the old name.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QFont, QKeyEvent
from PySide6.QtWidgets import QAbstractItemView, QMenu, QTreeWidget, QTreeWidgetItem

from ..i18n import tr
from ..index import GRAPHICS_SUFFIXES
from ..project import Project
from . import theme
from .widgets import Panel, button

EDITED_SUFFIXES = (
    ".tex", ".ltx", ".bib", ".sty", ".cls", ".tikz", ".txt", ".md", ".csv", ".bst", ".cfg",
    ".def", ".bbx", ".cbx", ".lbx", ".py", ".r", ".m", ".c", ".cpp", ".h", ".java", ".json",
    ".dat", ".log",
)  # fmt: skip
_PATH = Qt.ItemDataRole.UserRole
_IS_FOLDER = Qt.ItemDataRole.UserRole + 1
_ICONS = {
    ".tex": "file-text",
    ".ltx": "file-text",
    ".bib": "quote",
    ".cls": "file-code",
    ".sty": "file-code",
    ".pdf": "file-type",
}


def is_edited(path: Path) -> bool:
    """Tell whether the editor opens ``path``, instead of another program."""
    return not path.suffix or path.suffix.lower() in EDITED_SUFFIXES


class _Tree(QTreeWidget):
    moved = Signal(object, object)
    added = Signal(list, object)
    delete_pressed = Signal(object)
    rename_pressed = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("side")
        self.setHeaderHidden(True)
        self.setUniformRowHeights(True)
        self.setIndentation(14)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.root = Path()

    def folder_at(self, point: QPoint) -> Path:
        """Return the folder that receives what is dropped at ``point``."""
        item = self.itemAt(point)
        if item is None:
            return self.root
        path = Path(item.data(0, _PATH))
        return path if item.data(0, _IS_FOLDER) else path.parent

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.source() is self or event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        super().dragMoveEvent(event)
        event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        folder = self.folder_at(event.position().toPoint())
        if event.source() is self:
            for item in self.selectedItems():
                self.moved.emit(Path(item.data(0, _PATH)), folder)
        else:
            urls = event.mimeData().urls()
            self.added.emit([Path(url.toLocalFile()) for url in urls if url.isLocalFile()], folder)
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        item = self.currentItem()
        if item is not None and event.key() == Qt.Key.Key_Delete:
            self.delete_pressed.emit(Path(item.data(0, _PATH)))
        elif item is not None and event.key() == Qt.Key.Key_F2:
            self.rename_pressed.emit(Path(item.data(0, _PATH)))
        else:
            super().keyPressEvent(event)


class FilesPanel(Panel):
    opened = Signal(object)
    insert_requested = Signal(object)
    create_requested = Signal(object, bool)
    rename_requested = Signal(object)
    delete_requested = Signal(object)
    main_requested = Signal(object)
    reveal_requested = Signal(object)
    move_requested = Signal(object, object)
    add_requested = Signal(list, object)

    def __init__(self) -> None:
        super().__init__(tr("Files"))
        self.tree = _Tree()
        self.head.addWidget(button("file-plus", tr("New file"), lambda: self._create(False)))
        self.head.addWidget(button("folder-plus", tr("New folder"), lambda: self._create(True)))
        self.body.addWidget(self.tree, 1)
        self._items: dict[Path, QTreeWidgetItem] = {}
        self._shown: list[tuple[Path, bool]] = []
        self._main: Path | None = None
        self.tree.itemActivated.connect(self._activated)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.customContextMenuRequested.connect(self._open_menu)
        self.tree.moved.connect(self.move_requested)
        self.tree.added.connect(self.add_requested)
        self.tree.delete_pressed.connect(self.delete_requested)
        self.tree.rename_pressed.connect(self.rename_requested)

    def show_project(
        self, project: Project | None, items: list[tuple[Path, bool]], main: Path | None
    ) -> None:
        """Show the files; an unchanged list keeps the tree as it is."""
        if project is not None and self.tree.root == project.folder and items == self._shown:
            self.set_main(main)
            return
        self._shown = items
        self._fill(project, main)

    def _fill(self, project: Project | None, main: Path | None) -> None:
        """Fill the tree again, keeping which folders are open and what is selected."""
        closed = {path for path, item in self._items.items() if not item.isExpanded()}
        known = set(self._items)
        selected = self.selected()
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        self._items = {}
        self._main = main
        if project is not None:
            self.title.setText(project.name)
            self.title.setToolTip(str(project.folder))
            self.tree.root = project.folder
            for path, is_folder in self._shown:
                parent = self._items.get(path.parent, self.tree.invisibleRootItem())
                item = QTreeWidgetItem(parent, [path.name])
                item.setData(0, _PATH, str(path))
                item.setData(0, _IS_FOLDER, is_folder)
                self._items[path] = item
                if is_folder:
                    item.setExpanded(path not in closed or path not in known)
            self._sort(self.tree.invisibleRootItem())
            self._decorate()
        if selected in self._items:
            self.tree.setCurrentItem(self._items[selected])
        self.tree.setUpdatesEnabled(True)

    def _sort(self, parent: QTreeWidgetItem) -> None:
        """Put the folders before the files at every level."""
        children = parent.takeChildren()
        opened = [child.isExpanded() for child in children]
        order = sorted(range(len(children)), key=lambda n: not children[n].data(0, _IS_FOLDER))
        for number in order:
            parent.addChild(children[number])
            children[number].setExpanded(opened[number])
            self._sort(children[number])

    def _decorate(self) -> None:
        colors = theme.current()
        for path, item in self._items.items():
            suffix = path.suffix.lower()
            name = "folder" if item.data(0, _IS_FOLDER) else _ICONS.get(suffix, "file")
            if suffix in GRAPHICS_SUFFIXES and suffix != ".pdf":
                name = "image"
            is_main = path == self._main
            color = colors.accent if is_main else colors.muted
            item.setIcon(0, theme.icon(name, color))
            font = QFont(self.tree.font())
            font.setBold(is_main)
            item.setFont(0, font)
            item.setToolTip(0, tr("Main file: this is what gets compiled.") if is_main else "")

    def refresh_theme(self) -> None:
        self._decorate()

    def set_main(self, main: Path | None) -> None:
        if main != self._main:
            self._main = main
            self._decorate()

    def selected(self) -> Path | None:
        item = self.tree.currentItem()
        return Path(item.data(0, _PATH)) if item else None

    def select(self, path: Path) -> None:
        if item := self._items.get(path):
            self.tree.setCurrentItem(item)
            self.tree.scrollToItem(item)

    def _target_folder(self) -> Path:
        item = self.tree.currentItem()
        if item is None:
            return self.tree.root
        path = Path(item.data(0, _PATH))
        return path if item.data(0, _IS_FOLDER) else path.parent

    def _create(self, is_folder: bool) -> None:
        self.create_requested.emit(self._target_folder(), is_folder)

    def _clicked(self, item: QTreeWidgetItem) -> None:
        """Open a text at once; a file for another program waits for a double click."""
        if is_edited(Path(item.data(0, _PATH))):
            self._activated(item)

    def _activated(self, item: QTreeWidgetItem) -> None:
        if not item.data(0, _IS_FOLDER):
            self.opened.emit(Path(item.data(0, _PATH)))

    def _open_menu(self, point: QPoint) -> None:
        item = self.tree.itemAt(point)
        if item is None:
            self.tree.setCurrentItem(None)
        menu = self.menu_for(item)
        menu.exec(self.tree.viewport().mapToGlobal(point))
        menu.deleteLater()

    def menu_for(self, item: QTreeWidgetItem | None) -> QMenu:
        menu = QMenu(self)
        if item is not None:
            path = Path(item.data(0, _PATH))
            if not item.data(0, _IS_FOLDER):
                menu.addAction(tr("Open"), lambda: self.opened.emit(path))
                if path.suffix.lower() == ".tex" and path != self._main:
                    menu.addAction(
                        tr("Use as main file"), lambda: self.main_requested.emit(path)
                    )
                menu.addAction(
                    tr("Insert in the document"), lambda: self.insert_requested.emit(path)
                )
                menu.addSeparator()
            menu.addAction(tr("Rename…"), lambda: self.rename_requested.emit(path))
            menu.addAction(tr("Move to the trash"), lambda: self.delete_requested.emit(path))
            menu.addSeparator()
        menu.addAction(tr("New file…"), lambda: self._create(False))
        menu.addAction(tr("New folder…"), lambda: self._create(True))
        menu.addSeparator()
        shown = Path(item.data(0, _PATH)) if item is not None else self.tree.root
        menu.addAction(
            tr("Show in the file manager"), lambda: self.reveal_requested.emit(shown)
        )
        return menu
