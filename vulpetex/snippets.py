"""Text with places to fill in, used by the completion list, the toolbar and the dialogs.

A place is written ``‹1:default text›`` and the numbers give the order in which Tab visits them;
``‹0›`` is where the cursor ends. These marks were chosen because LaTeX gives ``$``, ``#`` and
braces, the usual ones, another meaning. A tab character stands for one level of indentation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PLACE = re.compile(r"‹(\d)(?::([^‹›]*))?›")


@dataclass(frozen=True)
class Expansion:
    """The text to insert and the places in it, as (start, length), in the order of Tab."""

    text: str
    places: list[tuple[int, int]]


def expand(snippet: str, indent: str = "", unit: str = "  ", selection: str = "") -> Expansion:
    """Return ``snippet`` ready to insert in a line that begins with ``indent``.

    ``selection`` replaces the first place, so a command can wrap the text that is selected; the
    cursor then goes to the next one.
    """
    source = snippet.replace("\t", unit).replace("\n", "\n" + indent)
    parts: list[str] = []
    found: list[tuple[int, int, int]] = []
    length = end = 0
    for match in _PLACE.finditer(source):
        before = source[end : match.start()]
        number, text = int(match[1]), match[2] or ""
        if number == 1 and selection:
            number, text = -1, selection
        parts += [before, text]
        if number >= 0:
            found.append((number or 10, length + len(before), len(text)))
        length += len(before) + len(text)
        end = match.end()
    parts.append(source[end:])
    return Expansion("".join(parts), [(start, size) for _, start, size in sorted(found)])


def visible(snippet: str) -> str:
    """Return ``snippet`` in one line for a list, with the default texts in place."""
    text = _PLACE.sub(lambda match: match[2] or "", snippet)
    return " ".join(text.split())
