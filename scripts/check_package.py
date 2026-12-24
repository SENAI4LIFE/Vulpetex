"""Start a packaged program and confirm that its window opens a project.

Usage: ``python scripts/check_package.py dist/Vulpetex``

A package can be complete and still fail to start, because a library of the system is missing or
Qt does not find its plugins. The program runs here with settings of its own, so the check never
touches those of the person who runs it. The window needs a display; on a Linux computer without
one, ``xvfb-run`` provides it.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

START_SECONDS = 90
STABLE_SECONDS = 5
DOCUMENT = "\\documentclass{article}\n\\begin{document}\nHello.\n\\end{document}\n"


def check(program: Path, scratch: Path) -> None:
    project = scratch / "project"
    project.mkdir()
    (project / "main.tex").write_text(DOCUMENT, encoding="utf-8")
    environment = os.environ | {"VULPETEX_HOME": str(scratch / "home")}
    subprocess.run([program, "--version"], env=environment, check=True, timeout=START_SECONDS)
    window = subprocess.Popen([program, project], env=environment)
    try:
        opened = scratch / "home" / "config" / "projects.json"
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


def main() -> None:
    name = "Vulpetex.exe" if sys.platform == "win32" else "Vulpetex"
    program = Path(sys.argv[1]).resolve() / name
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        check(program, Path(scratch))
    print(f"{program} opened a project.")


if __name__ == "__main__":
    main()
