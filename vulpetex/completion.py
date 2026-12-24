"""What to offer while the user types.

``complete`` looks at the line up to the cursor. Inside the argument of a known command it offers
what that argument accepts: labels, citation keys, files, packages. After a backslash it offers
commands. Everything the document itself defines comes before the general vocabulary.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from .i18n import plural, tr
from .index import GRAPHICS_SUFFIXES, Document
from .search import folded
from .structure import (
    BIBLIOGRAPHY_COMMANDS,
    CITATION_COMMANDS,
    GRAPHICS_COMMANDS,
    LISTING_COMMANDS,
    REFERENCE_COMMANDS,
    TEXT_INCLUDES,
)
from .symbols import CATEGORIES
from .vocabulary import (
    BIBLIOGRAPHY_STYLES,
    CLASSES,
    COMMANDS,
    ENVIRONMENTS,
    NUMBERINGS,
    PACKAGES,
    PAGE_STYLES,
    environment_snippet,
)

MAX_ITEMS = 200
WITH_EXTENSION = frozenset({"addbibresource", "addglobalbib", "includepdf"})

_COMMAND = re.compile(r"\\([A-Za-z@]*\*?)$")
_REST_OF_COMMAND = re.compile(r"[A-Za-z@]*\*?")
_REST_OF_NAME = re.compile(r"[^\s{},\\%]*(?=[},])")
_ARGUMENT = re.compile(r"\\([A-Za-z@]+)\*?((?:\[[^\[\]]*\]|\{[^{}]*\})*)\{([^{}]*)$")


@dataclass(frozen=True)
class Item:
    """``label`` and ``detail`` are shown in the list; ``snippet`` is what goes in the text."""

    label: str
    snippet: str
    detail: str = ""
    package: str = ""


@dataclass(frozen=True)
class Completion:
    """The chosen item replaces the line from ``start`` to ``end``, which may pass the cursor."""

    start: int
    end: int
    items: list[Item]


@dataclass(frozen=True)
class Context:
    """What is known where the user is typing.

    ``files`` are the files of the project, ``base`` the folder where LaTeX starts looking for
    them and ``open_environments`` the environments open at the cursor, the innermost first.
    """

    document: Document | None
    base: Path
    files: Sequence[Path] = ()
    open_environments: Sequence[str] = ()


def complete(before: str, after: str, context: Context) -> Completion | None:
    """Return what fits between ``before`` and ``after``, the two parts of the line."""
    if _is_comment(before):
        return None
    argument = _ARGUMENT.search(before)
    if argument:
        return _in_argument(argument, after, context)
    command = _COMMAND.search(before)
    if not command or _is_escaped(before, command.start()):
        return None
    items = _best(_command_items(context), command[1], lambda item: item.label.lstrip("\\"))
    if not items:
        return None
    rest = _REST_OF_COMMAND.match(after).end() if command[1] else 0
    if after[rest : rest + 1] in ("{", "["):
        items = _without_arguments(items)
    return Completion(command.start(), len(before) + rest, items)


def _without_arguments(items: list[Item]) -> list[Item]:
    """Keep only the name of each command, for a place where the arguments already exist."""
    names = (re.match(r"\\(?:[A-Za-z@]+\*?|.)", item.snippet) for item in items)
    return [
        Item(item.label, name[0] if name else item.snippet, item.detail, item.package)
        for item, name in zip(items, names, strict=True)
    ]


def _is_escaped(text: str, position: int) -> bool:
    """Tell whether the backslash at ``position`` is the second half of ``\\\\``."""
    slashes = len(text[:position]) - len(text[:position].rstrip("\\"))
    return slashes % 2 == 1


def _is_comment(before: str) -> bool:
    return any(
        character == "%" and not _is_escaped(before, position)
        for position, character in enumerate(before)
    )


def _in_argument(argument: re.Match[str], after: str, context: Context) -> Completion | None:
    command, written = argument[1], argument[3]
    source = _SOURCES.get(command)
    if source is None:
        return None
    typed = written
    if command not in ("begin", "end", "hyperref") and "," in written:
        typed = written.rpartition(",")[2].lstrip()
    items = _best(source(context, command), typed, lambda item: item.label)
    if not items:
        return None
    rest = _REST_OF_NAME.match(after)
    end = argument.end() + (rest.end() if rest else 0)
    closing = "}"
    if rest and after[rest.end()] == "}":
        end += 1
    elif rest:
        closing = ""
    if command == "begin":
        return Completion(argument.start(), end, items)
    return Completion(
        argument.end() - len(typed),
        end,
        [Item(item.label, item.snippet + closing, item.detail, item.package) for item in items],
    )


def _best(items: Iterable[Item], typed: str, name: Callable[[Item], str]) -> list[Item]:
    """Return the items that match ``typed``: same start, then anywhere, then the detail.

    The order inside each group is the one received. A list whose only entry is exactly what was
    typed would only be in the way, so it counts as empty.
    """
    wanted = folded(typed)
    groups: tuple[list[Item], ...] = ([], [], [], [])
    for item in dict.fromkeys(items):
        shown = name(item)
        if shown.startswith(typed):
            groups[0].append(item)
        elif folded(shown).startswith(wanted):
            groups[1].append(item)
        elif len(wanted) > 1 and wanted in folded(shown):
            groups[2].append(item)
        elif len(wanted) > 2 and wanted in folded(item.detail):
            groups[3].append(item)
    found = [item for group in groups for item in group][:MAX_ITEMS]
    if len(found) == 1 and typed and found[0].snippet.lstrip("\\") == typed:
        return []
    return found


def _command_items(context: Context) -> list[Item]:
    items = []
    document = context.document
    for definition in document.definitions if document else ():
        if not definition.is_environment:
            places = "".join(f"{{‹{number + 1}›}}" for number in range(definition.arguments))
            name = "\\" + definition.name
            shape = name + "{}" * definition.arguments
            items.append(Item(shape, name + places, tr("Defined in this document")))
    items += [Item(command.shape, command.snippet, "", command.package) for command in COMMANDS]
    known = {command.name for command in COMMANDS}
    for _, symbols in CATEGORIES:
        items += [
            Item(symbol.command, symbol.command, symbol.character, symbol.package)
            for symbol in symbols
            if symbol.command.lstrip("\\") not in known
        ]
    return items


def _environments(context: Context, command: str) -> list[Item]:
    if command == "end":
        return [Item(name, name) for name in context.open_environments]
    document = context.document
    items = [
        Item(item.name, environment_snippet(item.name), tr("Defined in this document"))
        for item in (document.definitions if document else ())
        if item.is_environment
    ]
    return items + [Item(item.name, item.snippet, "", item.package) for item in ENVIRONMENTS]


def _labels(context: Context, _command: str) -> list[Item]:
    document = context.document
    if document is None:
        return []
    captions = {item.label: item.caption for item, _ in document.floats if item.label}
    items = []
    for name, places in document.labels.items():
        place = places[0]
        detail = captions.get(name) or tr("{file}, line {line}", file=place.path.name, line=place.line)
        items.append(Item(name, name, detail))
    return items


def _citations(context: Context, _command: str) -> list[Item]:
    document = context.document
    if document is None:
        return []
    return [
        Item(key, key, " · ".join(part for part in (entry.authors, entry.year, entry.title) if part))
        for key, (entry, _) in document.entries.items()
    ]


def _files(*suffixes: str) -> Callable[[Context, str], list[Item]]:
    """Return a source of the project files that end in ``suffixes``, as LaTeX refers to them."""

    def source(context: Context, command: str) -> list[Item]:
        items = []
        for path in context.files:
            if path.suffix.lower() not in suffixes:
                continue
            name = os.path.relpath(path, context.base).replace(os.sep, "/")
            if command not in WITH_EXTENSION and path.suffix.lower() in (".tex", ".bib"):
                name = name[: -len(path.suffix)]
            items.append(Item(name, name))
        return items

    return source


def _graphics(context: Context, _command: str) -> list[Item]:
    """List the images; one inside a folder of ``\\graphicspath`` needs only its name."""
    document = context.document
    folders = [
        Path(os.path.normpath(context.base / folder))
        for folder in (document.graphics_folders if document else ())
    ]
    items = []
    for item in _files(*GRAPHICS_SUFFIXES)(context, "includegraphics"):
        path = Path(os.path.normpath(context.base / item.label))
        inside = next((folder for folder in folders if path.is_relative_to(folder)), None)
        name = path.relative_to(inside).as_posix() if inside else item.label
        items.append(Item(name, name))
    return items


def _described(table: Iterable[tuple[str, str]]) -> Callable[[Context, str], list[Item]]:
    return lambda _context, _command: [Item(name, name, tr(text)) for name, text in table]


def _names(names: Iterable[str]) -> Callable[[Context, str], list[Item]]:
    return lambda _context, _command: [Item(name, name) for name in names]


_SOURCES: dict[str, Callable[[Context, str], list[Item]]] = {
    **dict.fromkeys(REFERENCE_COMMANDS, _labels),
    **dict.fromkeys(CITATION_COMMANDS, _citations),
    **dict.fromkeys(TEXT_INCLUDES, _files(".tex")),
    **dict.fromkeys(BIBLIOGRAPHY_COMMANDS, _files(".bib")),
    **dict.fromkeys(GRAPHICS_COMMANDS, _graphics),
    **dict.fromkeys(LISTING_COMMANDS, _files(".py", ".c", ".cpp", ".h", ".java", ".m", ".r", ".txt")),
    **dict.fromkeys(("begin", "end"), _environments),
    **dict.fromkeys(("usepackage", "RequirePackage"), _described(PACKAGES)),
    **dict.fromkeys(("documentclass", "LoadClass"), _described(CLASSES)),
    "bibliographystyle": _names(BIBLIOGRAPHY_STYLES),
    **dict.fromkeys(("pagestyle", "thispagestyle"), _names(PAGE_STYLES)),
    "pagenumbering": _names(NUMBERINGS),
}


def describe_label(document: Document, name: str) -> str:
    """Return one line about a label for a tooltip: what it marks and where it is."""
    places = document.labels.get(name)
    if not places:
        return tr("The label “{name}” does not exist.", name=name)
    where = tr("{file}, line {line}", file=places[0].path.name, line=places[0].line)
    caption = next((item.caption for item, _ in document.floats if item.label == name), "")
    uses = sum(1 for mention, _ in document.references if mention.name == name)
    used = plural(uses, "used once", "used {count} times")
    return " · ".join(part for part in (caption, where, used) if part)


def describe_entry(document: Document, key: str) -> str:
    """Return the reference behind a citation key for a tooltip."""
    found = document.entries.get(key)
    if found is None:
        return tr("The reference “{name}” does not exist.", name=key)
    entry = found[0]
    head = " ".join(part for part in (entry.authors, f"({entry.year})" if entry.year else "") if part)
    return ". ".join(part for part in (head, entry.title) if part)
