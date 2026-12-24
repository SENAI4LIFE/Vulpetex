"""Opening files, folders and addresses in the programs of the system.

A project may come from the internet, so only documents and images are opened: a script or a
program is shown in its folder instead of being started. Addresses are limited to the web and
e-mail.

A packaged program changes the library path of its process, and a program started from it would
load the wrong libraries. The path is therefore restored while another program starts; on Linux,
where Qt would pass on the changed environment, the opener is started here.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

from ..process import child_environment, system_libraries

SAFE_SCHEMES = ("http", "https", "mailto")
OPENED_SUFFIXES = (
    ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp", ".svg", ".eps",
    ".ps", ".ods", ".odt", ".odp", ".odg", ".xlsx", ".docx", ".pptx", ".zip",
)  # fmt: skip


def open_url(url: QUrl) -> bool:
    """Open a web or e-mail address; return whether a program could be started."""
    return url.scheme().lower() in SAFE_SCHEMES and _open(url)


def open_path(path: Path) -> bool:
    """Open a folder, a document or an image; show any other file in its folder."""
    if path.is_dir() or path.suffix.lower() in OPENED_SUFFIXES:
        return _open(QUrl.fromLocalFile(str(path)))
    return reveal(path)


def reveal(path: Path) -> bool:
    """Show ``path`` in the file manager, selected where the system allows it."""
    if sys.platform == "win32" and path.exists():
        explorer = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"), "explorer.exe")
        with system_libraries():
            subprocess.Popen(f'"{explorer}" /select,"{path}"')
        return True
    return _open(QUrl.fromLocalFile(str(path if path.is_dir() else path.parent)))


def _open(url: QUrl) -> bool:
    if sys.platform != "linux" or not getattr(sys, "frozen", False):
        with system_libraries():
            return QDesktopServices.openUrl(url)
    try:
        subprocess.Popen(
            ["xdg-open", url.toString()],
            env=child_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return False
    return True
