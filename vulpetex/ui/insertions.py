"""What the menus, panels and dialogs add to the text at the cursor."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QInputDialog, QWidget

from .. import refactor
from ..bibtex import Entry
from ..errors import VulpetexError
from ..i18n import language, plural, tr
from ..index import GRAPHICS_SUFFIXES, Document, normalized
from ..project import Project
from ..symbols import Symbol
from ..templates import FILE_NAMES
from ..vocabulary import ENVIRONMENTS, PACKAGES, PROVIDERS
from .dialogs import EntryDialog, FigureDialog, TableDialog, slug
from .editor import CodeEditor
from .editorarea import EditorArea
from .fileactions import FileActions
from .palette import Choice, Palette
from .widgets import show_error
from .workspace import Workspace

HEADINGS = ("part", "chapter", "section", "subsection", "subsubsection", "paragraph")


class Insertions(QObject):
    told = Signal(str)

    def __init__(
        self, window: QWidget, workspace: Workspace, area: EditorArea, files: FileActions
    ) -> None:
        super().__init__(window)
        self._window = window
        self._workspace = workspace
        self._area = area
        self._files = files

    def _editor(self) -> CodeEditor | None:
        editor = self._area.current()
        return editor if editor is not None and editor.language == "latex" else None

    def snippet(self, text: str) -> None:
        """Insert a snippet at the cursor, around the selected text."""
        if editor := self._editor():
            editor.insert_snippet(text)

    def environment(self, name: str) -> None:
        """Insert an environment in lines of its own."""
        found = next(item for item in ENVIRONMENTS if item.name == name)
        if editor := self._editor():
            editor.insert_block(found.snippet)
            self.need_package(found.package)

    def heading(self, name: str) -> None:
        if editor := self._editor():
            editor.insert_block(f"\\{name}{{‹1›}}‹0›")

    def symbol(self, symbol: Symbol) -> None:
        """Insert a symbol, with ``$`` around it outside formulas."""
        editor = self._editor()
        if editor is None:
            return
        is_math = editor.is_in_code(editor.textCursor())
        editor.insert_snippet(f"{symbol.command} ‹0›" if is_math else f"${symbol.command}$‹0›")
        self.need_package(symbol.package)

    def need_package(self, package: str) -> None:
        """Offer to load ``package`` when the document does not load it."""
        document, editor = self._workspace.document, self._area.current()
        if not package or document is None or editor is None:
            return
        loaded = document.packages | {document.document_class}
        if loaded & {package, *PROVIDERS.get(package, ())} or package not in dict(PACKAGES):
            return
        editor.parentWidget().show_notice(
            tr("This needs the package {name}, which the document does not load.", name=package),
            [
                (tr("Add to the preamble"), lambda: self._load(package, document)),
                (tr("Not now"), lambda: None),
            ],
        )

    def _load(self, package: str, document: Document) -> None:
        source = self._workspace.sources.text(document.root) or ""
        edit = refactor.package_edit(source, document.root, package)
        if edit is None:
            show_error(self._window, tr("The main file has no preamble."))
            return
        self._apply([edit])

    def _apply(self, edits: list[refactor.Edit]) -> bool:
        try:
            self._area.apply_edits(edits)
        except VulpetexError as error:
            show_error(self._window, str(error))
            return False
        self._workspace.refresh()
        return True

    def _written_path(self, path: Path) -> str:
        """Return an image path as ``\\includegraphics`` needs it."""
        document = self._workspace.document
        base = document.root.parent if document else path.parent
        for name in document.graphics_folders if document else ():
            folder = normalized(base / name)
            if path.is_relative_to(folder):
                return path.relative_to(folder).as_posix()
        return Path(os.path.relpath(path, base)).as_posix()

    def table(self) -> None:
        editor = self._editor()
        dialog = TableDialog(self._window)
        if editor and dialog.exec():
            editor.insert_block(dialog.source())
            if dialog.booktabs.isChecked():
                self.need_package("booktabs")

    def figure(self, chosen: Path | None = None) -> None:
        editor = self._editor()
        if editor is None:
            return
        images = {
            self._written_path(path): path
            for path in self._workspace.files
            if path.suffix.lower() in GRAPHICS_SUFFIXES
        }

        def add(path: Path) -> tuple[str, Path] | None:
            copy = self._files.add_image(path)
            return (self._written_path(copy), copy) if copy else None

        name = self._written_path(chosen) if chosen else ""
        dialog = FigureDialog(self._window, images, add, name)
        if dialog.exec():
            editor.insert_block(dialog.source())
            self.need_package("graphicx")

    def images(self, received: list[Path | QImage]) -> None:
        """Copy images dropped or pasted in the editor to the project and insert them."""
        editor = self._editor()
        if editor is None or self._workspace.project is None:
            return
        for item in received:
            path = self._save_pasted(item) if isinstance(item, QImage) else self._files.add_image(item)
            if path is not None:
                name = self._written_path(path)
                figure = next(entry for entry in ENVIRONMENTS if entry.name == "figure")
                snippet = figure.snippet.replace("{‹3›}", f"{{{name}}}")
                editor.insert_block(snippet.replace("fig:‹5›", f"fig:‹5:{slug(path.stem)}›"))
        self.need_package("graphicx")

    def _save_pasted(self, image: QImage) -> Path | None:
        """Store an image from the clipboard as PNG."""
        folder = self._files.image_folder()
        name = time.strftime("image-%Y%m%d-%H%M%S.png")
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            show_error(self._window, str(error))
            return None
        path = folder / name
        if not image.save(str(path)):
            show_error(self._window, tr("Could not save the image in {path}", path=folder))
            return None
        self._workspace.rescan()
        return path

    def file(self, path: Path) -> None:
        """Insert the command that uses a file of the project."""
        editor = self._editor()
        if editor is None:
            return
        suffix = path.suffix.lower()
        if suffix in GRAPHICS_SUFFIXES:
            self.figure(path)
            return
        document = self._workspace.document
        base = document.root.parent if document else path.parent
        name = Path(os.path.relpath(path, base))
        if suffix == ".tex":
            editor.insert_block(f"\\input{{{name.with_suffix('').as_posix()}}}‹0›")
        elif suffix == ".bib":
            editor.insert_block(f"\\bibliography{{{name.with_suffix('').as_posix()}}}‹0›")
        else:
            editor.insert_snippet(name.as_posix())

    def reference(self) -> None:
        """Choose a label from a list and refer to it."""
        document = self._workspace.document
        if document is None or self._editor() is None:
            return
        captions = {item.label: item.caption for item, _ in document.floats}
        self._choose(
            tr("Refer to…"),
            [
                (name, captions.get(name) or f"{places[0].path.name}:{places[0].line}", name)
                for name, places in document.labels.items()
            ],
            lambda name: self.snippet(f"\\ref{{{name}}}‹0›"),
        )

    def citation(self) -> None:
        """Choose a reference from a list and cite it."""
        document = self._workspace.document
        if document is None or self._editor() is None:
            return
        self._choose(
            tr("Cite…"),
            [
                (entry.title or key, f"{entry.authors} {entry.year} · {key}", key)
                for key, (entry, _) in document.entries.items()
            ],
            self.cite,
        )

    def _choose(
        self, hint: str, rows: list[tuple[str, str, str]], use: Callable[[str], object]
    ) -> None:
        """Show a list of title, detail and value; ``use`` receives the chosen value."""
        choices = [Choice(title, detail, partial(use, value)) for title, detail, value in rows]
        Palette(self._window, hint, choices).exec()

    def cite(self, key: str) -> None:
        """Cite ``key``, joining the citation at the cursor when there is one."""
        editor = self._editor()
        if editor is None:
            return
        cursor = editor.textCursor()
        before = cursor.block().text()[: cursor.positionInBlock()]
        if before.endswith("}") and "\\cite" in before.rpartition("{")[0][-20:]:
            cursor.setPosition(cursor.position() - 1)
            editor.setTextCursor(cursor)
            editor.insert_snippet(f", {key}")
        else:
            editor.insert_snippet(f"\\cite{{{key}}}‹0›")

    def add_reference(self) -> None:
        """Ask for a reference and add it to the database of the document."""
        document = self._workspace.document
        if document is None:
            return
        dialog = EntryDialog(self._window, list(document.entries))
        if not dialog.exec():
            return
        if document.bibliographies:
            path = document.bibliographies[-1]
            text = self._workspace.sources.text(path) or ""
            gap = "" if not text or text.endswith("\n\n") else "\n" if text.endswith("\n") else "\n\n"
            done = self._apply([refactor.Edit(path, len(text), len(text), gap + dialog.source())])
        else:
            done = self._create_database(document, dialog.source())
        if done:
            self.told.emit(tr("Reference added: {name}", name=dialog.key.text().strip()))

    def _create_database(self, document: Document, content: str) -> bool:
        """Create the ``.bib`` file and the commands that print the bibliography."""
        project: Project = self._workspace.project
        name = FILE_NAMES.get(language(), {}).get("references", "references")
        try:
            path = project.create_file(document.root.parent, f"{name}.bib", content)
        except VulpetexError as error:
            show_error(self._window, str(error))
            return False
        source = self._workspace.sources.text(document.root) or ""
        end = source.rfind("\\end{document}")
        style = "" if document.document_class == "abntex2" else "\\bibliographystyle{plain}\n"
        lines = f"{style}\\bibliography{{{name}}}\n\n"
        done = end < 0 or self._apply([refactor.Edit(document.root, end, end, lines)])
        self._area.open(path)
        self._workspace.rescan()
        return done

    def edit_reference(self, key: str) -> None:
        document = self._workspace.document
        found = document.entries.get(key) if document else None
        if found is None:
            return
        entry: Entry = found[0]
        dialog = EntryDialog(self._window, list(document.entries), entry)
        if not dialog.exec():
            return
        edits = [refactor.Edit(found[1], *entry.span, dialog.source().rstrip("\n"))]
        new_key = dialog.key.text().strip()
        if new_key != key:
            edits += [
                edit
                for edit in refactor.citation_edits(document, self._workspace.sources, key, new_key)
                if edit.path != found[1]
            ]
        self._apply(edits)

    def rename(self, kind: str, old: str) -> None:
        """Rename a label or a citation key everywhere in the document."""
        document, sources = self._workspace.document, self._workspace.sources
        if document is None:
            return
        question = tr("New name for “{name}”:", name=old)
        new, accepted = QInputDialog.getText(self._window, tr("Rename"), question, text=old)
        new = new.strip()
        if not accepted or not new or new == old:
            return
        taken = document.labels if kind == "label" else document.entries
        if any(character in new for character in "{}\\,%#~ ") or new in taken:
            text = (
                tr("“{name}” already exists.", name=new)
                if new in taken
                else tr("The name cannot have spaces, commas, braces or any of % # ~ \\")
            )
            show_error(self._window, text)
            return
        find = refactor.label_edits if kind == "label" else refactor.citation_edits
        edits = find(document, sources, old, new)
        if edits and self._apply(edits):
            self.told.emit(plural(len(edits), "{count} change made.", "{count} changes made."))
