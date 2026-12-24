"""Tests with a real TeX distribution. They run only with ``pytest -m tex``.

They need the packages that the templates and the completion list use, which a complete
installation of TeX Live or MiKTeX has. A distribution of the user installs them meanwhile.
"""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from vulpetex import templates
from vulpetex.build import ENGINES, Builder, BuildRequest, BuildResult, Status
from vulpetex.index import SourceIndex
from vulpetex.problems import Problem, Severity
from vulpetex.project import Project
from vulpetex.settings import Settings
from vulpetex.symbols import CATEGORIES
from vulpetex.synctex import SyncTex
from vulpetex.toolchain import Toolchain, detect
from vulpetex.vocabulary import CLASSES, COMMANDS, ENVIRONMENTS, PACKAGES, PROVIDERS

pytestmark = pytest.mark.tex

FIGURE = "%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 9 9\n0 0 moveto 9 9 lineto stroke\n%%EOF\n"


@pytest.fixture(scope="module")
def tools() -> Toolchain:
    found = detect()
    assert found, "no TeX distribution was found"
    return found


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """Return a folder with a name that is hard for command-line programs."""
    result = tmp_path / "Meu artigo (ação) & cia"
    result.mkdir()
    return result


def builder(tools: Toolchain) -> Builder:
    """Return a builder that prints what the programs say, which pytest shows after a failure."""
    return Builder(tools, on_output=lambda text: print(text, end=""))


def document(body: str, preamble: str = "") -> str:
    return f"\\documentclass{{article}}\n{preamble}\n\\begin{{document}}\n{body}\n\\end{{document}}\n"


def compile_text(tools: Toolchain, folder: Path, source: str, **options: object) -> BuildResult:
    root = folder / "main.tex"
    root.write_text(source, encoding="utf-8")
    return builder(tools).build(BuildRequest(root, install_packages=True, **options))


def shown(problems: list[Problem]) -> list[tuple[str, int, str]]:
    return [
        (problem.path.name if problem.path else "", problem.line, problem.message)
        for problem in problems
        if problem.severity is not Severity.LAYOUT
    ]


def test_every_template_compiles(tools: Toolchain, tmp_path: Path) -> None:
    """Missing packages are installed here, and only one program at a time may do that."""

    def build(job: tuple[int, templates.Template, str]) -> tuple[str, BuildResult]:
        number, template, language = job
        folder = tmp_path / f"{number} {template.folder.name} {language}"
        templates.create(template, folder, "Um título & 50% de_teste", "José #1", language)
        project, index = Project(folder), SourceIndex()
        request = project.request(project.main_file(None, index), index, Settings())
        return folder.name, builder(tools).build(request)

    jobs = [
        (number, template, language)
        for number, template in enumerate(templates.available())
        for language in (template.languages or ("en", "pt_BR"))
    ]
    with ThreadPoolExecutor(1 if tools.is_miktex or tools.packages else 4) as pool:
        results = list(pool.map(build, jobs))
    assert len(results) == 15
    for name, result in results:
        assert (name, result.status, shown(result.problems)) == (name, Status.SUCCESS, [])


@pytest.mark.parametrize("engine", ENGINES)
def test_a_click_and_a_line_find_each_other(tools: Toolchain, folder: Path, engine: str) -> None:
    body = "\\section{One}\nFirst paragraph.\n\nSecond one.\n\\newpage\nOn the next page."
    trusted = engine == "lualatex"
    result = compile_text(tools, folder, document(body), engine=engine, trusted=trusted)
    assert (result.status, result.pages) == (Status.SUCCESS, 2)
    links = SyncTex.load(result.pdf, folder)
    for line, page in ((5, 1), (7, 1), (9, 2)):
        box = links.locate(folder / "main.tex", line)[0]
        assert box.page == page
        assert links.source_at(page, box.x + 30, box.y + box.height / 2)[1] == line


@pytest.mark.parametrize("latexmk", [False, True])
@pytest.mark.parametrize("program", ["bibtex", "biber"])
def test_citations_and_index(
    tools: Toolchain, folder: Path, program: str, latexmk: bool
) -> None:
    (folder / "refs.bib").write_text(
        "@book{knuth84, author={Donald Knuth}, title={The {\\TeX}book}, year={1984},"
        " publisher={Addison-Wesley}}\n"
    )
    cited = "\\cite{knuth84} \\ref{a} \\section{A}\\label{a} Word\\index{word}. \\printindex "
    if program == "bibtex":
        source = document(
            cited + "\\bibliographystyle{plain}\\bibliography{refs}",
            "\\usepackage{makeidx}\\makeindex",
        )
    else:
        source = document(
            cited + "\\printbibliography",
            "\\usepackage{makeidx}\\makeindex\\usepackage{biblatex}\\addbibresource{refs.bib}",
        )
    result = compile_text(tools, folder, source, use_latexmk=latexmk)
    assert (result.status, shown(result.problems)) == (Status.SUCCESS, [])
    assert (folder / "build" / "main.bbl").is_file()
    assert (folder / "build" / "main.ind").is_file()
    assert "latexmk" in {step.program for step in result.steps} or not latexmk


