"""Linking places in the PDF to lines of the source, in both directions.

The engine writes ``name.synctex.gz`` next to the PDF. It lists, page by page, the boxes TeX
built and, inside them, points tagged with the source file and line being read at that moment.
Positions are in scaled points from the top left corner of the page; this module returns PDF
points (1/72 inch) with the same origin, the unit the viewer uses.

Pages are parsed only when they are needed. Finding the page of a line uses one search over the
raw data, so a book of hundreds of pages answers without a visible delay.

The unit of a match is the *line box*: the horizontal box that TeX stacked directly in a
vertical one, which is a line of text, a displayed formula or a table row.

Not every point can be trusted. Those recorded next to characters and formulas repeat the last
line TeX looked at, which is often the end of the paragraph, and LuaTeX leaves kerns with
meaningless numbers. A line number counts when a space, a kern or an empty box of the same line
box confirms it. The stretch that fills the end of a paragraph never confirms anything.
"""

from __future__ import annotations

import gzip
import locale
import os
import re
import zlib
from bisect import bisect_left, bisect_right
from collections import OrderedDict
from collections.abc import Container
from dataclasses import dataclass, field
from pathlib import Path

from .errors import SyncTexError
from .i18n import tr
from .index import normalized

SCALED_POINTS_PER_PDF_POINT = 65536 * 72.27 / 72
CACHED_PAGES = 32
MAX_BYTES = 600_000_000

_INPUT = re.compile(rb"^Input:(\d+):(.+)$", re.MULTILINE)
_PAGE = re.compile(rb"^\{(\d+)$", re.MULTILINE)
_RECORD = re.compile(
    rb"^(?:([\])])|([\[(xkgrhv$])(\d+),(\d+)(?:,-?\d+)?:(-?\d+),(-?\d+|=)"
    rb"(?::(-?\d+)(?:,(-?\d+),(-?\d+))?)?)",
    re.MULTILINE,
)
_WORD = re.compile(r"[^\W_]+")


@dataclass(frozen=True)
class Box:
    """A rectangle on a page (counted from 1), in PDF points from its top left corner."""

    page: int
    x: float
    y: float
    width: float
    height: float


@dataclass
class _LineBox:
    """``parent`` identifies the vertical box around it; a point is (position, tag, line)."""

    left: int
    baseline: int
    width: int
    height: int
    depth: int
    parent: int
    points: list[tuple[int, int, int]] = field(default_factory=list)
    confirmed: set[tuple[int, int]] = field(default_factory=set)

    def add(self, kind: bytes, across: int, tag: int, line: int) -> None:
        at_edge = across >= self.left + self.width > self.left
        if at_edge and kind in b"gk":
            return
        self.points.append((across, tag, line))
        if kind in b"gkh":
            self.confirmed.add((tag, line))

    def settle(self) -> None:
        """Keep only the confirmed points, unless there is none."""
        self.points = [item for item in self.points if item[1:] in self.confirmed] or self.points


@dataclass
class _Page:
    """The line boxes of a page, and the file and line being read when it was finished."""

    boxes: list[_LineBox]
    shipped: tuple[int, int]


def _file_name(data: bytes) -> str:
    """Return the name of a source file, relative when TeX found it from the folder it ran in.

    TeX writes such a name as that folder, ``/./`` and the rest. On Windows the folder is in the
    code page of the system although the rest is in UTF-8, so each part is decoded on its own.
    """
    folder, separator, rest = data.partition(b"/./")
    return "/".join(_decoded(part) for part in (rest if separator else folder).split(b"/"))


def _decoded(name: bytes) -> str:
    try:
        return name.decode("utf-8")
    except UnicodeDecodeError:
        return name.decode(locale.getencoding(), "surrogateescape")


