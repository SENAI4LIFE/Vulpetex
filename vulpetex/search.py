"""Searching and replacing text, in one file or in the whole project."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import islice

from .errors import UsageError
from .i18n import tr

MAX_RESULTS = 20_000


def folded(text: str) -> str:
    """Return ``text`` without the differences a filter ignores: capital letters and accents."""
    if text.isascii():
        return text.lower()
    letters = unicodedata.normalize("NFKD", text.casefold())
    return "".join(letter for letter in letters if not unicodedata.combining(letter))


@dataclass(frozen=True)
class Query:
    """In a regular expression ``^`` and ``$`` match at every line."""

    text: str
    is_regex: bool = False
    matches_case: bool = False
    whole_words: bool = False

    def pattern(self) -> re.Pattern[str]:
        """Compile the query; raises ``UsageError`` for an invalid regular expression."""
        source = self.text if self.is_regex else re.escape(self.text)
        if self.whole_words:
            source = rf"(?<!\w)(?:{source})(?!\w)"
        flags = re.MULTILINE | (0 if self.matches_case else re.IGNORECASE)
        try:
            return re.compile(source, flags)
        except re.error as error:
            raise UsageError(tr("Invalid regular expression: {reason}", reason=error)) from error

    def _matches(self, text: str) -> Iterator[re.Match[str]]:
        """Yield the places where the query is found, without the empty ones."""
        if self.text:
            yield from (match for match in self.pattern().finditer(text) if match[0])

    def spans(self, text: str) -> list[tuple[int, int]]:
        """Return where the query is found, up to a limit."""
        return [match.span() for match in islice(self._matches(text), MAX_RESULTS)]

    def changes(self, text: str, new: str) -> list[tuple[int, int, str]]:
        """Return every place where the query is found, with the text that replaces it.

        In a regular expression ``new`` may use groups such as ``\\1``.
        """
        try:
            return [
                (*match.span(), match.expand(new) if self.is_regex else new)
                for match in self._matches(text)
            ]
        except (re.error, IndexError) as error:
            raise UsageError(tr("Invalid replacement: {reason}", reason=error)) from error

    def replace(self, text: str, new: str) -> tuple[str, int]:
        """Return ``text`` with every occurrence replaced, and how many there were."""
        parts, end = [], 0
        found = self.changes(text, new)
        for start, stop, changed in found:
            parts += [text[end:start], changed]
            end = stop
        return "".join([*parts, text[end:]]), len(found)
