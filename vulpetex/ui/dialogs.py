"""The dialogs of the program. Each one returns values and changes nothing by itself."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import QSize, QStandardPaths, Qt, QUrl
from PySide6.QtGui import QFontDatabase, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__, bibtex, spelling
from ..build import ENGINES, output_directory
from ..errors import BuildError, ProjectError
from ..i18n import LANGUAGES, language, tr
from ..index import GRAPHICS_SUFFIXES
from ..project import Project, ProjectSettings, check_name
from ..search import folded
from ..settings import FONT_SIZES, TAB_WIDTHS, Settings
from ..tables import parse_cells, table_source
from ..templates import Template
from ..toolchain import Toolchain
from . import desktop, theme
from .widgets import CheckBox, ComboBox, SpinBox, button, label

HOMEPAGE = "https://github.com/SENAI4LIFE/Vulpetex"
COMPILATION_PAGE = 2


def slug(text: str) -> str:
    """Return ``text`` as a short name for a label: plain letters, digits and hyphens."""
    return "-".join(re.findall(r"[a-z0-9]+", folded(text))[:5])


class _Dialog(QDialog):
    """A dialog with a body, a line for errors and the buttons."""

    def __init__(self, parent: QWidget, title: str, accept: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.body = QVBoxLayout()
        self.error = label("", "error", wraps=True)
        self.error.hide()
        self.buttons = QDialogButtonBox()
        self.accept_button = self.buttons.addButton(accept, QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(12)
        layout.addLayout(self.body, 1)
        layout.addWidget(self.error)
        layout.addWidget(self.buttons)
        # Only a button that is already in the dialog is its default again after another was used.
        self.accept_button.setDefault(True)

    def check(self) -> str:
        """Return what prevents the dialog from being accepted, or an empty string."""
        return ""

    def accept(self) -> None:
        problem = self.check()
        self.error.setText(problem)
        self.error.setVisible(bool(problem))
        if not problem:
            super().accept()


def _form(layout: QVBoxLayout) -> QFormLayout:
    form = QFormLayout()
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
    form.setHorizontalSpacing(14)
    form.setVerticalSpacing(9)
    layout.addLayout(form)
    return form


def _choice(options: Sequence[tuple[str, object]], current: object) -> ComboBox:
    """Return a list of options, given as text and value, with ``current`` selected."""
    result = ComboBox()
    for text, value in options:
        result.addItem(text, value)
    result.setCurrentIndex(max(result.findData(current), 0))
    return result


def _is_code_font(family: str) -> bool:
    return QFontDatabase.isFixedPitch(family) and QFontDatabase.isSmoothlyScalable(family)


def _with_button(field: QWidget, action: QWidget) -> QWidget:
    holder = QWidget()
    row = QHBoxLayout(holder)
    row.setContentsMargins(0, 0, 0, 0)
    row.addWidget(field, 1)
    row.addWidget(action)
    return holder


class NewProjectDialog(_Dialog):
    def __init__(
        self, parent: QWidget, templates: list[Template], chosen: Template, author: str, base: str
    ) -> None:
        super().__init__(parent, tr("New document"), tr("Create"))
        self.setMinimumWidth(520)
        form = _form(self.body)
        self.template = ComboBox()
        for template in templates:
            self.template.addItem(template.name, template)
        self.template.setCurrentIndex(
            next((n for n, item in enumerate(templates) if item.folder == chosen.folder), 0)
        )
        self.template.currentIndexChanged.connect(self._template_changed)
        self.description = label("", "muted", wraps=True)
        self.title = QLineEdit()
        self.title.textChanged.connect(self._suggest_name)
        self.author = QLineEdit(author)
        self.language = _choice([(name, code) for code, name in LANGUAGES.items()], language())
        self.name = QLineEdit()
        self.name.textEdited.connect(self._name_edited)
        documents = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        self.base = QLineEdit(base or documents)
        form.addRow(tr("Template"), self.template)
        form.addRow("", self.description)
        form.addRow(tr("Title"), self.title)
        form.addRow(tr("Author"), self.author)
        form.addRow(tr("Language of the text"), self.language)
        form.addRow(tr("Folder name"), self.name)
        browse = button("folder-open", tr("Choose the folder"), self._browse)
        form.addRow(tr("Create in"), _with_button(self.base, browse))
        self._has_own_name = False
        self._template_changed()
        self.title.setFocus()

    def _template_changed(self) -> None:
        template: Template = self.template.currentData()
        self.description.setText(template.description)
        if template.languages:
            self.language.setCurrentIndex(self.language.findData(template.languages[0]))
        self.language.setEnabled(not template.languages)

    def _suggest_name(self, title: str) -> None:
        if not self._has_own_name:
            self.name.setText(slug(title))

    def _name_edited(self, text: str) -> None:
        self._has_own_name = bool(text)

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("Create in"), self.base.text())
        if folder:
            self.base.setText(folder)

    def folder(self) -> Path:
        return Path(self.base.text().strip()) / self.name.text().strip()

    def check(self) -> str:
        try:
            check_name(self.name.text())
        except ProjectError as error:
            return str(error)
        if not Path(self.base.text().strip()).is_absolute():
            return tr("Choose the folder where the document will be created.")
        if self.folder().exists():
            return tr("“{name}” already exists.", name=self.folder().name)
        return ""


class SettingsDialog(_Dialog):
    """Edits a copy of the personal settings; ``apply_to`` writes the choices."""

    def __init__(self, parent: QWidget, personal: Settings, toolchain: Toolchain) -> None:
        super().__init__(parent, tr("Settings"), tr("Save"))
        self.setMinimumSize(560, 430)
        self._personal = personal
        self.tabs = QTabWidget()
        self.body.addWidget(self.tabs)
        self._add_general(personal)
        self._add_editor(personal)
        self._add_build(personal, toolchain)
        self._add_spelling(personal)

    def _page(self, title: str) -> QFormLayout:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(4, 14, 4, 4)
        form = _form(column)
        column.addStretch(1)
        self.tabs.addTab(page, title)
        return form

    def _add_general(self, personal: Settings) -> None:
        form = self._page(tr("General"))
        system = (tr("Same as the system"), "")
        self.language = _choice(
            [system, *((name, code) for code, name in LANGUAGES.items())], personal.language
        )
        self.theme = _choice(
            [
                (tr("Same as the system"), "system"),
                (tr("Light"), "light"),
                (tr("Dark"), "dark"),
            ],
            personal.theme,
        )
        self.author = QLineEdit(personal.author)
        self.reopen = CheckBox(tr("Open the last project when the program starts"), personal.reopen_last_project)
        form.addRow(tr("Language"), self.language)
        form.addRow("", label(tr("Changes when the program is opened again."), "muted"))
        form.addRow(tr("Theme"), self.theme)
        form.addRow(tr("Author of new documents"), self.author)
        form.addRow("", self.reopen)

    def _add_editor(self, personal: Settings) -> None:
        form = self._page(tr("Editor"))
        families = [(name, name) for name in QFontDatabase.families() if _is_code_font(name)]
        self.font_family = _choice([(tr("Automatic"), ""), *families], personal.font_family)
        self.font_size = SpinBox(FONT_SIZES.start, FONT_SIZES.stop - 1, personal.font_size)
        self.tab_width = SpinBox(TAB_WIDTHS.start, TAB_WIDTHS.stop - 1, personal.tab_width)
        self.word_wrap = CheckBox(tr("Wrap long lines"), personal.word_wrap)
        self.auto_close = CheckBox(tr("Close brackets and $ automatically"), personal.auto_close)
        self.smart_quotes = CheckBox(tr("Write ``…'' when the \" key is pressed"), personal.smart_quotes)
        form.addRow(tr("Font"), self.font_family)
        form.addRow(tr("Size"), self.font_size)
        form.addRow(tr("Spaces per indentation level"), self.tab_width)
        for option in (self.word_wrap, self.auto_close, self.smart_quotes):
            form.addRow("", option)

    def _add_build(self, personal: Settings, toolchain: Toolchain) -> None:
        form = self._page(tr("Compilation"))
        self.engine = _choice([(name, code) for code, name in ENGINES.items()], personal.engine)
        self.tex_folder = QLineEdit(personal.tex_folder)
        self.tex_folder.setPlaceholderText(tr("Found automatically"))
        browse = button("folder-open", tr("Choose the folder"), self._browse_tex)
        self.output = QLineEdit(personal.output_folder)
        self.output.setPlaceholderText(tr("Beside the sources"))
        self.on_save = CheckBox(tr("Compile when a file is saved"), personal.compile_on == "save")
        self.latexmk = CheckBox(tr("Use latexmk (needs Perl)"), personal.use_latexmk)
        self.packages = CheckBox(
            tr("Install the LaTeX packages that are missing"), personal.install_packages
        )
        found = toolchain.name or tr("No TeX distribution was found.")
        form.addRow(tr("Default compiler"), self.engine)
        form.addRow(tr("TeX folder"), _with_button(self.tex_folder, browse))
        form.addRow("", label(tr("In use: {name}", name=found), "muted", wraps=True))
        form.addRow(tr("Output folder"), self.output)
        for option in (self.on_save, self.packages, self.latexmk):
            form.addRow("", option)

    def _add_spelling(self, personal: Settings) -> None:
        form = self._page(tr("Spelling"))
        self.spelling = CheckBox(tr("Check the spelling while typing"), personal.spelling)
        installed = sorted(spelling.available())
        options = [(tr("Same as the document"), ()), *((code, (code,)) for code in installed)]
        options.append((" + ".join(installed), tuple(installed)))
        self.dictionaries = ComboBox()
        for text, codes in options:
            self.dictionaries.addItem(text, list(codes))
        chosen = [list(codes) for _, codes in options]
        current = [code for code in personal.spelling_languages if code in installed]
        self.dictionaries.setCurrentIndex(chosen.index(current) if current in chosen else 0)
        self.words = QPlainTextEdit("\n".join(personal.personal_words))
        self.words.setObjectName("field")
        self.words.setMinimumHeight(140)
        form.addRow("", self.spelling)
        form.addRow(tr("Dictionary"), self.dictionaries)
        form.addRow(tr("My words, one per line"), self.words)

    def _browse_tex(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("TeX folder"), self.tex_folder.text())
        if folder:
            self.tex_folder.setText(folder)

    def check(self) -> str:
        folder = self.tex_folder.text().strip()
        if folder and not Path(folder).is_dir():
            return tr("The folder does not exist: {path}", path=folder)
        try:
            output_directory(Path.cwd() / "main.tex", self.output.text().strip())
        except BuildError as error:
            return str(error)
        return ""

    def apply_to(self, personal: Settings) -> None:
        personal.language = self.language.currentData()
        personal.theme = self.theme.currentData()
        personal.author = self.author.text().strip()
        personal.reopen_last_project = self.reopen.isChecked()
        personal.font_family = self.font_family.currentData()
        personal.font_size = self.font_size.value()
        personal.tab_width = self.tab_width.value()
        personal.word_wrap = self.word_wrap.isChecked()
        personal.auto_close = self.auto_close.isChecked()
        personal.smart_quotes = self.smart_quotes.isChecked()
        personal.engine = self.engine.currentData()
        personal.tex_folder = self.tex_folder.text().strip()
        personal.output_folder = self.output.text().strip()
        personal.compile_on = "save" if self.on_save.isChecked() else "manual"
        personal.use_latexmk = self.latexmk.isChecked()
        personal.install_packages = self.packages.isChecked()
        personal.spelling = self.spelling.isChecked()
        personal.spelling_languages = list(self.dictionaries.currentData())
        words = (word.strip() for word in self.words.toPlainText().splitlines())
        personal.personal_words = sorted({word for word in words if word})


class ProjectDialog(_Dialog):
    """How one project is compiled. ``trusted`` is stored on this computer, not in the project."""

    def __init__(
        self, parent: QWidget, project: Project, candidates: list[Path], *, trusted: bool
    ) -> None:
        super().__init__(parent, tr("Project settings"), tr("Save"))
        self.setMinimumWidth(500)
        self._project = project
        stored = project.settings
        automatic = (tr("Automatic"), "")
        form = _form(self.body)
        names = [project.relative(path) for path in candidates]
        if stored.main and stored.main not in names:
            names.append(stored.main)
        self.main = _choice([automatic, *((name, name) for name in names)], stored.main)
        self.engine = _choice(
            [automatic, *((name, code) for code, name in ENGINES.items())], stored.engine
        )
        self.output = QLineEdit(project.output)
        self.output.setPlaceholderText(tr("Beside the sources"))
        self.latexmk = _choice(
            [(tr("Same as in the settings"), None), (tr("Yes"), True), (tr("No"), False)],
            stored.latexmk,
        )
        self.trusted = CheckBox(tr("Let this project run other programs while it compiles"), trusted)
        form.addRow(tr("Main file"), self.main)
        form.addRow(tr("Compiler"), self.engine)
        form.addRow(tr("Output folder"), self.output)
        form.addRow(tr("Use latexmk"), self.latexmk)
        form.addRow("", self.trusted)
        warning = tr(
            "LuaLaTeX and packages such as minted need this permission (shell escape). A document "
            "that has it can run any program on this computer, so give it only to files you trust."
        )
        form.addRow("", label(warning, "muted", wraps=True))

    def check(self) -> str:
        try:
            output_directory(self._project.folder / "main.tex", self.output.text().strip())
        except BuildError as error:
            return str(error)
        return ""

    def values(self) -> ProjectSettings:
        output = self.output.text().strip()
        keeps_default = self._project.settings.output is None and output == self._project.output
        return ProjectSettings(
            main=self.main.currentData(),
            engine=self.engine.currentData(),
            output=None if keeps_default else output,
            latexmk=self.latexmk.currentData(),
        )


class TableDialog(_Dialog):
    """A grid to type or paste cells; ``source`` returns the LaTeX table."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent, tr("Insert table"), tr("Insert"))
        self.resize(640, 480)
        sizes = QHBoxLayout()
        self.rows, self.columns = SpinBox(1, 200, 4), SpinBox(1, 200, 3)
        for field, name in ((self.rows, tr("Rows")), (self.columns, tr("Columns"))):
            field.setAccessibleName(name)
            field.valueChanged.connect(self._resize)
            sizes.addWidget(label(name))
            sizes.addWidget(field)
        sizes.addStretch(1)
        paste = QPushButton(tr("Paste cells"))
        paste.setToolTip(tr("Accepts cells copied from a spreadsheet and CSV text"))
        paste.clicked.connect(self.paste)
        sizes.addWidget(paste)
        self.body.addLayout(sizes)
        self.grid = QTableWidget(4, 3)
        self.grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.grid.horizontalHeader().sectionClicked.connect(self._turn_alignment)
        self.grid.verticalHeader().setDefaultSectionSize(28)
        self.grid.horizontalHeader().setToolTip(tr("Click to change the alignment of the column"))
        QShortcut(QKeySequence.StandardKey.Paste, self.grid, self.paste)
        self.body.addWidget(self.grid, 1)
        form = _form(self.body)
        self.caption, self.name = QLineEdit(), QLineEdit()
        self.caption.textChanged.connect(lambda text: self.name.setText(f"tab:{slug(text)}" if text else ""))
        form.addRow(tr("Caption"), self.caption)
        form.addRow(tr("Label"), self.name)
        options = QHBoxLayout()
        self.header = CheckBox(tr("The first row is the header"), True)
        self.booktabs = CheckBox(tr("Professional rules (booktabs)"), True)
        options.addWidget(self.header)
        options.addWidget(self.booktabs)
        options.addStretch(1)
        self.body.addLayout(options)
        self._alignment = "lll"
        self._show_alignment()

    def _resize(self) -> None:
        self.grid.setRowCount(self.rows.value())
        self.grid.setColumnCount(self.columns.value())
        self._alignment = (self._alignment + "l" * self.columns.value())[: self.columns.value()]
        self._show_alignment()

    def _turn_alignment(self, column: int) -> None:
        following = {"l": "c", "c": "r", "r": "l"}[self._alignment[column]]
        self._alignment = self._alignment[:column] + following + self._alignment[column + 1 :]
        self._show_alignment()

    def _show_alignment(self) -> None:
        names = {"l": tr("Left"), "c": tr("Center"), "r": tr("Right")}
        self.grid.setHorizontalHeaderLabels([names[letter] for letter in self._alignment])

    def paste(self) -> None:
        """Fill the grid with the clipboard; columns of numbers are aligned to the right."""
        self.fill(parse_cells(QGuiApplication.clipboard().text()))

    def fill(self, cells: list[list[str]]) -> None:
        if not cells:
            return
        self.rows.setValue(len(cells))
        self.columns.setValue(len(cells[0]))
        cells = [row[: self.columns.maximum()] for row in cells[: self.rows.maximum()]]
        for row, values in enumerate(cells):
            for column, text in enumerate(values):
                self.grid.setItem(row, column, QTableWidgetItem(text))
        self._alignment = "".join(
            "r" if _is_numeric([row[column] for row in cells[1:]]) else "l"
            for column in range(len(cells[0]))
        )
        self._show_alignment()

    def source(self) -> str:
        rows = [
            [
                item.text() if (item := self.grid.item(row, column)) else ""
                for column in range(self.grid.columnCount())
            ]
            for row in range(self.grid.rowCount())
        ]
        return table_source(
            rows,
            self._alignment,
            caption=self.caption.text().strip(),
            label=self.name.text().strip(),
            has_header=self.header.isChecked(),
            uses_booktabs=self.booktabs.isChecked(),
        )


