"""Tests for the link between the PDF and the source, with data written by pdfTeX."""

from __future__ import annotations

import gzip
from pathlib import Path

import pytest

from vulpetex.errors import SyncTexError
from vulpetex.synctex import SyncTex, refine

DATA = """SyncTeX Version:1
Input:1:{folder}/./main.tex
Input:2:/usr/share/texlive/texmf-dist/tex/latex/base/article.cls
Output:pdf
Magnification:1000
Unit:1
X Offset:0
Y Offset:0
Content:
!326
{{1
[1,7:4736286,46220574:26673152,41484288,0
[1,7:8799518,46220574:22609920,40435712,0
[1,7:8799518,44254494:22609920,36044800,0
(1,4:8799518,8865054:22609920,455111,0
h1,3:8799518,8865054:983040,0,0
x1,3:11162458,8865054
g1,3:11380911,8865054
x1,3:15822804,8865054
k1,4:31409438,8865054:15586634
g1,4:31409438,8865054
)
(1,5:8799518,11032290:22609920,655359,0
(1,5:8799518,11032290:1592523,608173,0
x1,5:9330359,11032290
)
x1,5:13648630,11032290
k1,5:31409438,11032290:17760808
)
(1,7:8799518,12467709:22609920,455111,127431
x1,7:11149717,12467709
x1,6:14284530,12467709
g1,6:14502983,12467709
x1,6:19708265,12467709
k1,7:31409438,12467709:11701173
)
]
]
]
!1306
}}1
Postamble:
Count:47
"""


@pytest.fixture
def pdf(tmp_path: Path) -> Path:
    (tmp_path / "main.tex").write_text("x")
    path = tmp_path / "main.pdf"
    path.write_bytes(b"%PDF")
    data = DATA.format(folder=tmp_path.as_posix()).encode()
    (tmp_path / "main.synctex.gz").write_bytes(gzip.compress(data))
    return path


def test_a_line_is_located_on_its_page(pdf: Path) -> None:
    synctex = SyncTex.load(pdf, pdf.parent)
    first = synctex.locate(pdf.parent / "main.tex", 3)
    second = synctex.locate(pdf.parent / "main.tex", 6)
    assert [box.page for box in first + second] == [1, 1]
    assert first[0].y < second[0].y
    assert first[0].x == pytest.approx(8799518 / 65536 * 72 / 72.27, abs=0.5)


def test_a_line_without_text_gives_the_nearest_one(pdf: Path) -> None:
    synctex = SyncTex.load(pdf, pdf.parent)
    assert synctex.locate(pdf.parent / "main.tex", 2) == synctex.locate(pdf.parent / "main.tex", 3)
    assert synctex.locate(pdf.parent / "other.tex", 3) == []


def test_a_point_returns_to_the_line_that_made_it(pdf: Path) -> None:
    synctex = SyncTex.load(pdf, pdf.parent)
    for line in (3, 5):
        box = synctex.locate(pdf.parent / "main.tex", line)[0]
        found = synctex.source_at(box.page, box.x + 40, box.y + box.height / 2)
        assert found == (pdf.parent / "main.tex", line)
    assert synctex.source_at(99, 10, 10) is None


def test_missing_and_damaged_data_are_reported(tmp_path: Path) -> None:
    pdf = tmp_path / "main.pdf"
    with pytest.raises(SyncTexError, match="Compile the document"):
        SyncTex.load(pdf, tmp_path)
    (tmp_path / "main.synctex.gz").write_bytes(b"not a gzip file")
    with pytest.raises(SyncTexError, match="damaged"):
        SyncTex.load(pdf, tmp_path)


@pytest.mark.parametrize(
    ("words", "offset", "place"),
    [
        ("the quick fox jumps", 10, (2, 14)),
        ("over a lazy dog", 7, (3, 7)),
        ("nothing alike", 3, (2, 0)),
    ],
)
def test_the_word_clicked_is_looked_up_in_the_source(
    words: str, offset: int, place: tuple[int, int]
) -> None:
    lines = ["", "Before.", "the \\emph{quick} fox jumps", "over a lazy dog", ""]
    line, column = refine(lines, 3, words, offset)
    assert line == place[0] + 1
    assert abs(column - place[1]) <= 6


@pytest.mark.parametrize(
    "written",
    [
        b"C:/Users/Jos\xe9/a\xe7\xe3o/./cap\xc3\xadtulos/um.tex",
        "./capítulos/um.tex".encode(),
        "capítulos/um.tex".encode(),
        "capítulos/um.tex".encode("cp1252"),
    ],
)
def test_names_in_the_encoding_of_the_system(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, written: bytes
) -> None:
    monkeypatch.setattr("locale.getencoding", lambda: "cp1252")
    data = DATA.format(folder="@").encode().replace(b"@/./main.tex", written)
    links = SyncTex(data, tmp_path)
    assert links.locate(tmp_path / "capítulos" / "um.tex", 5)
