"""What is open: the settings, the project, its document and the running compilation.

The widgets listen to the signals of ``Workspace`` and never talk to each other about the
document. Compiling, finding TeX and loading dictionaries happen in other threads; their results
come back as signals, which Qt delivers in the thread of the interface.
"""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QLocale, QObject, QTimer, Signal

from .. import checks, settings, spelling
from ..build import Builder, BuildRequest, BuildResult, pdf_path
from ..completion import Context
from ..errors import BuildError, SyncTexError, VulpetexError
from ..i18n import language, tr
from ..index import Document, SourceIndex, normalized
from ..library import Library
from ..problems import Problem
from ..project import Project
from ..settings import Settings
from ..synctex import SyncTex
from ..toolchain import Toolchain, detect
from ..wordcount import count_words

OUTPUT_INTERVAL_MS = 100


def _usual_dictionaries() -> list[str]:
    """Return the dictionaries for a document that does not say its language.

    The person may read more languages than the one of the interface, so the others that the
    system lists count too.
    """
    dictionaries = {"pt": "pt_BR", "en": "en_US"}
    names = [language(), *QLocale.system().uiLanguages()]
    return list(dict.fromkeys(dictionaries[name[:2]] for name in names if name[:2] in dictionaries))


class Workspace(QObject):
    project_changed = Signal()
    refreshed = Signal()
    problems_changed = Signal()
    build_started = Signal()
    build_step = Signal(str)
    build_output = Signal(str)
    build_finished = Signal(object)
    toolchain_found = Signal()
    speller_ready = Signal()
    failed = Signal(str)
    _finished = Signal(object)
    _found = Signal(object)
    _loaded = Signal()

    def __init__(self, personal: Settings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.settings = personal
        self.library = Library()
        self.sources = SourceIndex()
        self.speller = spelling.Speller()
        self.toolchain = Toolchain()
        self.has_searched_tools = False
        self._search = 0
        self.project: Project | None = None
        self.document: Document | None = None
        self.items: list[tuple[Path, bool]] = []
        self.files: list[Path] = []
        self.problems: list[Problem] = []
        self.last_result: BuildResult | None = None
        self._from_log: list[Problem] = []
        self._current: Path | None = None
        self._builder: Builder | None = None
        self._builds_again = False
        self._request: BuildRequest | None = None
        self._synctex: SyncTex | None = None
        self._languages: tuple[str, ...] | None = None
        self._words: dict[Path, tuple[str, int]] = {}
        self._lines: deque[str] = deque()
        self._output_timer = QTimer(self, interval=OUTPUT_INTERVAL_MS)
        self._output_timer.timeout.connect(self._flush_output)
        self._finished.connect(self._build_done)
        self._found.connect(self._toolchain_done)
        self._loaded.connect(self.speller_ready)

    def save_settings(self) -> None:
        """Store the personal settings; a failure is reported and does not interrupt the work."""
        try:
            settings.save(self.settings)
        except VulpetexError as error:
            self.failed.emit(str(error))

    def open_project(self, folder: Path) -> None:
        """Open ``folder``; raises ``ProjectError`` when it cannot be opened."""
        project = Project(folder, self.settings.output_folder)
        self.close_project()
        self.project = project
        self.settings.last_project = str(project.folder)
        self.save_settings()
        try:
            self.library.opened(project.folder)
        except VulpetexError as error:
            self.failed.emit(str(error))
        self.rescan()
        self.project_changed.emit()

    def close_project(self) -> None:
        self.cancel()
        self._builder = None
        self._builds_again = False
        self._output_timer.stop()
        self.project = None
        self.document = None
        self.items = []
        self.files = []
        self.sources = SourceIndex()
        self.last_result = None
        self._from_log = []
        self._current = None
        self._synctex = None
        self.problems = []

    def rescan(self) -> None:
        """Read the folder of the project again, then the document."""
        self.sources.forget_documents()
        self.items = list(self.project.items()) if self.project else []
        self.files = [path for path, is_folder in self.items if not is_folder]
        self.refresh()

    def set_current(self, path: Path | None) -> None:
        """Say which file is being edited; it may belong to another document of the project."""
        if path != self._current:
            self._current = path
            self.refresh()

    def main_file(self) -> Path | None:
        return self.document.root if self.document else None

    def refresh(self) -> None:
        """Read what changed in the sources and check the document again."""
        if self.project is None:
            return
        root = self.project.main_file(self._current, self.sources, self.files)
        if self.document is not None and root != self.document.root:
            self._from_log = []
            self._synctex = None
        self.document = self.sources.document(root) if root else None
        self._update_problems()
        self._choose_dictionaries()
        self.refreshed.emit()

    def _update_problems(self) -> None:
        found = checks.check(self.document, self.sources) if self.document else []
        self.problems = checks.merge(self._from_log, found)
        self.problems_changed.emit()

    def context(self) -> Context:
        """Return what the completion list needs, except the environments open at the cursor."""
        base = self.document.root.parent if self.document else Path.cwd()
        return Context(self.document, base, self.files)

    def count_in(self, text: str) -> int:
        return count_words(text)

    def word_count(self) -> int:
        """Return the words of the whole document; a file is counted again only if it changed."""
        total = 0
        for path in self.document.files if self.document else ():
            text = self.sources.text(path) or ""
            known = self._words.get(path)
            if known is None or known[0] != text:
                known = text, count_words(text)
                self._words[path] = known
            total += known[1]
        return total

    def request(self) -> BuildRequest | None:
        """Return how the document would be compiled now."""
        if self.project is None or self.document is None:
            return None
        return self.project.request(self.document.root, self.sources, self.settings)

    def pdf(self) -> Path | None:
        """Return the PDF of the document when it exists."""
        request = self.request()
        if request is None:
            return None
        try:
            path = pdf_path(request)
        except BuildError:
            return None
        return path if path.is_file() else None

    @property
    def is_building(self) -> bool:
        return self._builder is not None

    def build(self) -> None:
        """Compile the document, whose files must be saved before.

        During a compilation this asks for another one after it, because the running one may
        have read the files already.
        """
        if self.is_building:
            self._builds_again = True
            return
        request = self.request()
        if request is None:
            return
        builder = Builder(self.toolchain, self.build_step.emit, self._lines.append)
        self._builder, self._request = builder, request
        self._lines.clear()
        self._output_timer.start()
        self.build_started.emit()

        def work() -> None:
            outcome: BuildResult | str = tr("The compilation stopped because of an internal error.")
            try:
                outcome = builder.build(request)
            except VulpetexError as error:
                outcome = str(error)
            finally:
                self._finished.emit((builder, outcome))

        self._run(work, "build")

    def cancel(self) -> None:
        self._builds_again = False
        if self._builder is not None:
            self._builder.cancel()

    def _flush_output(self) -> None:
        lines = []
        while self._lines and len(lines) < 5000:
            lines.append(self._lines.popleft())
        if lines:
            self.build_output.emit("\n".join(line.rstrip("\r\n") for line in lines))

    def _build_done(self, outcome: tuple[Builder, BuildResult | str]) -> None:
        builder, result = outcome
        if builder is not self._builder:
            return
        self._flush_output()
        self._output_timer.stop()
        self._builder = None
        self._synctex = None
        again, self._builds_again = self._builds_again, False
        if isinstance(result, str):
            self.failed.emit(result)
            self.build_finished.emit(None)
        else:
            self.last_result = result
            if self.document and self._request and self.document.root == self._request.root:
                found = checks.check(self.document, self.sources)
                self._from_log = checks.only_in_log(result.problems, found)
                self._update_problems()
            self.build_finished.emit(result)
        if again:
            self.build()

    def synctex(self) -> SyncTex | None:
        """Return the link between the PDF and the source, read when it is first needed."""
        pdf = self.pdf()
        if self._synctex is None and pdf is not None and self.document:
            try:
                self._synctex = SyncTex.load(pdf, self.document.root.parent)
            except SyncTexError as error:
                self.failed.emit(str(error))
        return self._synctex

    def find_toolchain(self) -> None:
        """Look for TeX again; only the answer of the latest search counts."""
        self._search += 1
        number, preferred = self._search, self.settings.tex_folder
        self.has_searched_tools = False
        self._run(lambda: self._found.emit((number, detect(preferred))), "toolchain")

    def _toolchain_done(self, answer: tuple[int, Toolchain]) -> None:
        number, toolchain = answer
        if number == self._search:
            self.toolchain = toolchain
            self.has_searched_tools = True
            self.toolchain_found.emit()

    def spelling_languages(self) -> list[str]:
        """Return the dictionaries for the document: the chosen ones or the ones it declares."""
        installed = spelling.available()
        chosen = [code for code in self.settings.spelling_languages if code in installed]
        if chosen:
            return chosen
        root = self.document.root if self.document else None
        source = (self.sources.text(root) if root else None) or ""
        options = spelling.document_languages(source)
        return spelling.languages_for(options, installed, _usual_dictionaries())

    def _choose_dictionaries(self) -> None:
        if not self.settings.spelling:
            return
        languages = tuple(self.spelling_languages())
        if languages != self._languages:
            self._languages = languages
            self.load_dictionaries()

    def load_dictionaries(self) -> None:
        """Load the dictionaries of the document in another thread."""
        languages, words = self.spelling_languages(), list(self.settings.personal_words)

        def work() -> None:
            self.speller.use(languages, words)
            self._loaded.emit()

        self._run(work, "dictionaries")

    def learn(self, word: str) -> None:
        """Add ``word`` to the personal dictionary."""
        if word not in self.settings.personal_words:
            self.settings.personal_words = sorted([*self.settings.personal_words, word])
            self.save_settings()
            self.speller.use(self.spelling_languages(), self.settings.personal_words)
            self.speller_ready.emit()

    @staticmethod
    def _run(work: Callable[[], None], name: str) -> None:
        threading.Thread(target=work, name=name, daemon=True).start()

    def describe(self, path: Path) -> str:
        """Return ``path`` as the interface shows it: relative to the project when inside."""
        return self.project.relative(path) if self.project else str(normalized(path))

    def missing_tools(self) -> str:
        """Return why nothing can be compiled, or an empty string."""
        if not self.has_searched_tools or self.toolchain:
            return ""
        return tr("TeX was not found. Press F5 to install it, or choose its folder in the settings.")
