"""Lexical helpers for LaTeX source.

``mask`` blanks out everything TeX does not read as commands: comments, verbatim material and
URLs. The result has the same length and the same line breaks as the original, so an offset
found in the masked text is valid in the original. Every other module searches the masked text,
which keeps the search patterns simple.

Only commands with a fixed meaning are recognised; macros that build other commands are not
expanded. That limit is deliberate: expanding them needs TeX itself.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right

from .symbols import UNICODE_BY_COMMAND

VERBATIM_ENVIRONMENTS = (
    "verbatim",
    "verbatim*",
    "Verbatim",
    "Verbatim*",
    "BVerbatim",
    "LVerbatim",
    "SaveVerbatim",
    "lstlisting",
    "minted",
    "comment",
    "filecontents",
    "filecontents*",
)

_VERBATIM_NAMES = "|".join(
    re.escape(name) for name in sorted(VERBATIM_ENVIRONMENTS, key=len, reverse=True)
)
_OPAQUE = re.compile(
    rf"""
    \\begin\{{(?P<environment>{_VERBATIM_NAMES})\}}
    | \\verb\*?(?P<verb>[^A-Za-z\s*])
    | \\lstinline(?:\[[^\]\n]*\])?(?P<listing>[^A-Za-z\s\[])
    | \\mintinline(?:\[[^\]\n]*\])?\{{[^}}\n]*\}}(?P<minted>[^\s])
    | \\(?:url|nolinkurl|path|href)\s*(?P<url>\{{)
    | \\.
    | (?P<comment>%)
    """,
    re.VERBOSE | re.DOTALL,
)
_NOT_NEWLINE = re.compile(r"[^\n]")
_SPACES = re.compile(r"\s+")

_ACCENTS = {
    "`": "\u0300",
    "'": "\u0301",
    "^": "\u0302",
    "~": "\u0303",
    "=": "\u0304",
    "u": "\u0306",
    ".": "\u0307",
    '"': "\u0308",
    "r": "\u030a",
    "H": "\u030b",
    "v": "\u030c",
    "d": "\u0323",
    "c": "\u0327",
    "k": "\u0328",
    "b": "\u0331",
}
_ACCENT = re.compile(
    r"""\\(?:([`'^~=."])\s*|([uvHrcdkb])(?:\s+|(?=\{)))"""
    r"""(?:\{\s*(\\[ij](?![A-Za-z])|[A-Za-z]?)\s*\}|(\\[ij])(?![A-Za-z])\s?|([A-Za-z]))"""
)
_LETTERS = {
    "ss": "ß",
    "ae": "æ",
    "AE": "Æ",
    "oe": "œ",
    "OE": "Œ",
    "o": "ø",
    "O": "Ø",
    "aa": "å",
    "AA": "Å",
    "l": "ł",
    "L": "Ł",
    "i": "ı",
    "j": "ȷ",
    "LaTeX": "LaTeX",
    "LaTeXe": "LaTeX2e",
    "TeX": "TeX",
    "BibTeX": "BibTeX",
    "ldots": "…",
    "dots": "…",
    "textendash": "–",
    "textemdash": "—",
    "textordfeminine": "ª",
    "textordmasculine": "º",
    "textbackslash": "\\",
    "quad": " ",
    "qquad": " ",
    "newline": " ",
    "linebreak": " ",
    "and": ", ",
}
_DROPPED_WITH_ARGUMENT = re.compile(
    r"\\(?:label|footnote|footnotemark|index|thanks|vspace|hspace|phantom)\*?\s*(?=\{)"
)
_TEXORPDFSTRING = re.compile(r"\\texorpdfstring\s*(?=\{)")
_COMMAND = re.compile(r"\\([A-Za-z@]+)\*?(\s?)")
_ESCAPED = re.compile(r"\\([%$&#_{} ])")
_LINE_BREAK = re.compile(r"\\\\\*?(?:\[[^\]\n]*\])?")
_PROTECTED = {"{": "\ue000", "}": "\ue001", "$": "\ue002"}
_PUNCTUATION = (("---", "—"), ("--", "–"), ("``", "“"), ("''", "”"), ("~", " "))


def blank(text: str) -> str:
    """Return ``text`` with every character except line breaks replaced by a space."""
    return _NOT_NEWLINE.sub(" ", text)


def mask(text: str) -> str:
    """Return ``text`` with comments, verbatim material and URLs blanked out."""
    pieces: list[str] = []
    copied = position = 0
    while match := _OPAQUE.search(text, position):
        start, end = match.end(), match.end()
        if match["comment"]:
            start = match.start()
            end = _line_end(text, start)
        elif match["environment"]:
            closing = text.find(f"\\end{{{match['environment']}}}", start)
            end = closing if closing >= 0 else len(text)
        elif match["verb"] or match["listing"] or match["minted"]:
            opening = match["verb"] or match["listing"] or match["minted"]
            start -= 1
            closing = text.find("}" if opening == "{" else opening, start + 1)
            limit = _line_end(text, start)
            end = closing + 1 if 0 <= closing < limit else limit
        elif match["url"]:
            closing = _closing_brace(text, start - 1, _line_end(text, start))
            end = closing if closing is not None else start
        if end > start:
            pieces.append(text[copied:start])
            pieces.append(blank(text[start:end]))
            copied = end
        position = max(end, match.end())
    pieces.append(text[copied:])
    return "".join(pieces)


def _line_end(text: str, position: int) -> int:
    end = text.find("\n", position)
    return end if end >= 0 else len(text)


def _closing_brace(text: str, opening: int, limit: int) -> int | None:
    """Return the offset of the brace that closes the one at ``opening``, before ``limit``."""
    depth = 0
    position = opening
    while position < limit:
        character = text[position]
        if character == "\\":
            position += 2
            continue
        if character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                return position
        position += 1
    return None


def skip_spaces(masked: str, position: int) -> int:
    """Return the first offset at or after ``position`` that TeX would not skip.

    TeX skips spaces and one line break before an argument, but a blank line ends the search.
    """
    breaks = 0
    while position < len(masked) and masked[position].isspace():
        breaks += masked[position] == "\n"
        if breaks > 1:
            return position
        position += 1
    return position


def group_at(
    masked: str, position: int, longest: int | None = None
) -> tuple[int, int] | None:
    """Return the span of the text inside the ``{...}`` that starts at or after ``position``.

    A group with more than ``longest`` characters counts as one that never closes.
    """
    opening = skip_spaces(masked, position)
    if opening >= len(masked) or masked[opening] != "{":
        return None
    closing = _closing_brace(masked, opening, _reach(masked, opening, longest))
    return None if closing is None else (opening + 1, closing)


def optional_at(
    masked: str, position: int, longest: int | None = None
) -> tuple[int, int] | None:
    """Return the span of the text inside the ``[...]`` that starts at or after ``position``.

    Brackets inside braces do not count, as in ``[{[a]}]``.
    """
    opening = skip_spaces(masked, position)
    if opening >= len(masked) or masked[opening] != "[":
        return None
    depth = 0
    index, limit = opening + 1, _reach(masked, opening, longest)
    while index < limit:
        character = masked[index]
        if character == "\\":
            index += 2
            continue
        if character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth < 0:
                return None
        elif character == "]" and depth == 0:
            return opening + 1, index
        index += 1
    return None


def _reach(text: str, opening: int, longest: int | None) -> int:
    return len(text) if longest is None else min(len(text), opening + longest)


class LineMap:
    """Converts offsets of a text into line numbers, counted from 1."""

    def __init__(self, text: str) -> None:
        self._starts = [0]
        self._starts.extend(match.end() for match in re.finditer("\n", text))

    def line(self, offset: int) -> int:
        return bisect_right(self._starts, offset)

    def start(self, line: int) -> int:
        """Return the offset where ``line`` begins, limited to the lines that exist."""
        return self._starts[min(max(line, 1), len(self._starts)) - 1]


def with_accents(source: str) -> str:
    """Return ``source`` with the accents written as commands turned into Unicode letters."""
    return _ACCENT.sub(_accented, source)


def _accented(match: re.Match[str]) -> str:
    accent = _ACCENTS[match[1] or match[2]]
    letter = match[3] if match[3] is not None else match[4] or match[5]
    if not letter:
        return match[1] or ""
    base = letter[1] if letter.startswith("\\") else letter
    return unicodedata.normalize("NFC", base + accent)


def _named(match: re.Match[str]) -> str:
    """Return what a command prints; only a mathematical symbol keeps the space after it."""
    name, space = match.groups()
    if name in _LETTERS:
        return _LETTERS[name]
    symbol = UNICODE_BY_COMMAND.get("\\" + name)
    return symbol + space if symbol else ""


def _drop_arguments(text: str) -> str:
    """Remove commands whose argument is not part of the visible text, with the argument."""
    while match := _DROPPED_WITH_ARGUMENT.search(text):
        group = group_at(text, match.end())
        end = group[1] + 1 if group else match.end()
        text = text[: match.start()] + text[end:]
    while match := _TEXORPDFSTRING.search(text):
        first = group_at(text, match.end())
        second = group_at(text, first[1] + 1) if first else None
        if not first or not second:
            return text[: match.start()] + text[match.end() :]
        text = text[: match.start()] + text[second[0] : second[1]] + text[second[1] + 1 :]
    return text


def to_plain(source: str) -> str:
    """Return readable text for a short piece of LaTeX such as a heading or a BibTeX field.

    Accents and symbols become Unicode, formatting commands disappear and keep their argument.
    Escaped braces and dollar signs travel as private-use characters while the bare ones, which
    only group text or delimit mathematics, are removed.
    """
    text = _drop_arguments(source)
    text = _LINE_BREAK.sub(" ", text)
    text = with_accents(text)
    text = _ESCAPED.sub(lambda match: _PROTECTED.get(match[1], match[1]), text)
    text = _COMMAND.sub(_named, text)
    text = text.replace("{", "").replace("}", "").replace("$", "")
    for written, shown in _PUNCTUATION:
        text = text.replace(written, shown)
    for character, stand_in in _PROTECTED.items():
        text = text.replace(stand_in, character)
    return _SPACES.sub(" ", text).strip()
