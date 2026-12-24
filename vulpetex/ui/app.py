"""Starting the interface."""

from __future__ import annotations

import contextlib
import os
import sys
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QStandardPaths, QTranslator
from PySide6.QtWidgets import QApplication

from .. import __version__, settings
from ..i18n import language, match_language, set_language
from . import theme
from .failures import Failures
from .mainwindow import MainWindow
from .workspace import Workspace

APP_ID = "Vulpetex"


def run(path: Path | None) -> int:
    """Show the window, open ``path`` when it is given, and return the exit code.

    A path that does not exist is reported by the window, because a program opened from the
    desktop has no terminal for an error message.
    """
    path = path.absolute() if path is not None else None
    personal = settings.load()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Vulpetex")
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("vulpetex")
    set_language(personal.language or match_language(QLocale.system().uiLanguages()))
    QLocale.setDefault(QLocale(language()))
    _leave_program_folder()
    _name_process()
    translator = _translate_qt(app)
    theme.apply(theme.choose(personal.theme))
    app.setWindowIcon(theme.app_icon())
    window = MainWindow(Workspace(personal, app))
    Failures(window).install()
    app.styleHints().colorSchemeChanged.connect(lambda _scheme: window.refresh_theme())
    window.show()
    window.workspace.find_toolchain()
    last = Path(personal.last_project) if personal.last_project else None
    if path is not None:
        window.open_path(path)
    elif personal.reopen_last_project and last is not None and last.is_dir():
        window.open_path(last)
    code = app.exec()
    app.removeTranslator(translator)
    return code


def _leave_program_folder() -> None:
    """Let the file dialogs start in the documents of the person.

    A double click starts the program in its own folder, where there is nothing to open.
    """
    documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    with contextlib.suppress(OSError):
        if Path.cwd() in (Path(sys.executable).parent, Path(sys.argv[0]).absolute().parent):
            os.chdir(documents)


def _translate_qt(app: QApplication) -> QTranslator:
    """Translate the texts that belong to Qt, such as the menu of a text field."""
    translator = QTranslator(app)
    folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if language() != "en" and translator.load(f"qtbase_{language()}", folder):
        app.installTranslator(translator)
    return translator


def _name_process() -> None:
    """Give the program its own button and icon on the Windows taskbar."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
