"""The two panels below the editor: the problems and the output of the compilation."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QPlainTextEdit,
    QScrollArea,
    QSplitter,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..problems import Problem, Severity
from . import theme
from .widgets import button, label

MAX_OUTPUT_LINES = 50_000
_PROBLEM = Qt.ItemDataRole.UserRole


class ProblemsPanel(QWidget):
    """``describe`` turns a path into the text shown in the list."""

    opened = Signal(object, int)
    layout_shown = Signal(bool)

    def __init__(self, describe: Callable[[Path], str], *, shows_layout: bool) -> None:
        super().__init__()
        self._describe = describe
        self._problems: list[Problem] = []
        self.filters: dict[Severity, QToolButton] = {}
        bar = QHBoxLayout()
        bar.setContentsMargins(8, 4, 8, 2)
        bar.setSpacing(2)
        for severity in Severity:
            choice = QToolButton()
            choice.setCheckable(True)
            choice.setChecked(severity is not Severity.LAYOUT or shows_layout)
            choice.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            choice.toggled.connect(self._fill)
            self.filters[severity] = choice
            bar.addWidget(choice)
        self.filters[Severity.LAYOUT].toggled.connect(self.layout_shown)
        self.filters[Severity.LAYOUT].setToolTip(
            tr("Lines that are too long or too loose. They rarely need attention.")
        )
        bar.addStretch(1)
        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr("Message"), tr("Place")])
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setHeaderHidden(True)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        header = self.list.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.list.currentItemChanged.connect(self._explain)
        self.list.itemActivated.connect(self._activated)
        self.list.itemClicked.connect(self._activated)
        self.advice = label("", wraps=True)
        self.detail = label("", "muted", wraps=True)
        self.detail.setFont(theme.code_font("", 9))
        for text in (self.advice, self.detail):
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            text.setAlignment(Qt.AlignmentFlag.AlignTop)
        inner = QWidget()
        column = QVBoxLayout(inner)
        column.setContentsMargins(12, 8, 12, 8)
        column.addWidget(self.advice)
        column.addWidget(self.detail)
        column.addStretch(1)
        self.explanation = QScrollArea()
        self.explanation.setWidgetResizable(True)
        self.explanation.setFrameShape(QScrollArea.Shape.NoFrame)
        self.explanation.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.explanation.setMinimumWidth(180)
        self.explanation.setWidget(inner)
        self.explanation.hide()
        self.columns = QSplitter()
        self.columns.addWidget(self.list)
        self.columns.addWidget(self.explanation)
        self.columns.setStretchFactor(0, 3)
        self.columns.setStretchFactor(1, 2)
        self.columns.setChildrenCollapsible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(bar)
        layout.addWidget(self.columns, 1)
        QShortcut(
            QKeySequence.StandardKey.Copy,
            self.list,
            self._copy,
            context=Qt.ShortcutContext.WidgetShortcut,
        )
        self._fill()

    def show_problems(self, problems: list[Problem]) -> None:
        if problems != self._problems:
            self._problems = problems
            self._fill()

    def refresh_theme(self) -> None:
        self._fill()

    def _fill(self) -> None:
        colors = theme.current()
        looks = {
            Severity.ERROR: ("circle-x", colors.error, tr("Errors")),
            Severity.WARNING: ("triangle-alert", colors.warning, tr("Warnings")),
            Severity.LAYOUT: ("info", colors.muted, tr("Layout")),
        }
        chosen = self.current()
        self.list.setUpdatesEnabled(False)
        self.list.clear()
        for severity, (icon, color, name) in looks.items():
            count = sum(problem.severity is severity for problem in self._problems)
            self.filters[severity].setIcon(theme.icon(icon, color))
            self.filters[severity].setText(f"{name} ({count})")
        for problem in self._problems:
            if not self.filters[problem.severity].isChecked():
                continue
            place = ""
            if problem.path is not None:
                place = self._describe(problem.path) + (f":{problem.line}" if problem.line else "")
            item = QTreeWidgetItem(self.list, [problem.message, place])
            icon, color, name = looks[problem.severity]
            item.setIcon(0, theme.icon(icon, color))
            item.setData(0, _PROBLEM, problem)
            item.setToolTip(0, problem.message)
            item.setData(0, Qt.ItemDataRole.AccessibleTextRole, f"{name}: {problem.message}")
            item.setForeground(1, QColor(colors.muted))
            if problem == chosen:
                self.list.setCurrentItem(item)
        self.list.setUpdatesEnabled(True)
        if self.list.currentItem() is None:
            self._explain(None)

    def current(self) -> Problem | None:
        item = self.list.currentItem()
        return item.data(0, _PROBLEM) if item else None

    def _explain(self, item: QTreeWidgetItem | None, _old: object = None) -> None:
        problem: Problem | None = item.data(0, _PROBLEM) if item else None
        advice = problem.advice if problem else ""
        detail = problem.detail if problem else ""
        self.advice.setText(advice)
        self.advice.setVisible(bool(advice))
        self.detail.setText(detail)
        self.detail.setVisible(bool(detail))
        if self.explanation.isHidden() and (advice or detail):
            width = self.columns.width()
            self.explanation.show()
            self.columns.setSizes([width * 3 // 5, width * 2 // 5])
        elif not (advice or detail):
            self.explanation.hide()

    def _activated(self, item: QTreeWidgetItem) -> None:
        problem: Problem = item.data(0, _PROBLEM)
        if problem.path is not None:
            self.opened.emit(problem.path, problem.line)

    def step(self, amount: int) -> None:
        """Go to the next or the previous problem that has a place."""
        items = [self.list.topLevelItem(n) for n in range(self.list.topLevelItemCount())]
        placed = [item for item in items if item.data(0, _PROBLEM).path is not None]
        if not placed:
            return
        current = self.list.currentItem()
        at = placed.index(current) if current in placed else (-1 if amount > 0 else 0)
        item = placed[(at + amount) % len(placed)]
        self.list.setCurrentItem(item)
        self._activated(item)

    def _copy(self) -> None:
        if problem := self.current():
            place = f"{problem.path}:{problem.line}: " if problem.path else ""
            QGuiApplication.clipboard().setText(place + problem.message)


class OutputPanel(QWidget):
    """What the programs printed, for the cases the list of problems does not explain."""

    log_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setMaximumBlockCount(MAX_OUTPUT_LINES)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setFrameShape(QPlainTextEdit.Shape.NoFrame)
        self.text.setFont(theme.code_font("", 9))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(8, 4, 8, 2)
        bar.addStretch(1)
        bar.addWidget(button("file-text", tr("Open the log file"), self.log_requested.emit))
        bar.addWidget(button("eraser", tr("Clear"), self.text.clear))
        layout.addLayout(bar)
        layout.addWidget(self.text, 1)

    def add(self, text: str) -> None:
        """Append text and follow it when the end was visible."""
        bar = self.text.verticalScrollBar()
        follows = bar.value() >= bar.maximum() - 4
        self.text.appendPlainText(text)
        if follows:
            bar.setValue(bar.maximum())

    def clear(self) -> None:
        self.text.clear()
