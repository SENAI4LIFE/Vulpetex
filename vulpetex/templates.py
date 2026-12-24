"""Document templates: the ones that come with the program and the ones the user saves.

A template is a folder of source files. In its text files ``<<title>>``, ``<<author>>``,
``<<year>>`` and ``<<babel>>`` are replaced by the values of the new project. In the templates of
the program, any other text between ``<<`` and ``>>`` is translated to the language of the
document, and ``<<path:name>>`` becomes the name a file or label has in that language.

Names and titles typed by the user may hold characters that LaTeX reads as commands, so they are
escaped.
"""

from __future__ import annotations

import re
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import userdirs
from .errors import DocumentError, ProjectError
from .i18n import mark, tr, translate
from .project import Project, check_name
from .textfile import read_text, write_text

BUNDLED_FOLDER = Path(__file__).parent / "assets" / "templates"
TEXT_SUFFIXES = frozenset({".tex", ".bib", ".cls", ".sty", ".ltx"})
BABEL_NAMES = {"en": "english", "pt_BR": "brazilian"}
FILE_NAMES = {
    "pt_BR": {
        "chapters": "capitulos",
        "conclusion": "conclusao",
        "development": "desenvolvimento",
        "figures": "figuras",
        "introduction": "introducao",
        "mean": "media",
        "method": "metodologia",
        "preface": "prefacio",
        "references": "referencias",
        "results": "resultados",
    }
}

_BUNDLED = (
    ("article", mark("Article"), mark("Sections, a table and references in one file."), ()),
    ("report", mark("Report"), mark("Chapters in separate files and a table of contents."), ()),
    (
        "abnt",
        mark("Academic work (ABNT)"),
        mark("Thesis or final paper in the Brazilian standard, with the abntex2 class."),
        ("pt_BR",),
    ),
    ("presentation", mark("Presentation"), mark("Slides in the 16:9 format with Beamer."), ()),
    ("book", mark("Book"), mark("Preface, chapters, references and an index."), ()),
    ("exercises", mark("Exercises or exam"), mark("Questions with points and answers."), ()),
    ("letter", mark("Letter"), mark("Sender, recipient and signature."), ()),
    ("blank", mark("Blank document"), mark("Only what is needed to start writing."), ()),
)
_FIELD = re.compile(r"<<([^<>\n]+)>>")
_ESCAPES = {
    "\\": r"\textbackslash{}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    **{character: "\\" + character for character in "&%$#_{}"},
}


@dataclass(frozen=True)
class Template:
    """``languages`` lists the languages it exists in; empty means every language."""

    name: str
    description: str
    folder: Path
    languages: tuple[str, ...] = ()
    is_personal: bool = False


def escape(text: str) -> str:
    """Return ``text`` with the characters LaTeX reserves written as ordinary ones."""
    return "".join(_ESCAPES.get(character, character) for character in text)


def personal_folder() -> Path:
    return userdirs.data_dir() / "templates"


def available() -> list[Template]:
    """Return the templates of the program followed by the ones of the user."""
    found = [
        Template(tr(name), tr(description), BUNDLED_FOLDER / folder, languages)
        for folder, name, description, languages in _BUNDLED
    ]
    personal = personal_folder()
    if personal.is_dir():
        for folder in sorted(personal.iterdir(), key=lambda path: path.name.lower()):
            if folder.is_dir():
                description = tr("Personal template.")
                found.append(Template(folder.name, description, folder, (), True))
    return found


def create(template: Template, folder: Path, title: str, author: str, language: str) -> Path:
    """Create a project in ``folder``, which must be new or empty, and return the folder."""
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise ProjectError(tr("“{name}” already exists.", name=folder.name))
    if template.languages and language not in template.languages:
        language = template.languages[0]
    names = {} if template.is_personal else FILE_NAMES.get(language, {})
    values = {
        "title": escape(title.strip()),
        "author": escape(author.strip()),
        "babel": BABEL_NAMES[language],
        "year": time.strftime("%Y"),
    }

    def replacement(match: re.Match[str]) -> str:
        key = match[1]
        if key in values:
            return values[key]
        if template.is_personal:
            return match[0]
        if key.startswith("path:"):
            name = key.removeprefix("path:")
            return names.get(name, name)
        return translate(key, language)

    try:
        folder.mkdir(parents=True, exist_ok=True)
        _copy(template.folder, folder, names, lambda text: _FIELD.sub(replacement, text))
    except (OSError, DocumentError) as error:
        raise ProjectError(tr("Could not create the project: {reason}", reason=error)) from error
    return folder


def _copy(source: Path, target: Path, names: dict[str, str], fill: Callable[[str], str]) -> None:
    for item in sorted(source.rglob("*")):
        if item.is_dir():
            continue
        parts = item.relative_to(source).parts
        *folders, name = (names.get(Path(part).stem, Path(part).stem) + Path(part).suffix for part in parts)
        path = target.joinpath(*folders, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        if item.suffix.lower() in TEXT_SUFFIXES:
            text, form = read_text(item)
            write_text(path, fill(text), form)
        else:
            shutil.copyfile(item, path)


def save_personal(project: Project, name: str) -> Path:
    """Store the sources of ``project`` as a personal template called ``name``."""
    folder = personal_folder() / check_name(name)
    if folder.exists():
        raise ProjectError(tr("“{name}” already exists.", name=folder.name))
    try:
        for path in project.files():
            target = folder / path.relative_to(project.folder)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    except OSError as error:
        raise ProjectError(tr("Could not save the template: {reason}", reason=error)) from error
    return folder
