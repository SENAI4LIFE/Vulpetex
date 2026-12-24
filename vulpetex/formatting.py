"""Tidying LaTeX source without changing the typeset result.

Only white space that TeX ignores is touched: the indentation of lines, spaces at the end of
lines, and repeated blank lines. Text inside verbatim environments is copied as it is, with the
line that ends them, because spaces before ``\\end{verbatim}`` would print an extra line. Lines
are never joined or split, so a version control system shows only the lines that needed work.
"""

from __future__ import annotations

import re

from .latex import VERBATIM_ENVIRONMENTS, mask

FLAT_ENVIRONMENTS = frozenset({"document"})
LIST_ENVIRONMENTS = frozenset(
    {"itemize", "enumerate", "description", "thebibliography", "alineas", "incisos"}
)
TABLE_ENVIRONMENTS = frozenset(
    {"tabular", "tabular*", "tabularx", "longtable", "array", "matrix", "pmatrix", "bmatrix"}
    | {"vmatrix", "Vmatrix", "Bmatrix", "cases", "align", "align*", "aligned", "split"}
    | {"alignat", "alignat*", "eqnarray", "eqnarray*", "tblr", "longtblr"}
)

_BOUNDARY = re.compile(r"\\(begin|end)\s*\{([^{}]*)\}")
_BRACES = re.compile(r"\\.|[{}]")
_ITEM = re.compile(r"\\(?:item|bibitem)\b")
_ROW_END = re.compile(r"(\\\\\*?(?:\[[^\]]*\])?.*)$")


def tidy(text: str, unit: str = "  ") -> str:
    """Return ``text`` indented by environment and by braces left open across lines."""
    masked_lines = mask(text).split("\n")
    result: list[str] = []
    opened: list[str] = []
    braces = 0
    verbatim = ""
    for line, masked in zip(text.split("\n"), masked_lines, strict=True):
        if verbatim:
            result.append(line)
            if f"\\end{{{verbatim}}}" in masked:
                opened.pop()
                verbatim = ""
            continue
        content = line.strip(" \t")
        visible = masked.strip(" \t")
        if not content:
            if result and result[-1]:
                result.append("")
            continue
        leading = _leading_closers(visible, opened)
        depth = _depth(opened[: len(opened) - leading]) + max(braces - _leading_braces(visible), 0)
        if opened and opened[-1] in LIST_ENVIRONMENTS and not leading and _ITEM.match(visible):
            depth -= 1
        result.append(unit * max(depth, 0) + _trim_end(line.lstrip(" \t")))
        for kind, name in _BOUNDARY.findall(masked):
            if kind == "begin":
                opened.append(name)
                if name in VERBATIM_ENVIRONMENTS and f"\\end{{{name}}}" not in masked:
                    verbatim = name
            elif name in opened:
                while opened.pop() != name:
                    continue
        braces = max(braces + _brace_balance(masked), 0)
    while len(result) > 1 and not result[-1] and not result[-2]:
        result.pop()
    return "\n".join(result)


def _depth(opened: list[str]) -> int:
    """Count one level per environment and one more inside each list, for the text of items."""
    return sum(
        (name not in FLAT_ENVIRONMENTS) + (name in LIST_ENVIRONMENTS) for name in opened
    )


def _leading_closers(visible: str, opened: list[str]) -> int:
    """Return how many environments the line closes before it has any other content."""
    count = 0
    position = 0
    while match := _BOUNDARY.match(visible, position):
        if match[1] != "end" or match[2] not in opened:
            break
        count += 1
        position = match.end()
    return min(count, len(opened))


def _leading_braces(visible: str) -> int:
    return len(visible) - len(visible.lstrip("}])"))


def _brace_balance(masked: str) -> int:
    marks = [match[0] for match in _BRACES.finditer(masked)]
    return marks.count("{") - marks.count("}")


def _trim_end(line: str) -> str:
    """Remove spaces at the end; ``\\ `` keeps its space, which is a command of its own."""
    trimmed = line.rstrip(" \t")
    backslashes = len(trimmed) - len(trimmed.rstrip("\\"))
    return trimmed + " " if backslashes % 2 and len(trimmed) < len(line) else trimmed


def align_columns(block: str) -> str:
    """Return the rows of a table or matrix with their ``&`` in columns.

    Rows that do not hold ``&``, such as ``\\hline``, stay as they are. A row with a comment, a
    line break inside a cell or verbatim material is also left alone, because moving it could
    change its meaning.
    """
    lines = block.split("\n")
    rows: dict[int, tuple[list[str], str]] = {}
    for number, (line, masked) in enumerate(zip(lines, mask(block).split("\n"), strict=True)):
        if "&" not in masked or masked.rstrip() != line.rstrip():
            continue
        ending = _ROW_END.search(line)
        body = line[: ending.start()] if ending else line
        cells = _split_cells(body)
        if len(cells) > 1:
            rows[number] = [cell.strip() for cell in cells], ending[1] if ending else ""
    if not rows:
        return block
    widths: list[int] = []
    for cells, _ in rows.values():
        for column, cell in enumerate(cells):
            if column == len(widths):
                widths.append(0)
            widths[column] = max(widths[column], len(cell))
    for number, (cells, ending) in rows.items():
        indent = lines[number][: len(lines[number]) - len(lines[number].lstrip(" \t"))]
        padded = [cell.ljust(widths[column]) for column, cell in enumerate(cells)]
        lines[number] = (indent + " & ".join(padded) + (" " + ending if ending else "")).rstrip(" ")
    return "\n".join(lines)


def _split_cells(row: str) -> list[str]:
    """Split at each ``&`` that is not escaped nor inside braces."""
    cells: list[str] = []
    depth = start = position = 0
    while position < len(row):
        character = row[position]
        if character == "\\":
            position += 2
            continue
        if character in "{}":
            depth += 1 if character == "{" else -1
        elif character == "&" and depth == 0:
            cells.append(row[start:position])
            start = position + 1
        position += 1
    cells.append(row[start:])
    return cells
