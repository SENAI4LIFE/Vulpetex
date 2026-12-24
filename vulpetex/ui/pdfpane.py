"""The PDF viewer with its toolbar, its search bar and the text shown while there is no PDF."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from .pdfview import ZOOM_STEPS, PdfView
from .widgets import ComboBox, button, label, line, search_field


class PdfPane(QWidget):
    locate_requested = Signal()
    external_requested = Signal(object)
    export_requested = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.view = PdfView()
        self.page = QSpinBox()
        self.page.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.page.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.page.setKeyboardTracking(False)
        self.page.setFixedWidth(48)
        self.page.setAccessibleName(tr("Page"))
        self.page.valueChanged.connect(self.view.go_to_page)
        self.total = label("", "muted")
        self.zoom = ComboBox()
        self.zoom.setAccessibleName(tr("Zoom"))
        self.zoom.setToolTip(tr("Zoom"))
        self.zoom.setMinimumContentsLength(9)
        self.zoom.addItem(tr("Fit width"), "width")
        self.zoom.addItem(tr("Fit page"), "page")
        for step in ZOOM_STEPS:
            self.zoom.addItem(f"{step:.0%}", step)
        self.zoom.activated.connect(self._choose_zoom)
        self._bar = QWidget()
        row = QHBoxLayout(self._bar)
        row.setContentsMargins(8, 4, 6, 4)
        row.setSpacing(3)
        row.addWidget(self.page)
        row.addWidget(self.total)
        row.addStretch(1)
        row.addWidget(button("minus", tr("Zoom out"), lambda: self.view.step_zoom(-1)))
        row.addWidget(self.zoom)
        row.addWidget(button("plus", tr("Zoom in"), lambda: self.view.step_zoom(1)))
        row.addStretch(1)
        row.addWidget(button("search", tr("Search in the PDF"), self.open_search))
        row.addWidget(
            button("locate-fixed", tr("Show the cursor position (F6)"), self.locate_requested.emit)
        )
        row.addWidget(button("download", tr("Save a copy of the PDF"), self._export))
        row.addWidget(button("external-link", tr("Open in another program"), self._open_outside))
        self._search_bar = QWidget()
        search_row = QHBoxLayout(self._search_bar)
        search_row.setContentsMargins(8, 4, 6, 4)
        search_row.setSpacing(3)
        self.field = search_field(tr("Search in the PDF"), self.view.search)
        self.field.returnPressed.connect(lambda: self.view.step_result(1))
        self.count = label("", "muted")
        search_row.addWidget(self.field, 1)
        search_row.addWidget(self.count)
        search_row.addWidget(
            button("chevron-up", tr("Previous result"), lambda: self.view.step_result(-1))
        )
        search_row.addWidget(
            button("chevron-down", tr("Next result"), lambda: self.view.step_result(1))
        )
        search_row.addWidget(button("x", tr("Close"), self.close_search))
        self._search_bar.hide()
        self.message = label("", "muted", wraps=True)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setContentsMargins(30, 30, 30, 30)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.message)
        self.stack.addWidget(self.view)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        for item in (self._bar, line(), self._search_bar):
            layout.addWidget(item)
        layout.addWidget(self.stack, 1)
        self.view.page_changed.connect(self._show_page)
        self.view.zoom_changed.connect(self._show_zoom)
        self.view.results_changed.connect(self._show_count)
        find = QShortcut(QKeySequence.StandardKey.Find, self, self.open_search)
        find.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self._search_bar, self.close_search)
        escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.show_message("")

    def show_pdf(self, path: Path) -> None:
        """Show ``path``; raises ``DocumentError`` when it cannot be read."""
        self.view.open(path)
        self._bar.setEnabled(True)
        self.stack.setCurrentWidget(self.view)

    def show_message(self, text: str) -> None:
        """Show ``text`` in place of the PDF."""
        self.view.close_document()
        self._search_bar.hide()
        self.field.clear()
        self.message.setText(text)
        self._bar.setEnabled(False)
        self.stack.setCurrentWidget(self.message)

    def has_pdf(self) -> bool:
        return self.view.path is not None

    def _show_page(self, page: int, total: int) -> None:
        self.page.blockSignals(True)
        self.page.setRange(min(1, total), total)
        self.page.setValue(page)
        self.page.blockSignals(False)
        self.total.setText(tr("of {total}", total=total) if total else "")

    def _show_zoom(self, zoom: float) -> None:
        """Show the mode or the closest step; a zoom between two steps gets its own text."""
        index = self.zoom.findData(self.view.fit or None)
        if index < 0:
            index = next((n for n, step in enumerate(ZOOM_STEPS, 2) if abs(step - zoom) < 0.005), -1)
        self.zoom.setCurrentIndex(index)
        self.zoom.setToolTip(f"{zoom:.0%}")

    def _choose_zoom(self, index: int) -> None:
        value = self.zoom.itemData(index)
        if isinstance(value, str):
            self.view.set_fit(value)
        else:
            self.view.set_zoom(value)

    def open_search(self) -> None:
        if self.has_pdf():
            self._search_bar.show()
            self.field.setFocus()
            self.field.selectAll()

    def close_search(self) -> None:
        self._search_bar.hide()
        self.field.clear()
        self.view.setFocus()

    def _show_count(self, number: int, total: int) -> None:
        if number:
            shown = tr("{number} of {total}", number=number, total=total)
        else:
            shown = tr("{total} found", total=total) if total else tr("No results")
        self.count.setText(shown if self.field.text() else "")

    def _open_outside(self) -> None:
        if self.view.path:
            self.external_requested.emit(self.view.path)

    def _export(self) -> None:
        if self.view.path:
            self.export_requested.emit(self.view.path)
