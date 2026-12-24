"""Tests for the command line, with a small program in the place of the compiler."""

from __future__ import annotations

import io
import subprocess
import sys
from collections.abc import Mapping, Sequence
from functools import partial
from pathlib import Path

import pytest

import vulpetex
from vulpetex import cli
from vulpetex.build import Builder
from vulpetex.process import Process
from vulpetex.toolchain import Toolchain

ENGINE = '''"""Write a log and, when the source allows it, a PDF."""
import pathlib, sys
source = pathlib.Path(sys.argv[-1])
folder = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("-output-directory="))
name = pathlib.Path(folder) / source.stem
failed = "\\\\oops" in source.read_text()
error = f"{source}:3: Undefined control sequence.\\nl.3 \\\\oops\\n" if failed else ""
name.with_suffix(".log").write_text(f"This is pdfTeX\\n({source}\\n{error})\\n")
name.with_suffix(".pdf").write_bytes(b"%PDF-1.4")
sys.exit(failed)
'''


@pytest.fixture
def document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    script = tmp_path / "engine.py"
    script.write_text(ENGINE)

    def start(command: Sequence, cwd: Path, extra: Mapping[str, str]) -> Process:
        return Process([sys.executable, script, *command[1:]], cwd, extra)

    tools = Toolchain("TeX", {name: Path("/tex", name) for name in ("pdflatex", "lualatex")})
    monkeypatch.setattr(cli, "detect", lambda _folder: tools)
    monkeypatch.setattr(cli, "Builder", partial(Builder, start=start))
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "main.tex").write_text("\\documentclass{article}\n\\begin{document}\nx\n")
    return folder / "main.tex"


def test_a_build_prints_the_pdf(document: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for path in (document, document.parent):
        assert cli.main(["--build", str(path)]) == 0
        assert capsys.readouterr().out.strip() == str(document.parent / "build" / "main.pdf")


def test_a_build_with_errors_fails(document: Path, capsys: pytest.CaptureFixture[str]) -> None:
    document.write_text("\\documentclass{article}\n\\begin{document}\n\\oops\n")
    assert cli.main(["--build", str(document)]) == 1
    assert "main.tex:3: error: " in capsys.readouterr().out


def test_the_output_may_not_have_every_character(
    document: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows writes to a file or to another program with an old code page."""
    folder = document.parent.rename(document.parent.with_name("tese → versão"))
    written = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(written, encoding="cp1252"))
    assert cli.main(["--build", str(folder)]) == 0
    sys.stdout.flush()
    assert "tese \\u2192 versão".encode("cp1252") in written.getvalue()


def test_lualatex_runs_only_on_request(
    document: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document.write_text("% !TEX program = lualatex\n" + document.read_text())
    assert cli.main(["--build", str(document)]) == 1
    assert "trust" in capsys.readouterr().err
    assert cli.main(["--build", "--trust", str(document)]) == 0


def test_usage_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--build", str(tmp_path / "no.tex")]) == 2
    assert "does not exist" in capsys.readouterr().err
    assert cli.main(["--build", str(tmp_path)]) == 2
    with pytest.raises(SystemExit) as raised:
        cli.main(["--no-such-option"])
    assert raised.value.code == 2


def test_a_path_that_does_not_exist_reaches_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A program opened from the desktop has no terminal to show an error."""
    app = pytest.importorskip("vulpetex.ui.app")
    opened = []
    monkeypatch.setattr(app, "run", lambda path: opened.append(path) or 0)
    assert cli.main([str(tmp_path / "gone")]) == 0
    assert opened == [tmp_path / "gone"]


def test_tex_is_installed_only_when_there_is_none(
    document: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    installed = []

    class Installer:
        def __init__(self, **_listeners: object) -> None:
            pass

        def install(self) -> None:
            installed.append(True)

    monkeypatch.setattr(cli, "Installer", Installer)
    assert cli.main(["--install-tex"]) == 0
    assert not installed
    assert capsys.readouterr().out.strip() == "TeX"
    monkeypatch.setattr(cli, "detect", lambda _folder: Toolchain("New" if installed else ""))
    assert cli.main(["--install-tex"]) == 0
    assert installed
    assert capsys.readouterr().out.strip() == "New"


def test_the_version_needs_no_display() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "vulpetex", "--version"], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == f"vulpetex {vulpetex.__version__}"
