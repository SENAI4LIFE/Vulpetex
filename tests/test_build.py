"""Tests for the order and the number of program runs, with programs that only pretend to work."""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import pytest

from vulpetex.build import (
    MAX_ENGINE_RUNS,
    Builder,
    BuildRequest,
    Status,
    is_generated,
    output_directory,
)
from vulpetex.errors import BuildError
from vulpetex.packages import MIKTEX_ATTEMPTS, MIKTEX_MANAGER, MikTex, TexLive
from vulpetex.toolchain import Toolchain

ALL = ("pdflatex", "xelatex", "lualatex", "latexmk", "bibtex", "biber", "makeindex")
UPDATE = "update-package-database"
Behaviour = Callable[[Path, int], str]


class FakeTex:
    """Stands in for the programs: ``behaviours`` writes the files each one would write.

    A behaviour receives the output folder and how many times the program ran, and returns the
    text of the log.
    """

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.output = folder / "build"
        self.commands: list[list[str]] = []
        self.behaviours: dict[str, Behaviour] = {}
        self.printed = "done\n"
        self.code = 0
        self.killed = threading.Event()

    def __call__(self, command: Sequence, _cwd: Path, _extra: Mapping[str, str]) -> FakeTex:
        self.commands.append([Path(command[0]).name, *map(str, command[1:])])
        return self

    @property
    def programs(self) -> list[str]:
        return [command[0] for command in self.commands]

    def wait(self, on_output: Callable[[str], None]) -> int:
        name = self.programs[-1]
        runs = self.programs.count(name)
        log = self.behaviours.get(name, lambda _folder, _run: "")(self.output, runs)
        if name in ("pdflatex", "xelatex", "latexmk"):
            (self.output / "main.log").write_text(log, "utf-8")
        is_shown = name in ("kpsewhich", "tlmgr", MIKTEX_MANAGER)
        for line in (log if is_shown else self.printed).splitlines(keepends=True):
            on_output(line)
        return self.code if name in ("tlmgr", MIKTEX_MANAGER) else 0

    def kill(self) -> None:
        self.killed.set()


def typeset(aux: str = "\\relax \n", extra: str = "") -> Behaviour:
    """Return an engine that writes a PDF and always the same auxiliary file."""

    def run(folder: Path, number: int) -> str:
        (folder / "main.aux").write_text(aux, "utf-8")
        (folder / "main.pdf").write_bytes(b"%PDF" + b"x" * number)
        return f"{extra}\nOutput written on build/main.pdf (3 pages, 99 bytes).\n"

    return run


@pytest.fixture
def tex(tmp_path: Path) -> FakeTex:
    (tmp_path / "main.tex").write_text("\\documentclass{article}\\begin{document}\\end{document}")
    fake = FakeTex(tmp_path)
    fake.behaviours["pdflatex"] = typeset()
    return fake


def compile_with(
    tex: FakeTex,
    programs: Sequence[str] = ALL,
    distribution: str = "TeX",
    packages: MikTex | TexLive | None = None,
    **options: object,
) -> object:
    tools = Toolchain(distribution, {name: Path("/tex") / name for name in programs}, packages)
    request = BuildRequest(tex.folder / "main.tex", **options)
    return Builder(tools, start=tex).build(request)


def test_a_simple_document_takes_one_run(tex: FakeTex) -> None:
    result = compile_with(tex)
    assert result.status is Status.SUCCESS
    assert result.pages == 3
    assert result.pdf == tex.output / "main.pdf"
    assert tex.programs == ["pdflatex"]


def test_references_take_a_second_run_only_the_first_time(tex: FakeTex) -> None:
    tex.behaviours["pdflatex"] = typeset("\\newlabel{a}{{1}{1}}\n")
    compile_with(tex)
    assert tex.programs == ["pdflatex"] * 2
    tex.commands.clear()
    compile_with(tex)
    assert tex.programs == ["pdflatex"]


def test_a_document_that_never_settles_stops(tex: FakeTex) -> None:
    def restless(folder: Path, number: int) -> str:
        return typeset(f"\\newlabel{{a}}{{{{{number}}}{{1}}}}\n")(folder, number)

    tex.behaviours["pdflatex"] = restless
    assert compile_with(tex).status is Status.SUCCESS
    assert tex.programs == ["pdflatex"] * MAX_ENGINE_RUNS


