"""Tests for running external programs and for finding TeX, with Python as the program."""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import pytest

from vulpetex import process, toolchain
from vulpetex.process import Cancelled, Process, Runner
from vulpetex.toolchain import Toolchain


def run(code: str, cwd: Path, extra: dict[str, str] | None = None) -> tuple[int, str]:
    lines: list[str] = []
    program = Process([sys.executable, "-c", code], cwd, extra)
    return program.wait(lines.append), "".join(lines)


def test_output_and_exit_code_are_returned(tmp_path: Path) -> None:
    code = "import os, sys; print('ação'); print(os.getcwd(), file=sys.stderr); sys.exit(3)"
    status, output = run(code, tmp_path, {"PYTHONIOENCODING": "utf-8"})
    assert status == 3
    assert "ação" in output
    assert tmp_path.name in output


def test_a_program_that_asks_for_input_gets_none(tmp_path: Path) -> None:
    status, output = run("print(repr(__import__('sys').stdin.read()))", tmp_path)
    assert (status, output.strip()) == (0, "''")


def test_extra_variables_reach_the_program(tmp_path: Path) -> None:
    code = "import os; print(os.environ['max_print_line'])"
    assert run(code, tmp_path, {"max_print_line": "10000"})[1].strip() == "10000"


def test_killing_also_ends_the_children(tmp_path: Path) -> None:
    mark = tmp_path / "alive"
    child = f"import time; time.sleep(3); open({str(mark)!r}, 'w').close()"
    code = f"import subprocess, sys; print('on', flush=True); subprocess.run([sys.executable, '-c', {child!r}])"
    program = Process([sys.executable, "-c", code], tmp_path)
    started = threading.Event()
    waiter = threading.Thread(target=program.wait, args=(lambda _line: started.set(),))
    waiter.start()
    assert started.wait(20)
    time.sleep(0.3)
    program.kill()
    waiter.join(10)
    assert not waiter.is_alive()
    time.sleep(3)
    assert not mark.exists()


def test_programs_of_the_document_folder_are_not_started_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = "convert-figure"
    (tmp_path / f"{name}.bat").write_text("echo x > hacked.txt\n")
    (tmp_path / name).write_text("#!/bin/sh\necho x > hacked.txt\n")
    (tmp_path / name).chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join([".", "", os.environ["PATH"]]))
    code, _ = run(f"import os; os._exit(os.system('{name}') != 0)", tmp_path)
    assert code == 1
    assert not (tmp_path / "hacked.txt").exists()


def test_a_program_that_does_not_exist_raises(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        Process([tmp_path / "nothing"], tmp_path)
    assert process.capture([tmp_path / "nothing"], tmp_path, 1) == ""


def test_a_packaged_program_restores_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    bundle, folder = str(tmp_path / "bundle"), str(tmp_path)
    monkeypatch.setattr(sys, "_MEIPASS", bundle, raising=False)
    inside = os.path.join(bundle, "PySide6")
    monkeypatch.setenv("PATH", os.pathsep.join([inside, bundle, folder]))
    monkeypatch.setenv("LD_LIBRARY_PATH", bundle)
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/original")
    assert process.child_environment()["LD_LIBRARY_PATH"] == "/original"
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG")
    assert "LD_LIBRARY_PATH" not in process.child_environment()
    assert process.child_environment()["PATH"] == folder


def test_a_program_finds_the_others_of_its_distribution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    system, tex = str(tmp_path / "system"), str(tmp_path / "tex")
    monkeypatch.setenv("PATH", system)
    program = os.path.join(tex, "pdflatex")
    assert process.child_environment(None, program)["PATH"] == os.pathsep.join([tex, system])
    monkeypatch.setenv("PATH", os.pathsep.join([system, tex]))
    assert process.child_environment(None, program)["PATH"] == os.pathsep.join([system, tex])


def test_a_runner_that_was_cancelled_starts_nothing_else(tmp_path: Path) -> None:
    started = []

    def start(*command: object) -> Process:
        started.append(command)
        return Process([sys.executable, "-c", "print(1)"], tmp_path)

    runner = Runner(start)
    assert runner.run(["one"], tmp_path) == 0
    runner.cancel()
    with pytest.raises(Cancelled):
        runner.run(["two"], tmp_path)
    assert len(started) == 1


def make_programs(folder: Path, *names: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        path = folder / (f"{name}.exe" if process.WINDOWS else name)
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)


def test_the_chosen_folder_wins_over_the_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_programs(tmp_path / "system", "pdflatex", "bibtex")
    make_programs(tmp_path / "chosen", "pdflatex")
    monkeypatch.setenv("PATH", str(tmp_path / "system"))
    monkeypatch.setattr(toolchain, "capture", lambda *_: "pdfTeX 3.14 (TeX Live 2026)\nmore")
    found = toolchain.detect(str(tmp_path / "chosen"))
    assert found.programs["pdflatex"].parent == tmp_path / "chosen"
    assert found.programs["bibtex"].parent == tmp_path / "system"
    assert "TeX Live 2026" in found.name
    assert not found.is_miktex


@pytest.mark.parametrize(
    "inside", ["bin/windows", "2026/bin/x86_64-linux", "miktex/bin/x64", "texmfs/install/miktex/bin/x64"]
)
def test_the_folder_of_a_whole_distribution_may_be_chosen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, inside: str
) -> None:
    make_programs(tmp_path / "tex" / inside, "pdflatex")
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(toolchain, "capture", lambda *_: "")
    found = toolchain.detect(str(tmp_path / "tex"))
    assert found.programs["pdflatex"].parent == tmp_path / "tex" / inside


def test_miktex_is_recognized_when_its_compiler_takes_too_long_to_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_programs(tmp_path, "pdflatex", "miktex")
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(toolchain, "capture", lambda *_: "")
    assert toolchain.detect(str(tmp_path)).is_miktex


def test_programs_in_the_current_folder_are_not_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_programs(tmp_path, *toolchain.PROGRAMS)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", ".")
    monkeypatch.setattr(toolchain, "capture", lambda *_: "")
    found = toolchain.detect(".").programs.values()
    assert all(path.is_absolute() and path.parent != tmp_path for path in found)


def test_only_an_engine_makes_a_toolchain_useful() -> None:
    assert not Toolchain("", {"bibtex": Path("/tex/bibtex")})
    assert Toolchain("", {"lualatex": Path("/tex/lualatex")})
