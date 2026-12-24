"""A document as a whole: every file reached from its root file, joined in reading order.

Paths written in LaTeX are relative to the folder of the root file, because that is where the
compiler runs. ``subfiles`` and ``import`` also accept paths relative to the file that contains
the command, so that folder is tried second.

Files open in the editor are read from the editor, so unsaved text counts. Files on disk are
read again only when their size or modification time changes, and a document is joined again only
when one of its files or one of the folders it looks into changes.
"""

from __future__ import annotations

import os
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from . import bibtex, structure
from .bibtex import Bibliography, Entry
from .errors import DocumentError
from .structure import Definition, FileStructure, Float, Mention, Note
from .textfile import read_text

GRAPHICS_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg", ".mps", ".jp2")


@dataclass(frozen=True)
class Place:
    path: Path
    line: int


@dataclass(frozen=True)
class OutlineItem:
    """A heading, or an included file that has no heading of its own."""

    level: int
    title: str
    kind: str
    place: Place


@dataclass(frozen=True)
class MissingFile:
    name: str
    kind: str
    place: Place


@dataclass
class Document:
    """Everything known about one document without compiling it."""

    root: Path
    files: list[Path] = field(default_factory=list)
    outline: list[OutlineItem] = field(default_factory=list)
    labels: dict[str, list[Place]] = field(default_factory=lambda: defaultdict(list))
    references: list[tuple[Mention, Path]] = field(default_factory=list)
    citations: list[tuple[Mention, Path]] = field(default_factory=list)
    floats: list[tuple[Float, Path]] = field(default_factory=list)
    notes: list[tuple[Note, Path]] = field(default_factory=list)
    definitions: list[Definition] = field(default_factory=list)
    packages: set[str] = field(default_factory=set)
    document_class: str = ""
    bibliographies: list[Path] = field(default_factory=list)
    entries: dict[str, tuple[Entry, Path]] = field(default_factory=dict)
    duplicate_entries: list[tuple[Entry, Path]] = field(default_factory=list)
    graphics: list[Path] = field(default_factory=list)
    attachments: list[Path] = field(default_factory=list)
    graphics_folders: list[str] = field(default_factory=list)
    missing: list[MissingFile] = field(default_factory=list)
    include_folders: set[str] = field(default_factory=set)
    has_inline_bibliography: bool = False


@dataclass
class _Cached:
    stamp: tuple[int, int] | str
    structure: FileStructure | None = None
    bibliography: Bibliography | None = None


class _Folders:
    """The files of each folder that was looked at, read once.

    LaTeX tries several folders and extensions for each figure, so asking the disk about every
    candidate would be slow in a long document.
    """

    def __init__(self) -> None:
        self.times: dict[str, int] = {}
        self._names: dict[str, frozenset[str]] = {}

    def has_file(self, path: str) -> bool:
        folder, name = os.path.split(path)
        if folder not in self._names:
            self.times[folder] = _modified(folder)
            self._names[folder] = _file_names(folder)
        return os.path.normcase(name) in self._names[folder]


def _modified(path: str) -> int:
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return 0


def _file_names(folder: str) -> frozenset[str]:
    try:
        with os.scandir(folder) as items:
            return frozenset(os.path.normcase(item.name) for item in items if item.is_file())
    except OSError:
        return frozenset()


@dataclass
class _Joined:
    """A document with what it was made from, to tell whether it is still valid."""

    document: Document
    sources: list[tuple[Path, _Cached | None]]
    folders: dict[str, int]


def normalized(path: Path) -> Path:
    """Return an absolute path without ``..``, keeping symbolic links as the user wrote them."""
    return Path(os.path.normpath(os.path.abspath(path)))


class SourceIndex:
    """Reads sources once and joins them into documents."""

    def __init__(self) -> None:
        self._open: dict[Path, str] = {}
        self._cache: dict[Path, _Cached] = {}
        self._joined: dict[Path, _Joined] = {}

    def forget_documents(self) -> None:
        """Join every document again, for changes a disk with coarse times does not show."""
        self._joined.clear()

    def set_open_text(self, path: Path, text: str | None) -> None:
        """Use ``text`` instead of the file on disk; ``None`` returns to the disk."""
        if text is None:
            self._open.pop(path, None)
        else:
            self._open[path] = text

    def text(self, path: Path) -> str | None:
        """Return the current text of ``path``, or ``None`` when it cannot be read."""
        if path in self._open:
            return self._open[path]
        try:
            return read_text(path)[0]
        except DocumentError:
            return None

    def structure(self, path: Path) -> FileStructure | None:
        cached = self._entry(path)
        if cached is None:
            return None
        if cached.structure is None:
            text = self.text(path)
            cached.structure = structure.scan(text) if text is not None else FileStructure()
        return cached.structure

    def bibliography(self, path: Path) -> Bibliography | None:
        cached = self._entry(path)
        if cached is None:
            return None
        if cached.bibliography is None:
            text = self.text(path)
            cached.bibliography = bibtex.parse(text) if text is not None else Bibliography()
        return cached.bibliography

    def _entry(self, path: Path) -> _Cached | None:
        """Return the cache entry for the current content of ``path``."""
        stamp: tuple[int, int] | str
        if path in self._open:
            stamp = self._open[path]
        else:
            try:
                status = path.stat()
            except OSError:
                self._cache.pop(path, None)
                return None
            if not path.is_file():
                return None
            stamp = (status.st_mtime_ns, status.st_size)
        cached = self._cache.get(path)
        if cached is None or cached.stamp != stamp:
            cached = self._cache[path] = _Cached(stamp)
        return cached

    def document(self, root: Path) -> Document:
        """Return the document whose root file is ``root``."""
        root = normalized(root)
        joined = self._joined.get(root)
        if joined is None or not self._is_current(joined):
            assembler = _Assembler(self, root)
            document = assembler.assemble()
            paths = [root, *document.files, *document.bibliographies]
            sources = [(path, self._cache.get(path)) for path in paths]
            joined = self._joined[root] = _Joined(document, sources, assembler.folders.times)
        return joined.document

    def _is_current(self, joined: _Joined) -> bool:
        return all(self._entry(path) is cached for path, cached in joined.sources) and all(
            _modified(folder) == time for folder, time in joined.folders.items()
        )


