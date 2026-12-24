from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional, Sequence

from PySide6.QtCore import QEvent, QPoint, QTimer, Qt, Signal
from PySide6.QtGui import QActionGroup, QColor, QImage, QTextCursor
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSlider,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from application.checkpoint_service import CheckpointEntry
from application.suggestion_machine import SuggestionMachine
from contracts.enums import AnnotationTool, TargetPane, WorkbenchMode
from contracts.ports import Clock, Scheduler
from contracts.view_states import (
    Caret,
    EditorViewState,
    ProblemItem,
    Selection,
)
from domain.extensions import ContributedSnippet
from domain.language_profile import C_PROFILE, LanguageProfile
from domain.ink_refinement import SIZES as INK_SIZES
from domain.ink_refinement import STRENGTH_LABELS as INK_STRENGTH_LABELS
from domain.ink_refinement import STRENGTHS as INK_STRENGTHS
from domain.ink_refinement import RefineSettings
from domain.whiteboard import WhiteboardDoc
from theme.icons import IconProvider
from theme.tokens import ThemeTokens
from ui import chrome
from ui.overlays.annotation_overlay import AnnotationOverlay
from ui.overlays.annotation_palette import AnnotationPalette
from ui.widgets.lab_tabs import LabTabBar
from ui.widgets.notes_ribbon import NOTES_MODES, NotesRibbonControls
from ui.overlays.touch_ink import TouchInkWatcher
from ui.widgets.code_editor import CodeEditor
from ui.widgets.explorer_sidebar import ExplorerSidebar
from ui.widgets.find_overlay import FindOverlay
from ui.widgets.image_view import ImageView
from ui.widgets.notes_view import NotesView
from ui.widgets.whiteboard_view import MATH_STAMPS, WhiteboardView


def _same_file(reported: str, active: str) -> bool:
    """True when a compiler-reported path names the active tab (absolute, src/-relative or bare)."""
    if not reported or not active:
        return False
    a = reported.replace(chr(92), "/").casefold().lstrip("./")
    b = active.replace(chr(92), "/").casefold().lstrip("./")
    return a == b or a.endswith("/" + b) or b.endswith("/" + a)


BESIDE_CODE = ("lens",)  # tools that point at lines of the code: both stay in sight
SIDE_BY_SIDE_W = 560  # narrower than this the tool goes under the code


