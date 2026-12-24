"""Per-user folders for settings and data.

``VULPETEX_HOME`` moves both below one folder, which gives a portable installation and lets the
tests run without touching the real settings. Otherwise Windows uses ``%APPDATA%`` and
``%LOCALAPPDATA%`` and every other system follows the XDG base directory specification.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _from_environment(variable: str, fallback: Path) -> Path:
    """Return the folder in ``variable``; XDG and Windows both require it to be absolute."""
    value = os.environ.get(variable, "")
    return Path(value) if value and Path(value).is_absolute() else fallback


def config_dir() -> Path:
    """Folder of ``settings.json`` and the list of projects."""
    override = os.environ.get("VULPETEX_HOME")
    if override:
        return Path(override).resolve() / "config"
    if sys.platform == "win32":
        return _from_environment("APPDATA", Path.home() / "AppData" / "Roaming") / "Vulpetex"
    return _from_environment("XDG_CONFIG_HOME", Path.home() / ".config") / "vulpetex"


def data_dir() -> Path:
    """Folder of recovery copies, personal templates and dictionaries."""
    override = os.environ.get("VULPETEX_HOME")
    if override:
        return Path(override).resolve() / "data"
    if sys.platform == "win32":
        return _from_environment("LOCALAPPDATA", Path.home() / "AppData" / "Local") / "Vulpetex"
    return _from_environment("XDG_DATA_HOME", Path.home() / ".local" / "share") / "vulpetex"