def test_bibtex_runs_only_when_its_input_changes(tex: FakeTex) -> None:
    aux = "\\citation{a}\n\\bibstyle{plain}\n\\bibdata{refs}\n"
    tex.behaviours["pdflatex"] = typeset(aux)
    tex.behaviours["bibtex"] = lambda folder, run: str(
        (folder / "main.bbl").write_text(f"entries {run}")
    )
    (tex.folder / "refs.bib").write_text("@misc{a}")
    compile_with(tex)
    assert tex.programs[:3] == ["pdflatex", "bibtex", "pdflatex"]
    assert tex.programs.count("bibtex") == 1
    tex.commands.clear()
    compile_with(tex)
    assert tex.programs == ["pdflatex"]
    (tex.folder / "refs.bib").write_text("@misc{a, title={New}}")
    tex.commands.clear()
    compile_with(tex)
    assert tex.programs.count("bibtex") == 1


def test_bibtex_for_windows_gets_file_names_in_the_code_page(
    tex: FakeTex, monkeypatch: pytest.MonkeyPatch
) -> None:
    aux = "\\@input{capítulo.aux}\n\\citation{müller}\n\\bibdata{referências}\n"
    seen = []

    def bibtex(folder: Path, _run: int) -> str:
        seen.append((folder / "main.aux").read_bytes())
        return str((folder / "main.bbl").write_text("entries"))

    tex.behaviours |= {"pdflatex": typeset(aux), "bibtex": bibtex}
    monkeypatch.setattr("vulpetex.build.WINDOWS", True)
    monkeypatch.setattr("locale.getencoding", lambda: "cp1252")
    compile_with(tex)
    names = [line.encode("cp1252") for line in ("\\@input{capítulo.aux}", "\\bibdata{referências}")]
    assert seen[0].splitlines() == [names[0], "\\citation{müller}".encode(), names[1]]
    assert (tex.output / "main.aux").read_text("utf-8") == aux
    monkeypatch.setattr("locale.getencoding", lambda: "ascii")
    (tex.output / "main.bbl").unlink()
    compile_with(tex)
    assert seen[1].decode("utf-8").splitlines() == aux.splitlines()


def test_biber_runs_when_the_document_uses_biblatex(tex: FakeTex) -> None:
    def engine(folder: Path, number: int) -> str:
        source = '<bcf:datasource type="file">refs.bib</bcf:datasource>'
        (folder / "main.bcf").write_text(source)
        return typeset()(folder, number)

    tex.behaviours["pdflatex"] = engine
    tex.behaviours["biber"] = lambda folder, _run: str((folder / "main.bbl").write_text("x"))
    compile_with(tex)
    assert tex.programs == ["pdflatex", "biber", "pdflatex"]
    assert tex.commands[1] == ["biber", "--noconf", "build/main"]
    (tex.output / "main.bbl").unlink()
    compile_with(tex, trusted=True)
    assert tex.commands[-2] == ["biber", "build/main"]


def test_an_index_is_sorted_between_the_runs(tex: FakeTex) -> None:
    def engine(folder: Path, number: int) -> str:
        (folder / "main.idx").write_text("\\indexentry{fox}{1}")
        return typeset()(folder, number)

    tex.behaviours["pdflatex"] = engine
    tex.behaviours["makeindex"] = lambda folder, _run: str((folder / "main.ind").write_text("x"))
    compile_with(tex)
    assert tex.programs == ["pdflatex", "makeindex", "pdflatex"]
    assert tex.commands[1][-1] == "build/main.idx"


def test_the_index_style_of_a_hostile_document_is_not_used(tex: FakeTex) -> None:
    aux = "\\@istfilename{../../evil.ist}\n\\@newglossary{main}{glg}{gls}{glo}\n"
    tex.behaviours["pdflatex"] = typeset(aux)
    compile_with(tex)
    assert "makeindex" not in tex.programs