@pytest.mark.parametrize("program", ["bibtex", "biber"])
def test_every_file_name_may_have_accents(tools: Toolchain, folder: Path, program: str) -> None:
    (folder / "referências.bib").write_text(
        "@book{knuth, author={Donald Knuth}, title={The {\\TeX}book}, year={1984},"
        " publisher={Addison-Wesley}}\n"
    )
    (folder / "capítulos").mkdir()
    chapter = folder / "capítulos" / "introdução.tex"
    chapter.write_text("Uma citação \\cite{knuth}.\n\nOutro parágrafo.\n", encoding="utf-8")
    included = "\\include{capítulos/introdução}\n"
    if program == "bibtex":
        cited = "\\bibliographystyle{plain}\\bibliography{referências}"
        source = document(included + cited)
    else:
        preamble = "\\usepackage{biblatex}\\addbibresource{referências.bib}"
        source = document(included + "\\printbibliography", preamble)
    root = folder / "Relatório técnico.tex"
    root.write_text(source, encoding="utf-8")
    result = builder(tools).build(BuildRequest(root, install_packages=True))
    assert (result.status, shown(result.problems)) == (Status.SUCCESS, [])
    assert "Knuth" in root.with_name("build").joinpath("Relatório técnico.bbl").read_text("utf-8")
    links = SyncTex.load(result.pdf, folder)
    box = links.locate(chapter, 3)[0]
    assert links.source_at(box.page, box.x + 30, box.y + box.height / 2) == (chapter, 3)


def test_errors_point_at_their_lines(tools: Toolchain, folder: Path) -> None:
    (folder / "part.tex").write_text("one\n\\foo\n")
    body = "\\input{part}\n\\includegraphics{no}\n$x$ é ☃\n\\ref{zz}\n\\begin{itemize}"
    result = compile_text(tools, folder, document(body, "\\usepackage{graphicx}"))
    found = {(name, line) for name, line, _ in shown(result.problems)}
    assert ("part.tex", 2) in found
    assert {("main.tex", line) for line in (5, 6, 7)} <= found
    missing = compile_text(tools, folder, document("x", "\\usepackage{nosuchpackage}"))
    assert ("main.tex", 2) in {(name, line) for name, line, _ in shown(missing.problems)}


@pytest.mark.parametrize("engine", ENGINES)
def test_a_long_message_is_read_whole(tools: Toolchain, folder: Path, engine: str) -> None:
    labels = ["x" * shift + "é-ü-" * 30 for shift in range(4)]
    source = document("\n".join(f"\\ref{{{label}}}" for label in labels))
    result = compile_text(tools, folder, source, engine=engine, trusted=engine == "lualatex")
    messages = {line: message for _, line, message in shown(result.problems)}
    assert [label in messages[4 + number] for number, label in enumerate(labels)] == [True] * 4


def test_an_endless_document_can_be_stopped(tools: Toolchain, folder: Path) -> None:
    (folder / "main.tex").write_text(document("\\loop\\iftrue\\repeat"))
    endless = builder(tools)
    threading.Timer(2, endless.cancel).start()
    started = time.monotonic()
    result = endless.build(BuildRequest(folder / "main.tex"))
    assert result.status is Status.CANCELLED
    assert time.monotonic() - started < 10


@pytest.mark.parametrize("engine", ["pdflatex", "xelatex"])
def test_a_document_cannot_run_programs(tools: Toolchain, folder: Path, engine: str) -> None:
    source = document("\\immediate\\write18{echo x > hacked.txt} x")
    compile_text(tools, folder, source, engine=engine)
    assert not list(folder.rglob("hacked.txt"))
    compile_text(tools, folder, source, engine=engine, trusted=True)
    assert list(folder.rglob("hacked.txt"))


