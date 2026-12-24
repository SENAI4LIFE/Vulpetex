"""What the user does to the files of a project: create, rename, move, delete, import, export."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QFile, QObject, QTimer, Signal
from PySide6.QtWidgets import QFileDialog, QInputDialog, QLineEdit, QWidget

from .. import refactor, templates
from ..archive import export_project, import_project
from ..errors import VulpetexError
from ..i18n import plural, tr
from ..index import normalized
from ..project import Project, check_name
from ..search import Query
from ..templates import Template
from ..textfile import write_bytes
from .dialogs import NewProjectDialog, slug
from .editorarea import EditorArea
from .files import EDITED_SUFFIXES
from .widgets import confirm, show_error
from .workspace import Workspace

IMAGE_FOLDERS = ("figures", "figuras", "images", "imagens", "img", "fig")
SOURCE_SUFFIXES = (".tex", ".ltx", ".sty", ".cls")
_EXTENSION = re.compile(r"^\.|\.(?=[a-z0-9]{1,4}$)[0-9]*[a-z]")


def with_extension(name: str, usual: str = ".tex") -> str:
    """Return ``name`` with the ``usual`` extension unless it brings one.

    A dot alone does not make an extension: “2. Method” and “v1.0” are names.
    """
    has_one = _EXTENSION.search(name) or Path(name).suffix.lower() in EDITED_SUFFIXES
    return name if has_one else name + usual


def move_to_trash(path: Path) -> bool:
    """Send ``path`` to the trash of the system; return whether it worked."""
    return bool(QFile(str(path)).moveToTrash())


class FileActions(QObject):
    """``opened`` asks the window to open a project folder and ``told`` shows a short message."""

    opened = Signal(object)
    told = Signal(str)

    def __init__(self, window: QWidget, workspace: Workspace, area: EditorArea) -> None:
        super().__init__(window)
        self._window = window
        self._workspace = workspace
        self._area = area

    @property
    def _project(self) -> Project:
        project = self._workspace.project
        if project is None:
            raise VulpetexError(tr("Open a project first."))
        return project

    def _try(self, action: Callable[[], object]) -> object | None:
        """Run ``action`` and show its error, if any, in a dialog."""
        try:
            return action()
        except VulpetexError as error:
            show_error(self._window, str(error))
            return None

    def _ask_name(self, title: str, question: str, current: str = "", selected: int = -1) -> str:
        """Ask for a name; only the first ``selected`` letters of ``current`` get replaced."""
        dialog = QInputDialog(self._window)
        dialog.setWindowTitle(title)
        dialog.setLabelText(question)
        dialog.setTextValue(current)
        dialog.resize(420, dialog.sizeHint().height())
        if selected > 0 and (field := dialog.findChild(QLineEdit)):
            QTimer.singleShot(0, field, lambda: field.setSelection(0, selected))
        return dialog.textValue().strip() if dialog.exec() else ""

    def new_project(self, template: Template | None = None) -> None:
        """Ask for the details of a new document, create it and open it."""
        found = templates.available()
        personal = self._workspace.settings
        base = str(Path(personal.last_project).parent) if personal.last_project else ""
        dialog = NewProjectDialog(self._window, found, template or found[0], personal.author, base)
        if not dialog.exec():
            return
        if author := dialog.author.text().strip():
            personal.author = author
        folder = self._try(
            lambda: templates.create(
                dialog.template.currentData(),
                dialog.folder(),
                dialog.title.text(),
                dialog.author.text(),
                dialog.language.currentData(),
            )
        )
        if folder is not None:
            self.opened.emit(folder)

    def open_folder(self) -> None:
        last = self._workspace.settings.last_project
        start = str(Path(last).parent) if last else ""
        folder = QFileDialog.getExistingDirectory(self._window, tr("Open folder"), start)
        if folder:
            self.opened.emit(Path(folder))

    def import_zip(self) -> None:
        """Extract a ZIP file into a new folder next to it, or another one, and open it."""
        name, _ = QFileDialog.getOpenFileName(
            self._window, tr("Import ZIP"), "", tr("ZIP files") + " (*.zip)"
        )
        if not name:
            return
        source = Path(name)
        parent = QFileDialog.getExistingDirectory(
            self._window, tr("Folder that will receive the project"), str(source.parent)
        )
        if not parent:
            return
        title = self._ask_name(tr("Import ZIP"), tr("Name of the new folder:"), source.stem)
        if not title:
            return
        folder = self._try(lambda: import_project(source, Path(parent) / check_name(title)))
        if folder is not None:
            self.opened.emit(folder)

    def export_zip(self) -> None:
        """Write the sources and the PDF to a ZIP file."""
        project = self._workspace.project
        if project is None or not self._area.save_all():
            return
        suggested = str(project.folder.parent / f"{project.name}.zip")
        name, _ = QFileDialog.getSaveFileName(
            self._window, tr("Export project"), suggested, tr("ZIP files") + " (*.zip)"
        )
        if not name:
            return
        pdf = self._workspace.pdf()
        count = self._try(lambda: export_project(project, Path(name), (pdf,) if pdf else ()))
        if count:
            self.told.emit(
                plural(count, "{count} file exported.", "{count} files exported.")
            )

    def save_template(self) -> None:
        project = self._workspace.project
        if project is None or not self._area.save_all():
            return
        name = self._ask_name(tr("Save as template"), tr("Name of the template:"), project.name)
        if name and self._try(lambda: templates.save_personal(project, name)):
            self.told.emit(tr("The template is on the start page now."))

    def export_pdf(self, source: Path) -> None:
        project = self._workspace.project
        folder = project.folder if project else source.parent
        name, _ = QFileDialog.getSaveFileName(
            self._window, tr("Save a copy of the PDF"), str(folder / source.name), "PDF (*.pdf)"
        )
        if name and normalized(Path(name)) != normalized(source):
            self._try(lambda: self._copy_pdf(source, Path(name)))

    def _copy_pdf(self, source: Path, target: Path) -> None:
        try:
            data = source.read_bytes()
        except OSError as error:
            raise VulpetexError(tr("Could not open the PDF: {reason}", reason=error.strerror)) from error
        write_bytes(target, data)
        self.told.emit(tr("Saved in {path}", path=target))

    def create(self, folder: Path, is_folder: bool) -> None:
        """Ask for a name and create a file or a folder; the usual file is a ``.tex``."""
        title = tr("New folder") if is_folder else tr("New file")
        name = self._ask_name(title, tr("Name:"))
        if not name:
            return
        if is_folder:
            self._try(lambda: self._project.create_folder(folder, name))
            self._workspace.rescan()
            return
        path = self._try(lambda: self._project.create_file(folder, with_extension(name)))
        if path is not None:
            self._workspace.rescan()
            self._area.open(path)

    def rename(self, path: Path) -> None:
        """Ask for the new name; a file keeps its extension unless another one is typed."""
        suffix = "" if path.is_dir() else path.suffix
        selected = len(path.name) - len(suffix)
        name = self._ask_name(tr("Rename"), tr("New name:"), path.name, selected)
        if name and name != path.name:
            self.move(path, path.parent, with_extension(name, suffix))

    def move(self, path: Path, folder: Path, name: str = "") -> None:
        """Move or rename ``path`` and correct the commands that mention it."""
        if not name and path.parent == folder:
            return
        changed = self._try(lambda: self._move(path, folder, name))
        self._workspace.rescan()
        if changed:
            self.told.emit(
                plural(
                    int(changed),
                    "References corrected in {count} file.",
                    "References corrected in {count} files.",
                )
            )

    def _move(self, path: Path, folder: Path, name: str) -> int:
        project, sources = self._project, self._workspace.sources
        target = normalized(folder / check_name(name or path.name))
        main = self._workspace.main_file()
        files = [item for item in self._workspace.files if item.suffix.lower() in SOURCE_SUFFIXES]
        base = main.parent if main else project.folder
        edits = refactor.move_edits(files, sources, path, target, base)
        with self._area.unwatched():
            target = project.move(path, folder, name)
            self._area.renamed(path, target)
        moved = [
            refactor.Edit(_moved(edit.path, path, target), edit.start, edit.end, edit.text)
            for edit in edits
        ]
        return self._area.apply_edits(moved)

    def delete(self, path: Path) -> None:
        question = tr("Move “{name}” to the trash?", name=path.name)
        if not confirm(self._window, tr("Move to the trash"), question, tr("Move to the trash")):
            return
        with self._area.unwatched():
            self._try(lambda: self._project.delete(path, move_to_trash))
            if not path.exists():
                self._area.removed(path)
        self._workspace.rescan()

    def set_main(self, path: Path) -> None:
        """Choose the main file for the project; it is stored with the project."""

        def change() -> None:
            self._project.settings.main = self._project.relative(path)
            self._project.save_settings()

        self._try(change)
        self._workspace.refresh()

    def add(self, paths: list[Path], folder: Path) -> list[Path]:
        """Copy files from outside into ``folder``."""
        added = []
        for path in paths:
            if path.is_file():
                copy = self._try(lambda source=path: self._project.add_copy(source, folder))
                if copy is not None:
                    added.append(copy)
        self._workspace.rescan()
        return added

    def image_folder(self) -> Path:
        """Return where new images go: the folder the document already uses, or a new one."""
        project, document = self._project, self._workspace.document
        base = document.root.parent if document else project.folder
        declared = [normalized(base / name) for name in document.graphics_folders] if document else []
        for folder in declared:
            if project.contains(folder):
                return folder
        for name in IMAGE_FOLDERS:
            if (base / name).is_dir():
                return base / name
        return base / IMAGE_FOLDERS[0]

    def add_image(self, path: Path) -> Path | None:
        """Copy an image into the project with a name that LaTeX accepts."""
        name = (slug(path.stem) or "image") + path.suffix.lower()
        project = self._project
        if project.contains(path):
            return path
        added = self._try(lambda: project.add_copy(path, self.image_folder(), name))
        if added is not None:
            self._workspace.rescan()
        return added

    def clean(self) -> None:
        """Delete the auxiliary files, which the next compilation creates again."""
        found = self._project.generated_files()
        if not found:
            self.told.emit(tr("There are no auxiliary files."))
            return
        question = plural(
            len(found),
            "Delete {count} auxiliary file? The next compilation creates it again.",
            "Delete {count} auxiliary files? The next compilation creates them again.",
        )
        if not confirm(self._window, tr("Clean auxiliary files"), question, tr("Delete")):
            return
        removed = 0
        for path in found:
            try:
                path.unlink()
                removed += 1
            except OSError as error:
                show_error(self._window, f"{path.name}: {error.strerror}")
                break
        self.told.emit(plural(removed, "{count} file deleted.", "{count} files deleted."))

    def replace_in_files(self, query: Query, new: str, paths: list[Path]) -> None:
        """Replace in several files, after asking."""
        total = sum(len(query.spans(self._workspace.sources.text(path) or "")) for path in paths)
        question = tr(
            "Replace {total} occurrences in {count} files? Only the files open in the editor can "
            "be undone.",
            total=total,
            count=len(paths),
        )
        if not confirm(self._window, tr("Replace all"), question, tr("Replace all")):
            return

        def change() -> None:
            edits = []
            for path in paths:
                text = self._workspace.sources.text(path) or ""
                for start, end in query.spans(text):
                    new_text = query.replacement(text[start:end], new)
                    edits.append(refactor.Edit(path, start, end, new_text))
            self._area.apply_edits(edits)

        self._try(change)
        self._workspace.refresh()
        self.told.emit(plural(total, "{count} change made.", "{count} changes made."))


def _moved(path: Path, old: Path, new: Path) -> Path:
    if path == old:
        return new
    return new / path.relative_to(old) if path.is_relative_to(old) else path
