from __future__ import annotations

import html
import json
import logging

import shiboken6
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import QByteArray, QCoreApplication, QEvent, QEventLoop, QFile, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QDragEnterEvent, QDropEvent, QGuiApplication, QImage, QKeyEvent, QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from application.keyboard_router import (
    KeyChord,
    RoutingContext,
    effective_bindings,
    route_key,
)
from application.presenter_timer import format_clock, timer_display_seconds
from application.projector_layout import (
    FOLLOW,
    SOURCE_LABELS,
    next_source,
    normalize_source,
    resolve_layout,
)
from application.teaching_scenes import load_scenes
from application.workspace_controller import APP_VERSION, WorkspaceController
from contracts.commands import COMMAND_BY_ID, COMMAND_TABLE
from contracts.enums import (
    AnnotationTool,
    BackendMode,
    BlankKind,
    CapabilityName,
    CapabilityStatus,
    FocusZone,
    RunState,
    SaveState,
    SessionState,
    SpotlightClickMode,
    SpotlightInputMode,
    TargetPane,
    WindowMode,
    WorkbenchMode,
)
from contracts.errors import AppError
from contracts.settings_schema import SETTINGS_BY_KEY
from core.atomicio import atomic_write_text
from core.pathsafe import resolve_inside
from contracts.ports import Clock, Scheduler
from contracts.view_states import (
    AnnotationViewState,
    BenchmarkViewState,
    EditorViewState,
    EnvironmentViewState,
    MathToolsViewState,
    PresentationViewState,
    ProblemsViewState,
    ProjectViewState,
    RunViewState,
)
from domain.annotations import SpotlightConfig, saved_spotlight_feather
from domain.presentation_state import NavSnapshot, status_bar_text
from theme.icons import IconProvider
from theme.palette import ThemeManager, pick_font
from theme.tokens import ThemeTokens
from ui.cue_ui import CueUi
from ui.presenter_window import PresenterCoordinator
from ui.context_menus import ContextMenus
from ui.dialogs.preflight_dialog import open_preflight
from ui.dialogs.complexity_studio import ComplexityStudioDialog
from ui.pace_along import PaceAlong
from ui.dialogs.lesson_packager_dialog import LessonPackagerDialog
from domain.layout_presets import preset as layout_preset, split_sizes
from ui.layout_presets import WorkspaceProfileCoordinator, WorkspaceProfilePicker, build_layout_preset_button  # v2x-neon:
from ui.code_focus import CodeFocus
from ui.complexity_hint import ComplexityHints
from application import ribbon_map as rm
import ui.labels.shell as shell_labels
from ui.labels.workflow import (
    STATUS_NO_PROBLEMS,
    problem_summary_counts,
    problem_summary_text,
    problem_summary_tooltip,
)
from ui.file_colors import FileColors
from ui.foreground import come_forward
from domain.workspace_types import workspace_type
from ui.dialogs import course_view
from ui.dialogs import (
    AboutLicensesDialog,
    BenchmarkDialog,
    CompareDialog,
    DiagnosticReportDialog,
    EnvironmentDetailsDialog,
    ExtensionsDialog,
    FindInProjectDialog,
    FirstRunNoticeDialog,
    HelpShortcutsDialog,
    NewProjectDialog,
    RecoveryDialog,
    SelectToolchainDialog,
    SettingsDialog,
    ToastBanner,
)
from ui.display_manager import DisplayManager, battery_saver_on
from ui import chrome
from ui.home_view import HomeView
from ui.overlays.annotation_overlay import AnnotationOverlay
from ui.overlays.stage_overlay_window import StageOverlayWindow, set_window_topmost
from ui.live_show_host import EmbedTarget
from ui.studio_art import apply_windows_titlebar_theme
from ui.panes.bottom_panel import BottomPanel
from ui.widgets.show_bar import ShowBar
from ui.widgets.glow import BACKDROP, ONE_CORNER, SlideLight, glow_allowed, install_backdrop, install_panel
from ui.widgets.panel_splitter import GAP, PanelSplitter
from ui.widgets.viz_view import VisualizerView
from ui.panes.stage_pane import StagePane
from ui.panes.workbench_pane import WorkbenchPane
from ui.stage_mode import StageModeWindow

logger = logging.getLogger(__name__)


_GEOMETRY_MAGIC = b"\x01\xd9\xd0\xcb"


def window_geometry_without_full_screen(blob: bytes) -> bytes:
    """Qt saved window geometry with its full-screen flag dropped.

    ReplSlide only goes full screen for Code Focus and full-screen code during a show. A
    window closed in that state was saved full screen, and every later start opened with no
    title bar or Minimise/Maximise/Close (2.0.3 report). The window then comes back at the
    size it had before it went full screen; anything else is returned unchanged."""
    if len(blob) < 46 or blob[:4] != _GEOMETRY_MAGIC or not blob[45] & 0x04:
        return blob
    fixed = bytearray(blob)
    fixed[45] = 0
    fixed[8:24] = blob[24:40]  # frame rectangle <- the normal (not full-screen) rectangle
    return bytes(fixed)

_QT_KEY_NAMES: dict[int, str] = {
    int(Qt.Key.Key_Escape): "Esc",
    int(Qt.Key.Key_Tab): "Tab",
    int(Qt.Key.Key_Backtab): "Tab",
    int(Qt.Key.Key_Return): "Enter",
    int(Qt.Key.Key_Enter): "Enter",
    int(Qt.Key.Key_Backspace): "Backspace",
    int(Qt.Key.Key_Delete): "Delete",
    int(Qt.Key.Key_Insert): "Insert",
    int(Qt.Key.Key_Space): "Space",
    int(Qt.Key.Key_Left): "Left",
    int(Qt.Key.Key_Right): "Right",
    int(Qt.Key.Key_Up): "Up",
    int(Qt.Key.Key_Down): "Down",
    int(Qt.Key.Key_Home): "Home",
    int(Qt.Key.Key_End): "End",
    int(Qt.Key.Key_PageUp): "PageUp",
    int(Qt.Key.Key_PageDown): "PageDown",
    int(Qt.Key.Key_Comma): ",",
    int(Qt.Key.Key_Period): ".",
    int(Qt.Key.Key_Slash): "/",
    int(Qt.Key.Key_Minus): "-",
    int(Qt.Key.Key_Equal): "=",
    int(Qt.Key.Key_Plus): "=",
    int(Qt.Key.Key_BracketLeft): "[",
    int(Qt.Key.Key_BracketRight): "]",
    int(Qt.Key.Key_Semicolon): ";",
    int(Qt.Key.Key_Apostrophe): "'",
    int(Qt.Key.Key_Backslash): "\\",
}
for _fn_idx in range(1, 25):
    _QT_KEY_NAMES[int(getattr(Qt.Key, f"Key_F{_fn_idx}"))] = f"F{_fn_idx}"
del _fn_idx


def qt_event_to_chord(event: QKeyEvent) -> Optional[KeyChord]:
    """Translate a QKeyEvent into a canonical KeyChord, or None for bare modifier presses."""
    k = int(event.key())
    if k in (
        int(Qt.Key.Key_Control),
        int(Qt.Key.Key_Shift),
        int(Qt.Key.Key_Alt),
        int(Qt.Key.Key_AltGr),
        int(Qt.Key.Key_Meta),
        0,
    ):
        return None

    key_name = _QT_KEY_NAMES.get(k)
    if key_name is None:
        if int(Qt.Key.Key_A) <= k <= int(Qt.Key.Key_Z):
            key_name = chr(k)
        elif int(Qt.Key.Key_0) <= k <= int(Qt.Key.Key_9):
            key_name = chr(k)
        else:
            return None

    mods: set[str] = set()
    qmods = event.modifiers()
    if qmods & Qt.KeyboardModifier.ControlModifier:
        mods.add("Ctrl")
    if qmods & Qt.KeyboardModifier.ShiftModifier or k == int(Qt.Key.Key_Backtab):
        mods.add("Shift")
    if qmods & Qt.KeyboardModifier.AltModifier:
        mods.add("Alt")
    if qmods & Qt.KeyboardModifier.MetaModifier:
        mods.add("Meta")

    try:
        return KeyChord(key_name, frozenset(mods))
    except AppError:
        return None


_SHORTCUT_KEYS = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier


def _reserve_button_label_widths(buttons) -> None:
    """Give dialog buttons their label width plus 16 px of padding per side."""
    for button in buttons:
        text_width = button.fontMetrics().horizontalAdvance(button.text())
        button.setMinimumWidth(text_width + 32)


_PICTURES = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".svg")


