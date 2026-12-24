"""Splitting one line of source into the parts that are colored in the editor.

A line is read with the state in which the previous one ended, a number that the editor stores
with each paragraph. What no token covers is prose: the spelling checker and the word count look
only at that, so both ignore commands, formulas and names in the same way.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from enum import Enum, auto

from .latex import VERBATIM_ENVIRONMENTS
from .structure import (
    BIBLIOGRAPHY_COMMANDS,
    CITATION_COMMANDS,
    GRAPHICS_COMMANDS,
    HEADING_LEVELS,
    LISTING_COMMANDS,
    REFERENCE_COMMANDS,
    TEXT_INCLUDES,
)


class Kind(Enum):
    """``TITLE`` is prose; every other kind is not."""

    COMMAND = auto()
    HEADING = auto()
    TITLE = auto()
    ENVIRONMENT = auto()
    REFERENCE = auto()
    NAME = auto()
    MATH = auto()
    MATH_COMMAND = auto()
    SYMBOL = auto()
    COMMENT = auto()
    VERBATIM = auto()


Token = tuple[int, int, Kind]

NORMAL = 0
PREAMBLE = 1 << 12
ALL = 9

MATH_ENVIRONMENTS = tuple(
    name + star
    for name in (
        "equation", "align", "gather", "multline", "eqnarray", "flalign", "alignat",
        "displaymath", "math", "dmath", "IEEEeqnarray",
    )
    for star in ("", "*")
)  # fmt: skip
_INLINE, _DISPLAY, _PARENTHESES, _BRACKETS = 1, 2, 3, 4
_MATH_ENVIRONMENT = 10
VERBATIM = 100
_CLOSERS = {_PARENTHESES: "\\)", _BRACKETS: "\\]"}

_LINKS = frozenset({"label", *REFERENCE_COMMANDS, *CITATION_COMMANDS, "bibitem"})
_ONLY_NAMES = """
    documentclass usepackage RequirePackage bibliographystyle pagestyle thispagestyle
    pagenumbering vspace hspace setlength addtolength setcounter addtocounter stepcounter
    newcounter newlength color definecolor selectlanguage fontsize hypersetup geometry
    newgeometry index gls Gls glspl Glspl acrshort acrlong acrfull graphicspath newcommand
    renewcommand providecommand DeclareMathOperator newenvironment renewenvironment
    newcolumntype rule cline cmidrule linespread setstretch setlist captionsetup lstset tcbset
    tikzset pgfplotsset sisetup usetikzlibrary usetheme usecolortheme usefonttheme
    setbeamertemplate setbeamercolor setbeamerfont si SI num qty unit ang ce rowcolor cellcolor
    columncolor pagecolor theoremstyle numberwithin url nolinkurl path arabic roman Roman alph
    Alph hyphenation setmainfont setsansfont setmonofont babelprovide includeonly makebox
    addtocontents pdfbookmark AtBeginDocument
"""
_ONE_NAME = """
    href textcolor foreignlanguage parbox scalebox rotatebox raisebox newtheorem colorbox
    captionof hyperlink hypertarget addcontentsline
