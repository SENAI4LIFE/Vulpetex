"""What one LaTeX file contains: headings, labels, citations, included files, notes.

``scan`` reads a single file and never opens another one; ``index`` joins the files of a
document. Lines are counted from 1. ``start`` and ``end`` delimit the text a rename would
replace, for example the name inside ``\\label{...}``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from .latex import LineMap, group_at, mask, optional_at, skip_spaces, to_plain


def _names(text: str) -> frozenset[str]:
    return frozenset(text.split())


HEADING_LEVELS = {
    "part": -1,
    "chapter": 0,
    "section": 1,
    "subsection": 2,
    "subsubsection": 3,
    "paragraph": 4,
    "subparagraph": 5,
}
FRAME_LEVEL = 4
REFERENCE_COMMANDS = _names(
    "ref pageref eqref autoref nameref cref Cref crefrange Crefrange cpageref Cpageref labelcref "
    "vref Vref vpageref fullref subref hyperref"
)
CITATION_COMMANDS = _names(
    "cite Cite cites Cites citep citet Citep Citet citealt citealp Citealt Citealp citeauthor "
    "Citeauthor citeauthoronline citeyear citeyearpar citefullauthor citeonline citenum citeurl "
    "parencite Parencite textcite Textcite autocite Autocite footcite footcitetext smartcite "
    "supercite fullcite footfullcite citetitle citedate apudonline apud nocite"
)
TEXT_INCLUDES = _names("input include subfile subfileinclude InputIfFileExists")
BIBLIOGRAPHY_COMMANDS = _names("bibliography addbibresource addglobalbib")
GRAPHICS_COMMANDS = _names("includegraphics includesvg includepdf")
LISTING_COMMANDS = _names("lstinputlisting verbatiminput VerbatimInput inputminted")
FLOATS = _names("figure figure* table table* wrapfigure wraptable algorithm listing")
_DEFINING = _names(
    "newcommand renewcommand providecommand DeclareRobustCommand DeclareMathOperator "
    "newenvironment renewenvironment newtheorem NewDocumentCommand NewDocumentEnvironment "
    "def"
)

_COMMAND = re.compile(r"\\([A-Za-z@]+)\*?")
_NOTE = re.compile(
    r"%+[ \t]*(TODO|FIXME|XXX|FAZER|PENDENTE|REVISAR)\b[ \t]*[:\-]?[ \t]*(.*)", re.IGNORECASE
)
_NAME = re.compile(r"[^,\s][^,]*[^,\s]|[^,\s]")
_BEGIN = re.compile(r"\\(begin|end)\s*\{([^{}]*)\}")
_DEFINED_NAME = re.compile(r"\s*\{?\s*\\([A-Za-z@]+)\s*\}?")
_FRAME_TITLE = re.compile(r"\\frametitle\s*(?:<[^>]*>)?")


@dataclass(frozen=True)
class Heading:
    """A sectioning command or a presentation slide."""

    level: int
    title: str
    line: int
    kind: str


@dataclass(frozen=True)
class Mention:
    """A name written in the source: a label, a reference, a citation key or a file path."""

    command: str
    name: str
    line: int
    start: int
    end: int


@dataclass(frozen=True)
class Note:
    text: str
    line: int


@dataclass(frozen=True)
class Float:
    """A figure, table or similar environment that has a caption or a label."""

    kind: str
    caption: str
    label: str
    line: int


@dataclass(frozen=True)
class Definition:
    """A command, environment or theorem the document defines."""

    name: str
    is_environment: bool
    arguments: int
    line: int


@dataclass(frozen=True)
class Unbalanced:
    """An environment that is opened and not closed, or closed and not opened."""

    name: str
    line: int
    closes: str = ""
    closing_line: int = 0


@dataclass
class FileStructure:
    headings: list[Heading] = field(default_factory=list)
    labels: list[Mention] = field(default_factory=list)
    references: list[Mention] = field(default_factory=list)
    citations: list[Mention] = field(default_factory=list)
    texts: list[Mention] = field(default_factory=list)
    graphics: list[Mention] = field(default_factory=list)
    bibliographies: list[Mention] = field(default_factory=list)
    listings: list[Mention] = field(default_factory=list)
    graphics_folders: list[str] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    floats: list[Float] = field(default_factory=list)
    definitions: list[Definition] = field(default_factory=list)
    unbalanced: list[Unbalanced] = field(default_factory=list)
    packages: list[str] = field(default_factory=list)
    document_class: str = ""
    has_document: bool = False
    has_inline_bibliography: bool = False


class _Scanner:
    """Reads one file.

    An argument that never closes is searched to the end of the text. A damaged or hostile file
    with thousands of them would take minutes, so after ``MAX_UNCLOSED`` only the next
    ``SHORT_REACH`` characters count.
    """

    MAX_UNCLOSED = 50
    SHORT_REACH = 1000

    def __init__(self, text: str) -> None:
        self.text = text
        self.masked = mask(text)
        self.lines = LineMap(text)
        self.found = FileStructure()
        self._unclosed = 0

    def scan(self) -> FileStructure:
        for match in _COMMAND.finditer(self.masked):
            handler = _HANDLERS.get(match[1])
            if handler is not None:
                handler(self, match)
        self._notes()
        self._environments()
        return self.found

    def _label(self, match: re.Match[str]) -> None:
        self.found.labels.extend(self._mentions("label", match.end(), single=True))

    def _text(self, match: re.Match[str]) -> None:
        self.found.texts.extend(self._mentions(match[1], match.end(), single=True))

    def _bibliography(self, match: re.Match[str]) -> None:
        position = self._after_optional(match.end())
        self.found.bibliographies.extend(self._mentions(match[1], position))

    def _graphic(self, match: re.Match[str]) -> None:
        position = self._after_optional(match.end())
        self.found.graphics.extend(self._mentions(match[1], position, single=True))

    def _bibitem(self, _match: re.Match[str]) -> None:
        self.found.has_inline_bibliography = True

    def _package(self, match: re.Match[str]) -> None:
        position = self._after_optional(match.end())
        names = [mention.name for mention in self._mentions(match[1], position)]
        if "xcolor" in names and "table" in self.masked[match.end() : position]:
            names.append("colortbl")
        self.found.packages.extend(names)

    def _document_class(self, match: re.Match[str]) -> None:
        position = self._after_optional(match.end())
        for mention in self._mentions(match[1], position, single=True):
            self.found.document_class = mention.name

    def _group(self, position: int) -> tuple[int, int] | None:
        return self._argument(group_at, "{", position)

    def _optional(self, position: int) -> tuple[int, int] | None:
        return self._argument(optional_at, "[", position)

    def _argument(
        self, find: Callable[..., tuple[int, int] | None], opener: str, position: int
    ) -> tuple[int, int] | None:
        longest = None if self._unclosed < self.MAX_UNCLOSED else self.SHORT_REACH
        span = find(self.masked, position, longest)
        if span is None and self.masked.startswith(opener, skip_spaces(self.masked, position)):
            self._unclosed += 1
        return span

    def _after_optional(self, position: int) -> int:
        """Skip any ``[...]`` arguments that come before the braces."""
        while span := self._optional(position):
            position = span[1] + 1
        return position

    def _mentions(self, command: str, position: int, *, single: bool = False) -> list[Mention]:
        """Return the names in the next argument; ``single`` keeps commas as part of the name."""
        span = self._group(position)
        if span is None:
            return []
        content = self.masked[span[0] : span[1]]
        if single:
            stripped = content.strip()
            if not stripped or "#" in stripped:
                return []
            offset = span[0] + content.index(stripped)
            return [self._mention(command, stripped, offset)]
        return [
            self._mention(command, match[0], span[0] + match.start())
            for match in _NAME.finditer(content)
            if "#" not in match[0]
        ]

    def _mention(self, command: str, name: str, offset: int) -> Mention:
        return Mention(command, name, self.lines.line(offset), offset, offset + len(name))

    def _heading(self, match: re.Match[str]) -> None:
        """Record a heading; a title with ``#`` belongs to a macro definition, not to the text."""
        name = match[1]
        span = self._group(self._after_optional(match.end()))
        if span is None or "#" in self.masked[span[0] : span[1]]:
            return
        title = to_plain(self.masked[span[0] : span[1]])
        line = self.lines.line(match.start())
        self.found.headings.append(Heading(HEADING_LEVELS[name], title, line, name))

    def _reference(self, match: re.Match[str]) -> None:
        name, end = match[1], match.end()
        if name == "hyperref":
            span = self._optional(end)
            if span and "=" not in self.masked[span[0] : span[1]]:
                target = self.masked[span[0] : span[1]]
                self.found.references.append(self._mention(name, target, span[0]))
            return
        position = self._after_optional(end)
        self.found.references.extend(self._mentions(name, position))
        if name in ("crefrange", "Crefrange") and (first := self._group(position)):
            self.found.references.extend(self._mentions(name, first[1] + 1))

    def _citation(self, match: re.Match[str]) -> None:
        """Record the keys of a citation; ``\\cites`` and ``\\apud`` repeat their arguments."""
        name = match[1]
        repeats = name.lower() == "cites" or name.startswith("apud")
        position = self._after_optional(match.end())
        while span := self._group(position):
            keys = self._mentions(name, position)
            self.found.citations.extend(key for key in keys if key.name != "*")
            position = span[1] + 1
            if not repeats or self.masked[position : position + 1] not in ("{", "["):
                break
            position = self._after_optional(position)

    def _import(self, match: re.Match[str]) -> None:
        folder = self._group(match.end())
        file = self._group(folder[1] + 1) if folder else None
        if folder and file:
            directory = self.masked[folder[0] : folder[1]].strip().rstrip("/")
            path = f"{directory}/{self.masked[file[0] : file[1]].strip()}"
            line = self.lines.line(folder[0])
            self.found.texts.append(Mention(match[1], path, line, folder[0], file[1]))

    def _listing(self, match: re.Match[str]) -> None:
        name = match[1]
        position = self._after_optional(match.end())
        if name == "inputminted" and (language := self._group(position)):
            position = language[1] + 1
        self.found.listings.extend(self._mentions(name, position, single=True))

    def _graphics_path(self, match: re.Match[str]) -> None:
        span = self._group(match.end())
        position = span[0] if span else 0
        while span and position < span[1] and (inner := self._group(position)):
            self.found.graphics_folders.append(self.masked[inner[0] : inner[1]].strip())
            position = inner[1] + 1

    def _definition(self, command: re.Match[str]) -> None:
        name, end = command[1], command.end()
        masked = self.masked
        line = self.lines.line(end)
        if name in ("newenvironment", "renewenvironment", "newtheorem", "NewDocumentEnvironment"):
            span = self._group(end)
            if span is None:
                return
            count = 0 if name == "newtheorem" else self._argument_count(name, span[1] + 1)
            defined = masked[span[0] : span[1]].strip()
            if defined:
                self.found.definitions.append(Definition(defined, True, count, line))
            return
        match = _DEFINED_NAME.match(masked, end)
        if match is None:
            return
        if name == "def":
            opening = masked.find("{", match.end())
            count = masked.count("#", match.end(), opening) if opening >= 0 else 0
        elif name == "DeclareMathOperator":
            count = 0
        else:
            count = self._argument_count(name, match.end())
        self.found.definitions.append(Definition(match[1], False, count, line))

    def _argument_count(self, name: str, position: int) -> int:
        if name.startswith("NewDocument"):
            span = self._group(position)
            specification = self.masked[span[0] : span[1]] if span else ""
            return len(re.findall(r"(?<![A-Za-z])m(?![A-Za-z])", re.sub(r"\{.*?\}", "", specification)))
        span = self._optional(position)
        digits = self.masked[span[0] : span[1]].strip() if span else ""
        if not digits.isdigit():
            return 0
        has_default = span is not None and self._optional(span[1] + 1) is not None
        return int(digits) - has_default

    def _todo(self, match: re.Match[str]) -> None:
        span = self._group(self._after_optional(match.end()))
        if span:
            text = to_plain(self.masked[span[0] : span[1]])
            self.found.notes.append(Note(text, self.lines.line(match.start())))

    def _notes(self) -> None:
        """Collect comments such as ``% TODO: ...``; an escaped ``\\%`` survives the mask."""
        for match in _NOTE.finditer(self.text):
            if self.masked[match.start()] == "%":
                continue
            text = match[2].strip() or match[1].upper()
            self.found.notes.append(Note(text, self.lines.line(match.start())))
        self.found.notes.sort(key=lambda note: note.line)

    def _environments(self) -> None:
        """Pair ``\\begin`` with ``\\end`` and collect floats, slides and mismatches."""
        opened: list[tuple[str, int, int]] = []
        for match in _BEGIN.finditer(self.masked):
            name = match[2].strip()
            line = self.lines.line(match.start())
            if match[1] == "begin":
                opened.append((name, line, match.end()))
                if name == "document":
                    self.found.has_document = True
                continue
            if not any(entry[0] == name for entry in opened):
                self.found.unbalanced.append(Unbalanced("", line, name, line))
                continue
            while opened[-1][0] != name:
                missing, opened_at, _ = opened.pop()
                self.found.unbalanced.append(Unbalanced(missing, opened_at, name, line))
            _, begin_line, content = opened.pop()
            self._environment(name, begin_line, content, match.start())
        self.found.unbalanced.extend(Unbalanced(name, line) for name, line, _ in opened)
        self.found.headings.sort(key=lambda heading: heading.line)
        self.found.floats.sort(key=lambda float_: float_.line)

    def _environment(self, name: str, line: int, start: int, end: int) -> None:
        if name == "frame":
            self._frame(line, start, end)
        elif name in FLOATS:
            body = self.masked[start:end]
            caption = re.search(r"\\caption\*?", body)
            label = re.search(r"\\label\s*\{([^{}]*)\}", body)
            span = None
            if caption:
                span = self._group(self._after_optional(start + caption.end()))
            if span or label:
                text = to_plain(self.masked[span[0] : span[1]]) if span else ""
                self.found.floats.append(
                    Float(name.rstrip("*"), text, label[1].strip() if label else "", line)
                )

    def _frame(self, line: int, start: int, end: int) -> None:
        position = self._after_optional(start)
        span = self._group(position)
        between = self.masked[position : span[0] - 1] if span else ""
        if span is None or "\n" in between:
            title = _FRAME_TITLE.search(self.masked, start, end)
            span = self._group(self._after_optional(title.end())) if title else None
        if span and span[1] <= end:
            text = to_plain(self.masked[span[0] : span[1]])
            self.found.headings.append(Heading(FRAME_LEVEL, text, line, "frame"))


def _handlers() -> dict[str, Callable[[_Scanner, re.Match[str]], None]]:
    """Map each command name to the method that reads its arguments."""
    groups = (
        (HEADING_LEVELS, _Scanner._heading),
        (("label",), _Scanner._label),
        (REFERENCE_COMMANDS, _Scanner._reference),
        (CITATION_COMMANDS, _Scanner._citation),
        (TEXT_INCLUDES, _Scanner._text),
        (("import", "subimport"), _Scanner._import),
        (BIBLIOGRAPHY_COMMANDS, _Scanner._bibliography),
        (GRAPHICS_COMMANDS, _Scanner._graphic),
        (LISTING_COMMANDS, _Scanner._listing),
        (("graphicspath",), _Scanner._graphics_path),
        (("bibitem",), _Scanner._bibitem),
        (("usepackage", "RequirePackage"), _Scanner._package),
        (("documentclass", "documentstyle"), _Scanner._document_class),
        (_DEFINING, _Scanner._definition),
        (("todo",), _Scanner._todo),
    )
    return {name: handler for names, handler in groups for name in names}


_HANDLERS = _handlers()


def scan(text: str) -> FileStructure:
    """Return the structure of one LaTeX source text."""
    return _Scanner(text).scan()