class SyncTex:
    """The SyncTeX data of one PDF. ``base`` is the folder where the compiler ran."""

    def __init__(self, data: bytes, base: Path) -> None:
        content = data.find(b"\nContent:")
        if not data.startswith(b"SyncTeX Version:") or content < 0:
            raise SyncTexError(tr("The SyncTeX file is damaged."))
        self._data = data
        self._scale = self._number(b"Unit", 1) * self._number(b"Magnification", 1000) / 1000
        self._scale /= SCALED_POINTS_PER_PDF_POINT
        self._left = self._number(b"X Offset", 0)
        self._top = self._number(b"Y Offset", 0)
        self._files: dict[int, Path] = {}
        for match in _INPUT.finditer(data):
            self._files[int(match[1])] = normalized(base / _file_name(match[2].strip()))
        pages = [(int(match[1]), match.end()) for match in _PAGE.finditer(data, content)]
        self._offsets = dict(pages)
        self._order = [offset for _, offset in pages]
        self._numbers = [number for number, _ in pages]
        self._parsed: OrderedDict[int, _Page] = OrderedDict()
        self._lines: dict[int, tuple[list[int], dict[int, set[int]]]] = {}

    @classmethod
    def load(cls, pdf: Path, base: Path) -> SyncTex:
        """Read the data written with ``pdf``; raises ``SyncTexError`` when there is none."""
        packed = pdf.with_name(pdf.stem + ".synctex.gz")
        plain = pdf.with_name(pdf.stem + ".synctex")
        try:
            if packed.is_file():
                with gzip.open(packed) as stream:
                    data = stream.read(MAX_BYTES)
            else:
                data = plain.read_bytes()
        except (gzip.BadGzipFile, EOFError, zlib.error) as error:
            raise SyncTexError(tr("The SyncTeX file is damaged.")) from error
        except OSError as error:
            raise SyncTexError(
                tr("There is no link between this PDF and the source. Compile the document.")
            ) from error
        return cls(data.replace(b"\r\n", b"\n"), base)

    def _number(self, name: bytes, default: float) -> float:
        match = re.search(rb"^" + name + rb":(-?[\d.]+)", self._data[:200_000], re.MULTILINE)
        return float(match[1]) if match else default

    def _page(self, number: int) -> _Page | None:
        if number in self._parsed:
            self._parsed.move_to_end(number)
            return self._parsed[number]
        start = self._offsets.get(number)
        if start is None:
            return None
        end = self._data.find(b"\n}", start)
        page = _parse_page(self._data[start : end if end >= 0 else len(self._data)], self._files)
        self._parsed[number] = page
        if len(self._parsed) > CACHED_PAGES:
            self._parsed.popitem(last=False)
        return page

    def _tags(self, path: Path) -> list[int]:
        """Return the numbers SyncTeX gave to ``path``; symbolic links are tried last."""
        wanted = normalized(path)
        tags = [tag for tag, file in self._files.items() if file == wanted]
        if not tags:
            real = Path(os.path.realpath(wanted))
            tags = [
                tag for tag, file in self._files.items() if Path(os.path.realpath(file)) == real
            ]
        return tags

    def _lines_of(self, tag: int) -> tuple[list[int], dict[int, set[int]]]:
        """Return the source lines of ``tag`` that left a trace, and the pages of each one."""
        if tag not in self._lines:
            pattern = re.compile(rb"^[xkgrh$]%d,(\d+)[,:]" % tag, re.MULTILINE)
            pages: dict[int, set[int]] = {}
            for match in pattern.finditer(self._data):
                index = bisect_right(self._order, match.start()) - 1
                if index >= 0:
                    pages.setdefault(int(match[1]), set()).add(self._numbers[index])
            self._lines[tag] = sorted(pages), pages
        return self._lines[tag]

    def locate(self, path: Path, line: int) -> list[Box]:
        """Return where ``line`` of ``path`` was typeset, on the first page that shows it.

        A line without visible content, such as a comment, gives the nearest one that has it.
        """
        for tag in self._tags(path):
            lines, pages = self._lines_of(tag)
            for candidate in _nearest(lines, line):
                for number in sorted(pages[candidate]):
                    boxes = self._matches(number, tag, candidate)
                    if boxes:
                        return boxes
        return []

    def _matches(self, number: int, tag: int, line: int) -> list[Box]:
        page = self._page(number)
        if page is None:
            return []
        running = _running_boxes(page)
        return [
            self._box(number, box)
            for index, box in enumerate(page.boxes)
            if index not in running and any(point[1:] == (tag, line) for point in box.points)
        ]

    def _box(self, number: int, box: _LineBox) -> Box:
        return Box(
            number,
            (box.left + self._left) * self._scale,
            (box.baseline - box.height + self._top) * self._scale,
            box.width * self._scale,
            (box.height + box.depth) * self._scale,
        )

    def source_at(self, number: int, x: float, y: float) -> tuple[Path, int] | None:
        """Return the file and line that produced the point ``x``, ``y`` of page ``number``."""
        page = self._page(number)
        if page is None or not page.boxes:
            return None
        across = x / self._scale - self._left
        down = y / self._scale - self._top
        running = _running_boxes(page)
        candidates = [box for index, box in enumerate(page.boxes) if index not in running]
        box = min(candidates or page.boxes, key=lambda item: _distance(item, across, down))
        _, tag, line = min(box.points, key=lambda point: abs(point[0] - across))
        path = self._files.get(tag)
        return (path, line) if path is not None else None


