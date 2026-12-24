"""Reading and writing text files without changing what the user did not edit.

Encoding, byte order mark and line endings found when a file is read are written back when it
is saved. In memory every line ends with ``\\n``.

Encoding is decided in this order: byte order mark, strict UTF-8, the encoding the document
declares (``% !TEX encoding`` or ``inputenc``), Windows-1252. UTF-8 comes before the declaration
because a valid multi-byte UTF-8 sequence is almost never intended as Latin text, while wrong
declarations are common.

Saving is atomic: the text goes to a temporary file in the same folder that then replaces the
original, so a crash or a full disk leaves the previous version intact. When the replacement is
not possible (folder not writable, or the file held open by another program on Windows) the file
is overwritten in place.
"""

from __future__ import annotations

import codecs
import contextlib
import os
import re
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .errors import DocumentError
from .i18n import tr

MAX_BYTES = 20_000_000
REPLACE_ATTEMPTS = 4
REPLACE_DELAY_SECONDS = 0.05

_BOMS = (
    (codecs.BOM_UTF8, "utf-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
)
_DECLARATIONS = (
    re.compile(rb"^[ \t]*%[ \t]*!T[eE]X[ \t]+encoding[ \t]*=[ \t]*([\w. -]+)", re.MULTILINE),
    re.compile(rb"^[^%\n]*\\usepackage\[([\w-]+)\]\{inputenc\}", re.MULTILINE),
)
_ENCODING_NAMES = {
    "latin1": "cp1252",
    "iso latin 1": "cp1252",
    "isolatin1": "cp1252",
    "iso-8859-1": "cp1252",
    "ansinew": "cp1252",
    "cp1252": "cp1252",
    "windows-1252": "cp1252",
    "latin9": "iso8859-15",
    "iso-8859-15": "iso8859-15",
    "latin2": "iso8859-2",
    "applemac": "mac-roman",
    "macosroman": "mac-roman",
    "cp1250": "cp1250",
    "cp1251": "cp1251",
    "cp850": "cp850",
    "koi8-r": "koi8-r",
}


@dataclass(frozen=True)
class TextFormat:
    """How a text is stored on disk."""

    encoding: str = "utf-8"
    bom: bool = False
    newline: str = "\n"

    @property
    def label(self) -> str:
        """Name shown in the status bar, such as ``UTF-8`` or ``CP1252``."""
        return self.encoding.upper() + (" BOM" if self.bom else "")


def _declared_encoding(data: bytes) -> str | None:
    head = data[:8192]
    for pattern in _DECLARATIONS:
        match = pattern.search(head)
        if match:
            name = match.group(1).decode("ascii", "replace").strip().lower()
            if name in _ENCODING_NAMES:
                return _ENCODING_NAMES[name]
    return None


def _dominant_newline(text: str) -> str:
    windows = text.count("\r\n")
    unix = text.count("\n") - windows
    old_mac = text.count("\r") - windows
    if old_mac > max(windows, unix):
        return "\r"
    return "\r\n" if windows > unix else "\n"


def decode(data: bytes) -> tuple[str, TextFormat]:
    """Return the text in ``data`` with ``\\n`` line ends, and how it was stored.

    Raises ``DocumentError`` for binary content.
    """
    encoding, bom = "", False
    for mark, name in _BOMS:
        if data.startswith(mark):
            data, encoding, bom = data[len(mark) :], name, True
            break
    if not bom and b"\0" in data:
        raise DocumentError(tr("This is not a text file."))
    if not encoding:
        try:
            text = data.decode("utf-8")
            encoding = "utf-8"
        except UnicodeDecodeError:
            encoding = _declared_encoding(data) or "cp1252"
            text = _decode_single_byte(data, encoding)
            if text is None:
                encoding = "latin-1"
                text = data.decode(encoding)
    else:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError as error:
            raise DocumentError(tr("The file is damaged: invalid text encoding.")) from error
    newline = _dominant_newline(text)
    return text.replace("\r\n", "\n").replace("\r", "\n"), TextFormat(encoding, bom, newline)


def _decode_single_byte(data: bytes, encoding: str) -> str | None:
    """Decode ``data``, or return ``None`` when it uses a byte the encoding leaves undefined."""
    try:
        return data.decode(encoding)
    except UnicodeDecodeError:
        return None


def encode(text: str, form: TextFormat) -> bytes:
    """Return the bytes that store ``text`` in ``form``.

    Raises ``DocumentError`` naming the first character the encoding cannot represent.
    """
    try:
        data = text.replace("\n", form.newline).encode(form.encoding)
    except UnicodeEncodeError as error:
        line = text.count("\n", 0, error.start) + 1
        raise DocumentError(
            tr(
                "The character “{character}” on line {line} does not exist in {encoding}.",
                character=error.object[error.start],
                line=line,
                encoding=form.label,
            )
        ) from error
    if form.bom:
        data = next(mark for mark, name in _BOMS if name == form.encoding) + data
    return data


def read_text(path: Path) -> tuple[str, TextFormat]:
    """Read ``path``; raises ``DocumentError`` when it cannot be read, is not text or is huge."""
    try:
        if path.stat().st_size > MAX_BYTES:
            raise DocumentError(tr("The file is too large to edit: {name}", name=path.name))
        data = path.read_bytes()
    except OSError as error:
        raise DocumentError(
            tr("Could not read {name}: {reason}", name=path.name, reason=error.strerror or error)
        ) from error
    return decode(data)


def write_text(path: Path, text: str, form: TextFormat | None = None) -> None:
    """Write ``text`` to ``path`` atomically; raises ``DocumentError`` on failure."""
    write_bytes(path, encode(text, form or TextFormat()))


def write_bytes(path: Path, data: bytes) -> None:
    """Replace the content of ``path`` with ``data``, following symbolic links."""
    target = Path(os.path.realpath(path))
    try:
        if not _replace(target, data):
            target.write_bytes(data)
    except OSError as error:
        raise DocumentError(
            tr("Could not save {name}: {reason}", name=path.name, reason=error.strerror or error)
        ) from error


def _replace(target: Path, data: bytes) -> bool:
    """Swap in a temporary file with ``data``; return ``False`` when that is not possible.

    A full disk is not a reason to fall back: writing in place would destroy the old content.
    """
    try:
        descriptor, name = tempfile.mkstemp(prefix=".vulpetex-", suffix=".tmp", dir=target.parent)
    except PermissionError:
        return False
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        _copy_mode(target, temporary)
        for attempt in range(REPLACE_ATTEMPTS):
            try:
                os.replace(temporary, target)
                return True
            except PermissionError:
                if attempt + 1 < REPLACE_ATTEMPTS:
                    time.sleep(REPLACE_DELAY_SECONDS)
        return False
    finally:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()


def _copy_mode(source: Path, copy: Path) -> None:
    """Give ``copy`` the permissions of ``source``, or the usual ones for a new file.

    Temporary files are created private to the user; without this step every saved document
    would silently lose its group and other permissions.
    """
    if os.name != "posix":
        return
    try:
        mode = stat.S_IMODE(source.stat().st_mode)
    except FileNotFoundError:
        mask = os.umask(0)
        os.umask(mask)
        mode = 0o666 & ~mask
    copy.chmod(mode)
