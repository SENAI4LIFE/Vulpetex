"""Command-line interface.

Parsing and exit codes live here and nowhere else: 0 on success, 2 on a usage error, 1 on any
other ``VulpetexError`` and when ``--build`` finds errors in the document. Messages go to stderr;
results go to stdout.

The interface is imported only when a window is needed, so ``--build`` and ``--version`` also
work on a computer without a display.
"""

from __future__ import annotations

import argparse
import locale
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from . import __version__, settings
from .build import Builder, Status
from .errors import UsageError, VulpetexError
from .i18n import match_language, set_language, tr
from .index import SourceIndex
from .problems import Severity
from .project import Project, folder_of
from .toolchain import detect

_SEVERITIES = {Severity.ERROR: "error", Severity.WARNING: "warning", Severity.LAYOUT: "layout"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vulpetex",
        description="Desktop editor that writes, compiles and organizes LaTeX documents.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--build", action="store_true", help="compile PATH without opening the window"
    )
    parser.add_argument(
        "--trust",
        action="store_true",
        help="with --build, let the document run programs, as LuaLaTeX and minted need",
    )
    parser.add_argument("path", nargs="?", metavar="PATH", help="project folder or .tex file")
    return parser


def build(path: Path, *, trusted: bool = False) -> int:
    """Compile a project folder or a file; print its problems and the path of the PDF."""
    if not path.exists():
        raise UsageError(tr("The path does not exist: {path}", path=path))
    personal = settings.load()
    sources = SourceIndex()
    folder = path if path.is_dir() else folder_of(path, sources)
    project = Project(folder, personal.output_folder)
    root = project.main_file(None if path.is_dir() else path.absolute(), sources)
    if root is None:
        raise UsageError(tr("No LaTeX document was found in this folder."))
    builder = Builder(
        detect(personal.tex_folder), on_step=lambda text: print(text, file=sys.stderr)
    )
    request = project.request(root, sources, personal)
    result = builder.build(replace(request, trusted=trusted or request.trusted))
    for problem in result.problems:
        if problem.severity is Severity.LAYOUT and not personal.show_layout_problems:
            continue
        place = f"{project.relative(problem.path)}:{problem.line}: " if problem.path else ""
        print(f"{place}{_SEVERITIES[problem.severity]}: {problem.message}")
    if result.pdf:
        print(result.pdf)
    return 0 if result.status is Status.SUCCESS else 1


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path = Path(args.path) if args.path else None
    try:
        if args.build:
            set_language(settings.load().language or match_language([locale.getlocale()[0] or ""]))
            return build(path or Path.cwd(), trusted=args.trust)
        from .ui.app import run

        return run(path)
    except UsageError as error:
        print(f"vulpetex: {error}", file=sys.stderr)
        return 2
    except VulpetexError as error:
        print(f"vulpetex: {error}", file=sys.stderr)
        return 1
