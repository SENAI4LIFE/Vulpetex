"""Tests for reading and saving text without changing how it is stored."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from vulpetex import textfile
from vulpetex.errors import DocumentError
from vulpetex.textfile import TextFormat, decode, encode, read_text, write_text


@pytest.mark.parametrize(
    ("data", "text", "form"),
    [
        (b"", "", TextFormat()),
        ("ação\n".encode(), "ação\n", TextFormat()),
        (b"\xef\xbb\xbfa\r\nb", "a\nb", TextFormat("utf-8", True, "\r\n")),
        ("ação".encode("utf-16"), "ação", TextFormat("utf-16-le", True)),
        ("ação".encode("cp1252"), "ação", TextFormat("cp1252")),
        (b"% !TEX encoding = latin2\n\xb1", "% !TEX encoding = latin2\ną", TextFormat("iso8859-2")),
        (
            b"\\usepackage[applemac]{inputenc}\n\x8e",
            "\\usepackage[applemac]{inputenc}\né",
            TextFormat("mac-roman"),
        ),
        ("\\usepackage[latin1]{inputenc}ã".encode(), "\\usepackage[latin1]{inputenc}ã", TextFormat()),
    ],
)
def test_the_storage_of_a_text_is_recognised(data: bytes, text: str, form: TextFormat) -> None:
    assert decode(data) == (text, form)
    assert encode(text, form) == data


@pytest.mark.parametrize("data", [b"\x89PNG\r\n\x1a\n\x00\x00", bytes(range(32)) * 4])
def test_binary_content_is_refused(data: bytes) -> None:
    with pytest.raises(DocumentError):
        decode(data)


def test_a_character_outside_the_encoding_is_named() -> None:
    with pytest.raises(DocumentError, match="“→” on line 2 does not exist in CP1252"):
        encode("a\n→", TextFormat("cp1252"))


def test_the_dominant_line_end_is_kept(tmp_path: Path) -> None:
    path = tmp_path / "a.tex"
    path.write_bytes(b"one\r\ntwo\r\nthree\n")
    text, form = read_text(path)
    assert text == "one\ntwo\nthree\n"
    write_text(path, text + "four", form)
    assert path.read_bytes() == b"one\r\ntwo\r\nthree\r\nfour"


def test_saving_leaves_no_temporary_file(tmp_path: Path) -> None:
    path = tmp_path / "a.tex"
    write_text(path, "first")
    write_text(path, "second")
    assert path.read_text("utf-8") == "second"
    assert os.listdir(tmp_path) == ["a.tex"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no permission bits or free links")
def test_saving_keeps_the_mode_and_follows_links(tmp_path: Path) -> None:
    target, link = tmp_path / "real.tex", tmp_path / "link.tex"
    target.write_text("old")
    target.chmod(0o640)
    link.symlink_to(target)
    write_text(link, "new")
    assert link.is_symlink()
    assert target.read_text() == "new"
    assert target.stat().st_mode & 0o777 == 0o640


def test_a_file_that_cannot_be_replaced_is_overwritten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "a.tex"
    path.write_text("old")

    def refuse(*_: object) -> None:
        raise PermissionError(13, "in use")

    monkeypatch.setattr(textfile.os, "replace", refuse)
    monkeypatch.setattr(textfile, "REPLACE_DELAY_SECONDS", 0)
    write_text(path, "new")
    assert path.read_text() == "new"
    assert os.listdir(tmp_path) == ["a.tex"]


def test_failures_name_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(DocumentError, match=r"missing\.tex"):
        read_text(tmp_path / "missing.tex")
    with pytest.raises(DocumentError, match=r"x\.tex"):
        write_text(tmp_path / "no folder" / "x.tex", "")
    (tmp_path / "big.csv").write_bytes(b"x" * 20)
    monkeypatch.setattr(textfile, "MAX_BYTES", 10)
    with pytest.raises(DocumentError, match=r"too large to edit: big\.csv"):
        read_text(tmp_path / "big.csv")
