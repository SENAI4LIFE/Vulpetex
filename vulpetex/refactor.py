"""Changes that touch several files: renaming files, labels and citation keys.

Each function returns the edits instead of writing them, so that the interface can apply them to
open editors, where they can be undone, and to files on disk.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .index import GRAPHICS_SUFFIXES, Document, SourceIndex, normalized
from .latex import mask
from .structure import FileStructure, Mention

_LOADS = re.compile(
    r"\\(documentclass|usepackage|RequirePackage)\s*(?:\[[^\]]*\]\s*)?\{[^{}]*\}"
)


@dataclass(frozen=True)
class Edit:
    """Replace the text between two offsets of a file."""

    path: Path
    start: int
    end: int
    text: str


def apply(text: str, edits: Iterable[Edit]) -> str:
    """Return ``text`` with the edits applied; their offsets refer to the original text."""
    for edit in sorted(edits, key=lambda item: item.start, reverse=True):
        text = text[: edit.start] + edit.text + text[edit.end :]
    return text


def label_edits(document: Document, sources: SourceIndex, old: str, new: str) -> list[Edit]:
    """Return the edits that rename a label where it is defined and where it is used."""
    edits = []
    for path in document.files:
        found = sources.structure(path)
        for mention in [*found.labels, *found.references] if found else ():
            if mention.name == old:
                edits.append(Edit(path, mention.start, mention.end, new))
    return edits


def citation_edits(document: Document, sources: SourceIndex, old: str, new: str) -> list[Edit]:
    """Return the edits that rename a citation key in the databases and in the text."""
    edits = [
        Edit(path, mention.start, mention.end, new)
        for mention, path in document.citations
        if mention.name.lower() == old.lower()
    ]
    for path in document.bibliographies:
        bibliography = sources.bibliography(path)
        for entry in bibliography.entries if bibliography else ():
            if entry.key.lower() == old.lower():
                edits.append(Edit(path, entry.start, entry.end, new))
    return edits


def move_edits(
    files: Iterable[Path], sources: SourceIndex, old: Path, new: Path, base: Path
) -> list[Edit]:
    """Return the edits that keep ``files`` pointing at an item moved from ``old`` to ``new``.

    ``old`` may be a file or a folder and must still exist. ``base`` is the folder of the main
    file, where LaTeX starts looking; a ``\\graphicspath`` in any of ``files`` counts for all of
    them. A path is written again in the style it had: without the extension when it had none,
    and relative to the same graphics folder when that still works.
    ``\\import`` splits a path in two arguments and is left as it is.
    """
    edits = []
    structures = {path: found for path in files if (found := sources.structure(path)) is not None}
    graphics = tuple(
        dict.fromkeys(name for found in structures.values() for name in found.graphics_folders)
    )
    for path, found in structures.items():
        for mention, suffixes, folders in _paths_in(found, graphics):
            if mention.command in ("import", "subimport") or "\\" in mention.name:
                continue
            target, origin = _resolve(mention.name, suffixes, folders, base, path.parent)
            if target is None or not (target == old or target.is_relative_to(old)):
                continue
            moved = new if target == old else new / target.relative_to(old)
            source_folder = path.parent
            if path.is_relative_to(old):
                source_folder = (new / path.relative_to(old)).parent
            start = source_folder if origin == path.parent and origin != base else origin
            name = _written(moved, start, base, keeps_suffix=_has_suffix(mention.name, suffixes))
            if name != mention.name:
                edits.append(Edit(path, mention.start, mention.end, name))
    return edits


def _paths_in(
    found: FileStructure, graphics_folders: tuple[str, ...]
) -> Iterable[tuple[Mention, tuple[str, ...], tuple[str, ...]]]:
    """Return each path with the suffixes and the extra folders LaTeX tries for it."""
    yield from ((mention, (".tex",), ()) for mention in found.texts)
    yield from ((mention, GRAPHICS_SUFFIXES, graphics_folders) for mention in found.graphics)
    yield from ((mention, (".bib",), ()) for mention in found.bibliographies)
    yield from ((mention, (), ()) for mention in found.listings)


def _resolve(
    name: str, suffixes: tuple[str, ...], folders: tuple[str, ...], base: Path, nearby: Path
) -> tuple[Path | None, Path]:
    """Return the file or folder behind ``name`` and the folder it was found from."""
    for origin in dict.fromkeys([base, *(normalized(base / item) for item in folders), nearby]):
        for candidate in (*(name + suffix for suffix in suffixes), name):
            path = normalized(origin / candidate)
            if path.is_file():
                return path, origin
    return None, base


def _has_suffix(name: str, suffixes: tuple[str, ...]) -> bool:
    return not suffixes or PurePosixPath(name).suffix.lower() in suffixes


def _written(target: Path, origin: Path, base: Path, *, keeps_suffix: bool) -> str:
    """Return ``target`` as LaTeX expects it, from ``origin`` or, if it left that, ``base``."""
    start = origin if target.is_relative_to(origin) else base
    relative = Path(os.path.relpath(target, start))
    return (relative if keeps_suffix else relative.with_suffix("")).as_posix()


def package_edit(source: str, path: Path, package: str) -> Edit | None:
    """Return the edit that loads ``package`` in the preamble of ``source``.

    The line goes after the last ``\\usepackage``, or after ``\\documentclass`` when there is none.
    ``None`` means that the file has no preamble.
    """
    masked = mask(source)
    body = masked.find("\\begin{document}")
    preamble = masked[: body if body >= 0 else len(masked)]
    loads = list(_LOADS.finditer(preamble))
    if not loads:
        return None
    packages = [match for match in loads if match[1] != "documentclass"]
    end = (packages or loads)[-1].end()
    line_end = source.find("\n", end)
    position = line_end if line_end >= 0 else len(source)
    return Edit(path, position, position, f"\n\\usepackage{{{package}}}")