def test_errors_with_a_pdf_give_a_partial_result(tex: FakeTex) -> None:
    error = "./main.tex:1: Undefined control sequence.\nl.1 \\foo\n         \n"
    tex.behaviours["pdflatex"] = typeset(extra=error)
    result = compile_with(tex)
    assert result.status is Status.PARTIAL
    assert [(item.path, item.line) for item in result.problems] == [(tex.folder / "main.tex", 1)]
    assert result.problems[0].advice


def test_a_silent_failure_is_explained(tex: FakeTex) -> None:
    tex.behaviours["pdflatex"] = lambda _folder, _run: "nothing"
    result = compile_with(tex)
    assert result.status is Status.FAILED
    assert result.pdf is None
    assert "without producing a PDF" in result.problems[0].message
    result = compile_with(tex, distribution="MiKTeX 26.5", use_latexmk=True)
    assert "Perl" in result.problems[0].advice


@pytest.mark.parametrize(
    ("engine", "is_known"), [("pdflatex", True), ("xelatex", True), ("lualatex", False)]
)
def test_miktex_gets_only_the_options_that_its_compilers_know(
    tex: FakeTex, engine: str, is_known: bool
) -> None:
    compile_with(tex, distribution="MiKTeX 26.5", engine=engine, trusted=True)
    assert ("-max-print-line=10000" in tex.commands[0]) is is_known


def test_miktex_installs_packages_by_itself(tex: FakeTex) -> None:
    compile_with(tex, distribution="MiKTeX 26.4", install_packages=True)
    compile_with(tex, distribution="MiKTeX 26.4")
    compile_with(tex, install_packages=True)
    assert ["-enable-installer" in command for command in tex.commands] == [True, False, False]


@pytest.mark.parametrize("latexmk", [False, True])
def test_a_pdf_that_xelatex_could_not_finish_is_an_error(tex: FakeTex, latexmk: bool) -> None:
    source = "\\documentclass{article}\n\\begin{document}\n\\includegraphics{figure.eps}\n"
    (tex.folder / "main.tex").write_text(source)
    tex.behaviours["xelatex"] = tex.behaviours["latexmk"] = typeset()
    tex.printed = 'xdvipdfmx:fatal: Image inclusion failed for "figure.eps" (page=1).\n'
    result = compile_with(tex, engine="xelatex", use_latexmk=latexmk)
    assert (result.status, result.pdf) == (Status.FAILED, None)
    assert [problem.line for problem in result.problems] == [3]
    assert "figure.eps" in result.problems[0].message
    assert "Ghostscript" in result.problems[0].advice
    tex.printed = "done\n"
    assert compile_with(tex, engine="xelatex", use_latexmk=latexmk).status is Status.SUCCESS


def test_an_old_pdf_is_not_presented_as_the_result(tex: FakeTex) -> None:
    compile_with(tex)
    tex.behaviours["pdflatex"] = lambda _folder, _run: "! Emergency stop.\n"
    result = compile_with(tex)
    assert result.status is Status.FAILED
    assert result.pdf is None


def test_a_broken_auxiliary_file_is_deleted_and_the_build_repeated(tex: FakeTex) -> None:
    def engine(folder: Path, number: int) -> str:
        if number == 1:
            return "./build/main.aux:3: Undefined control sequence.\nl.3 \\old\n"
        return typeset()(folder, number)

    tex.output.mkdir()
    (tex.output / "main.toc").write_text("\\old")
    tex.behaviours["pdflatex"] = engine
    assert compile_with(tex).status is Status.SUCCESS
    assert not (tex.output / "main.toc").exists()


def test_a_cancelled_build_leaves_nothing_half_written(tex: FakeTex) -> None:
    tools = Toolchain("TeX", {"pdflatex": Path("/tex/pdflatex")})
    builder = Builder(tools, start=tex)

    def interrupted(folder: Path, _run: int) -> str:
        (folder / "main.aux").write_text("half")
        builder.cancel()
        return ""

    tex.behaviours["pdflatex"] = interrupted
    result = builder.build(BuildRequest(tex.folder / "main.tex"))
    assert result.status is Status.CANCELLED
    assert tex.killed.is_set()
    assert not (tex.output / "main.aux").exists()


