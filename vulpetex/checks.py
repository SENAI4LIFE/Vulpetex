"""Checks that find mistakes in the source without running LaTeX.

They complement the compiler: LaTeX reports an unclosed environment at the end of the file and
a duplicated label without its position, while these checks point at the exact line.
"""

from __future__ import annotations

import re

from .i18n import tr
from .index import Document, SourceIndex
from .problems import Problem, Severity

SOURCE = "Vulpetex"

_QUOTED = re.compile(r"“([^”]+)”")
_UNDEFINED = re.compile(r"(?:Reference|Citation|Label) [`'\"]([^`'\"]+)['\"]")
_ENDED_BY = re.compile(r"\\begin\{[^}]*\} on input line (\d+) ended by")


def check(document: Document, index: SourceIndex) -> list[Problem]:
    """Return the problems of ``document``, in the order of its files."""
    problems = [
        *_environments(document, index),
        *_labels(document),
        *_references(document),
        *_citations(document),
        *_missing_files(document),
        *_databases(document, index),
    ]
    order = {path: position for position, path in enumerate(document.files)}
    return sorted(
        problems,
        key=lambda problem: (
            problem.severity,
            order.get(problem.path, len(order)) if problem.path else len(order),
            problem.line,
        ),
    )


def _environments(document: Document, index: SourceIndex) -> list[Problem]:
    problems = []
    for path in document.files:
        found = index.structure(path)
        for item in found.unbalanced if found else ():
            if item.name and item.closes:
                message = tr(
                    "Environment “{name}” is not closed before \\end{{{closes}}} on line {line}.",
                    name=item.name,
                    closes=item.closes,
                    line=item.closing_line,
                )
            elif item.name:
                message = tr("Environment “{name}” is never closed.", name=item.name)
            else:
                message = tr("\\end{{{name}}} has no matching \\begin.", name=item.closes)
            problems.append(Problem(Severity.ERROR, message, path, item.line, SOURCE))
    return problems


def _labels(document: Document) -> list[Problem]:
    problems = []
    for name, places in document.labels.items():
        for place in places[1:]:
            first = places[0]
            message = tr(
                "Label “{name}” already exists in {file}, line {line}.",
                name=name,
                file=first.path.name,
                line=first.line,
            )
            problems.append(Problem(Severity.WARNING, message, place.path, place.line, SOURCE))
    return problems


def _references(document: Document) -> list[Problem]:
    return [
        Problem(
            Severity.WARNING,
            tr("Reference to a label that does not exist: “{name}”.", name=mention.name),
            path,
            mention.line,
            SOURCE,
        )
        for mention, path in document.references
        if mention.name not in document.labels and "\\" not in mention.name
    ]


def _citations(document: Document) -> list[Problem]:
    """Report unknown keys only when every database could be read."""
    unreadable = any(missing.kind == "bibliography" for missing in document.missing)
    if document.has_inline_bibliography or unreadable or not document.bibliographies:
        return []
    known = {key.lower() for key in document.entries}
    return [
        Problem(
            Severity.WARNING,
            tr("Citation of an entry that does not exist: “{key}”.", key=mention.name),
            path,
            mention.line,
            SOURCE,
        )
        for mention, path in document.citations
        if mention.name.lower() not in known and "\\" not in mention.name
    ]


def _missing_files(document: Document) -> list[Problem]:
    return [
        Problem(
            Severity.WARNING,
            tr("File not found in the project: “{name}”.", name=missing.name),
            missing.place.path,
            missing.place.line,
            SOURCE,
        )
        for missing in document.missing
    ]


def _databases(document: Document, index: SourceIndex) -> list[Problem]:
    problems = []
    for path in document.bibliographies:
        bibliography = index.bibliography(path)
        for defect in bibliography.defects if bibliography else ():
            problems.append(Problem(Severity.ERROR, defect.message, path, defect.line, SOURCE))
    for entry, path in document.duplicate_entries:
        message = tr("The key “{key}” is used by more than one entry.", key=entry.key)
        problems.append(Problem(Severity.WARNING, message, path, entry.line, SOURCE))
    return problems


def only_in_log(from_log: list[Problem], found: list[Problem]) -> list[Problem]:
    """Return the problems of a compilation that ``check`` did not find in the same sources.

    LaTeX also reports missing labels, missing citations and open environments, but with a less
    exact place, and its message stays after the text is corrected.
    """
    names = {name for problem in found for name in _QUOTED.findall(problem.message)}
    errors = {(problem.path, problem.line) for problem in found if problem.severity is Severity.ERROR}

    def is_known(problem: Problem) -> bool:
        if match := _UNDEFINED.search(problem.message):
            return match[1] in names
        if match := _ENDED_BY.search(problem.message):
            return (problem.path, int(match[1])) in errors
        return False

    return [problem for problem in from_log if not is_known(problem)]


def merge(from_log: list[Problem], found: list[Problem]) -> list[Problem]:
    """Join the problems of the last compilation with the ones ``check`` found, in order.

    An error that both report in the same line appears once, in the words of LaTeX.
    """
    errors = {
        (problem.path, problem.line) for problem in from_log if problem.severity is Severity.ERROR
    }
    new = [
        problem
        for problem in found
        if problem.severity is not Severity.ERROR or (problem.path, problem.line) not in errors
    ]
    return sorted(
        from_log + new,
        key=lambda problem: (problem.severity, str(problem.path or ""), problem.line),
    )
