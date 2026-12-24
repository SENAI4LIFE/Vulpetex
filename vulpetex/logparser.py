"""Turning the logs of LaTeX, BibTeX, Biber and makeindex into problems with a place.

The LaTeX log mixes messages with the text being typeset. Two facts make it readable:

* with ``-file-line-error`` most errors start with ``file:line:``;
* LaTeX prints ``(name`` when it opens a file and ``)`` when it closes it, so counting
  parentheses tells which file a warning belongs to. Excerpts of the document are skipped,
  because the parentheses in them would break the count.

TeX folds log lines at 79 bytes unless told otherwise. The build raises that limit, but LuaLaTeX of
MiKTeX has no such option, so folded lines are joined again.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path

from .advice import advice_for
from .index import normalized
from .problems import Problem, Severity

FOLD_WIDTH = 79
MAX_EXCERPT_LINES = 40

_FILE_LINE = re.compile(r"^(?P<file>(?:[A-Za-z]:)?[^:\n]+\.[A-Za-z0-9]+):(?P<line>\d+): (?P<text>.*)$")
_BANG = re.compile(r"^! (?P<text>.*)$")
_LINE_MARK = re.compile(r"^(?:l\.(?P<line>\d+)(?: |$)|<\*> (?P<root>\S.*))")
_WARNING = re.compile(
    r"^(?P<origin>(?:LaTeX3?|pdfTeX|LuaTeX|XeTeX|Package|Class|Module|Library)\b[^:\n]{0,60}?)"
    r"\s*[Ww]arning(?: \([^)\n]*\))?:\s*(?P<text>.*)$"
)
_BOX = re.compile(r"^(?P<kind>Overfull|Underfull) \\(?P<axis>[hv])box \((?P<amount>[^)]*)\) (?P<rest>.*)$")
_FATAL = re.compile(r"\s*==> Fatal error occurred")
_ENGINE_ERROR = re.compile(
    r"^!(?:pdf|Lua|Xe)TeX error:? (?:\S+ )?(?:\(file (?P<file>[^)]*)\):? )?(?P<text>.*)$"
)
_ESCAPED_BYTE = re.compile(rb"(?<!\^)\^\^([89a-f][0-9a-f])")
_MISSING_CHARACTER = re.compile(r"^Missing character: There is no .*")
_CONTINUATION = re.compile(r"^(?:\([\w.-]+\)\s+|\s{2,})(?P<text>\S.*)$")
_ON_LINE = re.compile(r"\s*(?:on|at|in) (?:input )?lines? (?P<line>\d+)(?:--\d+)?\.?$")
_BOX_LINES = re.compile(r"(?:lines? )(?P<line>\d+)")
_OPENING = re.compile(
    r"\((?P<path>\"[^\"\n]+\"|(?:\.{0,2}/|[A-Za-z]:[/\\])?[^()\s\"\[\]{}]*\.[A-Za-z][\w-]*)|[()]"
)
_OUTPUT = re.compile(r"^Output written on (?P<name>.*?) \((?P<pages>\d+) pages?", re.MULTILINE)
_RERUN = re.compile(r"Rerun|Please rerun|may have changed|File `[^']+' has changed")
_SUMMARIES = (
    "There were undefined references",
    "There were undefined citations",
    "There were multiply-defined labels",
    "Label(s) may have changed",
    "Empty bibliography",
    "Please (re)run Biber",
    "Please rerun LaTeX",
    "Citation(s) may have changed",
    "entry could not be found in the database",
    "destination with the same identifier (name{page.",
)
_SOURCE_SUFFIXES = frozenset({".tex", ".ltx", ".sty", ".cls", ".def", ".cfg", ".clo", ".bbl"})


@dataclass
class LogReport:
    """What one LaTeX run left in its log."""

    problems: list[Problem] = field(default_factory=list)
    pages: int = 0
    wants_rerun: bool = False


def decode_log(data: bytes) -> str:
    """Decode a log that may hold characters cut in half by TeX or text in a Latin encoding.

    A format built without a table of printable characters writes ``^^c3`` instead of the byte.
    """
    data = _ESCAPED_BYTE.sub(lambda match: bytes.fromhex(match[1].decode("ascii")), data)
    text = data.decode("utf-8", "replace")
    damaged = text.count("\ufffd")
    if damaged > 4 and damaged > sum(1 for character in text if character > "\x7f") / 2:
        text = data.decode("cp1252", "replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _is_full(line: str, following: str) -> bool:
    """Tell whether TeX may have folded ``line`` because it had no room for ``following``.

    LuaTeX sometimes writes one byte more, and it never splits a character, so a line also ends
    before the width when the next character has more bytes than fit.
    """
    room = FOLD_WIDTH - len(line.encode("utf-8", "replace"))
    size = len(following[:1].encode("utf-8", "replace"))
    return room in (0, -1) or (size > 1 and 0 < room <= size)


def _unfold(text: str) -> list[str]:
    """Join the lines TeX folded at ``FOLD_WIDTH``.

    TeX never folds a few lines, such as the first one, and a line may have that width by chance.
    A log is folded when more than twice as many lines end at the width as beyond it.
    """
    lines = text.split("\n")
    full = [_is_full(line, following) for line, following in zip(lines, [*lines[1:], ""], strict=True)]
    beyond = sum(len(line.encode("utf-8", "replace")) > FOLD_WIDTH + 1 for line in lines)
    if sum(full) <= 2 * beyond:
        return lines
    joined: list[str] = []
    pending = ""
    for line, is_full in zip(lines, full, strict=True):
        pending += line
        if not is_full:
            joined.append(pending)
            pending = ""
    if pending:
        joined.append(pending)
    return joined


class _LogReader:
    def __init__(self, text: str, base: Path) -> None:
        self.lines = _unfold(text)
        self.base = base
        self.position = 0
        self.files: list[Path | None] = []
        self.report = LogReport()

    def read(self) -> LogReport:
        while self.position < len(self.lines):
            line = self.lines[self.position]
            self.position += 1
            if not self._message(line):
                self._track_files(line)
        self.report.problems = list(self._refined())
        return self.report

    def _message(self, line: str) -> bool:
        """Consume a message that starts at ``line``; return whether there was one."""
        if match := _FILE_LINE.match(line):
            if not self._looks_like_source(match["file"]):
                return False
            if not _FATAL.match(match["text"]):
                self._error(match["text"], self._resolve(match["file"]), int(match["line"]))
        elif match := _BANG.match(line):
            if not _FATAL.match(match["text"]):
                self._error(match["text"], None, 0)
        elif match := _ENGINE_ERROR.match(line):
            subject = f"{match['file']}: " if match["file"] else ""
            self._add(Severity.ERROR, subject + match["text"], self._current(), 0, "")
        elif match := _WARNING.match(line):
            self._warning(match["origin"], match["text"])
        elif match := _BOX.match(line):
            self._box(line, match)
        elif _MISSING_CHARACTER.match(line):
            self._add(Severity.WARNING, line.rstrip("!") + ".", self._current(), 0, "")
        else:
            return False
        return True

    def _looks_like_source(self, name: str) -> bool:
        """Reject typeset text such as ``Section 1.a:12: ...`` that only resembles an error."""
        return Path(name).suffix.lower() not in ("", ".") and not name.startswith(("(", "[", "\\"))

    def _error(self, text: str, path: Path | None, line: int) -> None:
        excerpt: list[str] = []
        marked = False
        while self.position < len(self.lines) and len(excerpt) < MAX_EXCERPT_LINES:
            following = self.lines[self.position]
            if not marked and (_FILE_LINE.match(following) or _BANG.match(following)):
                break
            self.position += 1
            if marked and not following.strip():
                break
            mark = _LINE_MARK.match(following)
            if mark and not marked:
                marked = True
                if mark["line"] and not line:
                    line = int(mark["line"])
                if mark["root"]:
                    path = path or self._current() or self._resolve(mark["root"])
                excerpt.append(following)
                if self.position < len(self.lines):
                    excerpt.append(self.lines[self.position])
                    self.position += 1
                continue
            excerpt.append(following)
        message = text.strip()
        if message.startswith("Undefined control sequence"):
            command = self._undefined_command(excerpt)
            message = f"Undefined control sequence: {command}" if command else message
        detail = "\n".join(part.rstrip() for part in excerpt if part.strip())
        self._add(Severity.ERROR, message, path or self._current(), line, detail)

    @staticmethod
    def _undefined_command(excerpt: list[str]) -> str:
        """Return the command at the end of the last line TeX had read."""
        for part in excerpt:
            if _LINE_MARK.match(part) or part.startswith("<"):
                commands = re.findall(r"\\(?:[A-Za-z@]+|.)", part.rstrip())
                if commands:
                    return commands[-1]
        return ""

    def _warning(self, origin: str, text: str) -> None:
        """Read a warning with its continuation lines.

        What an installed class or package says about deprecated names is meant for its author.
        The document cannot change it, so it is not reported as a problem.
        """
        parts = [text.strip()]
        while self.position < len(self.lines):
            match = _CONTINUATION.match(self.lines[self.position])
            if match is None:
                break
            parts.append(match["text"].strip())
            self.position += 1
        message = " ".join(part for part in parts if part)
        if _RERUN.search(message):
            self.report.wants_rerun = True
        if any(summary in message for summary in _SUMMARIES):
            return
        path = self._current()
        if "deprecated" in message and path and not path.is_relative_to(self.base):
            return
        found = _ON_LINE.search(message)
        line = int(found["line"]) if found else 0
        if found:
            message = message[: found.start()].rstrip(" .") + "."
        name = re.sub(r"^(Package|Class|Module|Library)\s+", "", origin.strip())
        shown = message if name.startswith("LaTeX") else f"{name}: {message}"
        self._add(Severity.WARNING, shown, path, line, "")

    def _box(self, line: str, match: re.Match[str]) -> None:
        excerpt: list[str] = []
        while self.position < len(self.lines) and self.lines[self.position].strip():
            excerpt.append(self.lines[self.position].rstrip())
            self.position += 1
            if len(excerpt) >= MAX_EXCERPT_LINES:
                break
        found = _BOX_LINES.search(match["rest"])
        message = f"{match['kind']} \\{match['axis']}box ({match['amount']})"
        number = int(found["line"]) if found else 0
        self._add(Severity.LAYOUT, message, self._current(), number, "\n".join(excerpt))

    def _track_files(self, line: str) -> None:
        for match in _OPENING.finditer(line):
            if match["path"]:
                self.files.append(self._resolve(match["path"].strip('"')))
            elif match[0] == "(":
                self.files.append(None)
            elif self.files:
                self.files.pop()

    def _current(self) -> Path | None:
        """Return the innermost open file that belongs to the document."""
        for path in reversed(self.files):
            if path is not None and path.suffix.lower() in _SOURCE_SUFFIXES:
                return path
        return None

    def _resolve(self, name: str) -> Path:
        return normalized(self.base / name.strip().strip('"'))

    def _add(
        self, severity: Severity, message: str, path: Path | None, line: int, detail: str
    ) -> None:
        self.report.problems.append(Problem(severity, message, path, line, "LaTeX", detail))

    def _refined(self) -> Iterator[Problem]:
        """Remove repetitions and add advice.

        ``Emergency stop`` only says that an earlier error was fatal, so it is dropped when
        there is one.
        """
        errors = [item for item in self.report.problems if item.severity is Severity.ERROR]
        seen = set()
        for problem in self.report.problems:
            key = (problem.severity, problem.message, problem.path, problem.line)
            if key in seen:
                continue
            seen.add(key)
            if problem.message.startswith("Emergency stop") and len(errors) > 1:
                continue
            advice = advice_for(f"{problem.message}\n{problem.detail}")
            yield replace(problem, advice=advice)


def parse_latex_log(text: str, base: Path) -> LogReport:
    """Read a LaTeX log; relative file names start at ``base``, where the compiler ran."""
    report = _LogReader(text, base).read()
    output = _OUTPUT.search(text)
    report.pages = int(output["pages"]) if output else 0
    return report


_BIBTEX_PLACE = re.compile(r"^(?P<text>.*?)-{2,3}line (?P<line>\d+) of file (?P<file>.+)$")
_BIBTEX_WARNING = re.compile(r"^Warning--(?P<text>.*)$")
_BIBTEX_MISSING = re.compile(r"^I (?:couldn't open|found no) .*$")
_BIBER = re.compile(r"\b(?P<level>WARN|ERROR|FATAL) - (?P<text>.*)$")
_BIBER_PLACE = re.compile(
    r"^BibTeX subsystem: (?P<file>.+?), line (?P<line>\d+), (?P<text>.*)$"
)
_BIBER_COPY = re.compile(r"_\d+\.utf8$")
_INDEX_PLACE = re.compile(r"^!! Input index error \(file = (?P<file>.+), line = (?P<line>\d+)\):")


def parse_bibtex_log(text: str, base: Path) -> list[Problem]:
    """Read the ``.blg`` file of BibTeX."""
    problems: list[Problem] = []
    lines = text.splitlines()
    for number, line in enumerate(lines):
        following = lines[number + 1] if number + 1 < len(lines) else ""
        if match := _BIBTEX_WARNING.match(line):
            place = _BIBTEX_PLACE.match(following) if following.startswith("--line") else None
            problems.append(_bibliography_problem(Severity.WARNING, match["text"], place, base, "BibTeX"))
        elif _BIBTEX_MISSING.match(line):
            problems.append(_bibliography_problem(Severity.ERROR, line, None, base, "BibTeX"))
        elif (match := _BIBTEX_PLACE.match(line)) and match["text"]:
            problems.append(_bibliography_problem(Severity.ERROR, match["text"], match, base, "BibTeX"))
    return problems


def _bibliography_problem(
    severity: Severity, text: str, place: re.Match[str] | None, base: Path, source: str
) -> Problem:
    path = normalized(base / place["file"].strip()) if place else None
    line = int(place["line"]) if place else 0
    return Problem(severity, text.strip(), path, line, source, advice=advice_for(text))


def parse_biber_log(text: str, base: Path, databases: list[Path]) -> list[Problem]:
    """Read the ``.blg`` file of Biber.

    Biber reports syntax errors in a temporary copy named after the database, so the original is
    looked up among ``databases``.
    """
    problems: list[Problem] = []
    for line in text.splitlines():
        match = _BIBER.search(line)
        if match is None:
            continue
        severity = Severity.WARNING if match["level"] == "WARN" else Severity.ERROR
        message, path, number = match["text"].strip(), None, 0
        if place := _BIBER_PLACE.match(message):
            copy = _BIBER_COPY.sub("", Path(place["file"]).name)
            path = next((item for item in databases if item.name == copy), None)
            message, number = place["text"], int(place["line"])
        elif message.startswith("BibTeX subsystem"):
            continue
        problems.append(
            Problem(severity, message, path, number, "Biber", advice=advice_for(message))
        )
    return problems


def parse_index_log(text: str) -> list[Problem]:
    """Read the ``.ilg`` file of makeindex, whose reasons follow on the next line."""
    problems: list[Problem] = []
    lines = text.splitlines()
    for number, line in enumerate(lines):
        if _INDEX_PLACE.match(line):
            reason = lines[number + 1].strip(" -") if number + 1 < len(lines) else line
            problems.append(Problem(Severity.WARNING, reason, source="makeindex"))
    return problems
