"""Compiling a document: which programs run, in which order and how many times.

LaTeX learns page numbers, references and the table of contents while it runs and writes them to
auxiliary files for the next run. The builder therefore repeats the engine until those files stop
changing, and runs BibTeX, Biber or makeindex when their input changed since the last time. The
decision compares contents, not dates, so a second build of an unchanged document takes one run.

``latexmk`` does the same job but needs Perl, which MiKTeX does not include, so it is an option
and not a requirement.

Security boundary: a document can be hostile. Unless the user trusts the project,

* the engine keeps its default restricted mode, without ``-shell-escape``;
* LuaLaTeX does not run, because in that mode the Lua code of a document still changes any file;
* ``latexmk`` does not read the ``latexmkrc`` of the project, which is a Perl program, and Biber
  does not read its ``biber.conf``, which chooses the file to write;
* names read from auxiliary files are used only when they are plain file names.

A package that the distribution does not have is installed when the request allows it, and the
document is compiled again. ``packages`` says which names are accepted.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import locale
import os
import re
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path, PurePosixPath, PureWindowsPath

from .advice import advice_for
from .errors import BuildError
from .i18n import tr
from .index import Document, SourceIndex, normalized
from .latex import mask
from .logparser import (
    LogReport,
    decode_log,
    parse_biber_log,
    parse_bibtex_log,
    parse_index_log,
    parse_latex_log,
)
from .packages import missing_files, refused_packages
from .problems import Problem, Severity
from .process import WINDOWS, Cancelled, Process, Runner
from .toolchain import Toolchain

ENGINES = {"pdflatex": "pdfLaTeX", "xelatex": "XeLaTeX", "lualatex": "LuaLaTeX"}
LATEXMK_ENGINES = {"pdflatex": "-pdf", "xelatex": "-pdfxe", "lualatex": "-pdflua"}
MAX_ENGINE_RUNS = 5
MAX_INSTALLATIONS = 30
STATE_SUFFIX = ".vulpetex.json"

INPUT_SUFFIXES = frozenset(
    {".aux", ".toc", ".lof", ".lot", ".lol", ".loa", ".out", ".bbl", ".ind", ".gls", ".acr"}
    | {".nls", ".nav", ".snm", ".brf", ".thm", ".tdo", ".sls", ".ptc"}
)
OUTPUT_SUFFIXES = frozenset(
    {".log", ".blg", ".ilg", ".bcf", ".idx", ".glo", ".acn", ".nlo", ".glg", ".alg", ".nlg"}
    | {".fls", ".fdb_latexmk", ".ist", ".xdy", ".vrb", ".synctex", ".xdv", ".dvi", ".slo", ".slg"}
)
COMPOUND_SUFFIXES = (".synctex.gz", ".synctex(busy)", ".run.xml", "-blx.bib", STATE_SUFFIX)

_UNSAFE_NAME = re.compile(r"[~%\"\\\n]|\s\s|^[-&]")
_INSIGNIFICANT_AUX = re.compile(
    r"^(?:\\relax\s*|\\gdef ?\\@abspage@last\{\d+\}|\\providecommand.*|\\ulp@afterend.*)$"
)
_BIBTEX_INPUT = re.compile(r"\\(?:citation|bibdata|bibstyle)\{[^}]*\}")
_BIBDATA = re.compile(r"\\bibdata\{([^}]*)\}")
_NESTED_AUX = re.compile(r"\\@input\{([^}]*)\}")
_FILE_IN_AUX = re.compile(rb"\\(?:@input|bibdata|bibstyle)\{[^}]*\}")
_DATASOURCE = re.compile(r"<bcf:datasource[^>]*>([^<]+)</bcf:datasource>")
_GLOSSARY = re.compile(r"\\@newglossary\{[^}]*\}\{(\w+)\}\{(\w+)\}\{(\w+)\}")
_INDEX_STYLE = re.compile(r"\\@istfilename\{([^}]*)\}")
_WRITTEN = re.compile(r"^Output written on ", re.MULTILINE)
_FAILED_FILE = re.compile(r"File `([^'\n]+)' not found|inclusion failed for \"([^\"\n]+)\"")
_BROKEN_PDF = re.compile(r"(?:\S*dvipdfmx:fatal: *(\S.*)|Error \d+ \(driver return code\).*)")
_UNDEFINED_CITATION = re.compile(r"Citation [`'](.+?)' .*undefined")
_NO_ENTRY = re.compile(r"didn't find a database entry for [\"'](.+?)[\"']")


class Status(Enum):
    """``PARTIAL`` means that a PDF was produced in spite of errors."""

    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class BuildRequest:
    """What to compile. ``output_folder`` is relative to the folder of ``root``."""

    root: Path
    engine: str = "pdflatex"
    use_latexmk: bool = False
    output_folder: str = "build"
    trusted: bool = False
    install_packages: bool = False

    @property
    def needs_trust(self) -> bool:
        """Tell whether the user has to trust the project before it can be compiled."""
        return self.engine == "lualatex" and not self.trusted


@dataclass(frozen=True)
class Step:
    """One program that ran."""

    program: str
    exit_code: int
    seconds: float


@dataclass
class BuildResult:
    status: Status
    pdf: Path | None = None
    log: Path | None = None
    pages: int = 0
    seconds: float = 0.0
    problems: list[Problem] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)


def is_generated(name: str) -> bool:
    """Tell whether a file name is that of an auxiliary file of LaTeX."""
    lowered = name.lower()
    return lowered.endswith(COMPOUND_SUFFIXES) or (
        os.path.splitext(lowered)[1] in INPUT_SUFFIXES | OUTPUT_SUFFIXES
    )


def output_directory(root: Path, folder: str) -> Path:
    """Return the folder that receives the results; raises ``BuildError`` when it is unsafe.

    The setting may come from a downloaded project, so it must stay below the root file.
    """
    windows = PureWindowsPath(folder)
    if windows.drive or windows.root or PurePosixPath(folder).is_absolute() or ".." in windows.parts:
        raise BuildError(tr("The output folder must be inside the project: {folder}", folder=folder))
    return normalized(root.parent / folder)


def pdf_path(request: BuildRequest) -> Path:
    return output_directory(request.root, request.output_folder) / (request.root.stem + ".pdf")


def _ignore(_text: str) -> None:
    """Default listener."""


class Builder:
    """Runs one build at a time; ``cancel`` may be called from another thread.

    ``on_step`` receives a short description before each program starts and ``on_output`` every
    line the programs print. Both are called from the thread that runs ``build``.
    """

    def __init__(
        self,
        toolchain: Toolchain,
        on_step: Callable[[str], None] = _ignore,
        on_output: Callable[[str], None] = _ignore,
        start: Callable[..., Process] = Process,
    ) -> None:
        self.toolchain = toolchain
        self.on_step = on_step
        self.on_output = on_output
        self._runner = Runner(start)

    def cancel(self) -> None:
        """Stop the running program and every later one."""
        self._runner.cancel()

    def build(self, request: BuildRequest) -> BuildResult:
        """Compile ``request``; raises ``BuildError`` when that cannot start or go on."""
        started = time.monotonic()
        try:
            job = _Job(self, request)
            try:
                result = job.run()
            except Cancelled:
                job.remove_intermediate_files()
                result = BuildResult(Status.CANCELLED, steps=job.steps)
        except OSError as error:
            name = Path(error.filename).name if error.filename else request.root.name
            reason = error.strerror or str(error)
            raise BuildError(
                tr("The compilation stopped at the file {name}: {reason}", name=name, reason=reason)
            ) from error
        result.seconds = time.monotonic() - started
        return result

    def run(
        self,
        command: Sequence[str | Path],
        cwd: Path,
        extra: Mapping[str, str],
        on_output: Callable[[str], None],
    ) -> int:
        """Run one program to its end; raises ``Cancelled`` when the build was cancelled."""
        try:
            return self._runner.run(command, cwd, extra, on_output)
        except OSError as error:
            name = Path(str(command[0])).name
            reason = error.strerror or str(error)
            raise BuildError(tr("Could not run {name}: {reason}", name=name, reason=reason)) from error


class _Job:
    """One build of one document."""

    def __init__(self, builder: Builder, request: BuildRequest) -> None:
        self.builder = builder
        self.request = request
        self.root = normalized(request.root)
        self.base = self.root.parent
        self.name = self.root.stem
        self.output = output_directory(self.root, request.output_folder)
        self.separate = self.output != self.base
        self.folder = self.output.relative_to(self.base).as_posix() if self.separate else ""
        self.steps: list[Step] = []
        self.packages = builder.toolchain.packages if request.install_packages else None
        self.pdf_error = ""
        self.package_error = ""
        self.refusals = ""
        self.state: dict[str, str] = {}
        self.sources = SourceIndex()
        self.document: Document | None = None
        self._validate()

    def _validate(self) -> None:
        if self.request.engine not in ENGINES:
            raise BuildError(tr("Unknown compiler: {engine}", engine=self.request.engine))
        if self.request.needs_trust:
            raise BuildError(
                tr(
                    "LuaLaTeX lets a document change and delete files on this computer, so it "
                    "only compiles projects that you trust."
                )
            )
        if not self.root.is_file():
            raise BuildError(tr("The main file does not exist: {name}", name=self.root.name))
        if _UNSAFE_NAME.search(self.root.name):
            raise BuildError(
                tr(
                    "LaTeX cannot compile a file named “{name}”. Rename it without ~, %, quotation "
                    "marks, double spaces or a leading hyphen.",
                    name=self.root.name,
                )
            )

    def _program(self, name: str) -> Path:
        path = self.builder.toolchain.programs.get(name)
        if path is None and self.packages is not None:
            path = self.packages.program(name, self._manage_packages)
        if path is None:
            raise BuildError(
                tr(
                    "{program} was not found. Install TeX Live or MiKTeX, or choose the folder of "
                    "its programs in the settings.",
                    program=name,
                )
            )
        return path

    def _file(self, suffix: str) -> Path:
        return self.output / (self.name + suffix)

    def _relative(self, suffix: str) -> str:
        """Return a result file as the programs see it from the folder of the root file."""
        name = self.name + suffix
        return f"{self.folder}/{name}" if self.folder else name

    def run(self) -> BuildResult:
        self._program(self.request.engine)
        if self.request.use_latexmk:
            self._program("latexmk")
        self._prepare_folders()
        before = self._pdf_stamp()
        report = self._compile()
        if self._blames_auxiliary_file(report):
            self.remove_intermediate_files()
            report = self._compile()
        for _ in range(MAX_INSTALLATIONS):
            if not self._install_missing():
                break
            self.remove_intermediate_files()
            report = self._compile()
        return self._result(report, before)

    def _compile(self) -> LogReport:
        self.refusals = ""
        return self._latexmk() if self.request.use_latexmk else self._passes()

    def _install_missing(self) -> bool:
        """Install what the last run did not find; return whether something new is there.

        LaTeX stops at the first package that is missing, so the others that the document names
        are looked up at once.
        """
        if self.packages is None:
            return False
        log = "\n".join(decode_log(_content(self._file(suffix))) for suffix in (".log", ".blg"))
        files = missing_files(f"{log}\n{self.pdf_error}")
        if files and self.document is not None:
            named = {f"{name}.sty" for name in self.document.packages}
            files |= self.packages.absent(named, self.base, self._manage_packages)
        packages = self.packages.wanted(f"{log}\n{self.refusals}")
        return self.packages.provide(files, packages, self._manage_packages)

    def _manage_packages(self, command: Sequence[str | Path], folder: Path) -> tuple[int, str]:
        """Run a program of the package manager; return its exit code and its output."""
        name, lines = Path(command[0]).name, []

        def listen(line: str) -> None:
            lines.append(line)
            self.builder.on_output(line)

        self.builder.on_step(tr("missing packages"))
        self.builder.on_output(f"$ {name} {' '.join(str(part) for part in command[1:])}\n")
        code = self.builder.run(command, folder, {}, listen)
        if name != "kpsewhich":
            reason = next((line.strip() for line in lines if line.strip()), str(code))
            self.package_error = reason if code else ""
        return code, "".join(lines)

    def _prepare_folders(self) -> None:
        """Create the output folder and, inside it, the folders ``\\include`` writes to."""
        self.document = self.sources.document(self.root)
        try:
            self.output.mkdir(parents=True, exist_ok=True)
            for folder in self.document.include_folders if self.separate else ():
                target = normalized(self.output / folder)
                if target.is_relative_to(self.output):
                    target.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            reason = error.strerror or str(error)
            raise BuildError(
                tr("Could not create the output folder: {reason}", reason=reason)
            ) from error

    def _step(
        self,
        program: str,
        arguments: Iterable[str],
        cwd: Path | None = None,
        extra: Mapping[str, str] | None = None,
    ) -> int:
        command = [self._program(program), *arguments]
        self.builder.on_step(ENGINES.get(program, program))
        self.builder.on_output(f"$ {program} {' '.join(command[1:])}\n")
        started = time.monotonic()
        environment = {"max_print_line": "10000", "error_line": "254", "half_error_line": "238"}
        environment.update(extra or {})
        code = self.builder.run(command, cwd or self.base, environment, self._listen)
        self.steps.append(Step(program, code, time.monotonic() - started))
        return code

    def _listen(self, line: str) -> None:
        """Pass on a line of output and keep what is not in the log.

        It is why the PDF of XeLaTeX could not be finished, which another program writes, and
        which packages MiKTeX could not install.
        """
        match = _BROKEN_PDF.match(line)
        if match and not self.pdf_error:
            self.pdf_error = (match[1] or match[0]).strip()
        if refused_packages(line):
            self.refusals += line
        self.builder.on_output(line)

    def _engine_options(self) -> list[str]:
        options = ["-interaction=nonstopmode", "-file-line-error", "-synctex=1", "-recorder"]
        if self.builder.toolchain.is_miktex and self.request.engine != "lualatex":
            options.append("-max-print-line=10000")
            if self.request.install_packages:
                options.append("-enable-installer")
        if self.request.trusted:
            options.append("-shell-escape")
        return options

    def _engine(self) -> LogReport:
        options = self._engine_options()
        if self.folder:
            options.append(f"-output-directory={self.folder}")
        self.pdf_error = ""
        self._step(self.request.engine, [*options, self.root.name])
        return self._read_log()

    def _latexmk(self) -> LogReport:
        options = [LATEXMK_ENGINES[self.request.engine], "-f", *self._engine_options()]
        if self.folder:
            options.append(f"-outdir={self.folder}")
        if not self.request.trusted:
            options += ["-norc", "-e", "$biber = 'biber --noconf %O %S'"]
            personal = Path.home() / ".latexmkrc"
            if personal.is_file():
                options += ["-r", str(personal)]
        self.pdf_error = ""
        self._step("latexmk", [*options, self.root.name])
        return self._read_log()

    def _read_log(self) -> LogReport:
        try:
            text = decode_log(self._file(".log").read_bytes())
        except OSError:
            return LogReport()
        report = parse_latex_log(text, self.base)
        report.pages = report.pages if _WRITTEN.search(text) else 0
        return report

    def _passes(self) -> LogReport:
        """Repeat the engine until the auxiliary files settle."""
        self._load_state()
        before = self._snapshot()
        report = self._engine()
        for run in range(1, MAX_ENGINE_RUNS + 1):
            if not report.pages:
                break
            tools = [self._bibliography(), *self._indexes()]
            after = self._snapshot()
            settled = after == before and not any(tools)
            if run == MAX_ENGINE_RUNS or (settled and not (report.wants_rerun and run == 1)):
                break
            before = after
            report = self._engine()
        self._save_state()
        return report

    def _snapshot(self) -> dict[str, str]:
        """Return a digest of each auxiliary file that LaTeX may read on its next run."""
        recorded = self._recorded_inputs()
        digests = {}
        for path in self._walk_output():
            suffix = path.suffix.lower()
            known = suffix in INPUT_SUFFIXES
            if not known and (is_generated(path.name) or path not in recorded):
                continue
            try:
                content = path.read_bytes()
            except OSError:
                continue
            if suffix == ".aux":
                content = _significant_aux(content)
            if content:
                digests[path.relative_to(self.output).as_posix()] = _digest(content)
        return digests

    def _walk_output(self) -> Iterable[Path]:
        """Yield the files of the output folder; next to the sources, only those of the job."""
        if not self.separate:
            folders = {self.output}
            if self.document is not None:
                folders |= {normalized(self.output / item) for item in self.document.include_folders}
            for folder in folders:
                if folder.is_dir():
                    yield from (path for path in folder.iterdir() if path.is_file())
            return
        for folder, _, names in os.walk(self.output):
            yield from (Path(folder, name) for name in names)

    def _recorded_inputs(self) -> set[Path]:
        """Return the files of the output folder that the last run read, from its ``.fls``."""
        try:
            text = self._file(".fls").read_text("utf-8", "replace")
        except OSError:
            return set()
        names = {line[6:].strip() for line in text.splitlines() if line.startswith("INPUT ")}
        paths = {normalized(self.base / name) for name in names}
        return {path for path in paths if path.is_relative_to(self.output) and self.separate}

    def _load_state(self) -> None:
        try:
            state = json.loads(self._file(STATE_SUFFIX).read_text("utf-8"))
        except (OSError, ValueError):
            state = {}
        self.state = {key: value for key, value in state.items() if isinstance(value, str)} if (
            isinstance(state, dict)
        ) else {}

    def _save_state(self) -> None:
        """Remember what the tools read; losing this file only costs one extra run of them."""
        if not self.state:
            return
        try:
            self._file(STATE_SUFFIX).write_text(json.dumps(self.state, sort_keys=True), "utf-8")
        except OSError:
            return

    def _changed(self, tool: str, digest: str, result: Path) -> bool:
        """Record the input of ``tool``; return whether it has to run."""
        changed = self.state.get(tool) != digest or not result.is_file()
        self.state[tool] = digest
        return changed

    def _bibliography(self) -> bool:
        """Run Biber or BibTeX when citations or databases changed."""
        control = self._file(".bcf")
        if control.is_file():
            data = control.read_bytes()
            names = _DATASOURCE.findall(data.decode("utf-8", "replace"))
            digest = _digest(data, *self._databases(names, ""))
            if not self._changed("biber", digest, self._file(".bbl")):
                return False
            options = [] if self.request.trusted else ["--noconf"]
            self._step("biber", [*options, self._relative("")])
            return True
        auxiliary = self._auxiliary_files()
        lines = [line for text in auxiliary.values() for line in _BIBTEX_INPUT.findall(text)]
        names = [name for line in lines for name in ",".join(_BIBDATA.findall(line)).split(",")]
        names = [name for name in names if name]
        if not names or not any(line.startswith("\\citation") for line in lines):
            return False
        digest = _digest("\n".join(lines).encode(), *self._databases(names, ".bib"))
        if not self._changed("bibtex", digest, self._file(".bbl")):
            return False
        with self._names_for_bibtex(auxiliary):
            if self.folder and len(auxiliary) > 1:
                self._step("bibtex", [self.name], self.output, self._search_paths())
            else:
                self._step("bibtex", [self._relative("")])
        return True

    @contextlib.contextmanager
    def _names_for_bibtex(self, auxiliary: Iterable[Path]) -> Iterator[None]:
        """Let BibTeX of TeX Live for Windows find files whose names have accents.

        LaTeX writes the names in UTF-8, but that program asks Windows for them in the code page
        of the system. The ``.aux`` files hold them that way only while it runs. Citation keys
        stay as they are, because they are compared with the text of the database.
        """
        originals = {}
        if WINDOWS and not self.builder.toolchain.is_miktex:
            for path in auxiliary:
                content = path.read_bytes()
                translated = _FILE_IN_AUX.sub(_in_code_page, content)
                if translated != content:
                    originals[path] = content
                    path.write_bytes(translated)
        try:
            yield
        finally:
            for path, content in originals.items():
                path.write_bytes(content)

    def _search_paths(self) -> dict[str, str]:
        """Let BibTeX run inside the output folder and still find the files of the project.

        It has to run there when the document uses ``\\include``, because the names of the nested
        auxiliary files are relative to that folder. A trailing separator keeps the defaults.
        """
        return {
            name: os.pathsep.join([str(self.base), os.environ.get(name, "")])
            for name in ("BIBINPUTS", "BSTINPUTS")
        }

    def _auxiliary_files(self) -> dict[Path, str]:
        """Return the text of the main ``.aux`` file and of the ones it includes."""
        texts = {}
        pending = [self._file(".aux")]
        seen: set[Path] = set()
        while pending:
            path = pending.pop(0)
            if path in seen or not path.is_relative_to(self.output):
                continue
            seen.add(path)
            try:
                text = path.read_text("utf-8", "replace")
            except OSError:
                continue
            texts[path] = text
            pending.extend(normalized(self.output / name) for name in _NESTED_AUX.findall(text))
        return texts

    def _databases(self, names: Iterable[str], suffix: str) -> list[bytes]:
        contents = []
        for name in names:
            for folder in (self.base, self.output):
                path = normalized(folder / (name if name.endswith(".bib") else name + suffix))
                if path.is_file():
                    contents.append(_content(path))
                    break
        return contents

    def _indexes(self) -> list[bool]:
        """Run makeindex for each index, glossary and nomenclature that changed."""
        jobs = [(path.stem, "idx", "ind", "ilg", "") for path in sorted(self.output.glob("*.idx"))]
        if self._file(".nlo").is_file():
            jobs.append((self.name, "nlo", "nls", "nlg", "nomencl.ist"))
        auxiliary = "\n".join(self._auxiliary_files().values())
        style = _INDEX_STYLE.search(auxiliary)
        if style and style[1].endswith(".ist") and _is_plain_name(style[1]):
            for log, result, source in _GLOSSARY.findall(auxiliary):
                jobs.append((self.name, source, result, log, self._in_folder(style[1])))
        return [self._index(*job) for job in jobs]

    def _in_folder(self, name: str) -> str:
        return f"{self.folder}/{name}" if self.folder else name

    def _index(self, stem: str, source: str, result: str, log: str, style: str) -> bool:
        path = self.output / f"{stem}.{source}"
        if not path.is_file() or not path.stat().st_size:
            return False
        digest = _digest(path.read_bytes())
        if not self._changed(f"{stem}.{source}", digest, self.output / f"{stem}.{result}"):
            return False
        names = [self._in_folder(f"{stem}.{suffix}") for suffix in (log, result, source)]
        options = ["-s", style] if style else []
        self._step("makeindex", [*options, "-t", names[0], "-o", names[1], names[2]])
        return True

    def _blames_auxiliary_file(self, report: LogReport) -> bool:
        """Tell whether an error comes from a generated file left by an earlier version."""
        return any(
            problem.severity is Severity.ERROR
            and problem.path is not None
            and problem.path.is_relative_to(self.output)
            and problem.path.suffix.lower() in INPUT_SUFFIXES - {".bbl"}
            for problem in report.problems
        )

    def remove_intermediate_files(self) -> None:
        """Delete what the next run would read, after an interrupted or poisoned run.

        A ``.bbl`` next to the sources may be the only copy of a bibliography received from
        someone else, so it stays. So does a file in use: Windows takes a moment to release those
        of a program that was stopped, and the next build deletes what it cannot read.
        """
        paths = [self._file(STATE_SUFFIX), self._file(".fdb_latexmk")]
        for path in self._walk_output():
            suffix = path.suffix.lower()
            generated = suffix in INPUT_SUFFIXES and (self.separate or self._belongs(path))
            if generated and (self.separate or suffix != ".bbl"):
                paths.append(path)
        for path in paths:
            with contextlib.suppress(OSError):
                path.unlink()

    def _belongs(self, path: Path) -> bool:
        """Tell whether a file next to the sources was generated by this document."""
        return path.stem == self.name or path.with_suffix(".tex").is_file()

    def _pdf_stamp(self) -> tuple[int, int] | None:
        try:
            status = self._file(".pdf").stat()
        except OSError:
            return None
        return status.st_mtime_ns, status.st_size

    def _result(self, report: LogReport, before: tuple[int, int] | None) -> BuildResult:
        found = [*self._unfinished_pdf(), *report.problems]
        problems = [self._located(problem) for problem in found]
        problems += self._news(self._tool_problems(), problems)
        if self.package_error:
            text = tr("The missing packages could not be installed: {reason}", reason=self.package_error)
            problems.append(Problem(Severity.WARNING, text, self.root, 0, "tlmgr"))
        stamp = self._pdf_stamp()
        failed = any(problem.severity is Severity.ERROR for problem in problems)
        fresh = stamp is not None and stamp != before
        if self.request.use_latexmk:
            fresh = stamp is not None and not (failed and stamp == before)
        fresh = fresh and not self.pdf_error
        if not fresh:
            status = Status.FAILED
            if not failed:
                problems.insert(0, self._unexplained_failure())
        else:
            status = Status.PARTIAL if failed else Status.SUCCESS
        log = self._file(".log")
        return BuildResult(
            status,
            self._file(".pdf") if fresh else None,
            log if log.is_file() else None,
            report.pages,
            problems=problems,
            steps=self.steps,
        )

    def _located(self, problem: Problem) -> Problem:
        """Point a file that is missing or cannot be converted at the line that asks for it.

        LaTeX reports it without a line, or inside the package that needs the file.
        """
        match = _FAILED_FILE.search(problem.message)
        inside = problem.path is not None and problem.path.is_relative_to(self.base)
        if match is None or (inside and problem.line):
            return problem
        name = PurePosixPath(match[1] or match[2])
        pattern = re.compile(rf"[{{,]\s*(?:{re.escape(str(name))}|{re.escape(name.stem)})\s*[,}}]")
        for path in self.document.files if self.document else ():
            masked = mask(self.sources.text(path) or "")
            if found := pattern.search(masked):
                line = masked.count("\n", 0, found.end()) + 1
                return replace(problem, path=path, line=line)
        return problem

    @staticmethod
    def _news(found: list[Problem], known: list[Problem]) -> list[Problem]:
        """Leave out the missing entries LaTeX already reported, with their exact line."""
        cited = {match[1] for item in known if (match := _UNDEFINED_CITATION.search(item.message))}
        return [
            item
            for item in found
            if not ((match := _NO_ENTRY.search(item.message)) and match[1] in cited)
        ]

    def _unfinished_pdf(self) -> list[Problem]:
        if not self.pdf_error:
            return []
        message = tr("The PDF could not be finished: {reason}", reason=self.pdf_error)
        advice = advice_for(self.pdf_error)
        return [Problem(Severity.ERROR, message, self.root, 0, "XeLaTeX", advice=advice)]

    def _unexplained_failure(self) -> Problem:
        last = self.steps[-1] if self.steps else Step(self.request.engine, 0, 0)
        message = tr(
            "{program} stopped without producing a PDF (code {code}). See the output for details.",
            program=ENGINES.get(last.program, last.program),
            code=last.exit_code,
        )
        advice = ""
        if last.program == "latexmk" and self.builder.toolchain.is_miktex:
            advice = tr(
                "latexmk needs Perl, which MiKTeX does not include. Install Strawberry Perl, or "
                "turn latexmk off in the settings."
            )
        return Problem(Severity.ERROR, message, self.root, 0, last.program, advice=advice)

    def _tool_problems(self) -> list[Problem]:
        """Read the logs of the bibliography and index programs that this document uses."""
        problems: list[Problem] = []
        report = self._file(".blg")
        if report.is_file():
            text = decode_log(_content(report))
            databases = self.document.bibliographies if self.document else []
            if self._file(".bcf").is_file():
                problems += parse_biber_log(text, self.base, databases)
            else:
                problems += parse_bibtex_log(text, self.base)
        for path in sorted(self.output.glob("*.ilg")):
            problems += parse_index_log(decode_log(_content(path)))
        return problems


def _content(path: Path) -> bytes:
    """Return the bytes of a file that the build can do without; none when it is in use."""
    try:
        return path.read_bytes()
    except OSError:
        return b""


def _digest(*parts: bytes) -> str:
    digest = hashlib.sha256()
    for part in parts:
        digest.update(len(part).to_bytes(8, "big"))
        digest.update(part)
    return digest.hexdigest()


def _significant_aux(content: bytes) -> bytes:
    """Remove the lines every ``.aux`` file has, so a document without references runs once."""
    lines = content.decode("utf-8", "replace").splitlines()
    return "\n".join(line for line in lines if not _INSIGNIFICANT_AUX.match(line.strip())).encode()


def _in_code_page(match: re.Match[bytes]) -> bytes:
    try:
        return match[0].decode("utf-8").encode(locale.getencoding())
    except UnicodeError:
        return match[0]


def _is_plain_name(name: str) -> bool:
    return bool(re.fullmatch(r"[\w][\w .-]*", name)) and ".." not in name
