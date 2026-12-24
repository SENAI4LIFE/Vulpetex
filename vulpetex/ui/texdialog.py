"""The window that offers to install TeX and shows how the installation goes."""

from __future__ import annotations

import threading

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..errors import InstallError
from ..i18n import tr
from ..installer import Installer, distribution
from ..process import Cancelled
from . import desktop
from .widgets import label

TEX_LIVE_PAGE = "https://tug.org/texlive"
STOP_SECONDS = 15
WIDTH = 520


class TexDialog(QDialog):
    """Offers the distribution for this computer. The program stays usable meanwhile.

    ``ended`` tells that an installation finished, whatever its result; ``declined``, that the
    person does not want to be asked again; ``folder_requested``, that TeX is somewhere else.
    """

    ended = Signal(bool)
    declined = Signal()
    folder_requested = Signal()
    _stepped = Signal(str)
    _printed = Signal(str)
    _progressed = Signal(object)
    _finished = Signal(object)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Install TeX"))
        self.setFixedWidth(WIDTH)
        self.offer = distribution()
        self._installer: Installer | None = None
        self._thread: threading.Thread | None = None
        self.text = label(self._offer_text(), wraps=True)
        self.step = label("", "muted")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.detail = label("", "muted")
        self.detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.error = label("", "error", wraps=True)
        self.page = QPushButton(tr("Open its page"))
        self.page.clicked.connect(self._open_page)
        self.folder = QPushButton(tr("It is already installed…"))
        self.folder.clicked.connect(self._choose_folder)
        self.later = QPushButton(tr("Not now"))
        self.later.clicked.connect(self._decline)
        self.start = QPushButton(tr("Install"))
        self.start.setDefault(True)
        self.start.clicked.connect(self.install)
        self.stop = QPushButton(tr("Stop"))
        self.stop.clicked.connect(self.cancel)
        for item in (self.page, self.folder, self.later, self.stop):
            item.setAutoDefault(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        for item in (self.text, self.step, self.bar, self.detail, self.error):
            layout.addWidget(item)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        buttons.addWidget(self.page)
        buttons.addWidget(self.folder)
        buttons.addStretch(1)
        for item in (self.later, self.start, self.stop):
            buttons.addWidget(item)
        layout.addLayout(buttons)
        self._stepped.connect(self.step.setText)
        self._printed.connect(self._show_line)
        self._progressed.connect(self._show_progress)
        self._finished.connect(self._show_result)
        self._show_state()

    def _offer_text(self) -> str:
        if self.offer is None:
            return tr(
                "TeX turns the documents into PDF, and it was not found on this computer. Install "
                "TeX Live with the program manager of your system."
            )
        return tr(
            "TeX turns the documents into PDF, and it was not found on this computer. Vulpetex can "
            "install {name} now, only for your user: about {size} MB are downloaded and it takes a "
            "few minutes. You can go on working meanwhile.",
            name=self.offer.name,
            size=self.offer.download,
        )

    @property
    def is_busy(self) -> bool:
        return self._installer is not None

    def _show_state(self) -> None:
        busy = self.is_busy
        for item in (self.step, self.bar, self.detail, self.stop):
            item.setVisible(busy)
        for item in (self.page, self.folder, self.later):
            item.setVisible(not busy)
        self.start.setVisible(not busy and self.offer is not None)
        self.error.setVisible(bool(self.error.text()) and not busy)
        self.adjustSize()

    def install(self) -> None:
        """Install the distribution in another thread."""
        if self.is_busy or self.offer is None:
            return
        installer = Installer(self._stepped.emit, self._printed.emit, self._progressed.emit)
        self._installer = installer

        def work() -> None:
            outcome: str | None = tr("The installation stopped because of an internal error.")
            try:
                installer.install()
                outcome = None
            except InstallError as error:
                outcome = str(error)
            except Cancelled:
                outcome = ""
            finally:
                self._finished.emit(outcome)

        self.error.setText("")
        self.stop.setEnabled(True)
        self._show_state()
        self._thread = threading.Thread(target=work, name="installer", daemon=True)
        self._thread.start()

    def cancel(self) -> None:
        """Stop the installation; the window changes when it has really ended."""
        if self._installer is not None:
            self.stop.setEnabled(False)
            self.step.setText(tr("Stopping…"))
            self._installer.cancel()

    def abandon(self) -> None:
        """Stop the installation and wait, so that nothing unfinished stays on the disk."""
        self.cancel()
        if self._thread is not None:
            self._thread.join(STOP_SECONDS)
        self._installer = None

    def _show_line(self, line: str) -> None:
        text, elide = " ".join(line.split()), Qt.TextElideMode.ElideRight
        metrics = self.detail.fontMetrics()
        self.detail.setText(metrics.elidedText(text, elide, self.detail.width()))

    def _show_progress(self, fraction: float | None) -> None:
        self.bar.setRange(0, 0 if fraction is None else 100)
        self.bar.setValue(0 if fraction is None else round(100 * fraction))

    def _show_result(self, problem: str | None) -> None:
        """Receive ``None`` after a success, and an empty text when the person stopped it."""
        self._installer = None
        self.error.setText(problem or "")
        self._show_state()
        if problem is None:
            self.accept()
        self.ended.emit(problem is None)

    def _open_page(self) -> None:
        desktop.open_url(QUrl(self.offer.page if self.offer else TEX_LIVE_PAGE))

    def _choose_folder(self) -> None:
        self.hide()
        self.folder_requested.emit()

    def _decline(self) -> None:
        self.hide()
        self.declined.emit()

    def reject(self) -> None:
        """Ignore the Esc key during an installation, which has its own button to stop."""
        if not self.is_busy:
            self._decline()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Hide without a refusal, because the program also closes this window when it quits."""
        event.setAccepted(not self.is_busy)
