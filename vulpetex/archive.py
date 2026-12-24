"""Exporting a project to ZIP and importing one, for example from Overleaf.

An archive is untrusted input. Before anything is written, every name is checked: absolute
paths, drive letters, ``..`` and links are refused, and so is an archive whose content is too
large. Sizes are counted while extracting as well, because the sizes an archive declares can lie.
"""

from __future__ import annotations

import lzma
import os
import stat
import zipfile
import zlib
from pathlib import Path, PurePosixPath, PureWindowsPath

from .errors import ArchiveError
from .i18n import tr
from .project import SKIPPED_FOLDERS, Project

MAX_ENTRIES = 20_000
MAX_TOTAL_BYTES = 2_000_000_000
CHUNK_BYTES = 1 << 20
DAMAGED = (EOFError, lzma.LZMAError, zlib.error, zipfile.BadZipFile)


def export_project(project: Project, target: Path, extra: tuple[Path, ...] = ()) -> int:
    """Write the sources of ``project`` to ``target`` and return how many files it holds.

    Generated files, hidden files and the output folder stay out. ``extra`` adds files such as
    the PDF at the top of the archive. An unfinished archive is never left behind.
    """
    temporary = target.with_name(target.name + ".part")
    count = 0
    try:
        with zipfile.ZipFile(
            temporary, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False
        ) as archive:
            for path in project.files(all_of_them=True):
                if path in (target, temporary):
                    continue
                archive.write(path, path.relative_to(project.folder).as_posix())
                count += 1
            for path in extra:
                archive.write(path, path.name)
                count += 1
        os.replace(temporary, target)
    except (OSError, ValueError, zipfile.LargeZipFile) as error:
        temporary.unlink(missing_ok=True)
        reason = getattr(error, "strerror", None) or str(error)
        raise ArchiveError(tr("Could not write the ZIP file: {reason}", reason=reason)) from error
    return count


def import_project(source: Path, folder: Path) -> Path:
    """Extract ``source`` into the new folder ``folder`` and return that folder.

    When everything in the archive sits in a single folder, that level is dropped.
    """
    if folder.exists():
        raise ArchiveError(tr("“{name}” already exists.", name=folder.name))
    try:
        with zipfile.ZipFile(source) as archive:
            members = _checked_members(archive)
            folder.mkdir(parents=True)
            complete = False
            try:
                _extract(archive, members, folder)
                complete = True
            finally:
                if not complete:
                    _remove_tree(folder)
    except (*DAMAGED, OSError, RuntimeError, NotImplementedError) as error:
        raise ArchiveError(tr("Could not read the ZIP file: {reason}", reason=error)) from error
    return folder


def _checked_members(archive: zipfile.ZipFile) -> list[tuple[zipfile.ZipInfo, PurePosixPath]]:
    """Return the files to extract with their safe relative paths."""
    infos = archive.infolist()
    if len(infos) > MAX_ENTRIES or sum(info.file_size for info in infos) > MAX_TOTAL_BYTES:
        raise ArchiveError(tr("The ZIP file is too large to import."))
    members = []
    for info in infos:
        name = info.filename.replace("\\", "/")
        windows = PureWindowsPath(name)
        if name.startswith("/") or windows.drive or ".." in windows.parts or "\0" in name:
            raise ArchiveError(tr("The ZIP file has an unsafe path: {name}", name=info.filename))
        path = PurePosixPath(name)
        if info.is_dir() or not path.parts or path.parts[0] == "__MACOSX":
            continue
        if any(part in SKIPPED_FOLDERS for part in path.parts):
            continue
        if stat.S_ISLNK(info.external_attr >> 16):
            raise ArchiveError(tr("The ZIP file has an unsafe path: {name}", name=info.filename))
        members.append((info, path))
    if not members:
        raise ArchiveError(tr("The ZIP file is empty."))
    tops = {path.parts[0] for _, path in members}
    if len(tops) == 1 and all(len(path.parts) > 1 for _, path in members):
        members = [(info, path.relative_to(path.parts[0])) for info, path in members]
    return members


def _extract(
    archive: zipfile.ZipFile, members: list[tuple[zipfile.ZipInfo, PurePosixPath]], folder: Path
) -> None:
    remaining = MAX_TOTAL_BYTES
    for info, path in members:
        target = folder.joinpath(*path.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(info) as reader, target.open("xb") as writer:
            while chunk := reader.read(CHUNK_BYTES):
                remaining -= len(chunk)
                if remaining < 0:
                    raise ArchiveError(tr("The ZIP file is too large to import."))
                writer.write(chunk)


def _remove_tree(folder: Path) -> None:
    """Remove a folder this module has just created, after a failed import."""
    for current, folders, names in os.walk(folder, topdown=False):
        for name in names:
            Path(current, name).unlink(missing_ok=True)
        for name in folders:
            Path(current, name).rmdir()
    folder.rmdir()