def _is_numeric(values: list[str]) -> bool:
    filled = [value for value in values if value]
    return bool(filled) and all(re.fullmatch(r"[-+−]?[\d.,\s]+%?", value) for value in filled)


class FigureDialog(_Dialog):
    """``images`` maps the text LaTeX needs to the file; ``add`` copies one from elsewhere."""

    def __init__(
        self,
        parent: QWidget,
        images: dict[str, Path],
        add: Callable[[Path], tuple[str, Path] | None],
        chosen: str = "",
    ) -> None:
        super().__init__(parent, tr("Insert figure"), tr("Insert"))
        self.setMinimumWidth(480)
        self._images = dict(images)
        self._add = add
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(190)
        self.body.addWidget(self.preview, 1)
        form = _form(self.body)
        self.file = ComboBox()
        self.file.addItems(list(images))
        self.file.setCurrentIndex(max(self.file.findText(chosen), 0) if images else -1)
        self.file.currentTextChanged.connect(self._show_preview)
        browse = button("folder-open", tr("Choose an image from the computer"), self._browse)
        self.width = QSlider(Qt.Orientation.Horizontal)
        self.width.setRange(10, 100)
        self.width.setSingleStep(5)
        self.width.setValue(80)
        self.width_text = label("80%")
        self.width_text.setMinimumWidth(40)
        self.width.valueChanged.connect(lambda value: self.width_text.setText(f"{value}%"))
        self.caption, self.name = QLineEdit(), QLineEdit()
        self.caption.textChanged.connect(lambda text: self.name.setText(f"fig:{slug(text)}" if text else ""))
        form.addRow(tr("Image"), _with_button(self.file, browse))
        form.addRow(tr("Width of the text"), _with_button(self.width, self.width_text))
        form.addRow(tr("Caption"), self.caption)
        form.addRow(tr("Label"), self.name)
        self._show_preview(self.file.currentText())

    def _browse(self) -> None:
        patterns = " ".join(f"*{suffix}" for suffix in GRAPHICS_SUFFIXES)
        name, _ = QFileDialog.getOpenFileName(
            self, tr("Choose an image from the computer"), "", f"{tr('Images')} ({patterns})"
        )
        added = self._add(Path(name)) if name else None
        if added:
            text, path = added
            self._images[text] = path
            if self.file.findText(text) < 0:
                self.file.addItem(text)
            self.file.setCurrentText(text)

    def _show_preview(self, name: str) -> None:
        path = self._images.get(name)
        pixmap = theme.preview(path, QSize(420, 200)) if path else None
        if pixmap is None or pixmap.isNull():
            self.preview.setText(tr("No preview") if path else tr("No image in the project yet."))
        else:
            self.preview.setPixmap(pixmap)

    def check(self) -> str:
        return "" if self.file.currentText() else tr("Choose an image.")

    def source(self) -> str:
        width = self.width.value()
        size = "\\linewidth" if width == 100 else f"{width / 100:g}\\linewidth"
        lines = [
            "\\begin{figure}[htbp]",
            "\t\\centering",
            f"\t\\includegraphics[width={size}]{{{self.file.currentText()}}}",
        ]
        if self.caption.text().strip():
            lines.append(f"\t\\caption{{{self.caption.text().strip()}}}")
        if self.name.text().strip():
            lines.append(f"\t\\label{{{self.name.text().strip()}}}")
        return "\n".join([*lines, "\\end{figure}"])


