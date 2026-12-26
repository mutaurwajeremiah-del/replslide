"""AI Studio: describe a lesson, choose for whom, and get slides, code, notes and a poll (v2.9.1 layout).

The page holds the lessons at the left, the conversation in the middle and the results at the right. Its
pieces are in ``ui/ai_studio_parts.py``. Nothing is sent to an online AI without the check in ``SendCheck``.
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from application.ai_studio.attachments import FILE_DIALOG_FILTER, read_attachment
from application.ai_studio.builders import build_complexity_study_spec, build_lesson_package_options
from application.ai_studio.capabilities import capability
from application.ai_studio.consent import ConsentToken
from application.ai_studio.service import API_KEY_NAMES, AIStudioService
from contracts.errors import AppError
from domain.ai_studio.models import (
    IntentKind,
    LearnerBand,
    StudioRequest,
    StudioSettings,
    TeachingMode,
    looks_like_api_key,
)
from ui import ai_studio_parts as parts
from ui import chrome
from ui.ai_studio_changes import AssistantDialog, ChangeBar, ChangeCard, ChangeView, LocalModelPicker, PasteProblem
from ui.dialogs.ai_studio_dialog import (
    DEPTH_CHOICES,
    INTERACTIVITY_CHOICES,
    PROVIDER_LABELS,
    STYLE_CHOICES,
    TONE_CHOICES,
    _BuildWorker,
    _CallWorker,
    format_validation_badges,
)
from ui.labels import ai_studio as ai_labels
from ui.motion import ShimmerLabel
from ui.widgets.choice_box import Choice, ChoiceBox
from ui.widgets.controls import SearchField
from ui.widgets.glow import SlideLight, install_panel
from ui.widgets.length_picker import LengthBox
from ui.widgets.shared_chrome import AnimatedFold

COLUMN = 760
#: Below this width the lessons make room for the results.
ROOM_FOR_ALL = 1140

SUGGESTION_PROMPTS = (
    ("book-open", "A 50-minute lecture on eigenvalues", "Prepare a 50-minute introductory lecture on eigenvalues with worked examples"),
    ("bar-chart", "A sorting lab: bubble against quick", "Design a C/Python sorting algorithms lab comparing O(n²) and O(n log n) with Complexity Studio"),
    ("code", "Binary search, taught with questions", "Build a Socratic tutorial on binary search invariants and edge cases"),
    ("layers", "Recursion trees, slides and diagrams", "Create slides and whiteboard diagrams explaining recursion trees and stack frames"),
)

AUDIENCES = (
    Choice("First-year students", "First-year university students"),
    Choice("Second and third years", "Second and third-year university students"),
    Choice("Postgraduates", "Postgraduate students"),
    Choice("School pupils", "School pupils"),
)
LEVELS = (
    Choice("Novice", LearnerBand.NOVICE.value, "New to the topic"),
    Choice("Intermediate", LearnerBand.INTERMEDIATE.value, "Knows the basics"),
    Choice("Advanced", LearnerBand.ADVANCED.value, "Ready for proofs and edge cases"),
)
SERVICES = (
    Choice("Offline draft", "local_offline", "No AI. Nothing leaves this computer"),
    Choice("Gemini", "gemini", "Google, needs a key"),
    Choice("Claude", "anthropic", "Anthropic, needs a key"),
    Choice("OpenAI-compatible", "openai_compatible", "Your own address and key"),
    Choice("Ollama", "ollama_local", "AI that runs on this computer"),
)
SERVICE_NAMES = {s.value: s.label for s in SERVICES}


@dataclass
class _ChatMessage:
    role: str  # "user" | "assistant" | "tools" | "progress" | "change"
    body: str = ""
    tools: list[tuple[str, str, str, str]] = field(default_factory=list)
    run: Optional[parts.BuildRun] = None
    change: Optional[ChangeView] = None


@dataclass
class _ChatSession:
    chat_id: str
    title: str = ai_labels.NEW_LESSON_LABEL
    pinned: bool = False
    messages: list[_ChatMessage] = field(default_factory=list)
    fresh: bool = False  # the teacher asked for a new lesson here, not a change to the one built

    def line(self) -> str:
        run = next((m.run for m in reversed(self.messages) if m.run is not None), None)
        if run is not None:
            return run.line(date.today())
        if any(m.change is not None and m.change.changes for m in self.messages):
            return ai_labels.LINE_CHANGED
        return "Question" if any(m.role == "tools" for m in self.messages) else "Not built yet"


class _BridgeCard(parts.WebSteps):
    """The steps for using a web AI account; one for the page, so pasted text is never lost.

    With a lesson already built, the same steps change it instead of making a new one."""

    changing = False  # a class value: the base class draws itself while it is still being made

    def __init__(self, request_text: Callable[[], str], on_status: Callable[[str], None],
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(request_text, on_status, parent)
        self._build_words = self.btn_build.text()
        self.problem = PasteProblem(on_status, self)
        self.below_reply.addWidget(self.problem)
        self.lbl_found, self.btn_fix = self.problem.label, self.problem.button
        self.ed_reply.textChanged.connect(lambda: self.problem.say("", ""))  # it was about the answer before

    def set_changing(self, on: bool) -> None:
        self.changing = on
        self.btn_build.setText(ai_labels.PASTE_CHANGE_LABEL if on else self._build_words)
        self._sync()

    def _sync(self) -> None:
        super()._sync()
        if self.changing:
            said = self._now is not None
            self.step_describe.set_done(said, ai_labels.WEB_STEP_CHANGED if said else ai_labels.WEB_STEP_CHANGE)


def _feature(cap_id: str, why: str) -> tuple[str, str, str]:
    """(name, why, command) of a suggested feature; no command when the app does not have it."""
    try:
        cap = capability(cap_id)
    except KeyError:
        return cap_id, why, ""
    return cap.name, why, cap.command_id


def _stays_here(manifest) -> bool:
    """Does the text stay on this computer? An Ollama "cloud" model is only reached through it."""
    host = urlsplit(f"//{manifest.destination_host}").hostname or ""
    return host in ("localhost", "127.0.0.1", "::1") and not any("leaves this computer" in c for c in manifest.data_categories)


class _ComposerInput(QPlainTextEdit):
    """Enter sends; Shift+Enter starts a new line. As tall as its text, up to a limit."""

    submit_requested = Signal()
    _MOST = 140

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setTabChangesFocus(True)
        self.document().documentLayout().documentSizeChanged.connect(lambda _s: self._fit())
        self._fit()

    def _fit(self) -> None:
        lines = max(1.0, self.document().size().height())
        tall = int(lines * self.fontMetrics().lineSpacing() + 2 * self.document().documentMargin()) + 4
        self.setFixedHeight(min(self._MOST, max(30, tall)))
        bars = Qt.ScrollBarPolicy
        self.setVerticalScrollBarPolicy(bars.ScrollBarAsNeeded if tall > self._MOST else bars.ScrollBarAlwaysOff)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt naming
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            event.accept()
            self.submit_requested.emit()
            return
        super().keyPressEvent(event)


def _middle(widget: QWidget, layout: QHBoxLayout) -> None:
    """Keep ``widget`` in the middle, as wide as there is room for up to its maximum."""
    layout.addStretch(1)
    layout.addWidget(widget, 1000)
    layout.addStretch(1)


class AIStudioPage(QWidget):
    """The AI Studio page of the main window."""

    back_requested = Signal()
    _job_stage = Signal(str, str, str)  # a step of a build that runs in the background
    _job_done = Signal(object, object, str)  # what to do next, the result, the error
    _change_step = Signal(str)  # a step of a running change, sent from its worker thread

    def __init__(
        self,
        service: AIStudioService,
        *,
        initial_settings: Optional[StudioSettings] = None,
        output_dir: Optional[Path] = None,
        on_attach_pptx: Optional[Callable[[Path], object]] = None,
        on_export_whiteboard: Optional[Callable[[Any, bool], Path]] = None,
        on_start_poll: Optional[Callable[[Any], object]] = None,
        on_open_complexity: Optional[Callable[[Any], object]] = None,
        on_open_packager: Optional[Callable[[Any], object]] = None,
        on_store_secret: Optional[Callable[[str, str], object]] = None,
        on_run_command: Optional[Callable[[str], object]] = None,
        on_setting_changed: Optional[Callable[[str, Any], object]] = None,
        privacy_banner_dismissed: bool = False,
        on_dismiss_privacy_banner: Optional[Callable[[], None]] = None,
        on_open_skills: Optional[Callable[[], object]] = None,
        on_open_setup_guide: Optional[Callable[[], object]] = None,
        light: Optional[SlideLight] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("aiStudioPage")
        self.setAccessibleName("AI Studio")
        self._service = service
        self._output_dir = output_dir
        self._on_attach_pptx = on_attach_pptx
        self._on_export_whiteboard = on_export_whiteboard
        self._on_start_poll = on_start_poll
        self._on_open_complexity = on_open_complexity
        self._on_open_packager = on_open_packager
        self._on_store_secret = on_store_secret
        self._on_run_command = on_run_command
        self._on_setting_changed = on_setting_changed
        self._on_dismiss_privacy_banner = on_dismiss_privacy_banner
        self._on_open_skills = on_open_skills
        self._on_open_setup_guide = on_open_setup_guide
        self._settings = initial_settings or StudioSettings()
        self._applying_setting = False
        self._attached: list[str] = []
        self._removed_files: set[str] = set()  # taken off: a lesson's own files too
        self._running: Optional[ChangeView] = None  # the change being made now
        self._stop_change = threading.Event()
        self._replacing = False  # the build in hand replaces a lesson, so offer Undo after it
        self._last_build_request: Optional[StudioRequest] = None  # what to hand the fallback service
        self._mode = "build"  # "ask" | "build" | "bridge"
        self._busy = False
        self._worker_thread: Optional[QThread] = None
        self._worker: Optional[_BuildWorker] = None
        self._threads: list[tuple[QThread, Any]] = []
        self._chats: list[_ChatSession] = [_ChatSession(uuid.uuid4().hex[:8])]
        self._active_chat_idx = 0
        self._run: Optional[parts.BuildRun] = None  # the newest build: the one whose files are there
        self._run_from = 0.0
        self._run_token: Optional[ConsentToken] = None
        self._run_request: Optional[StudioRequest] = None
        self._made_room = False  # the lessons were hidden to make room for the results
        self.build_progress_card: Optional[parts.BuildCard] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._build_header(root)
        esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        esc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        esc.activated.connect(self._on_escape)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(8)
        around = QHBoxLayout()
        around.setContentsMargins(8, 0, 8, 8)
        around.addWidget(self.splitter)
        root.addLayout(around, 1)
        self._build_sidebar()
        self._build_centre(privacy_banner_dismissed)
        self._build_results()
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([236, 900, 392])
        if light is not None:
            for panel in (self.sidebar, self.centre, self.preview_pane):
                chrome.set_object_name(panel, "litPane")  # the light paints it, not the stylesheet
                install_panel(panel, light, radius=20)
        self._build_service_panel()
        self._link_settings()
        self._job_stage.connect(self._on_stage_changed)
        self._job_done.connect(self._on_job_done)
        self._change_step.connect(self._on_change_step)
        self.set_mode("build")
        self._refresh_chats_list()
        self._render_thread()
        self._refresh_provider_badges()
        self._refresh_artifacts_summary()
        self._refresh_local_models()

    # -- the top ---------------------------------------------------------------------------

    def _build_header(self, root: QVBoxLayout) -> None:
        top = QWidget(self)
        top.setFixedHeight(50)
        row = QHBoxLayout(top)
        row.setContentsMargins(14, 0, 14, 0)
        row.setSpacing(8)
        self.btn_back = parts.button("Back", top, icon="chevron-left", kind="ghostButton")
        self.btn_back.setAccessibleName("Back to workspace")
        self.btn_back.clicked.connect(self.back_requested.emit)
        row.addWidget(self.btn_back)
        self.btn_toggle_sidebar = chrome.tool_button(top, icon="panel-left", tip=ai_labels.TOGGLE_SIDEBAR_TIP)
        self.btn_toggle_sidebar.setAccessibleName("Toggle AI Studio sidebar")
        self.btn_toggle_sidebar.clicked.connect(self._toggle_sidebar)
        row.addWidget(self.btn_toggle_sidebar)
        self.lbl_lesson_title = parts.label(ai_labels.NEW_LESSON_LABEL, top, "cardTitle")
        self.lbl_lesson_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.lbl_lesson_title, 1)
        self.lbl_status = ShimmerLabel("", top)
        self.lbl_status.setObjectName("rowLine")
        row.addWidget(self.lbl_status)
        self._quiet = QTimer(self)
        self._quiet.setSingleShot(True)
        self._quiet.setInterval(12000)
        self._quiet.timeout.connect(lambda: None if self._busy else self.lbl_status.setText(""))
        self.lbl_where = parts.button("", top, icon="lock", kind="wherePill")
        self.lbl_where.clicked.connect(self._show_provider_popover)
        row.addWidget(self.lbl_where)
        self.btn_setup_guide = parts.button("Setup guide", top, kind="ghostButton")
        self.btn_setup_guide.clicked.connect(self._open_setup_guide)
        row.addWidget(self.btn_setup_guide)
        self.btn_toggle_preview = parts.button(ai_labels.RESULTS_TITLE, top, icon="layers", kind="ghostButton")
        self.btn_toggle_preview.setCheckable(True)
        self.btn_toggle_preview.toggled.connect(self.set_preview_open)
        row.addWidget(self.btn_toggle_preview)
        root.addWidget(top)

    def _say(self, text: str) -> None:
        self.lbl_status.setText(text)
        self._quiet.start()

    # -- the lessons -------------------------------------------------------------------------

    def _build_sidebar(self) -> None:
        side = QWidget(self)
        side.setObjectName("studioPane")
        side.setMinimumWidth(210)
        side.setMaximumWidth(300)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)
        self.btn_new_chat = parts.button(ai_labels.NEW_LESSON_LABEL, side, icon="plus")
        self.btn_new_chat.clicked.connect(self.new_lesson)
        lay.addWidget(self.btn_new_chat)
        self.ed_search_chats = SearchField(side)
        self.ed_search_chats.setPlaceholderText(ai_labels.SEARCH_LESSONS_PLACEHOLDER)
        self.ed_search_chats.setAccessibleName("Search AI Studio lessons")
        self.ed_search_chats.textChanged.connect(lambda _t: self._refresh_chats_list())
        lay.addWidget(self.ed_search_chats)
        self.lbl_lessons_heading = parts.label(ai_labels.LESSONS_HEADING, side)
        self.lbl_lessons_heading.setIndent(10)
        lay.addWidget(self.lbl_lessons_heading)
        self.list_chats = QListWidget(side)
        self.list_chats.setObjectName("studioList")
        self.list_chats.setAccessibleName("Lessons")
        self.list_chats.setItemDelegate(parts.RoundRows(self.list_chats, height=48, radius=14, under=True))
        self.list_chats.setMouseTracking(True)
        self.list_chats.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_chats.currentRowChanged.connect(self._on_chat_selected)
        self.list_chats.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_chats.customContextMenuRequested.connect(self._lesson_menu)
        lay.addWidget(self.list_chats, 1)
        self.btn_nav_skills = parts.SideRow("puzzle", "Skills", side)
        self.btn_nav_skills.setToolTip("What AI Studio knows how to do")
        self.btn_nav_skills.clicked.connect(self._open_skills)
        lay.addWidget(self.btn_nav_skills)
        self.btn_provider_status = parts.SideRow("server", "AI service", side)
        self.btn_provider_status.clicked.connect(self._show_provider_popover)
        lay.addWidget(self.btn_provider_status)
        self.sidebar = side
        self.splitter.addWidget(side)

    def _toggle_sidebar(self) -> None:
        self._made_room = False
        self.sidebar.setVisible(self.sidebar.isHidden())

    def _lesson_menu(self, pos) -> None:
        item = self.list_chats.itemAt(pos) or self.list_chats.currentItem()
        if item is None:
            return
        self.list_chats.setCurrentItem(item)
        menu = QMenu(self)
        menu.addAction("Unpin lesson" if self._current_chat().pinned else "Pin lesson", self._toggle_pin_current_chat)
        menu.exec(self.list_chats.viewport().mapToGlobal(self.list_chats.visualItemRect(item).center()))

    # -- the conversation ----------------------------------------------------------------------

    def _build_centre(self, privacy_dismissed: bool) -> None:
        self.centre = QWidget(self)
        self.centre.setObjectName("studioPane")
        self.centre.setMinimumWidth(480)
        outer = QVBoxLayout(self.centre)
        outer.setContentsMargins(0, 0, 0, 12)
        outer.setSpacing(8)

        self.privacy_banner = QFrame(self.centre)
        self.privacy_banner.setObjectName("cardSurface")
        self.privacy_banner.setMaximumWidth(COLUMN)
        pb = QHBoxLayout(self.privacy_banner)
        pb.setContentsMargins(14, 6, 8, 6)
        pb.addWidget(parts.label(ai_labels.PRIVACY_NOTE, self.privacy_banner, wrap=True), 1)
        self.btn_dismiss_privacy = parts.button("Got it", self.privacy_banner, kind="ghostButton")
        self.btn_dismiss_privacy.clicked.connect(self._dismiss_privacy)
        pb.addWidget(self.btn_dismiss_privacy)
        self.privacy_banner.setVisible(not privacy_dismissed)
        note = QHBoxLayout()
        note.setContentsMargins(24, 12, 24, 0)
        _middle(self.privacy_banner, note)
        outer.addLayout(note)

        self.thread_scroll = QScrollArea(self.centre)
        self.thread_scroll.setObjectName("bareScroll")
        self.thread_scroll.setWidgetResizable(True)
        self.thread_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.thread_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget(self.thread_scroll)
        body.setObjectName("bareBody")
        row = QHBoxLayout(body)
        row.setContentsMargins(24, 14, 24, 8)
        column = QWidget(body)
        column.setMaximumWidth(COLUMN)
        _middle(column, row)
        self.thread_layout = QVBoxLayout(column)
        self.thread_layout.setContentsMargins(0, 0, 0, 0)
        self.thread_layout.setSpacing(16)
        self.thread_items_container = QWidget(column)
        self.thread_items_layout = QVBoxLayout(self.thread_items_container)
        self.thread_items_layout.setContentsMargins(0, 0, 0, 0)
        self.thread_items_layout.setSpacing(14)
        self.thread_layout.addWidget(self.thread_items_container)
        self._build_start(column)
        self.thread_layout.addWidget(self.empty_state, 1)
        self.thread_layout.addStretch(0)
        self.thread_scroll.setWidget(body)
        outer.addWidget(self.thread_scroll, 1)

        self.bottom_composer_dock = QWidget(self.centre)
        self.bottom_composer_dock.setMaximumWidth(COLUMN)
        self.bottom_composer_layout = QVBoxLayout(self.bottom_composer_dock)
        self.bottom_composer_layout.setContentsMargins(0, 0, 0, 0)
        self.bottom_composer_layout.setSpacing(10)
        dock = QHBoxLayout()
        dock.setContentsMargins(24, 0, 24, 0)
        _middle(self.bottom_composer_dock, dock)
        outer.addLayout(dock)

        self._build_composer()
        self._build_mode_bar()
        self._composer_in_hero = True
        self.splitter.addWidget(self.centre)

    def _build_start(self, parent: QWidget) -> None:
        """What stands in the middle before anything is made: a question, the box, and a few ideas."""
        self.empty_state = QWidget(parent)
        lay = QVBoxLayout(self.empty_state)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        lay.addStretch(1)
        self.lbl_welcome_heading = parts.label("What are we teaching today?", self.empty_state, "aiHeroHeading")
        self.lbl_welcome_heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.lbl_welcome_heading)
        self.hero_composer_slot = QVBoxLayout()
        self.hero_composer_slot.setSpacing(12)
        lay.addLayout(self.hero_composer_slot)
        self.bridge_card = _BridgeCard(self._web_request, self._say, self.empty_state)
        self.bridge_card.build_requested.connect(
            lambda reply: self._build_from_bridge(reply, self.prompt_edit.toPlainText().strip()))
        lay.addWidget(self.bridge_card)

        self.ideas = QWidget(self.empty_state)
        grid = QGridLayout(self.ideas)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(8)
        self.suggestion_buttons: list[QPushButton] = []
        for i, (icon, text, prompt) in enumerate(SUGGESTION_PROMPTS):
            b = parts.button(text, self.ideas, icon=icon, kind="aiPromptRow", size=15)
            b.setToolTip(prompt)
            b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _c=False, p=prompt: self._use_suggestion(p))
            grid.addWidget(b, i // 2, i % 2)
            self.suggestion_buttons.append(b)
        lay.addWidget(self.ideas)

        self.why_skills_box = QWidget(self.empty_state)
        self._skills_row = QHBoxLayout(self.why_skills_box)
        self._skills_row.setContentsMargins(0, 0, 0, 0)
        self._skills_row.setSpacing(8)
        self.skill_chips: list[Any] = []
        lay.addWidget(self.why_skills_box)
        self.btn_last_made = parts.button("", self.empty_state, icon="layers", kind="ghostButton")
        self.btn_last_made.clicked.connect(lambda: self.set_preview_open(True))
        lay.addWidget(self.btn_last_made, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(1)

    def _build_composer(self) -> None:
        s = self._settings
        self.composer = QFrame(self.empty_state)
        self.composer.setObjectName("aiHeroComposer")
        lay = QVBoxLayout(self.composer)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        self.change_bar = ChangeBar(self.composer)
        self.change_bar.new_requested.connect(self._start_fresh)
        self.change_bar.hide()
        lay.addWidget(self.change_bar)
        self.attach_bar_widget = QWidget(self.composer)
        self.attach_bar = QHBoxLayout(self.attach_bar_widget)
        self.attach_bar.setContentsMargins(2, 0, 2, 0)
        self.attach_bar.setSpacing(6)
        self.attach_bar_widget.hide()
        lay.addWidget(self.attach_bar_widget)
        self.prompt_edit = _ComposerInput(self.composer)
        self.prompt_edit.setAccessibleName("AI Studio prompt")
        self.prompt_edit.submit_requested.connect(self._on_enter)
        self.prompt_edit.textChanged.connect(self._on_words_changed)
        lay.addWidget(self.prompt_edit)

        self.teaching_context_row = QWidget(self.composer)
        self.teaching_context_row.setAccessibleName(ai_labels.TEACHING_CONTEXT_LABEL)
        row = QHBoxLayout(self.teaching_context_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.btn_attach = parts.button("", self.teaching_context_row, icon="plus", kind="roundPlus", size=16)
        self.btn_attach.setToolTip("Add notes, PDFs, slides or code files")
        self.btn_attach.setAccessibleName("Attach files")
        self.btn_attach.clicked.connect(self._attach_files)
        row.addWidget(self.btn_attach)
        row.addSpacing(2)
        self.cmb_audience = ChoiceBox(AUDIENCES, name="Audience", own_name="Custom audience", own_hint="Say who the class is",
                                      own_example="Adults at an evening class", parent=self.teaching_context_row)
        self._set_audience(s.audience)
        self.cmb_band = ChoiceBox(LEVELS, name="Level", own_name="Custom level", own_hint="Say what they already know",
                                  own_example="Knows loops, new to arrays", parent=self.teaching_context_row)
        self.spn_duration = LengthBox(s.duration_min, self.teaching_context_row)
        for box in (self.cmb_audience, self.cmb_band, self.spn_duration):
            row.addWidget(box)
        self.btn_more_options = parts.button(ai_labels.ADVANCED_SETTINGS_LABEL, self.teaching_context_row, kind="ghostButton")
        self.btn_more_options.setCheckable(True)
        row.addWidget(self.btn_more_options)
        row.addStretch(1)
        self.btn_stop = parts.button("Stop", self.teaching_context_row, icon="square", size=12)
        self.btn_stop.clicked.connect(self._cancel_build)
        self.btn_stop.hide()
        row.addWidget(self.btn_stop)
        self.btn_send = parts.button("", self.teaching_context_row, kind="roundSend")
        chrome.bind_icon(self.btn_send, "arrow-up", role="on-accent", size=17)
        self.btn_send.setAccessibleName("Send")
        self.btn_send.clicked.connect(self.send_message)
        row.addWidget(self.btn_send)
        lay.addWidget(self.teaching_context_row)

        self.advanced_fold = AnimatedFold(ai_labels.ADVANCED_SETTINGS_LABEL, self.composer)
        self.advanced_fold.header.hide()
        self.btn_more_options.toggled.connect(self.advanced_fold.set_open)
        self.advanced_fold.toggled.connect(self._on_options_toggled)

        def field(name: str, choices, own_name: str = "", hint: str = "", example: str = "") -> ChoiceBox:
            return ChoiceBox([Choice(label, value) for value, label in choices], name=name, own_name=own_name, own_hint=hint,
                             own_example=example, field=True, parent=self.advanced_fold)

        self.cmb_mode = field("Teaching approach", [(m.value, m.value.replace("_", " ").capitalize()) for m in TeachingMode],
                              "Custom approach", "Say how you want to teach it", "Start from a card trick")
        self.cmb_style = field("Lesson style", STYLE_CHOICES, "Custom style", "Say what kind of lesson it is", "Like a detective story")
        self.cmb_depth = field("Technical depth", DEPTH_CHOICES, "Custom depth", "Say how deep to go", "Prove only the last step")
        self.cmb_tone = field("Tone", TONE_CHOICES, "Custom tone", "Say how it should sound", "Warm and slow")
        self.cmb_interactivity = field("Activity in class", INTERACTIVITY_CHOICES, "Custom activity", "Say what the class does", "Two short pair tasks")
        self.cmb_theme = field("Slide design", [(t, t.replace("_", " ").capitalize()) for t in ("studio_light", "slate_clean", "high_contrast", "chalk_dark")])
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(4)
        for i, box in enumerate((self.cmb_mode, self.cmb_style, self.cmb_depth, self.cmb_tone, self.cmb_interactivity, self.cmb_theme)):
            grid.addWidget(parts.label(box.accessibleName(), self.advanced_fold), i // 3 * 2, i % 3)
            grid.addWidget(box, i // 3 * 2 + 1, i % 3)
            grid.setColumnStretch(i % 3, 1)
        self.ed_class_notes = QLineEdit(s.class_notes, self.advanced_fold)
        self.ed_class_notes.setPlaceholderText(ai_labels.CLASS_NOTES_HINT)
        self.ed_class_notes.setAccessibleName(ai_labels.CLASS_NOTES_LABEL)
        self.ed_class_notes.setCursorPosition(0)
        self.ed_class_notes.editingFinished.connect(
            lambda: self._on_choice("ai_studio.class_notes", self.ed_class_notes.text().strip()))
        grid.addWidget(parts.label(ai_labels.CLASS_NOTES_LABEL, self.advanced_fold), 4, 0, 1, 3)
        grid.addWidget(self.ed_class_notes, 5, 0, 1, 3)
        self.advanced_fold.content_layout.setContentsMargins(4, 6, 4, 4)
        self.advanced_fold.content_layout.addLayout(grid)
        lay.addWidget(self.advanced_fold)

    def _build_mode_bar(self) -> None:
        self.mode_bar = QWidget(self.empty_state)
        lay = QVBoxLayout(self.mode_bar)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        pill = QFrame(self.mode_bar)
        pill.setObjectName("aiModePill")
        row = QHBoxLayout(pill)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        self.mode_group = QButtonGroup(self)
        self._mode_buttons: dict[str, QPushButton] = {}
        for key, text in ai_labels.MODE_SPECS:
            b = QPushButton(text, pill)
            b.setCheckable(True)
            b.setToolTip(ai_labels.MODE_DESCRIPTIONS[key])
            b.clicked.connect(lambda _c=False, k=key: self.set_mode(k))
            self.mode_group.addButton(b)
            row.addWidget(b)
            self._mode_buttons[key] = b
        self.btn_mode_build, self.btn_mode_ask, self.btn_bridge = (self._mode_buttons[k] for k in ("build", "ask", "bridge"))
        lay.addWidget(pill, 0, Qt.AlignmentFlag.AlignHCenter)
        self.lbl_mode_description = parts.label("", self.mode_bar, wrap=True)
        self.lbl_mode_description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.lbl_mode_description)

    def _arrange(self) -> None:
        """Put the box where it belongs: in the middle at the start and for the web steps, else at the bottom."""
        begun, web = bool(self._current_chat().messages), self._mode == "bridge"
        hero = web or not begun
        typing = self.prompt_edit.hasFocus()
        self._composer_in_hero = hero
        slot = self.hero_composer_slot if hero else self.bottom_composer_layout
        order = (self.mode_bar, self.composer) if web or not hero else (self.composer, self.mode_bar)
        for lay in (self.hero_composer_slot, self.bottom_composer_layout):
            for w in order:
                lay.removeWidget(w)
        for w in order:
            slot.addWidget(w)
        self.bottom_composer_dock.setVisible(not hero)
        self.composer.show()
        # Once a lesson is there the box is for that lesson; the ways of working come back with More options.
        self.mode_bar.setVisible(hero or self._mode == "ask" or self.advanced_fold.is_open())
        self.empty_state.setVisible(hero)
        self.thread_items_container.setVisible(begun)
        self.lbl_welcome_heading.setVisible(not begun and not web)
        self.bridge_card.setVisible(web)
        self.btn_send.setVisible(not web and not self._stoppable())
        self._show_ideas()
        if typing:
            self.prompt_edit.setFocus()

    def _show_ideas(self) -> None:
        start = self._mode == "build" and not self._current_chat().messages
        choosing = self.advanced_fold.is_open() or bool(self.prompt_edit.toPlainText().strip())
        self.ideas.setVisible(start and not choosing)
        self.why_skills_box.setVisible(start and choosing and not self._changing())
        self.btn_last_made.setVisible(start and not choosing and bool(self._service.state.built_files))

    def _on_options_toggled(self, on: bool) -> None:
        self.btn_more_options.setChecked(on)
        self._arrange()

    def _on_words_changed(self) -> None:
        self.refresh_why_skills()
        self._show_ideas()
        self._refresh_web_steps()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(0, self, self._show_heading)

    def _show_heading(self) -> None:
        """Putting the cursor in the box scrolls to it, which can hide what stands above."""
        if not self._current_chat().messages:
            self.thread_scroll.verticalScrollBar().setValue(0)

    # -- the results -----------------------------------------------------------------------------

    def _build_results(self) -> None:
        pane = parts.ResultsPane(self)
        pane.setMaximumWidth(560)
        pane.closed.connect(lambda: self.set_preview_open(False))
        pane.approve_requested.connect(self._toggle_content_approval)
        self.preview_pane = pane
        self.artifact_list, self.preview_text, self.lbl_preview_title = pane.list, pane.text, pane.lbl_title
        self.lbl_badge_structure, self.lbl_badge_content = pane.lbl_structure, pane.lbl_content
        self.btn_approve_content = pane.btn_approve
        self.btn_attach_deck, self.btn_start_poll, self.btn_open_complexity = pane.btn_use, pane.btn_poll, pane.btn_race
        self.btn_export_wb, self.btn_open_packager = pane.btn_diagram, pane.btn_pack
        self.btn_attach_deck.clicked.connect(self._attach_deck)
        self.btn_export_wb.clicked.connect(self._push_whiteboard)
        self.btn_start_poll.clicked.connect(self._start_poll)
        self.btn_open_complexity.clicked.connect(self._open_complexity)
        self.btn_open_packager.clicked.connect(self._open_packager)
        pane.hide()
        self.splitter.addWidget(pane)

    def set_preview_open(self, on: bool) -> None:
        on = bool(on)
        if on:
            self._refresh_preview_default()
        self.preview_pane.setVisible(on)
        self.btn_toggle_preview.blockSignals(True)
        self.btn_toggle_preview.setChecked(on)
        self.btn_toggle_preview.blockSignals(False)
        self._make_room()

    def _make_room(self) -> None:
        """Three panes need a wide window; in a narrow one the lessons step aside while results are open."""
        tight = self.preview_pane.isVisibleTo(self) and self.width() < ROOM_FOR_ALL
        if tight and not self.sidebar.isHidden() and not self._made_room:
            self._made_room = True
            self.sidebar.hide()
        elif self._made_room and not tight:
            self._made_room = False
            self.sidebar.show()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._make_room()

    # -- the AI service ----------------------------------------------------------------------------

    def _build_service_panel(self) -> None:
        s = self._settings
        self.provider_popover = parts.ServicePanel(SERVICES, self)
        pop = self.provider_popover
        self.cmb_provider = QComboBox(pop.body_widget)  # holds the choice; the rows show it
        self.cmb_provider.hide()
        for service in SERVICES:
            self.cmb_provider.addItem(PROVIDER_LABELS[service.value], service.value)
        self.cmb_provider.setCurrentIndex(max(0, self.cmb_provider.findData(s.provider_id)))
        pop.picked.connect(lambda v: self.cmb_provider.setCurrentIndex(self.cmb_provider.findData(v)))
        self.ed_model, self.ed_endpoint, self.ed_api_key, self.chk_external = pop.ed_model, pop.ed_endpoint, pop.ed_key, pop.chk_allow
        self.btn_save_key, self.btn_test_key, self.btn_remove_key = pop.btn_save, pop.btn_test, pop.btn_remove
        self.ed_model.setText("" if looks_like_api_key(s.model_id) else s.model_id)
        self.ed_model.editingFinished.connect(self._save_model_setting)
        self.ed_endpoint.setText(s.endpoint)
        self.ed_endpoint.editingFinished.connect(self._save_endpoint)
        self.chk_external.setChecked(s.allow_external_transmission)
        self.chk_external.finish()
        self.btn_save_key.clicked.connect(self._save_api_key)
        self.btn_test_key.clicked.connect(self._test_connection)
        self.btn_remove_key.clicked.connect(self._remove_key)
        self.local_row = LocalModelPicker(pop.body_widget)
        self.local_row.hide()
        self.cmb_local, self.lbl_local_note = self.local_row.combo, self.local_row.note
        self.cmb_local.activated.connect(self._pick_local_model)
        pop.after_model.addWidget(self.local_row)
        self.btn_assistant = parts.button(ai_labels.ASSISTANT_OPEN, pop.body_widget, kind="ghostButton")
        self.btn_assistant.clicked.connect(self._show_assistant)
        pop.end.addWidget(self.btn_assistant, 0, Qt.AlignmentFlag.AlignLeft)

    def _show_provider_popover(self) -> None:
        self._refresh_local_models()  # Ollama may have been started, or a model added, since last time
        self.provider_popover.say("")
        from_side = not self.sidebar.isHidden()
        anchor = self.btn_provider_status if from_side else self.lbl_where
        row = self.provider_popover.rows.get(str(self.cmb_provider.currentData()))
        self.provider_popover.open_beside(anchor, row, side="right" if from_side else "below")

    # -- choices and settings -------------------------------------------------------------------------

    def _choice_links(self) -> dict[str, tuple[ChoiceBox, str]]:
        """setting -> (its menu, the setting for the teacher's own words)"""
        return {
            "ai_studio.learner_band": (self.cmb_band, "level_note"),
            "ai_studio.teaching_mode": (self.cmb_mode, "approach_note"),
            "ai_studio.presentation_style": (self.cmb_style, "style_note"),
            "ai_studio.technical_depth": (self.cmb_depth, "depth_note"),
            "ai_studio.tone": (self.cmb_tone, "tone_note"),
            "ai_studio.interactivity_level": (self.cmb_interactivity, "activity_note"),
            "ai_studio.deck_theme": (self.cmb_theme, ""),
        }

    def _link_settings(self) -> None:
        s = self._settings
        now = {"ai_studio.learner_band": s.learner_band.value, "ai_studio.teaching_mode": s.teaching_mode.value,
               "ai_studio.presentation_style": s.presentation_style, "ai_studio.technical_depth": s.technical_depth,
               "ai_studio.tone": s.tone, "ai_studio.interactivity_level": s.interactivity_level, "ai_studio.deck_theme": s.design_theme}
        for key, (box, note) in self._choice_links().items():
            box.choose(now[key])
            if note:
                box.set_own_words(getattr(s, note))
                box.own_words_changed.connect(lambda words, n=note: self._on_choice(f"ai_studio.{n}", words))
            box.currentIndexChanged.connect(lambda _i, k=key, b=box: self._on_choice(k, b.currentData()))
        self.cmb_audience.currentIndexChanged.connect(lambda _i: self._on_choice("ai_studio.audience", self._audience()))
        self.cmb_audience.own_words_changed.connect(lambda _w: self._on_choice("ai_studio.audience", self._audience()))
        self.spn_duration.valueChanged.connect(lambda v: self._on_choice("ai_studio.duration_min", int(v)))
        self.cmb_provider.currentIndexChanged.connect(lambda _i: self._on_choice("ai_studio.provider", self.cmb_provider.currentData()))
        self.cmb_provider.currentIndexChanged.connect(lambda _i: self._refresh_local_models())
        self.chk_external.toggled.connect(lambda on: self._on_choice("ai_studio.allow_external_transmission", bool(on)))
        self.refresh_why_skills()

    def _on_choice(self, key: str, value: Any) -> None:
        self._save_setting(key, value)
        self._refresh_provider_badges()
        self._refresh_web_steps()

    def _audience(self) -> str:
        return self.cmb_audience.own_words() or str(self.cmb_audience.currentData())

    def _set_audience(self, text: str) -> None:
        text = str(text or "").strip()
        if any(c.value == text for c in AUDIENCES) or not text:
            self.cmb_audience.set_own_words("")
            self.cmb_audience.choose(text or AUDIENCES[0].value)
        else:
            self.cmb_audience.set_own_words(text)

    def _save_setting(self, key: str, value: Any) -> None:
        if self._on_setting_changed is not None and not self._applying_setting:
            self._on_setting_changed(key, value)

    def _save_model_setting(self) -> None:
        text = self.ed_model.text().strip()
        if looks_like_api_key(text):
            self.ed_model.clear()
            self.provider_popover.say("That looks like a key, so it was not saved as a model. Paste it in the key box.")
            text = ""
        self._save_setting("ai_studio.model", text)

    def _save_endpoint(self) -> None:
        self._save_setting("ai_studio.endpoint", self.ed_endpoint.text().strip())
        self._refresh_provider_badges()

    def apply_setting(self, key: str, value: Any) -> None:
        self._applying_setting = True
        try:
            links = self._choice_links()
            notes = {f"ai_studio.{note}": box for box, note in links.values() if note}
            if key in links:
                links[key][0].choose(value)
            elif key in notes:
                notes[key].set_own_words(str(value or ""))
            elif key == "ai_studio.audience":
                self._set_audience(str(value))
            elif key == "ai_studio.provider":
                index = self.cmb_provider.findData(value)
                if index >= 0:
                    self.cmb_provider.setCurrentIndex(index)
            elif key == "ai_studio.duration_min":
                self.spn_duration.setValue(int(value))
            elif key == "ai_studio.allow_external_transmission":
                self.chk_external.setChecked(bool(value))
            elif key == "ai_studio.model":
                self.ed_model.setText("" if looks_like_api_key(str(value)) else str(value))
            elif key == "ai_studio.endpoint":
                self.ed_endpoint.setText(str(value))
            elif key in ("ai_studio.fallback_provider", "ai_studio.image_provider", "ai_studio.image_fallback"):
                self._settings = replace(self._settings, **{key.split(".", 1)[1]: str(value)})
            elif key == "ai_studio.class_notes":
                self.ed_class_notes.setText(str(value))
                self.ed_class_notes.setCursorPosition(0)
            elif key == "ai_studio.privacy_banner_dismissed":
                self.privacy_banner.setVisible(not bool(value))
            self._refresh_provider_badges()
        finally:
            self._applying_setting = False

    def set_output_dir(self, path: Optional[Path]) -> None:
        self._output_dir = path
        self._refresh_artifacts_summary()

    # -- ways of working ---------------------------------------------------------------------------------

    def set_mode(self, mode: str) -> None:
        self._mode = mode if mode in self._mode_buttons else "build"
        self._mode_buttons[self._mode].setChecked(True)
        self._refresh_change_bar()  # what the box says it will do
        self._arrange()
        self._refresh_web_steps()

    def _on_enter(self) -> None:
        if self._mode == "bridge":
            if self.bridge_card.btn_copy.isEnabled():
                self.bridge_card.btn_copy.setFocus(Qt.FocusReason.TabFocusReason)
            return
        self.send_message()

    def refresh_why_skills(self) -> None:
        """The skills that would help with this request, each with its reason."""
        text = self.prompt_edit.toPlainText().strip() or "Prepare a 50-minute lecture with slides"
        chosen = self._service.skill_selection(self._collect_request(text))
        while self._skills_row.count():
            w = self._skills_row.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.skill_chips = []
        self._skills_row.addStretch(1)
        self._skills_row.addWidget(parts.label("Will use" if chosen.active else "No extra skills for this", self.why_skills_box))
        for a in chosen.active[:3]:
            chip = parts.label(a.name, self.why_skills_box, "skillChip")
            chip.setToolTip("; ".join(a.reasons) if a.reasons else "Always on")
            self._skills_row.addWidget(chip)
            self.skill_chips.append(chip)
        if len(chosen.active) > 3:
            more = parts.label(f"+{len(chosen.active) - 3}", self.why_skills_box, "skillChip")
            more.setToolTip("\n".join(f"{a.name}: {'; '.join(a.reasons) or 'always on'}" for a in chosen.active[3:]))
            self._skills_row.addWidget(more)
            self.skill_chips.append(more)
        self.btn_why_skills_studio = parts.button("Change", self.why_skills_box, kind="linkButton")
        self.btn_why_skills_studio.setAccessibleName("Change the skills")
        if chosen.skipped:
            names = [(self._service.skills.get(sid), sid, reason) for sid, reason in chosen.skipped]
            self.btn_why_skills_studio.setToolTip("Not used:\n" + "\n".join(f"{p.name if p else sid}: {why}" for p, sid, why in names))
        self.btn_why_skills_studio.clicked.connect(self._open_skills)
        self._skills_row.addWidget(self.btn_why_skills_studio)
        self._skills_row.addStretch(1)
        self.btn_nav_skills.set_value(f"{sum(1 for p in self._service.skills.packages() if self._service.skills.is_enabled(p.id))} on")

    def new_lesson(self) -> None:
        self._chats.insert(0, _ChatSession(uuid.uuid4().hex[:8], fresh=True))
        self._active_chat_idx = 0
        self.ed_search_chats.clear()
        self._refresh_chats_list()
        self._render_thread()
        self.prompt_edit.setFocus()

    def new_chat(self) -> None:
        """Backwards-compatible alias for ``new_lesson``."""
        self.new_lesson()

    def _on_escape(self) -> None:
        if self.provider_popover.isVisible():
            self.provider_popover.close()
            return
        self.back_requested.emit()

    def _dismiss_privacy(self) -> None:
        self.privacy_banner.hide()
        if self._on_dismiss_privacy_banner is not None:
            self._on_dismiss_privacy_banner()
        elif self._on_setting_changed is not None:
            self._on_setting_changed("ai_studio.privacy_banner_dismissed", True)

    def _use_suggestion(self, prompt: str) -> None:
        self._start_fresh()  # a ready idea is a new lesson, never a change to the one there
        self.prompt_edit.setPlainText(prompt)
        self.send_message()

    def _open_skills(self) -> None:
        if self._on_open_skills is not None:
            self._on_open_skills()
        else:
            from ui.dialogs.skill_studio import SkillStudioDialog

            SkillStudioDialog(self._service.skills, parent=self).show()

    def _open_setup_guide(self) -> None:
        if self._on_open_setup_guide is not None:
            self._on_open_setup_guide()
            return
        from ui.dialogs.ai_studio_onboarding import AIStudioOnboarding

        self.setup_guide = AIStudioOnboarding(self)
        self.setup_guide.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setup_guide.open()

    # what the setup guide writes to

    def guide_class(self) -> str:
        return self._audience()

    def set_guide_class(self, text: str) -> None:
        self._set_audience(text)

    def guide_web_account(self) -> None:
        self.set_mode("bridge")

    def guide_build(self, words: str) -> None:
        self.set_mode("build")
        self._start_fresh()
        self.prompt_edit.setPlainText(words)
        self.send_message()

    # -- files and the request ------------------------------------------------------------------------------

    def _attach_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Attach teaching materials", "", FILE_DIALOG_FILTER)
        if paths:
            self.add_attachments(paths)

    def add_attachments(self, paths: list[str]) -> None:
        self._removed_files.difference_update(paths)
        self._attached += [p for p in dict.fromkeys(paths) if p not in self._attached]
        self._rebuild_attach_chips()

    def _remove_attachment(self, path: str) -> None:
        self._attached = [p for p in self._attached if p != path]
        self._removed_files.add(path)
        self._rebuild_attach_chips()

    def _rebuild_attach_chips(self) -> None:
        while self.attach_bar.count():
            w = self.attach_bar.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        for p in self._attached:
            name = read_attachment(p).name
            code = Path(p).suffix.lower() in {".py", ".c", ".cpp", ".h", ".js", ".java"}
            b = parts.button(f"{name}  ×", self.attach_bar_widget, icon="code" if code else "file-code")
            b.setToolTip("Press to take it away")
            b.setAccessibleName(f"Take away {name}")
            b.clicked.connect(lambda _c=False, path=p: self._remove_attachment(path))
            self.attach_bar.addWidget(b)
        self.attach_bar.addWidget(parts.label("Read on this computer only", self.attach_bar_widget))
        self.attach_bar.addStretch(1)
        self.attach_bar_widget.setVisible(bool(self._attached))
        self._refresh_web_steps()

    def _collect_request(self, prompt_text: str) -> StudioRequest:
        s, model = self._settings, self.ed_model.text().strip()
        settings = StudioSettings(
            provider_id=str(self.cmb_provider.currentData() or "local_offline"),
            audience=self._audience(),
            class_notes=self.ed_class_notes.text().strip(),
            learner_band=LearnerBand(str(self.cmb_band.currentData())),
            teaching_mode=TeachingMode(str(self.cmb_mode.currentData())),
            duration_min=self.spn_duration.value(),
            technical_depth=str(self.cmb_depth.currentData()),
            tone=str(self.cmb_tone.currentData()),
            interactivity_level=str(self.cmb_interactivity.currentData()),
            design_theme=str(self.cmb_theme.currentData()),
            presentation_style=str(self.cmb_style.currentData()),
            **{note: box.own_words() for box, note in self._choice_links().values() if note},
            model_id="" if looks_like_api_key(model) else model,
            endpoint=self.ed_endpoint.text().strip(),
            image_provider=s.image_provider,
            image_fallback=s.image_fallback,
            fallback_provider=s.fallback_provider,
            allow_external_transmission=self.chk_external.isChecked(),
        )
        return StudioRequest(prompt=prompt_text, intent=IntentKind.COMPLETE_TEACHING_BUNDLE, settings=settings,
                             attached_files=list(self._attached))

    def _web_request(self) -> str:
        words = self.prompt_edit.toPlainText().strip()
        if not self._changing():
            return self._service.bridge_prompt(self._collect_request(words))
        try:
            request = self._service.change_request(self._collect_request(words).settings, self._attached, self._removed_files)
            return self._service.change_prompt(words, request)
        except (AppError, OSError) as exc:
            self._say(str(exc))
            return ""

    def _refresh_web_steps(self) -> None:
        text = self.prompt_edit.toPlainText().strip()
        if self._mode != "bridge" or not text:
            self.bridge_card.set_request(None)
            return
        s = self._collect_request(text).settings
        sent = {k: v for k, v in s.to_dict().items() if k not in ("provider_id", "model_id", "endpoint", "allow_external_transmission")}
        lesson = self._service.undo_mark() if self._changing() else ""  # a changed lesson is a new request
        self.bridge_card.set_request((text, tuple(self._attached), repr(sorted(sent.items())), lesson))

    # -- sending -----------------------------------------------------------------------------------------------

    def _confirm_external(self, manifest, provider_id: str) -> Optional[ConsentToken]:
        if not self.chk_external.isChecked():
            self._say("Sending is off. Turn on “Allow online AI” in AI service first.")
            return None
        here = _stays_here(manifest)
        if not parts.SendCheck(manifest, SERVICE_NAMES.get(provider_id, provider_id), here=here, parent=self).agreed():
            self._say("Nothing was sent.")
            return None
        return ConsentToken(manifest.digest, provider_id, confirmed_by_user=True)

    def send_message(self) -> None:
        text = self.prompt_edit.toPlainText().strip()
        if not text:
            self._say("Describe the lesson first.")
            self.prompt_edit.setFocus()
            return
        if self._busy:
            return
        if self._mode == "build" and self._changing():
            self._send_change(text)
            return
        req = self._collect_request(text)
        provider = self._service.get_provider(req)
        token: Optional[ConsentToken] = None
        if provider.requires_network:
            manifest = self._service.advisor_manifest(req, text) if self._mode == "ask" else self._service.prepare_transmission_manifest(req)
            token = self._confirm_external(manifest, provider.provider_id)
            if token is None:
                return
        self.prompt_edit.clear()
        chat = self._add_words(text)
        if self._mode == "ask":
            self._render_thread()
            self._set_busy(True, "Looking for tools that fit")
            self._run_async(lambda: self._service.ask_ai(req, text, consent_token=token),
                            lambda result, err: self._on_ask_done(chat, result, err))
            return
        self._build(chat, req, token)

    def _build(self, chat: _ChatSession, req: StudioRequest, token: Optional[ConsentToken]) -> None:
        self._replacing = bool(self._service.state.built_files)
        self._last_build_request = req
        self._begin_run(chat, req, token)
        self._start_build_worker(req, token)

    def _offer_build_fallback(self, err: str) -> None:
        """The service failed: offer the teacher's other service, which asks before sending too."""
        last, self._last_build_request = self._last_build_request, None
        alt = self._service.fallback_request(last) if last is not None else None
        if alt is None:
            return
        failed = PROVIDER_LABELS.get(last.settings.provider_id, last.settings.provider_id)
        name = PROVIDER_LABELS.get(alt.settings.provider_id, alt.settings.provider_id)
        answer = QMessageBox.question(self, "AI Studio", f"{failed} could not build the lesson:\n{err}\n\nTry {name} instead?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        provider = self._service.get_provider(alt)
        token: Optional[ConsentToken] = None
        if provider.requires_network:
            token = self._confirm_external(self._service.prepare_transmission_manifest(alt), provider.provider_id)
            if token is None:
                return
        self._build(self._current_chat(), alt, token)

    def _add_words(self, text: str) -> _ChatSession:
        chat = self._current_chat()
        if chat.title == ai_labels.NEW_LESSON_LABEL:
            first = text.splitlines()[0]
            chat.title = first[:60].rstrip() + ("…" if len(first) > 60 else "")
        chat.messages.append(_ChatMessage("user", text))
        return chat

    # -- making the lesson ----------------------------------------------------------------------------------------

    def _begin_run(self, chat: _ChatSession, req: StudioRequest, token: Optional[ConsentToken]) -> None:
        self._run = parts.BuildRun()
        self._run_request, self._run_token = req, token
        self._run_from = time.monotonic()
        chat.messages.append(_ChatMessage("progress", run=self._run))
        self._set_busy(True, "")
        self._refresh_chats_list()
        self._render_thread()

    def _start_build_worker(self, req: StudioRequest, token: Optional[ConsentToken], *, stage: Optional[str] = None) -> None:
        thread = QThread(self)
        worker = _BuildWorker(self._service, req, self._output_dir, token, stage=stage)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.stage_changed.connect(self._on_stage_changed)
        worker.finished.connect(self._on_build_finished)
        worker.finished.connect(thread.quit)
        self._worker_thread, self._worker = thread, worker
        self._keep_thread(thread, worker)
        self._set_busy(True, "")
        thread.start()

    def _keep_thread(self, thread: QThread, worker: Any) -> None:
        self._threads = [(t, w) for (t, w) in self._threads if not t.isFinished()] + [(thread, worker)]

    def _on_stage_changed(self, key: str, status: str, message: str) -> None:
        if self._run is None:
            return
        self._run.stages[key] = (status, parts.stage_line(self._service.state, key, status, message))
        self._show_run()

    def _show_run(self) -> None:
        if self.build_progress_card is not None and any(m.run is self._run for m in self._current_chat().messages):
            self.build_progress_card.show_run(self._run)

    def _on_build_finished(self, _state, err: str) -> None:
        self._worker_thread, self._worker = None, None
        run, state = self._run, self._service.state
        if run is None:  # a build this page did not start
            run = self._run = parts.BuildRun()
            self._current_chat().messages.append(_ChatMessage("progress", run=run))
        run.seconds += time.monotonic() - self._run_from
        recorded = state.extra.get("stage_runs") or {}
        for key, _name in ai_labels.STAGE_SPECS:
            info = recorded.get(key) or {}
            if key not in run.stages and not err and info:
                run.stages[key] = (str(info.get("status")), parts.stage_line(state, key, str(info.get("status")), str(info.get("error") or "")))
        left = [k for k, _n in ai_labels.STAGE_SPECS if run.stages.get(k, ("pending",))[0] not in ("done", "warning")]
        if err:
            at = next((k for k in left if run.stages.get(k, ("",))[0] in ("failed", "cancelled")), left[0] if left else "build")
            stopped = run.stages.get(at, ("",))[0] == "cancelled" or "cancel" in err.lower()
            run.stages[at] = ("cancelled", "Stopped") if stopped else ("failed", err)
            run.outcome = "cancelled" if stopped else "failed"
            online = self._run_request is not None and self._service.get_provider(self._run_request).requires_network
            run.can_finish_offline = online and state.plan is not None and at != "plan"
        elif left and self._run_request is not None and run.stages.get(left[0], ("",))[0] not in ("failed", "cancelled"):
            self._run_from = time.monotonic()  # the step that had stopped is done now, so go on with the rest
            self._start_build_worker(self._run_request, self._run_token, stage=left[0])
            return
        elif left:
            run.outcome = run.stages[left[0]][0]
        else:
            run.outcome, run.day = "done", date.today()
            run.files, run.slides = len(state.built_files), len((state.deck_spec_dict or {}).get("slides", []))
        if run.outcome == "done":
            chat = next((c for c in self._chats if any(m.run is run for m in c.messages)), self._current_chat())
            chat.fresh = False  # the next message can change what was just built
            if self._replacing and self._service.undo_mark():
                view = ChangeView(title=ai_labels.CHANGE_REPLACED, changes=[ai_labels.CHANGE_REPLACED_LINE],
                                  finished=True, mark=self._service.undo_mark())
                chat.messages.append(_ChatMessage("change", view.title, change=view))
        self._replacing = False
        self._set_busy(False, "Lesson made." if run.outcome == "done" else "")
        self._refresh_artifacts_summary()
        self._refresh_preview_default()
        self._refresh_chats_list()
        self._render_thread()
        if err and run.outcome == "failed":
            self._offer_build_fallback(err)

    def retry_stage(self, stage_key: str) -> None:
        if self._busy:
            return
        req = self._service.state.request or self._run_request
        if req is None:
            return
        # A step that stopped may stop again for the same reason, so use the AI service chosen now.
        now = self._collect_request(req.prompt).settings
        req = replace(req, settings=replace(req.settings, provider_id=now.provider_id, model_id=now.model_id, endpoint=now.endpoint,
                                            allow_external_transmission=now.allow_external_transmission))
        token: Optional[ConsentToken] = None
        provider = self._service.get_provider(req)
        if provider.requires_network and stage_key != "validate":
            token = self._confirm_external(self._service.prepare_transmission_manifest(req), provider.provider_id)
            if token is None:
                return
        self._again(req, token, stage_key)

    def finish_offline(self) -> None:
        """Make the files on this computer from the plan and sources that are already there."""
        req = self._service.state.request or self._run_request
        if req is None or self._busy:
            return
        run = self._run
        stage = next((k for k in ("research", "build") if run is None or run.stages.get(k, ("",))[0] not in ("done", "warning")), "build")
        self._again(replace(req, settings=replace(req.settings, provider_id="local_offline")), None, stage)

    def _again(self, req: StudioRequest, token: Optional[ConsentToken], stage: str) -> None:
        self._service.state.request = req
        self._run_request, self._run_token, self._run_from = req, token, time.monotonic()
        if self._run is None:
            self._run = parts.BuildRun()
            self._current_chat().messages.append(_ChatMessage("progress", run=self._run))
        self._run.outcome = "running"
        self._run.stages.pop(stage, None)
        self._start_build_worker(req, token, stage=stage)
        self._refresh_chats_list()
        self._render_thread()

    def _build_from_bridge(self, reply: str, prompt_text: str) -> None:
        if not reply:
            self._say("Paste the answer first.")
            return
        if self._busy:
            return
        changing = self._changing()
        found, why, fix = self._service.check_pasted(reply)
        self.bridge_card.problem.say(why, fix)
        if why:
            self._say("")  # the card says why, next to the answer
            return
        if changing:
            self._change_from_reply(reply, prompt_text)
            return
        req = self._collect_request(prompt_text or "Lesson from a web AI answer")
        req = replace(req, settings=replace(req.settings, provider_id="local_offline"))
        self._replacing = bool(self._service.state.built_files)
        self._last_build_request = None  # a pasted answer has no service to fall back from
        chat = self._add_words(prompt_text)
        chat.messages.append(_ChatMessage("assistant", found))
        self._begin_run(chat, req, None)
        self._say(f"{found} Nothing is sent.")

        def job():
            self._job_stage.emit("plan", "running", "")
            self._service.create_plan(req)
            self._job_stage.emit("plan", "done", "")
            self._job_stage.emit("research", "running", "")
            self._service.gather_research(req)
            self._job_stage.emit("research", "done", "")
            self._job_stage.emit("build", "running", "")
            return self._service.build_artifacts(output_dir=self._output_dir, bridge_reply=reply)

        def done(state, err: str) -> None:
            if self._run is not None:
                self._run.stages.pop("build", None)
            if not err:
                self.prompt_edit.clear()
                self.bridge_card.start_over()
            self._on_build_finished(state, err)

        self._run_async(job, done)

    def _change_from_reply(self, reply: str, instruction: str) -> None:
        view = ChangeView(request=instruction, stoppable=False)
        self._add_words(instruction).messages.append(_ChatMessage("change", instruction, change=view))
        self._running = view
        self._set_busy(True, "Changing the lesson from the pasted answer (nothing is sent)")
        self._render_thread()

        def done(result, err: str) -> None:
            if not err:
                self.prompt_edit.clear()
                self.bridge_card.start_over()
            self._on_change_done(result, err)

        self._run_async(lambda: self._service.apply_pasted_change(reply, instruction), done)

    # -- changing the lesson that is there ------------------------------------------------------------------

    def _changing(self) -> bool:
        """Does what is typed next change the lesson that is there, rather than make a new one?"""
        if self._current_chat().fresh or self._service.state.lesson_plan is None:
            return False
        if self._mode == "bridge":
            return True
        return self._mode == "build" and str(self.cmb_provider.currentData()) != "local_offline"

    def _refresh_change_bar(self) -> None:
        on = self._changing()
        self.change_bar.setVisible(on)
        if on:
            lesson = self._service.state.lesson_plan
            self.change_bar.show_for(lesson.topic or lesson.title)
        if self._mode == "ask":
            hint = ai_labels.ASK_PLACEHOLDER
        else:
            hint = ai_labels.CHANGE_PLACEHOLDER if on else ai_labels.PROMPT_PLACEHOLDER
        self.prompt_edit.setPlaceholderText(hint)
        self.lbl_mode_description.setText(
            ai_labels.CHANGE_DESCRIPTION if on and self._mode == "build" else ai_labels.MODE_DESCRIPTIONS[self._mode])
        self.bridge_card.set_changing(on and self._mode == "bridge")

    def _start_fresh(self) -> None:
        self._current_chat().fresh = True
        self._refresh_change_bar()
        self._show_ideas()
        self.prompt_edit.setFocus()

    def _send_change(self, text: str) -> None:
        try:
            request = self._service.change_request(self._collect_request(text).settings, self._attached, self._removed_files)
            provider = self._service.get_provider(request)
            token: Optional[ConsentToken] = None
            if provider.requires_network:
                token = self._confirm_external(self._service.change_manifest(text, request), provider.provider_id)
                if token is None:
                    return
        except (AppError, OSError) as exc:
            self._say(str(exc))
            return
        self.prompt_edit.clear()
        view = ChangeView(request=text)
        self._add_words(text).messages.append(_ChatMessage("change", text, change=view))
        self._running = view
        stop = self._stop_change = threading.Event()
        slow = f" {ai_labels.LOCAL_SLOW}" if provider.provider_id == "ollama_local" else ""
        self._set_busy(True, f"Changing the lesson{slow}")
        self._render_thread()
        self._run_async(
            lambda: self._service.change_lesson(
                text, request=request, consent_token=token, cancelled=stop.is_set, on_step=self._change_step.emit
            ),
            self._on_change_done,
        )

    def _on_change_step(self, line: str) -> None:
        if self._running is not None:
            self._running.steps.append(line)
            self._render_thread()

    def _stop_running(self) -> None:
        if self._running is None or not self._running.stoppable:
            return
        self._stop_change.set()
        self._running.stopping = True
        self._say(ai_labels.CHANGE_STOPPING)
        self._render_thread()

    def _on_change_done(self, result, err: str) -> None:
        view, self._running = self._running, None
        if view is None:
            return
        view.finished = True
        unfinished = bool(err) or result is None or result.stopped == "cancelled"
        if err or result is None:
            view.title, view.note = ai_labels.CHANGE_FAILED, err or ai_labels.CHANGE_FAILED
        elif result.stopped == "cancelled":
            view.title, view.note = ai_labels.CHANGE_NONE, ai_labels.CHANGE_STOPPED
        else:
            view.title = ai_labels.CHANGE_DONE if result.changes else ai_labels.CHANGE_NONE
            view.changes, view.answer = list(result.changes), result.answer
            view.suggestions = [_feature(cap_id, why) for cap_id, why in result.suggestions]
            view.note = {"step_limit": ai_labels.CHANGE_STEP_LIMIT, "cut_off": ai_labels.CHANGE_CUT_OFF}.get(result.stopped, "")
            view.mark = self._service.undo_mark() if result.changes else ""
        if unfinished and view.stoppable and not self.prompt_edit.toPlainText().strip():
            self.prompt_edit.setPlainText(view.request)  # so it can be sent again
        said = f"{ai_labels.LINE_CHANGED}." if view.title == ai_labels.CHANGE_DONE else view.title
        self._set_busy(False, said)
        self._refresh_artifacts_summary()
        self._refresh_preview_default()
        self._refresh_chats_list()
        self._render_thread()

    def _undo(self, view: ChangeView) -> None:
        if self._busy:
            return
        try:
            self._service.undo_change()
        except (AppError, OSError) as exc:
            self._say(str(exc))
            return
        view.mark, view.note = "", ai_labels.CHANGE_UNDONE
        self._say(ai_labels.CHANGE_UNDONE)
        self._refresh_artifacts_summary()
        self._refresh_preview_default()
        self._render_thread()

    # -- a model on this computer, and the teacher's own assistant -------------------------------------------

    def _refresh_local_models(self) -> None:
        local = str(self.cmb_provider.currentData()) == "ollama_local"
        self.local_row.setVisible(local)
        if not local:
            return
        self.lbl_local_note.setText(ai_labels.LOCAL_LOOKING)
        endpoint = self.ed_endpoint.text().strip()
        self._run_async(lambda: self._service.local_models(endpoint), self._on_local_models)

    def _on_local_models(self, models, err: str) -> None:
        self.cmb_local.clear()
        if err or models is None:
            self.lbl_local_note.setText(f"{err} {ai_labels.LOCAL_NOT_RUNNING}".strip())
        else:
            for m in models:
                size = f"{m.size_bytes / 1e9:.0f} GB" if m.size_bytes else ""
                self.cmb_local.addItem(" · ".join(p for p in (m.name, m.parameters, size) if p), m)
            current = self.ed_model.text().strip()
            at = next((i for i, m in enumerate(models) if m.name == current), -1)
            self.cmb_local.setCurrentIndex(at)
            if not models:
                self.lbl_local_note.setText(ai_labels.LOCAL_NONE)
            else:
                self.lbl_local_note.setText(self._service.local_speed_note(models[at]) if at >= 0 else ai_labels.LOCAL_PICK)
        if self.provider_popover.isVisible():
            self.provider_popover.refit()

    def _pick_local_model(self, row: int) -> None:
        model = self.cmb_local.itemData(row)
        if model is None:
            return
        self.cmb_local.setCurrentIndex(row)
        self.ed_model.setText(model.name)
        self._save_model_setting()
        self.lbl_local_note.setText(self._service.local_speed_note(model))

    def _show_assistant(self) -> None:
        folder = self._service.project_root
        if folder is None:
            self._tell(ai_labels.ASSISTANT_NO_FOLDER)
            return
        self.provider_popover.close()
        AssistantDialog(folder, parent=self).exec()

    # -- in the background ----------------------------------------------------------------------------------

    def _run_async(self, fn: Callable[[], object], done: Callable[[Any, str], None]) -> None:
        """Run ``fn`` in the background, then ``done`` here.

        A plain function connected to the worker would run in the worker's thread, where widgets must not be
        touched; the page's own signal brings the result back to this one.
        """
        thread = QThread(self)
        worker = _CallWorker(fn)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(lambda result, err: self._job_done.emit(done, result, err))
        worker.finished.connect(thread.quit)
        self._keep_thread(thread, worker)
        thread.start()

    def _on_job_done(self, done: Callable[[Any, str], None], result: Any, err: str) -> None:
        done(result, err)

    def wait_for_workers(self, timeout_ms: int = 3000) -> None:
        """Stop and wait for what runs in the background before the window goes away."""
        if self._worker is not None:
            self._worker.cancel()
        self._stop_change.set()
        for t, _w in list(self._threads):
            try:
                t.quit()
                t.wait(timeout_ms)
            except RuntimeError:
                pass
        self._worker_thread = None
        self._threads = []

    def _cancel_build(self) -> None:
        if self._running is not None:
            self._stop_running()
        elif self._worker is not None:
            self._worker.cancel()
            self._say("Stopping after this step")

    def _on_ask_done(self, chat: _ChatSession, result, err: str) -> None:
        self._set_busy(False, "")
        if err or result is None:
            chat.messages.append(_ChatMessage("assistant", err or "That did not work. Try again."))
        else:
            advice, who = result
            chat.messages.append(_ChatMessage("tools", str(who), tools=[(cap.id, cap.name, why, cap.command_id) for cap, why in advice]))
        self._refresh_chats_list()
        self._render_thread()

    # -- keys -----------------------------------------------------------------------------------------------------

    def _service_name(self) -> str:
        return SERVICE_NAMES.get(str(self.cmb_provider.currentData()), "This service")

    def _tell(self, text: str) -> None:
        self.provider_popover.say(text)
        self._say(text)

    def _save_api_key(self) -> None:
        store_key = API_KEY_NAMES.get(str(self.cmb_provider.currentData()))
        if not store_key:
            self._tell(f"{self._service_name()} does not need a key.")
            return
        secret = self.ed_api_key.text().strip()
        if not secret:
            self._tell("Paste the key first.")
            return
        if self._on_store_secret is not None:
            self._on_store_secret(store_key, secret)
        else:
            self._service._secrets.set_secret(store_key, secret)
        self.ed_api_key.clear()
        self._tell("Key saved in Windows Credential Manager.")
        self._refresh_provider_badges()

    def _remove_key(self) -> None:
        name = self._service.remove_api_key(str(self.cmb_provider.currentData()))
        self._tell("Key removed." if name else f"No key is saved for {self._service_name()}.")
        self._refresh_provider_badges()

    def _test_connection(self) -> None:
        if self._busy:
            return
        req = self._collect_request("connection check")
        provider = self._service.get_provider(req)
        token = None
        if provider.requires_network:
            ok, msg = provider.health_check()
            if not ok:
                self._tell(msg)
                return
            token = self._confirm_external(self._service.test_manifest(req), provider.provider_id)
            if token is None:
                self.provider_popover.say(self.lbl_status.text())
                return
        self._set_busy(True, "Testing the connection")
        self.provider_popover.say("Testing the connection")
        self._run_async(lambda: self._service.test_provider(req, consent_token=token), self._on_tested)

    def _on_tested(self, report, err: str) -> None:
        self._set_busy(False, "")
        self._tell(f"The test did not work: {err}" if err or report is None else str(report.get("message", "It works.")))

    # -- using the results ---------------------------------------------------------------------------------------------

    def _inspect_stage(self, stage_key: str) -> None:
        self.set_preview_open(True)
        self.preview_pane.show_text(*parts.stage_report(self._service.state, stage_key))

    def _toggle_content_approval(self) -> None:
        report = self._service.state.validation
        self._service.approve_content(not bool(report and report.content_approved))
        self._refresh_preview_default()

    def _refresh_preview_default(self) -> None:
        st = self._service.state
        structure, content, approved = format_validation_badges(st.validation)
        sound = bool(st.validation is None or getattr(st.validation, "structure_ok", True))
        self.preview_pane.show_state(st, structure, content, sound=sound, approved=approved)
        self.btn_attach_deck.setEnabled(bool(st.built_files.get("pptx")) and self._on_attach_pptx is not None)
        self.btn_export_wb.setEnabled(bool(st.diagrams) and self._on_export_whiteboard is not None)
        self.btn_start_poll.setEnabled(bool(st.lesson_plan and st.lesson_plan.polls) and self._on_start_poll is not None)
        self.btn_open_complexity.setEnabled(bool(st.code_artifacts) and self._on_open_complexity is not None)
        self.btn_open_packager.setEnabled(bool(st.lesson_plan) and self._on_open_packager is not None)

    def _refresh_artifacts_summary(self) -> None:
        names = [Path(str(v)).name for v in self._service.state.built_files.values()]
        more = f" and {len(names) - 1} more" if len(names) > 1 else ""
        self.btn_last_made.setText(f"Last made: {names[0]}{more}" if names else "")
        self._show_ideas()

    def _attach_deck(self) -> None:
        deck = self._service.state.built_files.get("pptx")
        if deck and self._on_attach_pptx is not None:
            self._on_attach_pptx(Path(deck))
            self._say(f"{Path(deck).name} is now the lesson's slides.")

    def _push_whiteboard(self) -> None:
        if self._service.state.diagrams and self._on_export_whiteboard is not None:
            out = self._on_export_whiteboard(self._service.state.diagrams[0], True)
            self._say(f"Diagram saved as {out.name}.")

    def _start_poll(self) -> None:
        plan = self._service.state.lesson_plan
        if plan and plan.polls and self._on_start_poll is not None:
            self._on_start_poll(plan.polls[0])
            self._say("The poll has started.")

    def _open_complexity(self) -> None:
        spec = build_complexity_study_spec(self._service.state.code_artifacts)
        if spec is not None and self._on_open_complexity is not None:
            self._on_open_complexity(spec)

    def _open_packager(self) -> None:
        st = self._service.state
        if st.lesson_plan is None or self._on_open_packager is None:
            return
        from domain.ai_studio.deck_spec import DeckSpec

        deck = st.built_files.get("pptx")
        self._on_open_packager(build_lesson_package_options(
            lesson=st.lesson_plan, deck_spec=DeckSpec.from_dict(st.deck_spec_dict) if st.deck_spec_dict else None,
            deck_path=Path(deck) if deck else None, code_artifacts=st.code_artifacts, notes_markdown="",
        ))

    # -- drawing the lists -------------------------------------------------------------------------------------------------

    def _current_chat(self) -> _ChatSession:
        return self._chats[self._active_chat_idx]

    def _stoppable(self) -> bool:
        running = self._running is not None and self._running.stoppable
        return self._busy and (self._worker is not None or running)

    def _set_busy(self, busy: bool, message: str) -> None:
        self._busy = busy
        self.lbl_status.set_shimmering(busy and bool(message))
        self.btn_stop.setVisible(self._stoppable())
        self.btn_send.setVisible(self._mode != "bridge" and not self._stoppable())
        self.btn_send.setEnabled(not busy)
        self.bridge_card.set_ready(not busy)
        self._say(message)

    def _refresh_provider_badges(self) -> None:
        req = self._collect_request("")
        pid, name = req.settings.provider_id, self._service_name()
        summary = self._service.provider_status(req)
        needs_key = pid in API_KEY_NAMES
        has_key = needs_key and self._service.has_api_key(pid)
        if pid == "local_offline":
            text, safe = "Offline draft, nothing sent", True
        elif needs_key and pid != "openai_compatible" and not has_key:
            text, safe = f"{name}, needs a key", False
        elif not req.settings.allow_external_transmission:
            text, safe = f"{name}, sending is off", False
        else:
            text, safe = f"{name}, asks before sending", False
        self.lbl_where.setText(text)
        self.lbl_where.setToolTip(summary.text)
        self.lbl_where.setProperty("safe", safe)
        chrome.repolish((self.lbl_where,))
        chrome.bind_icon(self.lbl_where, "lock", role="success" if safe else "warning", size=14)
        self.btn_provider_status.set_value("Offline" if pid == "local_offline" else name)
        self.btn_provider_status.setToolTip(summary.text)
        self.provider_popover.show_service(pid, keyed=needs_key, has_key=has_key, own_address=pid in ("openai_compatible", "ollama_local"))
        self._refresh_change_bar()

    def _refresh_chats_list(self) -> None:
        active = self._current_chat()
        self._chats.sort(key=lambda c: not c.pinned)
        self._active_chat_idx = self._chats.index(active)
        query = self.ed_search_chats.text().strip().lower()
        self.list_chats.blockSignals(True)
        self.list_chats.clear()
        for chat in self._chats:
            if query and query not in chat.title.lower() and not any(query in m.body.lower() for m in chat.messages):
                continue
            item = QListWidgetItem(chat.title)
            line = ("Pinned, " + chat.line()[0].lower() + chat.line()[1:]) if chat.pinned else chat.line()
            item.setData(Qt.ItemDataRole.UserRole, chat.chat_id)
            item.setData(parts.LINE_ROLE, line)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{chat.title}, {line}")
            item.setToolTip(chat.title)
            self.list_chats.addItem(item)
            if chat is active:
                self.list_chats.setCurrentItem(item)
        self.list_chats.blockSignals(False)
        self.lbl_lesson_title.setText(active.title)

    def _on_chat_selected(self, row: int) -> None:
        item = self.list_chats.item(row)
        if item is None:
            return
        chat_id = item.data(Qt.ItemDataRole.UserRole)
        self._active_chat_idx = next((i for i, c in enumerate(self._chats) if c.chat_id == chat_id), self._active_chat_idx)
        self.lbl_lesson_title.setText(self._current_chat().title)
        self._render_thread()

    def _toggle_pin_current_chat(self) -> None:
        chat = self._current_chat()
        chat.pinned = not chat.pinned
        self._refresh_chats_list()

    def _render_thread(self) -> None:
        while self.thread_items_layout.count():
            w = self.thread_items_layout.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.build_progress_card = None
        box = self.thread_items_container
        for msg in self._current_chat().messages:
            if msg.run is not None:
                card = parts.BuildCard(box)
                card.show_run(msg.run, current=msg.run is self._run)
                card.inspect_requested.connect(self._inspect_stage)
                card.retry_requested.connect(self.retry_stage)
                card.offline_requested.connect(self.finish_offline)
                self.build_progress_card = card
                self.thread_items_layout.addWidget(card)
            elif msg.role == "tools":
                tools = parts.ToolsCard(msg.tools if self._on_run_command else [(i, n, w, "") for i, n, w, _c in msg.tools], parent=box)
                if self._on_run_command is not None:
                    tools.open_requested.connect(self._on_run_command)
                self.thread_items_layout.addWidget(tools)
            elif msg.change is not None:
                view = msg.change
                changed = ChangeCard(
                    view,
                    can_undo=bool(view.mark) and not self._busy and view.mark == self._service.undo_mark(),
                    can_open=self._on_run_command is not None,
                    parent=box,
                )
                changed.stop_requested.connect(self._stop_running)
                changed.undo_requested.connect(lambda v=view: self._undo(v))
                if self._on_run_command is not None:
                    changed.open_requested.connect(self._on_run_command)
                self.thread_items_layout.addWidget(changed)
            elif msg.role == "user":
                self.thread_items_layout.addWidget(parts.Bubble(msg.body, box))
            else:
                self.thread_items_layout.addWidget(parts.label(msg.body, box, "bodyText", wrap=True))
        self._refresh_change_bar()
        self._arrange()
        QTimer.singleShot(0, self, self._show_newest)

    def _show_newest(self) -> None:
        if not self._current_chat().messages:
            return
        bar = self.thread_scroll.verticalScrollBar()
        count = self.thread_items_layout.count()
        if self._mode == "bridge" and count:  # the web steps stand below, so show what was just added
            self.thread_scroll.ensureWidgetVisible(self.thread_items_layout.itemAt(count - 1).widget())
        else:
            bar.setValue(bar.maximum())
