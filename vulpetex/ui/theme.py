"""Colors, style sheet and icons of the light and the dark theme.

Text colors keep a contrast of at least 4.5:1 with their background, which the tests check. Icons
are drawn with the current text color, so one set serves both themes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QIcon,
    QImage,
    QImageReader,
    QPainter,
    QPalette,
    QPixmap,
)
from PySide6.QtPdf import QPdfDocument
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

ASSETS = Path(__file__).parent.parent / "assets"
CODE_FONTS = (
    "Cascadia Mono",
    "JetBrains Mono",
    "Consolas",
    "DejaVu Sans Mono",
    "Noto Sans Mono",
    "Liberation Mono",
    "Ubuntu Mono",
)
_ICON_SIZES = (16, 20, 24, 32, 48, 64)


@dataclass(frozen=True)
class Theme:
    """``surface`` is behind text being edited and ``window`` behind everything else."""

    is_dark: bool
    window: str
    surface: str
    raised: str
    hover: str
    border: str
    text: str
    muted: str
    disabled: str
    accent: str
    on_accent: str
    selection: str
    current_line: str
    match: str
    error: str
    warning: str
    success: str
    command: str
    heading: str
    environment: str
    reference: str
    math: str
    comment: str


LIGHT = Theme(
    is_dark=False,
    window="#F6F4F1",
    surface="#FFFFFF",
    raised="#FFFFFF",
    hover="#EAE5DE",
    border="#DCD6CD",
    text="#26221E",
    muted="#6B645C",
    disabled="#A8A097",
    accent="#C2410C",
    on_accent="#FFFFFF",
    selection="#FAD9C6",
    current_line="#F8F5F1",
    match="#FFE58A",
    error="#C22B2B",
    warning="#8F5A00",
    success="#23754A",
    command="#A93A0B",
    heading="#7A1F4B",
    environment="#6B3FA0",
    reference="#1F6B4F",
    math="#1C5F8A",
    comment="#766D64",
)
DARK = Theme(
    is_dark=True,
    window="#1E1B18",
    surface="#171513",
    raised="#292521",
    hover="#322D28",
    border="#3A352F",
    text="#E8E3DC",
    muted="#A69C91",
    disabled="#6E665E",
    accent="#FF8A4C",
    on_accent="#1E1B18",
    selection="#5C3A26",
    current_line="#201D1A",
    match="#6B5512",
    error="#FF7B72",
    warning="#E3B341",
    success="#6CC48E",
    command="#FF9C66",
    heading="#F59AC0",
    environment="#C4A5F5",
    reference="#7FCFA4",
    math="#7DBFEA",
    comment="#958B80",
)

_active = LIGHT


def current() -> Theme:
    return _active


def choose(name: str) -> Theme:
    """Return the theme for the setting ``name``; ``system`` follows the operating system."""
    if name in ("light", "dark"):
        return DARK if name == "dark" else LIGHT
    scheme = QApplication.styleHints().colorScheme()
    return DARK if scheme == Qt.ColorScheme.Dark else LIGHT


def apply(theme: Theme) -> None:
    """Make ``theme`` the active one for the whole application."""
    global _active
    _active = theme
    _pixmaps.cache_clear()
    app = QApplication.instance()
    app.setStyle("Fusion")
    app.setPalette(_palette(theme))
    app.setStyleSheet(_style_sheet(theme))


def _palette(theme: Theme) -> QPalette:
    palette = QPalette()
    role = QPalette.ColorRole
    colors = {
        role.Window: theme.window,
        role.WindowText: theme.text,
        role.Base: theme.surface,
        role.AlternateBase: theme.current_line,
        role.Text: theme.text,
        role.Button: theme.window,
        role.ButtonText: theme.text,
        role.BrightText: theme.error,
        role.ToolTipBase: theme.raised,
        role.ToolTipText: theme.text,
        role.PlaceholderText: theme.muted,
        role.Highlight: theme.selection,
        role.HighlightedText: theme.text,
        role.Link: theme.accent,
        role.LinkVisited: theme.accent,
        role.Accent: theme.accent,
        role.Light: theme.raised,
        role.Midlight: theme.hover,
        role.Mid: theme.border,
        role.Dark: theme.border,
        role.Shadow: theme.border,
    }
    for key, color in colors.items():
        palette.setColor(key, QColor(color))
    for key in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, key, QColor(theme.disabled))
    return palette


def _style_sheet(theme: Theme) -> str:
    return f"""
QToolTip {{ color: {theme.text}; background: {theme.raised}; border: 1px solid {theme.border};
  padding: 4px 6px; }}
