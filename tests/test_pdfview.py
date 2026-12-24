"""Tests for the PDF viewer, with small files written by the ``pdf_bytes`` fixture."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget

from vulpetex.errors import DocumentError
from vulpetex.synctex import Box
from vulpetex.ui import pdfview
from vulpetex.ui.pdfpane import PdfPane
from vulpetex.ui.pdfview import PdfView

PAGES = ["alpha beta gamma\nsecond line", "middle page", "last page beta"]


@pytest.fixture
def pdf(tmp_path: Path, pdf_bytes: Callable[..., bytes]) -> Path:
    path = tmp_path / "file.pdf"
    path.write_bytes(pdf_bytes(PAGES, "https://example.org/x"))
    return path


@pytest.fixture
def view(qapp: object) -> Iterator[PdfView]:
    widget = PdfView()
    widget.resize(640, 480)
    widget.show()
    yield widget
    widget.close_document()
    widget.close()


def on_screen(view: PdfView, page: int, x: float, y: float) -> QPoint:
    rect = view._page_rect(page - 1)
    return (rect.topLeft() + QPointF(x, y) * view._scale()).toPoint()


def test_pages_are_drawn(view: PdfView, pdf: Path, wait: Callable[..., None]) -> None:
    view.open(pdf)
    assert view.page_count == 3
    wait(lambda: 0 in view._images)
    image = view._images[0]
    inked = [(x, y) for x in range(60, 200) for y in range(60, 80) if image.pixelColor(x, y).alpha()]
    assert inked
    assert not view.grab().isNull()


def test_pages_are_drawn_again_for_a_screen_with_more_pixels(
    view: PdfView, pdf: Path, wait: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    view.open(pdf)
    wait(lambda: 0 in view._images)
    width = view._images[0].width()
    monkeypatch.setattr(view, "devicePixelRatioF", lambda: 2.0)
    view.viewport().update()
    wait(lambda: view._images[0].width() == 2 * width)


def test_only_pages_near_the_screen_stay_in_memory(
    view: PdfView,
    pdf: Path,
    pdf_bytes: Callable[..., bytes],
    wait: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pdf.write_bytes(pdf_bytes([str(number) for number in range(12)]))
    view.open(pdf)

    def show_every_page() -> None:
        for page in range(1, 13):
            view.go_to_page(page)
            wait(lambda page=page: page - 1 in view._images)

    show_every_page()
    view.set_zoom(2.0)
    assert set(view._stale) <= {10, 11}
    monkeypatch.setattr(pdfview, "MAX_CACHED_PIXELS", 1)
    show_every_page()
    assert len(view._images) < 6


def test_the_file_can_be_replaced_while_open(
    view: PdfView, pdf: Path, pdf_bytes: Callable[..., bytes]
) -> None:
    view.open(pdf)
    view.go_to_page(2)
    place = view.verticalScrollBar().value()
    pdf.unlink()
    pdf.write_bytes(pdf_bytes([*PAGES, "one more"]))
    view.open(pdf)
    assert view.page_count == 4
    assert view.verticalScrollBar().value() == place


def test_a_damaged_file_is_reported(view: PdfView, pdf: Path, tmp_path: Path) -> None:
    view.open(pdf)
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a pdf")
    with pytest.raises(DocumentError):
        view.open(broken)
    with pytest.raises(DocumentError):
        view.open(tmp_path / "missing.pdf")
    assert view.page_count == 3
    assert view.path == pdf


def test_zoom_modes(view: PdfView, pdf: Path) -> None:
    view.open(pdf)
    wide = view.zoom
    assert view.fit == "width"
    assert abs(view._page_rect(0).width() - (view.viewport().width() - 24)) <= 2
    view.set_fit("page")
    assert view._page_rect(0).height() <= view.viewport().height()
    assert view.zoom < wide
    view.set_zoom(1.0)
    view.step_zoom(1)
    assert view.zoom == 1.1
    view.step_zoom(-1)
    assert view.zoom == 1.0
    view.set_zoom(100)
    assert view.zoom == 5.0


def test_zoom_keeps_the_point_under_the_mouse(view: PdfView, pdf: Path) -> None:
    view.open(pdf)
    view.set_zoom(1.0)
    view.go_to_page(2, 100)
    anchor = QPointF(300, 200)
    before = view.point_at(anchor)
    view.set_zoom(2.0, anchor)
    after = view.point_at(anchor)
    assert after[0] == before[0]
    assert (after[1] - before[1]).manhattanLength() < 3


def test_current_page_follows_the_scroll_bar(view: PdfView, pdf: Path) -> None:
    view.open(pdf)
    seen = []
    view.page_changed.connect(lambda page, total: seen.append((page, total)))
    view.go_to_page(3)
    assert view.current_page() == 3
    assert seen[-1] == (3, 3)
    view.go_to_page(9)
    assert view.current_page() == 3


def test_text_is_selected_and_copied(view: PdfView, pdf: Path) -> None:
    view.open(pdf)
    start, end = on_screen(view, 1, 70, 65), on_screen(view, 1, 400, 90)
    target = view.viewport()
    QTest.mousePress(target, Qt.MouseButton.LeftButton, pos=on_screen(view, 1, 60, 60))
    QTest.mouseMove(target, start)
    view._select((1, QPointF(60, 60)), (1, QPointF(400, 95)))
    QTest.mouseRelease(target, Qt.MouseButton.LeftButton, pos=end)
    assert "alpha beta gamma" in view.selected_text()
    view.copy()
    assert "second line" in QGuiApplication.clipboard().text()


def test_a_click_on_a_link_reports_its_address(view: PdfView, pdf: Path) -> None:
    opened = []
    view.link_activated.connect(lambda url: opened.append(url.toString()))
    view.open(pdf)
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=on_screen(view, 1, 80, 67))
    assert opened == ["https://example.org/x"]


@pytest.mark.parametrize(("distance", "follows"), [(5, True), (90, False)])
def test_the_mouse_may_move_a_little_on_a_link(
    view: PdfView, pdf: Path, distance: int, follows: bool
) -> None:
    opened = []
    view.link_activated.connect(opened.append)
    view.open(pdf)
    start = QPointF(on_screen(view, 1, 80, 67))
    end = start + QPointF(distance, 0)
    left = Qt.MouseButton.LeftButton
    for kind, point, held in (
        (QEvent.Type.MouseButtonPress, start, left),
        (QEvent.Type.MouseMove, end, left),
        (QEvent.Type.MouseButtonRelease, end, Qt.MouseButton.NoButton),
    ):
        place = view.viewport().mapToGlobal(point)
        event = QMouseEvent(kind, point, place, left, held, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(view.viewport(), event)
    assert bool(opened) == follows
    assert bool(view.selected_text()) != follows


def test_links_inside_the_document_change_the_page(
    view: PdfView, pdf: Path, pdf_bytes: Callable[..., bytes]
) -> None:
    pdf.write_bytes(pdf_bytes(PAGES, 2))
    view.open(pdf)
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=on_screen(view, 1, 80, 67))
    assert view.current_page() == 3


def test_control_click_asks_for_the_source(view: PdfView, pdf: Path) -> None:
    view.open(pdf)
    asked = []
    view.source_requested.connect(lambda *values: asked.append(values))
    point = on_screen(view, 1, 120, 67)
    control = Qt.KeyboardModifier.ControlModifier
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, control, point)
    page, x, y, words, offset = asked[0]
    assert page == 1
    assert abs(x - 120) < 2 and abs(y - 67) < 2
    assert "beta" in words
    assert words[offset : offset + 2].strip()


def test_search_goes_through_the_results(
    view: PdfView, pdf: Path, wait: Callable[..., None]
) -> None:
    view.open(pdf)
    counts = []
    view.results_changed.connect(lambda number, total: counts.append((number, total)))
    view.search("beta")
    wait(lambda: counts and counts[-1][1] == 2)
    assert counts[-1] == (1, 2)
    view.step_result(1)
    assert counts[-1] == (2, 2)
    assert view.current_page() == 3
    view.step_result(1)
    assert counts[-1] == (1, 2)
    view.step_result(-1)
    assert counts[-1] == (2, 2)
    view.search("")
    wait(lambda: counts[-1] == (0, 0))


def test_the_search_starts_at_the_page_on_the_screen(
    view: PdfView, pdf: Path, wait: Callable[..., None]
) -> None:
    view.open(pdf)
    view.go_to_page(2)
    counts = []
    view.results_changed.connect(lambda number, total: counts.append((number, total)))
    view.search("beta")
    wait(lambda: counts and counts[-1] == (2, 2))
    assert view.current_page() == 3


def test_a_new_compilation_keeps_the_place_of_a_searched_pdf(
    view: PdfView, pdf: Path, pdf_bytes: Callable[..., bytes], wait: Callable[..., None]
) -> None:
    view.open(pdf)
    counts = []
    view.results_changed.connect(lambda number, total: counts.append((number, total)))
    view.search("beta")
    wait(lambda: counts and counts[-1] == (1, 2))
    view.go_to_page(2)
    place = view.verticalScrollBar().value()
    pdf.write_bytes(pdf_bytes([*PAGES, "beta"]))
    view.open(pdf)
    wait(lambda: counts[-1] == (1, 3))
    assert view.verticalScrollBar().value() == place


def test_a_result_beside_the_screen_is_scrolled_into_view(
    view: PdfView, pdf: Path, pdf_bytes: Callable[..., bytes], wait: Callable[..., None]
) -> None:
    pdf.write_bytes(pdf_bytes([" " * 90 + "beta"]))
    view.open(pdf)
    view.set_zoom(4.0)
    view.horizontalScrollBar().setValue(0)
    view.search("beta")
    wait(lambda: view._result)
    assert view.horizontalScrollBar().value() > 400


def test_synctex_boxes_are_scrolled_into_view(view: PdfView, pdf: Path) -> None:
    view.open(pdf)
    view.show_boxes([Box(3, 72, 400, 200, 12)])
    assert view.current_page() == 3
    assert view._boxes
    view._clear_boxes()
    view.show_boxes([Box(30, 0, 0, 1, 1)])
    assert not view._boxes


def test_a_new_pdf_does_not_take_the_keyboard(
    qapp: object, pdf: Path, wait: Callable[..., None]
) -> None:
    window = QWidget()
    layout = QVBoxLayout(window)
    field, pane = QLineEdit(), PdfPane()
    layout.addWidget(field)
    layout.addWidget(pane)
    window.show()
    window.activateWindow()
    field.setFocus()
    wait(field.hasFocus)
    pane.show_message("Compile the document")
    pane.show_pdf(pdf)
    assert field.hasFocus()
    pane.show_message("Compile the document")
    assert field.hasFocus()
    window.close()
