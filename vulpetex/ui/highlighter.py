"""Coloring of the source in the editor; the rules are in ``vulpetex.tokens``."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat, QTextDocument

from .. import tokens
from ..tokens import Kind, Token
from . import theme

SCANNERS: dict[str, Callable[[str, int], tuple[list[Token], int]]] = {
    "latex": tokens.scan_line,
    "bibtex": tokens.scan_bibtex_line,
}
LANGUAGES = {
    ".tex": "latex",
    ".ltx": "latex",
    ".sty": "latex",
    ".cls": "latex",
    ".tikz": "latex",
    ".bib": "bibtex",
}


def units(text: str) -> int:
    """Return the length of ``text`` as Qt counts it: characters beyond U+FFFF count as two."""
    return len(text) + (sum(character > "\uffff" for character in text) if text else 0)


def characters(text: str, position: int) -> int:
    """Return the index in ``text`` of a position counted by Qt."""
    if text.isascii() or max(text, default="") <= "\uffff":
        return min(position, len(text))
    counted = 0
    for index, character in enumerate(text):
        if counted >= position:
            return index
        counted += 2 if character > "\uffff" else 1
    return len(text)


class Highlighter(QSyntaxHighlighter):
    def __init__(self, document: QTextDocument, language: str) -> None:
        super().__init__(document)
        self._scan = SCANNERS.get(language)
        self._formats: dict[Kind, QTextCharFormat] = {}
        self._prepare()

    def refresh(self) -> None:
        """Color everything again after a change of theme."""
        self._prepare()
        self.rehighlight()

    def highlightBlock(self, text: str) -> None:
        if self._scan is None:
            return
        found, state = self._scan(text, max(self.previousBlockState(), 0))
        self.setCurrentBlockState(state)
        is_simple = text.isascii() or max(text, default="") <= "\uffff"
        for start, length, kind in found:
            if not is_simple:
                length = units(text[start : start + length])
                start = units(text[:start])
            self.setFormat(start, length, self._formats[kind])

    def _prepare(self) -> None:
        colors = theme.current()
        self._formats = {
            Kind.COMMAND: _format(colors.command),
            Kind.HEADING: _format(colors.heading),
            Kind.TITLE: _format(colors.heading, bold=True),
            Kind.ENVIRONMENT: _format(colors.environment),
            Kind.REFERENCE: _format(colors.reference),
            Kind.NAME: _format(colors.muted),
            Kind.MATH: _format(colors.math),
            Kind.MATH_COMMAND: _format(colors.math),
            Kind.SYMBOL: _format(colors.muted),
            Kind.COMMENT: _format(colors.comment, italic=True),
            Kind.VERBATIM: _format(colors.muted),
        }


def _format(color: str, *, bold: bool = False, italic: bool = False) -> QTextCharFormat:
    result = QTextCharFormat()
    result.setForeground(QColor(color))
    if bold:
        result.setFontWeight(QFont.Weight.Bold)
    result.setFontItalic(italic)
    return result
