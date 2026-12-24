"""Installing the LaTeX packages that a document uses and the computer does not have.

MiKTeX does this while it compiles, when it is asked to, and needs help only when that fails. TeX
Live has the program ``tlmgr``, which needs no administrator when the distribution belongs to the
user, as TinyTeX does. A TeX Live that came with the system is left to the package manager of that
system.

The names come from a document that may be hostile. Only plain names of support files and packages
are accepted, and only packages of the repository of the distribution are installed.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from .process import WINDOWS

Run = Callable[[Sequence[str | Path], Path], tuple[int, str]]

MIKTEX_MANAGER = "miktex.exe" if WINDOWS else "miktex"
MIKTEX_ATTEMPTS = 3
ARCHIVE = "https://ftp.math.utah.edu/pub/tex/historic/systems/texlive/{year}/tlnet-final"
PROGRAMS = ("bibtex", "biber", "latexmk", "makeindex")
SUPPORT_SUFFIXES = (
    ".sty", ".cls", ".clo", ".def", ".cfg", ".ldf", ".fd", ".dict", ".code.tex", ".lua",
    ".bst", ".bbx", ".cbx", ".lbx", ".tfm", ".pfb", ".enc", ".map", ".otf", ".ttf",
)  # fmt: skip

_PLAIN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]*")
_MISSING: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (re.compile(r"File [`']([^'\n]+)' not found"), ("{}",)),
    (re.compile(r"I can't find file [`']([^'\n]+)'"), ("{}",)),
    (re.compile(r"I couldn't open style file (\S+)"), ("{}",)),
    (re.compile(r"looked for files named (\S+\.code\.tex)"), ("{}",)),
    (re.compile(r"babel Error: Unknown option [`']([^'\n]+)'"), ("{}.ldf",)),
    (re.compile(r"biblatex Error: Style '([^'\n]+)' not found"), ("{}.bbx", "{}.cbx")),
    (re.compile(r"=(\S+) at \S+ not loadable: Metric"), ("{}.tfm",)),
    (re.compile(r"Unable to find TFM file \"([^\"\n]+)\""), ("{}.tfm",)),
    (re.compile(r"\(file ([^)\n]+)\): cannot open"), ("{}",)),
    (re.compile(r"Font (\S+) at \d+ not found"), ("{}.pfb",)),
    (re.compile(r"Font (?:ec|tc)([a-z]+\d+) at \d+ not found"), ("sf{}.pfb",)),
    (re.compile(r"module '([^'\n]+)' not found"), ("{}.lua",)),
)
_FONT_DEFINITION = re.compile(r"No file (\S+\.fd)\.")
_MISSING_PROGRAMS: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (re.compile(r"-eps-converted-to\.pdf' not found"), ("epstopdf",)),
    (re.compile(r"Font \S+ at \d+ not found"), ("metafont", "mfware")),
)
_UNKNOWN_HYPHENATION = re.compile(
    r"No hyphenation patterns were preloaded for\s+(?:\(babel\)\s+)?the language [`']([A-Za-z]+)"
)
_REFUSED = re.compile(r"the package (\S+) could not be installed")
_INSTALLED = re.compile(r"^\[\d+/\d+, .*\] install: ([\w.-]+)", re.MULTILINE)
_OLD_RELEASE = re.compile(r"Local TeX Live \((\d{4})\) is older than remote repository")
_OLD_MANAGER = "tlmgr itself needs to be updated"


def missing_files(log: str) -> set[str]:
    """Return the support files that a log of LaTeX or BibTeX reports as missing."""
    names = {
        form.format(name)
        for pattern, forms in _MISSING
        for name in pattern.findall(log)
        for form in forms
    }
    names |= {name.lower() for name in _FONT_DEFINITION.findall(log)}
    return {name for name in names if is_support_file(name)}


def missing_packages(log: str) -> set[str]:
    """Return the packages that a log asks for without naming a file."""
    packages = {f"hyphen-{name.lower()}" for name in _UNKNOWN_HYPHENATION.findall(log)}
    for pattern, names in _MISSING_PROGRAMS:
        if pattern.search(log):
            packages.update(names)
    return packages


def refused_packages(output: str) -> set[str]:
    """Return the packages that a compiler of MiKTeX says it could not install."""
    return set(_REFUSED.findall(output))


def is_support_file(name: str) -> bool:
    return bool(_PLAIN_NAME.fullmatch(name)) and name.lower().endswith(SUPPORT_SUFFIXES)


class MikTex:
    """The package manager of MiKTeX, for what its compilers could not install.

    They take each package from a server chosen at that moment, give up after the first failure,
    and know only a list of packages that may be old. Another server is chosen here each time.
    Every name is tried once while the program runs, because the compilers go on trying.
    """

    def __init__(self, programs: Path) -> None:
        self.programs = programs
        self._tried: set[str] = set()

    def program(self, _name: str, _run: Run) -> Path | None:
        """Return nothing: what the basic MiKTeX lacks also needs Perl."""
        return None

    def absent(self, _names: Iterable[str], _folder: Path, _run: Run) -> set[str]:
        """Return nothing: the compiler installs the packages it finds missing one after another."""
        return set()

    def wanted(self, output: str) -> set[str]:
        """Return the packages to install, from the output of a compilation."""
        return refused_packages(output)

    def provide(self, files: Iterable[str], packages: Iterable[str], run: Run) -> bool:
        """Install ``packages`` or, when none is known to have ``files``, get a new list of them.

        Return whether compiling again may give another result.
        """
        missing = {name for name in files if is_support_file(name)} - self._tried
        if not missing:
            return False
        chosen = {name for name in packages if _PLAIN_NAME.fullmatch(name)} - self._tried
        self._tried |= missing | chosen
        action = ["install", *sorted(chosen)] if chosen else ["update-package-database"]
        command = [self.programs / MIKTEX_MANAGER, "packages", *action]
        return any(not run(command, self.programs)[0] for _ in range(MIKTEX_ATTEMPTS))


class TexLive:
    """The package manager of a TeX Live that belongs to the user.

    It lives as long as the program runs and remembers what it could not find, because each search
    takes a few seconds. ``run`` receives a command and its folder, and returns the exit code and
    the output.
    """

    def __init__(self, programs: Path) -> None:
        self.programs = programs
        self._tried: set[str] = set()
        self._options: list[str] = []

    def program(self, name: str, run: Run) -> Path | None:
        """Return a program, installing the package of the same name when it is missing."""
        path = self.programs / name
        if not path.is_file() and name in PROGRAMS:
            self.install({name}, run)
        return path if path.is_file() else None

    def absent(self, names: Iterable[str], folder: Path, run: Run) -> set[str]:
        """Return which support files LaTeX would not find from ``folder``."""
        wanted = sorted(name for name in names if is_support_file(name))
        if not wanted:
            return set()
        _, output = run([self.programs / "kpsewhich", *wanted], folder)
        found = {line.strip().rpartition("/")[2] for line in output.splitlines()}
        return set(wanted) - found

    def wanted(self, output: str) -> set[str]:
        """Return the packages to install, from the output of a compilation."""
        return missing_packages(output)

    def provide(self, files: Iterable[str], packages: Iterable[str], run: Run) -> bool:
        """Install the packages that have ``files``, and ``packages``; return whether any came."""
        wanted = {name for name in files if is_support_file(name)} - self._tried
        chosen = {name for name in packages if _PLAIN_NAME.fullmatch(name)} - self._tried
        if not wanted and not chosen:
            return False
        if wanted:
            pattern = "/(" + "|".join(re.escape(name) for name in sorted(wanted)) + ")$"
            code, output = self._manage(["search", "--global", "--file", pattern], run)
            if code:
                return False
            chosen |= _choose(wanted, output)
        self._tried |= wanted
        return self.install(chosen, run)

    def install(self, packages: set[str], run: Run) -> bool:
        """Install ``packages``; return whether at least one of them was new."""
        packages = packages - self._tried
        if not packages:
            return False
        code, output = self._manage(["install", *sorted(packages)], run)
        installed = bool(_INSTALLED.search(output))
        if installed or not code:
            self._tried |= packages
        return installed

    def _manage(self, arguments: list[str], run: Run) -> tuple[int, str]:
        """Run ``tlmgr``, and once more after solving what prevents it from working.

        A release of TeX Live is frozen when the next one appears. Its packages then come from an
        archive, because the usual repository only serves the new release.
        """
        manager = self.programs / "tlmgr"
        code, output = run([manager, *self._options, *arguments], self.programs)
        if old := _OLD_RELEASE.search(output):
            self._options = ["--repository", ARCHIVE.format(year=old[1])]
        elif _OLD_MANAGER in output:
            run([manager, *self._options, "update", "--self"], self.programs)
        else:
            return code, output
        return run([manager, *self._options, *arguments], self.programs)


def _choose(files: set[str], output: str) -> set[str]:
    """Return one package for each file, from the answer to a search.

    The answer has a line ``package:`` followed by its files, one per line after a tab. Several
    packages may have a file with the same name; the one named after it is the usual one, and
    the previews of the next LaTeX, whose names end in ``-dev``, come last.
    """
    candidates: dict[str, list[str]] = {}
    package = ""
    for line in output.splitlines():
        if line.startswith("\t"):
            candidates.setdefault(line.strip().rpartition("/")[2], []).append(package)
        elif line.endswith(":") and _PLAIN_NAME.fullmatch(line[:-1]):
            package = line[:-1]
    return {
        min(
            candidates[name],
            key=lambda item: (item != name.partition(".")[0], item.endswith("-dev"), len(item)),
        )
        for name in files
        if name in candidates
    }


def manager_for(engine: Path) -> MikTex | TexLive | None:
    """Return the package manager of the distribution of ``engine``, if the user may use it."""
    programs = engine.resolve().parent
    if (programs / MIKTEX_MANAGER).is_file():
        return MikTex(programs)
    data = programs.parent.parent / "tlpkg"
    is_complete = (data / "texlive.tlpdb").is_file() and (programs / "tlmgr").is_file()
    return TexLive(programs) if is_complete and not WINDOWS and os.access(data, os.W_OK) else None