QMainWindow::separator {{ width: 1px; height: 1px; background: {theme.border}; }}
QSplitter::handle {{ background: {theme.border}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}
QSplitter::handle:hover {{ background: {theme.accent}; }}

QMenuBar {{ background: {theme.window}; border: none; padding: 1px 4px; }}
QMenuBar::item {{ padding: 4px 9px; border-radius: 4px; background: transparent; }}
QMenuBar::item:selected {{ background: {theme.hover}; }}
QMenu {{ background: {theme.raised}; border: 1px solid {theme.border}; padding: 4px; }}
QMenu::item {{ padding: 5px 28px 5px 10px; border-radius: 4px; }}
QMenu::item:selected {{ background: {theme.hover}; }}
QMenu::item:disabled {{ color: {theme.disabled}; }}
QMenu::separator {{ height: 1px; background: {theme.border}; margin: 4px 6px; }}
QMenu::icon {{ padding-left: 8px; }}

QToolBar {{ background: {theme.window}; border: none; border-bottom: 1px solid {theme.border};
  spacing: 2px; padding: 3px 6px; }}
QToolBar::separator {{ background: {theme.border}; width: 1px; margin: 5px 5px; }}
QToolButton {{ border: none; border-radius: 5px; padding: 5px; background: transparent; }}
QToolButton:hover {{ background: {theme.hover}; }}
QToolButton:pressed, QToolButton:checked {{ background: {theme.selection}; }}
QToolButton[popupMode="1"] {{ padding-right: 15px; }}
QToolButton::menu-button {{ border: none; width: 14px; }}
QToolButton::menu-indicator {{ image: none; }}
QToolButton#primary {{ background: {theme.accent}; color: {theme.on_accent}; font-weight: 600;
  padding: 5px 12px; }}
QToolButton#primary:hover {{ background: {theme.command}; }}
QToolButton#primary:disabled {{ background: {theme.hover}; color: {theme.disabled}; }}

QToolButton#close {{ padding: 2px; margin-left: 2px; }}

QToolButton#template {{ background: {theme.raised}; border: 1px solid {theme.border};
  border-radius: 8px; padding: 12px 6px; }}
QToolButton#template:hover, QToolButton#template:focus {{ border-color: {theme.accent}; }}

QPushButton {{ background: {theme.raised}; border: 1px solid {theme.border}; border-radius: 5px;
  padding: 5px 14px; min-height: 18px; }}
QPushButton:hover {{ background: {theme.hover}; }}
QPushButton:focus {{ border-color: {theme.accent}; }}
QPushButton:default {{ background: {theme.accent}; border-color: {theme.accent};
  color: {theme.on_accent}; }}
QPushButton:default:hover {{ background: {theme.command}; }}
QPushButton:disabled {{ background: {theme.hover}; border-color: {theme.border};
  color: {theme.disabled}; }}

QLineEdit, QComboBox, QSpinBox, QTextEdit, QPlainTextEdit#field {{ background: {theme.surface};
  border: 1px solid {theme.border}; border-radius: 5px; padding: 4px 6px;
  selection-background-color: {theme.selection}; selection-color: {theme.text}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QTextEdit:focus, QPlainTextEdit#field:focus {{
  border-color: {theme.accent}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QSpinBox::up-button, QSpinBox::down-button {{ border: none; width: 22px; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid {theme.muted};
  border-radius: 4px; background: {theme.surface}; }}
QCheckBox::indicator:checked {{ background: {theme.accent}; border-color: {theme.accent}; }}
QCheckBox::indicator:focus {{ border-color: {theme.accent}; }}
QProgressBar {{ background: {theme.border}; border: none; border-radius: 3px; min-height: 6px;
  max-height: 6px; }}
