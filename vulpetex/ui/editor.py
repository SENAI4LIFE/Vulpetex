"""The text editor of one source file.

Positions come in two kinds. Qt counts UTF-16 units while Python counts characters, and they
differ after a character such as an emoji. ``units`` and ``characters`` convert; every offset that
crosses the boundary between this module and the rest of the package counts characters.

The text is read with ``toRawText``. ``toPlainText`` would turn the no-break spaces of the source
into ordinary ones and change lines the user never touched.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from functools import partial
from pathlib import Path

from PySide6.QtCore import QEvent, QMimeData, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QContextMenuEvent,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPolygon,
    QTextBlock,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextOption,
    QWheelEvent,
)
from PySide6.QtWidgets import QMenu, QPlainTextEdit, QTextEdit, QToolTip, QWidget

from .. import completion, folding, snippets, tokens
from ..formatting import LIST_ENVIRONMENTS
from ..i18n import tr
from ..problems import Problem, Severity
from ..settings import Settings
from ..structure import CITATION_COMMANDS, REFERENCE_COMMANDS
from ..textfile import TextFormat
from . import theme
from .completer import Suggestions
from .highlighter import LANGUAGES, SCANNERS, Highlighter, characters, units
from .widgets import WheelSteps

PAIRS = {"{": "}", "[": "]", "(": ")"}
SEARCH_LIMIT = 20_000
DECORATE_DELAY_MS = 250
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".pdf", ".eps", ".svg")

_WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
_ACCENT = re.compile(r"\\[`'^~\"=.]|\\[cvuHkr](?![A-Za-z])")
_LAST_BEGIN = re.compile(r"\\begin\s*\{([^{}]*)\}(?:\[[^\]]*\]|\{[^{}]*\})*\s*$")
_ITEM_LINE = re.compile(r"^(\s*)\\item(?:\[[^\]]*\])?(\s*)(.*)$")
_NAME_AT = re.compile(r"\\([A-Za-z]+)\*?(?:\[[^\]]*\])*\{([^{}]*)\}")


class _Gutter(QWidget):
    """The strip with line numbers, marks of problems and arrows that fold regions."""

    def __init__(self, editor: CodeEditor) -> None:
        super().__init__(editor)
        self.editor = editor
        self.setMouseTracking(True)

    def sizeHint(self) -> QSize:
        return QSize(self.editor.gutter_width(), 0)

    def paintEvent(self, event: QPaintEvent) -> None:
        self.editor.paint_gutter(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.editor.press_gutter(event.position().toPoint())

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            problems = self.editor.problems_at(self.editor.line_at(event.pos().y()))
            QToolTip.showText(event.globalPos(), _problem_text(problems), self)
            return True
        return super().event(event)


class CodeEditor(QPlainTextEdit):
    """``context`` returns what the completion list needs to know about the document."""

    settled = Signal()
    definition_requested = Signal(str, str)
    pdf_requested = Signal()
    rename_requested = Signal(str, str)
    images_received = Signal(list)
    zoom_requested = Signal(int)
    word_learned = Signal(str)
    package_used = Signal(str)

    def __init__(
        self,
        path: Path,
        text: str,
        form: TextFormat,
        settings: Settings,
        context: Callable[[], completion.Context],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.path = path
        self.form = form
        self.language = LANGUAGES.get(path.suffix.lower(), "text")
        self.context = context
        self.settings = settings
        self.is_misspelled: Callable[[str], bool] | None = None
        self.suggest: Callable[[str], list[str]] = lambda _word: []
        self._problems: dict[int, list[Problem]] = {}
        self._regions: dict[int, int] = {}
        self._folds: list[QTextCursor] = []
        self._places: list[QTextCursor] = []
        self._place = 0
        self._wheel = WheelSteps()
        self._found: list[tuple[int, int]] = []
        self._marks: list[QTextEdit.ExtraSelection] = []
        self._read_revision = -1
        self._suggestions: Suggestions | None = None
        self._gutter = _Gutter(self)
        self.setFrameShape(QPlainTextEdit.Shape.NoFrame)
        self.setMouseTracking(True)
        self.setCenterOnScroll(False)
        self.setPlainText(text)
        self.document().setModified(False)
        self._highlighter = Highlighter(self.document(), self.language)
        self._timer = QTimer(self, singleShot=True, interval=DECORATE_DELAY_MS)
        self._timer.timeout.connect(self._settle)
        self.blockCountChanged.connect(self._update_margins)
        self.updateRequest.connect(self._scroll_gutter)
        self.cursorPositionChanged.connect(self._cursor_moved)
        self.textChanged.connect(self._timer.start)
        self.verticalScrollBar().valueChanged.connect(self._timer.start)
        self.apply_settings()
        self._settle()

    def source(self) -> str:
        return self.document().toRawText().replace("\u2029", "\n")

    def apply_settings(self) -> None:
        """Take the font, the tab width and the wrapping from the settings again."""
        font = theme.code_font(self.settings.font_family, self.settings.font_size)
        self.setFont(font)
        self.document().setDefaultFont(font)
        width = self.fontMetrics().horizontalAdvance(" ") * self.settings.tab_width
        self.setTabStopDistance(width)
        wraps = self.settings.word_wrap
        mode = QPlainTextEdit.LineWrapMode
        self.setLineWrapMode(mode.WidgetWidth if wraps else mode.NoWrap)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self._update_margins()
        self._decorate()

    def refresh_theme(self) -> None:
        was_modified = self.document().isModified()
        self._highlighter.refresh()
        self.document().setModified(was_modified)
        self._decorate()

    def unit(self) -> str:
        """Return one level of indentation."""
        return " " * self.settings.tab_width

    def position(self) -> tuple[int, int]:
        """Return the line and the column of the cursor, counted from 1."""
        cursor = self.textCursor()
        text = cursor.block().text()
        return cursor.blockNumber() + 1, characters(text, cursor.positionInBlock()) + 1

    def go_to(self, line: int, column: int = 1, length: int = 0) -> None:
        """Move to ``line`` and ``column``, counted from 1, and select ``length`` characters."""
        block = self.document().findBlockByNumber(max(0, min(line, self.blockCount()) - 1))
        text = block.text()
        start = units(text[: column - 1])
        cursor = QTextCursor(block)
        cursor.setPosition(block.position() + start)
        if length:
            end = start + units(text[column - 1 : column - 1 + length])
            cursor.setPosition(block.position() + end, QTextCursor.MoveMode.KeepAnchor)
        self._reveal(block)
        self.setTextCursor(cursor)
        self.centerCursor()
        self.setFocus()

    def select(self, start: int, end: int) -> None:
        """Select the characters between two offsets of the text."""
        text = self.source()
        cursor = self.textCursor()
        cursor.setPosition(units(text[:start]))
        self._reveal(cursor.block())
        cursor.setPosition(units(text[:end]), QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cursor)
        self.centerCursor()

    def selection(self) -> str:
        return self.textCursor().selectedText().replace("\u2029", "\n")

    def replace_all_text(self, text: str) -> None:
        """Change the text to ``text`` in one step that can be undone, keeping the cursor.

        Only the part that differs is replaced, so marks outside it stay in place. Qt moves a
        cursor inside that part to its end; the cursor goes back to its line, without a selection.
        """
        old = self.source()
        if old == text:
            return
        start, end = _equal_ends(old, text)
        stop = len(old) - end
        cursor = self.textCursor()
        first, last = units(old[:start]), units(old[:stop])
        is_inside = any(first <= at < last for at in (cursor.anchor(), cursor.position()))
        line, column = self.position()
        before, view = cursor.block().text(), self.verticalScrollBar().value()
        self.replace(start, stop, text[start : len(text) - end])
        if not is_inside:
            return
        block = self.document().findBlockByNumber(min(line, self.blockCount()) - 1)
        after = block.text()
        same, rest = _equal_ends(before, after)
        if column - 1 > same:
            column = max(column + len(after) - len(before), len(after) - rest + 1)
        cursor.setPosition(block.position() + units(after[: column - 1]))
        self.setTextCursor(cursor)
        self.verticalScrollBar().setValue(view)

    def replace(self, start: int, end: int, text: str) -> None:
        """Replace the characters between two offsets."""
        source = self.source()
        cursor = QTextCursor(self.document())
        cursor.setPosition(units(source[:start]))
        cursor.setPosition(units(source[:end]), QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(text)

    def insert_snippet(self, snippet: str, cursor: QTextCursor | None = None) -> None:
        """Insert ``snippet`` at the cursor and start visiting its places with Tab."""
        cursor = cursor or self.textCursor()
        selected = cursor.selectedText().replace("\u2029", "\n")
        line = cursor.document().findBlock(cursor.selectionStart()).text()
        indent = line[: len(line) - len(line.lstrip())]
        expansion = snippets.expand(snippet, indent, self.unit(), selected)
        start = cursor.selectionStart()
        cursor.beginEditBlock()
        cursor.insertText(expansion.text)
        cursor.endEditBlock()
        self._places = []
        for offset, length in expansion.places:
            place = QTextCursor(self.document())
            before = start + units(expansion.text[:offset])
            place.setPosition(before)
            size = units(expansion.text[offset : offset + length])
            place.setPosition(before + size, QTextCursor.MoveMode.KeepAnchor)
            self._places.append(place)
        self._place = 0
        if self._places:
            self.setTextCursor(self._places[0])
        else:
            self.setTextCursor(cursor)
        if len(self._places) < 2:
            self._places = []
        self.setFocus()

    def insert_block(self, text: str) -> None:
        """Insert ``text`` in lines of its own, below the line of the cursor if it has text."""
        cursor = self.textCursor()
        block = cursor.block().text()
        if block.strip():
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            indent = block[: len(block) - len(block.lstrip())]
            cursor.insertText("\n" + indent)
        self.setTextCursor(cursor)
        self.insert_snippet(text)

    def toggle_comment(self) -> None:
        """Comment the selected lines, or uncomment them when all of them are comments."""
        first, last = self._selected_blocks()
        blocks = [block for block in _blocks(first, last) if block.text().strip()]
        if not blocks:
            return
        removes = all(block.text().lstrip().startswith("%") for block in blocks)
        depth = min(len(block.text()) - len(block.text().lstrip()) for block in blocks)
        cursor = self.textCursor()
        cursor.beginEditBlock()
        for block in blocks:
            text = block.text()
            if removes:
                start = text.index("%")
                length = 2 if text[start + 1 : start + 2] == " " else 1
                _edit(block, start, start + length, "")
            else:
                _edit(block, depth, depth, "% ")
        cursor.endEditBlock()

    def indent(self, *, outdent: bool = False) -> None:
        """Move the selected lines one level to the right or to the left."""
        first, last = self._selected_blocks()
        cursor = self.textCursor()
        cursor.beginEditBlock()
        for block in _blocks(first, last):
            text = block.text()
            if not outdent:
                if text.strip():
                    _edit(block, 0, 0, self.unit())
            elif text.startswith("\t"):
                _edit(block, 0, 1, "")
            else:
                spaces = len(text) - len(text.lstrip(" "))
                _edit(block, 0, min(spaces, self.settings.tab_width), "")
        cursor.endEditBlock()

    def move_lines(self, *, up: bool) -> None:
        """Exchange the selected lines with the line above or below."""
        first, last = self._selected_blocks()
        neighbor = first.previous() if up else last.next()
        if not neighbor.isValid():
            return
        cursor = self.textCursor()
        anchor, position = cursor.anchor(), cursor.position()
        moved = neighbor.text()
        shift = units(moved) + 1
        cursor.beginEditBlock()
        edit = QTextCursor(neighbor)
        if up:
            edit.setPosition(first.position(), QTextCursor.MoveMode.KeepAnchor)
            edit.removeSelectedText()
            edit.setPosition(last.position() + last.length() - 1)
            edit.insertText("\n" + moved)
        else:
            edit.setPosition(last.position() + last.length() - 1)
            edit.setPosition(neighbor.position() + shift - 1, QTextCursor.MoveMode.KeepAnchor)
            edit.removeSelectedText()
            edit.setPosition(first.position())
            edit.insertText(moved + "\n")
        cursor.endEditBlock()
        shift = -shift if up else shift
        cursor.setPosition(anchor + shift)
        cursor.setPosition(position + shift, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cursor)

    def duplicate_lines(self) -> None:
        first, last = self._selected_blocks()
        text = "\n".join(block.text() for block in _blocks(first, last))
        edit = QTextCursor(last)
        edit.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        edit.insertText("\n" + text)

    def set_problems(self, problems: Iterable[Problem]) -> None:
        self._problems = {}
        for problem in problems:
            self._problems.setdefault(problem.line, []).append(problem)
        self._decorate()
        self._gutter.update()

    def problems_at(self, line: int) -> list[Problem]:
        return self._problems.get(line, [])

    def set_found(self, spans: list[tuple[int, int]]) -> None:
        """Mark the results of a search, given in characters."""
        text = self.source()
        if text.isascii() or max(text, default="") <= "\uffff":
            self._found = spans
        else:
            self._found = [(units(text[:start]), units(text[:end])) for start, end in spans]
        self._decorate()

    def _selected_blocks(self) -> tuple[QTextBlock, QTextBlock]:
        """Return the first and the last line touched by the selection."""
        cursor = self.textCursor()
        document = self.document()
        first = document.findBlock(cursor.selectionStart())
        last = document.findBlock(cursor.selectionEnd())
        if last != first and cursor.selectionEnd() == last.position():
            last = last.previous()
        return first, last

    def gutter_width(self) -> int:
        digits = max(3, len(str(self.blockCount())))
        return self.fontMetrics().horizontalAdvance("9") * digits + 34

    def _update_margins(self) -> None:
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)

    def _scroll_gutter(self, area: QRect, amount: int) -> None:
        if amount:
            self._gutter.scroll(0, amount)
        else:
            self._gutter.update(0, area.y(), self._gutter.width(), area.height())

    def resizeEvent(self, event: QEvent) -> None:
        super().resizeEvent(event)
        area = self.contentsRect()
        self._gutter.setGeometry(area.left(), area.top(), self.gutter_width(), area.height())
        self._timer.start()

    def _visible_blocks(self) -> Iterable[tuple[QTextBlock, int, int]]:
        """Yield the lines on screen with their top and height."""
        block = self.firstVisibleBlock()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        bottom = self.viewport().height()
        while block.isValid() and top <= bottom:
            height = self.blockBoundingRect(block).height()
            if block.isVisible():
                yield block, round(top), round(height)
                top += height
            block = block.next()

    def line_at(self, y: int) -> int:
        """Return the number of the line drawn at ``y``, or 0."""
        for block, top, height in self._visible_blocks():
            if top <= y < top + height:
                return block.blockNumber() + 1
        return 0

    def paint_gutter(self, event: QPaintEvent) -> None:
        colors = theme.current()
        painter = QPainter(self._gutter)
        painter.fillRect(event.rect(), QColor(colors.surface))
        painter.setFont(self.font())
        row = self.fontMetrics().height()
        width = self._gutter.width()
        current = self.textCursor().blockNumber()
        folded = {cursor.blockNumber() for cursor in self._folds}
        for block, top, _height in self._visible_blocks():
            line = block.blockNumber() + 1
            is_current = block.blockNumber() == current
            painter.setPen(QColor(colors.text if is_current else colors.disabled))
            area = QRect(10, top, width - 32, row)
            painter.drawText(area, Qt.AlignmentFlag.AlignRight, str(line))
            if problems := self._problems.get(line):
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(_color(min(item.severity for item in problems))))
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.drawEllipse(QPoint(6, top + row // 2), 3, 3)
            if line in self._regions:
                self._paint_arrow(painter, width, top + row // 2, block.blockNumber() in folded)

    def _paint_arrow(self, painter: QPainter, width: int, middle: int, is_folded: bool) -> None:
        colors = theme.current()
        x = width - 13
        points = [(-2, -4), (3, 0), (-2, 4)] if is_folded else [(-4, -2), (0, 3), (4, -2)]
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors.accent if is_folded else colors.border))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.drawPolygon(QPolygon([QPoint(x + dx, middle + dy) for dx, dy in points]))

    def press_gutter(self, point: QPoint) -> None:
        line = self.line_at(point.y())
        if not line:
            return
        if line in self._regions and point.x() > self._gutter.width() - 24:
            self.toggle_fold(line)
        else:
            self.go_to(line)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if not self._folds:
            return
        colors = theme.current()
        painter = QPainter(self.viewport())
        painter.setPen(QColor(colors.muted))
        folded = {cursor.blockNumber() for cursor in self._folds}
        for block, top, height in self._visible_blocks():
            if block.blockNumber() in folded:
                line = block.layout().lineAt(block.layout().lineCount() - 1)
                x = round(line.naturalTextWidth() + self.contentOffset().x()) + 14
                row = self.fontMetrics().height()
                box = QRect(x, top + height - row + 3, 26, row - 6)
                painter.drawRoundedRect(box, 3, 3)
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, "⋯")

    def toggle_fold(self, line: int) -> None:
        """Hide or show the region that starts at ``line``."""
        block = self.document().findBlockByNumber(line - 1)
        if any(cursor.block() == block for cursor in self._folds):
            self._unfold(block)
            return
        if line not in self._regions:
            return
        cursor = QTextCursor(block)
        self._folds.append(cursor)
        last = self._regions[line]
        position = self.textCursor()
        if line <= position.blockNumber() < last:
            position.setPosition(block.position() + block.length() - 1)
            self.setTextCursor(position)
        self._show_blocks(block.next(), last, visible=False)

    def fold_all(self) -> None:
        """Fold the outermost regions below the document environment."""
        text = self.document()
        for line in sorted(self._regions):
            block = text.findBlockByNumber(line - 1)
            if block.isVisible() and not re.match(r"\s*\\begin\{document\}", block.text()):
                folded = any(cursor.block() == block for cursor in self._folds)
                if not folded:
                    self.toggle_fold(line)

    def unfold_all(self) -> None:
        self._folds = []
        self._show_blocks(self.document().firstBlock(), self.blockCount(), visible=True)

    def _unfold(self, block: QTextBlock) -> None:
        """Show the region that starts at ``block``, keeping the regions folded inside it."""
        self._folds = [cursor for cursor in self._folds if cursor.block() != block]
        line = block.blockNumber() + 1
        last = self._regions.get(line, line)
        current = block.next()
        while current.isValid() and (current.blockNumber() < last or not current.isVisible()):
            current.setVisible(True)
            inner = current.blockNumber() + 1
            if inner in self._regions and any(fold.block() == current for fold in self._folds):
                current = self.document().findBlockByNumber(self._regions[inner])
            else:
                current = current.next()
        self._relayout()

    def _show_blocks(self, block: QTextBlock, last: int, *, visible: bool) -> None:
        while block.isValid() and block.blockNumber() < last:
            block.setVisible(visible)
            block = block.next()
        self._relayout()

    def _relayout(self) -> None:
        document = self.document()
        document.markContentsDirty(0, document.characterCount())
        layout = document.documentLayout()
        layout.documentSizeChanged.emit(layout.documentSize())
        self.viewport().update()
        self._gutter.update()

    def _reveal(self, block: QTextBlock) -> None:
        """Unfold until ``block`` is visible."""
        while block.isValid() and not block.isVisible():
            above = [fold for fold in self._folds if fold.blockNumber() < block.blockNumber()]
            if not above:
                self.unfold_all()
                return
            self._unfold(max(above, key=lambda fold: fold.blockNumber()).block())

    def _cursor_moved(self) -> None:
        block = self.textCursor().block()
        if not block.isVisible():
            self._reveal(block)
        if self._places and not self._inside_places():
            self._places = []
        self._decorate()
        self._gutter.update()

    def _inside_places(self) -> bool:
        first = min(place.selectionStart() for place in self._places)
        last = max(place.selectionEnd() for place in self._places)
        return first <= self.textCursor().position() <= last

    def _settle(self) -> None:
        """Do what is too slow for every key: regions, spelling, and tell the window."""
        revision = self.document().revision()
        has_changed = revision != self._read_revision
        if has_changed and self.language == "latex":
            self._regions = folding.regions(self.source())
            for fold in list(self._folds):
                if fold.blockNumber() + 1 not in self._regions:
                    self._unfold(fold.block())
        self._read_revision = revision
        self._marks = self._misspellings()
        self._decorate()
        self._gutter.update()
        if has_changed:
            self.settled.emit()

    def settle_now(self) -> None:
        """Finish a pending update, for example before saving."""
        if self._timer.isActive():
            self._timer.stop()
            self._settle()

    def refresh_spelling(self) -> None:
        """Mark the wrong words again, after a change of dictionaries."""
        self._marks = self._misspellings()
        self._decorate()

    def _misspellings(self) -> list[QTextEdit.ExtraSelection]:
        """Mark the wrong words on the screen."""
        if self.is_misspelled is None or self.language != "latex":
            return []
        look = QTextCharFormat()
        look.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
        look.setUnderlineColor(QColor(theme.current().error))
        scan = SCANNERS[self.language]
        marks = []
        for block, _top, _height in self._visible_blocks():
            state = max(block.previous().userState(), 0) if block.previous().isValid() else 0
            for start, word in _words(block.text(), scan, state):
                if self.is_misspelled(word):
                    begin = block.position() + units(block.text()[:start])
                    marks.append(self._mark(begin, begin + units(word), look))
        return marks

    def _mark(self, start: int, end: int, look: QTextCharFormat) -> QTextEdit.ExtraSelection:
        mark = QTextEdit.ExtraSelection()
        mark.cursor = QTextCursor(self.document())
        mark.cursor.setPosition(start)
        mark.cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        mark.format = look
        return mark

    def _decorate(self) -> None:
        """Draw the current line, brackets, search results, problems and wrong words."""
        colors = theme.current()
        marks = []
        cursor = self.textCursor()
        if not cursor.hasSelection():
            line = QTextEdit.ExtraSelection()
            line.format.setBackground(QColor(colors.current_line))
            line.format.setProperty(QTextCharFormat.Property.FullWidthSelection, True)
            line.cursor = cursor
            line.cursor.clearSelection()
            marks.append(line)
        first = self.firstVisibleBlock().position()
        last = self.cursorForPosition(self.viewport().rect().bottomRight()).block()
        limit = last.position() + last.length()
        found = QTextCharFormat()
        found.setBackground(QColor(colors.match))
        marks += [
            self._mark(start, end, found)
            for start, end in self._found
            if end > start and first <= end and start <= limit
        ]
        marks += self._problem_marks(first, limit)
        marks += [mark for mark in self._marks if not mark.cursor.isNull()]
        marks += self._bracket_marks(cursor)
        self.setExtraSelections(marks)

    def _problem_marks(self, first: int, limit: int) -> list[QTextEdit.ExtraSelection]:
        marks = []
        for line, problems in self._problems.items():
            block = self.document().findBlockByNumber(line - 1)
            if not block.isValid() or not first <= block.position() <= limit:
                continue
            severity = min(problem.severity for problem in problems)
            text = block.text()
            if severity is Severity.LAYOUT or not text.strip():
                continue
            look = QTextCharFormat()
            look.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
            look.setUnderlineColor(QColor(_color(severity)))
            start = units(text[: len(text) - len(text.lstrip())])
            end = units(text.rstrip())
            marks.append(self._mark(block.position() + start, block.position() + end, look))
        return marks

    def _bracket_marks(self, cursor: QTextCursor) -> list[QTextEdit.ExtraSelection]:
        """Mark the bracket next to the cursor and its pair, within a limited distance."""
        if cursor.hasSelection():
            return []
        document, position = self.document(), cursor.position()
        for at in (position, position - 1):
            character = document.characterAt(at) if at >= 0 else ""
            if character and character in "{}[]":
                other = _matching_bracket(document, at, character)
                look = QTextCharFormat()
                colors = theme.current()
                look.setBackground(QColor(colors.selection))
                if other is None:
                    look.setBackground(QColor(colors.current_line))
                    look.setForeground(QColor(colors.error))
                places = (at,) if other is None else (at, other)
                return [self._mark(place, place + 1, look) for place in places]
        return []

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._suggestions and self._suggestions.isVisible() and self._press_in_list(event):
            return
        if self._press_special(event):
            event.accept()
            return
        super().keyPressEvent(event)
        typed = event.text()
        if typed and (typed.isprintable() or event.key() == Qt.Key.Key_Backspace):
            self._offer_after(typed)

    def _press_in_list(self, event: QKeyEvent) -> bool:
        """Handle a key while the suggestions are open; return whether it was used."""
        suggestions, key = self._suggestions, event.key()
        steps = {
            Qt.Key.Key_Down: 1,
            Qt.Key.Key_Up: -1,
            Qt.Key.Key_PageDown: 8,
            Qt.Key.Key_PageUp: -8,
        }
        if key in steps:
            suggestions.step(steps[key])
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
            self._accept(suggestions.current())
            return True
        if key == Qt.Key.Key_Escape:
            suggestions.close_list()
            return True
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End):
            suggestions.close_list()
        return False

    def _press_special(self, event: QKeyEvent) -> bool:
        key, modifiers = event.key(), event.modifiers()
        shift = modifiers == Qt.KeyboardModifier.ShiftModifier
        plain = modifiers == Qt.KeyboardModifier.NoModifier
        if self.isReadOnly():
            return False
        if key == Qt.Key.Key_Tab and plain:
            self._press_tab()
        elif key == Qt.Key.Key_Backtab:
            if not self._visit_place(-1):
                self.indent(outdent=True)
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (plain or shift):
            self._press_enter(plain=shift)
        elif key == Qt.Key.Key_Escape and self._places:
            self._places = []
        elif key == Qt.Key.Key_Backspace and plain:
            return self._erase_pair()
        elif self.settings.auto_close and event.text():
            return self._type_pair(event.text())
        else:
            return False
        return True

    def _press_tab(self) -> None:
        cursor = self.textCursor()
        if self._visit_place(1):
            return
        if cursor.hasSelection() and "\u2029" in cursor.selectedText():
            self.indent()
            return
        next_character = self.document().characterAt(cursor.position())
        if not cursor.hasSelection() and next_character and next_character in "}])$":
            cursor.movePosition(QTextCursor.MoveOperation.NextCharacter)
            self.setTextCursor(cursor)
            return
        column = characters(cursor.block().text(), cursor.positionInBlock())
        width = self.settings.tab_width
        cursor.insertText(" " * (width - column % width))

    def _visit_place(self, step: int) -> bool:
        """Go to another place of the snippet; return whether there is a snippet."""
        if not self._places:
            return False
        self._place += step
        if not 0 <= self._place < len(self._places):
            self._places = []
            return step > 0
        places, target = self._places, self._places[self._place]
        self._places = []
        self.setTextCursor(target)
        self._places = places if self._place < len(places) - 1 else []
        return True

    def _press_enter(self, *, plain: bool) -> None:
        """Break the line and indent; close the environment or continue the list just typed."""
        cursor = self.textCursor()
        block = cursor.block().text()
        column = characters(block, cursor.positionInBlock())
        before, after = block[:column], block[column:]
        indent = before[: len(before) - len(before.lstrip())]
        cursor.beginEditBlock()
        cursor.removeSelectedText()
        if self.language == "latex" and not plain and not self._continue_latex(
            cursor, before, after, indent
        ):
            closes = before.rstrip()[-1:] in PAIRS and after[:1] == PAIRS[before.rstrip()[-1]]
            cursor.insertText("\n" + indent + (self.unit() if closes else ""))
            if closes:
                position = cursor.position()
                cursor.insertText("\n" + indent)
                cursor.setPosition(position)
        elif self.language != "latex" or plain:
            cursor.insertText("\n" + indent)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def _continue_latex(self, cursor: QTextCursor, before: str, after: str, indent: str) -> bool:
        """Handle Enter after ``\\begin{...}`` or at the end of an item."""
        opening = _LAST_BEGIN.search(before)
        if opening and not after.strip():
            name = opening[1]
            text = self.source()
            position = characters(text, cursor.position())
            is_closed = folding.matching_boundary(text, position - len(before) + opening.start())
            inner = "\n" + indent + ("" if name == "document" else self.unit())
            is_list = name in LIST_ENVIRONMENTS and is_closed is None
            cursor.insertText(inner + ("\\item " if is_list else ""))
            if is_closed is None:
                place = cursor.position()
                cursor.insertText(f"\n{indent}\\end{{{name}}}")
                cursor.setPosition(place)
            return True
        item = _ITEM_LINE.match(before)
        if item and not after.strip():
            if not item[3].strip():
                cursor.movePosition(
                    QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor
                )
                cursor.insertText(item[1])
                return True
            cursor.insertText(f"\n{item[1]}\\item ")
            return True
        return False

    def _type_pair(self, typed: str) -> bool:
        """Close brackets and dollars, wrap the selection, or step over a closing character."""
        cursor = self.textCursor()
        document = self.document()
        following = document.characterAt(cursor.position())
        preceding = document.characterAt(cursor.position() - 1) if cursor.position() else ""
        closing = {**PAIRS, "$": "$"}.get(typed)
        if self.language == "text" or preceding == "\\" and not cursor.hasSelection():
            return False
        if cursor.hasSelection():
            if closing is None:
                return False
            start, end = cursor.selectionStart(), cursor.selectionEnd()
            cursor.beginEditBlock()
            cursor.setPosition(end)
            cursor.insertText(closing)
            cursor.setPosition(start)
            cursor.insertText(typed)
            cursor.endEditBlock()
            cursor.setPosition(start + 1)
            cursor.setPosition(end + 1, QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(cursor)
            return True
        if typed in ("}", "]", ")", "$") and following == typed:
            cursor.movePosition(QTextCursor.MoveOperation.NextCharacter)
            self.setTextCursor(cursor)
            self._close_list()
            return True
        if typed == '"' and self.language == "latex" and self.settings.smart_quotes:
            return self._type_quote(cursor, preceding)
        if closing is None or following not in ("", "\u2029", " ", "\t", "}", "]", ")", ",", "."):
            return False
        if typed == "$" and preceding == "$":
            return False
        cursor.insertText(typed + closing)
        cursor.movePosition(QTextCursor.MoveOperation.PreviousCharacter)
        self.setTextCursor(cursor)
        if typed == "{":
            self._offer_after(typed)
        return True

    def _type_quote(self, cursor: QTextCursor, preceding: str) -> bool:
        """Write the quotation marks of LaTeX instead of a straight quote in prose."""
        if self.is_in_code(cursor):
            return False
        opens = not preceding or preceding in " \u2029\t\u00a0([{~-"
        cursor.insertText("``" if opens else "''")
        return True

    def is_in_code(self, cursor: QTextCursor) -> bool:
        """Tell whether the cursor is in a formula, a comment or verbatim text."""
        block = cursor.block()
        state = max(block.previous().userState(), 0) if block.previous().isValid() else 0
        column = characters(block.text(), cursor.positionInBlock())
        found, end = tokens.scan_line(block.text()[:column], state)
        code = (tokens.Kind.COMMENT, tokens.Kind.VERBATIM, tokens.Kind.MATH, tokens.Kind.NAME)
        is_inside = bool(found) and sum(found[-1][:2]) >= column and found[-1][2] in code
        return is_inside or bool(end & ~tokens.PREAMBLE)

    def _erase_pair(self) -> bool:
        cursor = self.textCursor()
        document, position = self.document(), cursor.position()
        if cursor.hasSelection() or not position or not self.settings.auto_close:
            return False
        opened = document.characterAt(position - 1)
        if {**PAIRS, "$": "$"}.get(opened) != document.characterAt(position):
            return False
        cursor.setPosition(position - 1)
        cursor.setPosition(position + 1, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        self._close_list()
        return True

    def _offer_after(self, typed: str) -> None:
        """Open, update or close the suggestions after a key."""
        is_open = self._suggestions is not None and self._suggestions.isVisible()
        if typed.isalpha() or typed in ("{", ",", "\\", "*") or is_open:
            self.offer(automatic=True)

    def offer(self, *, automatic: bool = False) -> None:
        """Show what fits at the cursor; ``automatic`` waits for one letter of a command."""
        cursor = self.textCursor()
        if self.language != "latex" or cursor.hasSelection():
            return
        text = cursor.block().text()
        column = characters(text, cursor.positionInBlock())
        before, after = text[:column], text[column:]
        state = max(cursor.block().previous().userState(), 0) if cursor.blockNumber() else 0
        found = None
        if state & ~tokens.PREAMBLE < tokens.VERBATIM and not (automatic and before.endswith("\\")):
            found = completion.complete(before, after, self.context())
        if found is None:
            self._close_list()
            return
        if self._suggestions is None:
            self._suggestions = Suggestions(self.window())
            self._suggestions.chosen.connect(self._accept)
        elif self._suggestions.parentWidget() is not self.window():
            self._suggestions.setParent(self.window())
        start = QTextCursor(cursor.block())
        start.setPosition(cursor.block().position() + units(text[: found.start]))
        anchor = self.cursorRect(start)
        origin = self.viewport().mapTo(self.window(), anchor.topLeft())
        anchor.moveTopLeft(origin)
        anchor.setBottom(
            self.viewport().mapTo(self.window(), self.cursorRect(cursor).bottomLeft()).y()
        )
        self._suggestions.open(found, self.font(), anchor)

    def _close_list(self) -> None:
        if self._suggestions is not None:
            self._suggestions.close_list()

    def _accept(self, item: completion.Item | None) -> None:
        found = self._suggestions.completion if self._suggestions else None
        self._close_list()
        if item is None or found is None:
            return
        cursor = self.textCursor()
        block = cursor.block()
        text = block.text()
        cursor.setPosition(block.position() + units(text[: found.start]))
        cursor.setPosition(
            block.position() + units(text[: found.end]), QTextCursor.MoveMode.KeepAnchor
        )
        cursor.beginEditBlock()
        cursor.removeSelectedText()
        self.insert_snippet(item.snippet, cursor)
        cursor.endEditBlock()
        if item.snippet.endswith(("{‹1›}", "{‹2›}")) and self._place == 0:
            self._offer_after("{")
        if item.package:
            self.package_used.emit(item.package)

    def focusOutEvent(self, event: QEvent) -> None:
        super().focusOutEvent(event)
        self._close_list()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if steps := self._wheel.add(event.angleDelta().y()):
                self.zoom_requested.emit(steps)
            event.accept()
            return
        self._close_list()
        super().wheelEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._close_list()
        super().mousePressEvent(event)
        is_control = event.modifiers() & Qt.KeyboardModifier.ControlModifier
        if event.button() == Qt.MouseButton.LeftButton and is_control:
            found = self.name_at(self.cursorForPosition(event.position().toPoint()))
            if found:
                self.definition_requested.emit(*found)

    def name_at(self, cursor: QTextCursor) -> tuple[str, str] | None:
        """Return the command and the name written in its argument at ``cursor``."""
        text = cursor.block().text()
        column = characters(text, cursor.positionInBlock())
        for match in _NAME_AT.finditer(text):
            if match.start(2) <= column <= match.end(2):
                start = match.start(2)
                for part in match[2].split(","):
                    if start <= column <= start + len(part):
                        return match[1], part.strip()
                    start += len(part) + 1
        return None

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            point = self.viewport().mapFrom(self, event.pos())
            cursor = self.cursorForPosition(point)
            QToolTip.showText(event.globalPos(), self._hint(cursor), self)
            return True
        is_escape = event.type() == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_Escape
        if is_escape and (self._places or (self._suggestions and self._suggestions.isVisible())):
            event.accept()
            return True
        return super().event(event)

    def _hint(self, cursor: QTextCursor) -> str:
        """Return the text of the tooltip for the place under the mouse."""
        found, document = self.name_at(cursor), self.context().document
        if found and document:
            command, name = found
            if command in REFERENCE_COMMANDS:
                return completion.describe_label(document, name)
            if command in CITATION_COMMANDS:
                return completion.describe_entry(document, name)
        return _problem_text(self.problems_at(cursor.blockNumber() + 1))

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        cursor = self.cursorForPosition(event.pos())
        if not self.textCursor().hasSelection():
            self.setTextCursor(cursor)
        menu = self.createStandardContextMenu(event.pos())
        first = menu.actions()[0] if menu.actions() else None
        extra = self._word_actions(cursor, menu) + self._name_actions(cursor, menu)
        if extra:
            menu.insertActions(first, extra)
            menu.insertSeparator(first)
        menu.exec(event.globalPos())
        menu.deleteLater()

    def _word_actions(self, cursor: QTextCursor, menu: QMenu) -> list[QAction]:
        """Return the corrections of the word under the mouse, when it is misspelled."""
        if self.is_misspelled is None or self.language != "latex":
            return []
        text = cursor.block().text()
        column = characters(text, cursor.positionInBlock())
        state = max(cursor.block().previous().userState(), 0) if cursor.blockNumber() else 0
        words = _words(text, SCANNERS["latex"], state)
        found = next((item for item in words if 0 <= column - item[0] <= len(item[1])), None)
        if found is None or not self.is_misspelled(found[1]):
            return []
        start, word = found
        begin = cursor.block().position() + units(text[:start])
        target = self._mark(begin, begin + units(word), QTextCharFormat()).cursor
        actions = [QAction(suggestion, menu) for suggestion in self.suggest(word)]
        for action in actions:
            action.triggered.connect(partial(target.insertText, action.text()))
        if not actions:
            actions = [QAction(tr("No suggestions"), menu, enabled=False)]
        learn = QAction(tr("Add “{word}” to the dictionary", word=word), menu)
        learn.triggered.connect(lambda: self.word_learned.emit(word))
        separator = QAction(menu)
        separator.setSeparator(True)
        return [*actions, learn, separator]

    def _name_actions(self, cursor: QTextCursor, menu: QMenu) -> list[QAction]:
        actions = []
        found = self.name_at(cursor)
        if found:
            command, name = found
            go = QAction(tr("Go to definition"), menu)
            go.triggered.connect(lambda: self.definition_requested.emit(command, name))
            actions.append(go)
            is_label = command == "label" or command in REFERENCE_COMMANDS
            if is_label or command in CITATION_COMMANDS:
                rename = QAction(tr("Rename “{name}”…", name=name), menu)
                kind = "label" if is_label else "citation"
                rename.triggered.connect(lambda: self.rename_requested.emit(kind, name))
                actions.append(rename)
        if self.language == "latex":
            show = QAction(tr("Show in the PDF"), menu)
            show.triggered.connect(self.pdf_requested)
            actions.append(show)
        return actions

    def canInsertFromMimeData(self, source: QMimeData) -> bool:
        """Leave the files that are not images to the window, which opens them."""
        if files := _local_files(source):
            return bool(_images(files))
        return source.hasImage() or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source: QMimeData) -> None:
        """Paste text as it is; images go to the window, which copies them to the project."""
        if files := _local_files(source):
            if images := _images(files):
                self.images_received.emit(images)
        elif source.hasImage() and not source.hasText():
            image = source.imageData()
            if isinstance(image, QImage) and not image.isNull():
                self.images_received.emit([image])
        else:
            super().insertFromMimeData(source)


def _local_files(source: QMimeData) -> list[Path]:
    """Return the files of this computer that were dropped or pasted."""
    return [Path(url.toLocalFile()) for url in source.urls() if url.isLocalFile()]


def _images(files: list[Path]) -> list[Path]:
    return [path for path in files if path.suffix.lower() in IMAGE_SUFFIXES]


def _blocks(first: QTextBlock, last: QTextBlock) -> list[QTextBlock]:
    blocks = [first]
    while blocks[-1] != last and blocks[-1].next().isValid():
        blocks.append(blocks[-1].next())
    return blocks


def _equal_ends(old: str, new: str) -> tuple[int, int]:
    """Return how many characters are equal at the start and, after them, at the end."""
    limit = min(len(old), len(new))
    start = next((n for n in range(limit) if old[n] != new[n]), limit)
    limit -= start
    return start, next((n for n in range(limit) if old[-1 - n] != new[-1 - n]), limit)


def _edit(block: QTextBlock, start: int, end: int, text: str) -> None:
    cursor = QTextCursor(block)
    cursor.setPosition(block.position() + start)
    cursor.setPosition(block.position() + end, QTextCursor.MoveMode.KeepAnchor)
    cursor.insertText(text)


def _color(severity: Severity) -> str:
    colors = theme.current()
    return {Severity.ERROR: colors.error, Severity.WARNING: colors.warning}.get(
        severity, colors.disabled
    )


def _problem_text(problems: list[Problem]) -> str:
    """Return the text of a tooltip; the messages may hold document text, so it stays plain."""
    return "\n\n".join(
        problem.message + (f"\n{problem.advice}" if problem.advice else "") for problem in problems
    )


def _matching_bracket(document: QTextDocument, at: int, character: str) -> int | None:
    """Return the position of the bracket that pairs with the one at ``at``."""
    pairs = {"{": ("}", 1), "[": ("]", 1), "}": ("{", -1), "]": ("[", -1)}
    other, step = pairs[character]
    if document.characterAt(at - 1) == "\\":
        return at
    depth, position = 0, at
    end = document.characterCount()
    for _ in range(SEARCH_LIMIT):
        position += step
        if not 0 <= position < end:
            return None
        found = document.characterAt(position)
        if found not in (character, other) or document.characterAt(position - 1) == "\\":
            continue
        if found == character:
            depth += 1
        elif depth:
            depth -= 1
        else:
            return position
    return at


def _words(
    text: str, scan: Callable[[str, int], tuple[list[tokens.Token], int]], state: int
) -> Iterable[tuple[int, str]]:
    """Yield the words of ``text`` that should be spelled correctly, with their offsets.

    The preamble is left out, and so is a chunk with an accent written as a command, because its
    letters are not a word on their own.
    """
    found, _ = scan(text, state)
    if state & tokens.PREAMBLE:
        return
    has_accents = _ACCENT.search(text) is not None
    for start, piece in tokens.prose(text, found):
        for match in _WORD.finditer(piece):
            begin = start + match.start()
            if has_accents:
                left = max(text.rfind(" ", 0, begin), text.rfind("\t", 0, begin)) + 1
                right = text.find(" ", begin)
                if _ACCENT.search(text[left : right if right >= 0 else len(text)]):
                    continue
            yield begin, match[0]