"""
_NAMES: dict[str, int] = {
    **dict.fromkeys(_ONLY_NAMES.split(), ALL),
    **dict.fromkeys(TEXT_INCLUDES | BIBLIOGRAPHY_COMMANDS, ALL),
    **dict.fromkeys(GRAPHICS_COMMANDS | LISTING_COMMANDS, ALL),
    **dict.fromkeys(_ONE_NAME.split(), 1),
    **dict.fromkeys(("multicolumn", "multirow", "resizebox", "fcolorbox"), 2),
}
_INLINE_VERBATIM = re.compile(
    r"\\(?:verb\*?|lstinline(?:\[[^\]]*\])?|mintinline(?:\[[^\]]*\])?\{[^}]*\})([^A-Za-z\s*\[])"
)
_STEP = re.compile(r"\\(?:[A-Za-z@]+\*?|.|$)|%|\$\$?|[{}&~^_#]")
_ROW_SPACE = re.compile(r"\*?\s*\[[^\[\]]*\]")
_CLOSING = {"{": "}", "[": "]"}


def scan_line(line: str, state: int = NORMAL) -> tuple[list[Token], int]:
    """Return the tokens of ``line``, in order, and the state for the next line."""
    return _Line(line, state).scan()


class _Line:
    """Reads one line.

    A group that does not close here is searched to the end of the line, so a line with
    thousands of them would take seconds; after ``MAX_UNCLOSED`` no other group is marked.
    """

    MAX_UNCLOSED = 50

    def __init__(self, line: str, state: int) -> None:
        self.line = line
        self.preamble = state & PREAMBLE
        self.mode = state & ~PREAMBLE
        self.tokens: list[Token] = []
        self.position = 0
        self._unclosed = 0

    def scan(self) -> tuple[list[Token], int]:
        line = self.line
        if self.mode >= VERBATIM and not self._leave_verbatim():
            return self.tokens, self.mode | self.preamble
        if self.mode == _INLINE and not line.strip():
            self.mode = NORMAL
        while step := _STEP.search(line, self.position):
            self._skip_to(step.start())
            word = step[0]
            if word == "%":
                self._add(len(line), Kind.COMMENT)
                break
            if word[0] == "$":
                self._dollar(word)
            elif word[0] != "\\":
                self._add(step.end(), Kind.MATH if self.mode else Kind.SYMBOL)
            elif len(word) == 2 and not word[1].isalpha():
                self._punctuation(word)
            else:
                self._command(step.end(), word[1:])
            if self.mode >= VERBATIM:
                break
        self._skip_to(len(line))
        return self.tokens, self.mode | self.preamble

    def _add(self, end: int, kind: Kind) -> None:
        if end > self.position:
            start = self.position
            if self.tokens and kind is Kind.MATH and self.tokens[-1][2] is kind:
                last = self.tokens[-1]
                if last[0] + last[1] == start:
                    start = self.tokens.pop()[0]
            self.tokens.append((start, end - start, kind))
        self.position = end

    def _skip_to(self, end: int) -> None:
        """Advance over text without marks, which is part of the formula in math mode."""
        if self.mode and self.mode < VERBATIM:
            self._add(end, Kind.MATH)
        else:
            self.position = max(end, self.position)

    def _leave_verbatim(self) -> bool:
        closing = f"\\end{{{VERBATIM_ENVIRONMENTS[self.mode - VERBATIM]}}}"
        end = self.line.find(closing)
        self._add(len(self.line) if end < 0 else end, Kind.VERBATIM)
        if end < 0:
            return False
        self.mode = NORMAL
        return True

    def _dollar(self, word: str) -> None:
        if self.mode == _INLINE:
            word = "$"
        self._add(self.position + len(word), Kind.MATH)
        opened = _INLINE if word == "$" else _DISPLAY
        if self.mode == NORMAL:
            self.mode = opened
        elif self.mode == opened:
            self.mode = NORMAL

    def _punctuation(self, word: str) -> None:
        """Handle a backslash followed by a character that is not a letter."""
        was_math = self.mode
        if self.mode == NORMAL and word in ("\\(", "\\["):
            self.mode = _PARENTHESES if word == "\\(" else _BRACKETS
        elif _CLOSERS.get(self.mode) == word:
            self.mode = NORMAL
        is_delimiter = self.mode != was_math
        kind = Kind.MATH if is_delimiter else Kind.MATH_COMMAND if was_math else Kind.COMMAND
        self._add(self.position + 2, kind)
        if word == "\\\\" and not was_math:
            space = _ROW_SPACE.match(self.line, self.position)
            self._add(space.end() if space else self.position, Kind.NAME)

    def _command(self, end: int, name: str) -> None:
        plain = name.rstrip("*")
        if verbatim := _INLINE_VERBATIM.match(self.line, self.position):
            self._inline_verbatim(end, verbatim)
        elif plain in ("begin", "end"):
            self._boundary(end, plain)
        elif plain in HEADING_LEVELS and not self.mode:
            self._add(end, Kind.HEADING)
            for start, stop, opener in self._groups():
                self.position = start
                self._add(stop, Kind.TITLE if opener == "{" else Kind.NAME)
        else:
            self._add(end, Kind.MATH_COMMAND if self.mode else Kind.COMMAND)
            if plain == "documentclass":
                self.preamble = PREAMBLE
            if plain in _LINKS:
                self._arguments(ALL, Kind.REFERENCE)
            elif plain in _NAMES:
                self._arguments(_NAMES[plain], Kind.NAME)
            else:
                self._arguments(0, Kind.NAME)

    def _inline_verbatim(self, end: int, opening: re.Match[str]) -> None:
        delimiter = "}" if opening[1] == "{" else opening[1]
        self._add(end, Kind.COMMAND)
        closing = self.line.find(delimiter, opening.end())
        self._add(len(self.line) if closing < 0 else closing + 1, Kind.VERBATIM)

    def _boundary(self, end: int, plain: str) -> None:
        self._add(end, Kind.COMMAND)
        groups = list(self._groups())
        if not groups or groups[0][2] != "{":
            return
        start, stop, _ = groups[0]
        name = self.line[start + 1 : stop - 1]
        self.position = start
        self._add(stop, Kind.ENVIRONMENT)
        if plain == "end":
            if self.mode >= _MATH_ENVIRONMENT and MATH_ENVIRONMENTS[self.mode - _MATH_ENVIRONMENT] == name:
                self.mode = NORMAL
            return
        if name == "document":
            self.preamble = 0
        takes_title = name in ("frame", "block", "alertblock", "exampleblock")
        self._arguments(0 if takes_title else ALL, Kind.NAME)
        if name in VERBATIM_ENVIRONMENTS:
            self.mode = VERBATIM + VERBATIM_ENVIRONMENTS.index(name)
            self._add(len(self.line), Kind.VERBATIM)
        elif name in MATH_ENVIRONMENTS and not self.mode:
            self.mode = _MATH_ENVIRONMENT + MATH_ENVIRONMENTS.index(name)

    def _arguments(self, count: int, kind: Kind) -> None:
        """Mark the options and the first ``count`` arguments after the current position."""
        for start, stop, opener in self._groups():
            if opener == "{":
                if not count:
                    return
                count -= 1
            self.position = start
            self._add(stop, kind)

    def _groups(self) -> Iterator[tuple[int, int, str]]:
        """Yield the ``[...]`` and ``{...}`` that follow and close on this line."""
        line, start = self.line, self.position
        while start < len(line) and line[start] in _CLOSING and self._unclosed < self.MAX_UNCLOSED:
            opener, depth, position = line[start], 0, start
            while position < len(line):
                character = line[position]
                if character == "\\":
                    position += 1
                elif character == opener:
                    depth += 1
                elif character == _CLOSING[opener]:
                    depth -= 1
                    if not depth:
                        break
                position += 1
            if position >= len(line):
                self._unclosed += 1
                return
            yield start, position + 1, opener
            start = position + 1


def prose(line: str, tokens: list[Token]) -> Iterator[tuple[int, str]]:
    """Yield the offset and the text of each piece of ``line`` that people read as text."""
    position = 0
    for start, length, kind in tokens:
        if start > position:
            yield position, line[position:start]
        if kind is Kind.TITLE:
            inner = line[start + 1 : start + length - 1]
            inner_tokens, _ = scan_line(inner)
            for offset, piece in prose(inner, inner_tokens):
                yield start + 1 + offset, piece
        position = start + length
    if position < len(line):
        yield position, line[position:]


_BIB_PART = re.compile(
    r"^\s*(?P<kind>@\w+)\s*[{(]\s*(?P<key>[^\s,{}()=]*)|^\s*(?P<field>[\w-]+)\s*(?==)|(?P<command>\\[A-Za-z]+|\\.)"
)


def scan_bibtex_line(line: str, state: int = NORMAL) -> tuple[list[Token], int]:
    """Return the tokens of a line of a BibTeX database; no state is kept between lines."""
    tokens: list[Token] = []
    for part in _BIB_PART.finditer(line):
        for name, kind in _BIB_KINDS.items():
            if part[name]:
                tokens.append((part.start(name), len(part[name]), kind))
    return tokens, state


_BIB_KINDS = {
    "kind": Kind.HEADING,
    "key": Kind.REFERENCE,
    "field": Kind.ENVIRONMENT,
    "command": Kind.COMMAND,
}
