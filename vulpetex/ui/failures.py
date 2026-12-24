"""Showing the errors of the program itself.

Python writes an unexpected error to the terminal, and a program opened from the desktop has
none: the action would just do nothing. The details go to a file and the first error of a session
to a dialog. The next ones only go to the file, because an error while drawing repeats itself.
"""

from __future__ import annotations

import contextlib
import sys
import threading
import time
import traceback
from pathlib import Path
from types import TracebackType

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QWidget

from .. import __version__
from ..i18n import tr
from ..userdirs import data_dir
from .widgets import show_error

MAX_BYTES = 500_000


def log_path() -> Path:
    return data_dir() / "errors.log"


class Failures(QObject):
    """Receives the errors of every thread; the dialog belongs to the one of the interface."""

    _happened = Signal(str)

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self._window = window
        self._was_shown = False
        self._happened.connect(self._show, Qt.ConnectionType.QueuedConnection)

    def install(self) -> None:
        sys.excepthook = self.handle
        threading.excepthook = lambda failure: self.handle(
            failure.exc_type, failure.exc_value, failure.exc_traceback
        )

    def handle(
        self, kind: type[BaseException], error: BaseException | None, trace: TracebackType | None
    ) -> None:
        if not issubclass(kind, Exception):
            sys.__excepthook__(kind, error, trace)
            return
        details = "".join(traceback.format_exception(kind, error, trace))
        if sys.stderr is not None:
            sys.stderr.write(details)
        with contextlib.suppress(OSError):
            _store(details)
        self._happened.emit(f"{kind.__name__}: {error}")

    def _show(self, summary: str) -> None:
        if self._was_shown:
            return
        self._was_shown = True
        text = tr(
            "An unexpected error interrupted the last action: {error}\n\n"
            "The details are in {path}.",
            error=summary,
            path=log_path(),
        )
        show_error(self._window, text)


def _store(details: str) -> None:
    """Add an error to the file, which starts again when it gets too long."""
    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    is_long = path.is_file() and path.stat().st_size > MAX_BYTES
    moment = time.strftime("%Y-%m-%d %H:%M:%S")
    with path.open("w" if is_long else "a", encoding="utf-8") as file:
        file.write(f"{moment} Vulpetex {__version__}\n{details}\n")
