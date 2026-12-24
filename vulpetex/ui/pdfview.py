"""The PDF viewer: continuous pages, zoom, text selection, links, search and SyncTeX.

The file is read into memory before it is shown. An open file cannot be replaced on Windows, so a
viewer that kept it open would make the next compilation fail.

Pages are drawn by a worker thread of Qt. While a page is not ready, the last image of the same
page number is shown, so a new compilation does not make the view blink.
"""

from __future__ import annotations

import math
import time
from bisect import bisect_right
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QEvent,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    QSizeF,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtPdf import QPdfDocument, QPdfLinkModel, QPdfPageRenderer, QPdfSearchModel
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QMenu, QToolTip, QWidget

from ..errors import DocumentError
from ..i18n import tr
from ..synctex import Box
from . import theme
from .widgets import WheelSteps

ZOOM_STEPS = (0.25, 0.33, 0.5, 0.67, 0.75, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0, 4.0, 5.0)
MAX_IMAGE_PIXELS = 24_000_000
MAX_CACHED_PIXELS = 48_000_000
MAX_WAITING = 4
SEARCH_SECONDS = 0.02
WORDS_AROUND_CLICK = 60
FLASH_MS = 1600
_GAP = 12


class _Loaded:
    """A PDF in memory with the objects that read it."""

    def __init__(self, data: bytes, parent: QWidget) -> None:
        self.buffer = QBuffer(parent)
        self.buffer.setData(QByteArray(data))
        self.buffer.open(QBuffer.OpenModeFlag.ReadOnly)
        self.document = QPdfDocument(parent)
        self.document.load(self.buffer)
        self.is_valid = self.document.status() == QPdfDocument.Status.Ready
        self.renderer = QPdfPageRenderer(parent)
        self.renderer.setRenderMode(QPdfPageRenderer.RenderMode.MultiThreaded)
        self.renderer.setDocument(self.document)
        self.links = QPdfLinkModel(parent)
        self.links.setDocument(self.document)
        self.search = QPdfSearchModel(parent)
        self.search.setDocument(self.document)
        self._lines: dict[int, list[QRectF]] = {}
        self.sizes = [
            self.document.pagePointSize(page) for page in range(self.document.pageCount())
        ]

    def dispose(self) -> None:
        for item in (self.search, self.renderer, self.links, self.document, self.buffer):
            item.deleteLater()

    def nearest_text(self, page: int, point: QPointF) -> QPointF:
        """Return the closest place with text, so a selection may start in a margin."""
        if page not in self._lines:
            found = self.document.getAllText(page)
            self._lines[page] = [polygon.boundingRect() for polygon in found.bounds()]
        best, distance = point, math.inf
        for line in self._lines[page]:
            x = max(line.left() + 0.5, min(point.x(), line.right() - 0.5))
            y = max(line.top(), min(point.y(), line.bottom()))
            away = abs(x - point.x()) + 4 * abs(y - point.y())
            if away < distance:
                best, distance = QPointF(x, line.center().y()), away
        return best