class EntryDialog(_Dialog):
    """A reference, new or existing. ``taken`` are the keys already in use."""

    def __init__(
        self, parent: QWidget, taken: Sequence[str], entry: bibtex.Entry | None = None
    ) -> None:
        title = tr("Edit reference") if entry else tr("Add a reference")
        super().__init__(parent, title, tr("Save") if entry else tr("Add"))
        self.setMinimumWidth(540)
        self._taken = [key for key in taken if entry is None or key != entry.key]
        self._values: dict[str, str] = {}
        self._has_own_key = entry is not None
        self.fields: dict[str, QLineEdit] = {}
        names = {
            "article": tr("Journal article"),
            "book": tr("Book"),
            "inproceedings": tr("Conference paper"),
            "incollection": tr("Book chapter"),
            "mastersthesis": tr("Master's thesis"),
            "phdthesis": tr("Doctoral thesis"),
            "techreport": tr("Technical report"),
            "misc": tr("Web page or other"),
        }
        head = _form(self.body)
        self.kind = _choice([(names[kind], kind) for kind in bibtex.ENTRY_FIELDS], "article")
        paste = QPushButton(tr("Paste BibTeX"))
        paste.setToolTip(tr("Fills the fields with an entry copied from a site"))
        paste.clicked.connect(self.paste)
        head.addRow(tr("Type"), _with_button(self.kind, paste))
        self.key = QLineEdit()
        self.key.textEdited.connect(self._key_edited)
        head.addRow(tr("Key"), self.key)
        self._form_holder = QWidget()
        self.body.addWidget(self._form_holder)
        self.body.addStretch(1)
        self.kind.currentIndexChanged.connect(self._build_fields)
        self._build_fields()
        if entry is not None:
            self.fill(entry)

    def _build_fields(self) -> None:
        """Show the fields of the chosen type, keeping what was already typed."""
        self._keep_values()
        required, optional = self._expected()
        holder = QWidget()
        form = _form(layout := QVBoxLayout(holder))
        layout.setContentsMargins(0, 0, 0, 0)
        names = _field_names()
        self.fields = {}
        for name in (*required, *optional):
            field = QLineEdit(self._values.get(name, ""))
            field.textChanged.connect(self._suggest_key)
            self.fields[name] = field
            form.addRow(names.get(name, name) + (" *" if name in required else ""), field)
        self.fields["author"].setPlaceholderText(tr("Silva, Ana and Souza, Pedro"))
        self.body.replaceWidget(self._form_holder, holder)
        self._form_holder.deleteLater()
        self._form_holder = holder

    def _expected(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Return the required and the optional fields; other types require only a title."""
        found = bibtex.ENTRY_FIELDS.get(self.kind.currentData())
        if found is not None:
            return found
        required, optional = bibtex.ENTRY_FIELDS["misc"]
        return ("title",), tuple(name for name in (*required, *optional) if name != "title")

    def _keep_values(self) -> None:
        self._values.update({name: field.text() for name, field in self.fields.items()})

    def _key_edited(self, text: str) -> None:
        self._has_own_key = bool(text)

    def _suggest_key(self) -> None:
        if not self._has_own_key:
            values = [self.fields[name].text() for name in ("author", "year", "title")]
            self.key.setText(bibtex.suggest_key(*values, self._taken) if any(values) else "")

    def paste(self) -> None:
        found = bibtex.parse(QGuiApplication.clipboard().text()).entries
        if not found:
            self.error.setText(tr("The clipboard does not have a BibTeX entry."))
            self.error.show()
            return
        self.error.hide()
        self.fill(found[0])

    def fill(self, entry: bibtex.Entry) -> None:
        """Show ``entry``; fields without a place in the dialog are kept as they are."""
        self.fields = {}
        self._values = dict(entry.fields)
        self.kind.blockSignals(True)
        if self.kind.findData(entry.kind) < 0:
            self.kind.addItem(entry.kind, entry.kind)
        self.kind.setCurrentIndex(self.kind.findData(entry.kind))
        self.kind.blockSignals(False)
        self._build_fields()
        self.key.setText(entry.key)
        self._has_own_key = True

    def check(self) -> str:
        key = self.key.text().strip()
        if not bibtex.is_valid_key(key):
            return tr("The key needs letters or digits and cannot have spaces, commas or braces.")
        if key.lower() in (other.lower() for other in self._taken):
            return tr("“{name}” already exists.", name=key)
        self._keep_values()
        values = {**self._values, "year": self._values.get("year") or self._values.get("date", "")}
        names = _field_names()
        missing = [
            names.get(name, name)
            for name in self._expected()[0]
            if not values.get(name, "").strip()
        ]
        return tr("Fill in: {fields}", fields=", ".join(missing)) if missing else ""

    def source(self) -> str:
        self._keep_values()
        values = {name: value.strip() for name, value in self._values.items()}
        return bibtex.format_entry(self.kind.currentData(), self.key.text().strip(), values)


def _field_names() -> dict[str, str]:
    return {
        "author": tr("Authors"),
        "title": tr("Title"),
        "journal": tr("Journal"),
        "year": tr("Year"),
        "volume": tr("Volume"),
        "number": tr("Number"),
        "pages": tr("Pages"),
        "publisher": tr("Publisher"),
        "address": tr("City"),
        "edition": tr("Edition"),
        "booktitle": tr("Book or event"),
        "editor": tr("Editors"),
        "school": tr("School"),
        "institution": tr("Institution"),
        "howpublished": tr("How it was published"),
        "note": tr("Note"),
        "url": "URL",
        "doi": "DOI",
        "isbn": "ISBN",
    }


class AboutDialog(QDialog):
    def __init__(self, parent: QWidget, toolchain: Toolchain) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("About Vulpetex"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 18)
        layout.setSpacing(8)
        logo = QLabel()
        logo.setPixmap(theme.app_icon().pixmap(QSize(72, 72)))
        layout.addWidget(logo, alignment=Qt.AlignmentFlag.AlignHCenter)
        name = label(f"Vulpetex {__version__}", "title")
        layout.addWidget(name, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(label(tr("Writes, compiles and organizes LaTeX documents.")))
        layout.addWidget(label(toolchain.name or tr("No TeX distribution was found."), "muted"))
        link = QLabel(f'<a href="{HOMEPAGE}">{HOMEPAGE}</a>')
        link.linkActivated.connect(lambda address: desktop.open_url(QUrl(address)))
        layout.addWidget(link)
        credits = tr(
            "MIT license. Uses Qt (LGPL 3), Lucide icons (ISC), the VERO dictionary "
            "(LGPL 3 or MPL) and the SCOWL dictionary."
        )
        layout.addWidget(label(credits, "muted", wraps=True))
        buttons = QDialogButtonBox()
        buttons.addButton(tr("Close"), QDialogButtonBox.ButtonRole.RejectRole).setDefault(True)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class StatisticsDialog(QDialog):
    """A list of names and values about the document."""

    def __init__(self, parent: QWidget, rows: Sequence[tuple[str, str]]) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Statistics"))
        self.setMinimumWidth(360)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 14)
        form = _form(layout)
        for name, value in rows:
            shown = label(value)
            shown.setAlignment(Qt.AlignmentFlag.AlignRight)
            form.addRow(label(name, "muted"), shown)
        buttons = QDialogButtonBox()
        buttons.addButton(tr("Close"), QDialogButtonBox.ButtonRole.RejectRole).setDefault(True)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