def _parse_page(data: bytes, files: Container[int]) -> _Page:
    """Read the line boxes of one page, ignoring points of files that are not in ``files``."""
    boxes: list[_LineBox] = []
    stack: list[tuple[int, _LineBox | None]] = [(0, None)]
    shipped = (0, 0)
    vertical = 0
    for order, match in enumerate(_RECORD.finditer(data), start=1):
        if match[1]:
            if len(stack) > 1:
                stack.pop()
            continue
        kind = match[2]
        tag, line, across = int(match[3]), int(match[4]), int(match[5])
        vertical = vertical if match[6] == b"=" else int(match[6])
        container, current = stack[-1]
        if kind == b"[":
            shipped = (tag, line) if len(stack) == 1 else shipped
            stack.append((order, None))
            continue
        if kind == b"(" or (current is None and kind in b"hr"):
            if current is None:
                size = (int(match[7] or 0), int(match[8] or 0), int(match[9] or 0))
                current = _LineBox(across, vertical, *size, container)
                boxes.append(current)
            if kind == b"(":
                stack.append((container, current))
                continue
        if current is not None and tag in files:
            current.add(kind, across, tag, line)
    for box in boxes:
        box.settle()
    return _Page([box for box in boxes if box.points], shipped)


def _running_boxes(page: _Page) -> set[int]:
    """Return the positions of the page header and footer among the boxes of ``page``.

    They are typeset when the page is finished, so all their points carry the line where that
    happened, which says nothing about where their text is written. The first and the last
    paragraph of the page can look the same; they differ in sharing the vertical box of the text
    next to them, while a header or footer has its own.
    """
    running: set[int] = set()
    count = len(page.boxes)
    for order in (range(count), range(count - 1, -1, -1)):
        group: list[int] = []
        for index in order:
            box = page.boxes[index]
            if group and box.parent != page.boxes[group[0]].parent:
                running.update(group)
                break
            if any(point[1:] != page.shipped for point in box.points):
                break
            group.append(index)
    return running


def _distance(box: _LineBox, across: float, down: float) -> tuple[float, float, int]:
    """Order boxes by vertical distance, then horizontal distance, then the tightest one."""
    above = box.baseline - box.height - down
    below = down - box.baseline - box.depth
    left = box.left - across
    right = across - box.left - box.width
    return max(above, below, 0), max(left, right, 0), box.width * (box.height + box.depth)


def _nearest(lines: list[int], wanted: int) -> list[int]:
    """Return ``lines`` closest to ``wanted``: the line itself, then the next, the previous."""
    index = bisect_left(lines, wanted)
    after = lines[index : index + 3]
    before = lines[max(index - 3, 0) : index][::-1]
    return sorted([*after, *before], key=lambda line: (abs(line - wanted), line < wanted))


def refine(lines: list[str], line: int, words: str, offset: int) -> tuple[int, int]:
    """Return the line and column (from 0) that best match the text around a click.

    ``words`` is the text of the PDF near the click and ``offset`` the position clicked in it.
    SyncTeX only knows the line, which may hold a whole paragraph. The clicked word is searched
    in that line and its neighbours, and the occurrence with most neighbouring words in common
    wins. Without a match the answer is the start of ``line``.
    """
    found = list(_WORD.finditer(words))
    fallback = (line, 0)
    if not found or not 1 <= line <= len(lines):
        return fallback
    clicked = min(
        range(len(found)),
        key=lambda index: max(found[index].start() - offset, offset - found[index].end(), 0),
    )
    context = [match[0].casefold() for match in found[max(clicked - 4, 0) : clicked + 5]]
    target = found[clicked][0].casefold()
    best: tuple[int, int, int, int] | None = None
    for number in range(max(line - 3, 1), min(line + 3, len(lines)) + 1):
        candidates = list(_WORD.finditer(lines[number - 1]))
        for index, match in enumerate(candidates):
            if match[0].casefold() != target:
                continue
            nearby = {item[0].casefold() for item in candidates[max(index - 4, 0) : index + 5]}
            score = sum(word in nearby for word in context)
            rank = (score, -abs(number - line), number, match.start())
            if best is None or rank[:2] > best[:2]:
                best = rank
    return (best[2], best[3]) if best else fallback
