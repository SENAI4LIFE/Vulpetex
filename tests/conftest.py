"""Shared fixtures. Every test runs with its own settings folder and without a display."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from vulpetex import i18n


@pytest.fixture(autouse=True)
def home(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep settings, recovery copies and the project list away from the real ones."""
    folder = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("VULPETEX_HOME", str(folder))
    return folder


@pytest.fixture(autouse=True)
def english() -> Iterator[None]:
    i18n.set_language("en")
    yield
    i18n.set_language("en")


@pytest.fixture(scope="session")
def qapp() -> object:
    """Return the only application object Qt accepts in a process."""
    widgets = pytest.importorskip("PySide6.QtWidgets")
    from vulpetex.ui import theme

    app = widgets.QApplication.instance() or widgets.QApplication([])
    theme.apply(theme.LIGHT)
    return app


@pytest.fixture(scope="session")
def pdf_bytes() -> Callable[..., bytes]:
    """Return a function that writes a small PDF: one text per page, 20 lines per text at most.

    ``links`` places a link over the first line of the first page, to an address or a page.
    """

    def build(pages: list[str], link: str | int | None = None) -> bytes:
        count = len(pages)
        font = 3 + 2 * count
        kids = " ".join(f"{3 + 2 * n} 0 R" for n in range(count))
        objects = ["<< /Type /Catalog /Pages 2 0 R >>"]
        objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {count} >>")
        for number, text in enumerate(pages):
            annotation = ""
            if link is not None and not number:
                target = (
                    f"/A << /S /URI /URI ({link}) >>"
                    if isinstance(link, str)
                    else f"/Dest [{3 + 2 * link} 0 R /XYZ 0 700 0]"
                )
                annotation = (
                    "/Annots [<< /Type /Annot /Subtype /Link /Border [0 0 0] "
                    f"/Rect [72 715 300 735] {target} >>]"
                )
            objects.append(
                "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 {font} 0 R >> >> "
                f"/Contents {4 + 2 * number} 0 R {annotation} >>"
            )
            lines = " ".join(f"({line}) Tj 0 -20 Td" for line in text.split("\n"))
            stream = f"BT /F1 14 Tf 72 720 Td {lines} ET"
            objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
        data, places = b"%PDF-1.4\n", []
        for number, content in enumerate(objects, 1):
            places.append(len(data))
            data += f"{number} 0 obj\n{content}\nendobj\n".encode("latin-1")
        table = "".join(f"{place:010d} 00000 n \n" for place in places)
        start = len(data)
        size = len(objects) + 1
        trailer = f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n"
        return data + f"xref\n0 {size}\n0000000000 65535 f \n{table}{trailer}".encode("latin-1")

    return build


@pytest.fixture
def wait(qapp: object) -> Callable[..., None]:
    """Return a function that runs the event loop until a condition holds."""
    from PySide6.QtTest import QTest

    def until(condition: Callable[[], object], timeout: int = 8000) -> None:
        for _ in range(timeout // 10):
            if condition():
                return
            QTest.qWait(10)
        raise AssertionError("the condition did not hold in time")

    return until
