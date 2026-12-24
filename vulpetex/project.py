"""A project: the folder that holds the files of a document.

Any folder can be opened as a project; nothing is written to it until the user changes a project
setting. Those settings live in ``.vulpetex.json`` so that they travel with the project. The file
may come from someone else, so every value is checked against a list or confined to the folder.

Names of new files must be valid on Windows even when they are created on Linux, because the same
project is meant to be opened on both.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from .build import ENGINES, BuildRequest, is_generated, output_directory
from .errors import BuildError, ProjectError
from .i18n import tr
from .index import Document, SourceIndex, normalized
from .settings import Settings, read_json, write_json

SETTINGS_NAME = ".vulpetex.json"
SKIPPED_FOLDERS = frozenset(
    {"__pycache__", "node_modules", "$RECYCLE.BIN", "System Volume Information"}
)
MAX_SCANNED_FILES = 5000
MAX_SCANNED_DEPTH = 6
MAX_LEVELS_ABOVE = 3
MAX_ROOTS_READ = 40
MAIN_NAMES = ("main", "principal", "tese", "thesis", "dissertacao", "tcc", "article", "artigo")
UNICODE_PACKAGES = frozenset({"fontspec", "unicode-math", "polyglossia", "xeCJK"})
LUA_PACKAGES = frozenset({"luacode", "luatexja", "luatexja-fontspec"})

_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = re.compile(r"(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(?:\..*)?", re.IGNORECASE)
_MAGIC = re.compile(r"^[ \t]*%[ \t]*!T[eE]X[ \t]+(?:TS-)?(\w+)[ \t]*=[ \t]*(\S.*?)[ \t]*$", re.MULTILINE)


@dataclass
class ProjectSettings:
    """Empty values mean "decide automatically" or "use the personal setting"."""

    main: str = ""
    engine: str = ""
    output: str | None = None
    latexmk: bool | None = None


def check_name(name: str) -> str:
    """Return ``name`` without outer spaces; raises ``ProjectError`` when it is not portable."""
    cleaned = name.strip()
    if not cleaned or cleaned in (".", ".."):
        raise ProjectError(tr("Type a name."))
    if _FORBIDDEN.search(cleaned):
        raise ProjectError(
            tr(
                "A name cannot contain any of these characters: {characters}",
                characters='< > : " / \\ | ? *',
            )
        )
    if _RESERVED.fullmatch(cleaned) or cleaned.endswith("."):
        raise ProjectError(tr("Windows does not accept the name “{name}”.", name=cleaned))
    return cleaned


def magic_comments(text: str) -> dict[str, str]:
    """Return the ``% !TEX name = value`` lines at the top of a source file."""
    head = "\n".join(text.split("\n", 30)[:30])
    return {match[1].lower(): match[2] for match in _MAGIC.finditer(head)}


def folder_of(path: Path, sources: SourceIndex | None = None) -> Path:
    """Return the project folder of a file that was opened on its own.

    It is the closest folder above it that has project settings, then the folder of the root the
    file declares, then the folder of a document that includes it, then the folder of the file.
    """
    path = normalized(path)
    sources = sources or SourceIndex()
    for folder in path.parents:
        if (folder / SETTINGS_NAME).is_file():
            return folder
    declared = magic_comments(sources.text(path) or "").get("root", "")
    root = normalized(path.parent / declared.strip('"'))
    if root.is_file() and path.is_relative_to(root.parent):
        return root.parent
    for folder in path.parents[:MAX_LEVELS_ABOVE]:
        for candidate in sorted(folder.glob("*.tex"))[:MAX_ROOTS_READ]:
            structure = sources.structure(candidate)
            is_root = structure is not None and structure.document_class
            if is_root and path in sources.document(candidate).files:
                return folder
    return path.parent


class Project:
    """An open folder. Paths passed to the methods must be inside it.

    ``default_output`` is the personal choice of output folder, used while the project has none.
    """

    def __init__(self, folder: Path, default_output: str = "build") -> None:
        self.default_output = default_output
        self.folder = normalized(folder)
        if not self.folder.is_dir():
            raise ProjectError(tr("The folder does not exist: {path}", path=self.folder))
        self.settings = self._load_settings()

    @property
    def name(self) -> str:
        return self.folder.name or str(self.folder)

    def _load_settings(self) -> ProjectSettings:
        settings = ProjectSettings()
        stored = read_json(self.folder / SETTINGS_NAME)
        if not isinstance(stored, dict):
            return settings
        main, engine = stored.get("main"), stored.get("engine")
        if isinstance(main, str) and self._is_inside(main):
            settings.main = main
        if isinstance(engine, str) and engine in ENGINES:
            settings.engine = engine
        if isinstance(stored.get("latexmk"), bool):
            settings.latexmk = stored["latexmk"]
        output = stored.get("output")
        if isinstance(output, str):
            try:
                output_directory(self.folder / "main.tex", output)
                settings.output = output
            except BuildError:
                settings.output = None
        return settings

    @property
    def output(self) -> str:
        """Return the name of the output folder in use; empty means beside the sources."""
        return self.default_output if self.settings.output is None else self.settings.output

    def save_settings(self) -> None:
        values = asdict(self.settings)
        if not values["main"]:
            del values["main"]
        if not values["engine"]:
            del values["engine"]
        stored = {name: value for name, value in values.items() if value is not None}
        write_json(self.folder / SETTINGS_NAME, stored)

    def _is_inside(self, name: str) -> bool:
        windows = PureWindowsPath(name)
        if not name or windows.drive or windows.root or PurePosixPath(name).is_absolute():
            return False
        return normalized(self.folder / name).is_relative_to(self.folder)

    def contains(self, path: Path) -> bool:
        return normalized(path).is_relative_to(self.folder)

    def relative(self, path: Path) -> str:
        """Return ``path`` as shown to the user: relative to the project, with ``/``."""
        path = normalized(path)
        return path.relative_to(self.folder).as_posix() if self.contains(path) else str(path)

    def files(self, suffixes: Iterable[str] = (), *, all_of_them: bool = False) -> Iterator[Path]:
        """Yield the files of the project in alphabetical order, without generated ones."""
        wanted = tuple(suffixes)
        for path, is_folder in self.items(all_of_them=all_of_them):
            if not is_folder and (not wanted or path.name.lower().endswith(wanted)):
                yield path

    def items(self, *, all_of_them: bool = False) -> Iterator[tuple[Path, bool]]:
        """Yield the folders and files shown to the user, each with whether it is a folder.

        A folder comes before its content. Hidden folders, the output folder and generated files
        are left out, and what is very deep or comes after thousands of files too, so opening a
        folder such as Downloads stays fast. ``all_of_them`` turns these two limits off.
        """
        output = self.output
        found = 0
        for current, folders, names in os.walk(self.folder):
            path = Path(current)
            depth = len(path.relative_to(self.folder).parts)
            folders[:] = sorted(
                (
                    name
                    for name in folders
                    if (all_of_them or depth < MAX_SCANNED_DEPTH)
                    and not name.startswith(".")
                    and name not in SKIPPED_FOLDERS
                    and (not output or name != output)
                ),
                key=str.lower,
            )
            if depth:
                yield path, True
            for name in sorted(names, key=str.lower):
                if name.startswith(".") or is_generated(name):
                    continue
                found += 1
                if found > MAX_SCANNED_FILES and not all_of_them:
                    return
                yield path / name, False

    def candidates(self, sources: SourceIndex, files: Iterable[Path] | None = None) -> list[Path]:
        """Return the files that can be compiled, the most likely main file first.

        ``files`` is the content of the project when the caller already read it.
        """
        found = []
        for path in self.files() if files is None else files:
            if path.suffix.lower() not in (".tex", ".ltx"):
                continue
            structure = sources.structure(path)
            if structure and structure.document_class and structure.document_class != "subfiles":
                found.append(path)
        order = {name: position for position, name in enumerate(MAIN_NAMES)}
        return sorted(
            found,
            key=lambda path: (
                len(path.relative_to(self.folder).parts),
                order.get(path.stem.lower(), len(order)),
                path.name.lower(),
            ),
        )

    def main_file(
        self, current: Path | None, sources: SourceIndex, files: Iterable[Path] | None = None
    ) -> Path | None:
        """Return the file to compile while ``current`` is being edited.

        A ``% !TEX root`` line in ``current`` wins, then the main file chosen for the project,
        then ``current`` itself when it is a complete document, then the document that includes
        it, then the most likely candidate of the folder.
        """
        text = sources.text(current) if current is not None else None
        if current is not None and text is not None and current.suffix.lower() in (".tex", ".ltx"):
            declared = magic_comments(text).get("root")
            if declared:
                target = normalized(current.parent / declared.strip('"'))
                if target.is_file():
                    return target
        if self.settings.main and (self.folder / self.settings.main).is_file():
            return normalized(self.folder / self.settings.main)
        if current is not None:
            structure = sources.structure(current) if current.suffix.lower() == ".tex" else None
            if structure and structure.document_class and structure.document_class != "subfiles":
                return current
        candidates = self.candidates(sources, files)
        if current is not None:
            for candidate in candidates:
                document = sources.document(candidate)
                if current in document.files or current in document.bibliographies:
                    return candidate
        return candidates[0] if candidates else None

    def engine(self, document: Document, sources: SourceIndex, default: str) -> str:
        """Return the engine for ``document``.

        A ``% !TEX program`` line wins, then the project setting, then the packages that only
        work with one kind of engine, then ``default``.
        """
        declared = magic_comments(sources.text(document.root) or "").get("program", "").lower()
        if declared in ENGINES:
            return declared
        if self.settings.engine:
            return self.settings.engine
        if document.packages & LUA_PACKAGES:
            return "lualatex"
        if document.packages & UNICODE_PACKAGES and default == "pdflatex":
            return "xelatex"
        return default

    def request(self, root: Path, sources: SourceIndex, settings: Settings) -> BuildRequest:
        """Return how ``root`` is compiled, joining the project and the personal settings."""
        latexmk = self.settings.latexmk
        return BuildRequest(
            root=root,
            engine=self.engine(sources.document(root), sources, settings.engine),
            use_latexmk=settings.use_latexmk if latexmk is None else latexmk,
            output_folder=self.output,
            trusted=settings.is_trusted(self.folder),
            install_packages=settings.install_packages,
        )

    def new_path(self, folder: Path, name: str) -> Path:
        """Return the path for a new item; raises ``ProjectError`` if it is taken or outside."""
        path = normalized(folder / check_name(name))
        if not self.contains(path):
            raise ProjectError(tr("This location is outside the project."))
        if path.exists():
            raise ProjectError(tr("“{name}” already exists.", name=path.name))
        return path

    def create_file(self, folder: Path, name: str, text: str = "") -> Path:
        path = self.new_path(folder, name)
        with _reporting(path.name):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))
        return path

    def create_folder(self, folder: Path, name: str) -> Path:
        path = self.new_path(folder, name)
        with _reporting(path.name):
            path.mkdir(parents=True)
        return path

    def move(self, path: Path, folder: Path, name: str = "") -> Path:
        """Rename ``path`` or move it to ``folder``; return where it is now.

        Changing only the case of a name is allowed, although Windows sees both as the same.
        """
        path = normalized(path)
        if path == self.folder or not self.contains(path):
            raise ProjectError(tr("This location is outside the project."))
        target = normalized(folder / check_name(name or path.name))
        if target.is_relative_to(path) and target != path:
            raise ProjectError(tr("A folder cannot be moved into itself."))
        if str(target) == str(path):
            return path
        same_item = target.exists() and target.samefile(path)
        if not same_item:
            target = self.new_path(folder, name or path.name)
        with _reporting(path.name):
            path.rename(target)
        if self.settings.main and normalized(self.folder / self.settings.main).is_relative_to(path):
            inner = normalized(self.folder / self.settings.main).relative_to(path)
            self.settings.main = (target / inner).relative_to(self.folder).as_posix()
            self.save_settings()
        return target

    def add_copy(self, source: Path, folder: Path, name: str = "") -> Path:
        """Copy a file from anywhere into ``folder``, numbering the name when it is taken."""
        wanted = check_name(name or source.name)
        path = normalized(folder / wanted)
        if not self.contains(path):
            raise ProjectError(tr("This location is outside the project."))
        stem, suffix = os.path.splitext(wanted)
        number = 2
        while path.exists():
            path = normalized(folder / f"{stem}-{number}{suffix}")
            number += 1
        with _reporting(source.name):
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, path)
        return path

    def delete(self, path: Path, trash: Callable[[Path], bool]) -> None:
        """Send ``path`` to the trash with ``trash``; nothing is ever erased directly."""
        path = normalized(path)
        if path == self.folder or not self.contains(path):
            raise ProjectError(tr("This location is outside the project."))
        if not trash(path):
            raise ProjectError(tr("“{name}” could not be moved to the trash.", name=path.name))

    def generated_files(self) -> list[Path]:
        """Return the auxiliary files that can be deleted without losing work.

        Everything LaTeX generates counts inside the output folder. Next to the sources a
        ``.bbl`` is kept, because it may be the only copy of a bibliography, and an auxiliary
        file counts only when a source with the same name exists.
        """
        sources = list(self.files((".tex",)))
        found: list[Path] = []
        parents = dict.fromkeys([self.folder, *(path.parent for path in sources)])
        inside = self.folder.resolve()
        for folder in [parent / self.output for parent in parents] if self.output else []:
            if folder.is_dir() and folder.resolve().is_relative_to(inside):
                items = sorted(folder.rglob("*"))
                found += [path for path in items if path.is_file() and is_generated(path.name)]
        names = {path.with_suffix("") for path in sources}
        for parent in parents:
            for path in sorted(parent.iterdir()):
                generated = is_generated(path.name) and path.suffix.lower() != ".bbl"
                stem = path.parent / path.name.split(".synctex")[0].split(".vulpetex")[0]
                if generated and path.is_file() and names & {stem, path.with_suffix("")}:
                    found.append(path)
        return list(dict.fromkeys(found))


@contextlib.contextmanager
def _reporting(name: str) -> Iterator[None]:
    """Turn an ``OSError`` about ``name`` into a ``ProjectError``."""
    try:
        yield
    except OSError as error:
        reason = error.strerror or str(error)
        raise ProjectError(tr("“{name}”: {reason}", name=name, reason=reason)) from error
