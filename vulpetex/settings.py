"""Personal settings, stored as JSON in the configuration folder.

A damaged or older file must never keep the program from starting: unknown names are ignored and
a value of the wrong type or outside its limits falls back to the default. A file that is not
JSON is kept beside the new one with the suffix ``.damaged``.

The list of trusted projects lives here and not inside the projects. A downloaded project could
otherwise declare itself trusted and run programs on the computer.
"""

from __future__ import annotations

import contextlib
import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from . import userdirs
from .build import ENGINES
from .errors import DocumentError
from .textfile import write_text

THEMES = ("system", "light", "dark")
COMPILE_TRIGGERS = ("manual", "save")
FONT_SIZES = range(6, 41)
TAB_WIDTHS = range(1, 9)


@dataclass
class Settings:
    """``language`` empty follows the system; ``tex_folder`` empty searches for TeX.

    ``offers_tex`` tells whether the program may offer to install TeX when it starts.
    """

    language: str = ""
    theme: str = "system"
    font_family: str = ""
    font_size: int = 11
    tab_width: int = 2
    word_wrap: bool = True
    auto_close: bool = True
    smart_quotes: bool = True
    spelling: bool = True
    spelling_languages: list[str] = field(default_factory=list)
    personal_words: list[str] = field(default_factory=list)
    tex_folder: str = ""
    engine: str = "pdflatex"
    use_latexmk: bool = False
    install_packages: bool = True
    offers_tex: bool = True
    output_folder: str = "build"
    compile_on: str = "manual"
    show_layout_problems: bool = False
    author: str = ""
    trusted_projects: list[str] = field(default_factory=list)
    window: dict[str, Any] = field(default_factory=dict)
    last_project: str = ""
    reopen_last_project: bool = True

    def is_trusted(self, folder: Path) -> bool:
        return str(folder) in self.trusted_projects

    def set_trusted(self, folder: Path, trusted: bool) -> None:
        kept = [path for path in self.trusted_projects if path != str(folder)]
        self.trusted_projects = [*kept, str(folder)] if trusted else kept


def _valid(name: str, value: Any, default: Any) -> bool:
    """Tell whether ``value`` can replace ``default`` for the setting ``name``."""
    if isinstance(default, bool) or isinstance(value, bool):
        return isinstance(default, bool) and isinstance(value, bool)
    if not isinstance(value, type(default)):
        return False
    if isinstance(value, list):
        return all(isinstance(item, str) for item in value)
    choices: dict[str, Any] = {
        "theme": THEMES,
        "font_size": FONT_SIZES,
        "tab_width": TAB_WIDTHS,
        "engine": ENGINES,
        "compile_on": COMPILE_TRIGGERS,
    }
    return name not in choices or value in choices[name]


def settings_path() -> Path:
    return userdirs.config_dir() / "settings.json"


def read_json(path: Path) -> Any:
    """Return the content of a JSON file, or ``None``; a damaged file is set aside."""
    try:
        return json.loads(path.read_text("utf-8"))
    except OSError:
        return None
    except ValueError:
        with contextlib.suppress(OSError):
            path.replace(path.with_name(path.name + ".damaged"))
        return None


def write_json(path: Path, value: Any) -> None:
    """Write ``value`` atomically, creating the folder; raises ``DocumentError`` on failure."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise DocumentError(str(error)) from error
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def load() -> Settings:
    """Return the stored settings, completed with the defaults."""
    settings = Settings()
    stored = read_json(settings_path())
    if isinstance(stored, dict):
        for item in fields(Settings):
            if item.name in stored and _valid(
                item.name, stored[item.name], getattr(settings, item.name)
            ):
                setattr(settings, item.name, stored[item.name])
    return settings


def save(settings: Settings) -> None:
    write_json(settings_path(), asdict(settings))