def test_external_programs_need_the_trust_of_the_user(tex: FakeTex) -> None:
    compile_with(tex)
    assert "-shell-escape" not in tex.commands[-1]
    compile_with(tex, trusted=True)
    assert "-shell-escape" in tex.commands[-1]
    tex.behaviours["latexmk"] = typeset()
    compile_with(tex, use_latexmk=True)
    assert "-norc" in tex.commands[-1]
    assert "$biber = 'biber --noconf %O %S'" in tex.commands[-1]
    compile_with(tex, use_latexmk=True, trusted=True)
    assert not {"-norc", "-e"} & set(tex.commands[-1])


def test_lualatex_needs_the_trust_of_the_user(tex: FakeTex) -> None:
    for latexmk in (False, True):
        with pytest.raises(BuildError, match="trust"):
            compile_with(tex, engine="lualatex", use_latexmk=latexmk)
    assert not tex.commands
    compile_with(tex, engine="lualatex", trusted=True)
    assert tex.programs == ["lualatex"]


def test_folders_for_included_files_are_created(tex: FakeTex) -> None:
    (tex.folder / "main.tex").write_text("\\documentclass{book}\\include{ch/one}")
    (tex.folder / "ch").mkdir()
    (tex.folder / "ch" / "one.tex").write_text("x")
    compile_with(tex)
    assert (tex.output / "ch").is_dir()


@pytest.mark.parametrize("folder", ["..", "../out", "/tmp/out", "C:/out", "a/../../b", "//x/y"])
def test_the_output_stays_inside_the_project(tmp_path: Path, folder: str) -> None:
    with pytest.raises(BuildError):
        output_directory(tmp_path / "main.tex", folder)


@pytest.mark.parametrize("name", ["-shell-escape.tex", "a~b.tex", "a%b.tex", "a  b.tex"])
def test_names_that_tex_misreads_are_refused(tex: FakeTex, name: str) -> None:
    (tex.folder / name).write_text("x")
    tools = Toolchain("TeX", {"pdflatex": Path("/tex/pdflatex")})
    with pytest.raises(BuildError, match="Rename it"):
        Builder(tools, start=tex).build(BuildRequest(tex.folder / name))
    assert tex.commands == []


def test_a_missing_program_is_named(tex: FakeTex) -> None:
    with pytest.raises(BuildError, match="xelatex was not found"):
        compile_with(tex, ("pdflatex",), engine="xelatex")
    with pytest.raises(BuildError, match="Unknown compiler"):
        compile_with(tex, engine="word")


def test_generated_files_are_recognised() -> None:
    generated = ["a.aux", "a.synctex.gz", "a.run.xml", "A.LOG", "a.vulpetex.json", "a-blx.bib"]
    assert all(is_generated(name) for name in generated)
    assert not any(is_generated(name) for name in ["a.tex", "a.bib", "a.pdf", "a.sty", "a.png"])


def test_a_file_that_another_program_locks_ends_the_build(
    tex: FakeTex, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_job: object) -> None:
        raise PermissionError(13, "Access is denied", str(tex.output / "main.aux"))

    monkeypatch.setattr("vulpetex.build._Job._snapshot", fail)
    with pytest.raises(BuildError, match=r"main\.aux: Access is denied"):
        compile_with(tex)


@pytest.fixture
def incomplete(tex: FakeTex) -> FakeTex:
    """Return programs that lack a package until the package manager makes it available."""

    def engine(folder: Path, number: int) -> str:
        installed = any(command[-1] in ("booktabs", UPDATE) for command in tex.commands)
        missing = "! LaTeX Error: File `booktabs.sty' not found.\n"
        return typeset()(folder, number) if installed else missing

    def manager(_folder: Path, _number: int) -> str:
        if "search" in tex.commands[-1]:
            return "booktabs:\n\ttexmf-dist/tex/latex/booktabs/booktabs.sty\n"
        return "[1/1, ??:??/??:??] install: booktabs [4k]\n"

    source = "\\documentclass{article}\\usepackage{booktabs, caption}\\begin{document}\\end{document}"
    (tex.folder / "main.tex").write_text(source)
    tex.behaviours |= {"pdflatex": engine, "tlmgr": manager}
    tex.behaviours["kpsewhich"] = lambda _folder, _number: "/tex/booktabs.sty\n"
    return tex