class PdfView(QAbstractScrollArea):
    """``source_requested`` carries the page, counted from 1, the point clicked and the words
    around it, with the position of the click in them.
    """

    source_requested = Signal(int, float, float, str, int)
    page_changed = Signal(int, int)
    zoom_changed = Signal(float)
    results_changed = Signal(int, int)
    link_activated = Signal(QUrl)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.viewport().setMouseTracking(True)
        self.verticalScrollBar().setSingleStep(40)
        self.horizontalScrollBar().setSingleStep(40)
        self.path: Path | None = None
        self._loaded: _Loaded | None = None
        self._images: OrderedDict[int, QImage] = OrderedDict()
        self._stale: dict[int, QImage] = {}
        self._requested: dict[int, QSize] = {}
        self._zoom = 1.0
        self._fit = "width"
        self._tops: list[float] = []
        self._widest = 0.0
        self._boxes: list[Box] = []
        self._selection_start: tuple[int, QPointF] | None = None
        self._selected: dict[int, list[QRectF]] = {}
        self._selected_text = ""
        self._pressed_link: tuple[int, QPointF] | None = None
        self._searched = ""
        self._found: dict[int, int] = {}
        self._unsearched: list[int] = []
        self._result: tuple[int, int] | None = None
        self._goes_to_result = False
        self._wheel = WheelSteps()
        self._flash = QTimer(self, singleShot=True, interval=FLASH_MS)
        self._flash.timeout.connect(self._clear_boxes)
        self._searching = QTimer(self, interval=0)
        self._searching.timeout.connect(self._search_more)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)

    @property
    def page_count(self) -> int:
        return len(self._loaded.sizes) if self._loaded else 0

    @property
    def zoom(self) -> float:
        return self._zoom

    @property
    def fit(self) -> str:
        """Return ``width``, ``page`` or an empty string for a fixed zoom."""
        return self._fit

    def open(self, path: Path) -> None:
        """Show ``path``; the same place stays visible when it was already open.

        Raises ``DocumentError`` when it is not a readable PDF.
        """
        try:
            data = path.read_bytes()
        except OSError as error:
            raise DocumentError(tr("Could not open the PDF: {reason}", reason=error.strerror)) from error
        loaded = _Loaded(data, self)
        if not loaded.is_valid:
            loaded.dispose()
            raise DocumentError(tr("The PDF is damaged or protected by a password."))
        place = self._place() if path == self.path else (0, 0.0)
        self._replace(loaded, keep=path == self.path)
        self.path = path
        self._layout()
        self._go_to_place(*place)
        self._start_search()
        self.viewport().update()
        self._scrolled()

    def close_document(self) -> None:
        self.path = None
        self._replace(None, keep=False)
        self._layout()
        self._start_search()
        self.viewport().update()
        self.page_changed.emit(0, 0)

    def _replace(self, loaded: _Loaded | None, *, keep: bool) -> None:
        self._forget_images()
        if not keep:
            self._stale = {}
            self._result = None
        self._goes_to_result = False
        old, self._loaded = self._loaded, loaded
        self._boxes = []
        self._clear_selection()
        if loaded:
            loaded.renderer.pageRendered.connect(self._rendered)
        if old:
            old.dispose()

    def _scale(self) -> float:
        """Return how many pixels of the widget one PDF point takes."""
        return self._zoom * self.logicalDpiY() / 72

    def _layout(self) -> None:
        """Compute the zoom and the place of every page; keep the scroll bars in range."""
        self._tops = []
        area = self.viewport().size()
        bars = self.horizontalScrollBar(), self.verticalScrollBar()
        if not self._loaded or not self._loaded.sizes:
            for bar in bars:
                bar.setRange(0, 0)
            return
        sizes = self._loaded.sizes
        dpi = self.logicalDpiY() / 72
        widest = max(size.width() for size in sizes)
        if self._fit:
            zoom = (area.width() - 2 * _GAP) / (widest * dpi)
            if self._fit == "page":
                tallest = max(size.height() for size in sizes)
                zoom = min(zoom, (area.height() - 2 * _GAP) / (tallest * dpi))
            self._zoom = max(ZOOM_STEPS[0] / 2, min(zoom, ZOOM_STEPS[-1]))
        scale = self._scale()
        top = float(_GAP)
        for size in sizes:
            self._tops.append(top)
            top += size.height() * scale + _GAP
        self._widest = widest * scale + 2 * _GAP
        for bar, total, visible in zip(
            bars, (self._widest, top), (area.width(), area.height()), strict=True
        ):
            bar.setRange(0, max(0, round(total) - visible))
            bar.setPageStep(visible)
        self.zoom_changed.emit(self._zoom)

    def _page_rect(self, page: int) -> QRectF:
        """Return the place of ``page``, counted from 0, in the coordinates of the viewport."""
        size: QSizeF = self._loaded.sizes[page]
        scale = self._scale()
        width = size.width() * scale
        total = max(self._widest, self.viewport().width())
        left = (total - width) / 2 - self.horizontalScrollBar().value()
        top = self._tops[page] - self.verticalScrollBar().value()
        return QRectF(round(left), round(top), round(width), round(size.height() * scale))

    def _visible_pages(self) -> list[int]:
        if not self._tops:
            return []
        top = self.verticalScrollBar().value()
        bottom = top + self.viewport().height()
        first = max(bisect_right(self._tops, top) - 1, 0)
        last = bisect_right(self._tops, bottom)
        return list(range(first, min(last, len(self._tops))))

    def _place(self) -> tuple[int, float]:
        """Return the page at the top of the view and the fraction of it already passed."""
        if not self._tops:
            return 0, 0.0
        top = self.verticalScrollBar().value()
        page = max(bisect_right(self._tops, top) - 1, 0)
        height = self._loaded.sizes[page].height() * self._scale()
        return page, (top - self._tops[page]) / height

    def _go_to_place(self, page: int, fraction: float) -> None:
        if self._tops:
            page = min(page, len(self._tops) - 1)
            height = self._loaded.sizes[page].height() * self._scale()
            self.verticalScrollBar().setValue(round(self._tops[page] + fraction * height))

    def current_page(self) -> int:
        """Return the page that covers the middle of the view, counted from 1."""
        middle = self.verticalScrollBar().value() + self.viewport().height() / 2
        return max(bisect_right(self._tops, middle), 1) if self._tops else 0

    def go_to_page(self, page: int, y: float = 0.0) -> None:
        """Scroll to ``page``, counted from 1, with the point ``y`` of it near the top."""
        if 1 <= page <= len(self._tops):
            offset = max(y * self._scale() - (40 if y else _GAP), -_GAP)
            self.verticalScrollBar().setValue(round(self._tops[page - 1] + offset))

    def set_zoom(self, zoom: float, anchor: QPointF | None = None) -> None:
        """Use a fixed zoom, keeping the point under ``anchor`` in place."""
        self._change_zoom("", max(ZOOM_STEPS[0], min(zoom, ZOOM_STEPS[-1])), anchor)

    def set_fit(self, fit: str) -> None:
        """Follow the size of the view: ``width`` or ``page``."""
        self._change_zoom(fit, self._zoom, None)

    def step_zoom(self, step: int, anchor: QPointF | None = None) -> None:
        """Go to the next larger or smaller zoom of the list."""
        if step > 0:
            zoom = next((value for value in ZOOM_STEPS if value > self._zoom * 1.01), ZOOM_STEPS[-1])
        else:
            smaller = [value for value in ZOOM_STEPS if value < self._zoom * 0.99]
            zoom = smaller[-1] if smaller else ZOOM_STEPS[0]
        self.set_zoom(zoom, anchor)

    def _change_zoom(self, fit: str, zoom: float, anchor: QPointF | None) -> None:
        anchor = anchor or QPointF(self.viewport().width() / 2, 0)
        under = self.point_at(anchor)
        place = self._place()
        self._fit, self._zoom = fit, zoom
        self._forget_images()
        self._layout()
        if under and not fit:
            page, point = under
            rect = self._page_rect(page - 1)
            moved = rect.topLeft() + point * self._scale() - anchor
            for bar, delta in (
                (self.horizontalScrollBar(), moved.x()),
                (self.verticalScrollBar(), moved.y()),
            ):
                bar.setValue(round(bar.value() + delta))
        else:
            self._go_to_place(*place)
        self.viewport().update()

    def _forget_images(self) -> None:
        """Draw every page again; those on the screen show the old image meanwhile."""
        old = {**self._stale, **self._images}
        self._stale = {page: old[page] for page in self._visible_pages() if page in old}
        self._images = OrderedDict()
        self._requested = {}

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        place = self._place()
        if self._fit:
            self._forget_images()
        self._layout()
        self._go_to_place(*place)

    def _scrolled(self) -> None:
        self.page_changed.emit(self.current_page(), self.page_count)
        self.viewport().update()

    def _request(self, page: int, size: QSizeF) -> None:
        """Ask the worker thread for the image of ``page`` at the resolution of the screen.

        The thread draws in the order of the requests and none can be taken back, so only a few
        wait at a time. The others are asked for when an image arrives, if still on the screen.
        """
        ratio = self.devicePixelRatioF()
        width, height = size.width() * ratio, size.height() * ratio
        excess = width * height / MAX_IMAGE_PIXELS
        if excess > 1:
            width, height = width / excess**0.5, height / excess**0.5
        wanted = QSize(max(round(width), 1), max(round(height), 1))
        waiting = self._requested.keys() - self._images.keys()
        if self._requested.get(page) != wanted and len(waiting) < MAX_WAITING:
            self._requested[page] = wanted
            self._loaded.renderer.requestPage(page, wanted)

    def _rendered(self, page: int, size: QSize, image: QImage) -> None:
        if self.sender() is not (self._loaded.renderer if self._loaded else None):
            return
        if self._requested.get(page) != size:
            return
        self._images[page] = image
        self._images.move_to_end(page)
        self._stale.pop(page, None)
        total = sum(item.width() * item.height() for item in self._images.values())
        near = {page + step for page in self._visible_pages() for step in (-1, 0, 1)}
        for old in list(self._images):
            if total <= MAX_CACHED_PIXELS:
                break
            if old not in near:
                dropped = self._images.pop(old)
                self._requested.pop(old, None)
                total -= dropped.width() * dropped.height()
        self.viewport().update()

    def paintEvent(self, event: QPaintEvent) -> None:
        colors = theme.current()
        painter = QPainter(self.viewport())
        painter.fillRect(event.rect(), QColor(colors.hover if not colors.is_dark else colors.window))
        if not self._loaded:
            return
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        pages = self._visible_pages()
        for page in pages:
            rect = self._page_rect(page)
            painter.fillRect(rect, Qt.GlobalColor.white)
            self._request(page, rect.size())
            image = self._images.get(page, self._stale.get(page))
            if image is not None:
                painter.drawImage(rect, image)
            painter.setPen(QPen(QColor(colors.border)))
            painter.drawRect(rect.adjusted(-1, -1, 0, 0))
            self._paint_marks(painter, page, rect)
        for page in (pages[-1] + 1, pages[0] - 1) if pages else ():
            if 0 <= page < self.page_count:
                self._request(page, self._page_rect(page).size())

    def _paint_marks(self, painter: QPainter, page: int, rect: QRectF) -> None:
        """Draw search results, the selection and the place found by SyncTeX over a page."""
        scale = self._scale()

        def on_screen(area: QRectF) -> QRectF:
            return QRectF(
                rect.x() + area.x() * scale,
                rect.y() + area.y() * scale,
                area.width() * scale,
                area.height() * scale,
            )

        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        results = self._loaded.search.resultsOnPage(page) if self._found.get(page) else ()
        for index, result in enumerate(results):
            color = QColor("#FFB066" if (page, index) == self._result else "#FFE58A")
            for area in result.rectangles():
                painter.fillRect(on_screen(area), color)
        for area in self._selected.get(page, ()):
            painter.fillRect(on_screen(area), QColor("#B9D6F5"))
        for box in self._boxes:
            if box.page == page + 1:
                area = QRectF(box.x - 2, box.y - 1, box.width + 4, box.height + 2)
                painter.fillRect(on_screen(area), QColor("#FFD9B8"))
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

    def show_boxes(self, boxes: list[Box]) -> None:
        """Scroll to the place found by SyncTeX and mark it for a moment."""
        if not boxes or not 1 <= boxes[0].page <= len(self._tops):
            return
        self._boxes = boxes
        page = boxes[0].page
        shown = [box for box in boxes if box.page == page]
        corner = QPointF(min(box.x for box in shown), min(box.y for box in shown))
        end = QPointF(
            max(box.x + box.width for box in shown), max(box.y + box.height for box in shown)
        )
        self._reveal(page - 1, QRectF(corner, end))
        self._flash.start()
        self.viewport().update()

    def _reveal(self, page: int, area: QRectF) -> None:
        """Scroll until ``area`` of ``page``, counted from 0, or the start of it is visible."""
        corner = self._page_rect(page).topLeft() + area.topLeft() * self._scale()
        end = corner + QPointF(area.width(), area.height()) * self._scale()
        size = self.viewport().size()
        for bar, first, last, visible in (
            (self.verticalScrollBar(), corner.y(), end.y(), size.height()),
            (self.horizontalScrollBar(), corner.x(), end.x(), size.width()),
        ):
            if first < 30 or (last > visible - 30 and first > visible / 3):
                bar.setValue(round(bar.value() + first - visible / 3))

    def _clear_boxes(self) -> None:
        self._boxes = []
        self.viewport().update()

    def point_at(self, point: QPointF) -> tuple[int, QPointF] | None:
        """Return the page, counted from 1, and the place in it, in PDF points."""
        for page in self._visible_pages():
            rect = self._page_rect(page)
            if rect.contains(point):
                return page + 1, (point - rect.topLeft()) / self._scale()
        return None

    def _link_at(self, page: int, point: QPointF) -> object | None:
        """Return the link under a point of ``page``, counted from 1."""
        links = self._loaded.links
        if links.page() != page - 1:
            links.setPage(page - 1)
        link = links.linkAt(point)
        return link if link.isValid() or not link.url().isEmpty() else None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        found = self.point_at(event.position())
        if event.button() != Qt.MouseButton.LeftButton or not found:
            return
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._ask_for_source(*found)
            return
        self._pressed_link = found if self._link_at(*found) else None
        self._clear_selection()
        self._selection_start = found
        self.viewport().update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        found = self.point_at(event.position())
        if self._selection_start and found and event.buttons() & Qt.MouseButton.LeftButton:
            if not self._is_still_a_click(found):
                self._select(self._selection_start, found)
            return
        if not found:
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
            return
        shape = Qt.CursorShape
        is_link = self._link_at(*found) is not None
        self.viewport().setCursor(shape.PointingHandCursor if is_link else shape.IBeamCursor)

    def _is_still_a_click(self, found: tuple[int, QPointF]) -> bool:
        """Whether the mouse was pressed on a link and has not left the place."""
        if not self._pressed_link or self._selected_text or self._pressed_link[0] != found[0]:
            return False
        moved = (found[1] - self._pressed_link[1]).manhattanLength() * self._scale()
        return moved < QApplication.startDragDistance()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._selection_start = None
        found = self.point_at(event.position())
        if self._pressed_link and found and not self._selected_text:
            link = self._link_at(*found)
            if link is not None:
                self._follow(link)
        self._pressed_link = None

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if found := self.point_at(event.position()):
            self._ask_for_source(*found)

    def _follow(self, link: object) -> None:
        url = link.url()
        if not url.isEmpty():
            self.link_activated.emit(url)
        elif link.page() >= 0:
            self.go_to_page(link.page() + 1, link.location().y())

    def _ask_for_source(self, page: int, point: QPointF) -> None:
        """Ask for the source of a point, with the words around it to find the exact column."""
        document = self._loaded.document
        text = self._loaded.nearest_text(page - 1, point)
        near = document.getSelection(page - 1, text - QPointF(4, 0), text + QPointF(4, 0))
        words, offset = "", 0
        if near.isValid():
            start = max(near.startIndex() - WORDS_AROUND_CLICK, 0)
            around = document.getSelectionAtIndex(page - 1, start, 2 * WORDS_AROUND_CLICK)
            words, offset = around.text(), near.startIndex() - start
        self.source_requested.emit(page, point.x(), point.y(), words, offset)

    def _select(self, start: tuple[int, QPointF], end: tuple[int, QPointF]) -> None:
        """Select the text between two points, which may be on different pages."""
        if (end[0], end[1].y()) < (start[0], start[1].y()):
            start, end = end, start
        self._selected = {}
        texts = []
        for page in range(start[0], end[0] + 1):
            size = self._loaded.sizes[page - 1]
            first = start[1] if page == start[0] else QPointF(0, 0)
            last = end[1] if page == end[0] else QPointF(size.width(), size.height())
            found = self._loaded.document.getSelection(
                page - 1,
                self._loaded.nearest_text(page - 1, first),
                self._loaded.nearest_text(page - 1, last),
            )
            if found.isValid():
                self._selected[page - 1] = [polygon.boundingRect() for polygon in found.bounds()]
                texts.append(found.text())
        self._selected_text = "\n".join(texts).replace("\r\n", "\n")
        self.viewport().update()

    def _clear_selection(self) -> None:
        self._selected = {}
        self._selected_text = ""

    def selected_text(self) -> str:
        return self._selected_text

    def copy(self) -> None:
        if self._selected_text:
            QGuiApplication.clipboard().setText(self._selected_text)

    def search(self, text: str) -> None:
        """Look for ``text`` and go to the first result from the page on the screen on."""
        self._searched = text
        self._result = None
        self._goes_to_result = True
        self._start_search()

    def _start_search(self) -> None:
        """Search every page, a few at a time, so the window keeps answering."""
        if self._loaded:
            self._loaded.search.setSearchString(self._searched)
        pages = range(self.page_count if self._searched else 0)
        first = max(self.current_page() - 1, 0)
        self._unsearched = [*pages[first:], *pages[:first]]
        self._found = {}
        self._searching.start()

    def _search_more(self) -> None:
        end = time.monotonic() + SEARCH_SECONDS
        while self._unsearched and time.monotonic() < end:
            page = self._unsearched.pop(0)
            self._found[page] = len(self._loaded.search.resultsOnPage(page))
            if self._found[page] and self._goes_to_result:
                self._show_result(page, 0)
        if not self._unsearched:
            self._searching.stop()
        self._tell_results()
        self.viewport().update()

    def _tell_results(self) -> None:
        """Tell the number of the current result, or 0 when it is not known, and the total."""
        number = 0
        if self._result and self._result[1] < self._found.get(self._result[0], 0):
            before = (count for page, count in self._found.items() if page < self._result[0])
            number = sum(before) + self._result[1] + 1
        self.results_changed.emit(number, sum(self._found.values()))

    def step_result(self, step: int) -> None:
        """Go to the next or the previous result; after the last one comes the first."""
        if not any(self._found.values()):
            return
        results = self._loaded.search.resultsOnPage
        page, index = self._result or (self.current_page() - 1, -1)
        index += step
        while not 0 <= index < len(results(page)):
            page = (page + step) % self.page_count
            index = 0 if step > 0 else len(results(page)) - 1
        self._show_result(page, index)
        self._tell_results()

    def _show_result(self, page: int, index: int) -> None:
        self._result = page, index
        self._goes_to_result = False
        self._reveal(page, self._loaded.search.resultsOnPage(page)[index].rectangles()[0])
        self.viewport().update()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        bar = self.verticalScrollBar()
        key = event.key()
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy()
        elif key == Qt.Key.Key_Space:
            back = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            bar.setValue(bar.value() + (-1 if back else 1) * (bar.pageStep() - 40))
        elif key == Qt.Key.Key_Home:
            bar.setValue(0)
        elif key == Qt.Key.Key_End:
            bar.setValue(bar.maximum())
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if steps := self._wheel.add(event.angleDelta().y()):
                self.step_zoom(steps, event.position())
            event.accept()
            return
        super().wheelEvent(event)

    def viewportEvent(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip and self._loaded:
            found = self.point_at(QPointF(event.pos()))
            link = self._link_at(*found) if found else None
            url = link.url().toDisplayString() if link else ""
            QToolTip.showText(event.globalPos(), url, self)
            return True
        return super().viewportEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        if not self._loaded:
            return
        menu = QMenu(self)
        copy = menu.addAction(tr("Copy"), self.copy)
        copy.setEnabled(bool(self._selected_text))
        found = self.point_at(QPointF(event.pos()))
        if found:
            menu.addAction(tr("Go to the source"), lambda: self._ask_for_source(*found))
        menu.addSeparator()
        menu.addAction(tr("Fit width"), lambda: self.set_fit("width"))
        menu.addAction(tr("Fit page"), lambda: self.set_fit("page"))
        menu.exec(event.globalPos())
        menu.deleteLater()

    def visible_area(self) -> QRect:
        """Return the part of the document on the screen, in pixels from its top left corner."""
        corner = QPoint(self.horizontalScrollBar().value(), self.verticalScrollBar().value())
        return QRect(corner, self.viewport().size())
