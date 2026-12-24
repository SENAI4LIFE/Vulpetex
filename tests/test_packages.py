"""Tests for finding out what is missing and for the conversation with ``tlmgr``."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from vulpetex import packages
from vulpetex.packages import (
    MIKTEX_MANAGER,
    MikTex,
    TexLive,
    manager_for,
    missing_files,
    missing_packages,
)
from vulpetex.process import WINDOWS

FOUND = """tlmgr: package repository https://mirror.ctan.org/systems/texlive/tlnet (verified)
abntex2:
\ttexmf-dist/bibtex/bst/abntex2/abntex2-alf.bst
latex-tools-dev:
\ttexmf-dist/tex/latex-dev/tools/array.sty
tools:
\ttexmf-dist/tex/latex/tools/array.sty
"""


class FakeManager:
    """Answers the commands: ``answers`` pairs a word of the command with a code and an output."""

    def __init__(self, *answers: tuple[str, int, str]) -> None:
        self.answers = list(answers)
        self.commands: list[list[str]] = []

    def __call__(self, command: Sequence[str | Path], _folder: Path) -> tuple[int, str]:
        self.commands.append([Path(command[0]).name, *map(str, command[1:])])
        for number, (word, code, output) in enumerate(self.answers):
            if word in self.commands[-1]:
                del self.answers[number]
                return code, output
        return 0, ""


def installs(*names: str) -> tuple[str, int, str]:
    lines = [f"[{n}/{len(names)}, ??:??/??:??] install: {name} [9k]" for n, name in enumerate(names, 1)]
    return "install", 0, "\n".join(lines)


@pytest.mark.parametrize(
    ("log", "names"),
    [
        ("! LaTeX Error: File `booktabs.sty' not found.", {"booktabs.sty"}),
        ("./a.tex:1: LaTeX Error: File `abntex2.cls' not found.", {"abntex2.cls"}),
        ("./a.tex:2: I can't find file `pgflibraryx.code.tex'.", {"pgflibraryx.code.tex"}),
        ("I couldn't open style file abntex2-alf.bst\n---line 2 of file a.aux", {"abntex2-alf.bst"}),
        (
            "Package babel Error: Unknown option `brazil'. Either you misspelled it\n"
            "(babel)                or the language definition file brazil.ldf\n",
            {"brazil.ldf"},
        ),
        ("babel.sty:4485: Package babel Error: Unknown option 'english'.", {"english.ldf"}),
        ("Package biblatex Error: Style 'abnt' not found.", {"abnt.bbx", "abnt.cbx"}),
        ("Font \\x=ptmr8t at 10.0pt not loadable: Metric (TFM) file not found.", {"ptmr8t.tfm"}),
        ("LaTeX Font Info:    No file T1phv.fd. on input line 3.", {"t1phv.fd"}),
        (
            "I did not find the tikz library 'x'. I looked for files named tikzlibraryx.code.tex "
            "and pgflibraryx.code.tex, but",
            {"tikzlibraryx.code.tex"},
        ),
        (
            "!pdfTeX error: pdflatex (file ecrm1000): Font ecrm1000 at 600 not found",
            {"ecrm1000.pfb", "sfrm1000.pfb"},
        ),
        ("LaTeX Warning: File `photo.png' not found on input line 9.", set()),
        ("! LaTeX Error: File `chapters/one.tex' not found.", set()),
        ("! LaTeX Error: File `../../x.sty' not found.", set()),
        ("! LaTeX Error: File `a;b|c.sty' not found.", set()),
        ("Package biblatex Info: ... file 'abnt.dbx' not found.", set()),
    ],
)
def test_the_log_tells_which_files_are_missing(log: str, names: set[str]) -> None:
    assert missing_files(f"This is pdfTeX\n{log}\n") == names


def test_the_log_tells_which_packages_are_missing() -> None:
    log = (
        "Package babel Warning: No hyphenation patterns were preloaded for\n"
        "(babel)                the language 'Portuguese' into the format.\n"
    )
    assert missing_packages(log) == {"hyphen-portuguese"}
    log = "LaTeX Warning: File `build/plot-eps-converted-to.pdf' not found on input line 3."
    assert missing_packages(log) == {"epstopdf"}
    assert missing_packages("Font ecrm1000 at 600 not found") == {"metafont", "mfware"}
    assert missing_packages("Overfull \\hbox (3.0pt too wide)") == set()


def test_the_usual_package_of_each_file_is_installed_once() -> None:
    texlive = TexLive(Path("/tex"))
    run = FakeManager(("search", 0, FOUND), installs("abntex2", "tools"))
    files = {"abntex2-alf.bst", "array.sty", "unknown.sty"}
    assert texlive.provide(files, set(), run)
    search, install = run.commands
    assert search[:4] == ["tlmgr", "search", "--global", "--file"]
    assert search[4] == r"/(abntex2\-alf\.bst|array\.sty|unknown\.sty)$"
    assert install == ["tlmgr", "install", "abntex2", "tools"]
    assert not texlive.provide(files, {"tools"}, run)
    assert len(run.commands) == 2


def test_a_search_without_network_is_repeated_in_the_next_build() -> None:
    texlive = TexLive(Path("/tex"))
    run = FakeManager(("search", 1, "tlmgr: open tlpdb failed"), ("search", 0, FOUND), installs("tools"))
    assert not texlive.provide({"array.sty"}, set(), run)
    assert texlive.provide({"array.sty"}, set(), run)


def test_names_that_are_not_packages_never_reach_the_manager() -> None:
    run = FakeManager()
    assert not TexLive(Path("/tex")).provide({"a.sty|b", "x.exe"}, {"--all", "a b"}, run)
    assert run.commands == []


def test_an_old_release_uses_its_archive() -> None:
    texlive = TexLive(Path("/tex"))
    old = "tlmgr: Local TeX Live (2025) is older than remote repository (2026).\n"
    run = FakeManager(("install", 1, old), installs("booktabs"), installs("caption"))
    assert texlive.install({"booktabs"}, run)
    assert texlive.install({"caption"}, run)
    archive = packages.ARCHIVE.format(year=2025)
    assert run.commands == [
        ["tlmgr", "install", "booktabs"],
        ["tlmgr", "--repository", archive, "install", "booktabs"],
        ["tlmgr", "--repository", archive, "install", "caption"],
    ]


def test_an_old_manager_is_updated_first() -> None:
    run = FakeManager(
        ("install", 1, "tlmgr itself needs to be updated.\nPlease do this via either\n"),
        installs("booktabs"),
    )
    assert TexLive(Path("/tex")).install({"booktabs"}, run)
    assert run.commands[1] == ["tlmgr", "update", "--self"]


def test_only_files_that_latex_does_not_find_are_absent() -> None:
    run = FakeManager(("booktabs.sty", 0, "/tex/texmf-dist/tex/latex/booktabs/booktabs.sty\n./own.sty\n"))
    names = {"booktabs.sty", "own.sty", "caption.sty"}
    assert TexLive(Path("/tex")).absent(names, Path("/work"), run) == {"caption.sty"}


def test_miktex_installs_from_another_server_what_its_compiler_could_not() -> None:
    miktex = MikTex(Path("/tex"))
    refusal = "Unfortunately, the package lipsum could not be installed.\n"
    assert miktex.wanted(f"{refusal}Please check the log file:\n") == {"lipsum"}
    run = FakeManager(("lipsum", 1, "no answer"), ("lipsum", 0, ""))
    assert miktex.provide({"lipsum.sty"}, {"lipsum", "--repository=x"}, run)
    assert run.commands == [[MIKTEX_MANAGER, "packages", "install", "lipsum"]] * 2
    assert not miktex.provide({"lipsum.sty"}, {"lipsum"}, run)
    assert not miktex.provide(set(), {"caption"}, run)
    assert len(run.commands) == 2


def test_miktex_gets_a_new_list_when_no_package_has_the_file() -> None:
    miktex = MikTex(Path("/tex"))
    run = FakeManager()
    assert miktex.provide({"new.sty"}, set(), run)
    assert run.commands == [[MIKTEX_MANAGER, "packages", "update-package-database"]]
    offline = FakeManager(*[("packages", 1, "no network")] * 9)
    assert not miktex.provide({"other.sty"}, set(), offline)
    assert len(offline.commands) == packages.MIKTEX_ATTEMPTS


def test_the_programs_of_miktex_are_recognized(tmp_path: Path) -> None:
    (tmp_path / MIKTEX_MANAGER).touch()
    assert isinstance(manager_for(tmp_path / "pdflatex"), MikTex)


@pytest.mark.skipif(WINDOWS, reason="only MiKTeX is managed on Windows")
def test_only_a_distribution_of_the_user_is_managed(tmp_path: Path) -> None:
    programs = tmp_path / "bin" / "x86_64-linux"
    programs.mkdir(parents=True)
    (programs / "pdftex").touch()
    (programs / "pdflatex").symlink_to("pdftex")
    assert manager_for(programs / "pdflatex") is None
    (tmp_path / "tlpkg").mkdir()
    (tmp_path / "tlpkg" / "texlive.tlpdb").touch()
    (programs / "tlmgr").touch()
    link = tmp_path / "pdflatex"
    link.symlink_to(programs / "pdflatex")
    assert manager_for(link).programs == programs
    assert manager_for(Path("/usr/bin/env")) is None
