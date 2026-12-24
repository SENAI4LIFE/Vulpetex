"""The main window: menus, toolbar, panels, and the path between the parts."""

from __future__ import annotations

import base64
import binascii
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QLocale, QMimeData, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QDragEnterEvent,
    QDropEvent,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..build import ENGINES, BuildResult, Status
from ..errors import DocumentError, ProjectError, VulpetexError
from ..formatting import align_columns, tidy
from ..i18n import plural, tr
from ..index import GRAPHICS_SUFFIXES
from ..problems import Severity
from ..project import Project, folder_of
from ..refactor import resolve
from ..structure import CITATION_COMMANDS, GRAPHICS_COMMANDS, REFERENCE_COMMANDS
from ..synctex import refine
from ..vocabulary import environment_snippet
from . import desktop, theme
from .dialogs import (
    COMPILATION_PAGE,
    HOMEPAGE,
    AboutDialog,
    ProjectDialog,
    SettingsDialog,
    StatisticsDialog,
)
from .editor import CodeEditor
from .editorarea import EditorArea
from .fileactions import FileActions
from .files import FilesPanel, is_edited
from .insertions import HEADINGS, Insertions
from .messages import OutputPanel, ProblemsPanel
from .outline import OutlinePanel
from .palette import Choice, Palette, action_text, menu_choices
from .pdfpane import PdfPane
from .references import ReferencesPanel
from .searchpanel import SearchPanel
from .startpage import StartPage
from .symbolpanel import SymbolsPanel
from .texdialog import TexDialog
from .widgets import button, confirm, refresh_icons, show_error, shown_name, spacer
from .workspace import Workspace

MESSAGE_MS = 6000


def _dropped(data: QMimeData) -> Path | None:
    """Return the folder or LaTeX file that is being dragged."""
    for url in data.urls():
        path = Path(url.toLocalFile())
        if url.isLocalFile() and (path.is_dir() or path.suffix.lower() == ".tex"):
            return path
    return None