class MainWindow(QMainWindow):
    """Top-level ReplSlide desktop shell unifying Home, Workbench, Stage, and Panels."""

    def __init__(
        self,
        *,
        controller: WorkspaceController,
        theme_manager: ThemeManager,
        tokens: ThemeTokens,
        display_manager: DisplayManager,
        icons: IconProvider,
        clock: Clock,
        scheduler: Scheduler,
        demo_scenario: Optional[str] = None,
        demo_state: Optional[Any] = None,
        third_party_notices: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("mainWindow")
        self.setWindowTitle("ReplSlide")
        self._fit_minimum_size_to_screen()
        self.resize(1366, 768)
        self.setAcceptDrops(True)

        self.controller = controller
        self.theme_manager = theme_manager
        self.tokens = tokens
        self.display_manager = display_manager
        from ui import motion as _motion

        _motion.set_reduced_motion_provider(lambda: self.display_manager.reduced_motion)
        _motion.set_touch_mode_provider(lambda: bool(self.controller.settings.get("appearance.touch_friendly")))
        _motion.install_app_motion(QApplication.instance())
        self.icons = icons
        self._clock = clock
        self._scheduler = scheduler
        self._demo_scenario = demo_scenario
        self._demo_state = demo_state
        self._third_party_notices = third_party_notices

        self._projector_active = False
        self._projector_theme = "light"
        self._saved_h_sizes: Optional[list[int]] = None
        self._held_view: Optional[tuple[FocusZone, WorkbenchMode]] = None  # what Follow me keeps showing
        self._blank_over = False  # "Blank" covers a view that is not the slides; that view comes back after it
        self._focus_zone = FocusZone.WORKBENCH
        self._actions: dict[str, QAction] = {}
        self._find_in_project_dlg: Optional[FindInProjectDialog] = None
        self._deleted_file_backup: Optional[tuple[Path, bytes]] = None

        # One colour per code file, shared by graphs, legends and the projector caption.
        self.file_colors = FileColors(lambda: [imp.path for imp in self.controller.runnable_project_files()])
        self._build_central_shell()
        self._build_menus()
        self._build_status_bar()
        self.pages.currentChanged.connect(self._on_page_changed)
        self._on_page_changed(self.pages.currentIndex())

        # External HWND top-level StageOverlayWindow + Full-screen StageModeWindow
        self.external_stage_overlay = StageOverlayWindow(
            clock,
            scheduler,
            self.theme_manager.annotation_colors(),
            self,
        )
        # A live show in the Stage is a native PowerPoint window over the Stage's own ink layer,
        # so ink must go on this on-top window instead (live click run 2026-12-10: the Stage pen
        # was lit but nothing drew on the slide). Keep the two in step both ways.
        self.external_stage_overlay.overlay.armed_changed.connect(self._live_slide_ink_changed)
        self.external_stage_overlay.overlay.spotlight_changed.connect(self._live_slide_ink_changed)
        self.stage_mode_window = StageModeWindow(clock, scheduler, self)
        self.stage_mode_window.exit_requested.connect(self._exit_stage_mode)
        self.stage_mode_window.closing.connect(self._keep_show_when_projector_closes)
        self.stage_mode_window.set_key_router(self._handle_routed_keypress)
        self.stage_mode_window.next_requested.connect(lambda: self.execute_command("present.next"))
        self.stage_mode_window.prev_requested.connect(lambda: self.execute_command("present.prev"))
        self.stage_mode_window.goto_requested.connect(lambda: self.execute_command("present.goto"))
        self.stage_mode_window.timer_requested.connect(lambda: self.execute_command("present.timer_toggle"))
        self.stage_mode_window.spotlight_toggled.connect(
            lambda: self.execute_command("annot.spotlight_toggle")
        )
        self.stage_mode_window.alignment_changed.connect(self._on_projector_alignment)
        self.stage_mode_window.slides_region_hidden.connect(self._park_live_show)
        self.stage_mode_window.source_chosen.connect(self._set_projector_source)
        self.stage_mode_window.mirror.set_provider(self._projector_surfaces)
        self.stage_mode_window.mirror.code.set_source(self.workbench.editor, self.workbench.code_overlay)
        self.bottom_panel.bench_chart.color_for = self.file_colors.color
        # Projector "Output": the Terminal's lines and the Visualizer's frame, full size.
        self.stage_mode_window.output_view.set_sources(
            self.bottom_panel.console.output.document(), self.bottom_panel.visualizer
        )
        self.stage_mode_window.annotate_toggled.connect(self._toggle_stage_mode_annotation)  # P1-6
        # The overlay re-raises itself above PowerPoint every tick; the F11 pill must stay above it
        # so its buttons remain clickable while Annotate makes the overlay hit-testable.
        self.external_stage_overlay.raised_topmost.connect(self.stage_mode_window.lift_above_slideshow)

        self.toast = ToastBanner(self)
        from ui.widgets.notifications import NotificationManager
        from ui.widgets.command_palette import CommandPaletteDialog

        self.notifications = NotificationManager(
            self,
            self.toast,
            is_presenting=lambda: bool(getattr(self, "_show_was_running", False))
            or self.controller.presentation.view_state().session_state is SessionState.RUNNING,
            dnd_enabled=lambda: bool(self.controller.settings.get("notifications.dnd_while_presenting")),
            on_history_changed=self._update_notification_badge,
        )
        # Forward window.toast.show_toast cleanly into NotificationManager (respecting DND & bell history).
        self._raw_show_toast = self.toast.show_toast

        def _managed_toast(message: str, *, duration_ms: int = 5000, undo_callback=None) -> None:
            presenting = bool(getattr(self, "_show_was_running", False)) or (
                self.controller.presentation.view_state().session_state is SessionState.RUNNING
            )
            suppressed = bool(
                presenting and bool(self.controller.settings.get("notifications.dnd_while_presenting"))
            )
            self.notifications.history.append(
                __import__("ui.widgets.notifications", fromlist=["NotificationItem"]).NotificationItem(
                    __import__("datetime").datetime.now().strftime("%H:%M"), message, suppressed=suppressed
                )
            )
            self.notifications.unread_count += 1
            self._update_notification_badge(self.notifications.unread_count)
            if not suppressed:
                self._raw_show_toast(message, duration_ms=duration_ms, undo_callback=undo_callback)
                self.notifications.position_toast()

        self.toast.show_toast = _managed_toast  # type: ignore[method-assign]

        self.command_palette = CommandPaletteDialog(
            files_provider=self._project_rel_files,
            slides_provider=lambda: self.controller.presentation.view_state().slides,
            symbols_provider=self._palette_symbols,  # v2x-neon:
            enablement_provider=self._palette_command_enablement,
            shortcuts_provider=self._command_shortcuts,
            parent=self,
        )
        self.command_palette.command_chosen.connect(self.execute_command)
        self.command_palette.file_chosen.connect(lambda p, ln: self._open_project_file_at_line(p, ln))
        self.command_palette.slide_chosen.connect(self.controller.presentation.goto_slide)
        self.command_palette.symbol_chosen.connect(self._open_project_file_at_line)  # v2x-neon:

        self.bottom_panel.console.file_location_clicked.connect(
            lambda p, ln, col: self._open_project_file_at_line(p, ln, col)
        )
        from ui.file_list import FileList

        self.file_list = FileList(self)
        esb = self.workbench.explorer_sidebar
        esb.set_search_fn(lambda q: self.controller.search_project(q))
        esb.file_open_requested.connect(lambda p: self._open_project_file_at_line(p, 0))
        esb.file_location_requested.connect(lambda p, ln: self._open_project_file_at_line(p, ln))
        esb.new_file_requested.connect(lambda: self.execute_command("file.new_file"))
        esb.rename_file_requested.connect(self._rename_project_file)
        esb.delete_file_requested.connect(self._delete_project_file)

        # A settings.json that OneDrive/antivirus holds open (or marks read-only) must give a
        # plain message, never the crash dialog (HP-008 / HPB-004).
        self.controller.settings.set_save_error_handler(
            lambda msg: self.toast.show_toast(msg, duration_ms=8000))
        from ui.execution_lens import MainWindowLens

        self.lens_glue = MainWindowLens(self)  # P3-23 Execution Lens tab
        from ui.classroom_share import MainWindowShare

        self.share_ui = MainWindowShare(self)  # P3-24 Classroom Share indicator + dialogs
        from ui.polls import MainWindowPolls
        from ui.dialogs.submissions_quiz_dialog import MainWindowStudentWork
        from ui.dialogs.update_dialog import MainWindowUpdates

        self.polls_ui = MainWindowPolls(self)  # P3-25 polls on the Stage
        self.updates = MainWindowUpdates(self)  # R3-8
        if self.controller.settings.get("general.check_updates") and not self.controller._safe_mode:
            QTimer.singleShot(8000, self, self.updates.check_at_start)  # after start-up has settled
        self.student_work = MainWindowStudentWork(self)  # R3-7 student code and quizzes
        from ui.pause_predict import MainWindowPredict  # v2x-claude: Pause & Predict (3.1.13)

        self.predict_ui = MainWindowPredict(self)
        # v2x-claude: A13 deck open problems on the Stage (Build File 3.1.10)
        from application.deck_open_problem import DeckOpenProblem

        self.controller.bus.subscribe(DeckOpenProblem, self.stage.set_open_problem)
        self.stage.try_powerpoint_requested.connect(lambda: self.controller.retry_powerpoint())
        self.stage.unblock_requested.connect(self._unblock_deck)
        from ui.presenter_remote_ui import MainWindowRemote

        self.remote_ui = MainWindowRemote(self)  # presenter phone remote (pairing + approve/revoke)
        from ui.board_to_slide import BoardToSlide

        self.board_to_slide = BoardToSlide(self)  # P3-26 send to Stage + trace-over underlay
        # v2x-luna: connect Image controls to project selection, annotations, and Stage state.
        image_view = self.workbench.image_view
        image_view.install_controls(self.workbench.im_bar)
        image_view.set_navigation_provider(self.controller.project_images)
        image_view.image_selected.connect(
            lambda path: self.workbench.image_combo.setCurrentIndex(
                self.workbench.image_combo.findData(str(path))
            )
        )
        image_view.annotations_visible_changed.connect(self.workbench.image_overlay.setVisible)
        image_view.set_projected_provider(
            lambda: self.stage.has_temp_slide,
            lambda: self.stage.lbl_temp_slide.text(),
        )
        self.workbench.send_to_stage_requested.connect(
            lambda source: image_view.refresh_projected() if source == "image" else None
        )
        self.stage.temp_slide_closed.connect(image_view.refresh_projected)
        from ui.equation_history import MainWindowEquationHistory

        self.equation_history_ui = MainWindowEquationHistory(self)  # P4-32
        from ui.focus_tip import MainWindowFocusTip

        self.focus_tip = MainWindowFocusTip(self, safe_mode=bool(getattr(self.controller, "_safe_mode", False)))  # P4-33

        self._subscribe_bus_and_signals()
        self.cue_ui = CueUi(self, chrome.tool_button)  # P1-1 Lecture Cue Engine
        self.presenter = PresenterCoordinator(self)  # P1-2 dual-display Presenter Command Center
        self.presenter.set_activity_source(self.predict_ui.current)  # v2x-claude: Activities pressed state
        self.context_menus = ContextMenus(self)  # P1-3
        self.context_menus.install()
        self.pace_along = PaceAlong(self)  # P2-12
        self.code_focus = CodeFocus(self)  # P2-16
        self._apply_all_settings_and_theme()
        # The environment probe may have finished before we subscribed: pull it now.
        try:
            self._on_environment_state(self.controller.environment_view())
        except (AttributeError, RuntimeError, ValueError) as exc:  # a missing probe must never block start-up
            logging.getLogger(__name__).debug("environment state not ready: %s", exc)
        self._refresh_home_data()
        self._refresh_enablement()

        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
            app.focusChanged.connect(self._on_app_focus_changed)
        self.workbench.mode_changed.connect(self._refresh_projector_layout_if_open)
        self.workbench.mode_changed.connect(lambda *_: self._refresh_enablement())

        # Periodic 100ms tick for execution stream flushing & presenter timer label
        self._runtime_timer = QTimer(self)
        self._runtime_timer.setInterval(100)
        self._runtime_timer.timeout.connect(self._on_runtime_tick)
        self._runtime_timer.start()

        if self._demo_state is not None:
            self.apply_demo_state(self._demo_scenario or "demo", self._demo_state)

    # -- Shell Construction -----------------------------------------------

    def _build_central_shell(self) -> None:
        self.slide_light = SlideLight(self)
        self._samples_root: Optional[Path] = None  # another place for the samples than Documents
        self._present_when_ready: Optional[Path] = None  # Home's Present, waiting for the slides
        self.backdrop = install_backdrop(self, self.slide_light, lights=ONE_CORNER)  # starts on Home
        container = QWidget(self)
        cl = QVBoxLayout(container)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)

        # Demo / Safe-mode top banner (hidden in normal runs)
        self.top_mode_banner = QFrame(container)
        self.top_mode_banner.setObjectName("bannerWarning")
        tbl = QHBoxLayout(self.top_mode_banner)
        tbl.setContentsMargins(12, 4, 12, 4)
        self.lbl_top_banner = QLabel("", self.top_mode_banner)
        self.lbl_top_banner.setWordWrap(True)
        tbl.addWidget(self.lbl_top_banner, 1)
        self.top_mode_banner.hide()
        cl.addWidget(self.top_mode_banner)

        if self.controller.safe_mode:
            self.lbl_top_banner.setText(
                "Safe mode: PowerPoint and extensions stay off until you start the app normally."
            )
            self.top_mode_banner.show()

        # The bar of a running show, over every page while the laptop shows the app or the code.
        self.show_bar_row = QWidget(container)
        sbl = QVBoxLayout(self.show_bar_row)
        sbl.setContentsMargins(16, 4, 16, 4)
        self.show_bar = ShowBar(self.show_bar_row, scenes=load_scenes())
        install_panel(self.show_bar, self.slide_light, radius=24)
        sbl.addWidget(self.show_bar)
        self.show_bar_row.hide()
        cl.addWidget(self.show_bar_row)
        self.show_bar.my_screen_chosen.connect(lambda mode: self.presenter.set_mode(mode))
        self.show_bar.view_chosen.connect(lambda key: self.presenter.choose_view(key))
        self.show_bar.scene_requested.connect(lambda sid: self.presenter.apply_scene(sid))
        self.show_bar.command_requested.connect(self.execute_command)
        self.show_bar.end_show_requested.connect(lambda: self._end_show_from_presenter())

        self.pages = QStackedWidget(container)
        self.home_view = HomeView(self.tokens, self.icons, self.pages)
        self.pages.addWidget(self.home_view)

        # Page 1: Workspace Splitters
        self.workspace_page = QWidget(self.pages)
        wpl = QVBoxLayout(self.workspace_page)
        wpl.setContentsMargins(0, 0, 0, 0)
        wpl.setSpacing(0)

        # Optional Recovery / Read-only project banner inside workspace
        self.project_banner = QFrame(self.workspace_page)
        self.project_banner.setObjectName("bannerWarning")
        pbl = QHBoxLayout(self.project_banner)
        pbl.setContentsMargins(12, 4, 12, 4)
        pbl.setSpacing(8)
        self.lbl_project_banner = QLabel("", self.project_banner)
        self.lbl_project_banner.setWordWrap(True)
        pbl.addWidget(self.lbl_project_banner, 1)
        self.btn_recover_now = QPushButton("Review Recovery…", self.project_banner)
        self.btn_recover_now.clicked.connect(self._prompt_recovery_dialog)
        pbl.addWidget(self.btn_recover_now)
        self.project_banner.hide()
        wpl.addWidget(self.project_banner)

        self.v_splitter = PanelSplitter(Qt.Orientation.Vertical, self.workspace_page)
        self.h_splitter = PanelSplitter(Qt.Orientation.Horizontal, self.v_splitter)
        self.h_splitter.setChildrenCollapsible(True)  # Lab only and Stage only fold the other side

        self.workbench = WorkbenchPane(
            self.tokens,
            self._clock,
            self._scheduler,
            icons=self.icons,
            suggestion_machine=self.controller.suggestions,
            has_references=lambda: len(self.controller.references.all()) > 0,
            reference_version=lambda: self.controller.references.version,
            snippets_provider=self.controller.extensions.snippets_for,
            checkpoints_provider=lambda: self.controller.list_checkpoints(active_only=False),
            profile_resolver=self.controller.language_for_path,
            current_slide_getter=lambda: max(1, self.controller.presentation.view_state().slide_index),
            parent=self.h_splitter,
        )
        self.stage = StagePane(
            self.tokens,
            self._clock,
            self._scheduler,
            icons=self.icons,
            parent=self.h_splitter,
        )
        self.h_splitter.addWidget(self.workbench)
        self.h_splitter.addWidget(self.stage)
        self._build_command_bar(wpl)
        self.h_splitter.setStretchFactor(0, 5)
        self.h_splitter.setStretchFactor(1, 5)

        self.bottom_panel = BottomPanel(
            self.tokens,
            run_history_provider=self.controller.checkpoints.run_history,
            parent=self.v_splitter,
        )
        self.v_splitter.addWidget(self.h_splitter)
        self.v_splitter.addWidget(self.bottom_panel)
        self.bottom_panel.size_preset_requested.connect(self._apply_bottom_preset)
        self.bottom_panel.collapsed_changed.connect(self._on_bottom_panel_collapsed_changed)
        # New room goes to the lesson; the terminal keeps the height its size button gave it.
        self.v_splitter.setStretchFactor(0, 1)
        self.v_splitter.setStretchFactor(1, 0)
        self._apply_startup_bottom_panel_state()

        panels = QHBoxLayout()
        panels.setContentsMargins(GAP, 2, GAP, 2)
        panels.addWidget(self.v_splitter)
        wpl.addLayout(panels, 1)
        radius = self.tokens.radius("panel")
        for panel in (self.workbench.explorer_sidebar, self.workbench.code_panel, self.stage, self.bottom_panel):
            install_panel(panel, self.slide_light, radius=radius)
        self.pages.addWidget(self.workspace_page)

        # Page 2: Full-window AI Studio workspace (Slice G, spec 2.10)
        from ui.ai_studio_page import AIStudioPage

        self._ai_studio_return_page = 1
        self.ai_studio_page = AIStudioPage(
            self.controller.ai_studio,
            initial_settings=self.controller.ai_studio_settings(),
            output_dir=self.controller.projects.root,
            on_attach_pptx=lambda p: (
                self.controller.attach_presentation_file(p, mode="copy")
                if self.controller.projects.root is not None
                else None
            ),
            on_export_whiteboard=self.controller.ai_studio_export_whiteboard,
            on_start_poll=self.controller.ai_studio_start_poll,
            on_open_complexity=lambda _spec: self._open_complexity_studio(),
            on_open_packager=lambda _opts: self._open_lesson_packager(exec_dialog=True),
            on_run_command=self.execute_command,
            on_setting_changed=self.controller.settings.set,
            privacy_banner_dismissed=bool(self.controller.settings.get("ai_studio.privacy_banner_dismissed")),
            on_dismiss_privacy_banner=lambda: self.controller.settings.set("ai_studio.privacy_banner_dismissed", True),
            on_open_skills=lambda: self._open_skill_studio(),
            light=self.slide_light,
            parent=self.pages,
        )
        self.ai_studio_page.back_requested.connect(self._leave_ai_studio_page)
        self.controller.settings.subscribe("ai_studio.", self.ai_studio_page.apply_setting)
        self.pages.addWidget(self.ai_studio_page)

        cl.addWidget(self.pages, 1)
        self.setCentralWidget(container)

        # v2.0 (spec 2.4, Slice D): the floating annotation bar and Spotlight popover are gone;
        # each pane's ink controls, the whiteboard tools, the Notes Markdown tools and the code
        # strip tools are hosted in the Home ribbon's contextual groups.
        self._host_contextual_tools()

    def _annotation_palettes(self):
        return (self.workbench.palette_overlay, self.stage.palette_overlay)

    def _build_command_bar(self, page_layout: QVBoxLayout) -> None:
        """v2.0 workspace chrome (spec 2.4): command row + ribbon card replace the menu bar and toolbar."""
        from ui.widgets.ribbon import WorkspaceChrome

        sizes = {k: self.tokens.size(k) for k in ("command_row", "ribbon_classic", "ribbon_single", "ribbon_auto_min_height")}
        self.ribbon_chrome = WorkspaceChrome(
            self.execute_command,
            self.workspace_page,
            shortcuts=self._command_shortcuts(),
            sizes=sizes,
            overlay_host=self.workspace_page,
        )
        rc = self.ribbon_chrome
        rc.set_providers(
            recents=self._recent_project_entries,
            toolchain=self._toolchain_status_text,
            toolchain_tooltip=self._toolchain_status_full_text,
            trash=self._move_active_file_to_trash,
            theme=self._cycle_theme,
        )
        rc.display_changed.connect(self._on_ribbon_display_changed)
        # v2x-claude: Pause & Predict is a real ribbon command (share.predict) in Classroom ->
        # Interactive, so Lane B's disabled placeholder slot would only show a second, dead button.
        rc.classroom_pause_predict_slot.hide()
        rc.pages["classroom"].invalidate_fit_cache()
        # The workbench's Build/Run/Annotate cluster lives in the ribbon as command buttons. The
        # old widgets stay alive (hidden) because they hold pane state.
        self.workbench.action_cluster.hide()

        def first(cid: str):
            return rc.pages["home"].groups["layout"].buttons[
                [b.command_id for b in rc.pages["home"].groups["layout"].buttons].index(cid)
            ]

        self.btn_layout_split = first("view.restore_split")
        self.btn_layout_code = first("view.max_workbench")
        self.btn_layout_stage = first("view.max_stage")
        self.btn_layout_presets = rc.pages["home"].groups["layout"].buttons[-1]  # P2-15 Presets ▾
        self._ink_override = None
        self._last_ink_pane = "lab"
        self.btn_present = rc.command_row.btn_present
        self.btn_present.clicked.connect(self.stage._on_start_or_end_clicked)
        self.command_row = rc.command_row
        self.command_bar = rc  # code focus hides the whole chrome (P2-16)
        self.workspace_picker = WorkspaceProfilePicker(self)  # its menu is "Set up for" in the layout menu
        self.workspace_picker.hide()
        self.workspace_profile_coordinator = WorkspaceProfileCoordinator(self, self.workspace_picker)  # v2x-neon:
        self.layout_menu = QMenu(self.command_row.btn_layout)
        self.layout_menu.aboutToShow.connect(self._fill_layout_menu)
        self.command_row.btn_layout.setMenu(self.layout_menu)
        page_layout.insertWidget(0, rc)

    def _fill_layout_menu(self) -> None:
        """The three views, the ready-made splits, and the "Set up for" arrangements."""
        menu, checks = self.layout_menu, self._ribbon_checked_state()
        menu.clear()
        for group in (rm.LAYOUT_VIEWS, rm.LAYOUT_PRESETS):
            for item in group:
                act = menu.addAction(item.label)
                act.setCheckable(item.command_id in checks)
                act.setChecked(bool(checks.get(item.command_id)))
                act.triggered.connect(lambda _c=False, cid=item.command_id: self.execute_command(cid))
            menu.addSeparator()
        menu.addMenu(self.workspace_picker.menu).setText(shell_labels.WORKSPACE_PICKER_LABEL.rstrip(":"))

    def _refresh_shell_chips(self) -> None:  # v2x-neon:
        from ui.widgets.ribbon import format_projector_chip, format_toolchain_chip  # v2x-neon:
        if not hasattr(self, "lbl_projector_status"):
            return
        active_path = getattr(self, "_caption_active", "") or ""  # v2x-neon:
        if hasattr(self.controller, "environment_view"):  # v2x-neon:
            env = self.controller.environment_view()  # v2x-neon:
            tc_text, tc_ok = format_toolchain_chip(env, active_path)  # v2x-neon:
            self.btn_toolchain.setText(tc_text.split(" · ")[0])
            self._set_status_warning(self.btn_toolchain, not tc_ok)
        if hasattr(self, "display_manager"):  # v2x-neon:
            proj_text, proj_conn = format_projector_chip(self.display_manager.descriptors())  # v2x-neon:
            self.lbl_projector_status.setText(shell_labels.PROJECTOR_LABEL if proj_conn else proj_text)
            self.lbl_projector_status.setToolTip(proj_text)
            self._set_status_warning(self.lbl_projector_status, not proj_conn)
            self.lbl_projector_status.setProperty("good", proj_conn)
            chrome.repolish((self.lbl_projector_status,))

    @staticmethod
    def _set_status_warning(w: QWidget, on: bool) -> None:
        if bool(w.property("warning")) != on:
            w.setProperty("warning", on)
            chrome.repolish((w,))

    def _host_contextual_tools(self) -> None:
        from ui.widgets.ribbon import regrid_strip

        rc = self.ribbon_chrome
        wb = self.workbench
        for name, pal in (("lab", wb.palette_overlay), ("stage", self.stage.palette_overlay)):
            rc.host_in_group("home", "ctx_annotation", pal, replace_buttons=True)
            rc.host_in_group("home", "ctx_spotlight", pal.spot_frame, replace_buttons=True)
            pal.hide()
            pal.spot_frame.hide()
            pal.command_invoker = lambda cid, p=pal: self._run_ink_command(p, cid)
            pal.width_selected.connect(self._set_annotation_width)
            pal.undo_requested.connect(lambda p=pal: self._overlay_for_palette(p).undo_last_mark())
            pal.settings_requested.connect(lambda: self._open_settings_dialog("Annotation"))
            pal.session_changed.connect(lambda on, n=name: self._on_ink_session_changed(n, on))
            pal.spot_settings_toggled.connect(lambda _on: self._refresh_enablement())
        for pane in (wb, self.stage):
            pane.btn_annot.toggled.connect(lambda _on: self._refresh_enablement())
            pane.btn_spot.toggled.connect(lambda _on: self._refresh_enablement())

        code_tools = QWidget(self)
        code_tools.setObjectName("ribbonHostedStrip")
        cg = QGridLayout(code_tools)
        cg.setContentsMargins(0, 0, 0, 0)
        cg.setHorizontalSpacing(2)
        cg.setVerticalSpacing(2)
        for i, w in enumerate((wb.btn_snippets, wb.btn_checkpoints, wb.btn_compare_ref, wb.chk_ref_diffs)):
            w.setParent(code_tools)
            w.show()
            cg.addWidget(w, i % 2, i // 2)
        wb.btn_attach_ref.hide()  # Attach Reference… is file.attach_reference in the same group
        rc.host_in_group("home", "ctx_code", code_tools)
        self._code_ribbon_tools = code_tools

        from ui.widgets.whiteboard_ribbon import split_whiteboard_toolbar  # v2x-neon:

        drawing_strip, canvas_strip = split_whiteboard_toolbar(wb)  # v2x-neon:
        self._whiteboard_drawing_tools = drawing_strip  # v2x-neon:
        self._whiteboard_canvas_tools = canvas_strip  # v2x-neon:
        self._whiteboard_ribbon_tools = drawing_strip  # v2x-neon:
        rc.host_in_group("home", "ctx_whiteboard", drawing_strip)  # v2x-neon:
        rc.host_in_group("home", "ctx_whiteboard_canvas", canvas_strip)  # v2x-neon:
        self._image_ribbon_tools = regrid_strip(wb.im_bar, rows=2)
        rc.host_in_group("home", "ctx_image", self._image_ribbon_tools)
        wb.notes_tools.show()
        rc.host_in_group("home", "ctx_notes", wb.notes_tools)

    def _overlay_for_palette(self, pal) -> AnnotationOverlay:
        if pal is self.stage.palette_overlay:
            if self._projector_owns_ink():
                return self._stage_mode_overlay()
            if self.external_stage_overlay._target_hwnd > 0:
                return self.external_stage_overlay.overlay
            return self.stage.stage_overlay
        return self.workbench.active_overlay()

    def _run_ink_command(self, pal, cmd_id: str) -> None:
        """A contextual-group control runs the same command as its shortcut, aimed at its pane."""
        self._ink_override = self._overlay_for_palette(pal)
        try:
            self.execute_command(cmd_id)
        finally:
            target = self._ink_override
            self._ink_override = None
        if pal is self.workbench.palette_overlay and target is not None:
            wb = self.workbench
            for ov in (wb.code_overlay, wb.board_overlay, wb.image_overlay):
                if ov is not target:
                    ov.set_tool(target._tool)
                    ov.set_brush(target.brush)

    def _set_annotation_width(self, px: int) -> None:
        s = self.controller.settings
        s.set("annotation.mark_width_px", int(px))
        for ov in self._all_overlays():
            ov.set_mark_style(width_px=float(px), palm_rejection=bool(s.get("annotation.palm_rejection")))
        for pal in self._annotation_palettes():
            pal.set_width_ui(int(px))

    def _on_ink_session_changed(self, pane: str, on: bool) -> None:
        if on:
            self._last_ink_pane = pane
        self._refresh_enablement()

    def _ink_pane_states(self) -> dict[str, tuple[bool, bool]]:
        """(annotate on, spotlight on / settings open) per pane."""
        wb, st = self.workbench, self.stage
        return {
            "lab": (wb.btn_annot.isChecked(), wb.btn_spot.isChecked() or wb.palette_overlay.spot_settings_open),
            "stage": (st.btn_annot.isChecked(), st.btn_spot.isChecked() or st.palette_overlay.spot_settings_open),
        }

    def _ink_target_pane(self) -> Optional[str]:
        states = self._ink_pane_states()
        live = [n for n, (a, sp) in states.items() if a or sp]
        if not live:
            return None
        if len(live) == 1:
            return live[0]
        zone = self._detect_focus_zone(QApplication.focusWidget())
        if zone is FocusZone.STAGE:
            return "stage"
        return self._last_ink_pane if self._last_ink_pane in live else live[0]

    def _sync_ink_groups(self) -> None:
        """Show the target pane's controls inside the Annotation and Spotlight groups."""
        target = self._ink_target_pane()
        states = self._ink_pane_states()
        changed = False
        for name, pal in (("lab", self.workbench.palette_overlay), ("stage", self.stage.palette_overlay)):
            annot, spot = states[name]
            targets = (
                (pal, target == name and annot),
                (pal.spot_frame, target == name and spot),
                # One Done and one gear when both groups show: the Annotation group's end both.
                (pal.btn_spot_done, not annot),
                (pal.btn_spot_opts, not spot),
            )
            for w, vis in targets:
                if (not w.isHidden()) != vis:
                    w.setVisible(vis)
                    changed = True
        if changed:
            self.ribbon_chrome.refit()

    def _command_shortcuts(self) -> dict[str, str]:
        overrides = dict(self.controller.settings.get("keyboard.overrides") or {})
        return {spec.id: overrides.get(spec.id, spec.shortcut or "") for spec in COMMAND_TABLE}

    def _recent_project_entries(self) -> list[tuple[str, Callable[[], None]]]:
        out: list[tuple[str, Callable[[], None]]] = []
        for e in self.controller.recent_projects():
            if getattr(e, "missing", False):
                continue
            out.append((e.name or Path(e.path).name, lambda p=e.path: self._open_recent_path(p)))
            if len(out) == 5:
                break
        return out

    def _toolchain_status_text(self) -> str:
        env = self.controller.environment_view()
        parts = []
        cc = env.c_compiler
        if cc.found:
            raw_name = (cc.name or "C compiler").strip()
            disp_name = {"gcc": "GCC", "clang": "Clang", "msvc": "MSVC"}.get(raw_name.lower(), raw_name)
            m = re.search(r"(\d+\.\d+)", cc.version or "")
            ver = m.group(1) if m else ""
            parts.append(" ".join(x for x in (disp_name, ver) if x))
        py = env.python
        if getattr(py, "found", False):
            m = re.search(r"(\d+\.\d+)", getattr(py, "version", "") or "")
            ver = m.group(1) if m else ""
            parts.append(" ".join(x for x in ("Python", ver) if x))
        return " · ".join(parts)

    def _toolchain_status_full_text(self) -> str:
        env = self.controller.environment_view()
        parts = []
        cc = env.c_compiler
        if cc.found:
            parts.append(" ".join(x for x in (cc.name or "C compiler", cc.version) if x))
        py = env.python
        if getattr(py, "found", False):
            parts.append(" ".join(x for x in ("Python", getattr(py, "version", "")) if x))
        return " · ".join(parts)

    def _on_ribbon_display_changed(self, layout_mode: str, show_mode: str) -> None:
        s = self.controller.settings
        s.set("appearance.ribbon_layout", layout_mode)
        s.set("appearance.ribbon_show", show_mode)

    def _ribbon_checked_state(self) -> dict[str, bool]:
        wb = self.workbench
        ov = self._active_annotation_overlay()
        mode = wb.mode
        lab_only = self.stage.isHidden() and not wb.isHidden()
        stage_only = wb.isHidden() and not self.stage.isHidden()
        return {
            "bench.mode_code": mode is WorkbenchMode.CODE,
            "bench.mode_notes": mode is WorkbenchMode.NOTES,
            "bench.mode_board": mode is WorkbenchMode.BOARD,
            "bench.mode_image": mode is WorkbenchMode.IMAGE,
            "annot.toggle": bool(ov._armed),
            "annot.spotlight_toggle": bool(ov._spotlight.active),
            "view.restore_split": not lab_only and not stage_only,
            "view.max_workbench": lab_only,
            "view.max_stage": stage_only,
            "view.toggle_bottom_panel": not self.bottom_panel.is_collapsed,
            "view.speaker_notes": self.stage.btn_notes.isChecked(),
            "view.code_focus": self.code_focus.active,
            "view.projector_preset": self._projector_active,
            "present.clicker_mode": self.controller.presentation.view_state().clicker_mode,
            "edit.tab_moves_focus": self.workbench.editor._tab_moves_focus,
        }

    def _ribbon_contextual_state(self) -> dict[str, str]:
        out: dict[str, str] = {}
        target = self._ink_target_pane()
        if target is not None:
            annot, spot = self._ink_pane_states()[target]
            pane = "Lab" if target == "lab" else "Stage"
            if target == "stage" and self.external_stage_overlay._target_hwnd > 0:
                pane = "Stage (PowerPoint)"  # live PowerPoint show: ink goes on the on-top window
            if annot:
                out["annotation"] = f"Annotation · {pane}"
            if spot:
                out["spotlight"] = f"Spotlight · {pane}"
        else:
            ov = self._active_annotation_overlay()
            if ov._armed:  # projector / stage-mode ink
                out["annotation"] = "Annotation · Stage"
            if ov._spotlight.active:
                out["spotlight"] = "Spotlight · Stage"
        if target == "lab":
            # While the Lab pane is being inked its overlay takes the pointer, so the Code /
            # Notes / Whiteboard tools can't be used; their group steps aside for the ink groups.
            return out
        mode = self.workbench.mode
        if mode is WorkbenchMode.CODE:
            out["code"] = "Code"
        elif mode is WorkbenchMode.NOTES:
            out["notes"] = "Notes"
        elif mode is WorkbenchMode.BOARD:
            out["whiteboard"] = "Whiteboard"
        elif mode is WorkbenchMode.IMAGE:
            out["image"] = "Image"
        return out

    def _apply_startup_bottom_panel_state(self) -> None:
        state = str(self.controller.settings.get("appearance.bottom_panel_state") or "minimised").lower()
        if state not in ("minimised", "compact", "expanded", "max"):
            state = "minimised"
        self._restoring_bottom_panel = True
        try:
            if state == "minimised":
                self.bottom_panel.set_collapsed(True)
                total = max(400, sum(self.v_splitter.sizes()) or (self.height() - 140))
                ch = self.tokens.size("bottom_panel_collapsed")
                self.v_splitter.setSizes([max(200, total - ch), ch])
            else:
                self.bottom_panel.set_collapsed(False)
                self.bottom_panel._request_size(state)
        finally:
            self._restoring_bottom_panel = False

    def _on_bottom_panel_collapsed_changed(self, collapsed: bool) -> None:
        if getattr(self, "_restoring_bottom_panel", False) or getattr(self, "_bottom_panel_auto_opening", False):
            return
        if getattr(self, "code_focus", None) is not None and self.code_focus.active:
            return
        if collapsed:
            self.controller.settings.set("appearance.bottom_panel_state", "minimised")
        else:
            active_preset = next(
                (k for k, b in self.bottom_panel._size_buttons.items() if b.isChecked()),
                "compact",
            )
            self.controller.settings.set("appearance.bottom_panel_state", active_preset)
            if self.v_splitter.sizes()[1] <= self.tokens.size("bottom_panel_min"):
                # First opening since start-up: the splitter has no height to go back to yet.
                self._apply_bottom_preset(active_preset)

    def _apply_bottom_preset(self, key: str) -> None:
        total = max(300, sum(self.v_splitter.sizes()))
        want = {
            "compact": max(self.tokens.size("bottom_panel_min") + 30, min(self.tokens.size("bottom_panel_default"), int(total * 0.27))),
            "expanded": int(total * 0.48),
            "max": total - 150,
        }.get(key, self.tokens.size("bottom_panel_default"))
        want = max(self.tokens.size("bottom_panel_min"), min(want, total - 120))
        self.v_splitter.setSizes([total - want, want])
        if (
            not getattr(self, "_restoring_bottom_panel", False)
            and not getattr(self, "_bottom_panel_auto_opening", False)
            and not (getattr(self, "code_focus", None) is not None and self.code_focus.active)
            and key in ("compact", "expanded", "max")
            and self.controller.settings.get("appearance.bottom_panel_state") != key  # a save waits for the disk
        ):
            self.controller.settings.set("appearance.bottom_panel_state", key)

    def _sync_status_timer(self) -> None:
        """The slide controls show the slide number and time; the status bar does while they are hidden."""
        for w in (self.lbl_status_timer, self.lbl_slide_status):
            w.setVisible(self.stage.isHidden())

    def _sync_layout_buttons(self) -> None:
        self._sync_status_timer()
        self.stage.set_maximised(self.workbench.isHidden() and not self.stage.isHidden())  # P3-29
        if not hasattr(self, "btn_layout_split"):
            return
        checks = self._ribbon_checked_state()
        for btn in self.ribbon_chrome.all_buttons():
            if btn.command_id in ("view.restore_split", "view.max_workbench", "view.max_stage"):
                btn.apply_state(enabled=btn.isEnabled(), reason=btn._reason, checked=checks[btn.command_id])

    def _build_menus(self) -> None:
        """One QAction per command (state + trigger), with no visible menu bar (spec 2.4).

        The ribbon, the File / Run / Help dropdowns and the keyboard router all reach the same
        ``execute_command``; these actions keep enabled state, reason tooltips and checked state.
        """
        mb = self.menuBar()
        mb.clear()
        mb.hide()
        overrides = dict(self.controller.settings.get("keyboard.overrides") or {})
        for old in self._actions.values():
            old.deleteLater()
        self._actions = {}
        for spec in COMMAND_TABLE:
            sc = overrides.get(spec.id, spec.shortcut or "")
            label_txt = f"{spec.label}\t{sc}" if sc else spec.label
            act = QAction(label_txt, self)
            act.setData(spec.id)
            if spec.id in ("view.projector_preset", "present.clicker_mode", "edit.tab_moves_focus"):
                act.setCheckable(True)
            act.triggered.connect(lambda _checked=False, cid=spec.id: self.execute_command(cid))
            self._actions[spec.id] = act

        # The existing "Move this file to the Recycle Bin" action (File dropdown, danger section).
        if not hasattr(self, "_act_trash_file"):
            self._act_trash_file = QAction("Move this file to the Recycle Bin", self)
            self._act_trash_file.triggered.connect(self._move_active_file_to_trash)
        if hasattr(self, "ribbon_chrome"):
            self.ribbon_chrome.set_shortcuts(self._command_shortcuts())

    def _build_status_bar(self) -> None:
        sb = self.statusBar()
        sb.setObjectName("mainStatusBar")
        sb.setFixedHeight(28)
        sb.setSizeGripEnabled(False)  # the window's own edges resize it

        self.btn_home_nav = QToolButton(sb)
        chrome.decorate(self.btn_home_nav, "home", size=14)
        self.btn_home_nav.setObjectName("statusIcon")
        self.btn_home_nav.setToolTip("Home")
        self.btn_home_nav.setAccessibleName("Switch between Home and Workspace")
        self.btn_home_nav.clicked.connect(self._toggle_home_page)
        sb.addWidget(self.btn_home_nav)

        self.lbl_save_pill = QLabel("Ready", sb)
        self.lbl_save_pill.setAccessibleName("Save state")
        sb.addWidget(self.lbl_save_pill)

        from ui.motion import ShakeableToolButton

        self.btn_problems = ShakeableToolButton(sb)
        # v2x-luna: use the shared plain-language status label.
        self.btn_problems.setText(STATUS_NO_PROBLEMS)
        self.btn_problems.setAccessibleName("Problems summary")
        # v2x-luna: expose the full count breakdown.
        self.btn_problems.setToolTip(problem_summary_tooltip(0, 0, 0, 0))
        self.btn_problems.clicked.connect(self._open_problems_panel)
        sb.addWidget(self.btn_problems)

        self.lbl_caret = QLabel("Line 1, column 1", sb)
        self.lbl_caret.setAccessibleName("Cursor line and column")
        self.lbl_caret.setToolTip("Click to go to a line (Ctrl+G)")
        self.lbl_caret.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lbl_caret.mousePressEvent = lambda _e: self.execute_command("edit.goto_line")  # type: ignore[method-assign]
        sb.addPermanentWidget(self.lbl_caret)

        # Expected Big O of the file in front, read from the code on save.
        self.complexity_hints = ComplexityHints(self, sb, notify=lambda text: self.toast.show_toast(text))
        sb.addPermanentWidget(self.complexity_hints.button)

        self.btn_toolchain = QToolButton(sb)
        self.btn_toolchain.setText("Looking for a compiler…")
        self.btn_toolchain.setAccessibleName("Active compiler or interpreter")
        self.btn_toolchain.clicked.connect(lambda: self.execute_command("run.select_toolchain"))
        sb.addPermanentWidget(self.btn_toolchain)

        from ui.widgets.ready_to_present import ReadyToPresentChip

        self.ready_to_present_chip = ReadyToPresentChip(sb, controller=self.controller)
        self.ready_to_present_chip.can_present = lambda: self.btn_present.isEnabled()
        self.ready_to_present_chip.present_requested.connect(lambda: self.btn_present.click())
        sb.addPermanentWidget(self.ready_to_present_chip)

        self.lbl_projector_status = QLabel(shell_labels.NO_PROJECTOR_LABEL, sb)
        self.lbl_projector_status.setAccessibleName("Projector connection status")
        self.lbl_projector_status.setToolTip("External display / projector status")
        sb.addPermanentWidget(self.lbl_projector_status)

        self.lbl_slide_status = QLabel("No presentation", sb)
        self.lbl_slide_status.setAccessibleName("Slide status")
        sb.addPermanentWidget(self.lbl_slide_status)

        self.lbl_status_timer = QLabel("00:00", sb)
        self.lbl_status_timer.setToolTip("Presenter timer")
        sb.addPermanentWidget(self.lbl_status_timer)

        self.btn_notifications = QToolButton(sb)
        self.btn_notifications.setText("")
        chrome.decorate(self.btn_notifications, "bell", size=14)
        self.btn_notifications.setObjectName("statusIcon")  # "iconButton" is a taller toolbar size
        self.btn_notifications.setAccessibleName("Notifications")
        self.btn_notifications.setToolTip("Notification Centre")
        self.btn_notifications.clicked.connect(lambda: self.execute_command("view.notifications"))
        sb.addPermanentWidget(self.btn_notifications)

        self.btn_theme_toggle = QToolButton(sb)
        self.btn_theme_toggle.setText("Theme")
        self.btn_theme_toggle.setAccessibleName("Cycle Light and Dark theme")
        self.btn_theme_toggle.clicked.connect(self._cycle_theme)
        sb.addPermanentWidget(self.btn_theme_toggle)
        from ui.session_replay import MainWindowReplay

        self.replay = MainWindowReplay(self)  # P3-22 recording indicator + replay

    # -- Signal & EventBus Wiring -----------------------------------------

    def _subscribe_bus_and_signals(self) -> None:
        # EventBus subscriptions
        self.controller.bus.subscribe(ProjectViewState, self._on_project_state)
        self.controller.bus.subscribe(EditorViewState, self._on_editor_state)
        self.controller.bus.subscribe(PresentationViewState, self._on_presentation_state)
        self.controller.bus.subscribe(RunViewState, self._on_run_state)
        self.controller.bus.subscribe(ProblemsViewState, self._on_problems_state)
        self.controller.bus.subscribe(BenchmarkViewState, self._on_benchmark_state)
        self.controller.bus.subscribe(EnvironmentViewState, self._on_environment_state)
        self.controller.bus.subscribe(MathToolsViewState, self._on_math_tools_state)  # P3-31

        self.controller.on_slide_changed(self._on_slide_index_changed)

        # HomeView signals
        self.home_view.new_project_requested.connect(lambda: self.execute_command("file.new_project"))
        self.home_view.open_project_requested.connect(lambda: self.execute_command("file.open_project"))
        self.home_view.import_archive_requested.connect(self._import_project_archive)
        self.home_view.sample_project_requested.connect(self._open_sample_project)
        self.home_view.preflight_requested.connect(lambda: self.execute_command("tools.preflight"))
        self.workbench.notes_view.jump_requested.connect(self.controller.presentation.goto_slide)  # P2-17
        self.workbench.board_theme_changed.connect(lambda t: self.controller.settings.set("whiteboard.board_theme", t))
        self.workbench.ink_refine_changed.connect(self._save_ink_refine)
        self.workbench.whiteboard.ink_tidied.connect(self._on_ink_tidied)
        self.home_view.recent_opened.connect(self._open_recent_path)
        self.home_view.recent_removed.connect(self._remove_recent_path)
        self.home_view.reprobe_requested.connect(self._reprobe_machine)
        self.home_view.env_details_requested.connect(self.home_view.show_details_page)
        self.home_view.settings_requested.connect(lambda: self.execute_command("file.settings"))
        self.home_view.extensions_requested.connect(lambda: self.execute_command("tools.extensions"))
        self.home_view.help_requested.connect(lambda: self.execute_command("help.help"))
        self.home_view.about_requested.connect(lambda: self.execute_command("help.about"))
        # v2.0 welcome screen (spec 2.1 / 2.2)
        self.home_view.template_requested.connect(self._open_new_project_from_template)
        self.home_view.reveal_requested.connect(self._reveal_project_folder)
        self.home_view.pin_toggled.connect(self._set_project_pinned)
        self.home_view.menu_collapsed_changed.connect(
            lambda collapsed: self.controller.settings.set("general.home_menu_collapsed", bool(collapsed))
        )
        self.home_view.present_requested.connect(self._present_from_home)
        self.home_view.new_course_requested.connect(lambda: self.execute_command("file.new_course"))
        self.home_view.open_course_requested.connect(lambda: self.execute_command("file.open_course"))
        self.home_view.shortcuts_requested.connect(lambda: self.execute_command("view.keyboard_shortcuts"))
        self.home_view.cover_changed.connect(lambda: self._refresh_light())
        self.home_view.copy_report_requested.connect(lambda: self.execute_command("tools.diagnostic_report"))

        # Workbench signals
        self.workbench.tab_selected.connect(self._on_tab_selected)
        self.workbench.tab_close_requested.connect(self._on_tab_close_requested)
        self.workbench.tab_moved.connect(self.controller.move_tab)
        self.workbench.slide_link_requested.connect(self._on_notes_slide_link)
        self.workbench.new_file_requested.connect(lambda: self.execute_command("file.new_file"))
        self.workbench.attach_reference_requested.connect(lambda: self.execute_command("file.attach_reference"))
        self.workbench.open_reference_requested.connect(self._open_reference_by_name)
        self.workbench.copy_reference_requested.connect(self._copy_reference_to_src)
        self.workbench.compare_reference_requested.connect(self._open_compare_dialog)
        self.workbench.show_differences_toggled.connect(self.controller.set_show_reference_differences)
        self.workbench.buffer_edited.connect(
            lambda path, txt, caret, sel: self.controller.update_buffer(
                path,
                txt,
                caret=caret,
                selection=sel,
            )
        )
        self.workbench.caret_changed.connect(self.controller.update_caret_and_selection)
        self.workbench.save_checkpoint_requested.connect(self._create_checkpoint)
        self.workbench.restore_checkpoint_requested.connect(self._restore_checkpoint)
        self.workbench.notes_edited.connect(self.controller.save_notes)
        self.workbench.whiteboard_edited.connect(self.controller.save_whiteboard)
        self.workbench.import_image_requested.connect(lambda: self.execute_command("file.import_image"))
        self.workbench.run_requested.connect(lambda: self.execute_command("run.run"))
        self.workbench.build_requested.connect(lambda: self.execute_command("run.build"))
        self.workbench.stop_requested.connect(lambda: self.execute_command("run.stop"))
        self.workbench.editor.reference_requested.connect(self._jump_to_location)
        self.workbench.editor.read_only_edit_attempted.connect(
            lambda: self.toast.show_toast(
                "Reference file is read-only — click 'Copy into Project to Edit' to modify a copy."
            )
        )
        self.workbench.editor.tab_moves_focus_changed.connect(self._on_tab_moves_focus_changed)

        # Stage signals
        self.stage.attach_presentation_requested.connect(
            lambda: self.execute_command("file.attach_presentation")
        )
        self.stage.start_show_requested.connect(
            lambda from_cur: self.execute_command("present.start_current" if from_cur else "present.start")
        )
        self.stage.end_show_requested.connect(lambda: self.execute_command("present.exit"))
        self.stage.btn_annot.toggled.connect(self._sync_live_slide_ink)
        self.stage.btn_spot.toggled.connect(self._sync_live_slide_ink)
        self.stage.next_requested.connect(lambda: self.execute_command("present.next"))
        self.stage.prev_requested.connect(lambda: self.execute_command("present.prev"))
        self.stage.goto_slide_requested.connect(self.controller.presentation.goto_slide)
        self.stage.goto_step_requested.connect(self.controller.presentation.goto_step)  # P3-29
        self.stage.maximise_toggled.connect(self._toggle_stage_maximised)
        self.stage.blank_requested.connect(self.controller.presentation.set_blank)
        self.stage.clicker_toggled.connect(self.controller.presentation.set_clicker_mode)
        self.stage.timer_toggle_requested.connect(lambda: self.execute_command("present.timer_toggle"))
        self.stage.reload_deck_requested.connect(self.controller.presentation.reload_deck)
        self.stage.retry_requested.connect(self._retry_powerpoint)
        # The projector has its own slide canvas: its card buttons must act like the Stage pane's.
        proj_canvas = self.stage_mode_window.canvas
        proj_canvas.retry_requested.connect(self._retry_powerpoint)
        proj_canvas.attach_requested.connect(lambda: self.execute_command("file.attach_presentation"))
        proj_canvas.static_fallback_requested.connect(
            lambda: self.controller.switch_presentation_mode(BackendMode.OUTLINE_ONLY)
        )
        self.stage.mode_switch_requested.connect(self.controller.switch_presentation_mode)
        self.stage.com_fallback_requested.connect(self.controller.fallback_from_com_error)
        self.stage.stage_mode_requested.connect(lambda: self.execute_command("view.stage_mode"))
        self.stage.stage_alignment_changed.connect(self._on_pane_alignment)

        # BottomPanel signals
        self.bottom_panel.stop_run_requested.connect(lambda: self.execute_command("run.stop"))
        self.bottom_panel.stdin_submitted.connect(self.controller.execution.send_input)
        self.bottom_panel.eof_requested.connect(self.controller.execution.close_input)
        self.bottom_panel.location_activated.connect(self._jump_to_location)
        self.bottom_panel.dismiss_problem_requested.connect(self._dismiss_problem)
        self.bottom_panel.intentional_problem_requested.connect(self._mark_problem_intentional)
        self.bottom_panel.restore_problem_requested.connect(self._restore_problem)
        self.bottom_panel.open_benchmark_dialog_requested.connect(
            lambda: self.execute_command("tools.benchmark")
        )
        self.bottom_panel.cancel_benchmark_requested.connect(self.controller.cancel_benchmark)
        # v2.0 (spec 2.7): Benchmark, Visualizer and Execution Lens open as Lab tool tabs.
        self.bottom_panel.tool_page_requested.connect(self._open_tool_tab)
        self.bottom_panel.bench_projector_requested.connect(self._show_bench_on_projector)
        self.bottom_panel.add_implementation_requested.connect(lambda: self.execute_command("file.new_file"))
        self.bottom_panel.visualizer.insert_example_requested.connect(self._insert_viz_example)
        self.bottom_panel.visualizer.run_requested.connect(self._run_with_visualizer)

        # Theme & Display signals
        self.theme_manager.theme_changed.connect(self._on_theme_applied)
        self.display_manager.screens_changed.connect(self._on_screens_changed)
        self.display_manager.accessibility_changed.connect(lambda _hc, _rm: self._apply_all_settings_and_theme())

    # -- Command Dispatcher (75 Commands) ---------------------------------

    def _insert_equation(self, *, exec_dialog: bool = True, display: bool = False):
        """P2-21: structured equation editor -> LaTeX at the Notes cursor. Returns the dialog."""
        from ui.dialogs.equation_dialog import EquationDialog

        self.workbench.set_mode(WorkbenchMode.NOTES)
        dlg = EquationDialog(self, renderer=getattr(self.controller, "math_renderer", None), display=display)
        if not exec_dialog:
            return dlg
        try:
            if dlg.exec() == EquationDialog.DialogCode.Accepted:
                self.equation_history_ui.insert(dlg)  # P4-32: insert + provenance record
        finally:
            dlg.deleteLater()
        return dlg

    def _open_math_ink(self, *, exec_dialog: bool = True):
        """P2-9: handwriting -> reviewed LaTeX at the Notes cursor; falls back to the equation editor."""
        from domain.math_ink import ink_from_whiteboard
        from ui.dialogs.math_ink_dialog import MathInkDialog

        self.workbench.set_mode(WorkbenchMode.NOTES)
        board = self.workbench.whiteboard
        dlg = MathInkDialog(
            self.controller.math_ink,
            self,
            whiteboard_ink=lambda: ink_from_whiteboard(board._doc.items),
            open_equation_editor=lambda delim: self._insert_equation(exec_dialog=exec_dialog, display=delim == "$$"),
            stage5_pipeline=self.controller.math_ink_stage5,  # None in safe mode, when disabled or without NumPy
            keep_original=bool(self.controller.settings.get("ai_studio.math_ink_keep_original")),
        )
        if not exec_dialog:
            return dlg
        try:
            if dlg.exec() == MathInkDialog.DialogCode.Accepted:
                self.equation_history_ui.insert(dlg)  # P4-32: insert + provenance record
        finally:
            dlg.deleteLater()
        return dlg

    def _open_formula_import(self, *, exec_dialog: bool = True, path: Optional[str] = None):
        """P3-27: crop a formula from a picture -> reviewed LaTeX at the Notes cursor."""
        from ui.dialogs.formula_import_dialog import FormulaImportDialog

        self.workbench.set_mode(WorkbenchMode.NOTES)
        st = self.controller.presentation.view_state()
        sources = {
            "file": ("Open picture", self._pick_formula_picture),
            "image": ("Picture in the Image view", lambda: QImage(str(self.workbench.current_image_path() or ""))
                      if hasattr(self.workbench, "current_image_path") else QImage()),
            "paste": ("Paste", lambda: QApplication.clipboard().image()),
            "slide": ("This slide's picture", lambda: QImage(st.current_still_path or "")),
        }
        dlg = FormulaImportDialog(
            self.controller.formula_import, self, sources=sources,
            open_equation_editor=lambda delim: self._insert_equation(exec_dialog=exec_dialog, display=delim == "$$"),
        )
        if path:
            dlg.set_image(QImage(path))
        if not exec_dialog:
            return dlg
        try:
            if dlg.exec() == FormulaImportDialog.DialogCode.Accepted:
                self.equation_history_ui.insert(dlg)  # P4-32: insert + provenance record
        finally:
            dlg.deleteLater()
        return dlg

    def _pick_formula_picture(self) -> QImage:
        path, _ = QFileDialog.getOpenFileName(self, "Open a picture of a formula", "", "Pictures (*.png *.jpg *.jpeg *.bmp *.gif *.webp)")
        return QImage(path) if path else QImage()

    def insert_equation_text(self, text: str) -> None:
        notes = self.workbench.notes_view.editor
        if not text or notes.isReadOnly():
            return
        cur = notes.textCursor()
        if text.startswith("$$") and cur.positionInBlock() > 0:
            text = "\n" + text  # display maths goes on its own line
        cur.insertText(text)
        notes.setTextCursor(cur)
        notes.setFocus()

    def _open_clip_studio(self, *, exec_dialog: bool = True):
        """P4-31: draft scenes from this lesson, edit, export MP4 + captions."""
        import tempfile

        from ui.clip_studio import ClipStudioDialog

        board_png = ""
        board_dir = ""
        try:
            wb = self.workbench.whiteboard
            if wb._doc.items:
                board_dir = tempfile.mkdtemp(prefix="pw-board-")
                board_png = str(Path(board_dir) / "board.png")
                wb.export_png(Path(board_png), scale=1.5)
        except Exception:
            logger.debug("whiteboard not available for the clip draft", exc_info=True)
            board_png = ""
        st = self.controller.presentation.view_state()
        dlg = ClipStudioDialog(self.controller, self.controller.clip_scene_suggestions(board_png), self,
                               title=Path(st.deck_name).stem if st.deck_name else "Lesson clip")
        dlg.own_temp_dir(board_dir)  # P4-31: the snapshot folder goes when the dialog closes
        if exec_dialog:
            try:
                dlg.exec()
            finally:
                dlg.deleteLater()
        return dlg

    def execute_command(self, cmd_id: str) -> bool:
        """Single authoritative dispatcher for all COMMAND_TABLE command IDs."""
        try:
            if cmd_id == "file.new_project":
                self._open_new_project_dialog()
            elif cmd_id == "file.open_project":
                self._browse_open_project()
            elif cmd_id == "file.close_project":
                self._close_current_project()
            elif cmd_id == "file.new_file":
                self._prompt_new_source_file()
            elif cmd_id == "file.save":
                if self.controller.save_active_file():
                    self.toast.show_toast("File saved.")
                elif self.controller.last_save_error():
                    self._report_save_failure()
            elif cmd_id == "file.save_all":
                if self.controller.save_all():
                    self.toast.show_toast("All files saved.")
                else:
                    self._report_save_failure()
            elif cmd_id == "file.attach_presentation":
                self._browse_attach_presentation()
            elif cmd_id == "file.attach_reference":
                self._browse_attach_reference()
            elif cmd_id == "file.import_image":
                self._browse_import_image()
            elif cmd_id == "file.export_project":
                self._browse_export_project()
            elif cmd_id == "file.settings":
                self._open_settings_dialog()
            elif cmd_id == "file.quit":
                self.close()

            elif cmd_id == "edit.undo":
                self._dispatch_undo_redo(undo=True)
            elif cmd_id == "edit.redo":
                self._dispatch_undo_redo(undo=False)
            elif cmd_id == "edit.find":
                self.workbench.show_find_bar(replace=False)
            elif cmd_id == "edit.find_in_project":
                self._open_find_in_project()
            elif cmd_id == "edit.replace":
                self.workbench.show_find_bar(replace=True)
            elif cmd_id == "edit.goto_line":
                self.workbench.prompt_goto_line()
            elif cmd_id == "edit.toggle_comment":
                if not self.workbench.editor.isReadOnly():
                    self.workbench.editor.toggle_comment()
            elif cmd_id == "edit.suggest":
                self.workbench.set_mode(WorkbenchMode.CODE)
                self.workbench.editor.setFocus()
                self.workbench.editor.trigger_or_accept_suggestion()
            elif cmd_id == "edit.dismiss":
                self.controller.dismiss_suggestion()
                self.workbench.editor._clear_suggestion()
            elif cmd_id == "edit.tab_moves_focus":
                nxt = not self.workbench.editor._tab_moves_focus
                self.workbench.editor.set_tab_moves_focus(nxt)
            elif cmd_id == "edit.insert_equation":
                self._insert_equation()
            elif cmd_id == "notes.equation_history":
                self.equation_history_ui.open()
            elif cmd_id == "edit.formula_from_image":
                self._open_formula_import()
            elif cmd_id == "edit.math_ink":
                self._open_math_ink()

            elif cmd_id == "view.toggle_bottom_panel":
                self.bottom_panel.set_collapsed(not self.bottom_panel.is_collapsed)
            elif cmd_id == "view.max_workbench":
                self._maximise_pane("workbench")
            elif cmd_id == "view.max_stage":
                self._maximise_pane("stage")
            elif cmd_id.startswith("view.layout_"):
                self.apply_layout_preset(cmd_id[len("view.layout_"):])
            elif cmd_id == "view.code_focus":
                self.code_focus.toggle()
            elif cmd_id == "view.presenter_view":
                running = self.controller.presentation.view_state().session_state is SessionState.RUNNING
                if self.stage_mode_window.isVisible() or self.presenter.dual:
                    self.presenter.set_mode("slides")
                elif running:
                    self.presenter.open_for_present()
                else:  # nothing is on the projector, so there is no Presenter View to return to
                    self.toast.show_toast(
                        "Presenter View appears while the projector or a slide show is on. Press F5 to present."
                    )
            elif cmd_id == "view.restore_split":
                self._restore_split()
            elif cmd_id == "view.stage_mode":
                self._toggle_stage_mode()
            elif cmd_id == "projector.next_source":
                self._set_projector_source(
                    next_source(self.controller.settings.get("display.projector_source"))
                )
            elif cmd_id in ("projector.code_larger", "projector.code_smaller"):
                self._resize_projected_code(1 if cmd_id.endswith("larger") else -1)
            elif cmd_id.startswith("projector.show_"):
                self._set_projector_source(cmd_id[len("projector.show_"):])
            elif cmd_id == "view.zoom_in":
                self._zoom_focused(1)
            elif cmd_id == "view.zoom_out":
                self._zoom_focused(-1)
            elif cmd_id == "view.zoom_reset":
                self._zoom_focused(0)
            elif cmd_id == "view.projector_preset":
                self._toggle_projector_preset()
            elif cmd_id == "view.slide_sorter":
                self.stage.btn_sorter.setChecked(not self.stage.btn_sorter.isChecked())
            elif cmd_id == "view.speaker_notes":
                self.stage.btn_notes.setChecked(not self.stage.btn_notes.isChecked())

            elif cmd_id == "present.start":
                # U5: Present (button or F5) opens Presenter View; other show starts don't.
                self._present_command_pending = True
                self._projector_back_to_slides()
                self.controller.presentation.start_show(from_current=False)
                self._hint_projector()
                self.focus_tip.maybe_show()
            elif cmd_id == "present.start_current":
                # U5: Present (button or F5) opens Presenter View; other show starts don't.
                self._present_command_pending = True
                self._projector_back_to_slides()
                self.controller.presentation.start_show(from_current=True)
                self._hint_projector()
                self.focus_tip.maybe_show()
            elif cmd_id == "help.focus_tip":
                already_visible = self.focus_tip.banner.isVisible()
                self.focus_tip.show_now()
                if already_visible:
                    self.toast.show_toast("Silence-notifications tip is shown at the top of the window.")
            elif cmd_id == "present.next":
                # The first "next" after sharing takes the join slide away (move on to the lesson).
                if not self.share_ui.hide_join_slide():
                    self.controller.presentation.next_step()
            elif cmd_id == "present.prev":
                if not self.share_ui.hide_join_slide():
                    self.controller.presentation.previous_step()
            elif cmd_id == "present.first":
                self.controller.presentation.first_slide()
            elif cmd_id == "present.last":
                self.controller.presentation.last_slide()
            elif cmd_id == "present.goto":
                self._prompt_goto_slide()
            elif cmd_id == "present.blank_black":
                self.controller.presentation.set_blank(BlankKind.BLACK)
            elif cmd_id == "present.blank_white":
                self.controller.presentation.set_blank(BlankKind.WHITE)
            elif cmd_id == "present.exit":
                self.controller.presentation.end_show()
            elif cmd_id == "present.clicker_mode":
                cur = self.controller.presentation.view_state().clicker_mode
                self.controller.presentation.set_clicker_mode(not cur)
            elif cmd_id == "present.timer_toggle":
                self.controller.presentation.toggle_timer()

            elif cmd_id == "annot.toggle":
                self._toggle_annotation_on_active_target()
            elif cmd_id == "annot.spotlight_toggle":
                self._toggle_spotlight_on_active_target()
            elif cmd_id == "annot.tool_red":
                self._select_annot_tool(AnnotationTool.RED_CIRCLE)
            elif cmd_id == "annot.tool_green":
                self._select_annot_tool(AnnotationTool.GREEN_CIRCLE)
            elif cmd_id == "annot.tool_highlight":
                self._select_annot_tool(AnnotationTool.HIGHLIGHT)
            elif cmd_id == "annot.tool_spotlight":
                self._select_annot_tool(AnnotationTool.SPOTLIGHT)
            elif cmd_id == "annot.tool_box":
                self._select_annot_tool(AnnotationTool.BOX)
            elif cmd_id == "annot.tool_arrow":
                self._select_annot_tool(AnnotationTool.ARROW)
            elif cmd_id == "annot.pin_last":
                self._pin_newest_mark()
            elif cmd_id == "annot.spotlight_pin":
                self._active_annotation_overlay().toggle_spotlight_pin()
            elif cmd_id == "annot.spotlight_larger":
                self._active_annotation_overlay().adjust_spotlight_radius(2)
            elif cmd_id == "annot.spotlight_smaller":
                self._active_annotation_overlay().adjust_spotlight_radius(-2)
            elif cmd_id == "annot.clear":
                self._clear_all_annotations()

            elif cmd_id == "notes.add_slide_section":
                self.workbench.set_mode(WorkbenchMode.NOTES)
                self.workbench.notes_view.add_section_for_slide(
                    max(1, self.controller.presentation.view_state().slide_index)
                )
            elif cmd_id == "bench.mode_code":
                self.workbench.set_mode(WorkbenchMode.CODE)
            elif cmd_id == "bench.mode_notes":
                self.workbench.set_mode(WorkbenchMode.NOTES)
            elif cmd_id == "bench.mode_board":
                self.workbench.set_mode(WorkbenchMode.BOARD)
            elif cmd_id == "bench.mode_image":
                self.workbench.set_mode(WorkbenchMode.IMAGE)

            elif cmd_id in ("tabs.next", "tabs.prev"):
                order = list(self.controller.tabs.order)
                active = self.controller.tabs.active
                if order:
                    i = order.index(active) if active in order else 0
                    step = 1 if cmd_id == "tabs.next" else -1
                    target = order[(i + step) % len(order)]
                    if target != active:
                        self._on_tab_selected(target)
            elif cmd_id == "tabs.close":
                if self.controller.tabs.active:
                    self._on_tab_close_requested(self.controller.tabs.active)

            elif cmd_id == "focus.next_zone":
                self._cycle_focus_zone(forward=True)
            elif cmd_id == "focus.prev_zone":
                self._cycle_focus_zone(forward=False)

            elif cmd_id == "run.build":
                self.bottom_panel.select_tab("output")
                self.controller.build_active()
            elif cmd_id == "run.run":
                self.bottom_panel.select_tab("terminal")
                self.bottom_panel.console.start_new_run_log()  # v2x-neon:
                self.controller.run_active()
            elif cmd_id == "run.stop":
                self.controller.execution.stop()
            elif cmd_id == "run.clear_console":
                self.bottom_panel.clear_terminal()
            elif cmd_id == "run.select_toolchain":
                self._open_select_toolchain_dialog()

            elif cmd_id == "session.record":
                self.replay.toggle_recording()
            elif cmd_id == "session.add_chapter":
                self.replay.add_chapter()
            elif cmd_id == "session.replay":
                self.replay.open_replay()
            elif cmd_id == "file.new_course":
                course_view.new_course(self)
            elif cmd_id == "file.open_course":
                course_view.open_course(self)
            elif cmd_id == "run.toggle_breakpoint":
                self.lens_glue.toggle_breakpoint_at_cursor()
            elif cmd_id == "run.trace":
                self.lens_glue.trace()
            elif cmd_id == "share.submissions":
                self.student_work.show("code")
            elif cmd_id == "share.quiz":
                self.student_work.show("quiz")
            elif cmd_id == "share.start":
                self.share_ui.start()
            elif cmd_id == "share.stop":
                self.share_ui.stop()
            elif cmd_id == "share.join_slide":
                self.share_ui.toggle_join_slide()
            elif cmd_id == "share.poll":
                self.polls_ui.start()
            elif cmd_id == "share.predict":  # v2x-claude: Pause & Predict (3.1.13)
                self.predict_ui.toggle()
            elif cmd_id == "share.remote":
                self.remote_ui.open()
            elif cmd_id == "share.remote_revoke":
                self.remote_ui.revoke()
            elif cmd_id == "tools.language_services":
                from ui.language_services_ui import LanguageServicesDialog

                dlg = LanguageServicesDialog(self.controller, self)
                try:
                    dlg.exec()
                finally:
                    dlg.deleteLater()
            elif cmd_id == "edit.lsp_complete":
                from ui.language_services_ui import show_completions

                show_completions(self)
            elif cmd_id == "tools.clip_studio":
                self._open_clip_studio()
            elif cmd_id == "tools.ai_studio":
                self._open_ai_studio_page()
            elif cmd_id == "tools.skill_studio":
                self._open_skill_studio()
            elif cmd_id == "tools.preflight":
                open_preflight(self)
            elif cmd_id == "tools.complexity_studio":
                self._open_complexity_studio()
            elif cmd_id == "tools.benchmark":
                self._open_tool_tab("benchmark")
                if len(self.controller.runnable_project_files()) >= 2:
                    self._open_benchmark_dialog()
            elif cmd_id == "tools.visualizer":
                self._open_tool_tab("visualizer")
            elif cmd_id == "tools.execution_lens":
                self._open_tool_tab("lens")
            elif cmd_id == "tools.extensions":
                self._open_extensions_dialog()
            elif cmd_id == "tools.diagnostic_report":
                self._open_diagnostic_report_dialog()

            elif cmd_id in CueUi.COMMANDS:
                self.cue_ui.execute(cmd_id)
            elif cmd_id == "edit.pace_along":
                self.pace_along.start()
            elif cmd_id == "file.export_lesson":
                self._open_lesson_packager()
            elif cmd_id == "help.help":
                self._open_help_dialog()
            elif cmd_id == "help.check_updates":
                self.updates.show()
            elif cmd_id == "help.about":
                self._open_about_dialog()
            elif cmd_id == "file.new_from_template":
                self._show_template_gallery()
            elif cmd_id == "help.restore_samples":
                self._restore_sample_projects()
            elif cmd_id == "tools.machine_readiness":
                self._open_machine_readiness()
            elif cmd_id == "view.toggle_ribbon":
                self.ribbon_chrome.toggle_pinned()
            elif cmd_id == "view.command_palette":
                self.command_palette.open_mode("")  # v2x-neon:
            elif cmd_id == "file.quick_open":
                self.command_palette.open_files(self.workbench.explorer_sidebar.recent_files)
            elif cmd_id == "view.toggle_explorer":
                self.file_list.set_open(not self.workbench.explorer_sidebar.isVisible())
            elif cmd_id == "view.search_view":
                self.file_list.set_open(True)
                self.workbench.explorer_sidebar.show_view("search")
            elif cmd_id == "view.notifications":
                self.notifications.open_centre(self.btn_notifications)
            elif cmd_id == "view.keyboard_shortcuts":
                self._open_shortcut_editor()  # v2x-neon:
            elif cmd_id == "editor.next_problem":
                self._navigate_problem(1)
            elif cmd_id == "editor.prev_problem":
                self._navigate_problem(-1)
            elif cmd_id == "view.word_wrap":
                s = self.controller.settings
                nxt = not bool(s.get("editor.word_wrap"))
                s.set("editor.word_wrap", nxt)
                self.workbench.editor.apply_display_options(
                    word_wrap=nxt,
                    render_whitespace=str(s.get("editor.render_whitespace") or "none"),
                    font_ligatures=bool(s.get("editor.font_ligatures")),
                    line_height=int(s.get("editor.line_height") or 125),
                    cursor_style=str(s.get("editor.cursor_style") or "line"),
                )
                self.toast.show_toast("Word wrap enabled." if nxt else "Word wrap disabled.")
            else:
                return False

            self._refresh_enablement()
            return True
        except AppError as exc:
            self.controller.record_error_code(exc.info.code)
            QMessageBox.warning(self, "ReplSlide", exc.info.safe_message)
            return False

    # -- EventBus View-State Handlers -------------------------------------

    def _on_project_state(self, state: ProjectViewState) -> None:
        self.setWindowTitle(f"{state.name} — ReplSlide")
        self.ribbon_chrome.set_project_name(state.name)
        self.pages.setCurrentIndex(1)
        if hasattr(self, "ai_studio_page"):
            self.ai_studio_page.set_output_dir(self.controller.projects.root)
        if getattr(self, "_workspace_type_applied_for", None) != state.path:
            self._workspace_type_applied_for = state.path
            if self.controller.projects.root is not None:  # v2x-neon:
                self.bottom_panel.console.set_log_dir(self.controller.projects.root / ".replslide" / "logs")  # v2x-neon:
            self.file_colors.reset()
            QTimer.singleShot(0, self._apply_workspace_type_layout)
            # Spec 2.7: a freshly opened project starts on the Terminal tab.
            self.bottom_panel.tabs.setCurrentIndex(0)
        if not getattr(self, "_split_initialised", False) and self._saved_h_sizes is None:
            self._split_initialised = True
            total = max(800, self.width() - 6)
            remembered = layout_preset(str(self.controller.settings.get("view.layout_preset") or ""))
            left = int(total * (remembered.workbench_share if remembered else 0.555))
            self.h_splitter.setSizes([left, total - left])
            self._apply_startup_bottom_panel_state()

        save_labels = {
            SaveState.SAVED: "Saved",
            SaveState.AUTOSAVED: "Autosaved",
            SaveState.UNSAVED: f"Unsaved ({state.dirty_count})",
            SaveState.FAILED: "Save failed — check disk space/permissions",
        }
        self.lbl_save_pill.setText(save_labels.get(state.save_state, "Saved"))

        banner_parts: list[str] = []
        if state.read_only_reason:
            banner_parts.append(f"Read-Only: {state.read_only_reason}")
        if state.missing_assets:
            banner_parts.append(f"Missing linked asset(s): {', '.join(state.missing_assets)}")
        if state.recovery_available:
            banner_parts.append("Unsaved recovery snapshots are available from an earlier session.")

        self.btn_recover_now.setVisible(state.recovery_available)
        if banner_parts:
            self.lbl_project_banner.setText(" · ".join(banner_parts))
            self.project_banner.show()
        else:
            self.project_banner.hide()

        self._refresh_home_data()
        if hasattr(self.workbench, "explorer_sidebar"):
            # v2x-luna: show Explorer once this project has multiple source files.
            self.workbench.explorer_sidebar.set_files(
                self._project_rel_files(),
                self.controller.tabs.active or "",
                project_key=state.path,
                source_file_count=len(self.controller.runnable_project_files()),
            )
        self._refresh_enablement()

    def _on_editor_state(self, state: EditorViewState) -> None:
        self.workbench.apply_editor_state(state, self.controller.buffer_text)
        self.lens_glue.on_editor_state(state)
        self.lbl_caret.setText(f"Line {state.caret.line}, column {state.caret.col}")
        self.complexity_hints.on_editor_state(state)
        if state.active_path != getattr(self, "_caption_active", None):
            self._caption_active = state.active_path
            if hasattr(self.workbench, "explorer_sidebar"):
                self.workbench.explorer_sidebar.set_files(self._project_rel_files(), state.active_path or "")
            self._refresh_projector_caption()
            self._refresh_shell_chips()  # v2x-neon:
        en_key = (
            state.active_path,
            state.selection is not None,
            state.tab_moves_focus,
            state.reference_files,
            state.open_files,
            state.buffer_epoch,
        )
        if en_key != getattr(self, "_last_editor_en_key", None):
            self._last_editor_en_key = en_key
            self._refresh_enablement()

    def _on_presentation_state(self, state: PresentationViewState) -> None:
        self.stage.apply_state(state)
        self._refresh_light(state)
        if self._present_when_ready is not None:
            self._present_if_ready()
        if self._blank_over and state.blank is BlankKind.NONE:  # lifted by the bar, a key or the clicker, or the show ended
            self._blank_over = False
            self._refresh_projector_layout()
        running = state.session_state is SessionState.RUNNING
        was_running = getattr(self, "_show_was_running", False)
        self._show_was_running = running
        if was_running and not running and getattr(self, "_projector_for_show", False):
            # The projector Present opened goes away with the show (and Presenter View with it).
            QTimer.singleShot(0, self._exit_stage_mode)
        if was_running and not running and state.ended_outside_on_slide:
            self.toast.show_toast(
                "The slide show was closed outside ReplSlide (in PowerPoint, or PowerPoint "
                f"stopped). Press Shift+F5 to carry on from slide {state.ended_outside_on_slide}."
            )
        has_deck = bool(state.deck_name)
        if has_deck != getattr(self, "_projector_had_deck", has_deck):
            self._refresh_projector_layout_if_open()
        self._projector_had_deck = has_deck
        if running and not was_running:
            # Starting a slide show means "look at the slides": Follow me must project them,
            # not whatever editor had focus before Present was pressed.
            self._focus_zone = FocusZone.STAGE
            # Keyboard focus too: Ctrl+Shift+M / Ctrl+Shift+L follow the focused pane, and the
            # code editor kept it, so they armed ink on the code instead of the slides.
            fw = QApplication.focusWidget()
            if fw is None or not self.stage.isAncestorOf(fw):
                self.stage.canvas.setFocus(Qt.FocusReason.OtherFocusReason)
            self._refresh_projector_layout_if_open()
            QTimer.singleShot(0, self._open_projector_for_show)
        self.btn_present.setEnabled(self.stage.btn_start_end.isEnabled())
        self.ribbon_chrome.command_row.set_present_label(running, self._command_shortcuts().get("present.start", "F5"))  # v2x-neon:
        chrome.set_icon_name(self.btn_present, "square-filled" if running else "presentation")
        self.btn_present.setToolTip(
            "End the slide show (Esc)" if running else "Start slide show from the current slide (F5)"
        )
        if self.stage_mode_window.isVisible():
            self.stage_mode_window.apply_state(state)

        steps_sup = (
            state.capabilities.get(CapabilityName.STEP_COUNT.value) is not None
            and state.capabilities[CapabilityName.STEP_COUNT.value].status
            is CapabilityStatus.SUPPORTED
            # Live steps mean nothing once the show has ended: it read "Step 3/4" after End Show.
            and (state.session_state is SessionState.RUNNING or state.backend_mode is not BackendMode.COM_LIVE)
        )
        snap = (
            NavSnapshot(
                slide=state.slide_index,
                slide_count=state.slide_count,
                click_index=state.step_index,
                click_count=state.step_count,
                running=state.session_state is SessionState.RUNNING,
                end_of_show=state.end_of_show,
            )
            if state.slide_count > 0
            else None
        )
        self.lbl_slide_status.setText(
            status_bar_text(snap, steps_supported=steps_sup)
            if state.deck_name
            else "No presentation"
        )
        self.lbl_status_timer.setText(format_clock(state.timer.elapsed_s))
        self._sync_status_timer()

        # Attach or detach external StageOverlayWindow over PowerPoint HWND when COM_LIVE RUNNING
        hwnd = self.controller.presentation.window_handle()
        if (
            state.backend_mode is BackendMode.COM_LIVE
            and state.session_state is SessionState.RUNNING
            and hwnd is not None
            and hwnd > 0
        ):
            if self.external_stage_overlay._target_hwnd != hwnd:
                self.external_stage_overlay.attach_hwnd(hwnd)
                self._sync_live_slide_ink()
        else:
            if self.external_stage_overlay._target_hwnd > 0:
                self.external_stage_overlay.detach()
        # P1-6: keep the F11 pill above PowerPoint's own slideshow window.
        self.stage_mode_window.set_live_mode(
            self.stage_mode_window.isVisible() and self.external_stage_overlay._target_hwnd > 0
        )

        self._refresh_enablement()

    def _on_run_state(self, state: RunViewState) -> None:
        if state.state is not RunState.IDLE:
            self.bottom_panel.show()  # "Code only" hides it until a program has something to say
        running = state.state in (RunState.COMPILING, RunState.RUNNING, RunState.STOPPING)
        self.workbench.set_run_active(running)
        if hasattr(self, "ribbon_chrome"):
            self.ribbon_chrome.command_row.set_run_active(running)
        if state.state is RunState.FINISHED and state.summary is not None:
            ok = state.summary.kind.value == "exit_code" and (state.summary.exit_code or 0) == 0
            rid = state.run_id or f"{state.summary.message}:{ok}"
            if not ok and rid != getattr(self, "_last_shaken_run_id", ""):
                self._last_shaken_run_id = rid
                if hasattr(self, "btn_problems") and self.btn_problems.isVisible():
                    from ui import motion as _motion

                    _motion.shake_widget_once(self.btn_problems)
        if state.output_stream and self.bottom_panel.is_collapsed:
            # Spec 2.7: output arriving while the panel is folded opens it at Compact height.
            self._bottom_panel_auto_opening = True
            try:
                self.bottom_panel.set_collapsed(False)
                self.bottom_panel._request_size("compact")
            finally:
                self._bottom_panel_auto_opening = False
        self.bottom_panel.apply_run_state(state)
        if state.run_id and state.run_id != getattr(self, "_caption_run_id", ""):
            # A new run: the projector's Output view shows this file's output from now on.
            self._caption_run_id = state.run_id
            self._last_run_path = self.controller.tabs.active
            self.stage_mode_window.output_view.clear_chart()
            self._refresh_projector_caption()
        self._refresh_enablement()

    def _on_problems_state(self, state: ProblemsViewState) -> None:
        self._problems_items = tuple(state.items)
        self.bottom_panel.apply_problems_state(state)
        self.workbench.update_gutter_diagnostics(state.items)
        if hasattr(self, "btn_problems"):
            # v2x-luna: use the same category breakdown for plain text and its tooltip.
            errors, warnings, reference_differences, other = problem_summary_counts(state)
            self.btn_problems.setText(
                problem_summary_text(errors, warnings, reference_differences, other)
            )
            self.btn_problems.setToolTip(
                problem_summary_tooltip(errors, warnings, reference_differences, other)
            )

    def _on_benchmark_state(self, state: BenchmarkViewState) -> None:
        self.bottom_panel.apply_benchmark_state(state)
        self.stage_mode_window.output_view.update_bench(state)  # live on the projector

    def _open_tool_tab(self, key: str) -> None:
        """Show a tool page (benchmark | visualizer | lens) as a Lab tab (spec 2.6 / 2.7)."""
        from ui.panes.bottom_panel import BottomPanel

        title, icon = BottomPanel.TOOL_PAGES[key]
        if key == "benchmark":
            self.bottom_panel.set_benchmark_implementations(len(self.controller.runnable_project_files()))
        self.workbench.open_tool_tab(key, self.bottom_panel.tool_page(key), title, icon)

    def _insert_viz_example(self) -> None:
        """Visualizer empty state: add one sample @viz line to the current file."""
        path = self.controller.tabs.active
        if not path:
            self.toast.show_toast("Open a source file first, then insert the @viz example.")
            return
        ed = self.workbench.editor
        line = VisualizerView.EXAMPLE_LINE
        if path.endswith(".py"):
            stmt = f'print("{line}")'
        elif path.endswith((".cpp", ".cc", ".cxx", ".hpp")):
            stmt = f'std::cout << "{line}" << std::endl;'
        elif path.endswith(".java"):
            stmt = f'System.out.println("{line}");'
        elif path.endswith((".js", ".mjs", ".cjs")):
            stmt = f'console.log("{line}");'
        else:
            stmt = f'printf("{line}\\n");'
        cur = ed.textCursor()
        cur.movePosition(cur.MoveOperation.EndOfBlock)
        cur.insertText("\n" + stmt)
        ed.setTextCursor(cur)
        self._open_tool_tab("visualizer")
        self.toast.show_toast("Added a sample @viz line. Run the file to see it animate.")

    def _run_with_visualizer(self) -> None:
        if not bool(self.controller.settings.get("run.visualizer")):
            self.controller.settings.set("run.visualizer", True)
            self._apply_all_settings_and_theme()
        self.execute_command("run.run")

    def _show_bench_on_projector(self, chart) -> None:
        """Benchmark chart full size on the projector; it keeps updating while the run goes."""
        if normalize_source(self.controller.settings.get("display.projector_source")) != "output":
            self._set_projector_source("output")
        elif not self.stage_mode_window.isVisible():
            self._toggle_stage_mode()
        self.stage_mode_window.output_view.show_bench_chart(chart)
        self._refresh_projector_caption()

    def _reprobe_machine(self) -> EnvironmentViewState:
        env = self.controller.probe_environment(run_com_probe=False)
        self.controller.refresh_math_tools()
        return env

    def _on_math_tools_state(self, state: MathToolsViewState) -> None:
        # The probe runs in the background and can report after the window has been torn down
        # (closing the app mid-probe): its labels are gone then, so there is nothing to update.
        from shiboken6 import isValid

        if not isValid(self.home_view):
            return
        self.home_view.set_math_tools(state)
        dlg = getattr(self, "_env_dialog", None)
        if dlg is not None and isValid(dlg):
            dlg.set_math_lines(self._math_report_lines(state))

    def _math_report_lines(self, state: MathToolsViewState) -> list[str]:
        from application.math_tools import interpreter_hint, report_lines

        lines = report_lines(state)
        run_py = self.controller.environment_view().python.path
        hint = interpreter_hint(state, run_py)
        return lines + (["", "Tip: " + hint] if hint else [])

    def _on_environment_state(self, env: EnvironmentViewState) -> None:
        self.home_view.set_environment(env)
        tip_lines = []
        if env.c_compiler.found:
            tip_lines.append(f"C/C++: {env.c_compiler.name} {env.c_compiler.version}")
        if env.python.found:
            tip_lines.append(f"Python: {env.python.version}")
        for name, tool in (("Java", env.jdk), ("Node.js", env.node)):
            if tool is not None and tool.found:
                tip_lines.append(f"{name}: {tool.version}")
        self.btn_toolchain.setToolTip("\n".join(tip_lines + ["Click to choose a toolchain."]))
        self._refresh_shell_chips()  # v2x-neon:
        self._refresh_enablement()

    def _on_slide_index_changed(self, _slide: int) -> None:
        nv = self.workbench.notes_view  # P2-17: follow the slide in Notes
        nv.follow_slides = bool(self.controller.settings.get("notes.follow_slides"))
        nv.set_stage_slide(self.controller.presentation.view_state().slide_index)
        release_pin = bool(
            self.controller.settings.get("annotation.spotlight_release_pin_on_slide_change")
        )
        for ov in (
            self.stage.stage_overlay,
            self.external_stage_overlay.overlay,
            self.stage_mode_window.overlay,
        ):
            ov.clear_all()
            if release_pin and ov.spotlight_view_state().pinned:
                ov.notify_slide_changed()

    # -- Keyboard Routing & Focus Zones -----------------------------------

    def eventFilter(self, watched, event) -> bool:
        # Installed on the whole application: every event of every widget passes here, so
        # anything that is not a key or mouse press leaves at once.
        etype = event.type()
        if etype != QEvent.Type.KeyPress and etype != QEvent.Type.MouseButtonPress:
            return False
        if self._held_view is not None and isinstance(watched, QWidget):
            if etype == QEvent.Type.MouseButtonPress or (event.text().strip() and not event.modifiers() & _SHORTCUT_KEYS):
                self._follow_again(watched)
        if etype == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if self._handle_routed_keypress(event):
                return True
        elif etype == QEvent.Type.MouseButtonPress and not self._stage_window_alive():
            # Torn down without closeEvent (the filter outlived its window): stand down for good.
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            return False
        elif (
            etype == QEvent.Type.MouseButtonPress
            and isinstance(watched, QWidget)
            and self.stage_mode_window.isVisible()
            and self.isAncestorOf(watched)
        ):
            # Follow me: a click on the slides (which take no focus) still moves the projector.
            before = self._focus_zone
            if self._detect_focus_zone(watched) is not before:
                self._refresh_projector_layout()
        return super().eventFilter(watched, event)

    def _handle_routed_keypress(self, event: QKeyEvent) -> bool:
        chord = qt_event_to_chord(event)
        if chord is None:
            return False
        if str(chord) == "F10" and self.pages.currentIndex() == 1 and QApplication.activeModalWidget() is None:
            self.ribbon_chrome.focus_command_row()  # spec 2.4: F10 focuses the command row
            return True

        active_modal = QApplication.activeModalWidget()
        dialog_open = isinstance(active_modal, QDialog)
        popup_open = QApplication.activePopupWidget() is not None

        fw = QApplication.focusWidget()
        text_focused = isinstance(fw, (QLineEdit, QPlainTextEdit, QTextEdit))
        # Keys pressed in the Presenter View or on the projector drive the show: their
        # read-only notes are not a text field, and the editor's zone must not claim them.
        in_show_window = self._is_show_window_widget(fw)
        if in_show_window and text_focused and getattr(fw, "isReadOnly", lambda: False)():
            text_focused = False

        # Let CodeEditor handle its own Tab / Shift+Tab / Enter / AutoClose / Ctrl+/ / Ctrl+M directly
        if fw is self.workbench.editor and chord.key == "Tab" and not chord.modifiers:
            return False
        if fw is self.workbench.editor and str(chord) == "Shift+Tab":
            return False
        # Tab in any other text field (Find/Replace, console stdin, Notes, dialogs) keeps
        # its native meaning instead of being turned into edit.suggest for the code editor.
        if chord.key == "Tab" and fw is not self.workbench.editor and isinstance(fw, (QLineEdit, QPlainTextEdit, QTextEdit)):
            return False

        ov = self._active_annotation_overlay()
        spot_vs = ov.spotlight_view_state()
        pres_vs = self.controller.presentation.view_state()

        ctx = RoutingContext(
            zone=FocusZone.STAGE if in_show_window else self._detect_focus_zone(fw),
            # The projector only owns the keys while it is the active window; on a second
            # display the presenter keeps typing code on the laptop with it open.
            stage_mode=self._projector_window_active(),
            clicker_mode=pres_vs.clicker_mode,
            text_input_focused=text_focused,
            ime_composing=bool(self.workbench.editor._ime_preedit),
            dialog_open=dialog_open,
            popup_open=popup_open,
            annotation_armed=ov._armed,
            spotlight_active=spot_vs.active,
            spotlight_pinned=spot_vs.pinned,
            suggestion_shown=self.controller.suggestions.shown is not None,
            # Attached decks can be browsed before a show starts on all backends (except NONE).
            show_running=(
                pres_vs.session_state is SessionState.RUNNING
                or (
                    bool(pres_vs.deck_name)
                    and pres_vs.session_state is SessionState.READY
                    and pres_vs.backend_mode is not BackendMode.NONE
                )
            ),
            show_live=pres_vs.session_state is SessionState.RUNNING,
            drag_in_progress=False,
            cue_pending=self.cue_ui.pending,
            program_input_focused=(fw is getattr(self.bottom_panel.console, "input", None)),  # v2x-neon:
        )

        overrides = dict(self.controller.settings.get("keyboard.overrides") or {})
        scope_overrides = dict(self.controller.settings.get("keyboard.scopes") or {})  # v2x-neon:
        bindings = effective_bindings(overrides)
        cmd_id = route_key(chord, ctx, bindings, scope_overrides=scope_overrides)  # v2x-neon:
        if str(chord) == "Ctrl+Shift+P" and (cmd_id is None or (cmd_id == "annot.pin_last" and not ov.has_marks())):
            cmd_id = "view.command_palette"
        if cmd_id is None:
            return False

        # Allow native Undo/Redo inside single-line QLineEdits (search bars, stdin)
        if isinstance(fw, QLineEdit) and cmd_id in ("edit.undo", "edit.redo"):
            return False
        # Code-editor shortcuts typed while writing Notes must not switch the Workbench
        # to Code mode and act on the hidden code buffer (WB-02/WB-03).
        if fw is self.workbench.notes_view.editor and cmd_id in (
            "edit.goto_line",
            "edit.toggle_comment",
            "edit.suggest",
        ):
            return False

        return self.execute_command(cmd_id)

    def _is_show_window_widget(self, fw: Optional[QWidget]) -> bool:
        """True for widgets in the Presenter View or the projector window (not the main window)."""
        if fw is None:
            return False
        win = fw.window()
        if win is self:
            return False
        view = getattr(getattr(self, "presenter", None), "view", None)
        return win is self.stage_mode_window or (view is not None and win is view)

    def _detect_focus_zone(self, fw: Optional[QWidget]) -> FocusZone:
        if fw is not None:
            if self.stage.isAncestorOf(fw) or fw is self.stage:
                self._focus_zone = FocusZone.STAGE
            elif self.bottom_panel.isAncestorOf(fw) or fw is self.bottom_panel:
                self._focus_zone = FocusZone.BOTTOM_PANEL
            elif self.statusBar().isAncestorOf(fw):
                self._focus_zone = FocusZone.STATUS_BAR
            elif self.workbench.isAncestorOf(fw) or fw is self.workbench:
                self._focus_zone = FocusZone.WORKBENCH
        return self._focus_zone

    def _cycle_focus_zone(self, *, forward: bool) -> None:
        if self.pages.currentIndex() == 0:
            self.home_view.btn_new.setFocus()
            return
        from ui.focus_cycle import FocusZoneCycler  # v2x-neon:

        self._focus_zone = FocusZoneCycler.cycle(self, self._focus_zone, forward=forward)  # v2x-neon:

    # -- Enablement & Theme Synchronization -------------------------------

    def _refresh_enablement(self) -> None:
        fw = QApplication.focusWidget()
        zone = self._detect_focus_zone(fw)
        ov = self._active_annotation_overlay()
        annot_vs = AnnotationViewState(
            armed=ov._armed,
            tool=ov._tool,
            duration_s=ov._duration,
            target_pane=ov._pane,
            mark_count=ov.mark_count()
            + self.stage.stage_overlay.mark_count()
            + self.workbench.code_overlay.mark_count(),
            spotlight=ov.spotlight_view_state(),
        )
        en_map = self.controller.command_enablement(
            focus_zone=zone,
            editor_focus=(fw in (self.workbench.editor, self.workbench.notes_view.editor)),
            console_focus=bool(fw and self.bottom_panel.console.isAncestorOf(fw)),
            console_has_content=self.bottom_panel.has_clearable_content(),
            stage_focus=(zone is FocusZone.STAGE or self._projector_window_active()),
            has_history=True,
            annotation_view=annot_vs,
            target_pane_exists=(self.pages.currentIndex() == 1),
        )
        for cmd_id, act in self._actions.items():
            en = en_map.get(cmd_id)
            if en is not None:
                if act.isEnabled() != en.enabled:
                    act.setEnabled(en.enabled)
                spec = COMMAND_BY_ID.get(cmd_id)
                base_lbl = spec.label if spec else cmd_id
                tip = f"{base_lbl} — {en.reason}" if (not en.enabled and en.reason) else base_lbl
                if act.toolTip() != tip:
                    act.setToolTip(tip)

        if "view.projector_preset" in self._actions:
            self._actions["view.projector_preset"].setChecked(self._projector_active)
        if "present.clicker_mode" in self._actions:
            self._actions["present.clicker_mode"].setChecked(
                self.controller.presentation.view_state().clicker_mode
            )
        if "edit.tab_moves_focus" in self._actions:
            self._actions["edit.tab_moves_focus"].setChecked(self.workbench.editor._tab_moves_focus)

        self._act_trash_file.setEnabled(
            bool(
                self.controller.projects.root is not None
                and self.controller.tabs.active
                and not self.controller.is_buffer_read_only(self.controller.tabs.active)
            )
        )
        if hasattr(self, "ribbon_chrome"):
            self.ribbon_chrome.sync(
                {cid: (e.enabled, e.reason or "") for cid, e in en_map.items()},
                self._ribbon_checked_state(),
                self._ribbon_contextual_state(),
                trash=(self._act_trash_file.isEnabled(), "" if self._act_trash_file.isEnabled() else "Open a source file that isn't read-only first."),
            )
            self._sync_ink_groups()

    def _apply_all_settings_and_theme(self) -> None:
        from ui import motion as _motion

        with _motion.suppress_motion():
            s = self.controller.settings
            pref = str(s.get("appearance.theme") or "system")
            touch_ui = bool(s.get("appearance.touch_friendly"))
            proj_cfg = self.tokens.projector() if self._projector_active else {}
            if self._projector_active:
                pref = getattr(self, "_projector_theme", "light")
            self.theme_manager.apply(
                pref, touch=touch_ui, projector=self._projector_active, accent=str(s.get("appearance.accent") or "blue")
            )
            self.slide_light.set_enabled(glow_allowed(
                wanted=s.get("appearance.background_glow") is not False,
                high_contrast=self.display_manager.high_contrast,
                battery_saver=battery_saver_on(),
            ))
            if hasattr(self, "ribbon_chrome"):
                self.ribbon_chrome.command_row.set_touch(touch_ui)
                r_layout = str(s.get("appearance.ribbon_layout") or "classic")
                r_show = str(s.get("appearance.ribbon_show") or "auto")
                if getattr(self, "_last_ribbon_display", None) != (r_layout, r_show):
                    self._last_ribbon_display = (r_layout, r_show)
                    self.ribbon_chrome.set_display(r_layout, r_show)
            if hasattr(self, "file_list"):
                self.file_list.on_settings_changed()

            chosen_fam = str(s.get("editor.code_font_family") or "").strip()
            stack = tuple(self.tokens.stack("code_stack"))
            code_fam = pick_font(((chosen_fam,) if chosen_fam else ()) + stack)
            self.workbench.editor.set_font_family(code_fam)
            self.workbench.editor.set_editor_options(
                tab_width=int(s.get("editor.tab_width") or 4),
                use_spaces=bool(s.get("editor.tab_use_spaces")),
                auto_close=bool(s.get("editor.auto_close_brackets")),
                line_numbers=bool(s.get("editor.show_line_numbers")),
                current_line=bool(s.get("editor.show_current_line")),
                indent_guides=bool(s.get("editor.show_indent_guides")),
            )
            self.workbench.editor.apply_display_options(
                word_wrap=bool(s.get("editor.word_wrap")),
                render_whitespace=str(s.get("editor.render_whitespace") or "none"),
                font_ligatures=bool(s.get("editor.font_ligatures")),
                line_height=int(s.get("editor.line_height") or 125),
                cursor_style=str(s.get("editor.cursor_style") or "line"),
            )
            # Full colouring costs about 1.4 s per MB on the UI thread; 0.25 MB keeps any open under about half a second.
            self.workbench.set_large_file_threshold(int(float(s.get("editor.max_highlight_file_mb") or 0.25) * 1024 * 1024))
            code_px = int(proj_cfg.get("code", 20)) if self._projector_active else int(s.get("editor.code_font_size") or 16)
            console_px = int(proj_cfg.get("console", 18)) if self._projector_active else int(s.get("editor.console_font_size") or 14)
            self.workbench.editor.zoom_to(code_px)
            self.bottom_panel.console.set_font_size(console_px)

            def _num(key: str, fallback):
                # Only a missing value falls back: a saved 0 (hard edge, idle-off disabled)
                # is a real choice and must survive a reload.
                val = s.get(key)
                return fallback if val is None or val == "" else val

            # Apply Spotlight settings across all overlays
            spot_cfg = SpotlightConfig(
                radius_pct=int(_num("annotation.spotlight_radius_pct", 14)),
                dim_pct=int(_num("annotation.spotlight_dim_pct", 75)),
                feather_px=saved_spotlight_feather(s.get("annotation.spotlight_feather_px")),
                ring=bool(s.get("annotation.spotlight_ring")),
                input_mode=SpotlightInputMode(
                    str(s.get("annotation.spotlight_input_mode") or "mouse_follow")
                ),
                click_mode=SpotlightClickMode(
                    str(s.get("annotation.spotlight_click_mode") or "pass_through")
                ),
                linger_s=float(_num("annotation.spotlight_linger_s", 1.5)),
                release_pin_on_slide_change=bool(
                    s.get("annotation.spotlight_release_pin_on_slide_change")
                ),
                idle_off_s=int(_num("annotation.spotlight_idle_off_s", 0)),
                fade_s=0.0 if self.display_manager.reduced_motion else 0.15,
            )
            dur_num = float(s.get("annotation.duration_s") or 0.0)
            dur_val: Optional[float] = None if dur_num <= 0.0 else dur_num

            for pal in self._annotation_palettes():
                pal.set_width_ui(int(_num("annotation.mark_width_px", 4)))
            self.stage.canvas.set_reduced_motion(bool(self.display_manager.reduced_motion))
            self.workbench.notes_view.set_math_renderer(  # P1-5
                self.controller.math_renderer if bool(s.get("editor.notes_math_typesetting")) else None
            )
            self.stage_mode_window.mirror.code.set_size_pct(int(_num("display.projector_code_size", 100)))
            self.stage_mode_window.fade_ms = 0 if self.display_manager.reduced_motion else self.tokens.motion_ms("panel")
            self.bottom_panel.viz_enabled = bool(s.get("run.visualizer"))  # P2-11
            for ov in self._all_overlays():
                ov.configure_spotlight(spot_cfg)
                ov.set_duration(dur_val)
                ov.set_mark_style(
                    width_px=float(_num("annotation.mark_width_px", 4)),
                    palm_rejection=bool(s.get("annotation.palm_rejection")),
                )

            # Rebuild shortcut labels in the menu bar only when key bindings changed: a full
            # rebuild on every settings tweak (font size, spotlight radius...) was wasted work.
            bindings_now = repr(sorted((s.get("keyboard.overrides") or {}).items()))
            if bindings_now != getattr(self, "_menu_bindings_snapshot", None):
                self._menu_bindings_snapshot = bindings_now
                self._build_menus()
            self._refresh_enablement()

    def _on_theme_applied(self, mode: str) -> None:
        colors = self.theme_manager.colors()
        theme_key = (mode, tuple(sorted(colors.items())))
        if getattr(self, "_last_theme_applied_key", None) == theme_key:
            return
        self._last_theme_applied_key = theme_key
        annot_colors = self.theme_manager.annotation_colors()
        spot_tokens = self.tokens.spotlight()
        chrome.retint_icons(self.icons, colors)
        self.slide_light.set_colors(colors)
        if hasattr(self, "ribbon_chrome"):
            self.ribbon_chrome.invalidate_fit_cache()
        self.home_view.set_colors(colors)
        self.workbench.set_board_palettes(self.tokens.colors("light"), self.tokens.colors("dark"))  # P2-20
        self.workbench.apply_theme(colors, annot_colors, spot_tokens)
        s = self.controller.settings
        self.workbench.set_ink_refine(
            bool(s.get("whiteboard.ink_refine")), s.get("whiteboard.ink_refine_size"), s.get("whiteboard.ink_refine_strength"), emit=False
        )
        board_pref = str(self.controller.settings.get("whiteboard.board_theme") or "auto")
        if self.workbench.board_theme != board_pref:
            self.workbench.set_board_theme(board_pref)
        self.stage.apply_theme(colors, annot_colors, spot_tokens)
        self.bottom_panel.apply_theme(colors)
        self.external_stage_overlay.overlay.set_colors(annot_colors)
        self.external_stage_overlay.overlay.set_spotlight_tokens(spot_tokens)
        self.stage_mode_window.apply_theme(colors, annot_colors, spot_tokens)
        self.btn_theme_toggle.setText("Dark" if mode == "dark" else "Light")
        self.btn_theme_toggle.setToolTip(f"Theme: {mode.capitalize()} — click to switch")
        self.stage._update_capability_banner(self.stage._state)
        apply_windows_titlebar_theme(self, mode == "dark")

    def _cycle_theme(self) -> None:
        cur = self.theme_manager.mode
        nxt = "dark" if cur == "light" else "light"
        if self._projector_active:
            # Under the preset the toggle changes only the runtime theme.
            self._projector_theme = nxt
        else:
            self.controller.settings.set("appearance.theme", nxt)
        self._apply_all_settings_and_theme()

    # -- Projector Preset & Layout Helpers --------------------------------

    def _toggle_projector_preset(self) -> None:
        # The preset is a runtime overlay only: it never writes settings.json, so closing
        # the app (or a crash) while it is on cannot overwrite the personal theme/fonts.
        self._projector_active = not self._projector_active
        self._projector_theme = "light"
        # Resizing every widget takes a moment: say so first and show a busy cursor, so the
        # press never looks ignored.
        if self._projector_active:
            self.toast.show_toast("Classroom sizing is on: larger text and buttons.")
        else:
            self.toast.show_toast("Classroom sizing is off.")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            self._apply_all_settings_and_theme()
        finally:
            QApplication.restoreOverrideCursor()

    def _maximise_pane(self, which: str) -> None:
        if self._saved_h_sizes is None:
            self._saved_h_sizes = self.h_splitter.sizes()
        total = max(800, sum(self.h_splitter.sizes()))
        if which == "workbench":
            self.stage.hide()
            self.workbench.show()
            self.h_splitter.setSizes([total, 0])
        else:
            self.workbench.hide()
            self.stage.show()
            self.h_splitter.setSizes([0, total])
        self._sync_layout_buttons()

    def apply_layout_preset(self, preset_id: str) -> bool:
        """P2-15: set the Workbench share of the width in one click and remember the choice."""
        p = layout_preset(preset_id)
        if p is None:
            return False
        self._saved_h_sizes = None
        self.workbench.show()
        self.stage.show()
        total = max(800, sum(self.h_splitter.sizes()) or self.width() - 6)
        self.h_splitter.setSizes(list(split_sizes(total, p.workbench_share)))
        self.controller.settings.set("view.layout_preset", p.id)
        self._sync_layout_buttons()
        self.toast.show_toast(f"Layout: {p.label}")
        return True

    def _apply_workspace_type_layout(self) -> None:
        """P2-19: Notes-only projects open on Notes with the Workbench; Slides-only on the Stage."""
        manifest = self.controller.projects.manifest
        if manifest is None:
            return
        wt = workspace_type(manifest.workspace_type)
        # Every type sets both mode and layout, so a previous project's layout never sticks.
        self.workbench.set_mode(WorkbenchMode.NOTES if wt.start_mode == "notes" else WorkbenchMode.CODE)
        if wt.start_layout == "workbench":
            self.execute_command("view.max_workbench")
        elif wt.start_layout == "stage":
            self.execute_command("view.max_stage")
        elif self.workbench.isHidden() or self.stage.isHidden():
            self._restore_split()

    def _toggle_stage_maximised(self) -> None:
        """P3-29 Stage header button: Stage-only layout, or back to the remembered split."""
        if self.workbench.isHidden() and not self.stage.isHidden():
            self._restore_split()
        else:
            self._maximise_pane("stage")

    def _restore_split(self) -> None:
        self.workbench.show()
        self.stage.show()
        if self._saved_h_sizes and all(sz > 80 for sz in self._saved_h_sizes):
            self.h_splitter.setSizes(self._saved_h_sizes)
        else:
            half = max(400, self.width() // 2)
            self.h_splitter.setSizes([half, half])
        self._saved_h_sizes = None
        self._sync_layout_buttons()

    def _open_projector_for_show(self) -> None:
        """Open projector on a second display when available, else open Presenter View directly."""
        if (
            not self.stage_mode_window.isVisible()
            and bool(self.controller.settings.get("display.projector_on_present"))
            and bool(self.controller.settings.get("display.stage_on_external"))
            and len(self.display_manager.descriptors()) >= 2
        ):
            self._present_command_pending = False
            self._toggle_stage_mode()
            self._projector_for_show = self.stage_mode_window.isVisible()
            return
        # One screen: only an explicit Present asks how to present. A show started any other
        # way stays in the Stage pane, so the lecturer can keep coding with PageDown driving the
        # slides (the mirrored-projector classroom flow).
        requested = getattr(self, "_present_command_pending", False)
        self._present_command_pending = False
        if not requested or self.stage_mode_window.isVisible():
            return
        if self.controller.presentation.view_state().session_state is not SessionState.RUNNING:
            return
        # On a mirrored projector the class sees this screen, so the teacher picks each time:
        # their notes (Presenter View) or only the slides.
        choice = self._ask_single_screen_present()
        if choice == "presenter":
            self.presenter.open_for_present()
        elif choice == "slides":
            self._toggle_stage_mode()
            self._projector_for_show = self.stage_mode_window.isVisible()

    def _ask_single_screen_present(self) -> str:
        """One screen: "presenter", "slides", or "" (keep the show in the Stage pane)."""
        box = QMessageBox(self)
        box.setWindowTitle("Present on this screen")
        box.setText("How should the slide show appear on this screen?")
        box.setInformativeText(
            "If the projector mirrors this screen, the class sees everything on it, "
            "including Presenter View's notes."
        )
        btn_slides = box.addButton("Slides only", QMessageBox.ButtonRole.AcceptRole)
        btn_presenter = box.addButton("Presenter View (notes)", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Stay in ReplSlide", QMessageBox.ButtonRole.RejectRole)
        # v2x-luna: reserve space for the full label plus 16 px on each side.
        _reserve_button_label_widths(box.buttons())
        box.setDefaultButton(btn_slides)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_slides:
            return "slides"
        if clicked is btn_presenter:
            return "presenter"
        return ""

    def _projector_back_to_slides(self) -> None:
        """Present means "look at the slides": a projector left on a view without slides
        (Whiteboard, Code, Output, Image) goes back to Follow me, which shows the slides."""
        chosen = normalize_source(self.controller.settings.get("display.projector_source"))
        if chosen != FOLLOW and not chosen.startswith("slides"):
            self.controller.settings.set("display.projector_source", FOLLOW)
            self._refresh_projector_layout_if_open()

    def _end_show_from_presenter(self) -> None:
        """End Show from Presenter View closes Stage Mode (if open) and ends a running show."""
        self._exit_stage_mode()
        if self.controller.presentation.view_state().session_state is SessionState.RUNNING:
            self.execute_command("present.exit")

    def _hint_projector(self) -> None:
        """Present runs the show inside the stage pane; with an extended second
        display nothing reaches the projector until Stage Mode (F11) is opened.
        Say so once per session instead of leaving the room looking at wallpaper."""
        if getattr(self, "_projector_hint_shown", False) or self.stage_mode_window.isVisible():
            return
        if len(self.display_manager.descriptors()) < 2:
            return
        if bool(self.controller.settings.get("display.projector_on_present")) and bool(
            self.controller.settings.get("display.stage_on_external")
        ):
            return  # the projector opens by itself
        self._projector_hint_shown = True
        self.toast.show_toast(
            "Second display detected — press F11 to open the projector there. "
            "(Windows “Duplicate” mirrors this whole workspace instead.)"
        )

    # -- Whiteboard handwriting cleaner ---------------------------------------------

    def _save_ink_refine(self, enabled: bool, size: int, strength: str) -> None:
        s = self.controller.settings
        s.set("whiteboard.ink_refine", bool(enabled))
        s.set("whiteboard.ink_refine_size", int(size))
        s.set("whiteboard.ink_refine_strength", str(strength))
        self.toast.show_toast(f"Auto-tidy handwriting {'on' if enabled else 'off'} · {size} px")

    def _on_ink_tidied(self, count: int, how: str) -> None:
        if how == "auto":
            return  # silent while writing
        if how == "restore":
            msg = f"Original writing restored ({count} strokes)." if count else "Nothing was tidied."
        elif how == "preview":
            msg = f"Preview: {count} strokes tidied. Accept or Cancel just above the board." if count else "Nothing to tidy."
        else:
            msg = f"Tidied {count} strokes (Ctrl+Z undoes it)." if count else "Nothing to tidy."
        self.toast.show_toast(msg)

    def _toggle_stage_mode(self) -> None:
        if self.stage_mode_window.isVisible():
            self._exit_stage_mode()
            return
        pref_mon = str(self.controller.settings.get("presentation.stage_display") or "primary")
        ext_stage = bool(self.controller.settings.get("display.stage_on_external"))
        target = self.display_manager.select_stage_screen(
            preferred_name=pref_mon,
            stage_on_external=ext_stage,
        )
        geom = target.geometry() if target is not None else QRect(0, 0, 1280, 720)
        self.stage_mode_window.apply_state(self.controller.presentation.view_state())
        self._refresh_projector_layout()
        # Hand over the screen itself, not just its rectangle (2.0.3: plugged in late).
        self.stage_mode_window.enter_on_geometry(geom, target)
        self.focus_tip.maybe_show(host=self.stage_mode_window)  # P4-33: on the window in front
        own = self.screen()
        if own is not None and not own.geometry().intersects(geom):
            # On a second display the projector is for the room: typing stays on the laptop.
            QTimer.singleShot(0, self._reactivate_after_projector)

    def _reactivate_after_projector(self) -> None:
        come_forward(self)
        self.raise_()

    # -- Projector (ReplSlide Stage) ------------------------------------------

    def _projector_surfaces(self, surface: str):
        wb = self.workbench
        if surface == "whiteboard":
            wb.lay_out_hidden_page(wb.board_page)
            return [(wb.wb_host, 1.0)]
        if surface == "image":
            wb.lay_out_hidden_page(wb.image_page)
            return [(wb.img_host, 1.0)]
        return []

    def _resize_projected_code(self, step: int) -> None:
        """A- / A+: the projector's code only; the laptop keeps its own text size."""
        settings = self.controller.settings
        spec = SETTINGS_BY_KEY["display.projector_code_size"]
        pct = max(spec.minimum, min(spec.maximum, int(settings.get(spec.key)) + step * 10))
        settings.set(spec.key, pct)
        self.stage_mode_window.mirror.code.set_size_pct(pct)
        self.toast.show_toast(f"Code on the projector: {pct}%")

    def hold_projector_view(self) -> None:
        """Changing My screen moves the focus and the Lab, but must not change what students see.
        Follow me goes on from the lecturer's next click or typing."""
        if self.stage_mode_window.isVisible() and self._held_view is None:
            self._held_view = (self._focus_zone, self.workbench.mode)

    def _follow_again(self, widget: QWidget) -> None:
        if self.isAncestorOf(widget) and not self.show_bar_row.isAncestorOf(widget):
            self._held_view = None
            self._detect_focus_zone(widget)
            self._refresh_projector_layout_if_open()

    def _set_projector_source(self, key: str) -> None:
        self._held_view = None
        self._blank_over = False
        source = normalize_source(key)
        self.controller.settings.set("display.projector_source", source)
        # v2x-neon: keep Workbench, Layout, and Students see strictly independent (changing
        # Students see never switches the laptop's active Workbench).
        self._refresh_projector_layout()
        if not self.stage_mode_window.isVisible():
            self._toggle_stage_mode()
        lay = self.stage_mode_window.projector_layout
        self.toast.show_toast("Students see: " + SOURCE_LABELS.get(lay.source, lay.source))

    def _unblock_deck(self) -> None:  # v2x-claude A13: only on the lecturer's click
        import ui.labels.presenter as PL

        if not self.controller.unblock_deck():
            self.toast.show_toast(PL.OPEN_UNBLOCK_FAILED)

    def _presenter_activity(self, key: str) -> None:  # v2x-claude: Presenter View Activities row
        if key == "predict":
            self.predict_ui.toggle()
        elif key == "poll":
            if self.controller.polls.poll is not None and not self.predict_ui.active:
                self.controller.polls.end()  # pressed again: end the running poll
            else:
                self.polls_ui.start()

    def blank_over_this_view(self) -> None:
        """Only the slides can go blank, so they take the place of the chosen view until the blank is
        lifted. The choice itself stays saved."""
        self._held_view = None
        self._blank_over = True
        self._refresh_projector_layout()

    def students_see_choice(self) -> str:
        return "slides" if self._blank_over else normalize_source(self.controller.settings.get("display.projector_source"))

    def _refresh_projector_layout(self, *_args) -> None:
        chosen = self.students_see_choice()
        zone, mode = self._held_view or (self._focus_zone, self.workbench.mode)
        layout = resolve_layout(
            chosen,
            zone=zone,
            workbench_mode=mode,
            has_slides=bool(self.controller.presentation.view_state().deck_name),
        )
        self.stage_mode_window.set_projector_layout(layout, chosen)
        self._refresh_projector_caption()
        presenter = getattr(self, "presenter", None)  # v2x-claude: "Students see" + badge in words
        if presenter is not None:
            presenter.sync_header()

    # -- projector caption: which code file the room is looking at ------------

    def _file_chip(self, path: str, extra: str = "") -> str:
        muted = chrome.current_colors().get("text-muted", "gray")
        name = html.escape(Path(path).name)
        tail = f'<span style="color:{muted}">&nbsp;&nbsp;{html.escape(extra)}</span>' if extra else ""
        return f'<span style="color:{self.file_colors.hex(path)}">&#9679;</span>&nbsp;<b>{name}</b>{tail}'

    def _projector_caption_html(self) -> str:
        lay = self.stage_mode_window.projector_layout
        if lay.slides or lay.mirror is None:
            return ""
        out = self.stage_mode_window.output_view
        if lay.mirror == "output" and out.showing_chart and out.chart.result is not None:
            names = list(out.chart.result.series)
            what = "peak memory" if out.chart.graph_metric == "memory" else "runtime"
            # Plain spaces around "vs" and the dash: break points, so a long caption wraps.
            chips = "&nbsp; vs &nbsp;".join(self._file_chip(n) for n in names)
            return f"{chips} &nbsp;&mdash; {what} against input size"
        path = getattr(self, "_last_run_path", None) if lay.mirror == "output" else None
        path = path or self.controller.tabs.active
        if not path or Path(path).suffix.lower() in {".md", ".txt", ".json", ".csv", ""}:
            return ""
        if lay.mirror in ("whiteboard", "image"):
            return ""
        est = self.complexity_hints.cached(path)
        extra = f"expected {est.time.label} time" if est is not None else ""
        if lay.mirror == "output":
            extra = "output" + (f"  ·  {extra}" if extra else "")
        return self._file_chip(path, extra)

    def _refresh_projector_caption(self) -> None:
        if hasattr(self, "complexity_hints"):
            self.stage_mode_window.set_caption(self._projector_caption_html())

    def _show_chart_on_projector(self, chart) -> None:
        """Complexity Studio: draw its graph full size on the projector (Output view)."""
        if normalize_source(self.controller.settings.get("display.projector_source")) != "output":
            self._set_projector_source("output")
        elif not self.stage_mode_window.isVisible():
            self._toggle_stage_mode()
        self.stage_mode_window.output_view.show_chart(chart)
        self._refresh_projector_caption()

    def _stage_window_alive(self) -> bool:
        """False once this window is torn down: its own late timers and signals must not touch
        the already-deleted projector window (seen in the v2.4 merged test run)."""
        return shiboken6.isValid(self.stage_mode_window)

    def _refresh_projector_layout_if_open(self, *_args) -> None:
        if self._stage_window_alive() and self.stage_mode_window.isVisible():
            self._refresh_projector_layout()

    def _on_app_focus_changed(self, _old, new) -> None:
        try:
            if new is None or not self.isVisible() or not self.stage_mode_window.isVisible():
                return
        except RuntimeError:  # this window is being torn down
            return
        if not self.isAncestorOf(new):
            return  # popups, dialogs and the projector itself keep the last zone
        before = self._focus_zone
        if self._detect_focus_zone(new) is not before:
            self._refresh_projector_layout()

    def _projector_has_slides(self) -> bool:
        return self.stage_mode_window.isVisible() and self.stage_mode_window.projector_layout.slides

    def _on_pane_alignment(self, rect_obj: object, dpr: float) -> None:
        # While the projector shows slides, live PowerPoint belongs there, not in the pane.
        if self._projector_has_slides():
            return
        self._on_stage_alignment(rect_obj, dpr)

    def _on_projector_alignment(self, rect_obj: object, dpr: float) -> None:
        # Live PowerPoint is embedded in the projector's slide region (a child window there),
        # so it expands to fill it and needs no topmost pinning; the pane's box stays empty.
        self.stage.set_live_elsewhere(True)
        self._on_stage_alignment(rect_obj, dpr)

    def _pin_show_on_projector(self, hwnd: int) -> None:
        if not self._projector_has_slides():
            return
        set_window_topmost(hwnd, True)
        self._show_pinned_hwnd = hwnd
        self.stage_mode_window.lift_above_slideshow()
        if self.external_stage_overlay._target_hwnd > 0:
            self.external_stage_overlay.sync_geometry_and_styles()

    def _unpin_show(self) -> None:
        hwnd = getattr(self, "_show_pinned_hwnd", 0)
        if hwnd:
            set_window_topmost(hwnd, False)
            self._show_pinned_hwnd = 0

    def _park_live_show(self) -> None:
        """The projector shows code or a board: put live PowerPoint back in the Stage pane,
        or off screen when the pane is hidden, so it never covers the mirrored surface."""
        self._unpin_show()
        # Back into the Stage pane's box (invisible there while the pane itself is hidden).
        self.stage.set_live_elsewhere(False)

    def _keep_show_when_projector_closes(self) -> None:
        """PowerPoint's show is a child of the projector window, and Windows destroys children
        with their parent: after a pulled cable the room saw black when the projector came back
        (v2.9.0 live round). Take it out first; it then waits in the Stage pane."""
        if (not self.stage_mode_window.projector_layout.slides
                or self.controller.presentation.view_state().session_state is not SessionState.RUNNING):
            return
        self._unpin_show()
        self.controller.presentation.release_external_window()
        QTimer.singleShot(0, self, self._show_waits_in_stage_pane)

    def _show_waits_in_stage_pane(self) -> None:
        if not self.stage_mode_window.isVisible():  # not reopened in the meantime
            self.stage.set_live_elsewhere(False)

    def _exit_stage_mode(self) -> None:
        self._projector_for_show = False
        self._held_view = None
        if self.stage_mode_window.isVisible():
            self._unpin_show()
            self.stage_mode_window.close()
            self.stage.set_live_elsewhere(False)

    def _zoom_focused(self, direction: int) -> None:
        fw = QApplication.focusWidget()
        if fw is not None and self.bottom_panel.console.isAncestorOf(fw):
            cur = self.bottom_panel.console.output.font().pixelSize()
            if cur <= 0:
                cur = int(self.controller.settings.get("editor.console_font_size") or 14)
            target = 14 if direction == 0 else max(10, min(36, cur + direction))
            self.bottom_panel.console.set_font_size(target)
            return
        if direction > 0:
            self.workbench.editor.zoom_in()
        elif direction < 0:
            self.workbench.editor.zoom_out()
        else:
            self.workbench.editor.zoom_reset(int(self.controller.settings.get("editor.code_font_size") or 16))

    # -- Annotation & Spotlight Target Helpers ----------------------------

    def _all_overlays(self) -> tuple[AnnotationOverlay, ...]:
        return (
            self.workbench.code_overlay,
            self.workbench.board_overlay,
            self.workbench.image_overlay,
            self.stage.stage_overlay,
            self.external_stage_overlay.overlay,
            self.stage_mode_window.overlay,
        )

    def _sync_live_slide_ink(self, *_args) -> None:
        """Stage pen / Spotlight buttons -> the on-top ink window over a live show."""
        ext = self.external_stage_overlay
        if ext._target_hwnd <= 0 or self._projector_owns_ink():
            return
        ov = ext.overlay
        if ov.armed != self.stage.btn_annot.isChecked():
            ov.set_armed(self.stage.btn_annot.isChecked())
        if ov.spotlight_machine.active != self.stage.btn_spot.isChecked():
            ov.set_spotlight_active(self.stage.btn_spot.isChecked())
        ext.sync_geometry_and_styles()

    def _live_slide_ink_changed(self, *_args) -> None:
        """The on-top ink window turned on or off another way (Esc, Done, a key): show it on the
        Stage buttons, or the next click on them would only undo the mismatch."""
        ext = self.external_stage_overlay
        if ext._target_hwnd <= 0 or self._projector_owns_ink():
            return
        ov = ext.overlay
        for btn, on in ((self.stage.btn_annot, ov.armed), (self.stage.btn_spot, ov.spotlight_machine.active)):
            if btn.isChecked() != on:
                btn.setChecked(on)

    def _stage_mode_overlay(self) -> AnnotationOverlay:
        """P1-6: in F11 with live PowerPoint, ink goes on the topmost overlay above the show."""
        if self.external_stage_overlay._target_hwnd > 0:
            return self.external_stage_overlay.overlay
        return self.stage_mode_window.overlay

    def _toggle_stage_mode_annotation(self) -> None:
        ov = self._stage_mode_overlay()
        ov.set_armed(not ov.armed)
        self.stage_mode_window.set_annotation_checked(ov.armed)
        if ov is self.external_stage_overlay.overlay:
            self.external_stage_overlay.sync_geometry_and_styles()

    def _projector_window_active(self) -> bool:
        if not self._stage_window_alive():
            return False
        return self.stage_mode_window.isVisible() and self.stage_mode_window.isActiveWindow()

    def _projector_owns_ink(self) -> bool:
        """Ink/Spotlight go on the projector's slides unless a mirrored surface is in use:
        a mirror copies the laptop surface, so its own overlay is the one to draw on."""
        if not self._stage_window_alive() or not self.stage_mode_window.isVisible():
            return False
        lay = self.stage_mode_window.projector_layout
        if not lay.slides:
            return False
        if lay.mirror is None or self._projector_window_active():
            return True
        return self._focus_zone is FocusZone.STAGE

    def _active_annotation_overlay(self) -> AnnotationOverlay:
        if getattr(self, "_ink_override", None) is not None:
            return self._ink_override
        if self._projector_owns_ink():
            return self._stage_mode_overlay()
        if self.external_stage_overlay._target_hwnd > 0:
            return self.external_stage_overlay.overlay
        zone = self._detect_focus_zone(QApplication.focusWidget())
        if zone is FocusZone.STAGE:
            return self.stage.stage_overlay
        return self.workbench.active_overlay()

    def _toggle_annotation_on_active_target(self) -> None:
        # The projector's slides own annotation while shown (Esc / Ctrl+Shift+M disarm it there).
        if self._projector_owns_ink():
            self._toggle_stage_mode_annotation()
            return
        zone = self._detect_focus_zone(QApplication.focusWidget())
        if zone is FocusZone.STAGE:
            # Over a live show, _sync_live_slide_ink carries this to the on-top ink window.
            self.stage.btn_annot.setChecked(not self.stage.btn_annot.isChecked())
        else:
            self.workbench.btn_annot.setChecked(not self.workbench.btn_annot.isChecked())

    def _toggle_spotlight_on_active_target(self) -> None:
        if self._projector_owns_ink():
            ov = self._stage_mode_overlay()
            ov.set_spotlight_active(not ov.spotlight_machine.active)
            if ov is self.external_stage_overlay.overlay:
                self.external_stage_overlay.sync_geometry_and_styles()
            return
        zone = self._detect_focus_zone(QApplication.focusWidget())
        if zone is FocusZone.STAGE:
            self.stage.btn_spot.setChecked(not self.stage.btn_spot.isChecked())
        else:
            self.workbench.btn_spot.setChecked(not self.workbench.btn_spot.isChecked())

    def _select_annot_tool(self, tool: AnnotationTool) -> None:
        ov = self._active_annotation_overlay()
        ov.set_tool(tool)
        if tool is AnnotationTool.HIGHLIGHT:
            # "Highlight" (key 3) is the yellow highlighter, as on the palette; the freehand
            # tool alone kept whatever pen colour was last chosen (red after key 1).
            ov.set_brush("highlight")
        if tool is AnnotationTool.SPOTLIGHT:
            ov.set_spotlight_active(True)

    def _pin_newest_mark(self) -> None:
        """P2-14: pin (or unpin) the most recent mark across every overlay."""
        newest = max(
            (ov for ov in self._all_overlays() if ov.newest_mark_created() is not None),
            key=lambda ov: ov.newest_mark_created(),
            default=None,
        )
        if newest is None:
            return
        if not newest.marks_fade():
            self.toast.show_toast("Marks are set to Hold, so they already stay until cleared.")
            return
        pinned = newest.pin_last_mark()
        self.toast.show_toast("Mark pinned." if pinned else "Mark unpinned; it will fade.")

    def _clear_all_annotations(self) -> None:
        for ov in self._all_overlays():
            ov.clear_all()

    # -- Project, File, & Dialog Operations -------------------------------

    def _refresh_home_data(self) -> None:
        from application.samples_and_templates import is_sample_project_path, sample_entries

        entries = self.controller.recent_projects()
        samples = sample_entries(self._samples_dir()) if self.controller.settings.get("general.samples_seeded") else []
        settings = self.controller.settings
        self.home_view.set_pinned([str(p) for p in (settings.get("general.pinned_projects") or ())])
        self.home_view.set_sample_paths([e.path for e in entries if not e.missing and is_sample_project_path(e.path)])
        self.home_view.set_menu_collapsed(bool(settings.get("general.home_menu_collapsed")))
        self.home_view.set_previews(self.controller.lesson_previews(samples))
        self.home_view.set_sample_lessons(samples)
        self.home_view.set_recents(entries)
        self.home_view.set_environment(self.controller.environment_view())
        self.home_view.set_math_tools(self.controller.math_tools_view())

    # -- v2.0 welcome screen actions ---------------------------------------

    def _samples_dir(self) -> Path:
        return self._samples_root or Path.home() / "Documents" / "ReplSlide Projects" / "Samples"

    def seed_sample_projects(self, samples_dir: Optional[Path] = None) -> list[Path]:
        """First run only: copy the 3 sample projects in. Never overwrites, never re-creates."""
        from application.samples_and_templates import seed_samples_once

        self._samples_root = samples_dir or self._samples_root
        try:
            created = seed_samples_once(self.controller, self._samples_dir())
        except (OSError, AppError) as exc:
            logging.getLogger(__name__).warning("Could not seed sample projects: %s", exc)
            return []
        self._refresh_home_data()
        return created

    def _restore_one_sample(self, path: Path) -> None:
        from application.samples_and_templates import restore_sample

        try:
            restore_sample(self.controller, path)
        except (OSError, AppError) as exc:
            logging.getLogger(__name__).warning("Could not make the sample again: %s", exc)

    def _restore_sample_projects(self) -> None:
        from application.samples_and_templates import restore_missing_samples

        try:
            restored = restore_missing_samples(self.controller, self._samples_dir())
        except (OSError, AppError) as exc:
            QMessageBox.warning(self, "Restore the sample lessons", f"The samples could not be restored: {exc}")
            return
        self._refresh_home_data()
        if restored:
            self.toast.show_toast(f"Restored {len(restored)} sample project(s). Your own projects were not touched.")
        else:
            self.toast.show_toast("All 3 sample lessons are already there. Nothing was changed.")

    def _show_template_gallery(self) -> None:
        if self.controller.projects.root is not None and self.pages.currentIndex() != 0:
            self._refresh_home_data()
            self.pages.setCurrentIndex(0)
        self.home_view.show_templates_page()

    def _open_machine_readiness(self) -> None:
        if self.pages.currentIndex() == 0:
            self.home_view.toggle_readiness_popover()
        else:
            self._open_environment_dialog()

    def _reveal_project_folder(self, path: str) -> None:
        from ui.context_menus import reveal_in_explorer

        if not reveal_in_explorer(path):
            self.toast.show_toast("That folder no longer exists.")

    def _set_project_pinned(self, path: str, pinned: bool) -> None:
        cur = [str(p) for p in (self.controller.settings.get("general.pinned_projects") or ())]
        if pinned and path not in cur:
            cur.append(path)
        elif not pinned:
            cur = [p for p in cur if p != path]
        self.controller.settings.set("general.pinned_projects", tuple(cur))
        self.home_view.set_pinned(cur)

    def _open_new_project_from_template(self, template_id: str) -> None:
        self._open_new_project_dialog(template_id=template_id)

    def _on_page_changed(self, index: int) -> None:
        self.backdrop.set_lights(BACKDROP if index == 1 else ONE_CORNER)
        self._refresh_light()
        on_home = index == 0
        on_workspace = index == 1
        # Spec 2.1 / 2.10: studio chrome status bar shows only in the Workspace (not Welcome or full-window AI Studio).
        self.menuBar().hide()
        self.statusBar().setVisible(on_workspace)
        for w in (self.lbl_caret, self.btn_problems):
            w.setVisible(on_workspace)
        self._sync_status_timer()
        has_project = self.controller.projects.root is not None
        self.btn_home_nav.setEnabled(has_project or not on_home)

    def _toggle_home_page(self) -> None:
        if self.pages.currentIndex() == 0 and self.controller.projects.root is not None:
            self.pages.setCurrentIndex(1)
        else:
            self._refresh_home_data()
            self.pages.setCurrentIndex(0)

    def _open_new_project_dialog(self, template_id: str = "") -> None:
        from application.samples_and_templates import TEMPLATE_BY_ID

        default_dir = Path.home() / "Documents" / "ReplSlide Projects"
        dlg = NewProjectDialog(
            default_parent_dir=default_dir,
            cloud_sync_checker=self.controller.check_cloud_sync_warning,
            default_link_or_copy=str(self.controller.settings.get("presentation.link_or_copy") or "link"),
            cpp_available=("cpp" in self.controller.language_registry().ids()),
            template=TEMPLATE_BY_ID.get(template_id) if template_id else None,
            parent=self,
        )
        try:
            if dlg.exec() == int(QDialog.DialogCode.Accepted) and dlg.project_spec is not None:
                if not self._leave_current_project():
                    return
                res = self.controller.create_project(
                    dlg.project_spec, lesson_template=dlg.selected_template_id(), topic=dlg.selected_topic()
                )
                if dlg.template_id:
                    from application.samples_and_templates import materialize_template

                    try:
                        materialize_template(self.controller, dlg.template_id)
                    except (OSError, AppError) as exc:
                        QMessageBox.warning(self, "Template", f"The project was created, but the template content could not be added: {exc}")
                if dlg.reference_path is not None:
                    if dlg.reference_path.is_file():
                        self.controller.attach_reference_file(dlg.reference_path, copy=True)
                    else:
                        # Never silently drop what the user asked for.
                        QMessageBox.warning(
                            self,
                            "Reference Not Attached",
                            f"The reference file '{dlg.reference_path}' could not be found, so it "
                            "was not attached. Use File > Attach > Finished code to add it later.",
                        )
                self._post_open_ui_sync(res.recovery)
        finally:
            self._dispose_modal_dialog(dlg)

    @staticmethod
    def _dispose_modal_dialog(dlg: QDialog) -> None:
        dlg.setParent(None)
        dlg.deleteLater()
        QCoreApplication.sendPostedEvents(dlg, QEvent.Type.DeferredDelete)

    def _browse_open_project(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Open ReplSlide Project", str(Path.home()))
        if chosen:
            self._open_project_folder(Path(chosen))

    def _leave_current_project(self) -> bool:
        """Before opening/creating/importing another project: confirm unsaved work, then
        fully close the current one so no buffer, autosave timer, overlay, or console
        output can leak into the next project. Returns False if the user cancelled."""
        if self.controller.projects.root is None:
            return True
        if not self._confirm_unsaved_before_close():
            return False
        self.workbench.flush_pending_notes()
        self.code_focus.exit()  # P2-16: restore the normal window before the project goes
        self.controller.close_project()
        self._workspace_type_applied_for = None  # P2-19: re-apply the layout on reopen
        self.workbench.notes_view.set_stage_slide(0)  # P2-17: no stale slide across projects
        self.stage.clear_temp_slide()  # P3-26: a board shown as a slide belongs to that project
        self._deleted_file_backup = None
        self.workbench.reset_for_project_switch()
        self.bottom_panel.console.clear()
        self.bottom_panel.build_log.clear()
        return True

    def _open_project_folder(self, root: Path) -> None:
        try:
            if self.controller.projects.root is not None and Path(root).resolve() == self.controller.projects.root.resolve():
                self.pages.setCurrentIndex(1)
                return
        except OSError:
            pass
        if not self._leave_current_project():
            return
        try:
            res = self.controller.open_project(root)
            self._post_open_ui_sync(res.recovery)
        except AppError as exc:
            self.controller.record_error_code(exc.info.code)
            QMessageBox.warning(self, "This project can't be opened", exc.info.safe_message)

    def _open_sample_project(self) -> None:
        if not self._leave_current_project():
            return
        try:
            res = self.controller.create_or_open_sample_project()
        except AppError as exc:  # its project.pw.json was damaged (an edit, a OneDrive conflict)
            self.controller.record_error_code(exc.info.code)
            QMessageBox.warning(self, "This project can't be opened", exc.info.safe_message)
            return
        self._post_open_ui_sync(res.recovery)
        self.toast.show_toast("Loaded Sample Project: Sorting Algorithms Lesson.")

    def _open_recent_path(self, path_str: str) -> None:
        p = Path(path_str)
        if not p.exists() and p.parent == self._samples_dir():
            self._restore_one_sample(p)
        if not p.is_dir():
            resp = QMessageBox.question(
                self,
                "Project Not Found",
                f"'{path_str}' no longer exists on disk.\nRemove it from Recent Projects?",
            )
            if resp == QMessageBox.StandardButton.Yes:
                self._remove_recent_path(path_str)
            return
        self._open_project_folder(p)

    def _present_from_home(self, path_str: str) -> None:
        """Home's Present: open the lesson, then start the show from the slide it was left on."""
        self._open_recent_path(path_str)
        root = self.controller.projects.root
        if self.pages.currentIndex() == 1 and root is not None and Path(path_str).resolve() == root.resolve():
            self._wait_to_present(root)
            self._present_if_ready()

    def _wait_to_present(self, root: Optional[Path]) -> None:
        self._present_when_ready = root
        self._present_until = time.monotonic() + 60  # PowerPoint can be slow to start

    def _present_if_ready(self) -> None:
        state = self.controller.presentation.view_state()
        if (self.controller.projects.root != self._present_when_ready  # another lesson was opened meanwhile
                or state.session_state is SessionState.ERROR or time.monotonic() > self._present_until):
            self._present_when_ready = None  # a show must never start by itself later on
            return
        if state.session_state is SessionState.READY and state.slide_count > 0:
            self._present_when_ready = None
            # After this event, so the lesson has gone back to its last slide first.
            QTimer.singleShot(0, lambda: self.execute_command("present.start_current"))

    def _refresh_light(self, state: Optional[PresentationViewState] = None) -> None:
        """The soft light follows the slide on screen, or on Home the lesson shown large."""
        if self.pages.currentIndex() == 0:
            self.slide_light.set_slide(*self.home_view.cover_light())
            return
        state = state or self.controller.presentation.view_state()
        shown = next((sl for sl in state.slides if sl.index == state.slide_index), None)
        self.slide_light.set_slide((shown.thumbnail_path if shown else "") or "")

    def _remove_recent_path(self, path_str: str) -> None:
        self.controller.remove_recent_project(path_str)
        self._refresh_home_data()

    def _post_open_ui_sync(self, recovery_candidates: tuple[Any, ...] = ()) -> None:
        self.workbench.load_project_assets(
            self.controller.load_notes(),
            self.controller.load_whiteboard(),
            self.controller.project_images(),
        )
        # v2x-luna: clear stale image controls when the activated project has no images.
        self.workbench.image_view.refresh_navigation_controls()
        # v2x-luna: refresh Explorer after project activation populates runnable files.
        self.workbench.explorer_sidebar.set_files(
            self._project_rel_files(),
            self.controller.tabs.active or "",
            project_key=str(self.controller.projects.root or ""),
            source_file_count=len(self.controller.runnable_project_files()),
        )
        self.pages.setCurrentIndex(1)
        self._refresh_enablement()
        if getattr(self.controller.projects, "open_warnings", ()):
            # The manifest was damaged and its backup was used: say so instead of opening quietly.
            self.toast.show_toast(
                "This project's file list (project.pw.json) was damaged, so ReplSlide opened its "
                "backup copy. Check that your files and slides are all there."
            )
        if recovery_candidates:
            self._prompt_recovery_dialog()

    def _close_current_project(self) -> None:
        if not self._confirm_unsaved_before_close():
            return
        self.workbench.flush_pending_notes()
        self.code_focus.exit()  # P2-16
        self.controller.close_project()
        self._workspace_type_applied_for = None  # P2-19
        self.workbench.notes_view.set_stage_slide(0)  # P2-17: no stale slide across projects
        self.stage.clear_temp_slide()  # P3-26: a board shown as a slide belongs to that project
        self._deleted_file_backup = None
        self.workbench.reset_for_project_switch()
        self.setWindowTitle("ReplSlide")
        self._refresh_home_data()
        self.pages.setCurrentIndex(0)
        self._refresh_enablement()

    def _prompt_new_source_file(self) -> None:
        name, ok = QInputDialog.getText(
            self,
            "New Source File",
            "Enter filename inside src/ (e.g. helper.c, demo.cpp, script.py, Main.java, app.js):",
        )
        if ok and name.strip():
            self.controller.create_source_file(name.strip())

    def _browse_attach_presentation(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Attach PowerPoint Presentation",
            str(self.controller.projects.root or Path.home()),
            "PowerPoint Presentations (*.pptx *.pptm)",
        )
        if chosen:
            self.controller.attach_presentation_file(Path(chosen))
            self.toast.show_toast(f"Attached presentation: {Path(chosen).name}")

    def _browse_attach_reference(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Attach Read-Only Reference Solution",
            str(self.controller.projects.root or Path.home()),
            "Source Files (*.c *.h *.cpp *.cc *.cxx *.hpp *.py)",
        )
        if chosen:
            self.controller.attach_reference_file(Path(chosen), copy=True)
            self.toast.show_toast(f"Attached reference: {Path(chosen).name}")

    def _browse_import_image(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Import Reference Image or Diagram",
            str(Path.home()),
            "Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.svg)",
        )
        if chosen:
            dest = self.controller.import_image(Path(chosen))
            self.workbench.set_images(self.controller.project_images(), select_path=dest)
            self.workbench.set_mode(WorkbenchMode.IMAGE)
            self.toast.show_toast(f"Imported image: {dest.name}")

    def _browse_export_project(self) -> None:
        proj_name = self.controller.projects.manifest.name if self.controller.projects.manifest else "project"
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Export Portable Project Archive (.zip)",
            f"{proj_name}.zip",
            "ZIP Archives (*.zip)",
        )
        if dest:
            count = self.controller.export_project_zip(Path(dest))
            root = self.controller.projects.root
            left_out = " Student work was left out." if root is not None and (root / "submissions").is_dir() else ""
            self.toast.show_toast(f"Exported {count} project files to {Path(dest).name}.{left_out}")

    def _import_project_archive(self) -> None:
        zip_file, _ = QFileDialog.getOpenFileName(
            self,
            "Import Project ZIP Archive",
            str(Path.home()),
            "ZIP Archives (*.zip)",
        )
        if not zip_file:
            return
        dest_dir = QFileDialog.getExistingDirectory(
            self,
            "Choose Destination Folder for Imported Project",
            str(Path.home() / "Documents"),
        )
        if not dest_dir:
            return
        if not self._leave_current_project():
            return
        try:
            res = self.controller.import_project_zip(Path(zip_file), Path(dest_dir))
            self._post_open_ui_sync(res.recovery)
            self.toast.show_toast("Project archive imported.")
        except AppError as exc:
            QMessageBox.warning(self, "Import Failed", exc.info.safe_message)

    def _move_active_file_to_trash(self) -> None:
        active = self.controller.tabs.active
        if not active or self.controller.is_buffer_read_only(active):
            return
        self._trash_with_undo(active)

    # -- v2x-claude A15 (Build File 3.2.7): every delete goes to the Recycle Bin with Undo
    @staticmethod
    def _os_trash(path: Path) -> Optional[str]:
        # PySide6 6.9 returns a plain bool here, though its docstring promises (bool, str)
        result = QFile.moveToTrash(str(path))
        ok, where = result if isinstance(result, tuple) else (bool(result), "")
        return (where or "") if ok else None

    def _trash_with_undo(self, rel: str) -> bool:
        from application.recycle_bin import UNDO_SECONDS, RecycleBin, TrashError

        root = self.controller.projects.root
        if root is None or self.controller.projects.read_only:
            return False
        rb = getattr(self, "_recycle_bin", None)
        if rb is None:
            rb = self._recycle_bin = RecycleBin(self._os_trash)
        was_open = rel in self.controller.tabs.order
        dirty_text: Optional[str] = None  # Undo brings back what the lecturer saw
        if was_open:
            shown = self.controller.buffer_text(rel)
            try:
                on_disk = (root / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                on_disk = None
            if self.controller.tabs.is_dirty(rel) or shown != on_disk:
                dirty_text = shown
        try:
            item = rb.move(root, rel)
        except TrashError as exc:
            self.toast.show_toast(str(exc))
            return False
        if was_open:
            self.controller.close_tab(rel)
        self.controller.invalidate_runnable_files()
        self._refresh_explorer_files()
        project_at_delete = root

        def _undo() -> None:
            if self.controller.projects.root != project_at_delete:
                return  # never restore into another project
            try:
                rb.undo(item)
            except TrashError as exc:
                self.toast.show_toast(str(exc))
                return
            self.controller.invalidate_runnable_files()
            self._refresh_explorer_files()
            if was_open:
                key = self.controller.open_file(rel, activate=True)
                if dirty_text is not None:
                    self.controller.replace_buffer_text(key, dirty_text)
            self.toast.show_toast(f"Restored {item.original.name}.")

        where = "the Recycle Bin" if item.in_os_bin else "the project's trash folder (.pw/trash)"
        self.toast.show_toast(f"Moved '{item.original.name}' to {where}.",
                              duration_ms=UNDO_SECONDS * 1000, undo_callback=_undo)
        return True

    def _refresh_explorer_files(self) -> None:
        try:
            self.workbench.explorer_sidebar.set_files(self._project_rel_files(), self.controller.tabs.active or "")
        except Exception:
            logger.debug("explorer refresh after delete failed", exc_info=True)

    def _open_settings_dialog(self, category: str = "") -> None:
        dlg = getattr(self, "_settings_dlg", None)
        if dlg is None:
            dlg = SettingsDialog(
                self.controller.settings,
                on_changed=lambda _k: self._apply_all_settings_and_theme(),
                parent=self,
            )
            dlg.action_triggered.connect(self._on_settings_action)
            self._settings_dlg = dlg
        else:
            dlg.sync_from_store()
        if category:
            dlg.show_category(category)
        dlg.exec()

    def _on_settings_action(self, key: str) -> None:
        if key == "appearance.projector_preset":
            self._toggle_projector_preset()
        elif key == "ai_studio.picture_keys":
            from ui.dialogs.ai_studio_extras import PictureKeysDialog

            dlg = PictureKeysDialog(self.controller.ai_studio, getattr(self, "_settings_dlg", None) or self)
            dlg.exec()
            dlg.deleteLater()
        elif key == "advanced.copy_diagnostic_report":
            self._open_diagnostic_report_dialog()
        elif key == "advanced.show_first_run_notices_again":
            marker = self.controller.paths.data_dir / ".first_run_done"
            if marker.exists():
                marker.unlink(missing_ok=True)
            self.show_first_run_if_needed()
        elif key == "advanced.reset_all":
            self.controller.settings.reset_all()
            self._apply_all_settings_and_theme()
            self.toast.show_toast("Reset all application settings to defaults.")

    def _open_extensions_dialog(self) -> None:
        def _after_ext_change() -> None:
            if self.controller.tabs.active:
                prof = self.controller.language_for_path(self.controller.tabs.active)
                if prof is not None:
                    self.workbench._loading_buffer = True
                    try:
                        self.workbench.editor.set_profile(prof)
                    finally:
                        self.workbench._loading_buffer = False
                self.controller.analyze_buffer(self.controller.tabs.active)
                self.controller._publish_editor_and_problems()

        dlg = ExtensionsDialog(
            self.controller.extensions,
            on_extensions_changed=_after_ext_change,
            parent=self,
        )
        try:
            dlg.exec()
        finally:
            dlg.deleteLater()

    def _open_benchmark_dialog(self) -> None:
        impls = self.controller.runnable_project_files()
        dlg = BenchmarkDialog(
            impls,
            default_timeout_s=float(self.controller.settings.get("run.timeout_s") or 30.0),
            parent=self,
        )
        try:
            if dlg.exec() == int(QDialog.DialogCode.Accepted) and dlg.benchmark_spec is not None:
                self.bottom_panel.select_tab("benchmark")
                self.controller.run_benchmark_async(
                    dlg.benchmark_spec,
                    dlg.input_bytes,
                    on_done=lambda: self.toast.show_toast("Benchmark completed."),
                )
        finally:
            dlg.deleteLater()

    def _open_complexity_studio(self):
        """P2-10 / spec 2.7: open Complexity Studio as a Lab tool tab (or dialog if no project is open)."""
        from ui.dialogs.complexity_studio import ComplexityStudioWidget

        impls = [imp.path for imp in self.controller.runnable_project_files()]
        if self.controller.projects.root is not None:
            w = getattr(self, "_complexity_widget", None)
            if w is None:
                w = ComplexityStudioWidget(
                    impls,
                    start_study=lambda spec, prog, done: self.controller.run_complexity_study_async(
                        spec, on_progress=prog, on_done=done
                    ),
                    cancel_study=self.controller.cancel_benchmark,
                    color_for=self.file_colors.color,
                    expected_for=self.complexity_hints.estimate_for,
                    show_on_projector=self._show_chart_on_projector,
                    test_run=lambda paths, data, done: self.controller.test_study_input_async(paths, data, done),
                    parent=self.workbench,
                )
                self._complexity_widget = w
            else:
                w.set_implementations(impls)
            self.workbench.open_tool_tab("complexity", w, "Complexity Studio", "trending-up")
            return w
        dlg = ComplexityStudioDialog(
            impls,
            start_study=lambda spec, prog, done: self.controller.run_complexity_study_async(
                spec, on_progress=prog, on_done=done
            ),
            cancel_study=self.controller.cancel_benchmark,
            color_for=self.file_colors.color,
            expected_for=self.complexity_hints.estimate_for,
            show_on_projector=self._show_chart_on_projector,
            test_run=lambda paths, data, done: self.controller.test_study_input_async(paths, data, done),
            parent=self,
        )
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dlg.finished.connect(dlg.deleteLater)
        dlg.show()
        return dlg

    def _leave_ai_studio_page(self) -> None:
        ret = getattr(self, "_ai_studio_return_page", 1)
        if ret == 1 and self.controller.projects.root is None:
            ret = 0
        self._crossfade_main_page(ret)

    def _crossfade_main_page(self, target_index: int) -> None:
        from ui import motion as _motion

        if self.pages.currentIndex() == target_index:
            return
        prev = None
        if self.pages.isVisible() and _motion.duration_for("t-fast") > 0:
            prev = self.pages.grab()
        self.pages.setCurrentIndex(target_index)
        if prev is not None:
            _motion.crossfade_widget(self.pages, prev, token="t-fast")

    def _open_ai_studio_page(self):
        """Open full-window ReplSlide AI Studio workspace (Slice G, spec 2.10)."""
        cur = self.pages.currentIndex()
        if cur in (0, 1):
            self._ai_studio_return_page = cur
        self.ai_studio_page.set_output_dir(self.controller.projects.root)
        if not bool(self.controller.settings.get("ai_studio.onboarded")):
            self.controller.settings.set("ai_studio.onboarded", True)
        self._crossfade_main_page(self.pages.indexOf(self.ai_studio_page))
        self.ai_studio_page.prompt_edit.setFocus()
        return self.ai_studio_page

    def _open_ai_studio(self, *, exec_dialog: bool = False):
        """Open the integrated 7-workspace ReplSlide AI Studio dialog (kept for modal/legacy callers)."""
        from ui.dialogs.ai_studio_dialog import AIStudioDialog

        existing = getattr(self, "_ai_studio_dlg", None)
        if existing is not None and not exec_dialog:
            try:
                if existing.isVisible():
                    if existing.isMinimized():
                        existing.showNormal()
                    existing.raise_()
                    existing.activateWindow()
                    return existing
            except RuntimeError:
                pass  # the C++ dialog is gone
        dlg = AIStudioDialog(
            self.controller.ai_studio,
            initial_settings=self.controller.ai_studio_settings(),
            output_dir=self.controller.projects.root,
            on_attach_pptx=(
                (lambda p: self.controller.attach_presentation_file(p, mode="copy"))
                if self.controller.projects.root is not None
                else None
            ),
            on_export_whiteboard=self.controller.ai_studio_export_whiteboard,
            on_start_poll=self.controller.ai_studio_start_poll,
            on_open_complexity=lambda _spec: self._open_complexity_studio(),
            on_open_packager=lambda _opts: self._open_lesson_packager(exec_dialog=True),
            on_run_command=self.execute_command,
            on_setting_changed=self.controller.settings.set,
            show_onboarding=not bool(self.controller.settings.get("ai_studio.onboarded")),
            on_onboarded=lambda: self.controller.settings.set("ai_studio.onboarded", True),
            parent=self,
        )
        # Settings > AI Studio and this window are one set of settings: follow changes made there
        sub = self.controller.settings.subscribe("ai_studio.", dlg.apply_setting)
        dlg.destroyed.connect(lambda *_a: sub.unsubscribe())
        dlg.finished.connect(lambda *_a: sub.unsubscribe())
        self._ai_studio_dlg = dlg
        if exec_dialog:
            try:
                dlg.exec()
            finally:
                if getattr(self, "_ai_studio_dlg", None) is dlg:
                    self._ai_studio_dlg = None
                self._dispose_modal_dialog(dlg)
        else:
            dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            dlg.finished.connect(dlg.deleteLater)
            dlg.finished.connect(lambda *_a: setattr(self, "_ai_studio_dlg", None) if getattr(self, "_ai_studio_dlg", None) is dlg else None)
            dlg.show()
        return dlg

    def _open_skill_studio(self, *, exec_dialog: bool = False):
        """Skill Studio: the teaching and design skills AI Studio uses."""
        from ui.dialogs.skill_studio import SkillStudioDialog

        dlg = SkillStudioDialog(self.controller.ai_studio.skills, parent=self)
        if exec_dialog:
            try:
                dlg.exec()
            finally:
                dlg.deleteLater()
        else:
            dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            dlg.finished.connect(dlg.deleteLater)
            dlg.show()
        return dlg

    def _open_lesson_packager(self, *, exec_dialog: bool = True) -> Optional[LessonPackagerDialog]:
        """P2-13: student pack / end-of-class bundle with a preview before writing."""
        root = self.controller.projects.root
        if root is None:
            return None

        def _extras() -> tuple[str, dict[str, bytes]]:
            doc = QTextDocument()
            doc.setMarkdown(self.workbench.notes_view.text())
            boards: dict[str, bytes] = {}
            if self.workbench.whiteboard._doc.items:
                with tempfile.TemporaryDirectory(prefix="pw_board_") as tmp:
                    png = Path(tmp) / "whiteboard.png"
                    self.workbench.whiteboard.export_png(png, scale=2.0)
                    boards["whiteboard.png"] = png.read_bytes()
            return doc.toHtml(), boards

        dlg = LessonPackagerDialog(
            root,
            self.controller.lesson_package_options(),
            checkpoints=[(e.id, f"{e.label} — {e.rel_path}") for e in self.controller.list_checkpoints()],
            checkpoint_text=self.controller.checkpoint_text,
            end_of_class_extras=_extras,
            parent=self,
        )
        if exec_dialog:
            try:
                if dlg.exec() == int(QDialog.DialogCode.Accepted) and dlg.written is not None:
                    self.toast.show_toast(f"Lesson pack saved: {dlg.written.name}")
            finally:
                dlg.deleteLater()
        return dlg

    def _open_compare_dialog(self) -> None:
        active = self.controller.tabs.active or "untitled"
        text = self.controller.buffer_text(active) if self.controller.tabs.active else ""
        refs = self.controller.reference_sources()
        dlg = CompareDialog(
            active_name=Path(active).name,
            active_text=text,
            references=refs,
            parent=self,
        )
        dlg.copy_reference_requested.connect(self._copy_reference_to_src)
        try:
            dlg.exec()
        finally:
            dlg.deleteLater()

    def _prompt_recovery_dialog(self) -> None:
        candidates = self.controller.pending_recovery_candidates()
        dlg = RecoveryDialog(candidates, self, diff_for=self.controller.recovery_diff_for)  # v2x-claude A14
        try:
            if dlg.exec() == int(QDialog.DialogCode.Accepted) and dlg.choice in ("restore_all", "discard"):
                restored = self.controller.recover_project(dlg.choice, dlg.picked if candidates else None)
                if dlg.choice == "restore_all":
                    # Reload active editor view if restored
                    self.workbench.apply_editor_state(
                        self.controller.editor_view_state(),
                        self.controller.buffer_text,
                    )
                    if restored:
                        self.toast.show_toast(f"Restored {len(restored)} file{'' if len(restored) == 1 else 's'}.")
                else:
                    self.toast.show_toast("Discarded the saved copies.")
        finally:
            dlg.deleteLater()

    def _update_notification_badge(self, unread: int) -> None:
        if hasattr(self, "btn_notifications"):
            self.btn_notifications.setText(str(unread) if unread > 0 else "")

    def _open_problems_panel(self) -> None:
        self._bottom_panel_auto_opening = True
        try:
            self.bottom_panel.select_tab("problems")
            self.bottom_panel._request_size("compact")
        finally:
            self._bottom_panel_auto_opening = False

    def _palette_command_enablement(self, cmd_id: str) -> tuple[bool, str]:
        act = self._actions.get(cmd_id)
        if act is None:
            return (True, "")
        return (act.isEnabled(), act.toolTip())

    def _project_rel_files(self) -> list[str]:
        root = self.controller.projects.root
        if root is None or not root.is_dir():
            return []
        skip = {".git", ".replslide", "__pycache__", "build", "dist", "tmp", ".venv", "node_modules"}
        out: list[str] = []
        for p in root.rglob("*"):
            if not p.is_file() or p.suffix.lower() == ".bak":
                continue
            rel = p.relative_to(root)
            if any(part in skip or part.startswith(".") for part in rel.parts):
                continue
            out.append(rel.as_posix())
        return out

    def _palette_symbols(self) -> list[tuple[str, str, int, str]]:  # v2x-neon:
        from ui.widgets.command_palette import extract_symbols  # v2x-neon:
        root = self.controller.projects.root  # v2x-neon:
        if root is None or not root.is_dir():  # v2x-neon:
            return []  # v2x-neon:
        exts = {".py", ".pyw", ".c", ".h", ".cpp", ".cc", ".cxx", ".hpp"}  # v2x-neon:
        out: list[tuple[str, str, int, str]] = []  # v2x-neon:
        for rel in self._project_rel_files():  # v2x-neon:
            if Path(rel).suffix.lower() not in exts:  # v2x-neon:
                continue  # v2x-neon:
            p = root / rel  # v2x-neon:
            try:  # v2x-neon:
                if p.stat().st_size > 262_144:  # v2x-neon:
                    continue  # v2x-neon:
                text = p.read_text(encoding="utf-8", errors="replace")  # v2x-neon:
            except OSError:  # v2x-neon:
                continue  # v2x-neon:
            for name, line_no, kind in extract_symbols(rel, text):  # v2x-neon:
                out.append((name, rel, line_no, kind))  # v2x-neon:
            if len(out) >= 500:  # v2x-neon:
                break  # v2x-neon:
        return out  # v2x-neon:

    def _open_in_its_own_place(self, path: str, line: int = 0) -> bool:
        """The notes, a picture and the slides are not code: show them where they live."""
        root = self.controller.projects.root
        if root is None:
            return False
        full, suffix = (root / path).resolve(), Path(path).suffix.lower()
        if suffix == ".md" and full == (root / "notes" / "notes.md").resolve():
            self.workbench.set_mode(WorkbenchMode.NOTES)
            if line > 0:
                self.workbench.notes_view.goto_line(line)
            return True
        if suffix in _PICTURES:
            images = self.controller.project_images()
            if any(Path(p).resolve() == full for p in images):
                self.workbench.set_images(images, select_path=full)
                self.workbench.set_mode(WorkbenchMode.IMAGE)
                return True
        if suffix in (".pptx", ".pptm"):
            if self.stage.isHidden():
                self.execute_command("view.restore_split")
            return True
        return False

    def _open_project_file_at_line(self, path: str, line: int = 0, col: int = 1) -> None:
        if not path:
            return
        if self._open_in_its_own_place(path, line):
            return
        self.workbench.show_code()
        cur_active = (self.controller.tabs.active or "").replace("\\", "/")
        target_norm = path.replace("\\", "/")
        if cur_active != target_norm and not (
            cur_active and target_norm.endswith("/" + cur_active.rsplit("/", 1)[-1])
            and Path(target_norm).name == Path(cur_active).name
        ):
            try:
                self.controller.open_file(path)
            except AppError:
                root = self.controller.projects.root
                if root is not None:
                    cand = (root / path)
                    if not cand.is_file():
                        hits = [p for p in self._project_rel_files() if p.endswith("/" + Path(path).name) or p == Path(path).name]
                        if hits:
                            try:
                                if (self.controller.tabs.active or "").replace("\\", "/") != hits[0].replace("\\", "/"):
                                    self.controller.open_file(hits[0])
                            except AppError:
                                return
                        else:
                            return
        if line > 0:
            self.workbench.editor.goto_line(line)
        # v2x-luna: keep Recent synchronized with every existing file-open path.
        if self.controller.tabs.active:
            self.workbench.explorer_sidebar.record_recent(self.controller.tabs.active)

    def _rename_project_file(self, rel_path: str) -> None:
        root = self.controller.projects.root
        if root is None:
            return
        src = root / rel_path
        if not src.is_file():
            return
        new_name, ok = QInputDialog.getText(self, "Rename File", "New name:", text=src.name)
        if not ok or not new_name.strip() or new_name.strip() == src.name:
            return
        try:
            dest = src.with_name(new_name.strip())
            src.rename(dest)
            self.workbench.explorer_sidebar.set_files(self._project_rel_files(), self.controller.tabs.active or "")
            self.toast.show_toast(f"Renamed to {dest.name}.")
        except OSError as exc:
            self.toast.show_toast(f"Could not rename file: {exc}")

    def _delete_project_file(self, rel_path: str) -> None:
        self._trash_with_undo(rel_path)  # v2x-claude A15: was a permanent unlink with no Undo

    def _navigate_problem(self, delta: int) -> None:
        items = [
            it for it in getattr(self, "_problems_items", ())
            if not it.dismissed and not it.intentional and it.file
        ]
        if not items:
            self.toast.show_toast("No problems to navigate to.")
            return
        idx = (getattr(self, "_problem_nav_idx", -1) + delta) % len(items)
        self._problem_nav_idx = idx
        it = items[idx]
        self._open_project_file_at_line(it.file, max(1, it.line), max(1, it.col))
        self.toast.show_toast(f"Problem {idx + 1}/{len(items)}: {it.message}")

    def _open_find_in_project(self) -> None:
        if self._find_in_project_dlg is None:
            self._find_in_project_dlg = FindInProjectDialog(
                lambda q, cs, ww: self.controller.search_project(q, case_sensitive=cs, whole_word=ww),
                self,
            )
            self._find_in_project_dlg.location_selected.connect(self._jump_to_location)
        self._find_in_project_dlg.show()
        self._find_in_project_dlg.raise_()
        self._find_in_project_dlg.activateWindow()
        self._find_in_project_dlg.query_edit.setFocus()

    def _open_select_toolchain_dialog(self) -> None:
        py_opts, cc_opts = self.controller.toolchain_choices()
        dlg = SelectToolchainDialog(
            python_options=py_opts,
            compiler_options=cc_opts,
            current_python=str(self.controller.settings.get("run.python_interpreter") or "auto"),
            current_compiler=str(self.controller.settings.get("run.c_compiler") or "auto"),
            parent=self,
        )
        try:
            if dlg.exec() == int(QDialog.DialogCode.Accepted):
                self.controller.settings.set("run.python_interpreter", dlg.selected_python)
                self.controller.settings.set("run.c_compiler", dlg.selected_compiler)
                self.controller.probe_environment(run_com_probe=False)
        finally:
            dlg.deleteLater()

    def _open_environment_dialog(self) -> None:
        dlg = EnvironmentDetailsDialog(self.controller.environment_view(), self)
        dlg.set_math_lines(self._math_report_lines(self.controller.math_tools_view()))
        dlg.reprobe_requested.connect(lambda: dlg.set_environment(self._reprobe_machine()))
        self._env_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._env_dialog = None
            dlg.deleteLater()

    def _open_diagnostic_report_dialog(self) -> None:
        md = self.controller.build_diagnostic_report_markdown()
        dlg = DiagnosticReportDialog(md, self)
        try:
            dlg.exec()
        finally:
            dlg.deleteLater()

    def _open_help_dialog(self) -> None:
        overrides = dict(self.controller.settings.get("keyboard.overrides") or {})
        dlg = HelpShortcutsDialog(overrides, self)
        change: list[bool] = []
        dlg.change_requested.connect(lambda: change.append(True))
        try:
            dlg.exec()
        finally:
            dlg.deleteLater()
        if change:
            self._open_shortcut_editor()

    def _reload_shortcuts_from_settings(self) -> None:  # v2x-neon:
        self._build_menus()  # v2x-neon:
        self._refresh_enablement()  # v2x-neon:

    def _open_shortcut_editor(self) -> None:  # v2x-neon:
        from ui.dialogs.shortcut_editor_dialog import ShortcutEditorDialog  # v2x-neon:
        dlg = ShortcutEditorDialog(self.controller.settings, on_saved=self._reload_shortcuts_from_settings, parent=self)  # v2x-neon:
        try:  # v2x-neon:
            dlg.exec()  # v2x-neon:
        finally:  # v2x-neon:
            dlg.deleteLater()  # v2x-neon:

    def _open_about_dialog(self) -> None:
        dlg = AboutLicensesDialog(APP_VERSION, self._third_party_notices, self)
        dlg.updates_requested.connect(lambda: self.execute_command("help.check_updates"))
        try:
            dlg.exec()
        finally:
            dlg.deleteLater()

    def show_first_run_if_needed(self) -> None:
        if self._demo_state is None and not self.controller.safe_mode:
            # Spec 2.1.1: a fresh install is never empty. Runs once (samples.seeded flag).
            QTimer.singleShot(0, self.seed_sample_projects)
        marker = self.controller.paths.data_dir / ".first_run_done"
        if marker.exists() or self._demo_state is not None:
            return
        try:
            marker.write_text("1", encoding="utf-8")
        except OSError:
            pass
        self._show_welcome()

    def _show_welcome(self) -> None:
        from application.samples_and_templates import SAMPLE_PROJECTS

        dlg = FirstRunNoticeDialog(self.controller.environment_view(), self)
        try:
            dlg.exec()
            sample = dlg.wants_sample
        finally:
            dlg.deleteLater()
        if sample:
            self._open_recent_path(str(self._samples_dir() / SAMPLE_PROJECTS[0].folder_name))

    # -- Tab, Checkpoint, Problem, & Stage Callbacks ----------------------

    def _on_tab_selected(self, path: str) -> None:
        self.controller.open_file(path, activate=True)

    def _on_tab_close_requested(self, path: str) -> None:
        if self.controller.tabs.is_dirty(path):
            resp = QMessageBox.question(
                self,
                "Unsaved Changes",
                f"Save changes to '{Path(path).name}' before closing?",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
            )
            if resp == QMessageBox.StandardButton.Cancel:
                return
            if resp == QMessageBox.StandardButton.Save:
                self.controller.save_file(path)
        self.controller.close_tab(path)

    def _open_reference_by_name(self, name: str) -> None:
        for ref in self.controller.references.all():
            p = Path(ref.path)
            if p.name == name:
                self.controller.open_file(str(p), read_only=True, activate=True)
                return

    def _copy_reference_to_src(self, ref_key: str) -> None:
        try:
            created = self.controller.copy_reference_to_project(ref_key)
            self.toast.show_toast(f"Copied into editable file: {created}")
        except AppError as exc:
            QMessageBox.warning(self, "Copy Reference", exc.info.safe_message)

    def _create_checkpoint(self, label: str) -> None:
        try:
            cp = self.controller.create_checkpoint(label)
            self.toast.show_toast(f"Saved checkpoint '{cp.label}'.")
        except AppError as exc:
            QMessageBox.warning(self, "Checkpoint", exc.info.safe_message)

    def _restore_checkpoint(self, checkpoint_id: str) -> None:
        try:
            entry, restored = self.controller.restore_checkpoint(checkpoint_id)
            self.workbench._loading_buffer = True
            try:
                self.workbench._loaded_text = restored
                self.workbench.editor.setPlainText(restored)
            finally:
                self.workbench._loading_buffer = False
            self.toast.show_toast(
                f"Restored checkpoint '{entry.label}' (prior code backed up to recovery journal)."
            )
        except AppError as exc:
            QMessageBox.warning(self, "Restore Checkpoint", exc.info.safe_message)

    def _jump_to_location(self, file_path: str, line: int) -> None:
        root = self.controller.projects.root
        if root is None:
            return
        try:
            # Compilers report absolute, src/-relative or bare header names: map them
            # back into the project before trying attached references.
            candidate = Path(file_path)
            if candidate.is_absolute():
                try:
                    file_path = candidate.resolve().relative_to(root.resolve()).as_posix()
                except ValueError:
                    pass
            if not (root / file_path).exists() and (root / "src" / file_path).exists():
                file_path = f"src/{Path(file_path).as_posix()}"
            if not (root / file_path).exists():
                for ref in self.controller.references.all():
                    if Path(ref.path).name == Path(file_path).name:
                        file_path = str(ref.path)
                        break
            self.controller.open_file(file_path, activate=True)
            self.workbench.set_mode(WorkbenchMode.CODE)
            self.workbench.editor.goto_line(max(1, int(line)))
            self.workbench.editor.setFocus()
        except AppError:
            return

    def _dismiss_problem(self, item_id: str) -> None:
        self.controller.dismiss_problem(item_id)

    def _mark_problem_intentional(self, item_id: str) -> None:
        self.controller.mark_problem_intentional(item_id)

    def _restore_problem(self, item_id: str) -> None:
        self.controller.restore_problem(item_id)

    def _on_notes_slide_link(self, slide: int) -> None:
        """Notes front matter changed to "slide: N": follow it if that slide exists."""
        st = self.controller.presentation.view_state()
        if 1 <= int(slide) <= st.slide_count and int(slide) != st.slide_index:
            self.controller.presentation.goto_slide(int(slide))

    def _prompt_goto_slide(self) -> None:
        st = self.controller.presentation.view_state()
        if st.slide_count <= 0:
            return
        if st.slides:  # P3-30: list with titles and hidden-slide badges
            from ui.slide_badges import GoToSlideDialog

            smw = self.stage_mode_window
            over = smw.isVisible() and smw.screen() is self.screen()  # one screen: the slide covers this window
            dlg = GoToSlideDialog(st.slides, st.slide_index, smw if over else self)
            dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, over)
            try:
                if dlg.exec() == int(QDialog.DialogCode.Accepted) and dlg.selected_slide():
                    self.controller.presentation.goto_slide(dlg.selected_slide())
            finally:
                dlg.deleteLater()
            return
        n, ok = QInputDialog.getInt(
            self,
            "Go to slide",
            f"Slide number (1–{st.slide_count}):",
            max(1, st.slide_index),
            1,
            st.slide_count,
        )
        if ok:
            self.controller.presentation.goto_slide(n)

    def _retry_powerpoint(self) -> None:
        self.controller._load_attached_presentation()

    def _on_stage_alignment(self, rect_obj: object, dpr: float) -> None:
        if isinstance(rect_obj, EmbedTarget):
            self.controller.request_stage_embed(rect_obj.hwnd, rect_obj.width, rect_obj.height)
        elif isinstance(rect_obj, tuple) and len(rect_obj) == 4:
            self.controller.request_stage_alignment(rect_obj, float(dpr))

    # Preferred smallest window; a smaller screen (1366x768 at 150% is 911x512 logical) lowers it.
    PREFERRED_MINIMUM_SIZE = (1024, 640)

    def _fit_minimum_size_to_screen(self) -> None:
        """Never demand a window larger than the free area of the screen it is on."""
        pref_w, pref_h = self.PREFERRED_MINIMUM_SIZE
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            self.setMinimumSize(pref_w, pref_h)
            return
        avail = screen.availableGeometry()
        self.setMinimumSize(min(pref_w, max(640, avail.width())), min(pref_h, max(400, avail.height())))

    def _on_screens_changed(self) -> None:
        self._fit_minimum_size_to_screen()
        self._refresh_shell_chips()  # v2x-neon:
        descs = [
            (d.name, d.logical_geometry, d.available_geometry, d.dpr, d.is_primary)
            for d in self.display_manager.descriptors()
        ]
        if descs:
            g = self.geometry()
            cx, cy, cw, ch = self.controller.clamp_window_geometry(
                (g.x(), g.y(), g.width(), g.height()),
                descs,
            )
            if (cx, cy, cw, ch) != (g.x(), g.y(), g.width(), g.height()):
                self.setGeometry(cx, cy, cw, ch)
        if self.stage_mode_window.isVisible():
            pref_mon = str(self.controller.settings.get("presentation.stage_display") or "primary")
            ext_stage = bool(self.controller.settings.get("display.stage_on_external"))
            self.stage_mode_window.setGeometry(
                self.display_manager.select_stage_geometry(
                    preferred_name=pref_mon,
                    stage_on_external=ext_stage,
                )
            )

    def _dispatch_undo_redo(self, *, undo: bool) -> None:
        fw = QApplication.focusWidget()
        if isinstance(fw, (QPlainTextEdit, QTextEdit)):
            if undo:
                fw.undo()
            else:
                fw.redo()
            return
        if self.workbench.mode is WorkbenchMode.BOARD:
            if undo:
                self.workbench.whiteboard.undo()
            else:
                self.workbench.whiteboard.redo()
            return
        if undo:
            self.workbench.editor.undo()
        else:
            self.workbench.editor.redo()

    def _on_tab_moves_focus_changed(self, on: bool) -> None:
        self.controller._tab_moves_focus = on
        self.toast.show_toast(
            "Tab now moves between controls. Ctrl+M gives Tab back to the code."
            if on
            else "Tab writes in the code again."
        )
        self._refresh_enablement()

    def _on_runtime_tick(self) -> None:
        rv = self.controller.execution.view_state()
        if rv.state in (RunState.COMPILING, RunState.RUNNING, RunState.STOPPING):
            self.controller.execution.tick()
        pv = self.controller.presentation.view_state()
        if pv.timer.running:
            shown = format_clock(timer_display_seconds(pv.timer))
            self.lbl_status_timer.setText(shown)
            self.stage.lbl_timer.setText(shown)
            if self.stage_mode_window.isVisible():
                self.stage_mode_window.lbl_timer.setText(shown)

    # -- Demo Scenario Rendering (`--demo=<scenario>`) --------------------

    def apply_demo_state(self, scenario_name: str, demo: Any) -> None:
        """Render a deterministic DemoState for visual verification, clearly labelled as Sample."""
        self.lbl_top_banner.setText(
            f"Sample Demo Scenario ({scenario_name}) — displaying deterministic sample data for UI verification."
        )
        self.top_mode_banner.show()
        self._on_environment_state(demo.environment)
        self._on_project_state(demo.project)
        sample_buf = (
            "#include <stdio.h>\n\n"
            "void sort_demo(int *arr, int n) {\n"
            "    // Sample demo buffer\n"
            "    for (int i = 0; i < n - 1; ++i) {\n"
            "        for (int j = 0; j < n - 1; ++j) {\n"
            "            // Press Tab for reference-backed suggestion\n"
            "        }\n"
            "    }\n"
            "}\n"
        )
        self.workbench.apply_editor_state(demo.editor, lambda _p: sample_buf)
        self._on_presentation_state(demo.presentation)
        self._on_run_state(demo.run)
        self._on_problems_state(demo.problems)
        self._on_benchmark_state(demo.benchmark)
        self.pages.setCurrentIndex(1)

    # -- Drag & Drop + Lifecycle ------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        md = event.mimeData()
        if md is not None and md.hasUrls():
            for url in md.urls():
                if url.isLocalFile():
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        md = event.mimeData()
        if md is None or not md.hasUrls():
            return
        for url in md.urls():
            if not url.isLocalFile():
                continue
            p = Path(url.toLocalFile())
            if p.is_dir() and (p / "project.pw.json").is_file():
                self._open_project_folder(p)
                event.acceptProposedAction()
                return
            if self.controller.projects.root is None:
                continue
            suf = p.suffix.lower()
            try:
                if suf in (".pptx", ".pptm"):
                    self.controller.attach_presentation_file(p)
                    self.toast.show_toast(f"Attached dropped presentation: {p.name}")
                elif suf in (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".svg"):
                    dest = self.controller.import_image(p)
                    self.workbench.set_images(self.controller.project_images(), select_path=dest)
                    self.workbench.set_mode(WorkbenchMode.IMAGE)
                elif suf in (".c", ".cpp", ".cc", ".cxx", ".h", ".hpp", ".py", ".java", ".js", ".mjs", ".cjs"):
                    self.controller.open_file(str(p), activate=True)
                event.acceptProposedAction()
            except AppError as exc:
                QMessageBox.warning(self, "Drop File", exc.info.safe_message)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        apply_windows_titlebar_theme(self, self.theme_manager.mode == "dark")
        handle = self.windowHandle()
        if handle is not None and not getattr(self, "_screen_hook_installed", False):
            self._screen_hook_installed = True
            handle.screenChanged.connect(lambda _s: self._fit_minimum_size_to_screen())
        self._fit_minimum_size_to_screen()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.toast.reposition()
        self._update_command_bar_density()

    def _update_command_bar_density(self) -> None:
        """Spec 2.4 "Adjust automatically": the ribbon pins at >= 860 px of content height."""
        if hasattr(self, "ribbon_chrome"):
            self.ribbon_chrome.set_content_height(self.height())

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self.stage._emit_alignment()

    def _confirm_unsaved_before_close(self) -> bool:
        dirty = [p for p in self.controller.tabs.order if self.controller.tabs.is_dirty(p)]
        if not dirty:
            return True
        resp = QMessageBox.question(
            self,
            "Unsaved Changes",
            f"You have {len(dirty)} unsaved file(s). Save all changes before closing?",
            QMessageBox.StandardButton.SaveAll
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
        )
        if resp == QMessageBox.StandardButton.Cancel:
            return False
        if resp == QMessageBox.StandardButton.SaveAll and not self.controller.save_all():
            # Closing now would throw the edits away; stay open so they can be saved elsewhere.
            self._report_save_failure()
            return False
        return True

    def _report_save_failure(self) -> None:
        QMessageBox.warning(
            self,
            "Couldn't Save",
            self.controller.last_save_error()
            or "A file couldn't be saved. Your changes are still in the editor.",
        )

    def _placement_file(self) -> Path:
        return self.controller.config_dir / "window_placement.json"

    def restore_window_placement(self) -> None:
        """Put the window back where it was last closed (Display > Restore window placement)."""
        if not bool(self.controller.settings.get("display.restore_window_placement")):
            return
        try:
            data = json.loads(self._placement_file().read_text(encoding="utf-8"))
            raw = bytes(QByteArray.fromBase64(str(data.get("geometry", "")).encode("ascii")).data())
            geom = QByteArray(window_geometry_without_full_screen(raw))
            if not geom.isEmpty():
                self.restoreGeometry(geom)
                self._on_screens_changed()  # clamp if that monitor is gone
        except FileNotFoundError:
            return
        except Exception as exc:
            logger.debug("Window placement not restored: %s", exc)

    def _save_window_placement(self) -> None:
        if not bool(self.controller.settings.get("display.restore_window_placement")):
            return
        try:
            geom = QByteArray(window_geometry_without_full_screen(bytes(self.saveGeometry().data())))
            payload = {"geometry": bytes(geom.toBase64()).decode("ascii")}
            atomic_write_text(self._placement_file(), json.dumps(payload) + chr(10))
        except Exception as exc:
            logger.debug("Window placement not saved: %s", exc)

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._confirm_unsaved_before_close():
            event.ignore()
            return
        self.workbench.flush_pending_notes()
        self.file_list.save()
        if hasattr(self, "ai_studio_page"):
            self.ai_studio_page.wait_for_workers()
        self._save_window_placement()
        self._runtime_timer.stop()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
            try:
                app.focusChanged.disconnect(self._on_app_focus_changed)
            except (RuntimeError, TypeError):
                pass
        self._unpin_show()
        # Hand an embedded slide show back to the desktop first: destroying our native
        # windows would otherwise destroy PowerPoint's window along with them.
        self.controller.presentation.release_external_window()
        self.external_stage_overlay.close()
        self.stage_mode_window.close()
        self.controller.shutdown()
        super().closeEvent(event)
