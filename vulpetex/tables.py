"""Writing a LaTeX table from cells typed by the user or copied from a spreadsheet."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Sequence

from .formatting import align_columns

_MATH = re.compile(
    r"(^\$[^$]+\$$|(?<!\\)\$(?=\S)(?:[^$\\]|\\.)*(?:[^$\\\s]|\\.)\$(?!\d))"
)
_SPECIAL = re.compile(r"(?<!\\)([&%#_$])")


def parse_cells(text: str) -> list[list[str]]:
    """Return the cells of a text copied from a spreadsheet or of a CSV file.

    A tab separates the cells when there is one, then ``;``, then ``,``. Rows are completed so
    that all of them have the same length. A quotation mark that never closes would make one cell
    of all that follows; when that is too long to be one, the marks are read as plain text.
    """
    lines = re.sub(r"\r\n?", "\n", text).strip("\n")
    if not lines.strip():
        return []
    separator = next((mark for mark in ("\t", ";", ",") if mark in lines), "\t")
    try:
        found = list(csv.reader(io.StringIO(lines), delimiter=separator))
    except csv.Error:
        found = [line.split(separator) for line in lines.split("\n")]
    rows = [[" ".join(cell.split()) for cell in row] for row in found]
    width = max(len(row) for row in rows)
    return [row + [""] * (width - len(row)) for row in rows if any(row)]


def escape_cell(text: str) -> str:
    """Escape ``& % # _ $`` outside formulas, unless they are already escaped.

    Money is told from a formula as Pandoc does: a formula has no space after the first ``$``
    nor before the second one, and no digit after the second one.
    """
    parts = _MATH.split(text.strip())
    return "".join(
        part if number % 2 else _SPECIAL.sub(r"\\\1", part) for number, part in enumerate(parts)
    )


def table_source(
    rows: Sequence[Sequence[str]],
    alignment: str,
    *,
    caption: str = "",
    label: str = "",
    has_header: bool = True,
    uses_booktabs: bool = True,
) -> str:
    """Return a ``table`` environment; a tab character stands for one level of indentation.

    ``alignment`` has one of ``l``, ``c`` or ``r`` per column. Without caption and label only
    the ``tabular`` is written, which is what fits inside other text.
    """
    top, middle, bottom = (
        ("\\toprule", "\\midrule", "\\bottomrule") if uses_booktabs else ("\\hline",) * 3
    )
    cells = [" & ".join(escape_cell(cell) for cell in row) + " \\\\" for row in rows]
    lines = [top, *cells, bottom]
    if has_header and len(cells) > 1:
        lines.insert(2, middle)
    body = align_columns("\n".join(lines))
    tabular = [f"\\begin{{tabular}}{{{alignment}}}", *_indented(body), "\\end{tabular}"]
    if not caption and not label:
        return "\n".join(tabular)
    inner = ["\\centering"]
    if caption:
        inner.append(f"\\caption{{{caption}}}")
    if label:
        inner.append(f"\\label{{{label}}}")
    return "\n".join(
        ["\\begin{table}[htbp]", *_indented("\n".join([*inner, *tabular])), "\\end{table}"]
    )


def _indented(text: str) -> list[str]:
    return ["\t" + line for line in text.split("\n")]
