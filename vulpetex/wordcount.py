"""Counting the words a reader sees.

The count is an estimate, as in every tool that does not run LaTeX: text produced by macros is
not seen, and formulas count as zero words. The preamble, comments, verbatim material and the
arguments that are names rather than text are left out.
"""

from __future__ import annotations

import re

from .latex import mask, with_accents
from .tokens import NORMAL, prose, scan_line

_BEGIN_DOCUMENT = re.compile(r"\\begin\s*\{document\}")
_END_DOCUMENT = re.compile(r"\\end\s*\{document\}")
_WORD = re.compile(r"\w+(?:[-'’]\w+)*")


def count_words(text: str) -> int:
    """Return the number of words in a LaTeX text, which may be a whole file or a selection."""
    masked = mask(text)
    if opening := _BEGIN_DOCUMENT.search(masked):
        closing = _END_DOCUMENT.search(masked, opening.end())
        text = text[opening.end() : closing.start() if closing else len(text)]
    words, state = 0, NORMAL
    for line in with_accents(text).split("\n"):
        tokens, state = scan_line(line, state)
        words += sum(len(_WORD.findall(piece)) for _, piece in prose(line, tokens))
    return words
