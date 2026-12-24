"""Reading and writing BibTeX databases.

The reader follows BibTeX itself: braces are counted even after a backslash, field names and
entry types ignore case, and text between entries is a comment. A malformed entry is reported
and skipped up to the next line that starts with ``@``, so one mistake does not hide the rest.

A value that never closes is searched to the end of the text. After ``MAX_UNCLOSED`` of them only
the next ``SHORT_REACH`` characters count, or a damaged file would take minutes.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field

from .i18n import tr
from .latex import LineMap, to_plain
from .search import folded

MONTHS = {
    "jan": "January",
    "feb": "February",
    "mar": "March",
    "apr": "April",
    "may": "May",
    "jun": "June",
    "jul": "July",
    "aug": "August",
    "sep": "September",
    "oct": "October",
    "nov": "November",
    "dec": "December",
}
ENTRY_FIELDS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "article": (("author", "title", "journal", "year"), ("volume", "number", "pages", "doi")),
    "book": (("author", "title", "publisher", "year"), ("address", "edition", "isbn")),
    "inproceedings": (("author", "title", "booktitle", "year"), ("pages", "address", "doi")),
    "incollection": (
        ("author", "title", "booktitle", "publisher", "year"),
        ("editor", "pages", "address"),
    ),
    "mastersthesis": (("author", "title", "school", "year"), ("address", "url")),
    "phdthesis": (("author", "title", "school", "year"), ("address", "url")),
    "techreport": (("author", "title", "institution", "year"), ("number", "url")),
    "misc": (("author", "title", "year"), ("howpublished", "url", "note")),
}

MAX_UNCLOSED = 50
SHORT_REACH = 10_000

_ENTRY = re.compile(r"@\s*([A-Za-z]+)\s*([{(])")
_FIELD_NAME = re.compile(r"\s*([^\s=,{}()\"#%']+)\s*=\s*")
_BARE_VALUE = re.compile(r"[^\s,#{}()\"]+")
_AND = re.compile(r"[{}]|\s+and\s+", re.IGNORECASE)
_YEAR = re.compile(r"\d{4}")
_KEY_FORBIDDEN = re.compile(r"[\s,{}()\"#%'=\\~]")


@dataclass(frozen=True)
class Entry:
    """One reference; ``start`` and ``end`` delimit its key and ``span`` the whole entry."""

    kind: str
    key: str
    fields: Mapping[str, str]
    line: int
    start: int
    end: int
    span: tuple[int, int]

    def plain(self, name: str) -> str:
        """Return a field as readable text, or an empty string."""
        return to_plain(self.fields.get(name, ""))

    @property
    def title(self) -> str:
        return self.plain("title")

    @property
    def year(self) -> str:
        match = _YEAR.search(self.fields.get("year", "") or self.fields.get("date", ""))
        return match[0] if match else ""

    @property
    def authors(self) -> str:
        """Return the surnames in short form: ``Knuth``, ``Knuth, Lamport`` or ``Knuth et al.``"""
        names = surnames(self.fields.get("author", "") or self.fields.get("editor", ""))
        return f"{names[0]} et al." if len(names) > 2 else ", ".join(names)


@dataclass(frozen=True)
class Defect:
    message: str
    line: int


@dataclass
class Bibliography:
    entries: list[Entry] = field(default_factory=list)
    defects: list[Defect] = field(default_factory=list)


class _Malformed(Exception):
    """Internal: the current entry cannot be read; carries the offset of the mistake."""

    def __init__(self, message: str, offset: int) -> None:
        super().__init__(message)
        self.offset = offset


class _Reader:
    def __init__(self, text: str) -> None:
        self.text = text
        self.lines = LineMap(text)
        self.strings = dict(MONTHS)
        self.unclosed = 0
        self.result = Bibliography()

    def read(self) -> Bibliography:
        position = 0
        while match := _ENTRY.search(self.text, position):
            try:
                position = self._item(match)
            except _Malformed as error:
                self.result.defects.append(Defect(str(error), self.lines.line(error.offset)))
                following = self.text.find("\n@", match.end())
                position = following if following >= 0 else len(self.text)
        return self.result

    def _item(self, match: re.Match[str]) -> int:
        kind = match[1].lower()
        closer = "}" if match[2] == "{" else ")"
        if kind == "comment":
            return match.end()
        if kind == "preamble":
            _, position = self._value(match.end())
            return position
        if kind == "string":
            fields, position = self._fields(match.end(), closer, match.start())
            self.strings.update(fields)
            return position
        start = match.end()
        while start < len(self.text) and self.text[start].isspace():
            start += 1
        end = start
        stops = ',{}\n"' + ("()" if closer == ")" else "")
        while end < len(self.text) and self.text[end] not in stops:
            end += 1
        key = self.text[start:end].rstrip()
        if not key or "=" in key:
            raise _Malformed(tr("This entry has no key."), match.start())
        position = end
        while position < len(self.text) and self.text[position].isspace():
            position += 1
        if self.text[position : position + 1] == closer:
            fields, position = {}, position + 1
        elif self.text[position : position + 1] == ",":
            fields, position = self._fields(position + 1, closer, match.start())
        else:
            raise _Malformed(tr("A comma is missing after the key “{key}”.", key=key), start)
        line = self.lines.line(match.start())
        span = match.start(), position
        self.result.entries.append(Entry(kind, key, fields, line, start, start + len(key), span))
        return position

    def _fields(self, position: int, closer: str, opening: int) -> tuple[dict[str, str], int]:
        """Read ``name = value`` pairs up to ``closer``; return them and the offset after it."""
        fields: dict[str, str] = {}
        while True:
            while position < len(self.text) and (
                self.text[position].isspace() or self.text[position] == ","
            ):
                position += 1
            if position >= len(self.text):
                raise _Malformed(tr("This entry is not closed."), opening)
            if self.text[position] == closer:
                return fields, position + 1
            match = _FIELD_NAME.match(self.text, position)
            if match is None:
                raise _Malformed(tr("A field name or a comma is missing."), position)
            value, position = self._value(match.end())
            fields.setdefault(match[1].lower(), value)

    def _value(self, position: int) -> tuple[str, int]:
        """Read one value: pieces in braces, quotes or bare, joined by ``#``."""
        pieces: list[str] = []
        while True:
            while position < len(self.text) and self.text[position].isspace():
                position += 1
            character = self.text[position : position + 1]
            if character == "{":
                end = self._closing(position)
                pieces.append(self.text[position + 1 : end])
                position = end + 1
            elif character == '"':
                end = self._closing_quote(position)
                pieces.append(self.text[position + 1 : end])
                position = end + 1
            else:
                match = _BARE_VALUE.match(self.text, position)
                if match is None:
                    raise _Malformed(tr("A field has no value."), position)
                pieces.append(self.strings.get(match[0].lower(), match[0]))
                position = match.end()
            following = position
            while following < len(self.text) and self.text[following].isspace():
                following += 1
            if self.text[following : following + 1] != "#":
                return "".join(pieces), position
            position = following + 1

    def _closing(self, opening: int) -> int:
        depth = 0
        for match in re.compile(r"[{}]").finditer(self.text, opening, self._reach(opening)):
            depth += 1 if match[0] == "{" else -1
            if depth == 0:
                return match.start()
        self.unclosed += 1
        raise _Malformed(tr("A brace is not closed."), opening)

    def _closing_quote(self, opening: int) -> int:
        depth = 0
        for match in re.compile(r'[{}"]').finditer(self.text, opening + 1, self._reach(opening)):
            if match[0] == '"' and depth == 0:
                return match.start()
            depth += {"{": 1, "}": -1}.get(match[0], 0)
        self.unclosed += 1
        raise _Malformed(tr("A quotation mark is not closed."), opening)

    def _reach(self, opening: int) -> int:
        return len(self.text) if self.unclosed < MAX_UNCLOSED else opening + SHORT_REACH


