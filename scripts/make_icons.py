"""Write the PNG and ICO icons in ``assets/`` from the SVG master of the program.

Run it after changing ``vulpetex/assets/icon.svg``: ``python scripts/make_icons.py``.
"""

from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parent.parent
MASTER = ROOT / "vulpetex" / "assets" / "icon.svg"
SIZES = (16, 24, 32, 48, 64, 128, 256)


def png(renderer: QSvgRenderer, size: int) -> bytes:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return buffer.data().data()


def ico(images: dict[int, bytes]) -> bytes:
    """Return an icon file; a size of 256 is written as 0, as the format asks."""
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    entries = b""
    for size, data in images.items():
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return header + entries + b"".join(images.values())


def main() -> None:
    renderer = QSvgRenderer(str(MASTER))
    images = {size: png(renderer, size) for size in SIZES}
    folder = ROOT / "assets"
    folder.mkdir(exist_ok=True)
    for size, data in images.items():
        (folder / f"vulpetex-{size}.png").write_bytes(data)
    (folder / "vulpetex.ico").write_bytes(ico(images))


if __name__ == "__main__":
    main()
