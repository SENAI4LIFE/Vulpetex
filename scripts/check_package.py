"""Start a packaged program and confirm that its window opens a project.

Usage: ``python scripts/check_package.py dist/Vulpetex [--install-tex]``

A package can be complete and still fail to start, because a library of the system is missing or
Qt does not find its plugins. The program runs here with settings of its own, so the check never
touches those of the person who runs it. The window needs a display; on a Linux computer without
one, ``xvfb-run`` provides it.

With ``--install-tex`` the program also installs TeX for the current user, unless the computer has
one, and compiles a document that needs a package from outside the distribution.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

START_SECONDS = 90
STABLE_SECONDS = 5
INSTALL_SECONDS = 1500
SHOWN_LINES = 80
DOCUMENT = """\\documentclass{article}
\\usepackage{lipsum}
\\begin{document}
\\lipsum
\\end{document}
"""


def check_window(program: Path, project: Path, environment: dict[str, str]) -> None:
    subprocess.run([program, "--version"], env=environment, check=True, timeout=START_SECONDS)
    window = subprocess.Popen([program, project], env=environment)
    try:
        opened = Path(environment["VULPETEX_HOME"]) / "config" / "projects.json"
        limit = time.monotonic() + START_SECONDS
        while not opened.is_file():
            if window.poll() is not None or time.monotonic() > limit:
                raise SystemExit(f"The project was not opened (exit code {window.poll()}).")
            time.sleep(0.2)
        time.sleep(STABLE_SECONDS)
        if window.poll() is not None:
            raise SystemExit(f"The window closed by itself (exit code {window.poll()}).")
    finally:
        window.kill()
        window.wait()


def check_tex(program: Path, project: Path, environment: dict[str, str]) -> None:
    subprocess.run([program, "--install-tex"], env=environment, check=True, timeout=INSTALL_SECONDS)
    build = subprocess.run([program, "--build", project], env=environment, timeout=INSTALL_SECONDS)
    if build.returncode or not (project / "build" / "main.pdf").is_file():
        show_logs(project)
        raise SystemExit("The program did not compile the document.")


def show_logs(project: Path) -> None:
    """Print the end of what TeX wrote: a program without a console on Windows says nothing."""
    miktex = Path(os.environ.get("LOCALAPPDATA", ""), "MiKTeX", "miktex", "log")
    for log in (project / "build" / "main.log", *sorted(miktex.glob("*.log"))):
        if log.is_file():
            lines = log.read_text("utf-8", "replace").splitlines()
            print(f"== {log}", *lines[-SHOWN_LINES:], sep="\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--install-tex", action="store_true")
    args = parser.parse_args()
    name = "Vulpetex.exe" if sys.platform == "win32" else "Vulpetex"
    program = args.folder.resolve() / name
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        project = Path(scratch, "project")
        project.mkdir()
        (project / "main.tex").write_text(DOCUMENT, encoding="utf-8")
        environment = os.environ | {"VULPETEX_HOME": str(Path(scratch, "home"))}
        check_window(program, project, environment)
        print(f"{program} opened a project.")
        if args.install_tex:
            check_tex(program, project, environment)
            print(f"{program} installed TeX and compiled the project.")


if __name__ == "__main__":
    main()