def parse(text: str) -> Bibliography:
    """Read a BibTeX database; mistakes are listed in ``defects`` instead of being raised."""
    return _Reader(text).read()


def surnames(names: str) -> list[str]:
    """Return the surnames in a BibTeX name list, in order, as readable text."""
    found = []
    for name in _split_names(names.strip()):
        surname = name.split(",")[0] if "," in name else _last_word(name)
        found.append(to_plain(surname))
    return [name for name in found if name]


def _split_names(names: str) -> list[str]:
    """Split at each ``and`` outside braces, which keep the name of an institution whole."""
    found, depth, start = [], 0, 0
    for match in _AND.finditer(names):
        if match[0] in "{}":
            depth += 1 if match[0] == "{" else -1
        elif depth <= 0:
            found.append(names[start : match.start()])
            start = match.end()
    return [name for name in [*found, names[start:]] if name]


def _last_word(name: str) -> str:
    """Return the last word of ``name``; words inside braces stay together."""
    depth = 0
    for index in range(len(name) - 1, -1, -1):
        character = name[index]
        if character == "}":
            depth += 1
        elif character == "{":
            depth -= 1
        elif character.isspace() and depth == 0:
            return name[index + 1 :]
    return name


def suggest_key(author: str, year: str, title: str, taken: Collection[str]) -> str:
    """Return a free key such as ``knuth1984`` or ``knuth1984b``, in plain ASCII letters.

    BibTeX compares keys without regard to case, so ``taken`` is compared the same way.
    """
    names = surnames(author)
    words = re.findall(r"\w+", to_plain(title))
    base = names[0] if names else next((word for word in words if len(word) > 3), "ref")
    letters = re.sub(r"[^a-z0-9]", "", folded(base)) or "ref"
    stem = letters + "".join(_YEAR.findall(year)[:1])
    used = {key.lower() for key in taken}
    if stem not in used:
        return stem
    suffixes = (chr(letter) for letter in range(ord("b"), ord("z") + 1))
    numbered = (str(number) for number in range(2, len(used) + 3))
    candidates: Iterable[str] = (stem + suffix for group in (suffixes, numbered) for suffix in group)
    return next(candidate for candidate in candidates if candidate not in used)


def is_valid_key(key: str) -> bool:
    """Tell whether BibTeX and LaTeX both accept ``key``."""
    return bool(key) and not _KEY_FORBIDDEN.search(key)


def format_entry(kind: str, key: str, fields: Mapping[str, str]) -> str:
    """Return an entry ready to be added to a database, without the empty fields."""
    filled = [(name, value.strip()) for name, value in fields.items() if value.strip()]
    width = max((len(name) for name, _ in filled), default=0)
    lines = [f"  {name:<{width}} = {{{value}}}," for name, value in filled]
    return "\n".join([f"@{kind}{{{key},", *lines, "}"]) + "\n"
