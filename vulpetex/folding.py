"""Which lines can be hidden below another one: environments and the text of each heading."""

from __future__ import annotations

import re

from .latex import LineMap, mask
from .structure import HEADING_LEVELS

_BOUNDARY = re.compile(r"\\(begin|end)\s*\{([^{}]*)\}")
_HEADING = re.compile(rf"\\({'|'.join(HEADING_LEVELS)})\*?\s*[\[{{]")


def regions(text: str) -> dict[int, int]:
    """Return the last line to hide for each line that starts a region; lines count from 1.

    An environment hides up to the line before its ``\\end``, which stays visible. A heading hides
    up to the next heading of the same or a higher level, the end of the environment around it or
    the end of the text, without the blank lines before that point.
    """
    masked = mask(text)
    lines = LineMap(masked)
    found: dict[int, int] = {}
    opened: list[tuple[str, int, list[tuple[int, int]]]] = []
    headings: list[tuple[int, int]] = []
    rows = masked.split("\n")

    def close_headings(level: int, line: int) -> None:
        while headings and headings[-1][0] >= level:
            _, start = headings.pop()
            last = line - 1
            while last > start and not rows[last - 1].strip():
                last -= 1
            if last > start:
                found.setdefault(start, last)

    marks = sorted([*_BOUNDARY.finditer(masked), *_HEADING.finditer(masked)], key=_position)
    for mark in marks:
        line = lines.line(mark.start())
        if mark.re is _HEADING:
            close_headings(HEADING_LEVELS[mark[1]], line)
            headings.append((HEADING_LEVELS[mark[1]], line))
        elif mark[1] == "begin":
            opened.append((mark[2], line, headings))
            headings = []
        elif any(name == mark[2] for name, _, _ in opened):
            close_headings(min(HEADING_LEVELS.values()), line)
            name, start, headings = opened.pop()
            while name != mark[2]:
                name, start, headings = opened.pop()
            if line - 1 > start:
                found[start] = line - 1
    close_headings(min(HEADING_LEVELS.values()), len(rows) + 1)
    return found


def _position(match: re.Match[str]) -> int:
    return match.start()


def open_environments(before: str) -> list[str]:
    """Return the environments still open at the end of ``before``, the innermost first."""
    opened: list[str] = []
    for kind, name in _BOUNDARY.findall(mask(before)):
        if kind == "begin":
            opened.append(name)
        elif name in opened:
            while opened.pop() != name:
                continue
    return opened[::-1]


def matching_boundary(text: str, position: int) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """Return the spans of the ``\\begin`` at ``position`` and of its ``\\end``, or the reverse."""
    marks = list(_BOUNDARY.finditer(mask(text)))
    at = next((n for n, m in enumerate(marks) if m.start() <= position <= m.end()), None)
    if at is None:
        return None
    here = marks[at]
    others = marks[at + 1 :] if here[1] == "begin" else marks[at - 1 :: -1] if at else []
    depth = 0
    for mark in others:
        if mark[2] != here[2]:
            continue
        if mark[1] == here[1]:
            depth += 1
        elif depth:
            depth -= 1
        else:
            return here.span(), mark.span()
    return None