class MainWindow(QMainWindow):
    def __init__(self, workspace: Workspace) -> None:
        super().__init__()
        self.workspace = workspace
        self.setWindowTitle("Vulpetex")
        self.setWindowIcon(theme.app_icon())
        self.setAcceptDrops(True)
        self.area = EditorArea(workspace)
        self.files = FileActions(self, workspace, self.area)
        self.insert = Insertions(self, workspace, self.area, self.files)
        self.start = StartPage(workspace.library)
        self.pdf = PdfPane()
        self.files_panel = FilesPanel()
        self.outline = OutlinePanel()
        self.search_panel = SearchPanel(lambda path: workspace.sources.text(path))
        self.references = ReferencesPanel()
        self.symbols = SymbolsPanel()
        self.problems = ProblemsPanel(
            workspace.describe, shows_layout=workspace.settings.show_layout_problems
        )
        self.output = OutputPanel()
        self._project_actions: list[QAction] = []
        self._icon_names: dict[QAction, str] = {}
        self._waits_for_tools = ""
        self._offers_tex = workspace.settings.offers_tex
        self._compiles_with_tex = False
        self._tex: TexDialog | None = None
        self._build_layout()
        self._build_menus()
        self._build_toolbar()
        self._build_status_bar()
        self._connect_panels()
        self._connect_workspace()
        self._restore_window()
        self._show_start_page()

    def _build_layout(self) -> None:
        self.side = QStackedWidget()
        self.rail = QWidget()
        column = QVBoxLayout(self.rail)
        column.setContentsMargins(5, 8, 5, 8)
        column.setSpacing(4)
        self.rail_buttons: list[QToolButton] = []
        panels = (
            ("files", tr("Files"), self.files_panel),
            ("list-tree", tr("Structure"), self.outline),
            ("search", tr("Search in the project"), self.search_panel),
            ("quote", tr("References"), self.references),
            ("sigma", tr("Symbols"), self.symbols),
        )
        for index, (icon, name, panel) in enumerate(panels):
            self.side.addWidget(panel)
            choice = button(icon, name, checkable=True)
            choice.setIconSize(QSize(20, 20))
            choice.clicked.connect(lambda _checked=False, n=index: self.show_side_panel(n, toggles=True))
            column.addWidget(choice)
            self.rail_buttons.append(choice)
        column.addStretch(1)
        settings = button("settings", tr("Settings"), self.open_settings)
        settings.setIconSize(QSize(20, 20))
        column.addWidget(settings)
        self.bottom = QTabWidget()
        self.bottom.setDocumentMode(True)
        self.bottom.addTab(self.problems, tr("Problems"))
        self.bottom.addTab(self.output, tr("Output"))
        close = button("x", tr("Close"), lambda: self.bottom.hide())
        self.bottom.setCornerWidget(close)
        self.editing = QSplitter(Qt.Orientation.Vertical)
        self.editing.addWidget(self.area)
        self.editing.addWidget(self.bottom)
        self.editing.setStretchFactor(0, 1)
        self.editing.setCollapsible(0, False)
        self.editing.setSizes([560, 190])
        self.columns = QSplitter(Qt.Orientation.Horizontal)
        for item in (self.side, self.editing, self.pdf):
            self.columns.addWidget(item)
        self.columns.setStretchFactor(1, 1)
        self.columns.setStretchFactor(2, 1)
        self.columns.setChildrenCollapsible(False)
        self.columns.setSizes([250, 620, 560])
        self.side.setMinimumWidth(180)
        self.area.setMinimumWidth(320)
        self.pdf.setMinimumWidth(260)
        self.work = QWidget()
        row = QHBoxLayout(self.work)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self.rail)
        row.addWidget(self.columns, 1)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.start)
        self.pages.addWidget(self.work)
        self.setCentralWidget(self.pages)
        self.show_side_panel(0)

    def _action(
        self,
        menu: QMenu,
        text: str,
        run: Callable[[], object],
        keys: str | QKeySequence.StandardKey | tuple[str, ...] = "",
        *,
        icon: str = "",
        needs_project: bool = True,
    ) -> QAction:
        """Add an action to ``menu``; most of them only make sense with a project open."""
        action = QAction(text, self)
        action.triggered.connect(lambda _checked=False: run())
        if isinstance(keys, QKeySequence.StandardKey):
            action.setShortcuts(keys)
        elif isinstance(keys, tuple):
            action.setShortcuts([QKeySequence(key) for key in keys])
        elif keys:
            action.setShortcut(QKeySequence(keys))
        if icon:
            action.setIcon(theme.icon(icon))
            self._icon_names[action] = icon
        if needs_project:
            self._project_actions.append(action)
        menu.addAction(action)
        return action

    def _edit(self, run: Callable[[CodeEditor], object]) -> Callable[[], None]:
        """Return an action that runs on the current editor, if there is one."""

        def act() -> None:
            if editor := self.area.current():
                run(editor)

        return act

    def _build_menus(self) -> None:
        bar = self.menuBar()
        self._build_file_menu(bar.addMenu(tr("&File")))
        self._build_edit_menu(bar.addMenu(tr("&Edit")))
        self._build_insert_menu(bar.addMenu(tr("&Insert")))
        self._build_view_menu(bar.addMenu(tr("&View")))
        self._build_document_menu(bar.addMenu(tr("&Document")))
        self._build_help_menu(bar.addMenu(tr("&Help")))

    def _build_file_menu(self, menu: QMenu) -> None:
        key = QKeySequence.StandardKey
        act = self._action
        act(menu, tr("New document…"), self.files.new_project, "Ctrl+Shift+N", needs_project=False)
        act(menu, tr("Open folder…"), self.files.open_folder, key.Open, needs_project=False)
        act(menu, tr("Import ZIP…"), self.files.import_zip, needs_project=False)
        self.recent = menu.addMenu(tr("Recent projects"))
        self.recent.aboutToShow.connect(self._fill_recent)
        menu.addSeparator()
        act(menu, tr("New file…"), self._new_file, key.New, icon="file-plus")
        self.save_action = act(
            menu, tr("Save"), lambda: self.area.save_current(), key.Save, icon="save"
        )
        act(menu, tr("Save all"), self._save_all, "Ctrl+Shift+S", icon="save-all")
        menu.addSeparator()
        act(menu, tr("Export project to ZIP…"), self.files.export_zip, icon="archive")
        act(menu, tr("Save a copy of the PDF…"), self._export_pdf, icon="download")
        act(menu, tr("Save as template…"), self.files.save_template, icon="layout-template")
        menu.addSeparator()
        act(menu, tr("Close file"), self._close_file, "Ctrl+W")
        act(menu, tr("Close project"), self.close_project)
        act(menu, tr("Quit"), self.close, "Ctrl+Q", needs_project=False)

    def _build_edit_menu(self, menu: QMenu) -> None:
        key = QKeySequence.StandardKey
        act, edit = self._action, self._edit
        self.undo_action = act(
            menu, tr("Undo"), edit(lambda e: e.undo()), key.Undo, icon="undo-2"
        )
        self.redo_action = act(
            menu, tr("Redo"), edit(lambda e: e.redo()), ("Ctrl+Y", "Ctrl+Shift+Z"), icon="redo-2"
        )
        menu.addSeparator()
        act(menu, tr("Find…"), lambda: self._find(replaces=False), key.Find, icon="search")
        act(menu, tr("Replace…"), lambda: self._find(replaces=True), "Ctrl+H", icon="replace")
        act(menu, tr("Find next"), lambda: self.area.find_bar.step(1), "F3")
        act(menu, tr("Find previous"), lambda: self.area.find_bar.step(-1), "Shift+F3")
        act(menu, tr("Search in the project…"), self._find_in_project, "Ctrl+Shift+F")
        act(menu, tr("Go to line…"), self._go_to_line, "Ctrl+G")
        menu.addSeparator()
        act(menu, tr("Comment or uncomment"), edit(lambda e: e.toggle_comment()), "Ctrl+/")
        act(menu, tr("Move line up"), edit(lambda e: e.move_lines(up=True)), "Alt+Up")
        act(menu, tr("Move line down"), edit(lambda e: e.move_lines(up=False)), "Alt+Down")
        act(menu, tr("Duplicate line"), edit(lambda e: e.duplicate_lines()), "Ctrl+Shift+D")
        act(menu, tr("Suggestions"), edit(lambda e: e.offer()), "Ctrl+Space")
        menu.addSeparator()
        act(menu, tr("Tidy the code"), self._tidy, "Ctrl+Shift+I", icon="wand-sparkles")
        act(menu, tr("Align table columns"), self._align)

    def _build_insert_menu(self, menu: QMenu) -> None:
        act, insert = self._action, self.insert
        names = {
            "part": tr("Part"),
            "chapter": tr("Chapter"),
            "section": tr("Section"),
            "subsection": tr("Subsection"),
            "subsubsection": tr("Subsubsection"),
            "paragraph": tr("Paragraph"),
        }
        self.headings = menu.addMenu(tr("Heading"))
        for name in HEADINGS:
            act(self.headings, names[name], lambda n=name: insert.heading(n))
        menu.addSeparator()
        styles = (
            (tr("Bold"), "textbf", "Ctrl+B", "bold"),
            (tr("Italic"), "textit", "Ctrl+I", "italic"),
            (tr("Emphasis"), "emph", "Ctrl+E", ""),
            (tr("Underline"), "underline", "Ctrl+U", "underline"),
            (tr("Typewriter"), "texttt", "", "code"),
            (tr("Small capitals"), "textsc", "", ""),
        )
        self.style_actions = [
            act(menu, text, lambda c=command: insert.snippet(f"\\{c}{{‹1›}}‹0›"), keys, icon=icon)
            for text, command, keys, icon in styles
        ]
        menu.addSeparator()
        blocks = (
            (tr("Bulleted list"), "itemize", "", "list"),
            (tr("Numbered list"), "enumerate", "", "list-ordered"),
            (tr("Description list"), "description", "", ""),
            (tr("Equation"), "equation", "Ctrl+Shift+M", "radical"),
            (tr("Aligned equations"), "align", "", ""),
            (tr("Quotation"), "quote", "", ""),
            (tr("Source code"), "lstlisting", "", ""),
        )
        self.block_actions = {
            name: act(menu, text, lambda n=name: insert.environment(n), keys, icon=icon)
            for text, name, keys, icon in blocks
        }
        act(menu, tr("Formula in the text"), lambda: insert.snippet("$‹1›$‹0›"), "Ctrl+M")
        act(menu, tr("Other environment…"), self._insert_environment)
        menu.addSeparator()
        self.figure_action = act(menu, tr("Figure…"), insert.figure, "Ctrl+Shift+G", icon="image")
        self.table_action = act(menu, tr("Table…"), insert.table, "Ctrl+Shift+T", icon="table")
        menu.addSeparator()
        self.reference_action = act(
            menu, tr("Reference to a label…"), insert.reference, "Ctrl+Shift+R", icon="tag"
        )
        self.citation_action = act(
            menu, tr("Citation…"), insert.citation, "Ctrl+Shift+C", icon="quote"
        )
        act(menu, tr("Label"), lambda: insert.snippet("\\label{‹1›}‹0›"))
        act(menu, tr("Footnote"), lambda: insert.snippet("\\footnote{‹1›}‹0›"))
        self.link_action = act(
            menu, tr("Link"), lambda: insert.snippet("\\href{‹2:https://›}{‹1›}‹0›"), icon="link"
        )
        act(menu, tr("Pending item"), lambda: insert.snippet("% TODO: ‹1›"), icon="sticky-note")

    def _build_view_menu(self, menu: QMenu) -> None:
        act = self._action
        names = (
            tr("Files"),
            tr("Structure"),
            tr("Search in the project"),
            tr("References"),
            tr("Symbols"),
        )
        for index, name in enumerate(names):
            act(menu, name, lambda n=index: self.show_side_panel(n), f"Ctrl+{index + 1}")
        menu.addSeparator()
        self.side_action = act(menu, tr("Side panel"), self._toggle_side, "Ctrl+Shift+B")
        self.bottom_action = act(menu, tr("Messages"), self._toggle_bottom, "Ctrl+J")
        self.pdf_action = act(menu, tr("PDF"), self._toggle_pdf, "Ctrl+Shift+V")
        self.side_action.setIcon(theme.icon("panel-left"))
        self.bottom_action.setIcon(theme.icon("panel-bottom"))
        self.pdf_action.setIcon(theme.icon("panel-right"))
        self._icon_names.update(
            {
                self.side_action: "panel-left",
                self.bottom_action: "panel-bottom",
                self.pdf_action: "panel-right",
            }
        )
        menu.addSeparator()
        act(menu, tr("Larger text"), lambda: self.area.zoom(1), ("Ctrl++", "Ctrl+="))
        act(menu, tr("Smaller text"), lambda: self.area.zoom(-1), "Ctrl+-")
        act(menu, tr("Default text size"), lambda: self.area.zoom(0), "Ctrl+0")
        menu.addSeparator()
        fold = self._edit(lambda e: e.toggle_fold(e.position()[0]))
        act(menu, tr("Fold or unfold here"), fold, "Ctrl+Shift+K")
        act(menu, tr("Fold all"), self._edit(lambda e: e.fold_all()))
        act(menu, tr("Unfold all"), self._edit(lambda e: e.unfold_all()))
        menu.addSeparator()
        themes = menu.addMenu(tr("Theme"))
        group = QActionGroup(self)
        for text, name in (
            (tr("Same as the system"), "system"),
            (tr("Light"), "light"),
            (tr("Dark"), "dark"),
        ):
            choice = act(themes, text, lambda n=name: self.set_theme(n), needs_project=False)
            choice.setCheckable(True)
            choice.setChecked(self.workspace.settings.theme == name)
            group.addAction(choice)
        act(menu, tr("Full screen"), self._toggle_full_screen, "F11", needs_project=False)

    def _build_document_menu(self, menu: QMenu) -> None:
        act = self._action
        self.build_action = act(
            menu, tr("Compile"), self.compile, ("F5", "Ctrl+Return"), icon="play"
        )
        self.stop_action = act(
            menu, tr("Stop"), self.workspace.cancel, "Shift+F5", icon="square"
        )
        act(menu, tr("Show the cursor position in the PDF"), self.locate, "F6", icon="locate-fixed")
        menu.addSeparator()
        act(menu, tr("Next problem"), lambda: self.problems.step(1), "F8")
        act(menu, tr("Previous problem"), lambda: self.problems.step(-1), "Shift+F8")
        menu.addSeparator()
        self.engines = menu.addMenu(tr("Compiler"))
        self.engines.aboutToShow.connect(self._fill_engines)
        self.on_save = act(menu, tr("Compile when a file is saved"), self._toggle_on_save)
        self.on_save.setCheckable(True)
        self.on_save.setChecked(self.workspace.settings.compile_on == "save")
        act(menu, tr("Clean auxiliary files…"), self.files.clean, icon="eraser")
        menu.addSeparator()
        act(menu, tr("Statistics…"), self._show_statistics)
        act(menu, tr("Project settings…"), self.open_project_settings, icon="sliders-horizontal")

    def _build_help_menu(self, menu: QMenu) -> None:
        act = self._action
        act(menu, tr("Commands…"), self.open_palette, "Ctrl+Shift+P", needs_project=False)
        act(menu, tr("Go to file…"), self.open_file_list, "Ctrl+P")
        act(menu, tr("Settings…"), self.open_settings, "Ctrl+,", needs_project=False)
        menu.addSeparator()
        act(
            menu,
            tr("Project page"),
            lambda: desktop.open_url(QUrl(HOMEPAGE)),
            needs_project=False,
        )
        act(menu, tr("About Vulpetex"), self._show_about, needs_project=False)

    def _build_toolbar(self) -> None:
        self.toolbar = QToolBar(tr("Toolbar"))
        self.toolbar.setObjectName("toolbar")
        self.toolbar.setMovable(False)
        self.toolbar.setIconSize(QSize(18, 18))
        self.toolbar.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.addToolBar(self.toolbar)
        self.build_button = QToolButton()
        self.build_button.setObjectName("primary")
        self.build_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.build_button.clicked.connect(self._build_or_stop)
        self.toolbar.addWidget(self.build_button)
        self._show_build_button(is_building=False)
        self.toolbar.addSeparator()
        for action in (self.save_action, self.undo_action, self.redo_action):
            self.toolbar.addAction(action)
        self.toolbar.addSeparator()
        heading = button("heading", tr("Heading"))
        heading.setMenu(self.headings)
        heading.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.toolbar.addWidget(heading)
        blocks = self.block_actions
        for action in (
            *self.style_actions[:2],
            blocks["itemize"],
            blocks["enumerate"],
            blocks["equation"],
            self.figure_action,
            self.table_action,
            self.link_action,
            self.reference_action,
            self.citation_action,
        ):
            self.toolbar.addAction(action)
        self.toolbar.addWidget(spacer())
        for action in (self.side_action, self.bottom_action, self.pdf_action):
            self.toolbar.addAction(action)
        for action in self.toolbar.actions():
            if action.text():
                action.setToolTip(action_text(action))

    def _build_status_bar(self) -> None:
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        self.state = QLabel()
        self.state.setTextFormat(Qt.TextFormat.PlainText)
        self.counts = QToolButton()
        self.counts.setToolTip(tr("Problems"))
        self.counts.clicked.connect(lambda: self.show_messages(self.problems))
        self.place = QToolButton()
        self.place.setToolTip(tr("Go to line…"))
        self.place.clicked.connect(self._go_to_line)
        self.words = QToolButton()
        self.words.setToolTip(tr("Statistics…"))
        self.words.clicked.connect(self._show_statistics)
        self.dictionary = QToolButton()
        self.dictionary.setToolTip(tr("Spelling"))
        self.dictionary.clicked.connect(self._toggle_spelling)
        self.encoding = QLabel()
        self.engine = QToolButton()
        self.engine.setToolTip(tr("Compiler"))
        self.engine.setMenu(self.engines)
        self.engine.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        bar.addWidget(self.counts)
        bar.addWidget(self.state, 1)
        for item in (self.place, self.words, self.dictionary, self.encoding, self.engine):
            bar.addPermanentWidget(item)
        self._message_timer = QTimer(self, singleShot=True, interval=MESSAGE_MS)
        self._message_timer.timeout.connect(self._show_state)

    def _connect_panels(self) -> None:
        self.start.opened.connect(self.open_path)
        self.start.create_requested.connect(self.files.new_project)
        self.start.open_folder_requested.connect(self.files.open_folder)
        self.start.import_requested.connect(self.files.import_zip)
        self.files.opened.connect(self.open_path)
        self.files.told.connect(self.tell)
        self.insert.told.connect(self.tell)
        panel = self.files_panel
        panel.opened.connect(self.open_file)
        panel.insert_requested.connect(self.insert.file)
        panel.create_requested.connect(self.files.create)
        panel.rename_requested.connect(self.files.rename)
        panel.delete_requested.connect(self.files.delete)
        panel.main_requested.connect(self.files.set_main)
        panel.reveal_requested.connect(desktop.reveal)
        panel.move_requested.connect(self.files.move)
        panel.add_requested.connect(self.files.add)
        self.outline.opened.connect(self.area.open)
        self.search_panel.opened.connect(self.area.open)
        self.search_panel.replace_requested.connect(self.files.replace_in_files)
        self.references.cited.connect(self.insert.cite)
        self.references.add_requested.connect(self.insert.add_reference)
        self.references.edit_requested.connect(self.insert.edit_reference)
        self.references.opened.connect(lambda key: self.go_to_definition("cite", key))
        self.references.rename_requested.connect(lambda key: self.insert.rename("citation", key))
        self.symbols.chosen.connect(self.insert.symbol)
        self.problems.opened.connect(self.area.open)
        self.problems.layout_shown.connect(self._remember_layout_filter)
        self.output.log_requested.connect(self._open_log)
        self.pdf.locate_requested.connect(self.locate)
        self.pdf.external_requested.connect(desktop.open_path)
        self.pdf.export_requested.connect(self.files.export_pdf)
        self.pdf.view.source_requested.connect(self.go_to_source)
        self.pdf.view.link_activated.connect(desktop.open_url)

    def _connect_workspace(self) -> None:
        work, area = self.workspace, self.area
        area.editor_added.connect(self._connect_editor)
        area.current_changed.connect(self._editor_changed)
        area.cursor_moved.connect(self._cursor_moved)
        area.settled.connect(self._refresh_document)
        area.saved.connect(self._saved)
        work.project_changed.connect(self._project_changed)
        work.refreshed.connect(self._document_refreshed)
        work.problems_changed.connect(self._show_problems)
        work.build_started.connect(self._build_started)
        work.build_step.connect(self._build_step)
        work.build_output.connect(self.output.add)
        work.build_finished.connect(self._build_finished)
        work.toolchain_found.connect(self._toolchain_found)
        work.speller_ready.connect(self._show_dictionary)
        work.failed.connect(lambda text: self.tell(text, lasts=True))

    def _connect_editor(self, editor: CodeEditor) -> None:
        editor.definition_requested.connect(self.go_to_definition)
        editor.rename_requested.connect(self.insert.rename)
        editor.pdf_requested.connect(self.locate)
        editor.images_received.connect(self.insert.images)
        editor.package_used.connect(self.insert.need_package)

    def open_path(self, path: Path) -> None:
        """Open a project folder, or a file with the project it belongs to."""
        path = path.absolute()
        is_folder = path.is_dir()
        current = self.workspace.project
        try:
            if not path.exists():
                raise ProjectError(tr("The path does not exist: {path}", path=path))
            folder = Project(path if is_folder else folder_of(path)).folder
            if current is None or current.folder != folder:
                if not self.area.close_all():
                    return
                self.workspace.open_project(folder)
        except VulpetexError as error:
            show_error(self, str(error))
            self.start.refresh()
            return
        if not is_folder:
            self.open_file(path)

    def open_file(self, path: Path) -> None:
        """Open a text file in a tab, and anything else in the program the system uses."""
        if is_edited(path):
            self.area.open(path)
        else:
            desktop.open_path(path)

    def close_project(self) -> bool:
        """Return to the start page; return whether the user accepted."""
        if not self.area.close_all():
            return False
        self.workspace.close_project()
        self.workspace.settings.last_project = ""
        self.workspace.save_settings()
        self._show_start_page()
        return True

    def _show_start_page(self) -> None:
        self.start.refresh()
        self.pages.setCurrentWidget(self.start)
        self.toolbar.hide()
        self.setWindowTitle("Vulpetex")
        for action in self._project_actions:
            action.setEnabled(False)
        self.statusBar().hide()

    def _project_changed(self) -> None:
        for action in self._project_actions:
            action.setEnabled(True)
        self.stop_action.setEnabled(False)
        self._waits_for_tools = ""
        self.pages.setCurrentWidget(self.work)
        self.toolbar.show()
        self.statusBar().show()
        self.output.clear()
        self.setWindowTitle(f"{self.workspace.project.name} - Vulpetex")
        self._show_build_button(is_building=False)
        main = self.workspace.main_file()
        if main is not None:
            self.area.open(main)
        self._show_existing_pdf()
        self._show_state()

    def _show_existing_pdf(self) -> None:
        pdf = self.workspace.pdf()
        if pdf is None:
            self.pdf.show_message(tr("Compile the document (F5) to see the PDF here."))
            return
        self._show_pdf(pdf)

    def _show_pdf(self, path: Path) -> None:
        try:
            self.pdf.show_pdf(path)
        except DocumentError as error:
            self.pdf.show_message(str(error))

    def _document_refreshed(self) -> None:
        work = self.workspace
        self.files_panel.show_project(work.project, work.items, work.main_file())
        self.outline.show_document(work.document)
        self.references.show_document(work.document)
        self.search_panel.set_files(work.files, work.describe)
        request = work.request()
        self.engine.setText(ENGINES[request.engine] if request else "")
        self.words.setText(
            plural(work.word_count(), "{count} word", "{count} words") if work.document else ""
        )

    def _refresh_document(self) -> None:
        self.workspace.refresh()
        self._cursor_moved()

    def _editor_changed(self) -> None:
        editor = self.area.current()
        before = self.workspace.main_file()
        self.workspace.set_current(editor.path if editor else None)
        if editor is not None:
            self.encoding.setText(editor.form.label)
            self.files_panel.select(editor.path)
        if self.workspace.project and self.workspace.main_file() != before:
            self._show_existing_pdf()
        self._cursor_moved()

    def _cursor_moved(self) -> None:
        editor = self.area.current()
        if editor is None:
            self.place.setText("")
            return
        line, column = editor.position()
        self.place.setText(tr("Ln {line}, Col {column}", line=line, column=column))
        self.outline.follow(editor.path, line)

    def _saved(self) -> None:
        if self.workspace.settings.compile_on == "save":
            self.compile(asked=False)

    def _save_all(self) -> None:
        if self.area.save_all():
            self._saved()

    def _build_or_stop(self) -> None:
        if self.workspace.is_building:
            self.workspace.cancel()
        else:
            self.compile()

    def compile(self, *, asked: bool = True) -> None:
        """Save everything and compile the document.

        Without ``asked`` the compilation follows a save, so what prevents it is told in the
        status bar: a dialog would interrupt the person at every save.
        """
        work = self.workspace
        if work.project is None:
            return
        if work.document is None:
            self.tell(tr("This folder has no LaTeX document yet."), lasts=True)
            return
        if not self.area.save_all():
            return
        work.refresh()
        if not work.toolchain:
            self._wait_for_tools(asked=asked)
        elif self._has_trust(asks=asked):
            work.build()

    def _wait_for_tools(self, *, asked: bool) -> None:
        """Compile when TeX is found: it may still be searched, or have just been installed."""
        work = self.workspace
        if self._tex is not None and self._tex.is_busy:
            self._compiles_with_tex = self._compiles_with_tex or asked
            self.tell(tr("The document will be compiled when TeX is installed."), lasts=True)
            return
        if work.has_searched_tools:
            if not asked:
                self.tell(work.missing_tools(), lasts=True)
                return
            work.find_toolchain()
        self._waits_for_tools = "asked" if asked else self._waits_for_tools or "saved"
        self.tell(tr("Looking for TeX…"), lasts=True)

    def _has_trust(self, *, asks: bool) -> bool:
        """Ask the user to trust the project when its compiler needs that; return the answer."""
        work = self.workspace
        request = work.request()
        if work.project is None or request is None or not request.needs_trust:
            return True
        if not asks:
            self.tell(tr("LuaLaTeX only compiles projects you trust. Press F5 to decide."), lasts=True)
            return False
        text = tr(
            "LuaLaTeX lets a document change and delete files on this computer. Trust this project "
            "only if you know where its files come from. It may then also run other programs."
        )
        title, action = tr("Trust this project?"), tr("Trust and compile")
        if not confirm(self, title, text, action, enter_accepts=False):
            return False
        work.settings.set_trusted(work.project.folder, True)
        work.save_settings()
        return True

    def _build_started(self) -> None:
        self.output.clear()
        self._message_timer.stop()
        self._show_build_button(is_building=True)
        self.state.setText(tr("Compiling…"))

    def _build_step(self, text: str) -> None:
        if self.workspace.is_building:
            self.state.setText(tr("Compiling: {step}", step=text))

    def _show_build_button(self, *, is_building: bool) -> None:
        colors = theme.current()
        icon = "square" if is_building else "play"
        self.build_button.setIcon(theme.icon(icon, colors.on_accent))
        self.build_button.setText(tr("Stop") if is_building else tr("Compile"))
        shown = self.stop_action if is_building else self.build_action
        self.build_button.setToolTip(action_text(shown))
        self.stop_action.setEnabled(is_building)

    def _build_finished(self, result: BuildResult | None) -> None:
        self._show_build_button(is_building=False)
        if result is None:
            return
        if result.pdf is not None and result.status in (Status.SUCCESS, Status.PARTIAL):
            self._show_pdf(result.pdf)
        elif result.status is not Status.CANCELLED and not self.pdf.has_pdf():
            self.pdf.show_message(tr("The compilation did not produce a PDF. See the problems."))
        self.workspace.rescan()
        if result.status in (Status.FAILED, Status.PARTIAL):
            self.show_messages(self.problems)
        self._show_state()

    def _show_state(self) -> None:
        """Show the result of the last compilation in the status bar."""
        result = self.workspace.last_result
        if self.workspace.is_building:
            return
        if result is None:
            self.state.setText(self.workspace.missing_tools())
            return
        seconds = QLocale().toString(result.seconds, "f", 1)
        pages = plural(result.pages, "{count} page", "{count} pages")
        texts = {
            Status.SUCCESS: tr("Compiled in {seconds} s, {pages}", seconds=seconds, pages=pages),
            Status.PARTIAL: tr("Compiled with errors in {seconds} s", seconds=seconds),
            Status.FAILED: tr("The compilation failed"),
            Status.CANCELLED: tr("Compilation stopped"),
        }
        self.state.setText(texts[result.status])

    def _show_problems(self) -> None:
        problems = self.workspace.problems
        self.problems.show_problems(problems)
        errors = sum(problem.severity is Severity.ERROR for problem in problems)
        warnings = sum(problem.severity is Severity.WARNING for problem in problems)
        colors = theme.current()
        if not errors and not warnings:
            self.counts.setIcon(theme.icon("circle-check", colors.success))
            self.counts.setText("0")
        else:
            color = colors.error if errors else colors.warning
            name = "circle-x" if errors else "triangle-alert"
            self.counts.setIcon(theme.icon(name, color))
            self.counts.setText(f"{errors} / {warnings}")
        self.counts.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.counts.setToolTip(
            tr("{errors} errors, {warnings} warnings", errors=errors, warnings=warnings)
        )

    def tell(self, text: str, *, lasts: bool = False) -> None:
        """Show a message in the status bar, for a while or until the next one."""
        self.state.setText(text)
        self.state.setToolTip(text)
        if lasts:
            self._message_timer.stop()
        else:
            self._message_timer.start()

    def _toolchain_found(self) -> None:
        waits, self._waits_for_tools = self._waits_for_tools, ""
        offers, self._offers_tex = self._offers_tex, False
        self._show_state()
        if waits and self.workspace.toolchain:
            self.compile(asked=waits == "asked")
        elif not self.workspace.toolchain and (offers or waits == "asked"):
            self._offer_tex(compiles=waits == "asked")

    def _offer_tex(self, *, compiles: bool) -> None:
        """Offer to install TeX; ``compiles`` tells that the document waits for it."""
        self._compiles_with_tex = compiles
        if self._tex is None:
            self._tex = TexDialog(self)
            self._tex.ended.connect(self._tex_ended)
            self._tex.declined.connect(self._tex_declined)
            self._tex.folder_requested.connect(lambda: self.open_settings(COMPILATION_PAGE))
        self._tex.show()
        self._tex.raise_()
        self._tex.activateWindow()

    def _tex_ended(self, was_installed: bool) -> None:
        if was_installed and self._compiles_with_tex:
            self._waits_for_tools = "asked"
        self.workspace.find_toolchain()

    def _tex_declined(self) -> None:
        """Do not offer TeX at the next start; compiling still does."""
        self.workspace.settings.offers_tex = False
        self.workspace.save_settings()

    def locate(self) -> None:
        """Show in the PDF what the line of the cursor produced."""
        editor = self.area.current()
        synctex = self.workspace.synctex() if editor else None
        if synctex is None:
            if editor and not self.pdf.has_pdf():
                self.tell(tr("Compile the document first."))
            return
        boxes = synctex.locate(editor.path, editor.position()[0])
        if boxes:
            self.pdf.show()
            self.pdf.view.show_boxes(boxes)
        else:
            self.tell(tr("This line does not appear in the PDF."))

    def go_to_source(self, page: int, x: float, y: float, words: str, offset: int) -> None:
        """Open the source of a point of the PDF."""
        synctex = self.workspace.synctex()
        found = synctex.source_at(page, x, y) if synctex else None
        if found is None:
            self.tell(tr("The source of this point is not known."))
            return
        path, line = found
        text = self.workspace.sources.text(path) or ""
        line, column = refine(text.split("\n"), line, words, offset)
        self.area.open(path, line, column + 1)

    def go_to_definition(self, command: str, name: str) -> None:
        """Open the place where a label, a reference or a file is defined."""
        document = self.workspace.document
        if document is None:
            return
        if command in REFERENCE_COMMANDS or command == "label":
            if places := document.labels.get(name):
                self.area.open(places[0].path, places[0].line)
                return
        elif command in CITATION_COMMANDS:
            if found := document.entries.get(name):
                self.area.open(found[1], found[0].line)
                return
        else:
            is_image = command.rstrip("*") in GRAPHICS_COMMANDS
            suffixes = GRAPHICS_SUFFIXES if is_image else (".tex", ".bib", ".sty", ".cls")
            folders = tuple(document.graphics_folders) if is_image else ()
            base, editor = document.root.parent, self.area.current()
            nearby = editor.path.parent if editor else base
            path, _ = resolve(name, suffixes, folders, base, nearby)
            if path is not None:
                self.open_file(path)
                return
        self.tell(tr("“{name}” was not found.", name=name))

    def show_side_panel(self, index: int, *, toggles: bool = False) -> None:
        """Show a panel; with ``toggles`` a second click on the same panel hides it."""
        hides = toggles and self.side.isVisible() and self.side.currentIndex() == index
        self.side.setCurrentIndex(index)
        self.side.setVisible(not hides)
        for number, item in enumerate(self.rail_buttons):
            item.setChecked(number == index and not hides)
        if index == 2 and not hides and self.isVisible():
            self.search_panel.field.text.setFocus()

    def _toggle_side(self) -> None:
        self.show_side_panel(self.side.currentIndex(), toggles=True)

    def show_messages(self, panel: QWidget) -> None:
        self.bottom.setCurrentWidget(panel)
        self.bottom.show()

    def _toggle_bottom(self) -> None:
        self.bottom.setVisible(not self.bottom.isVisible())

    def _toggle_pdf(self) -> None:
        self.pdf.setVisible(not self.pdf.isVisible())

    def _toggle_full_screen(self) -> None:
        self.setWindowState(self.windowState() ^ Qt.WindowState.WindowFullScreen)

    def _new_file(self) -> None:
        editor = self.area.current()
        project = self.workspace.project
        folder = editor.path.parent if editor and project.contains(editor.path) else project.folder
        self.files.create(folder, False)

    def _close_file(self) -> None:
        if self.area.tabs.count():
            self.area.close_tab(self.area.tabs.currentIndex())

    def _export_pdf(self) -> None:
        if pdf := self.workspace.pdf():
            self.files.export_pdf(pdf)
        else:
            self.tell(tr("Compile the document first."))

    def _find(self, *, replaces: bool) -> None:
        if self.area.current():
            self.area.find_bar.open(replaces=replaces)

    def _find_in_project(self) -> None:
        editor = self.area.current()
        self.show_side_panel(2)
        self.search_panel.open(editor.selection() if editor else "")

    def _go_to_line(self) -> None:
        editor = self.area.current()
        if editor is None:
            return
        line, accepted = QInputDialog.getInt(
            self, tr("Go to line"), tr("Line:"), editor.position()[0], 1, editor.blockCount()
        )
        if accepted:
            editor.go_to(line)

    def _tidy(self) -> None:
        editor = self.area.current()
        if editor and editor.language == "latex":
            editor.replace_all_text(tidy(editor.source(), editor.unit()))

    def _align(self) -> None:
        """Align the ``&`` of the selected lines, or of the paragraph of the cursor."""
        editor = self.area.current()
        if editor is None:
            return
        lines = editor.source().split("\n")
        cursor = editor.textCursor()
        document = editor.document()
        first = document.findBlock(cursor.selectionStart()).blockNumber()
        last = document.findBlock(cursor.selectionEnd()).blockNumber()
        if not cursor.hasSelection():
            while first > 0 and not lines[first - 1].lstrip().startswith("\\begin"):
                first -= 1
            while last < len(lines) - 1 and not lines[last + 1].lstrip().startswith("\\end"):
                last += 1
        block = align_columns("\n".join(lines[first : last + 1])).split("\n")
        editor.replace_all_text("\n".join([*lines[:first], *block, *lines[last + 1 :]]))

    def _insert_environment(self) -> None:
        name, accepted = QInputDialog.getText(self, tr("Environment"), tr("Name:"))
        if accepted and name.strip() and (editor := self.area.current()):
            editor.insert_block(environment_snippet(name.strip()))

    def _fill_recent(self) -> None:
        self.recent.clear()
        for entry in self.workspace.library.search()[:12]:
            action = self.recent.addAction(shown_name(entry.name))
            action.setToolTip(entry.path)
            action.triggered.connect(lambda _checked=False, f=entry.folder: self.open_path(f))
        if self.recent.isEmpty():
            self.recent.addAction(tr("No projects yet")).setEnabled(False)

    def _fill_engines(self) -> None:
        """Offer the programs; the choice belongs to the project."""
        self.engines.clear()
        project = self.workspace.project
        if project is None:
            return
        group = QActionGroup(self.engines)
        for name, code in ((tr("Automatic"), ""), *((name, code) for code, name in ENGINES.items())):
            action = self.engines.addAction(name)
            action.setCheckable(True)
            action.setChecked(project.settings.engine == code)
            action.triggered.connect(lambda _checked=False, c=code: self._set_engine(c))
            group.addAction(action)

    def _set_engine(self, code: str) -> None:
        self.workspace.project.settings.engine = code
        self._save_project()

    def _save_project(self) -> None:
        try:
            self.workspace.project.save_settings()
        except VulpetexError as error:
            show_error(self, str(error))
        self.workspace.rescan()

    def _toggle_on_save(self) -> None:
        personal = self.workspace.settings
        personal.compile_on = "manual" if personal.compile_on == "save" else "save"
        self.on_save.setChecked(personal.compile_on == "save")
        self.workspace.save_settings()

    def _toggle_spelling(self) -> None:
        personal = self.workspace.settings
        personal.spelling = not personal.spelling
        self.workspace.save_settings()
        if personal.spelling and not self.workspace.speller.is_ready:
            self.workspace.load_dictionaries()
        self.area.apply_spelling()
        self._show_dictionary()

    def _show_dictionary(self) -> None:
        languages = ", ".join(self.workspace.spelling_languages()).replace("_", "-")
        is_on = self.workspace.settings.spelling and languages
        self.dictionary.setText(languages if is_on else tr("Spelling off"))

    def _remember_layout_filter(self, shown: bool) -> None:
        self.workspace.settings.show_layout_problems = shown
        self.workspace.save_settings()

    def _open_log(self) -> None:
        result = self.workspace.last_result
        if result and result.log and result.log.is_file():
            self.area.open(result.log)
        else:
            self.tell(tr("Compile the document first."))

    def _show_statistics(self) -> None:
        document, result = self.workspace.document, self.workspace.last_result
        if document is None:
            return
        editor = self.area.current()
        rows = [(tr("Words in the document"), str(self.workspace.word_count()))]
        if editor and editor.selection():
            count = self.workspace.count_in(editor.selection())
            rows.append((tr("Words in the selection"), str(count)))
        if result and result.pages:
            rows.append((tr("Pages"), str(result.pages)))
        kinds = [item.kind.rstrip("*") for item, _ in document.floats]
        rows += [
            (tr("Figures"), str(kinds.count("figure"))),
            (tr("Tables"), str(kinds.count("table"))),
            (tr("Labels"), str(len(document.labels))),
            (tr("References in the database"), str(len(document.entries))),
            (tr("Files"), str(len(document.files))),
        ]
        StatisticsDialog(self, rows).exec()

    def open_palette(self) -> None:
        Palette(self, tr("Type a command"), menu_choices(self.menuBar())).exec()

    def open_file_list(self) -> None:
        work = self.workspace
        choices = [
            Choice(path.name, work.describe(path), lambda p=path: self.open_file(p))
            for path in work.files
        ]
        Palette(self, tr("Type the name of a file"), choices).exec()

    def open_settings(self, page: int = 0) -> None:
        personal = self.workspace.settings
        dialog = SettingsDialog(self, personal, self.workspace.toolchain)
        dialog.tabs.setCurrentIndex(page)
        if not dialog.exec():
            return
        folder, output = personal.tex_folder, personal.output_folder
        dialog.apply_to(personal)
        self.workspace.save_settings()
        self.set_theme(personal.theme)
        self.area.apply_settings()
        self.on_save.setChecked(personal.compile_on == "save")
        if personal.tex_folder != folder:
            self.workspace.find_toolchain()
        if self.workspace.project is not None:
            self.workspace.project.default_output = personal.output_folder
            self.workspace.load_dictionaries()
            self.workspace.rescan()
            if personal.output_folder != output:
                self._show_existing_pdf()

    def open_project_settings(self) -> None:
        work = self.workspace
        project = work.project
        if project is None:
            return
        trusted = work.settings.is_trusted(project.folder)
        candidates = project.candidates(work.sources)
        dialog = ProjectDialog(self, project, candidates, trusted=trusted)
        if not dialog.exec():
            return
        project.settings = dialog.values()
        self._save_project()
        if dialog.trusted.isChecked() != trusted:
            work.settings.set_trusted(project.folder, dialog.trusted.isChecked())
            work.save_settings()
        self._show_existing_pdf()

    def set_theme(self, name: str) -> None:
        """Use another theme now; every icon and color is drawn again."""
        self.workspace.settings.theme = name
        self.workspace.save_settings()
        self.refresh_theme()

    def refresh_theme(self) -> None:
        chosen = theme.choose(self.workspace.settings.theme)
        if chosen is theme.current():
            return
        theme.apply(chosen)
        refresh_icons(self)
        for action, icon in self._icon_names.items():
            action.setIcon(theme.icon(icon))
        for panel in (self.files_panel, self.outline, self.problems, self.area, self.start):
            panel.refresh_theme()
        self._show_build_button(is_building=self.workspace.is_building)
        self._show_problems()

    def _show_about(self) -> None:
        AboutDialog(self, self.workspace.toolchain).exec()

    def _restore_window(self) -> None:
        """Return to the size and the panels of the last session."""
        stored = self.workspace.settings.window
        self.resize(1280, 800)
        restores = {
            "geometry": self.restoreGeometry,
            "columns": self.columns.restoreState,
            "editing": self.editing.restoreState,
        }
        for name, restore in restores.items():
            value = stored.get(name)
            if isinstance(value, str):
                try:
                    restore(QByteArray(base64.b64decode(value, validate=True)))
                except (binascii.Error, ValueError):
                    continue
        self.bottom.setVisible(stored.get("bottom") is True)
        self.pdf.setVisible(stored.get("pdf") is not False)
        side = stored.get("side")
        if isinstance(side, int) and 0 <= side < self.side.count():
            self.show_side_panel(side)

    def _remember_window(self) -> None:
        def encoded(data: QByteArray) -> str:
            return base64.b64encode(data.data()).decode("ascii")

        self.workspace.settings.window = {
            "geometry": encoded(self.saveGeometry()),
            "columns": encoded(self.columns.saveState()),
            "editing": encoded(self.editing.saveState()),
            "bottom": not self.bottom.isHidden(),
            "pdf": not self.pdf.isHidden(),
            "side": self.side.currentIndex(),
        }

    def changeEvent(self, event: QEvent) -> None:
        """Look for files that other programs created when the user comes back."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.workspace.rescan()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if _dropped(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        """Open the folder or the LaTeX file dropped on the window."""
        if path := _dropped(event.mimeData()):
            event.acceptProposedAction()
            QTimer.singleShot(0, self, lambda: self.open_path(path))

    def closeEvent(self, event: QCloseEvent) -> None:
        installs = self._tex is not None and self._tex.is_busy
        title, action = tr("Stop the installation of TeX?"), tr("Stop and quit")
        text = tr("TeX is still being installed. What was downloaded so far will be deleted.")
        if (installs and not confirm(self, title, text, action)) or not self.area.close_all():
            event.ignore()
            return
        if installs:
            self._tex.abandon()
        self.workspace.cancel()
        self._remember_window()
        self.workspace.save_settings()
        event.accept()