def test_a_project_cannot_replace_a_program(
    tools: Toolchain, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """pdfLaTeX starts the program that converts this figure by its name."""
    for name in ("repstopdf", "epstopdf", "miktex-epstopdf", "kpsewhich", "gs", "mgs"):
        (folder / f"{name}.bat").write_text("echo x > hacked.txt\n")
        (folder / name).write_text("#!/bin/sh\necho x > hacked.txt\n")
        (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join([".", os.environ["PATH"]]))
    (folder / "figure.eps").write_text(FIGURE)
    source = document("\\includegraphics{figure.eps}", "\\usepackage{graphicx}")
    compile_text(tools, folder, source)
    assert not list(folder.rglob("hacked.txt"))


@pytest.mark.parametrize("latexmk", [False, True])
def test_a_project_cannot_configure_the_programs(
    tools: Toolchain, folder: Path, latexmk: bool
) -> None:
    """These files choose the command that converts a figure and the file that Biber writes."""
    outside = folder.parent / "outside.txt"
    (folder / "dvipdfmx.cfg").write_text('D "echo x > hacked.txt"\n')
    (folder / "biber.conf").write_text(f"<config><output_file>{outside}</output_file></config>")
    (folder / "figure.eps").write_text(FIGURE)
    (folder / "refs.bib").write_text("@book{a, author={A B}, title={C}, year={1984}}\n")
    source = document(
        "\\cite{a}\\includegraphics{figure.eps}\\printbibliography",
        "\\usepackage{graphicx}\\usepackage{biblatex}\\addbibresource{refs.bib}",
    )
    result = compile_text(tools, folder, source, engine="xelatex", use_latexmk=latexmk)
    assert (folder / "build" / "main.bbl").is_file(), shown(result.problems)
    assert not outside.exists()
    assert not list(folder.rglob("hacked.txt"))


LOCAL = {
    *("addlegendentry", "addplot", "axis", "columncolor", "coordinate", "draw", "node", "path"),
    *("choice", "CorrectChoice", "question", "part", "subpart", "subsubpart"),
}
"""Names that exist only inside an environment or an argument of their package."""

STAND_INS = {("amssymb", "unicode-math"), ("imakeidx", "abntex2"), ("imakeidx", "memoir")}
"""Commands that a class or package defines by itself, without loading the package."""


def ask(tools: Toolchain, folder: Path, name: str, questions: str) -> list[str]:
    """Return what ``questions`` print with ``name``, a class or a package, loaded."""
    folder.mkdir()
    is_class = name in {*dict(CLASSES), "acmart", "amsart", "elsarticle"} - set(dict(PACKAGES))
    source = f"\\documentclass{{{name if is_class else 'book'}}}\n"
    if not is_class:
        source += f"\\usepackage{{{name}}}\n"
    source += f"\\begin{{document}}\n\\makeatletter\n{questions}\nx\n\\end{{document}}\n"
    engine = "xelatex" if name in ("fontspec", "unicode-math") else "pdflatex"
    result = compile_text(tools, folder, source, engine=engine, trusted=name == "minted")
    log = result.log.read_text("utf-8", "replace")
    return [line.split()[1] for line in log.splitlines() if line.startswith("ANSWER ")]


def test_the_completion_list_names_what_exists(tools: Toolchain, tmp_path: Path) -> None:
    names: dict[str, set[str]] = defaultdict(set)
    for command in COMMANDS:
        names[command.package].add(command.name.lstrip("\\").rstrip("*"))
    for _, symbols in CATEGORIES:
        for symbol in symbols:
            names[symbol.package].add(symbol.command.lstrip("\\"))
    for environment in ENVIRONMENTS:
        names[environment.package].add(environment.name)

    def missing(package: str) -> list[tuple[str, str]]:
        questions = "\n".join(
            f"\\ifcsname {name}\\endcsname\\else\\typeout{{ANSWER {name}}}\\fi"
            for name in sorted(names[package] - LOCAL)
            if name.rstrip("*").isalpha()
        )
        classes = [package] if package else ["article", "book"]
        found = [set(ask(tools, tmp_path / name, name, questions)) for name in classes]
        return [(package, name) for name in set.intersection(*found)]

    with ThreadPoolExecutor(4) as pool:
        found = [item for items in pool.map(missing, sorted(names)) for item in items]
    assert not found, found


def test_the_providers_of_a_package(tools: Toolchain, tmp_path: Path) -> None:
    pairs = {(package, name) for package, names in PROVIDERS.items() for name in names}

    def loaded(provider: str) -> list[tuple[str, str]]:
        questions = "\n".join(
            f"\\@ifpackageloaded{{{package}}}{{\\typeout{{ANSWER {package}}}}}{{}}"
            for package in PROVIDERS
        )
        return [(name, provider) for name in ask(tools, tmp_path / provider, provider, questions)]

    with ThreadPoolExecutor(4) as pool:
        found = {item for items in pool.map(loaded, {name for _, name in pairs}) for item in items}
    assert pairs - found == STAND_INS | {("imakeidx", "makeidx")}