def test_missing_packages_are_installed_while_compiling(incomplete: FakeTex) -> None:
    result = compile_with(incomplete, packages=TexLive(Path("/tex")), install_packages=True)
    assert result.status is Status.SUCCESS
    assert result.problems == []
    assert incomplete.programs == ["pdflatex", "kpsewhich", "tlmgr", "tlmgr", "pdflatex"]
    assert "caption" in incomplete.commands[2][-1]
    assert incomplete.commands[3] == ["tlmgr", "install", "booktabs"]


def test_the_bibliography_is_made_again_with_the_style_that_was_missing(
    incomplete: FakeTex,
) -> None:
    aux = "\\citation{a}\n\\bibstyle{abnt}\n\\bibdata{refs}\n"

    def bibtex(folder: Path, number: int) -> str:
        (folder / "main.bbl").write_text("" if number == 1 else "entries")
        missing = "I couldn't open style file abnt.bst\n" if number == 1 else "fine\n"
        (folder / "main.blg").write_text(missing)
        return ""

    def manager(_folder: Path, _number: int) -> str:
        if "search" in incomplete.commands[-1]:
            return "abnt:\n\ttexmf-dist/bibtex/bst/abnt/abnt.bst\n"
        return "[1/1, ??:??/??:??] install: abnt [4k]\n"

    incomplete.behaviours |= {"pdflatex": typeset(aux), "bibtex": bibtex, "tlmgr": manager}
    result = compile_with(incomplete, packages=TexLive(Path("/tex")), install_packages=True)
    assert result.status is Status.SUCCESS
    assert incomplete.programs.count("bibtex") == 2


def test_packages_are_installed_only_when_allowed(incomplete: FakeTex) -> None:
    result = compile_with(incomplete, packages=TexLive(Path("/tex")))
    assert result.status is Status.FAILED
    assert incomplete.programs == ["pdflatex"]


def test_packages_that_cannot_be_installed_are_explained(incomplete: FakeTex) -> None:
    incomplete.behaviours["tlmgr"] = lambda _folder, _number: "tlmgr: no network\nmore\n"
    incomplete.code = 1
    result = compile_with(incomplete, packages=TexLive(Path("/tex")), install_packages=True)
    assert result.status is Status.FAILED
    assert any("installed: tlmgr: no network" in item.message for item in result.problems)
    assert incomplete.programs.count("pdflatex") == 1


@pytest.mark.parametrize(("code", "status"), [(0, Status.SUCCESS), (1, Status.FAILED)])
def test_miktex_has_a_second_chance_to_install_a_package(
    incomplete: FakeTex, code: int, status: Status
) -> None:
    printed = "security risk: running with elevated privileges\n\nSorry, but: no server\n"
    incomplete.behaviours[MIKTEX_MANAGER] = lambda _folder, _number: printed
    incomplete.code = code
    options = {"distribution": "MiKTeX 26.5", "install_packages": True}
    result = compile_with(incomplete, packages=MikTex(Path("/tex")), **options)
    assert result.status is status
    after = [MIKTEX_MANAGER] * MIKTEX_ATTEMPTS if code else [MIKTEX_MANAGER, "pdflatex"]
    assert incomplete.programs == ["pdflatex", *after]
    told = [item.message for item in result.problems if item.source == "MiKTeX"]
    assert told == ["The missing packages could not be installed: Sorry, but: no server"] * code


def test_a_missing_program_is_installed(tex: FakeTex, tmp_path: Path) -> None:
    programs = tmp_path / "tex"
    programs.mkdir()

    def manager(_folder: Path, _number: int) -> str:
        (programs / "biber").touch()
        return "[1/1, ??:??/??:??] install: biber [4k]\n"

    def engine(folder: Path, number: int) -> str:
        (folder / "main.bcf").write_text("<bcf/>")
        return typeset()(folder, number)

    tex.behaviours |= {"pdflatex": engine, "tlmgr": manager}
    options = {"packages": TexLive(programs), "install_packages": True}
    assert compile_with(tex, ("pdflatex",), **options).status is Status.SUCCESS
    assert ["tlmgr", "install", "biber"] in tex.commands
    assert "biber" in tex.programs