class _Assembler:
    def __init__(self, index: SourceIndex, root: Path) -> None:
        self.index = index
        self.base = root.parent
        self.document = Document(root)
        self.visited: set[Path] = set()
        self.folders = _Folders()
        self.opened = {str(path) for path in index._open}

    def assemble(self) -> Document:
        self._visit(self.document.root)
        for path in self.document.files:
            found = self.index.structure(path)
            if found is not None:
                self._collect_files(path, found)
        for path in self.document.bibliographies:
            self._collect_entries(path)
        return self.document

    def _visit(self, path: Path) -> None:
        if path in self.visited:
            return
        self.visited.add(path)
        found = self.index.structure(path)
        if found is None:
            return
        document = self.document
        document.files.append(path)
        document.document_class = document.document_class or found.document_class
        document.packages.update(found.packages)
        document.graphics_folders.extend(found.graphics_folders)
        document.definitions.extend(found.definitions)
        document.has_inline_bibliography |= found.has_inline_bibliography
        document.references.extend((mention, path) for mention in found.references)
        document.citations.extend((mention, path) for mention in found.citations)
        document.floats.extend((float_, path) for float_ in found.floats)
        document.notes.extend((note, path) for note in found.notes)
        for label in found.labels:
            document.labels[label.name].append(Place(path, label.line))
        pending = sorted(
            [(heading.line, 0, heading) for heading in found.headings]
            + [(mention.line, 1, mention) for mention in found.texts],
            key=lambda item: item[:2],
        )
        for line, _, item in pending:
            if isinstance(item, Mention):
                self._include(item, path)
            else:
                document.outline.append(
                    OutlineItem(item.level, item.title, item.kind, Place(path, line))
                )

    def _include(self, mention: Mention, source: Path) -> None:
        if "\\" in mention.name:
            return
        target = self.resolve(mention.name, source, (".tex",))
        if target is None:
            self._missing(mention, "text", source)
            return
        if mention.command == "include" and "/" in mention.name:
            self.document.include_folders.add(mention.name.rpartition("/")[0])
        before = len(self.document.outline)
        self._visit(target)
        if len(self.document.outline) == before and target in self.document.files:
            self.document.outline.append(OutlineItem(6, target.name, "file", Place(target, 1)))

    def _collect_files(self, path: Path, found: FileStructure) -> None:
        for mention in found.bibliographies:
            self._attach(mention, path, (".bib",), self.document.bibliographies, "bibliography")
        for mention in found.listings:
            self._attach(mention, path, (), self.document.attachments, "listing")
        for mention in found.graphics:
            if not mention.name.startswith("example-image"):
                self._attach(
                    mention, path, GRAPHICS_SUFFIXES, self.document.graphics, "graphic"
                )

    def _attach(
        self,
        mention: Mention,
        source: Path,
        suffixes: tuple[str, ...],
        found: list[Path],
        kind: str,
    ) -> None:
        if "\\" in mention.name:
            return
        folders = tuple(self.document.graphics_folders) if kind == "graphic" else ()
        target = self.resolve(mention.name, source, suffixes, folders)
        if target is None:
            self._missing(mention, kind, source)
        elif target not in found:
            found.append(target)

    def _missing(self, mention: Mention, kind: str, source: Path) -> None:
        self.document.missing.append(MissingFile(mention.name, kind, Place(source, mention.line)))

    def _collect_entries(self, path: Path) -> None:
        bibliography = self.index.bibliography(path)
        known = {key.lower() for key in self.document.entries}
        for entry in bibliography.entries if bibliography else ():
            if entry.key.lower() in known:
                self.document.duplicate_entries.append((entry, path))
            else:
                known.add(entry.key.lower())
                self.document.entries[entry.key] = (entry, path)

    def resolve(
        self, name: str, source: Path, suffixes: tuple[str, ...], folders: tuple[str, ...] = ()
    ) -> Path | None:
        """Find the file LaTeX would open for ``name``: with each suffix first, then as written."""
        base = str(self.base)
        bases = [base, *(os.path.join(base, folder) for folder in folders), str(source.parent)]
        for folder in dict.fromkeys(bases):
            for candidate in (*(name + suffix for suffix in suffixes), name):
                path = os.path.normpath(os.path.join(folder, candidate))
                if path in self.opened or self.folders.has_file(path):
                    return Path(path)
        return None
