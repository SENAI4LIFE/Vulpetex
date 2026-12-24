"""Copies of unsaved text, so that a crash or a power cut loses at most a few seconds of work.

Each modified file has one copy in the data folder, named after a digest of its path. The copy
is removed when the file is saved or closed, so a copy found when a file is opened means that the
program did not end normally.
"""

from __future__ import annotations

import contextlib
import hashlib
import time
from dataclasses import dataclass
from pathlib import Path

from . import userdirs
from .index import normalized
from .settings import read_json, write_json


@dataclass(frozen=True)
class Copy:
    path: Path
    text: str
    saved: float


def _place(path: Path) -> Path:
    digest = hashlib.sha256(str(normalized(path)).encode("utf-8", "surrogatepass")).hexdigest()
    return userdirs.data_dir() / "recovery" / f"{digest[:32]}.json"


def keep(path: Path, text: str) -> None:
    """Store ``text`` as the unsaved content of ``path``; raises ``DocumentError`` on failure."""
    write_json(_place(path), {"path": str(normalized(path)), "text": text, "saved": time.time()})


def discard(path: Path) -> None:
    with contextlib.suppress(OSError):
        _place(path).unlink(missing_ok=True)


def find(path: Path) -> Copy | None:
    """Return the copy of ``path`` left by a session that did not end normally."""
    place = _place(path)
    if not place.is_file():
        return None
    stored = read_json(place)
    if not isinstance(stored, dict):
        return None
    text, saved = stored.get("text"), stored.get("saved")
    if stored.get("path") != str(normalized(path)) or not isinstance(text, str):
        return None
    return Copy(normalized(path), text, float(saved) if isinstance(saved, (int, float)) else 0.0)