class WorkbenchPane(QWidget):
    """Left workbench pane hosting Code, Notes, Whiteboard, and Image modes (D5)."""

    tool_shown = Signal(str)  # the tool page in front, or empty for the code alone
    mode_changed = Signal(object)
    tab_selected = Signal(str)
    tab_close_requested = Signal(str)
    tab_moved = Signal(str, int)
    new_file_requested = Signal()
    attach_reference_requested = Signal()
    open_reference_requested = Signal(str)
    copy_reference_requested = Signal(str)
    compare_reference_requested = Signal()
    show_differences_toggled = Signal(bool)
    buffer_edited = Signal(str, str, object, object)
    caret_changed = Signal(str, object, object)
    save_checkpoint_requested = Signal(str)
    restore_checkpoint_requested = Signal(str)
    notes_edited = Signal(str)
    slide_link_requested = Signal(int)
    whiteboard_edited = Signal(object)
    ink_refine_changed = Signal(bool, int, str)  # auto-tidy on, writing size px, strength
    board_theme_changed = Signal(str)  # P2-20
    send_to_stage_requested = Signal(str)  # P3-26: "board" | "image"
    trace_over_requested = Signal(str)  # P3-26: "slide" | "image" | "file" | "remove"
    import_image_requested = Signal()
    run_requested = Signal()
    build_requested = Signal()
    stop_requested = Signal()
    maximize_toggled = Signal(bool)

    def __init__(
        self,
        tokens: ThemeTokens,
        clock: Clock,
        scheduler: Scheduler,
        *,
        icons: Optional[IconProvider] = None,
        suggestion_machine: Optional[SuggestionMachine] = None,
        has_references: Callable[[], bool] = lambda: False,
        reference_version: Callable[[], int] = lambda: 0,
        snippets_provider: Callable[[str], Sequence[ContributedSnippet]] = lambda _lang: (),
        checkpoints_provider: Callable[[], Sequence[CheckpointEntry]] = lambda: (),
        profile_resolver: Callable[[str], Optional[LanguageProfile]] = lambda _p: None,
        current_slide_getter: Callable[[], int] = lambda: 1,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("workbenchPane")
        self.setAccessibleName("Lab pane")
        self.setMinimumWidth(tokens.size("pane_min_workbench"))

        self._tokens = tokens
        self._clock = clock
        self._scheduler = scheduler
        self._icons = icons
        self._snippets_provider = snippets_provider
        self._checkpoints_provider = checkpoints_provider
        self._profile_resolver = profile_resolver
        self._current_slide_getter = current_slide_getter
        self._colors: dict[str, str] = {}
        self._annot_colors: dict[str, str] = {}
        self._mode = WorkbenchMode.CODE
        self._active_path: Optional[str] = None
        self._tab_paths: list[str] = []
        self._tab_labels: list[str] = []
        self._loaded_epoch = -1
        self._large_file_chars = 256 * 1024
        self._syncing_tabs = False
        self._loading_buffer = False
        self._loaded_text: str = ""
        self._image_paths: list[Path] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Mode switcher (segmented) + run/annotate cluster.  These live in the pane
        # header by default; MainWindow lifts them into the global command bar.
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self.btn_mode_code = self._make_mode_btn("Code", "Code mode (Alt+1)", WorkbenchMode.CODE, "code")
        self.btn_mode_notes = self._make_mode_btn("Notes", "Notes mode (Alt+2)", WorkbenchMode.NOTES, "notebook")
        self.btn_mode_board = self._make_mode_btn("Whiteboard", "Whiteboard mode (Alt+3)", WorkbenchMode.BOARD, "pen-tool")
        self.btn_mode_image = self._make_mode_btn("Image", "Image mode (Alt+4)", WorkbenchMode.IMAGE, "image")
        self.btn_mode_code.setChecked(True)
        self.mode_switcher = chrome.segmented(
            self, (self.btn_mode_code, self.btn_mode_notes, self.btn_mode_board, self.btn_mode_image)
        )
        self.mode_switcher.setAccessibleName("Lab mode")

        self.action_cluster = QWidget(self)
        al = QHBoxLayout(self.action_cluster)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(4)

        self.btn_build = QPushButton("Build", self.action_cluster)
        self.btn_build.setAccessibleName("Build C or C++ file")
        self.btn_build.setToolTip("Build (Ctrl+Shift+B)")
        self.btn_build.clicked.connect(self.build_requested.emit)
        chrome.decorate(self.btn_build, "hammer")
        al.addWidget(self.btn_build)

        self.btn_run = QPushButton("Run", self.action_cluster)
        self.btn_run.setObjectName("runButton")
        self.btn_run.setAccessibleName("Run active file")
        self.btn_run.setToolTip("Run (Ctrl+F5)")
        self.btn_run.clicked.connect(self.run_requested.emit)
        chrome.decorate(self.btn_run, "play", role="success")
        from ui.widgets.shared_chrome import install_press_feedback

        install_press_feedback(self.btn_run)
        al.addWidget(self.btn_run)

        self.btn_stop = QPushButton("Stop", self.action_cluster)
        self.btn_stop.setObjectName("dangerButton")
        self.btn_stop.setAccessibleName("Stop running program")
        self.btn_stop.setToolTip("Stop (Ctrl+Shift+F5)")
        self.btn_stop.clicked.connect(self.stop_requested.emit)
        chrome.decorate(self.btn_stop, "square-filled", role="error", size=12)
        self.btn_stop.setVisible(False)
        al.addWidget(self.btn_stop)

        al.addWidget(chrome.divider(self.action_cluster))

        self.btn_annot = chrome.tool_button(
            self.action_cluster, text="Annotate", icon="highlighter",
            tip="Toggle Lab Annotation (Ctrl+Shift+M)", checkable=True,
        )
        self.btn_annot.setAccessibleName("Annotate workbench pane")
        self.btn_annot.toggled.connect(self._on_workbench_annot_toggled)
        al.addWidget(self.btn_annot)

        self.btn_spot = chrome.tool_button(
            self.action_cluster, text="Spotlight", icon="spotlight",
            tip="Toggle Lab Spotlight (Ctrl+Shift+L)", checkable=True,
        )
        self.btn_spot.setAccessibleName("Spotlight workbench pane")
        self.btn_spot.toggled.connect(self._on_workbench_spotlight_toggled)
        al.addWidget(self.btn_spot)

        # Pane header: WORKBENCH / <mode>
        self.header = chrome.PaneHeader("Lab", "Code", self)
        self.lbl_project_sep = QLabel("·", self.header)
        self.lbl_project_sep.setObjectName("crumbSep")
        self.lbl_project_sep.hide()
        self.lbl_project = QLabel("", self.header)
        self.lbl_project.setObjectName("commandRowProject")
        self.lbl_project.hide()
        self.lbl_header_chip = chrome.chip(self.header, "", "chipAccent")
        self.lbl_header_chip.hide()
        self.header.insert_after_title(self.lbl_header_chip)
        self.header.insert_after_title(self.lbl_project)
        self.header.insert_after_title(self.lbl_project_sep)
        self._header_cmd_slot = QHBoxLayout()
        self._header_cmd_slot.setSpacing(6)
        self._header_cmd_slot.addWidget(self.mode_switcher)
        self._header_cmd_slot.addWidget(self.action_cluster)
        self.header.row.addLayout(self._header_cmd_slot)
        self.btn_maximize = chrome.tool_button(
            self.header, icon="maximize", tip="Maximise Lab (Ctrl+Shift+1)", checkable=True,
        )
        self.btn_maximize.toggled.connect(self.maximize_toggled.emit)
        self.header.add_widget(self.btn_maximize)
        self.btn_files = chrome.tool_button(
            self.header, icon="panel-left", tip="Show or hide the file list (Ctrl+B)", checkable=True,
        )
        self.btn_files.setAccessibleName("File list")
        self.header.row.insertWidget(0, self.btn_files)
        self.header.row.setContentsMargins(6, 0, 6, 0)
        root.addWidget(self.header)

        # Sidebar + Stacked Modes (Slice I: collapsible Explorer / Search sidebar)
        self.body_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.body_splitter.setChildrenCollapsible(False)
        self.explorer_sidebar = ExplorerSidebar(parent=self.body_splitter)
        self.explorer_sidebar.hide()
        self.stack = QStackedWidget(self.body_splitter)
        self._build_code_page(suggestion_machine, has_references, reference_version)
        self._build_notes_page()
        self._build_board_page()
        self._build_image_page()
        self.body_splitter.addWidget(self.explorer_sidebar)
        self.body_splitter.addWidget(self.stack)
        # The pages can be squeezed; without this the two sides needed more than the Lab's own
        # smallest width, and the file list lay over the code.
        self.stack.setMinimumWidth(100)
        self.body_splitter.setStretchFactor(0, 0)
        self.body_splitter.setStretchFactor(1, 1)
        root.addWidget(self.body_splitter, 1)

        # Floating Annotation Palette over Workbench
        self.palette_overlay = AnnotationPalette(icons, self)
        self.palette_overlay.hide()
        self.palette_overlay.set_anchor(self)
        self._wire_palette()

        # Finger drag on code or an image starts a short-lived ink stroke (see touch_ink.py).
        self.code_touch = TouchInkWatcher(self.code_overlay, [self.editor])
        self.image_touch = TouchInkWatcher(self.image_overlay, [self.image_view])

    def detach_commands(self) -> tuple[QWidget, QWidget]:
        """Remove the mode switcher and action cluster from the header so a host can place them."""
        for w in (self.mode_switcher, self.action_cluster):
            self._header_cmd_slot.removeWidget(w)
        return self.mode_switcher, self.action_cluster

    def set_header_chip(self, text: str) -> None:
        self.lbl_header_chip.setText(text)
        self.lbl_header_chip.setVisible(bool(text))

    def set_project_name(self, name: str) -> None:
        clean = (name or "").strip()
        if not clean:
            self.lbl_project.setText("")
            self.lbl_project.setToolTip("")
            self.lbl_project.hide()
            self.lbl_project_sep.hide()
            return
        elided = self.lbl_project.fontMetrics().elidedText(clean, Qt.TextElideMode.ElideRight, 180)
        self.lbl_project.setText(elided)
        self.lbl_project.setToolTip(clean)
        self.lbl_project_sep.show()
        self.lbl_project.show()

    def _make_mode_btn(self, text: str, tip: str, mode: WorkbenchMode, icon: str = "") -> QToolButton:
        btn = QToolButton(self)
        btn.setObjectName("modeTabButton")
        btn.setText(text)
        btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        if icon:
            chrome.decorate(btn, icon)
            btn.setObjectName("modeTabButton")
        btn.setToolTip(tip)
        btn.setAccessibleName(tip)
        btn.setCheckable(True)
        self._mode_group.addButton(btn)
        btn.clicked.connect(lambda _c=False, m=mode: self.set_mode(m))
        return btn

    # -- Code Page --------------------------------------------------------

    def _build_code_page(
        self,
        suggestion_machine: Optional[SuggestionMachine],
        has_references: Callable[[], bool],
        reference_version: Callable[[], int],
    ) -> None:
        self.code_page = QWidget(self)
        cl = QVBoxLayout(self.code_page)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)

        # Tab strip + New File + Overflow + Snippets + Checkpoints
        tab_strip = QFrame(self.code_page)
        tab_strip.setObjectName("tabStrip")
        tab_strip.setFixedHeight(36)
        tl = QHBoxLayout(tab_strip)
        tl.setContentsMargins(4, 0, 6, 0)
        tl.setSpacing(2)

        self.tab_bar = LabTabBar(tab_strip)  # v2.0 spec 2.6: close on hover/active, dirty dot
        self.tab_bar.setTabsClosable(False)
        self.tab_bar.setMovable(True)
        self.tab_bar.setExpanding(False)
        self.tab_bar.setDocumentMode(True)
        self.tab_bar.setDrawBase(False)
        self.tab_bar.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.tab_bar.setUsesScrollButtons(True)
        self.tab_bar.setAccessibleName("Open code file tabs")
        self.tab_bar.currentChanged.connect(self._on_tab_current_changed)
        self.tab_bar.tabCloseRequested.connect(self._on_tab_close_clicked)
        self.tab_bar.tabMoved.connect(self._on_tab_moved)
        tl.addWidget(self.tab_bar, 1)

        # v2.0 (spec 2.6/2.7): tool pages (Benchmark, Visualizer, Execution Lens, Machine
        # Readiness) open as closable tabs with their own icon, beside the file tabs.
        self.tool_tab_bar = LabTabBar(tab_strip)
        self.tool_tab_bar.setObjectName("labToolTabs")
        self.tool_tab_bar.setExpanding(False)
        self.tool_tab_bar.setDocumentMode(True)
        self.tool_tab_bar.setDrawBase(False)
        self.tool_tab_bar.setAccessibleName("Open tool tabs")
        self.tool_tab_bar.tabBarClicked.connect(self._on_tool_tab_clicked)
        self.tool_tab_bar.tabCloseRequested.connect(self._close_tool_tab_at)
        self.tool_tab_bar.hide()
        tl.addWidget(self.tool_tab_bar)
        self._tool_keys: list[str] = []
        self._tool_pages: dict[str, QWidget] = {}
        self._active_tool: Optional[str] = None
        self.tab_bar.tabBarClicked.connect(lambda _i: self._show_tool(None))

        self.btn_new_file = QToolButton(tab_strip)
        chrome.decorate(self.btn_new_file, "plus")
        self.btn_new_file.setToolTip("New Source File (Ctrl+Shift+N)")
        self.btn_new_file.setAccessibleName("New source file")
        self.btn_new_file.clicked.connect(self.new_file_requested.emit)
        tl.addWidget(self.btn_new_file)

        self.btn_overflow = QToolButton(tab_strip)
        chrome.decorate(self.btn_overflow, "chevron-down")
        self.btn_overflow.setToolTip("All Open Tabs")
        self.btn_overflow.setAccessibleName("All open tabs menu")
        self.btn_overflow.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._overflow_menu = QMenu(self.btn_overflow)
        self._overflow_menu.aboutToShow.connect(self._populate_overflow_menu)
        self.btn_overflow.setMenu(self._overflow_menu)
        tl.addWidget(self.btn_overflow)

        self.btn_snippets = QToolButton(tab_strip)
        self.btn_snippets.setText("Snippets")
        self.btn_snippets.setToolTip("Insert a classroom snippet")
        chrome.decorate(self.btn_snippets, "file-code")
        self.btn_snippets.setAccessibleName("Insert classroom snippet")
        self.btn_snippets.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._snippets_menu = QMenu(self.btn_snippets)
        self._snippets_menu.aboutToShow.connect(self._populate_snippets_menu)
        self.btn_snippets.setMenu(self._snippets_menu)

        self.btn_checkpoints = QToolButton(tab_strip)
        self.btn_checkpoints.setText("Checkpoints")
        self.btn_checkpoints.setToolTip("Save or restore a named code checkpoint")
        chrome.decorate(self.btn_checkpoints, "flag")
        self.btn_checkpoints.setAccessibleName("Code checkpoints menu")
        self.btn_checkpoints.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._checkpoints_menu = QMenu(self.btn_checkpoints)
        self._checkpoints_menu.aboutToShow.connect(self._populate_checkpoints_menu)
        self.btn_checkpoints.setMenu(self._checkpoints_menu)
        self.tab_strip = tab_strip
        tab_strip.installEventFilter(self)

        # Reference Bar (shown when references are attached or quick attach)
        self.ref_bar = QFrame(self.code_page)
        self.ref_bar.setObjectName("subStrip")
        self.ref_bar.setFixedHeight(34)
        rl = QHBoxLayout(self.ref_bar)
        rl.setContentsMargins(12, 0, 6, 0)
        rl.setSpacing(6)
        self.lbl_refs = QLabel("No reference", tab_strip)
        self.lbl_refs.setObjectName("referenceChip")
        self.lbl_refs.setToolTip("Reference files attached to this project")
        tl.insertWidget(tl.indexOf(self.btn_new_file), self.lbl_refs)

        self.chk_ref_diffs = QCheckBox("Differences", self.ref_bar)
        self.chk_ref_diffs.setToolTip("Show structural differences against the reference")
        self.chk_ref_diffs.setChecked(True)
        self.chk_ref_diffs.setAccessibleName("Show structural differences against reference")
        self.chk_ref_diffs.toggled.connect(self.show_differences_toggled.emit)
        rl.addWidget(self.chk_ref_diffs)

        self.btn_compare_ref = QPushButton("Compare…", self.ref_bar)
        self.btn_compare_ref.setAccessibleName("Compare with reference file")
        self.btn_compare_ref.clicked.connect(self.compare_reference_requested.emit)
        self.btn_compare_ref.setObjectName("ghostButton")
        chrome.decorate(self.btn_compare_ref, "git-compare")
        rl.addWidget(self.btn_compare_ref)

        self.btn_attach_ref = QPushButton("Attach Reference…", self.ref_bar)
        self.btn_attach_ref.setAccessibleName("Attach reference code file")
        self.btn_attach_ref.clicked.connect(self.attach_reference_requested.emit)
        self.btn_attach_ref.setObjectName("ghostButton")
        self.btn_attach_ref.setText("Attach…")
        self.btn_attach_ref.setToolTip("Attach a reference code file")
        chrome.decorate(self.btn_attach_ref, "paperclip")
        rl.addWidget(self.btn_attach_ref)
        # v2.0 (spec 2.6): Snippets / Checkpoints / Compare / Attach / Differences live in the
        # ribbon's Code group; the window re-hosts them. The strip is one clean row of tabs.
        self.ref_bar.hide()
        cl.addWidget(tab_strip)

        # Read-Only Reference Banner (shown when viewing a read-only reference buffer)
        self.ro_banner = QFrame(self.code_page)
        self.ro_banner.setObjectName("bannerInfo")
        rol = QHBoxLayout(self.ro_banner)
        rol.setContentsMargins(10, 4, 10, 4)
        self.lbl_ro = QLabel(
            "Read-only reference file — protected so original teaching reference stays intact.",
            self.ro_banner,
        )
        self.lbl_ro.setWordWrap(True)
        self.btn_copy_ro = QPushButton("Copy to Project (src/)", self.ro_banner)
        self.btn_copy_ro.setAccessibleName("Copy reference file into writable src folder")
        self.btn_copy_ro.clicked.connect(self._on_copy_reference_clicked)
        rol.addWidget(self.lbl_ro, 1)
        rol.addWidget(self.btn_copy_ro)
        self.ro_banner.hide()
        cl.addWidget(self.ro_banner)

        # Editor + Empty State + Annotation Overlay + Floating Find Overlay
        self.editor_host = QWidget(self.code_page)
        ehl = QVBoxLayout(self.editor_host)
        ehl.setContentsMargins(0, 0, 0, 0)
        ehl.setSpacing(0)

        self.editor = CodeEditor(C_PROFILE, suggestion_machine, self.editor_host)
        if suggestion_machine is not None:
            self.editor.set_machine(
                suggestion_machine,
                has_references=has_references,
                reference_set_version=reference_version,
            )
        self.editor.revision_changed.connect(self._on_editor_revision_changed)
        self.editor.caret_moved.connect(self._on_editor_caret_moved)
        self.editor.read_only_edit_attempted.connect(lambda: self.ro_banner.setVisible(True))
        ehl.addWidget(self.editor, 1)

        self.empty_code_card = QFrame(self.editor_host)
        ecl = QVBoxLayout(self.empty_code_card)
        ecl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_empty = QLabel("No code file open.", self.empty_code_card)
        btn_empty_new = QPushButton("Create Source File…", self.empty_code_card)
        btn_empty_new.setObjectName("primaryButton")
        btn_empty_new.clicked.connect(self.new_file_requested.emit)
        ecl.addWidget(lbl_empty)
        ecl.addWidget(btn_empty_new)
        self.empty_code_card.hide()
        ehl.addWidget(self.empty_code_card, 1)

        self.code_overlay = AnnotationOverlay(
            TargetPane.CODE,
            self._clock,
            self._scheduler,
            {},
            self.editor_host,
        )
        self.code_overlay.raise_()

        # Floating Find/Replace overlay (Slice I, spec 2.13)
        self.find_overlay = FindOverlay(self.editor, self.editor_host)
        self.find_bar = self.find_overlay
        self.find_input = self.find_overlay.ed_find
        self.replace_input = self.find_overlay.ed_replace
        self.lbl_find_count = self.find_overlay.lbl_count
        self.chk_case = self.find_overlay.chk_case
        self.chk_word = self.find_overlay.chk_word
        self.btn_replace_all = self.find_overlay.btn_replace_all

        # A tool page takes the place of the code, or sits beside it (BESIDE_CODE).
        self.tool_split = QSplitter(Qt.Orientation.Horizontal, self.code_page)
        self.tool_split.setChildrenCollapsible(False)
        self.tool_split.addWidget(self.editor_host)
        self.tool_stack = QStackedWidget(self.tool_split)
        self.tool_stack.setObjectName("labToolHost")
        self.tool_stack.setMinimumSize(100, 60)
        self.tool_stack.hide()
        self.tool_split.addWidget(self.tool_stack)
        self.tool_split.installEventFilter(self)
        self.editor_host.installEventFilter(self)
        cl.addWidget(self.tool_split, 1)
        self.stack.addWidget(self.code_page)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Resize:
            if obj is getattr(self, "tab_strip", None):
                self._fit_tab_strip()
            elif obj is getattr(self, "tool_split", None) and self._active_tool in BESIDE_CODE:
                self._place_beside_code()
            elif obj is getattr(self, "editor_host", None) and hasattr(self, "image_overlay"):
                self._sync_overlay_geometries()
        return super().eventFilter(obj, event)

    # -- Notes Page -------------------------------------------------------

    def _build_notes_page(self) -> None:
        self.notes_page = QWidget(self)
        nl = QVBoxLayout(self.notes_page)
        nl.setContentsMargins(0, 0, 0, 0)
        nl.setSpacing(0)

        self.notes_view = NotesView(self.notes_page)
        self._notes_save_timer = QTimer(self)
        self._notes_save_timer.setSingleShot(True)
        self._notes_save_timer.setInterval(400)
        self._notes_save_timer.timeout.connect(lambda: self.notes_edited.emit(self.notes_view.text()))
        self.notes_view.text_changed.connect(lambda _rev: self._notes_save_timer.start())
        self.notes_view.slide_linked.connect(self.slide_link_requested.emit)
        self.notes_view.set_mode("split")  # matches the segmented control's default
        self.notes_find_overlay = FindOverlay(self.notes_view.editor, self.notes_view)
        bar = QFrame(self.notes_page)
        bar.setObjectName("tabStrip")
        bar.setFixedHeight(36)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(6, 0, 6, 0)
        self.notes_mode_buttons: dict[str, QToolButton] = {}
        for label, key in NOTES_MODES:
            b = QToolButton(bar)
            b.setText(label)
            b.setCheckable(True)
            b.setMinimumSize(b.fontMetrics().horizontalAdvance(label) + 24, 26)
            b.setAccessibleName(f"Notes: {label}")
            b.clicked.connect(lambda _c=False, m=key: self.notes_view.set_mode(m))
            self.notes_mode_buttons[key] = b
        bl.addWidget(chrome.segmented(bar, list(self.notes_mode_buttons.values())))
        group = QButtonGroup(bar)  # one is always marked, also when it is clicked again
        for b in self.notes_mode_buttons.values():
            group.addButton(b)
        bl.addStretch(1)
        nl.addWidget(bar)
        nl.addWidget(self.notes_view, 1)
        # v2.0 (spec 2.5): the Markdown tools live in the ribbon's contextual Notes group.
        self.notes_tools = NotesRibbonControls(self.notes_view, link_to_slide=self._link_notes_to_current_slide, parent=self)
        self.notes_tools.hide()
        self._notes_mode_group = self.notes_tools._mode_group
        self.notes_view.mode_changed.connect(self._sync_notes_mode)
        self._sync_notes_mode("split")
        self.stack.addWidget(self.notes_page)

    def _sync_notes_mode(self, mode: str) -> None:
        for buttons in (self.notes_mode_buttons, self.notes_tools.mode_buttons):
            for key, b in buttons.items():
                b.setChecked(key == mode)

    def flush_pending_notes(self) -> None:
        """Immediately emit any debounced notes edit before closing or switching projects."""
        if self._notes_save_timer.isActive():
            self._notes_save_timer.stop()
            self.notes_edited.emit(self.notes_view.text())

    # -- Whiteboard Page --------------------------------------------------

    # -- Handwriting cleaner (ink refinement) ------------------------------------

    def _build_ink_tidy(self, bar: QWidget, lay: QHBoxLayout) -> None:
        """The "Aa" menu: auto-tidy toggle, writing size, strength, tidy / preview / restore."""
        # Icon-only like its neighbours: the crowded Split-layout toolbar squeezed an "Aa" text
        # button below its text width, so the button showed nothing at all.
        self.btn_wb_tidy = chrome.tool_button(
            bar, icon="sparkles", tip="Tidy handwriting: smoother, level, readable writing", checkable=True, icon_only=True
        )
        self.btn_wb_tidy.setAccessibleName("Tidy handwriting")
        self.btn_wb_tidy.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_wb_tidy.setStyleSheet("QToolButton::menu-indicator { image: none; width: 0px; }")
        menu = QMenu(self.btn_wb_tidy)
        self.wb_tidy_menu = menu
        self.act_tidy_auto = menu.addAction("Auto-tidy handwriting")
        self.act_tidy_auto.setCheckable(True)
        self.act_tidy_auto.setToolTip("Tidy each word about a second after you stop writing")
        self.act_tidy_auto.toggled.connect(lambda _on: self._ink_refine_from_menu())
        size_menu = menu.addMenu("Writing size")
        self._tidy_size_group = QActionGroup(size_menu)
        self.act_tidy_sizes: dict[int, object] = {}
        for px in INK_SIZES:
            act = size_menu.addAction(f"{px} px")
            act.setCheckable(True)
            act.setData(px)
            self._tidy_size_group.addAction(act)
            self.act_tidy_sizes[px] = act
        strength_menu = menu.addMenu("Strength")
        self._tidy_strength_group = QActionGroup(strength_menu)
        self.act_tidy_strengths: dict[str, object] = {}
        for key in INK_STRENGTHS:
            act = strength_menu.addAction(INK_STRENGTH_LABELS[key])
            act.setCheckable(True)
            act.setData(key)
            self._tidy_strength_group.addAction(act)
            self.act_tidy_strengths[key] = act
        self._tidy_size_group.triggered.connect(lambda _a: self._ink_refine_from_menu())
        self._tidy_strength_group.triggered.connect(lambda _a: self._ink_refine_from_menu())
        menu.addSeparator()
        self.act_tidy_now = menu.addAction("Tidy Now", lambda: self.whiteboard.tidy_now())
        self.act_tidy_preview = menu.addAction("Preview Tidy", lambda: self.whiteboard.preview_tidy())
        self.act_tidy_restore = menu.addAction("Restore Original Writing", lambda: self.whiteboard.restore_original_writing())
        menu.aboutToShow.connect(self._sync_tidy_menu)
        menu.aboutToHide.connect(lambda: self.btn_wb_tidy.setChecked(self.whiteboard.refine_enabled))
        self.btn_wb_tidy.setMenu(menu)
        lay.addWidget(self.btn_wb_tidy)
        # Accept / Cancel for a preview (only visible while one is shown)
        # Accept / Cancel get a row of their own under the toolbar: in the toolbar itself there
        # was no room left at normal window sizes and the two buttons were squeezed out of sight.
        self.wb_tidy_bar = QWidget(bar.parentWidget())
        self.wb_tidy_bar.setObjectName("tidyPreviewBar")
        tl = QHBoxLayout(self.wb_tidy_bar)
        tl.setContentsMargins(8, 2, 8, 2)
        tl.setSpacing(6)
        tl.addWidget(QLabel("Tidy preview (blue): keep it?", self.wb_tidy_bar))
        self.btn_tidy_accept = chrome.tool_button(self.wb_tidy_bar, text="Accept tidy", tip="Keep the tidied writing (Ctrl+Z undoes it)")
        self.btn_tidy_accept.setAccessibleName("Accept the tidy preview")
        self.btn_tidy_cancel = chrome.tool_button(self.wb_tidy_bar, text="Cancel", tip="Keep the writing as it was")
        self.btn_tidy_cancel.setAccessibleName("Cancel the tidy preview")
        for b in (self.btn_tidy_accept, self.btn_tidy_cancel):
            b.hide()
            tl.addWidget(b)
        tl.addStretch(1)
        self.wb_tidy_bar.hide()

    def _wire_ink_tidy(self) -> None:
        wb = self.whiteboard
        self.btn_tidy_accept.clicked.connect(lambda: wb.accept_preview())
        self.btn_tidy_cancel.clicked.connect(lambda: wb.cancel_preview())
        wb.preview_changed.connect(self._on_tidy_preview_changed)
        self.set_ink_refine(False, 24, "balanced", emit=False)

    def _on_tidy_preview_changed(self, active: bool) -> None:
        self.btn_tidy_accept.setVisible(active)
        self.btn_tidy_cancel.setVisible(active)
        self.wb_tidy_bar.setVisible(active)

    def _sync_tidy_menu(self) -> None:
        wb = self.whiteboard
        self.act_tidy_auto.blockSignals(True)
        self.act_tidy_auto.setChecked(wb.refine_enabled)
        self.act_tidy_auto.blockSignals(False)
        self.act_tidy_sizes[wb.refine_settings.size_px].setChecked(True)
        self.act_tidy_strengths[wb.refine_settings.strength].setChecked(True)
        has_ink = any(getattr(i, "points", None) is not None for i in wb._doc.items)
        self.act_tidy_now.setEnabled(has_ink)
        self.act_tidy_preview.setEnabled(has_ink and not wb.refine_enabled)
        self.act_tidy_restore.setEnabled(wb.tidied_count() > 0)

    def _ink_refine_from_menu(self) -> None:
        size_act = self._tidy_size_group.checkedAction()
        strength_act = self._tidy_strength_group.checkedAction()
        size = int(size_act.data()) if size_act is not None else self.whiteboard.refine_settings.size_px
        strength = str(strength_act.data()) if strength_act is not None else self.whiteboard.refine_settings.strength
        self.set_ink_refine(self.act_tidy_auto.isChecked(), size, strength)

    def set_ink_refine(self, enabled: bool, size: object, strength: object, *, emit: bool = True) -> None:
        """Apply the handwriting-cleaner choices (from the menu or from saved settings)."""
        settings = RefineSettings.coerce(size, strength)
        self.whiteboard.set_refine(bool(enabled), settings)
        self.btn_wb_tidy.setChecked(bool(enabled))
        label = INK_STRENGTH_LABELS[settings.strength]
        state = "on" if enabled else "off"
        self.btn_wb_tidy.setToolTip(f"Tidy handwriting (auto-tidy {state}, {settings.size_px} px, {label})")
        if emit:
            self.ink_refine_changed.emit(bool(enabled), settings.size_px, settings.strength)

    def lay_out_hidden_page(self, page: QWidget) -> None:
        """Give a page that is not open here the size it would have. A stack only sizes its open
        page, so the projector would otherwise get a tiny picture stretched over the wall."""
        if page is not self.stack.currentWidget() and page.size() != self.stack.size():
            page.resize(self.stack.size())

    def _build_board_page(self) -> None:
        self.board_page = QWidget(self)
        bl = QVBoxLayout(self.board_page)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)

        wb_bar = QFrame(self.board_page)
        wb_bar.setObjectName("tabStrip")
        wb_bar.setFixedHeight(40)
        wbl = QHBoxLayout(wb_bar)
        wbl.setContentsMargins(6, 0, 6, 0)
        wbl.setSpacing(2)

        self._wb_tool_group = QButtonGroup(self)
        self._wb_tool_group.setExclusive(True)
        self._wb_tool_buttons: dict[str, QToolButton] = {}
        for label, tool_id, icon in (
            ("Pen", "pen", "pen-tool"),
            ("Highlighter", "highlighter", "highlighter"),
            ("Eraser", "eraser", "eraser"),
            ("Rectangle", "rect", "square"),
            ("Ellipse", "ellipse", "circle"),
            ("Line", "line", "minus"),
            ("Arrow", "arrow", "arrow-up-right"),
            ("Text", "text", "type"),
        ):
            tb = chrome.tool_button(wb_bar, icon=icon, tip=label, checkable=True)
            tb.setAccessibleName(f"Whiteboard {label} tool")
            if tool_id == "pen":
                tb.setChecked(True)
            self._wb_tool_group.addButton(tb)
            self._wb_tool_buttons[tool_id] = tb
            tb.clicked.connect(lambda _c=False, t=tool_id: self.whiteboard.set_tool(t))
            wbl.addWidget(tb)

        # P2-20: maths symbol stamps (click places the chosen symbol in the current ink).
        # Two plain buttons instead of a split button (which the theme cannot draw cleanly):
        # the symbol button picks the Stamp tool, the chevron opens a grid of symbols.
        self.btn_wb_stamp = chrome.tool_button(wb_bar, text=MATH_STAMPS[0], tip="Maths symbol stamp: click the board to place it", checkable=True)
        self.btn_wb_stamp.setAccessibleName("Whiteboard maths symbol stamp")
        self.btn_wb_stamp.setMinimumWidth(30)
        self.btn_wb_stamp.clicked.connect(lambda _c=False: self._choose_stamp(self.whiteboard.stamp))
        self._wb_tool_group.addButton(self.btn_wb_stamp)
        self._wb_tool_buttons["stamp"] = self.btn_wb_stamp
        wbl.addWidget(self.btn_wb_stamp)
        self.btn_wb_stamp_pick = chrome.tool_button(wb_bar, icon="chevron-down", tip="Choose the maths symbol", icon_only=True)
        self.btn_wb_stamp_pick.setAccessibleName("Choose the whiteboard maths symbol")
        self.stamp_menu = self._build_stamp_palette(self.btn_wb_stamp_pick)
        self.btn_wb_stamp_pick.setMenu(self.stamp_menu)
        self.btn_wb_stamp_pick.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_wb_stamp_pick.setStyleSheet("QToolButton::menu-indicator { image: none; width: 0px; }")
        wbl.addWidget(self.btn_wb_stamp_pick)
        wbl.addWidget(chrome.divider(wb_bar))

        # Colour swatches drive a hidden combo that keeps the token key for the pen.
        self.wb_color_combo = QComboBox(wb_bar)
        self.wb_color_combo.setAccessibleName("Whiteboard stroke color")
        self.wb_color_combo.hide()
        self._wb_swatch_group = QButtonGroup(self)
        self._wb_swatch_group.setExclusive(True)
        self._wb_swatches: list[tuple[QToolButton, str]] = []
        for i, (label, tok_key) in enumerate((
            ("Ink", "text"),
            ("Blue", "accent"),
            ("Red", "error"),
            ("Green", "success"),
            ("Amber", "warning"),
        )):
            self.wb_color_combo.addItem(label, tok_key)
            sw = QToolButton(wb_bar)
            sw.setObjectName("swatch")
            sw.setCheckable(True)
            sw.setChecked(i == 0)
            sw.setToolTip(f"{label} ink")
            sw.setAccessibleName(f"{label} ink colour")
            sw.setFixedSize(24, 24)
            sw.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            sw.clicked.connect(lambda _c=False, idx=i: self.wb_color_combo.setCurrentIndex(idx))
            self._wb_swatch_group.addButton(sw)
            self._wb_swatches.append((sw, tok_key))
            wbl.addWidget(sw)
        self.wb_color_combo.currentIndexChanged.connect(self._update_wb_pen)

        self.wb_width_combo = QComboBox(wb_bar)
        self.wb_width_combo.setAccessibleName("Whiteboard stroke width")
        self.wb_width_combo.setToolTip("Stroke width")
        for label, w_val in (("Thin", 2.0), ("Medium", 4.0), ("Bold", 8.0)):
            self.wb_width_combo.addItem(label, w_val)
        self.wb_width_combo.setCurrentIndex(1)
        # Size to the longest label so "Medium" is never clipped at the 14px UI font.
        self.wb_width_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.wb_width_combo.currentIndexChanged.connect(self._update_wb_pen)
        wbl.addSpacing(4)
        wbl.addWidget(self.wb_width_combo)

        wbl.addStretch(1)
        self.btn_wb_undo = chrome.tool_button(wb_bar, icon="undo", tip="Undo stroke (Ctrl+Z)")
        self.btn_wb_undo.setAccessibleName("Undo whiteboard stroke")
        self.btn_wb_undo.clicked.connect(lambda: self.whiteboard.undo())
        wbl.addWidget(self.btn_wb_undo)

        self.btn_wb_redo = chrome.tool_button(wb_bar, icon="redo", tip="Redo stroke (Ctrl+Y)")
        self.btn_wb_redo.setAccessibleName("Redo whiteboard stroke")
        self.btn_wb_redo.clicked.connect(lambda: self.whiteboard.redo())
        wbl.addWidget(self.btn_wb_redo)

        # P2-20: board zoom and an app-independent light/dark board.
        self.btn_wb_zoom_out = chrome.tool_button(wb_bar, icon="zoom-out", tip="Zoom out (Ctrl+wheel)")
        self.btn_wb_zoom_out.clicked.connect(lambda: self.whiteboard.zoom_out())
        wbl.addWidget(self.btn_wb_zoom_out)
        self.btn_wb_zoom_reset = chrome.tool_button(wb_bar, text="100 %", tip="Reset zoom")
        self.btn_wb_zoom_reset.setAccessibleName("Whiteboard zoom; click to reset")
        self.btn_wb_zoom_reset.clicked.connect(lambda: self.whiteboard.reset_zoom())
        wbl.addWidget(self.btn_wb_zoom_reset)
        self.btn_wb_zoom_in = chrome.tool_button(wb_bar, icon="zoom-in", tip="Zoom in (Ctrl+wheel)")
        self.btn_wb_zoom_in.clicked.connect(lambda: self.whiteboard.zoom_in())
        wbl.addWidget(self.btn_wb_zoom_in)
        self.btn_wb_theme = chrome.tool_button(wb_bar, icon="moon", tip="Dark board (independent of the app theme)")
        self.btn_wb_theme.setAccessibleName("Toggle light or dark board")
        self.btn_wb_theme.clicked.connect(self.toggle_board_theme)
        wbl.addWidget(self.btn_wb_theme)
        wbl.addWidget(chrome.divider(wb_bar))

        self.btn_wb_clear = chrome.tool_button(wb_bar, icon="trash", tip="Clear the board (click twice)")
        self.btn_wb_clear.setAccessibleName("Clear the board")
        self._clear_armed = False
        self._clear_timer = QTimer(self)
        self._clear_timer.setSingleShot(True)
        self._clear_timer.setInterval(3000)
        self._clear_timer.timeout.connect(self._disarm_clear)
        self.btn_wb_clear.clicked.connect(self._on_clear_board_clicked)
        wbl.addWidget(self.btn_wb_clear)

        self._build_ink_tidy(wb_bar, wbl)

        # P3-26: trace over a picture, and show the board on the Stage as a slide
        self.btn_wb_trace = chrome.tool_button(wb_bar, icon="layers", tip="Trace over a picture…")
        self.btn_wb_trace.setAccessibleName("Trace over a picture")
        self.btn_wb_trace.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.wb_trace_menu = QMenu(self.btn_wb_trace)
        self.wb_trace_menu.addAction("Current Slide", lambda: self.trace_over_requested.emit("slide"))
        self.wb_trace_menu.addAction("Open Image (Image mode)", lambda: self.trace_over_requested.emit("image"))
        self.wb_trace_menu.addAction("Image File…", lambda: self.trace_over_requested.emit("file"))
        self.wb_trace_menu.addSeparator()
        self.wb_opacity = QSlider(Qt.Orientation.Horizontal)
        self.wb_opacity.setRange(5, 100)
        self.wb_opacity.setValue(35)
        self.wb_opacity.setAccessibleName("Underlay opacity")
        self.wb_opacity.setToolTip("Underlay opacity")
        self.wb_opacity.valueChanged.connect(lambda v: self.whiteboard.set_underlay_opacity(v / 100.0))
        op_act = QWidgetAction(self.wb_trace_menu)
        op_act.setDefaultWidget(self.wb_opacity)
        self.wb_trace_menu.addAction(op_act)
        self.wb_trace_menu.addAction("Remove Underlay", lambda: self.trace_over_requested.emit("remove"))
        self.btn_wb_trace.setMenu(self.wb_trace_menu)
        wbl.addWidget(self.btn_wb_trace)

        self.btn_wb_stage = chrome.tool_button(wb_bar, icon="presentation", tip="Send board to Stage as a temporary slide")
        self.btn_wb_stage.setAccessibleName("Send whiteboard to Stage")
        self.btn_wb_stage.clicked.connect(lambda: self.send_to_stage_requested.emit("board"))
        wbl.addWidget(self.btn_wb_stage)

        self.btn_wb_export = chrome.tool_button(wb_bar, icon="download", tip="Export board as PNG…")
        self.btn_wb_export.setAccessibleName("Export whiteboard as PNG")
        self.btn_wb_export.clicked.connect(self._export_whiteboard_png)
        wbl.addWidget(self.btn_wb_export)

        # v2.0 (spec 2.4): the window re-hosts these tools in the ribbon's Whiteboard group, so
        # the canvas keeps its full area.
        self.wb_bar = wb_bar
        wb_bar.hide()
        bl.addWidget(self.wb_tidy_bar)

        self.wb_host = QWidget(self.board_page)
        wbhl = QVBoxLayout(self.wb_host)
        wbhl.setContentsMargins(0, 0, 0, 0)
        self.whiteboard = WhiteboardView(WhiteboardDoc(), {}, self.wb_host)
        self.whiteboard.changed.connect(lambda: self.whiteboard_edited.emit(self.whiteboard._doc))
        self.whiteboard.zoom_changed.connect(lambda z: self.btn_wb_zoom_reset.setText(f"{int(round(z * 100))} %"))
        self._wire_ink_tidy()
        self._board_theme = "auto"  # "auto" follows the app; "light" / "dark" are fixed
        self._board_palettes: dict[str, dict[str, str]] = {}
        wbhl.addWidget(self.whiteboard, 1)

        self.board_overlay = AnnotationOverlay(
            TargetPane.WHITEBOARD,
            self._clock,
            self._scheduler,
            {},
            self.wb_host,
        )
        self.board_overlay.raise_()
        bl.addWidget(self.wb_host, 1)
        self.stack.addWidget(self.board_page)

    # -- Image Page -------------------------------------------------------

    def _build_image_page(self) -> None:
        self.image_page = QWidget(self)
        il = QVBoxLayout(self.image_page)
        il.setContentsMargins(0, 0, 0, 0)
        il.setSpacing(0)

        im_bar = QFrame(self.image_page)
        im_bar.setObjectName("tabStrip")
        im_bar.setFixedHeight(40)
        iml = QHBoxLayout(im_bar)
        iml.setContentsMargins(6, 0, 6, 0)
        iml.setSpacing(4)

        self.image_combo = QComboBox(im_bar)
        self.image_combo.setAccessibleName("Project image selector")
        self.image_combo.currentIndexChanged.connect(self._on_image_selected)
        iml.addWidget(self.image_combo, 1)

        btn_imp_img = QPushButton("Import…", im_bar)
        btn_imp_img.setObjectName("ghostButton")
        btn_imp_img.setToolTip("Import an image into this project")
        chrome.decorate(btn_imp_img, "upload")
        btn_imp_img.clicked.connect(self.import_image_requested.emit)
        iml.addWidget(btn_imp_img)

        iml.addWidget(chrome.divider(im_bar))
        btn_fit = chrome.tool_button(im_bar, icon="scan", tip="Fit to view")
        btn_fit.clicked.connect(lambda: self.image_view.fit())
        iml.addWidget(btn_fit)

        btn_100 = chrome.tool_button(im_bar, text="1:1", tip="Actual size (100%)")
        btn_100.clicked.connect(lambda: self.image_view.reset())
        iml.addWidget(btn_100)

        btn_zout = chrome.tool_button(im_bar, icon="zoom-out", tip="Zoom out")
        btn_zout.clicked.connect(lambda: self.image_view.zoom_by(1 / 1.25))
        iml.addWidget(btn_zout)

        btn_zin = chrome.tool_button(im_bar, icon="zoom-in", tip="Zoom in")
        btn_zin.clicked.connect(lambda: self.image_view.zoom_by(1.25))
        iml.addWidget(btn_zin)

        self.lbl_img_zoom = QLabel("100%", im_bar)
        self.lbl_img_zoom.setObjectName("mutedLabel")
        self.lbl_img_zoom.setMinimumWidth(40)
        iml.addWidget(self.lbl_img_zoom)

        self.btn_img_stage = chrome.tool_button(im_bar, icon="presentation", tip="Send image to Stage as a temporary slide")
        self.btn_img_stage.setAccessibleName("Send image to Stage")
        self.btn_img_stage.clicked.connect(lambda: self.send_to_stage_requested.emit("image"))
        iml.addWidget(self.btn_img_stage)

        lbl_img_ro = chrome.chip(im_bar, "Read-only", "chip")
        lbl_img_ro.setToolTip("Annotations never change the source image file")
        iml.addWidget(lbl_img_ro)
        # v2.0 (spec 2.4 / FIG C07): the window hosts Image controls in Home's Image group.
        self.im_bar = im_bar
        im_bar.hide()

        self.img_host = QWidget(self.image_page)
        imhl = QVBoxLayout(self.img_host)
        imhl.setContentsMargins(0, 0, 0, 0)
        self.image_view = ImageView(self.img_host)
        self.image_view.zoom_changed.connect(lambda z: self.lbl_img_zoom.setText(f"{round(z * 100)}%"))
        imhl.addWidget(self.image_view, 1)

        self.image_empty = QFrame(self.img_host)
        el = QVBoxLayout(self.image_empty)
        el.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.setSpacing(10)
        e_title = QLabel("No images in this project yet", self.image_empty)
        e_title.setObjectName("sectionTitle")
        e_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        e_body = QLabel("Import a diagram or screenshot to show it beside your slides.\nThe original file is never changed — annotations float on top.", self.image_empty)
        e_body.setObjectName("mutedLabel")
        e_body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        e_body.setWordWrap(True)
        e_btn = QPushButton("Import image…", self.image_empty)
        e_btn.setObjectName("primaryButton")
        chrome.decorate(e_btn, "upload", role="on-accent")
        e_btn.clicked.connect(self.import_image_requested.emit)
        el.addWidget(e_title)
        el.addWidget(e_body)
        el.addWidget(e_btn, 0, Qt.AlignmentFlag.AlignCenter)
        imhl.addWidget(self.image_empty, 1)
        self.image_combo.setPlaceholderText("No images")
        self.image_view.hide()

        self.image_overlay = AnnotationOverlay(
            TargetPane.IMAGE,
            self._clock,
            self._scheduler,
            {},
            self.img_host,
        )
        self.image_overlay.set_content_rect_provider(self._image_content_rect)
        self.image_view.view_changed.connect(self.image_overlay.update)
        self.image_overlay.raise_()
        il.addWidget(self.img_host, 1)
        self.stack.addWidget(self.image_page)

    # -- Palette & Overlay Coordination -----------------------------------

    def active_overlay(self) -> AnnotationOverlay:
        if self._mode is WorkbenchMode.BOARD:
            return self.board_overlay
        if self._mode is WorkbenchMode.IMAGE:
            return self.image_overlay
        return self.code_overlay

    def _wire_palette(self) -> None:
        self.palette_overlay.tool_selected.connect(self._apply_palette_tool)
        self.palette_overlay.brush_selected.connect(self._apply_palette_brush)
        self.palette_overlay.duration_selected.connect(self._apply_palette_duration)
        self.palette_overlay.clear_requested.connect(lambda: self.active_overlay().clear_all())
        self.palette_overlay.pin_requested.connect(lambda: self.active_overlay().pin_last_mark())
        self.palette_overlay.exit_requested.connect(self._end_annotation_session)
        self.palette_overlay.spotlight_toggled.connect(lambda on: self.btn_spot.setChecked(on))
        self.palette_overlay.spotlight_pin_toggled.connect(
            lambda: self.active_overlay().toggle_spotlight_pin()
        )
        self.palette_overlay.spotlight_config_changed.connect(self._apply_spotlight_cfg)
        for ov in (self.code_overlay, self.board_overlay, self.image_overlay):
            ov.spotlight_changed.connect(self._on_any_spotlight_changed)

    def _end_annotation_session(self) -> None:
        """Done / Esc: annotate and Spotlight both off, toolbar hidden."""
        self.btn_annot.setChecked(False)
        self.btn_spot.setChecked(False)
        self.palette_overlay.set_session_active(False)

    def _on_workbench_annot_toggled(self, on: bool) -> None:
        ov = self.active_overlay()
        ov.set_armed(on)
        if not on and self.btn_spot.isChecked():
            # Switching annotate off from its button ends the session the toolbar belongs to.
            self.btn_spot.setChecked(False)
        self.palette_overlay.set_session_active(on or ov.spotlight_machine.active)

    def _on_workbench_spotlight_toggled(self, on: bool) -> None:
        ov = self.active_overlay()
        ov.set_spotlight_active(on)
        self.palette_overlay.sync_spotlight_state(ov.spotlight_view_state())
        self.palette_overlay.set_session_active(on or self.btn_annot.isChecked())

    def _on_any_spotlight_changed(self, state) -> None:
        ov = self.active_overlay()
        cur = ov.spotlight_view_state()
        if self.btn_spot.isChecked() != cur.active:
            self.btn_spot.blockSignals(True)
            self.btn_spot.setChecked(cur.active)
            self.btn_spot.blockSignals(False)
        self.palette_overlay.sync_spotlight_state(cur)

    def _apply_palette_tool(self, tool: AnnotationTool) -> None:
        for ov in (self.code_overlay, self.board_overlay, self.image_overlay):
            ov.set_tool(tool)
        if tool is AnnotationTool.SPOTLIGHT:
            self.btn_spot.setChecked(True)

    def _apply_palette_brush(self, key: str) -> None:
        for ov in (self.code_overlay, self.board_overlay, self.image_overlay):
            ov.set_brush(key)

    def _apply_palette_duration(self, seconds: Optional[float]) -> None:
        for ov in (self.code_overlay, self.board_overlay, self.image_overlay):
            ov.set_duration(seconds)

    def _apply_spotlight_cfg(self, cfg) -> None:
        for ov in (self.code_overlay, self.board_overlay, self.image_overlay):
            ov.configure_spotlight(cfg)

    # -- Public API for MainWindow ----------------------------------------

    @property
    def mode(self) -> WorkbenchMode:
        return self._mode

    def set_mode(self, mode: WorkbenchMode) -> None:
        self._mode = WorkbenchMode(mode)
        idx = {
            WorkbenchMode.CODE: 0,
            WorkbenchMode.NOTES: 1,
            WorkbenchMode.BOARD: 2,
            WorkbenchMode.IMAGE: 3,
        }[self._mode]
        from ui import motion

        prev_pix = None
        if self.stack.currentIndex() != idx and self.stack.isVisible() and motion.duration_for("t-fast") > 0:
            prev_pix = self.stack.grab()
        self.stack.setCurrentIndex(idx)
        if prev_pix is not None:
            motion.crossfade_widget(self.stack, prev_pix, token="t-fast")
        btn = {
            WorkbenchMode.CODE: self.btn_mode_code,
            WorkbenchMode.NOTES: self.btn_mode_notes,
            WorkbenchMode.BOARD: self.btn_mode_board,
            WorkbenchMode.IMAGE: self.btn_mode_image,
        }[self._mode]
        if not btn.isChecked():
            btn.setChecked(True)
        self.header.set_title(btn.text())
        self._sync_overlay_geometries()
        self.mode_changed.emit(self._mode)

    def apply_theme(self, colors: dict[str, str], annot_colors: dict[str, str], spot_tokens: dict[str, object]) -> None:
        self._colors = dict(colors)
        self._annot_colors = dict(annot_colors)
        self.editor.set_colors(colors)
        self.notes_view.set_colors(colors)
        self._apply_board_colors()
        for ov in (self.code_overlay, self.board_overlay, self.image_overlay):
            ov.set_colors(annot_colors)
            ov.set_spotlight_tokens(spot_tokens)

    def set_run_active(self, running: bool) -> None:
        from ui import motion

        prev = getattr(self, "_run_active_state", False)
        now = bool(running)
        self.btn_run.setVisible(not now)
        self.btn_stop.setVisible(now)
        self.btn_build.setEnabled(not now)
        if prev != now:
            self._run_active_state = now
            motion.animate_icon_swap(
                self.btn_stop if now else self.btn_run,
                "square" if now else "play",
                role="error" if now else "success",
                size=14,
            )

    def apply_editor_state(
        self,
        state: EditorViewState,
        buffer_reader: Callable[[str], str],
    ) -> None:
        """Synchronize tab bar, reference bar, and active editor document."""
        self._syncing_tabs = True
        try:
            new_paths = [of.path for of in state.open_files]
            new_labels = [
                f"{'🔒 ' if of.read_only else ''}{of.display_name}"
                for of in state.open_files
            ]
            if new_paths == self._tab_paths and self.tab_bar.count() == len(new_paths):
                # Same tabs in the same order: only relabel what changed (dirty dot, lock)
                # instead of tearing the whole bar down on every keystroke.
                for idx, label in enumerate(new_labels):
                    if idx >= len(self._tab_labels) or self._tab_labels[idx] != label:
                        self.tab_bar.setTabText(idx, label)
            elif len(new_paths) == len(self._tab_paths) + 1 and new_paths[:-1] == self._tab_paths and new_labels[:-1] == self._tab_labels:
                idx = self.tab_bar.addTab(new_labels[-1])
                self.tab_bar.setTabToolTip(idx, new_paths[-1])
            elif len(new_paths) == len(self._tab_paths) - 1:
                removed = next(
                    (
                        i
                        for i in range(len(self._tab_paths))
                        if self._tab_paths[:i] + self._tab_paths[i + 1 :] == new_paths
                        and self._tab_labels[:i] + self._tab_labels[i + 1 :] == new_labels
                    ),
                    None,
                )
                if removed is not None:
                    btn = self.tab_bar.close_button(removed)
                    if btn is not None:
                        self.tab_bar.setTabButton(removed, self.tab_bar.ButtonPosition.RightSide, None)
                        btn.setParent(None)
                        btn.deleteLater()
                    self.tab_bar.removeTab(removed)
                else:
                    while self.tab_bar.count() > 0:
                        btn = self.tab_bar.close_button(0)
                        if btn is not None:
                            self.tab_bar.setTabButton(0, self.tab_bar.ButtonPosition.RightSide, None)
                            btn.setParent(None)
                            btn.deleteLater()
                        self.tab_bar.removeTab(0)
                    for idx, (path, label) in enumerate(zip(new_paths, new_labels)):
                        self.tab_bar.addTab(label)
                        self.tab_bar.setTabToolTip(idx, path)
            else:
                while self.tab_bar.count() > 0:
                    btn = self.tab_bar.close_button(0)
                    if btn is not None:
                        self.tab_bar.setTabButton(0, self.tab_bar.ButtonPosition.RightSide, None)
                        btn.setParent(None)
                        btn.deleteLater()
                    self.tab_bar.removeTab(0)
                for idx, (path, label) in enumerate(zip(new_paths, new_labels)):
                    self.tab_bar.addTab(label)
                    self.tab_bar.setTabToolTip(idx, path)
            self._tab_paths = new_paths
            self._tab_labels = new_labels
            for idx, of in enumerate(state.open_files):
                if idx < self.tab_bar.count():
                    self.tab_bar.set_tab_dirty(idx, bool(of.dirty))
            if state.active_path in new_paths:
                active_idx = new_paths.index(state.active_path)
                if self.tab_bar.currentIndex() != active_idx:
                    self.tab_bar.setCurrentIndex(active_idx)
        finally:
            self._syncing_tabs = False

        if state.reference_files:
            self.lbl_refs.setText("Reference: " + ", ".join(state.reference_files))
            self.lbl_refs.setToolTip("\n".join(state.reference_files))
            self.btn_compare_ref.setEnabled(state.active_path is not None)
        else:
            self.lbl_refs.setText("No reference")
            self.lbl_refs.setToolTip("No reference file attached (Attach Reference… in the Code group)")
            self.btn_compare_ref.setEnabled(False)

        self._fit_tab_strip()
        QTimer.singleShot(0, self, self._fit_tab_strip)  # again once the new tabs have their font

        has_tabs = len(state.open_files) > 0 and state.active_path is not None
        self.editor.setVisible(has_tabs)
        self.empty_code_card.setVisible(not has_tabs)
        if not has_tabs:
            self._active_path = None
            self.ro_banner.hide()
            return

        assert state.active_path is not None
        active_meta = next((f for f in state.open_files if f.path == state.active_path), None)
        is_ro = bool(active_meta.read_only) if active_meta else False
        self.ro_banner.setVisible(is_ro)

        epoch = int(getattr(state, "buffer_epoch", 0))
        if self._active_path != state.active_path or self._loaded_epoch != epoch:
            self._loaded_epoch = epoch
            text = buffer_reader(state.active_path)
            prof = self._profile_resolver(state.active_path) or C_PROFILE
            self._loading_buffer = True
            try:
                self._active_path = state.active_path
                self._loaded_text = text
                self.editor.set_profile(prof)
                self.editor.set_reference_mode(is_ro)
                self.editor.set_large_file_mode(len(text) > self._large_file_chars)
                self.editor.setPlainText(text)
            finally:
                self._loading_buffer = False
        else:
            self._loading_buffer = True
            try:
                self.editor.set_reference_mode(is_ro)
            finally:
                self._loading_buffer = False

    def update_gutter_diagnostics(self, items: Sequence[ProblemItem]) -> None:
        if not self._active_path:
            self.editor.set_gutter_markers({})
            return
        markers: dict[int, str] = {}
        for it in items:
            if not _same_file(it.file, self._active_path) or it.dismissed or it.intentional or it.line <= 0:
                continue
            kind = (
                "error"
                if it.category.value == "compiler_error"
                else "warning"
                if it.category.value in ("warning", "incomplete")
                else "difference"
            )
            prev = markers.get(it.line)
            if prev == "error" or (prev == "warning" and kind == "difference"):
                continue
            markers[it.line] = kind
        self.editor.set_gutter_markers(markers)

    def load_project_assets(self, notes_text: str, board_doc: WhiteboardDoc, images: Sequence[Path]) -> None:
        self._notes_save_timer.stop()
        self.notes_view.blockSignals(True)
        self.notes_view.set_text(notes_text)
        self.notes_view.blockSignals(False)
        self.whiteboard.load_doc(board_doc)
        self.refresh_underlay()
        self.set_images(images)

    def refresh_underlay(self) -> None:
        """P3-26: load the trace-over picture named by the board (resolver set by the window)."""
        u = getattr(self.whiteboard._doc, "underlay", None)
        resolver = getattr(self, "underlay_resolver", None)
        path = resolver(u.file) if (u is not None and resolver is not None) else None
        img = QImage(str(path)) if path else None
        self.whiteboard.set_underlay_image(img)
        if u is not None:
            self.wb_opacity.blockSignals(True)
            self.wb_opacity.setValue(round(u.opacity * 100))
            self.wb_opacity.blockSignals(False)

    def current_image_path(self) -> Optional[Path]:
        idx = self.image_combo.currentIndex() if hasattr(self, "image_combo") else -1
        return self._image_paths[idx] if 0 <= idx < len(getattr(self, "_image_paths", [])) else None

    def set_images(self, images: Sequence[Path], select_path: Optional[Path] = None) -> None:
        self._image_paths = list(images)
        self.image_combo.blockSignals(True)
        self.image_combo.clear()
        sel_idx = 0
        for idx, p in enumerate(self._image_paths):
            self.image_combo.addItem(p.name, str(p))
            if select_path is not None and p.resolve() == select_path.resolve():
                sel_idx = idx
        self.image_combo.blockSignals(False)
        if self._image_paths:
            self.image_combo.setCurrentIndex(sel_idx)
            self._on_image_selected(sel_idx)
        self._sync_image_empty_state()

    def _sync_image_empty_state(self) -> None:
        empty = not self._image_paths
        self.image_empty.setVisible(empty)
        self.image_view.setVisible(not empty)
        self.image_combo.setEnabled(not empty)

    def show_find_bar(self, *, replace: bool = False) -> None:
        if self._mode is WorkbenchMode.NOTES:
            self.notes_find_overlay.open_find(replace=replace)
            return
        self.set_mode(WorkbenchMode.CODE)
        self.find_overlay.open_find(replace=replace)

    def prompt_goto_line(self) -> None:
        self.set_mode(WorkbenchMode.CODE)
        max_line = max(1, self.editor.blockCount())
        cur_line = self.editor.textCursor().blockNumber() + 1
        line, ok = QInputDialog.getInt(
            self,
            "Go to Line",
            f"Line number (1–{max_line}):",
            cur_line,
            1,
            max_line,
        )
        if ok:
            self.editor.goto_line(line)

    def _image_content_rect(self) -> tuple[float, float, float, float]:
        if not self.image_view.isVisible():
            return (
                0.0,
                0.0,
                float(max(1, self.image_overlay.width())),
                float(max(1, self.image_overlay.height())),
            )
        r = self.image_view.content_viewport_rect()
        offset = self.image_view.mapTo(self.image_overlay, QPoint(0, 0))
        return (
            float(r.x() + offset.x()),
            float(r.y() + offset.y()),
            float(max(1.0, r.width())),
            float(max(1.0, r.height())),
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_overlay_geometries()

    def _sync_overlay_geometries(self) -> None:
        self.code_overlay.setGeometry(self.editor_host.rect())
        self.board_overlay.setGeometry(self.wb_host.rect())
        self.image_overlay.setGeometry(self.img_host.rect())

    # -- Internal Slots ---------------------------------------------------

    # -- tool tabs (spec 2.6 / 2.7) ------------------------------------------

    def open_tool_tab(self, key: str, page: QWidget, title: str, icon: str) -> None:
        """Open (or bring forward) a tool page as a Lab tab and show it."""
        if key not in self._tool_pages:
            self._tool_pages[key] = page
            self.tool_stack.addWidget(page)
            self._tool_keys.append(key)
            idx = self.tool_tab_bar.addTab(title)
            self.tool_tab_bar.setTabIcon(idx, chrome.icon(icon, role="muted", size=16))
            self.tool_tab_bar.setTabToolTip(idx, title)
            self.tool_tab_bar.show()
        if self._mode is not WorkbenchMode.CODE:
            self.set_mode(WorkbenchMode.CODE)
        self._show_tool(key)

    def close_tool_tab(self, key: str) -> None:
        if key in self._tool_keys:
            self._close_tool_tab_at(self._tool_keys.index(key))

    def has_tool_tab(self, key: str) -> bool:
        return key in self._tool_pages

    @property
    def active_tool(self) -> Optional[str]:
        return self._active_tool

    def _close_tool_tab_at(self, idx: int) -> None:
        if not (0 <= idx < len(self._tool_keys)):
            return
        key = self._tool_keys.pop(idx)
        page = self._tool_pages.pop(key)
        self.tool_stack.removeWidget(page)
        page.setParent(None)  # the owner keeps the page; it can be opened again
        self.tool_tab_bar.removeTab(idx)
        self.tool_tab_bar.setVisible(bool(self._tool_keys))
        self._fit_tab_strip()
        if self._active_tool == key:
            self._show_tool(None)

    def _on_tool_tab_clicked(self, idx: int) -> None:
        if 0 <= idx < len(self._tool_keys):
            self._show_tool(self._tool_keys[idx])

    def show_code(self) -> None:
        """Bring the code to the front, also over a tool page such as the Visualizer."""
        if self._mode is not WorkbenchMode.CODE:
            self.set_mode(WorkbenchMode.CODE)
        if self._active_tool is not None:
            self._show_tool(None)

    def _fit_tab_strip(self) -> None:
        """The names of open files come first: the reference label steps aside when it is tight
        (the status bar and Attach Reference in the toolbar still say what is attached)."""
        strip = self.tab_strip
        widths = [self.tool_tab_bar.tabSizeHint(i).width() for i in range(self.tool_tab_bar.count())]
        tools = sum(widths)
        # One tool: its whole name. More: at least the widest, and the arrows to reach the others.
        self.tool_tab_bar.setMinimumWidth(tools if len(widths) < 2 else min(tools, max(widths) + 40))
        buttons = self.btn_new_file.sizeHint().width() + self.btn_overflow.sizeHint().width() + 24
        files = sum(self.tab_bar.tabSizeHint(i).width() for i in range(self.tab_bar.count()))
        shown = self.tab_bar.count()
        if shown:  # the open file's tab is never pushed out by its neighbours
            self.tab_bar.setMinimumWidth(min(120, self.tab_bar.tabSizeHint(max(0, self.tab_bar.currentIndex())).width()))
        self.lbl_refs.setVisible(strip.width() - tools - buttons - files >= self.lbl_refs.sizeHint().width())
        strip.layout().activate()

    def _show_tool(self, key: Optional[str]) -> None:
        self._active_tool = key if key in self._tool_pages else None
        on = self._active_tool is not None
        if on:
            self.tool_stack.setCurrentWidget(self._tool_pages[self._active_tool])
            i = self._tool_keys.index(self._active_tool)
            if self.tool_tab_bar.currentIndex() != i:
                self.tool_tab_bar.setCurrentIndex(i)
        beside = self._active_tool in BESIDE_CODE
        split_anew = beside and (self.tool_stack.isHidden() or self.editor_host.isHidden())
        self.tool_stack.setVisible(on)
        self.editor_host.setVisible(not on or beside)
        if beside:
            self._place_beside_code(split_anew)
        self.tool_shown.emit(self._active_tool or "")
        self._fit_tab_strip()
        self.tool_tab_bar.setProperty("toolActive", on)
        self.tool_tab_bar.style().unpolish(self.tool_tab_bar)
        self.tool_tab_bar.style().polish(self.tool_tab_bar)

    def _place_beside_code(self, split_anew: bool = False) -> None:
        """Next to the code when the Lab is wide enough for both, under it when it is not."""
        split = self.tool_split
        side = split.width() >= SIDE_BY_SIDE_W
        want = Qt.Orientation.Horizontal if side else Qt.Orientation.Vertical
        if split.orientation() != want:
            split.setOrientation(want)
            split_anew = True
        if split_anew:
            total = split.width() if side else split.height()
            split.setSizes([total * 54 // 100, total - total * 54 // 100])

    def _on_tab_current_changed(self, idx: int) -> None:
        if self._syncing_tabs or not (0 <= idx < len(self._tab_paths)):
            return
        self.tab_selected.emit(self._tab_paths[idx])

    def _on_tab_moved(self, from_idx: int, to_idx: int) -> None:
        if self._syncing_tabs:
            return
        if not (0 <= from_idx < len(self._tab_paths) and 0 <= to_idx < len(self._tab_paths)):
            return
        path = self._tab_paths.pop(from_idx)
        self._tab_paths.insert(to_idx, path)
        if from_idx < len(self._tab_labels):
            label = self._tab_labels.pop(from_idx)
            self._tab_labels.insert(to_idx, label)
        self.tab_moved.emit(path, to_idx)

    def set_large_file_threshold(self, chars: int) -> None:
        """Files longer than this open with reduced highlighting (Editor setting)."""
        self._large_file_chars = max(1, int(chars))

    def reset_for_project_switch(self) -> None:
        """Forget per-project editor state so the next project starts clean."""
        self._notes_save_timer.stop()
        self.notes_view.blockSignals(True)
        try:
            self.notes_view.set_text("")
        finally:
            self.notes_view.blockSignals(False)
        self._syncing_tabs = True
        try:
            while self.tab_bar.count() > 0:
                self.tab_bar.removeTab(0)
        finally:
            self._syncing_tabs = False
        self._tab_paths = []
        self._tab_labels = []
        self._active_path = None
        self._loaded_epoch = -1
        self._loaded_text = ""
        self._loading_buffer = True
        try:
            self.editor.setPlainText("")
        finally:
            self._loading_buffer = False
        self.editor.set_gutter_markers({})
        self.find_bar.hide()
        self.editor.setVisible(False)
        self.empty_code_card.setVisible(True)
        self.ro_banner.hide()

    def _on_tab_close_clicked(self, idx: int) -> None:
        if 0 <= idx < len(self._tab_paths):
            self.tab_close_requested.emit(self._tab_paths[idx])

    def _populate_overflow_menu(self) -> None:
        self._overflow_menu.clear()
        for p in self._tab_paths:
            act = self._overflow_menu.addAction(Path(p).name)
            act.setToolTip(p)
            act.triggered.connect(lambda _c=False, path=p: (self.show_code(), self.tab_selected.emit(path)))

    def _populate_snippets_menu(self) -> None:
        self._snippets_menu.clear()
        lang_id = self.editor._profile.id
        snippets = self._snippets_provider(lang_id)
        if not snippets:
            empty = self._snippets_menu.addAction("No snippets enabled for this language")
            empty.setEnabled(False)
            return
        for snip in snippets:
            act = self._snippets_menu.addAction(f"{snip.prefix} — {snip.name}")
            act.setToolTip(snip.description)
            act.triggered.connect(lambda _c=False, body=snip.body: self._insert_code_snippet(body))

    def _insert_code_snippet(self, body: str) -> None:
        if self.editor.isReadOnly():
            return
        cursor = self.editor.textCursor()
        block_text = cursor.block().text()
        col = cursor.positionInBlock()
        before = block_text[:col]
        indent = block_text[: len(block_text) - len(block_text.lstrip(" \t"))]
        lines = body.splitlines()
        if len(lines) > 1:
            line_indent = indent if before.strip() else before
            formatted = "\n".join([lines[0]] + [f"{line_indent}{ln}" if ln else "" for ln in lines[1:]])
            if body.endswith("\n"):
                formatted += "\n"
        else:
            formatted = body
        if before.strip():
            formatted = "\n" + indent + formatted
        cursor.beginEditBlock()
        cursor.insertText(formatted)
        cursor.endEditBlock()
        self.editor.setTextCursor(cursor)
        self.editor.setFocus()

    def _populate_checkpoints_menu(self) -> None:
        self._checkpoints_menu.clear()
        act_save = self._checkpoints_menu.addAction("Save Checkpoint…")
        act_save.setEnabled(bool(self._active_path and not self.editor.isReadOnly()))
        act_save.triggered.connect(self._prompt_save_checkpoint)
        self._checkpoints_menu.addSeparator()
        entries = self._checkpoints_provider()
        if not entries:
            none_act = self._checkpoints_menu.addAction("No saved checkpoints yet")
            none_act.setEnabled(False)
            return
        for cp in entries:
            act = self._checkpoints_menu.addAction(
                f"Restore '{cp.label}' ({Path(cp.rel_path).name} · {cp.created_utc[11:16]})"
            )
            act.triggered.connect(lambda _c=False, cid=cp.id: self.restore_checkpoint_requested.emit(cid))

    def _prompt_save_checkpoint(self) -> None:
        label, ok = QInputDialog.getText(
            self,
            "Save Code Checkpoint",
            "Checkpoint label (e.g. 'Before optimization'):",
        )
        if ok and label.strip():
            self.save_checkpoint_requested.emit(label.strip())

    def _on_copy_reference_clicked(self) -> None:
        if self._active_path:
            self.copy_reference_requested.emit(self._active_path)

    def _on_editor_revision_changed(self, _rev: int) -> None:
        if self._loading_buffer or not self._active_path:
            return
        current_text = self.editor.toPlainText()
        if current_text == self._loaded_text:
            return
        self._loaded_text = current_text
        caret, sel = self._current_caret_and_selection()
        self.buffer_edited.emit(self._active_path, current_text, caret, sel)

    def _on_editor_caret_moved(self, _line: int, _col: int) -> None:
        if self._loading_buffer or not self._active_path:
            return
        caret, sel = self._current_caret_and_selection()
        self.caret_changed.emit(self._active_path, caret, sel)

    def _current_caret_and_selection(self) -> tuple[Caret, Optional[Selection]]:
        cur = self.editor.textCursor()
        caret = Caret(cur.blockNumber() + 1, cur.positionInBlock() + 1)
        if not cur.hasSelection():
            return caret, None
        doc = self.editor.document()
        b_start = doc.findBlock(cur.selectionStart())
        b_end = doc.findBlock(cur.selectionEnd())
        sel = Selection(
            start_line=b_start.blockNumber() + 1,
            start_col=cur.selectionStart() - b_start.position() + 1,
            end_line=b_end.blockNumber() + 1,
            end_col=cur.selectionEnd() - b_end.position() + 1,
        )
        return caret, sel

    def _refresh_find_count(self) -> None:
        cnt = self.editor.find_all_count(
            self.find_input.text(),
            case_sensitive=self.chk_case.isChecked(),
            whole_word=self.chk_word.isChecked(),
        )
        self.lbl_find_count.setText(f"{cnt} match(es)")

    def _find_step(self, *, backwards: bool) -> None:
        self.editor.find_next(
            self.find_input.text(),
            case_sensitive=self.chk_case.isChecked(),
            whole_word=self.chk_word.isChecked(),
            backwards=backwards,
        )

    def _do_replace_all(self) -> None:
        if self.editor.isReadOnly():
            return
        self.editor.replace_all(
            self.find_input.text(),
            self.replace_input.text(),
            case_sensitive=self.chk_case.isChecked(),
            whole_word=self.chk_word.isChecked(),
        )
        self._refresh_find_count()

    def _insert_notes_snippet(self, snippet: str) -> None:
        cur = self.notes_view.editor.textCursor()
        cur.insertText(snippet)
        self.notes_view.editor.setTextCursor(cur)
        self.notes_view.editor.setFocus()

    def _link_notes_to_current_slide(self) -> None:
        slide_no = max(1, int(self._current_slide_getter()))
        txt = self.notes_view.text()
        header = f"---\nslide: {slide_no}\n---\n\n"
        if txt.startswith("---\n"):
            end_idx = txt.find("\n---", 4)
            if end_idx != -1:
                rest = txt[end_idx + 4 :].lstrip("\r\n")
                self.notes_view.set_text(header + rest)
                return
        self.notes_view.set_text(header + txt)

    def _update_wb_pen(self) -> None:
        col_tok = str(self.wb_color_combo.currentData() or "text")
        w_val = float(self.wb_width_combo.currentData() or 4.0)
        self.whiteboard.set_pen(col_tok, w_val)

    # -- P2-20 whiteboard comfort pack ----------------------------------------

    def _build_stamp_palette(self, parent: QWidget) -> QMenu:
        """A grid of symbols (7 per row) rather than a 27-item list."""
        menu = QMenu(parent)
        grid_host = QWidget(menu)
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(6, 6, 6, 6)
        grid.setSpacing(2)
        self._stamp_cells: list[QToolButton] = []
        for i, sym in enumerate(MATH_STAMPS):
            cell = QToolButton(grid_host)
            cell.setText(sym)
            cell.setObjectName("iconButton")
            cell.setToolTip(f"Stamp {sym}")
            cell.setAccessibleName(f"Stamp {sym}")
            cell.setAutoRaise(True)
            cell.clicked.connect(lambda _c=False, sy=sym: (self._choose_stamp(sy), menu.close()))
            grid.addWidget(cell, i // 7, i % 7)
            self._stamp_cells.append(cell)
        act = QWidgetAction(menu)
        act.setDefaultWidget(grid_host)
        menu.addAction(act)
        return menu

    def _choose_stamp(self, symbol: str) -> None:
        self.whiteboard.set_stamp(symbol)
        self.btn_wb_stamp.setText(symbol)
        self.btn_wb_stamp.setChecked(True)

    def _on_clear_board_clicked(self) -> None:
        """Two-click confirmation: the first click arms Clear for 3 s, the second clears."""
        if not self._clear_armed:
            self._clear_armed = True
            # The icon-only style caps the width at one icon; drop it so the text fits.
            self._set_clear_object_name("")
            self.btn_wb_clear.setText("Click again to clear")
            chrome.decorate(self.btn_wb_clear, "trash")
            self.btn_wb_clear.setToolTip("Click again within 3 seconds to clear the whole board")
            self._clear_timer.start()
            return
        self._disarm_clear()
        self.whiteboard.clear_board()

    def _disarm_clear(self) -> None:
        self._clear_armed = False
        self._clear_timer.stop()
        self.btn_wb_clear.setText("")
        chrome.decorate(self.btn_wb_clear, "trash")
        self.btn_wb_clear.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self._set_clear_object_name("iconButton")
        self.btn_wb_clear.setToolTip("Clear the board (click twice)")

    def _set_clear_object_name(self, name: str) -> None:
        btn = self.btn_wb_clear
        if btn.objectName() != name:
            btn.setObjectName(name)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            btn.updateGeometry()

    def set_board_palettes(self, light: dict[str, str], dark: dict[str, str]) -> None:
        """Token colour sets for a fixed light or dark board (from the design tokens)."""
        self._board_palettes = {"light": dict(light), "dark": dict(dark)}
        self._apply_board_colors()

    @property
    def board_theme(self) -> str:
        return self._board_theme

    def set_board_theme(self, theme: str) -> None:
        self._board_theme = theme if theme in ("auto", "light", "dark") else "auto"
        self._apply_board_colors()
        self.board_theme_changed.emit(self._board_theme)

    def effective_board_theme(self) -> str:
        if self._board_theme != "auto":
            return self._board_theme
        bg = QColor(self._colors.get("ed-bg") or self._colors.get("surface") or "")
        return "dark" if bg.isValid() and bg.lightness() < 128 else "light"

    def toggle_board_theme(self) -> None:
        self.set_board_theme("light" if self.effective_board_theme() == "dark" else "dark")

    def _apply_board_colors(self) -> None:
        colors = dict(getattr(self, "_colors", {}) or {})
        if self._board_theme in self._board_palettes:
            colors.update(self._board_palettes[self._board_theme])
        self.whiteboard.set_colors(colors)
        self._style_swatches(colors)
        dark = self.effective_board_theme() == "dark"
        if hasattr(self, "btn_wb_theme"):
            chrome.decorate(self.btn_wb_theme, "sun" if dark else "moon")
            self.btn_wb_theme.setToolTip(
                "Light board (independent of the app theme)" if dark else "Dark board (independent of the app theme)"
            )

    def _style_swatches(self, board_colors: dict[str, str]) -> None:
        """P2-20: swatches show the ink colours the board will draw with (board palette
        for the fill, app palette for the ring so they sit in the toolbar)."""
        app = dict(getattr(self, "_colors", {}) or {})
        ring = app.get("surface", "")
        sel = app.get("text", "")
        for sw, tok in getattr(self, "_wb_swatches", ()):
            fill = board_colors.get(tok, "") or app.get(tok, "")
            sw.setStyleSheet(
                f"QToolButton#swatch {{ background: {fill}; border: 2px solid {ring}; border-radius: 12px; min-width: 20px; min-height: 20px; padding: 0; }}"
                f"QToolButton#swatch:checked {{ border: 2px solid {sel}; }}"
                f"QToolButton#swatch:hover {{ border: 2px solid {app.get('border-strong', sel)}; }}"
                f"QToolButton#swatch:focus {{ border: 2px solid {app.get('accent', sel)}; }}"
            )

    def _export_whiteboard_png(self) -> None:
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Export Whiteboard as PNG",
            "whiteboard.png",
            "PNG Images (*.png)",
        )
        if dest:
            include = True
            if self.whiteboard.underlay_rect() is not None:  # P3-26: underlay is optional in exports
                include = self.ask_include_underlay()
            self.whiteboard.export_png(Path(dest), scale=2.0, include_underlay=include)

    def ask_include_underlay(self) -> bool:
        from PySide6.QtWidgets import QMessageBox

        return QMessageBox.question(
            self, "Export Whiteboard", "Include the picture you traced over in the exported image?",
        ) == QMessageBox.StandardButton.Yes

    def _on_image_selected(self, idx: int) -> None:
        if not (0 <= idx < len(self._image_paths)):
            return
        from contracts.errors import ValidationError

        try:
            self.image_view.load(self._image_paths[idx])
        except ValidationError:
            return
