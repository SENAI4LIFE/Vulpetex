"""The problem record shared by the log reader, the document checks and the Problems panel."""

from __future__ import annotations

import enum
from dataclasses import dataclass
from pathlib import Path


class Severity(enum.IntEnum):
    """Ordered from the most to the least urgent, so sorting puts errors first."""

    ERROR = 0
    WARNING = 1
    LAYOUT = 2


@dataclass(frozen=True)
class Problem:
    """Something to fix, with its place in the source when it is known.

    ``line`` is counted from 1; 0 means unknown. ``detail`` is the raw excerpt of the log and
    ``advice`` explains the usual cause in the interface language.
    """

    severity: Severity
    message: str
    path: Path | None = None
    line: int = 0
    source: str = ""
    detail: str = ""
    advice: str = ""
