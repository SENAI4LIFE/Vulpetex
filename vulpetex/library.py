"""The list of projects shown on the start page: pins, tags and when each was last opened.

The list only points at folders. Removing a project from it never touches the files, and a
project whose folder is missing stays listed, because it may be on a drive that is not connected.
"""

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import userdirs
from .index import normalized
from .search import folded
from .settings import read_json, write_json


@dataclass
class LibraryEntry:
    path: str
    opened: float = 0.0
    pinned: bool = False
    tags: list[str] = field(default_factory=list)

    @property
    def folder(self) -> Path:
        return Path(self.path)

    @property
    def name(self) -> str:
        return self.folder.name or self.path

    @property
    def exists(self) -> bool:
        return self.folder.is_dir()


def library_path() -> Path:
    return userdirs.config_dir() / "projects.json"


def clean_tags(tags: Iterable[str]) -> list[str]:
    """Return the tags without spaces around them, repetitions or empty ones, sorted."""
    unique = {tag.strip().casefold(): tag.strip() for tag in tags if tag.strip()}
    return [unique[key] for key in sorted(unique)]


class Library:
    """Reads the file before each change, so two open windows do not erase each other's work."""

    def __init__(self) -> None:
        self.entries: list[LibraryEntry] = []
        self.reload()

    def reload(self) -> None:
        stored = read_json(library_path())
        self.entries = []
        for item in stored if isinstance(stored, list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                continue
            opened, tags = item.get("opened"), item.get("tags")
            self.entries.append(
                LibraryEntry(
                    item["path"],
                    float(opened) if isinstance(opened, int | float) else 0.0,
                    item.get("pinned") is True,
                    clean_tags(tag for tag in tags if isinstance(tag, str))
                    if isinstance(tags, list)
                    else [],
                )
            )

    def _save(self) -> None:
        write_json(library_path(), [asdict(entry) for entry in self.entries])

    def find(self, folder: Path) -> LibraryEntry | None:
        wanted = normalized(folder)
        return next((entry for entry in self.entries if normalized(entry.folder) == wanted), None)

    def opened(self, folder: Path) -> None:
        """Record that ``folder`` was opened now, adding it when it is new."""
        self.reload()
        entry = self.find(folder)
        if entry is None:
            entry = LibraryEntry(str(normalized(folder)))
            self.entries.append(entry)
        entry.opened = time.time()
        self._save()

    def update(
        self, folder: Path, *, pinned: bool | None = None, tags: list[str] | None = None
    ) -> None:
        self.reload()
        entry = self.find(folder)
        if entry is None:
            return
        if pinned is not None:
            entry.pinned = pinned
        if tags is not None:
            entry.tags = clean_tags(tags)
        self._save()

    def forget(self, folder: Path) -> None:
        """Remove ``folder`` from the list; its files stay where they are."""
        self.reload()
        wanted = normalized(folder)
        self.entries = [item for item in self.entries if normalized(item.folder) != wanted]
        self._save()

    def search(self, text: str = "", tag: str = "") -> list[LibraryEntry]:
        """Return the matching projects: pinned first, then the most recently opened."""
        words = folded(text).split()
        found = [
            entry
            for entry in self.entries
            if (not tag or tag in entry.tags)
            and all(word in folded(f"{entry.path} {' '.join(entry.tags)}") for word in words)
        ]
        return sorted(found, key=lambda entry: (not entry.pinned, -entry.opened))

    def tags(self) -> list[str]:
        return clean_tags(tag for entry in self.entries for tag in entry.tags)
