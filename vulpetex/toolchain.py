"""Finding the TeX distribution installed on the computer.

Programs are searched in the folder chosen in the settings, then in ``PATH``, then in the
folders where MiKTeX, TeX Live and TinyTeX install themselves, because installers do not always
update ``PATH`` for programs that are already running.

Relative entries of ``PATH`` are ignored and the current folder is never searched. Otherwise a
downloaded project could contain a ``pdflatex.exe`` of its own and have it executed.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .packages import MikTex, TexLive, manager_for
from .process import WINDOWS, capture

PROGRAMS = ("pdflatex", "xelatex", "lualatex", "latexmk", "bibtex", "biber", "makeindex")
VERSION_TIMEOUT_SECONDS = 20

_DISTRIBUTION = re.compile(r"\(((?:TeX Live|MiKTeX|Web2C)[^)\n]*)\)")


@dataclass(frozen=True)
class Toolchain:
    """The programs found; ``name`` is what ``--version`` reports, such as ``TeX Live 2026``.

    ``packages`` installs LaTeX packages, where Vulpetex can do that.
    """

    name: str = ""
    programs: Mapping[str, Path] = field(default_factory=dict)
    packages: MikTex | TexLive | None = None

    @property
    def is_miktex(self) -> bool:
        return self.name.startswith("MiKTeX")

    def __bool__(self) -> bool:
        return any(engine in self.programs for engine in ("pdflatex", "xelatex", "lualatex"))


def _path_folders() -> list[Path]:
    entries = os.environ.get("PATH", "").split(os.pathsep)
    folders = [Path(entry.strip('"')) for entry in entries if entry.strip('"')]
    return [folder for folder in folders if folder.is_absolute()]


def _newest(pattern_root: Path, pattern: str) -> list[Path]:
    """Return the folders that match, newest release first; TeX Live names them by year."""
    try:
        return sorted(pattern_root.glob(pattern), reverse=True)
    except OSError:
        return []


def personal_folder() -> Path:
    """Return where the distribution of one user is: MiKTeX on Windows, TinyTeX elsewhere."""
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA", _drive())) / "Programs" / "MiKTeX"
    return Path.home() / ".TinyTeX"


def _drive() -> Path:
    return Path(os.environ.get("SYSTEMDRIVE", "C:") + "\\")


def _known_folders() -> list[Path]:
    if WINDOWS:
        drive = _drive()
        roaming = Path(os.environ.get("APPDATA", drive))
        programs = Path(os.environ.get("PROGRAMFILES", drive / "Program Files"))
        return [
            *_newest(drive / "texlive", "20[0-9][0-9]/bin/windows"),
            *_newest(drive / "texlive", "20[0-9][0-9]/bin/win32"),
            *program_folders(personal_folder()),
            *program_folders(programs / "MiKTeX"),
            roaming / "TinyTeX" / "bin" / "windows",
        ]
    home = Path.home()
    return [
        *_newest(Path("/usr/local/texlive"), "20[0-9][0-9]/bin/*"),
        *_newest(Path("/opt/texlive"), "20[0-9][0-9]/bin/*"),
        *_newest(home / "texlive", "20[0-9][0-9]/bin/*"),
        *program_folders(personal_folder()),
        home / "bin",
        home / ".local" / "bin",
        Path("/usr/local/bin"),
        Path("/usr/bin"),
    ]


def program_folders(folder: Path) -> list[Path]:
    """Return where the programs may be when ``folder`` is a distribution or one of its parts."""
    patterns = ("bin/*", "20[0-9][0-9]/bin/*", "miktex/bin/*", "texmfs/install/miktex/bin/*")
    return [folder, *(found for pattern in patterns for found in _newest(folder, pattern))]


def find_program(name: str, folders: list[Path]) -> Path | None:
    """Return the full path of ``name`` in the first folder that has it."""
    for folder in folders:
        candidate = folder / (name + ".exe" if WINDOWS else name)
        if candidate.is_file() and (WINDOWS or os.access(candidate, os.X_OK)):
            return candidate
    return None


def detect(preferred: str = "") -> Toolchain:
    """Find the programs, looking in the ``preferred`` folder first; may take a few seconds."""
    folders = program_folders(Path(preferred)) if Path(preferred).is_absolute() else []
    folders += [*_path_folders(), *_known_folders()]
    found = {name: find_program(name, folders) for name in PROGRAMS}
    programs = {name: path for name, path in found.items() if path is not None}
    engine = next((programs[name] for name in PROGRAMS[:3] if name in programs), None)
    if engine is None:
        return Toolchain("", programs)
    output = capture([engine, "--version"], engine.parent, VERSION_TIMEOUT_SECONDS)
    match = _DISTRIBUTION.search(output)
    manager = manager_for(engine)
    unknown = "MiKTeX" if isinstance(manager, MikTex) else "TeX"
    return Toolchain(match[1] if match else unknown, programs, manager)