QProgressBar::chunk {{ background: {theme.accent}; border-radius: 3px; }}
QSlider::groove:horizontal {{ background: {theme.border}; height: 4px; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {theme.accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {theme.accent}; width: 14px; height: 14px;
  margin: -5px 0; border-radius: 7px; }}
QComboBox QAbstractItemView {{ background: {theme.raised}; border: 1px solid {theme.border};
  selection-background-color: {theme.hover}; selection-color: {theme.text}; outline: none; }}

QTabBar {{ background: {theme.window}; qproperty-drawBase: 0; }}
QTabBar::tab {{ background: transparent; color: {theme.muted}; padding: 7px 12px;
  border: none; border-bottom: 2px solid transparent; }}
QTabBar::tab:hover {{ color: {theme.text}; background: {theme.hover}; }}
QTabBar::tab:selected {{ color: {theme.text}; border-bottom: 2px solid {theme.accent}; }}
QTabWidget::pane {{ border: none; }}

QTreeView, QListView, QTableView {{ background: {theme.surface}; border: none; outline: none;
  selection-background-color: {theme.selection}; selection-color: {theme.text}; }}
QTreeView::item, QListView::item {{ padding: 3px 2px; }}
QTreeView::item:hover, QListView::item:hover {{ background: {theme.hover}; }}
QTreeView::item:selected, QListView::item:selected {{ background: {theme.selection};
  color: {theme.text}; }}
QTreeView#side, QListView#side {{ background: {theme.window}; }}
QHeaderView::section {{ background: {theme.window}; color: {theme.muted}; border: none;
  border-bottom: 1px solid {theme.border}; padding: 4px 6px; }}
QTableView {{ gridline-color: {theme.border}; }}
QTableCornerButton::section {{ background: {theme.window}; border: none;
  border-bottom: 1px solid {theme.border}; }}
QAbstractScrollArea::corner {{ background: transparent; border: none; }}

QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle {{ background: {theme.border}; border-radius: 4px; margin: 2px; }}
QScrollBar::handle:vertical {{ min-height: 28px; }}
QScrollBar::handle:horizontal {{ min-width: 28px; }}
QScrollBar::handle:hover {{ background: {theme.disabled}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QStatusBar {{ background: {theme.window}; color: {theme.muted};
  border-top: 1px solid {theme.border}; }}
QStatusBar::item {{ border: none; }}
QStatusBar QToolButton {{ color: {theme.muted}; padding: 2px 7px; border-radius: 4px; }}
QStatusBar QLabel {{ color: {theme.muted}; padding: 0 4px; }}

QLabel#muted {{ color: {theme.muted}; }}
QLabel#title {{ font-weight: 600; }}
QLabel#caption {{ color: {theme.muted}; font-weight: 600; }}
QLabel#error {{ color: {theme.error}; }}
QFrame#line {{ background: {theme.border}; }}
QFrame#notice {{ background: {theme.raised}; border-bottom: 1px solid {theme.border}; }}
QGroupBox {{ border: none; margin-top: 18px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 0; }}
"""


@cache
def _shapes() -> dict[str, str]:
    return json.loads((ASSETS / "icons.json").read_text("utf-8"))


@cache
def _pixmaps(name: str, color: str) -> QIcon:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        f"{_shapes()[name]}</svg>"
    )
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    icon = QIcon()
    for size in _ICON_SIZES:
        pixmap = QPixmap(QSize(size, size))
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter, QRectF(0, 0, size, size))
        painter.end()
        icon.addPixmap(pixmap)
    return icon


def icon(name: str, color: str = "") -> QIcon:
    """Return a Lucide icon in ``color``, by default the text color of the theme.

    Icons are kept between calls, so a widget that shows one must ask again when the theme
    changes.
    """
    return _pixmaps(name, color or _active.text)


def app_icon() -> QIcon:
    renderer = QSvgRenderer(str(ASSETS / "icon.svg"))
    result = QIcon()
    for size in (*_ICON_SIZES, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter, QRectF(0, 0, size, size))
        painter.end()
        result.addPixmap(pixmap)
    return result


def preview(path: Path, size: QSize) -> QPixmap | None:
    """Return a small version of an image or of the first page of a PDF, when Qt reads it."""
    if path.suffix.lower() == ".pdf":
        document = QPdfDocument()
        document.load(str(path))
        if not document.pageCount():
            return None
        area = document.pagePointSize(0).toSize().scaled(size, Qt.AspectRatioMode.KeepAspectRatio)
        page = QImage(area, QImage.Format.Format_ARGB32)
        page.fill(Qt.GlobalColor.white)
        painter = QPainter(page)
        painter.drawImage(0, 0, document.render(0, area))
        painter.end()
        document.close()
        return QPixmap.fromImage(page)
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    actual = reader.size()
    if actual.isValid() and (actual.width() > size.width() or actual.height() > size.height()):
        reader.setScaledSize(actual.scaled(size, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    return None if image.isNull() else QPixmap.fromImage(image)


def code_font(family: str, size: int) -> QFont:
    """Return the font of the editor; an empty ``family`` picks the best one installed."""
    installed = set(QFontDatabase.families())
    chosen = next((name for name in (family, *CODE_FONTS) if name in installed), "")
    font = QFont(chosen) if chosen else QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSize(size)
    return font
