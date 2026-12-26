"""Full-window ReplSlide AI Studio chat workspace (Slice G, spec 2.10, W27-W35)."""
from __future__ import annotations

import json
import threading
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from application.ai_studio.attachments import FILE_DIALOG_FILTER, read_attachment
from application.ai_studio.bridge import CHATBOTS
from application.ai_studio.builders import build_complexity_study_spec, build_lesson_package_options
from application.ai_studio.capabilities import capability
from application.ai_studio.consent import ConsentToken, shown_before_sending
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
from ui import chrome
from ui.ai_studio_changes import AssistantDialog, ChangeBar, ChangeCard, ChangeView, LocalModelPicker, PasteProblem
from ui.dialogs.ai_studio_dialog import (
    PROVIDER_LABELS,
    STYLE_CHOICES,
    DEPTH_CHOICES,
    INTERACTIVITY_CHOICES,
    TONE_CHOICES,
    ProviderStatusBlock,
    _BuildWorker,
    _CallWorker,
    _Relay,
    format_validation_badges,
)
from ui.labels import ai_studio as ai_labels
from ui.motion import ShimmerLabel, SkeletonRevealWidget
from ui.widgets.shared_chrome import AnimatedFold, StudioPopover


SUGGESTION_PROMPTS = (
    ("Eigenvalues (50-min lecture)", "Prepare a 50-minute introductory lecture on eigenvalues with worked examples"),
    ("Sorting Lab (Bubble vs Quick)", "Design a C/Python sorting algorithms lab comparing O(n²) and O(n log n) with Complexity Studio"),
    ("Binary Search Socratic Guide", "Build a Socratic tutorial on binary search invariants and edge cases"),
    ("Recursion Visual Deck", "Create slides and whiteboard diagrams explaining recursion trees and stack frames"),
    ("Ask ReplSlide Features", "Which ReplSlide features should I use for an interactive algorithms demo?"),
)


@dataclass
class _ChatMessage:
    role: str  # "user" | "assistant" | "step" | "artifact" | "bridge" | "progress"
    title: str
    body: str
    detail: str = ""
    artifact_key: str = ""
    command_items: list[tuple[str, str, str]] = field(default_factory=list)
    collapsed: bool = False
    change: Optional[ChangeView] = None  # role "change"
    # role "bridge": what was pasted, why it could not be used, and whether it changes the lesson
    reply: str = ""
    why: str = ""
    fix: str = ""
    for_change: bool = False


@dataclass
class _ChatSession:
    chat_id: str
    title: str
    pinned: bool = False
    messages: list[_ChatMessage] = field(default_factory=list)
    fresh: bool = False  # the teacher asked for a new lesson here, not a change to the one built


class _CollapsibleCard(QFrame):
    """Inline collapsible step or artifact card in the AI Studio thread."""

    preview_requested = Signal(str, str)  # (title, content)

    def __init__(self, msg: _ChatMessage, *, start_expanded: bool = False, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("ribbonCard")
        self._msg = msg
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(6)

        head = QHBoxLayout()
        self.btn_toggle = QPushButton(msg.title, self)
        self.btn_toggle.setObjectName("ghostButton")
        self.btn_toggle.setStyleSheet("text-align: left; font-weight: 600;")
        chrome.bind_icon(self.btn_toggle, "chevron-down" if start_expanded else "chevron-right", size=12)
        self.btn_toggle.clicked.connect(self._toggle)
        head.addWidget(self.btn_toggle, 1)
        if msg.role == "artifact":
            self.btn_inspect = QPushButton("Preview →", self)
            self.btn_inspect.setObjectName("outlineButton")
            self.btn_inspect.clicked.connect(lambda: self.preview_requested.emit(msg.title, msg.detail or msg.body))
            head.addWidget(self.btn_inspect)
        lay.addLayout(head)

        self.body_lbl = QLabel(msg.body, self)
        self.body_lbl.setWordWrap(True)
        self.body_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.body_lbl)

        self.detail_box = QPlainTextEdit(self)
        self.detail_box.setReadOnly(True)
        self.detail_box.setPlainText(msg.detail)
        self.detail_box.setMaximumHeight(160)
        self.detail_box.setVisible(start_expanded and bool(msg.detail))
        lay.addWidget(self.detail_box)

    def _toggle(self) -> None:
        show = not self.detail_box.isVisible() and bool(self._msg.detail)
        self.detail_box.setVisible(show)
        chrome.set_icon_name(self.btn_toggle, "chevron-down" if show else "chevron-right")


def _feature(cap_id: str, why: str) -> tuple[str, str, str]:
    """(name, why, command) of a suggested feature; no command when the app does not have it."""
    try:
        cap = capability(cap_id)
    except KeyError:
        return cap_id, why, ""
    return cap.name, why, cap.command_id


def _stays_here(manifest) -> bool:
    """A model running on this computer, as opposed to one Ollama only passes the text on to."""
    host = manifest.destination_host.rsplit(":", 1)[0].strip("[]").lower()
    return (
        manifest.provider_id == "ollama_local"
        and host in ("127.0.0.1", "localhost", "::1")
        and not any("leaves this computer" in c for c in manifest.data_categories)
    )


class _BridgeCard(QFrame):
    """Inline 3-step Bridge card (copy prompt -> open provider -> paste reply) (R2-3).

    Technical prompt/JSON details stay hidden behind a toggle by default. Only one
    Bridge card is active per lesson; older cards collapse to a single expandable bar.
    """

    build_requested = Signal(str)
    expand_requested = Signal()

    def __init__(
        self,
        prompt_text: str,
        on_status: Callable[[str], None],
        *,
        collapsed: bool = False,
        reply: str = "",
        why: str = "",
        fix: str = "",
        on_reply: Optional[Callable[[str], None]] = None,
        for_change: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ribbonCard")
        self.collapsed = bool(collapsed)
        self._prompt_text = prompt_text
        self._on_status = on_status

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)

        hdr_row = QHBoxLayout()
        hdr = QLabel(
            f"{ai_labels.BRIDGE_TITLE} (previous card — collapsed)" if self.collapsed else ai_labels.BRIDGE_TITLE,
            self,
        )
        hdr.setObjectName("crumbSection")
        hdr.setWordWrap(True)
        hdr_row.addWidget(hdr, 1)

        self.btn_expand = QPushButton(ai_labels.BRIDGE_EXPAND_LABEL, self)
        self.btn_expand.setObjectName("ghostButton")
        self.btn_expand.clicked.connect(self.expand_requested.emit)
        self.btn_expand.setVisible(self.collapsed)
        hdr_row.addWidget(self.btn_expand)
        lay.addLayout(hdr_row)

        self.active_body = QWidget(self)
        abl = QVBoxLayout(self.active_body)
        abl.setContentsMargins(0, 0, 0, 0)
        abl.setSpacing(6)

        self.lbl_privacy = QLabel(ai_labels.BRIDGE_PRIVACY_TEXT, self.active_body)
        self.lbl_privacy.setObjectName("captionLabel")
        self.lbl_privacy.setWordWrap(True)
        abl.addWidget(self.lbl_privacy)

        row = QHBoxLayout()
        self.btn_copy = QPushButton(ai_labels.BRIDGE_STEP_1, self.active_body)
        self.btn_copy.clicked.connect(
            lambda: (
                QGuiApplication.clipboard().setText(prompt_text),
                on_status("Bridge prompt copied to clipboard."),
            )
        )
        row.addWidget(self.btn_copy)

        lbl_step2 = QLabel(ai_labels.BRIDGE_STEP_2 + ":", self.active_body)
        lbl_step2.setObjectName("captionLabel")
        row.addWidget(lbl_step2)
        for name, url in CHATBOTS.items():
            b = QPushButton(f"Open {name}", self.active_body)
            b.setObjectName("ghostButton")
            b.clicked.connect(lambda _c=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            row.addWidget(b)
        row.addStretch(1)
        abl.addLayout(row)

        self.btn_tech_details = QPushButton(ai_labels.BRIDGE_SHOW_TECH, self.active_body)
        self.btn_tech_details.setObjectName("ghostButton")
        self.btn_tech_details.setCheckable(True)
        self.btn_tech_details.toggled.connect(self._toggle_tech_details)
        abl.addWidget(self.btn_tech_details, 0, Qt.AlignmentFlag.AlignLeft)

        self.ed_prompt = QPlainTextEdit(self.active_body)
        self.ed_prompt.setReadOnly(True)
        self.ed_prompt.setPlainText(prompt_text)
        self.ed_prompt.setMaximumHeight(96)
        self.ed_prompt.hide()
        abl.addWidget(self.ed_prompt)

        lbl_step3 = QLabel(ai_labels.BRIDGE_STEP_3, self.active_body)
        lbl_step3.setObjectName("captionLabel")
        abl.addWidget(lbl_step3)

        self.ed_reply = QPlainTextEdit(self.active_body)
        self.ed_reply.setPlaceholderText('Paste the chatbot reply here (e.g. {"schema": 1, ...})')
        self.ed_reply.setMaximumHeight(110)
        self.ed_reply.setPlainText(reply)
        if on_reply is not None:
            self.ed_reply.textChanged.connect(lambda: on_reply(self.ed_reply.toPlainText()))
        abl.addWidget(self.ed_reply)

        problem = PasteProblem(why, fix, on_status, self.active_body)
        self.lbl_found, self.btn_fix = problem.label, problem.button
        abl.addWidget(problem)

        label = ai_labels.PASTE_CHANGE_LABEL if for_change else ai_labels.BRIDGE_BUILD_LABEL
        self.btn_build = QPushButton(label, self.active_body)
        self.btn_build.setObjectName("primaryButton")
        self.btn_build.clicked.connect(lambda: self.build_requested.emit(self.ed_reply.toPlainText().strip()))
        abl.addWidget(self.btn_build)

        self.active_body.setVisible(not self.collapsed)
        lay.addWidget(self.active_body)

    def _toggle_tech_details(self, on: bool) -> None:
        self.ed_prompt.setVisible(bool(on))
        self.btn_tech_details.setText(ai_labels.BRIDGE_HIDE_TECH if on else ai_labels.BRIDGE_SHOW_TECH)


class _StageRow(QWidget):
    """One pipeline stage row (Plan / Research / Build / Validate) with shimmer & skeleton (R2-9)."""

    inspect_requested = Signal(str)
    retry_requested = Signal(str)

    def __init__(self, stage_key: str, label: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.stage_key = stage_key
        self.label = label
        self.status = "pending"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 2, 0, 2)
        root.setSpacing(2)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.lbl_name = QLabel(label, self)
        self.lbl_name.setMinimumWidth(72)
        self.lbl_name.setObjectName("crumbSection")
        top.addWidget(self.lbl_name)

        self.lbl_status = ShimmerLabel("Waiting", self)
        self.lbl_status.setObjectName("captionLabel")
        top.addWidget(self.lbl_status, 1)

        self.btn_inspect = QPushButton("Inspect", self)
        self.btn_inspect.setObjectName("ghostButton")
        self.btn_inspect.setEnabled(False)
        self.btn_inspect.clicked.connect(lambda: self.inspect_requested.emit(self.stage_key))
        top.addWidget(self.btn_inspect)

        self.btn_retry = QPushButton("Retry", self)
        self.btn_retry.setObjectName("outlineButton")
        self.btn_retry.setEnabled(False)
        self.btn_retry.clicked.connect(lambda: self.retry_requested.emit(self.stage_key))
        top.addWidget(self.btn_retry)
        root.addLayout(top)

        self.skeleton = SkeletonRevealWidget(self, rows=1)
        self.skeleton.setMinimumHeight(20)
        self._summary_lbl = QLabel("", self.skeleton)
        self._summary_lbl.setObjectName("captionLabel")
        self._summary_lbl.setWordWrap(True)
        self.skeleton.reveal(self._summary_lbl)
        self.skeleton.hide()
        root.addWidget(self.skeleton)

    def set_state(self, status: str, message: str = "") -> None:
        self.status = status
        is_running = status == "running"
        self.lbl_status.set_shimmering(is_running)
        if status == "pending":
            self.lbl_status.setText("Waiting")
            self.skeleton.reveal(self._summary_lbl)
            self.skeleton.hide()
            self.btn_inspect.setEnabled(False)
            self.btn_retry.setEnabled(False)
        elif is_running:
            self.lbl_status.setText(message or f"Running {self.label}…")
            self.skeleton.show()
            self.skeleton.show_skeleton()
            self.btn_inspect.setEnabled(False)
            self.btn_retry.setEnabled(False)
        elif status == "failed":
            self.lbl_status.setText(f"Failed — {message}" if message else "Failed")
            self._summary_lbl.setText(message or "Stage failed.")
            self.skeleton.show()
            self.skeleton.reveal(self._summary_lbl)
            self.btn_inspect.setEnabled(True)
            self.btn_retry.setEnabled(True)
        elif status == "warning":
            self.lbl_status.setText(f"Done with notes — {message}" if message else "Done with notes")
            self._summary_lbl.setText(message or "Completed with warnings.")
            self.skeleton.show()
            self.skeleton.reveal(self._summary_lbl)
            self.btn_inspect.setEnabled(True)
            self.btn_retry.setEnabled(True)
        else:
            self.lbl_status.setText(f"Done — {message}" if message else "Done")
            self._summary_lbl.setText(message or "Completed.")
            self.skeleton.show()
            self.skeleton.reveal(self._summary_lbl)
            self.btn_inspect.setEnabled(True)
            self.btn_retry.setEnabled(True)


class _BuildProgressCard(QFrame):
    """Per-stage build progress card (Plan, Research, Build, Validate) with inspect & retry (R2-9)."""

    inspect_requested = Signal(str)
    retry_requested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("ribbonCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(4)
        hdr = QLabel("Build progress", self)
        hdr.setObjectName("crumbSection")
        lay.addWidget(hdr)

        self.stage_rows: dict[str, _StageRow] = {}
        for key, label in ai_labels.STAGE_SPECS:
            row = _StageRow(key, label, self)
            row.inspect_requested.connect(self.inspect_requested.emit)
            row.retry_requested.connect(self.retry_requested.emit)
            lay.addWidget(row)
            self.stage_rows[key] = row

    def set_stage(self, key: str, status: str, message: str = "") -> None:
        row = self.stage_rows.get(key)
        if row is not None:
            row.set_state(status, message)

    def sync_from_state(self, stage_runs: dict[str, Any]) -> None:
        for key, _label in ai_labels.STAGE_SPECS:
            info = stage_runs.get(key) if isinstance(stage_runs, dict) else None
            if isinstance(info, dict):
                msg = str(info.get("error") or info.get("summary") or "")
                self.set_stage(key, str(info.get("status", "pending")), msg)
            else:
                self.set_stage(key, "pending", "")


class _ComposerInput(QPlainTextEdit):
    """Enter submits the message; Shift+Enter inserts a newline."""

    submit_requested = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt naming
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            event.accept()
            self.submit_requested.emit()
            return
        super().keyPressEvent(event)


PROMPT_ICONS = ("book-open", "bar-chart", "code", "layers", "sparkles")


class AIStudioPage(QWidget):
    """Full-window Claude-style AI Studio workspace embedded in MainWindow.pages."""

    back_requested = Signal()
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
        self._mode = "build"  # "ask" | "build" | "bridge"
        self._worker_thread: Optional[QThread] = None
        self._worker: Optional[_BuildWorker] = None
        self._threads: list[tuple[QThread, _CallWorker]] = []
        self._chats: list[_ChatSession] = [_ChatSession(str(uuid.uuid4())[:8], ai_labels.NEW_LESSON_LABEL, messages=[])]
        self._active_chat_idx = 0
        self.build_progress_card: Optional[_BuildProgressCard] = None
        self._artifact_previews: dict[str, str] = {}
        self._running: Optional[ChangeView] = None  # the change being made now
        self._stop_change = threading.Event()
        self._building = False  # a pasted reply is being built
        self._replacing = False  # the build in hand replaces a lesson, so offer Undo after it
        self._last_build_request: Optional[StudioRequest] = None  # what to hand the fallback service
        self._change_step.connect(self._on_change_step)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top navigation bar (<- Back, sidebar toggle, title, status, Artifact Preview toggle)
        top = QFrame(self)
        top.setObjectName("chromeBar")
        top.setFixedHeight(44)
        tl = QHBoxLayout(top)
        tl.setContentsMargins(10, 4, 12, 4)
        tl.setSpacing(8)
        self.btn_back = QPushButton("← Back", top)
        self.btn_back.setObjectName("ghostButton")
        self.btn_back.setAccessibleName("Back to workspace")
        self.btn_back.clicked.connect(self.back_requested.emit)
        tl.addWidget(self.btn_back)

        self.btn_toggle_sidebar = chrome.tool_button(top, icon="layout-grid", tip=ai_labels.TOGGLE_SIDEBAR_TIP)
        self.btn_toggle_sidebar.setAccessibleName("Toggle AI Studio sidebar")
        self.btn_toggle_sidebar.clicked.connect(self._toggle_sidebar)
        tl.addWidget(self.btn_toggle_sidebar)

        title = QLabel("AI Studio", top)
        title.setObjectName("crumbSection")
        tl.addWidget(title)

        self.lbl_status = ShimmerLabel("Ready — choose a mode or describe a lesson.", top)
        self.lbl_status.setObjectName("mutedLabel")
        tl.addWidget(self.lbl_status, 1)

        self.progress = QProgressBar(top)
        self.progress.setRange(0, 0)
        self.progress.setFixedWidth(120)
        self.progress.hide()
        tl.addWidget(self.progress)

        self.btn_setup_guide = QPushButton("Setup Guide", top)
        self.btn_setup_guide.setObjectName("ghostButton")
        self.btn_setup_guide.clicked.connect(self._open_setup_guide)
        tl.addWidget(self.btn_setup_guide)

        self.btn_toggle_preview = QPushButton(ai_labels.ARTIFACT_INSPECTOR_TITLE, top)
        self.btn_toggle_preview.setObjectName("outlineButton")
        self.btn_toggle_preview.setCheckable(True)
        self.btn_toggle_preview.toggled.connect(self.set_preview_open)
        tl.addWidget(self.btn_toggle_preview)
        root.addWidget(top)

        # Single-source 3-line provider status block in header (R2-1)
        self.header_provider_status = ProviderStatusBlock(self)
        self.header_provider_status.hide()
        root.addWidget(self.header_provider_status)

        # Esc navigates back cleanly when no popup is open.
        esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        esc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        esc.activated.connect(self._on_escape)

        # 3-pane horizontal splitter: Sidebar | Centered 760px Chat | Artifact Preview
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setChildrenCollapsible(False)
        root.addWidget(self.splitter, 1)

        self._build_sidebar()
        self._build_center_chat(privacy_banner_dismissed)
        self._build_preview_pane()
        self._build_popovers()
        self._link_settings()
        self._refresh_chats_list()
        self._render_thread()
        self._refresh_provider_badges()
        self._refresh_local_models()

    # -- Left Sidebar -------------------------------------------------------------------

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(0, self, self._show_heading)

    def _show_heading(self) -> None:
        """Putting the cursor in the prompt box scrolls to it, which hid the heading above."""
        if not self.empty_state.isHidden():
            self.thread_scroll.verticalScrollBar().setValue(0)

    def _toggle_sidebar(self) -> None:
        """The provider is named once: in the sidebar, or above the page while that is hidden."""
        show = self.sidebar.isHidden()
        self.sidebar.setVisible(show)
        self.header_provider_status.setVisible(not show)

    def _build_sidebar(self) -> None:
        sb = QFrame(self)
        sb.setObjectName("toolbarStrip")
        sb.setMinimumWidth(220)
        sb.setMaximumWidth(300)
        lay = QVBoxLayout(sb)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        self.btn_new_chat = QPushButton(f"+ {ai_labels.NEW_LESSON_LABEL}", sb)
        self.btn_new_chat.setObjectName("primaryButton")
        self.btn_new_chat.clicked.connect(self.new_lesson)
        lay.addWidget(self.btn_new_chat)

        self.ed_search_chats = QLineEdit(sb)
        self.ed_search_chats.setPlaceholderText(ai_labels.SEARCH_LESSONS_PLACEHOLDER)
        self.ed_search_chats.setAccessibleName("Search AI Studio lessons")
        self.ed_search_chats.textChanged.connect(lambda _t: self._refresh_chats_list())
        lay.addWidget(self.ed_search_chats)

        nav = QHBoxLayout()
        self.btn_nav_artifacts = QPushButton("Artifacts", sb)
        self.btn_nav_artifacts.setObjectName("ghostButton")
        self.btn_nav_artifacts.clicked.connect(lambda: self.set_preview_open(True))
        self.btn_nav_skills = QPushButton("Skills…", sb)
        self.btn_nav_skills.setObjectName("ghostButton")
        self.btn_nav_skills.clicked.connect(self._open_skills)
        nav.addWidget(self.btn_nav_artifacts)
        nav.addWidget(self.btn_nav_skills)
        lay.addLayout(nav)

        self.lbl_lessons_heading = QLabel(ai_labels.LESSONS_HEADING, sb)
        self.lbl_lessons_heading.setObjectName("captionLabel")
        lay.addWidget(self.lbl_lessons_heading)

        self.list_chats = QListWidget(sb)
        self.list_chats.setAccessibleName("Lessons")
        self.list_chats.currentRowChanged.connect(self._on_chat_selected)
        lay.addWidget(self.list_chats, 1)

        self.btn_pin_chat = QPushButton(ai_labels.PIN_LESSON_LABEL, sb)
        self.btn_pin_chat.setObjectName("ghostButton")
        self.btn_pin_chat.clicked.connect(self._toggle_pin_current_chat)
        lay.addWidget(self.btn_pin_chat)

        self.sidebar_provider_status = ProviderStatusBlock(sb)
        lay.addWidget(self.sidebar_provider_status)

        self.btn_provider_status = QPushButton("Change provider…", sb)
        self.btn_provider_status.setObjectName("outlineButton")
        self.btn_provider_status.clicked.connect(self._show_provider_popover)
        lay.addWidget(self.btn_provider_status)

        self.sidebar = sb
        self.splitter.addWidget(sb)

    # -- Centered 760 px Conversation Column --------------------------------------------

    def _build_center_chat(self, privacy_dismissed: bool) -> None:
        outer = QWidget(self)
        ol = QHBoxLayout(outer)
        ol.setContentsMargins(16, 12, 16, 12)
        ol.addStretch(1)

        col = QWidget(outer)
        col.setMaximumWidth(800)
        col.setMinimumWidth(480)
        col.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        cl = QVBoxLayout(col)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(10)

        # One-time dismissible Privacy Banner
        self.privacy_banner = QFrame(col)
        self.privacy_banner.setObjectName("bannerInfo")
        pbl = QHBoxLayout(self.privacy_banner)
        pbl.setContentsMargins(10, 6, 8, 6)
        lbl_priv = QLabel(
            "Offline-first: attached files are read on this computer. Online AI requests send only approved excerpts after explicit confirmation.",
            self.privacy_banner,
        )
        lbl_priv.setWordWrap(True)
        self.btn_dismiss_privacy = QPushButton("Dismiss", self.privacy_banner)
        self.btn_dismiss_privacy.setObjectName("ghostButton")
        self.btn_dismiss_privacy.clicked.connect(self._dismiss_privacy)
        pbl.addWidget(lbl_priv, 1)
        pbl.addWidget(self.btn_dismiss_privacy)
        self.privacy_banner.setVisible(not privacy_dismissed)
        cl.addWidget(self.privacy_banner)

        # Scrollable chat thread + empty state
        self.thread_scroll = QScrollArea(col)
        self.thread_scroll.setWidgetResizable(True)
        self.thread_scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll_body = QWidget(self.thread_scroll)
        self.thread_layout = QVBoxLayout(scroll_body)
        self.thread_layout.setContentsMargins(0, 4, 0, 4)
        self.thread_layout.setSpacing(10)

        # Empty State (vertically centered hero: heading -> composer -> mode pill -> icon prompt rows)
        self.empty_state = QWidget(scroll_body)
        esl = QVBoxLayout(self.empty_state)
        esl.setContentsMargins(8, 12, 8, 12)
        esl.setSpacing(14)
        esl.addStretch(2)
        self.lbl_welcome_heading = QLabel("What are we teaching today?", self.empty_state)
        self.lbl_welcome_heading.setObjectName("aiHeroHeading")
        self.lbl_welcome_heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        esl.addWidget(self.lbl_welcome_heading)

        self.hero_composer_slot = QVBoxLayout()
        self.hero_composer_slot.setContentsMargins(0, 4, 0, 0)
        self.hero_composer_slot.setSpacing(10)
        esl.addLayout(self.hero_composer_slot)

        chips_box = QWidget(self.empty_state)
        cbl = QVBoxLayout(chips_box)
        cbl.setContentsMargins(2, 4, 2, 0)
        cbl.setSpacing(2)
        self.suggestion_buttons: list[QPushButton] = []
        for idx, (label, prompt) in enumerate(SUGGESTION_PROMPTS):
            chip = QPushButton(label, chips_box)
            chip.setObjectName("aiPromptRow")
            chip.setToolTip(prompt)
            chrome.bind_icon(chip, PROMPT_ICONS[idx % len(PROMPT_ICONS)], size=15)
            chip.clicked.connect(lambda _c=False, p=prompt: self._use_suggestion(p))
            cbl.addWidget(chip)
            self.suggestion_buttons.append(chip)
        esl.addWidget(chips_box)

        self.recent_artifacts_box = QFrame(self.empty_state)
        self.recent_artifacts_box.setObjectName("ribbonCard")
        ral = QVBoxLayout(self.recent_artifacts_box)
        ral.setContentsMargins(10, 8, 10, 8)
        self.lbl_recent_artifacts = QLabel("", self.recent_artifacts_box)
        self.lbl_recent_artifacts.setWordWrap(True)
        self.btn_view_recent_artifacts = QPushButton("Open Artifact Preview →", self.recent_artifacts_box)
        self.btn_view_recent_artifacts.setObjectName("ghostButton")
        self.btn_view_recent_artifacts.clicked.connect(lambda: self.set_preview_open(True))
        ral.addWidget(self.lbl_recent_artifacts)
        ral.addWidget(self.btn_view_recent_artifacts)
        self.recent_artifacts_box.hide()
        esl.addWidget(self.recent_artifacts_box)
        esl.addStretch(3)

        self.thread_layout.addWidget(self.empty_state, 1)
        self.thread_items_container = QWidget(scroll_body)
        self.thread_items_layout = QVBoxLayout(self.thread_items_container)
        self.thread_items_layout.setContentsMargins(0, 0, 0, 0)
        self.thread_items_layout.setSpacing(8)
        self.thread_layout.addWidget(self.thread_items_container)
        self.thread_scroll.setWidget(scroll_body)
        cl.addWidget(self.thread_scroll, 1)

        # Composer pill + detached mode bar (lives inside hero when empty, docked bottom when active)
        self.composer = QFrame(col)
        self.composer.setObjectName("aiHeroComposer")
        cmp_l = QVBoxLayout(self.composer)
        cmp_l.setContentsMargins(10, 6, 10, 6)
        cmp_l.setSpacing(4)

        self.change_bar = ChangeBar(self.composer)
        self.change_bar.new_requested.connect(self._start_fresh)
        self.change_bar.hide()
        cmp_l.addWidget(self.change_bar)

        self.attach_bar = QHBoxLayout()
        self.attach_bar.setContentsMargins(4, 0, 4, 0)
        self.attach_bar_widget = QWidget(self.composer)
        self.attach_bar_widget.setLayout(self.attach_bar)
        self.attach_bar_widget.hide()
        cmp_l.addWidget(self.attach_bar_widget)

        input_row = QHBoxLayout()
        input_row.setContentsMargins(0, 0, 0, 0)
        input_row.setSpacing(8)
        self.btn_attach = QPushButton("+", self.composer)
        self.btn_attach.setObjectName("ghostButton")
        self.btn_attach.setFixedSize(32, 32)
        self.btn_attach.setToolTip("Attach notes, PDFs, slides or source files")
        self.btn_attach.setAccessibleName("Attach files")
        self.btn_attach.clicked.connect(self._attach_files)
        input_row.addWidget(self.btn_attach)

        self.prompt_edit = _ComposerInput(self.composer)
        self.prompt_edit.setPlaceholderText("Describe the lesson you want to prepare or ask which ReplSlide tool fits…")
        self.prompt_edit.setAccessibleName("AI Studio prompt")
        self.prompt_edit.setMinimumHeight(34)
        self.prompt_edit.setMaximumHeight(56)
        self.prompt_edit.submit_requested.connect(self.send_message)
        self.prompt_edit.textChanged.connect(self.refresh_why_skills)
        input_row.addWidget(self.prompt_edit, 1)

        self.btn_provider_pop = QPushButton("Offline", self.composer)
        self.btn_provider_pop.setObjectName("ghostButton")
        chrome.bind_icon(self.btn_provider_pop, "chevron-down", size=12)
        self.btn_provider_pop.clicked.connect(self._show_provider_popover)
        input_row.addWidget(self.btn_provider_pop)

        self.btn_stop = QPushButton("Stop", self.composer)
        self.btn_stop.setObjectName("outlineButton")
        self.btn_stop.hide()
        self.btn_stop.clicked.connect(self._cancel_build)
        input_row.addWidget(self.btn_stop)

        self.btn_send = QPushButton("Send", self.composer)
        self.btn_send.setObjectName("primaryButton")
        self.btn_send.clicked.connect(self.send_message)
        input_row.addWidget(self.btn_send)
        cmp_l.addLayout(input_row)

        # Inline Teaching context row (audience, level, duration, style) (R2-4)
        self.teaching_context_row = QWidget(self.composer)
        tcl = QHBoxLayout(self.teaching_context_row)
        tcl.setContentsMargins(2, 2, 2, 2)
        tcl.setSpacing(6)
        lbl_ctx = QLabel("For:", self.teaching_context_row)  # short, so the row fits the column
        lbl_ctx.setToolTip(ai_labels.TEACHING_CONTEXT_LABEL)
        self.teaching_context_row.setAccessibleName(ai_labels.TEACHING_CONTEXT_LABEL)
        lbl_ctx.setObjectName("captionLabel")
        tcl.addWidget(lbl_ctx)

        self.ed_audience = QLineEdit(self._settings.audience, self.teaching_context_row)
        self.ed_audience.setPlaceholderText("Audience")
        self.ed_audience.setAccessibleName("Audience")
        self.ed_audience.setMinimumWidth(150)
        self.ed_audience.setCursorPosition(0)
        self.ed_audience.editingFinished.connect(
            lambda: self._save_setting("ai_studio.audience", self.ed_audience.text().strip())
        )
        tcl.addWidget(self.ed_audience, 1)

        self.cmb_band = QComboBox(self.teaching_context_row)
        self.cmb_band.setAccessibleName("Level")
        for b in LearnerBand:
            self.cmb_band.addItem(b.value.capitalize(), b.value)
        self.cmb_band.setCurrentIndex(max(0, self.cmb_band.findData(self._settings.learner_band.value)))
        tcl.addWidget(self.cmb_band)

        self.spn_duration = QSpinBox(self.teaching_context_row)
        self.spn_duration.setAccessibleName("Duration in minutes")
        self.spn_duration.setRange(5, 240)
        self.spn_duration.setSuffix(" min")
        self.spn_duration.setValue(self._settings.duration_min)
        tcl.addWidget(self.spn_duration)

        self.cmb_style = QComboBox(self.teaching_context_row)
        self.cmb_style.setAccessibleName("Style")
        for k, label in STYLE_CHOICES:
            self.cmb_style.addItem(label, k)
        self.cmb_style.setCurrentIndex(max(0, self.cmb_style.findData(self._settings.presentation_style)))
        tcl.addWidget(self.cmb_style)
        cmp_l.addWidget(self.teaching_context_row)

        # Collapsible Advanced settings fold using Stage 2 AnimatedFold (R2-4)
        self.advanced_fold = AnimatedFold(ai_labels.ADVANCED_SETTINGS_LABEL, self.composer)
        adv_form = QFormLayout()
        adv_form.setContentsMargins(0, 0, 0, 0)
        adv_form.setSpacing(6)
        self.cmb_mode = QComboBox(self.advanced_fold)
        for m in TeachingMode:
            self.cmb_mode.addItem(m.value.replace("_", " ").capitalize(), m.value)
        self.cmb_mode.setCurrentIndex(max(0, self.cmb_mode.findData(self._settings.teaching_mode.value)))
        self.cmb_depth = QComboBox(self.advanced_fold)
        for val, lbl in DEPTH_CHOICES:
            self.cmb_depth.addItem(lbl, val)
        self.cmb_depth.setCurrentIndex(max(0, self.cmb_depth.findData(self._settings.technical_depth)))
        self.cmb_tone = QComboBox(self.advanced_fold)
        for val, lbl in TONE_CHOICES:
            self.cmb_tone.addItem(lbl, val)
        self.cmb_tone.setCurrentIndex(max(0, self.cmb_tone.findData(self._settings.tone)))
        self.cmb_interactivity = QComboBox(self.advanced_fold)
        for val, lbl in INTERACTIVITY_CHOICES:
            self.cmb_interactivity.addItem(lbl, val)
        self.cmb_interactivity.setCurrentIndex(max(0, self.cmb_interactivity.findData(self._settings.interactivity_level)))
        self.cmb_theme = QComboBox(self.advanced_fold)
        for th in ("studio_light", "slate_clean", "high_contrast", "chalk_dark"):
            self.cmb_theme.addItem(th.replace("_", " ").title(), th)
        self.cmb_theme.setCurrentIndex(max(0, self.cmb_theme.findData(self._settings.design_theme)))
        self.ed_class_notes = QLineEdit(self._settings.class_notes, self.advanced_fold)
        self.ed_class_notes.setPlaceholderText(ai_labels.CLASS_NOTES_HINT)
        self.ed_class_notes.setAccessibleName(ai_labels.CLASS_NOTES_LABEL)
        self.ed_class_notes.setCursorPosition(0)
        self.ed_class_notes.editingFinished.connect(
            lambda: self._save_setting("ai_studio.class_notes", self.ed_class_notes.text().strip())
        )
        adv_form.addRow(f"{ai_labels.CLASS_NOTES_LABEL}:", self.ed_class_notes)
        adv_form.addRow("Teaching approach:", self.cmb_mode)
        adv_form.addRow("Technical depth:", self.cmb_depth)
        adv_form.addRow("Tone:", self.cmb_tone)
        adv_form.addRow("Interactivity:", self.cmb_interactivity)
        adv_form.addRow("Deck theme:", self.cmb_theme)
        self.advanced_fold.content_layout.addLayout(adv_form)
        cmp_l.addWidget(self.advanced_fold)

        # Mode bar with Build File §3.0 names and one-line descriptions (R2-2)
        self.mode_bar = QWidget(col)
        mbl_outer = QVBoxLayout(self.mode_bar)
        mbl_outer.setContentsMargins(2, 0, 2, 0)
        mbl_outer.setSpacing(4)
        mbl = QHBoxLayout()
        mbl.setSpacing(10)

        pill = QFrame(self.mode_bar)
        pill.setObjectName("aiModePill")
        pl = QHBoxLayout(pill)
        pl.setContentsMargins(4, 3, 4, 3)
        pl.setSpacing(2)
        self.btn_mode_build = QPushButton(ai_labels.MODE_CREATE_LESSON, pill)
        self.btn_mode_build.setCheckable(True)
        self.btn_mode_build.setChecked(True)
        self.btn_mode_build.clicked.connect(lambda: self.set_mode("build"))
        self.btn_mode_ask = QPushButton(ai_labels.MODE_FIND_TOOLS, pill)
        self.btn_mode_ask.setCheckable(True)
        self.btn_mode_ask.clicked.connect(lambda: self.set_mode("ask"))
        self.btn_bridge = QPushButton(ai_labels.MODE_WEB_AI_ACCOUNT, pill)
        self.btn_bridge.setCheckable(True)
        self.btn_bridge.setToolTip(ai_labels.MODE_DESCRIPTIONS["bridge"])
        self.btn_bridge.clicked.connect(self._on_bridge_mode_clicked)
        pl.addWidget(self.btn_mode_build)
        pl.addWidget(self.btn_mode_ask)
        pl.addWidget(self.btn_bridge)
        mbl.addWidget(pill)
        mbl.addStretch(1)

        self.lbl_setting_chips = QLabel("", self.mode_bar)
        self.lbl_setting_chips.setObjectName("captionLabel")
        mbl.addWidget(self.lbl_setting_chips)

        self.btn_send_mode_pop = QPushButton("Options", self.mode_bar)
        self.btn_send_mode_pop.setObjectName("ghostButton")
        chrome.bind_icon(self.btn_send_mode_pop, "chevron-down", size=12)
        self.btn_send_mode_pop.clicked.connect(self._show_options_popover)
        mbl.addWidget(self.btn_send_mode_pop)
        mbl_outer.addLayout(mbl)

        self.lbl_mode_description = QLabel(ai_labels.MODE_DESCRIPTIONS["build"], self.mode_bar)
        self.lbl_mode_description.setObjectName("captionLabel")
        self.lbl_mode_description.setWordWrap(True)
        mbl_outer.addWidget(self.lbl_mode_description)

        # Pre-build "Why these skills?" strip (R2-5)
        self.why_skills_box = QFrame(self.mode_bar)
        self.why_skills_box.setObjectName("ribbonCard")
        wsl = QVBoxLayout(self.why_skills_box)
        wsl.setContentsMargins(8, 5, 8, 5)
        wsl.setSpacing(2)
        ws_hdr = QHBoxLayout()
        lbl_ws = QLabel(ai_labels.WHY_SKILLS_LABEL, self.why_skills_box)
        lbl_ws.setObjectName("crumbSection")
        ws_hdr.addWidget(lbl_ws, 1)
        self.btn_why_skills_studio = QPushButton("Skill Studio…", self.why_skills_box)
        self.btn_why_skills_studio.setObjectName("ghostButton")
        self.btn_why_skills_studio.clicked.connect(self._open_skills)
        ws_hdr.addWidget(self.btn_why_skills_studio)
        wsl.addLayout(ws_hdr)
        self.lbl_why_skills = QLabel("", self.why_skills_box)
        self.lbl_why_skills.setObjectName("captionLabel")
        self.lbl_why_skills.setWordWrap(True)
        wsl.addWidget(self.lbl_why_skills)
        mbl_outer.addWidget(self.why_skills_box)

        self.bottom_composer_dock = QWidget(col)
        self.bottom_composer_layout = QVBoxLayout(self.bottom_composer_dock)
        self.bottom_composer_layout.setContentsMargins(0, 0, 0, 0)
        self.bottom_composer_layout.setSpacing(8)
        self.bottom_composer_dock.hide()
        cl.addWidget(self.bottom_composer_dock)
        self._prompt_hint = self.prompt_edit.placeholderText()

        self._composer_in_hero: Optional[bool] = None
        self._place_composer(in_hero=True)
        ol.addWidget(col, 12)
        ol.addStretch(1)
        self.splitter.addWidget(outer)
        self.splitter.setStretchFactor(1, 1)

    def _place_composer(self, *, in_hero: bool) -> None:
        if self._composer_in_hero is in_hero:
            return
        self._composer_in_hero = in_hero
        target_lay = self.hero_composer_slot if in_hero else self.bottom_composer_layout
        target_lay.addWidget(self.composer)
        target_lay.addWidget(self.mode_bar)
        self.bottom_composer_dock.setVisible(not in_hero)

    # -- Right Resizable Artifact Inspector (R2-6, R2-7) --------------------------------

    def _build_preview_pane(self) -> None:
        pane = QFrame(self)
        pane.setObjectName("toolbarStrip")
        pane.setMinimumWidth(300)
        pl = QVBoxLayout(pane)
        pl.setContentsMargins(10, 10, 10, 10)
        pl.setSpacing(8)

        ph = QHBoxLayout()
        self.lbl_preview_title = QLabel(ai_labels.ARTIFACT_INSPECTOR_TITLE, pane)
        self.lbl_preview_title.setObjectName("crumbSection")
        ph.addWidget(self.lbl_preview_title, 1)
        btn_close = chrome.tool_button(pane, icon="x", tip="Hide inspector")
        btn_close.clicked.connect(lambda: self.set_preview_open(False))
        ph.addWidget(btn_close)
        pl.addLayout(ph)

        # Two separate validation badges (R2-7): Structure checked + Content review
        badges_box = QFrame(pane)
        badges_box.setObjectName("ribbonCard")
        bxl = QVBoxLayout(badges_box)
        bxl.setContentsMargins(8, 6, 8, 6)
        bxl.setSpacing(4)
        self.lbl_badge_structure = QLabel("", badges_box)
        self.lbl_badge_structure.setObjectName("captionLabel")
        self.lbl_badge_structure.setWordWrap(True)
        bxl.addWidget(self.lbl_badge_structure)
        crow = QHBoxLayout()
        self.lbl_badge_content = QLabel("", badges_box)
        self.lbl_badge_content.setObjectName("captionLabel")
        self.lbl_badge_content.setWordWrap(True)
        crow.addWidget(self.lbl_badge_content, 1)
        self.btn_approve_content = QPushButton(ai_labels.APPROVE_CONTENT_LABEL, badges_box)
        self.btn_approve_content.setObjectName("outlineButton")
        self.btn_approve_content.clicked.connect(self._toggle_content_approval)
        crow.addWidget(self.btn_approve_content)
        bxl.addLayout(crow)
        pl.addWidget(badges_box)

        lbl_list = QLabel("Generated artifacts", pane)
        lbl_list.setObjectName("captionLabel")
        pl.addWidget(lbl_list)

        self.artifact_list = QListWidget(pane)
        self.artifact_list.setMaximumHeight(130)
        self.artifact_list.setAccessibleName("Generated lesson artifacts")
        self.artifact_list.currentRowChanged.connect(self._on_artifact_selected)
        pl.addWidget(self.artifact_list)

        self.preview_text = QPlainTextEdit(pane)
        self.preview_text.setReadOnly(True)
        self.preview_text.setPlaceholderText("Select an artifact or build a lesson to inspect slides, code, diagrams, or validation.")
        pl.addWidget(self.preview_text, 1)

        actions = QVBoxLayout()
        actions.setSpacing(4)
        self.btn_attach_deck = QPushButton(ai_labels.HANDOFF_ATTACH_DECK, pane)
        self.btn_attach_deck.clicked.connect(self._attach_deck)
        self.btn_export_wb = QPushButton(ai_labels.HANDOFF_EXPORT_DIAGRAM, pane)
        self.btn_export_wb.clicked.connect(self._push_whiteboard)
        self.btn_start_poll = QPushButton(ai_labels.HANDOFF_START_POLL, pane)
        self.btn_start_poll.clicked.connect(self._start_poll)
        self.btn_open_complexity = QPushButton(ai_labels.HANDOFF_COMPLEXITY, pane)
        self.btn_open_complexity.clicked.connect(self._open_complexity)
        self.btn_open_packager = QPushButton(ai_labels.HANDOFF_PACKAGER, pane)
        self.btn_open_packager.clicked.connect(self._open_packager)
        for b in (
            self.btn_attach_deck, self.btn_export_wb, self.btn_start_poll,
            self.btn_open_complexity, self.btn_open_packager,
        ):
            b.setObjectName("outlineButton")
            actions.addWidget(b)
        pl.addLayout(actions)
        pane.hide()
        self.preview_pane = pane
        self.splitter.addWidget(pane)

    # -- StudioPopovers (Provider & Keys / Quick Options) -------------------------------

    def _build_popovers(self) -> None:
        self.provider_popover = StudioPopover(self)
        p_lay = QVBoxLayout(self.provider_popover)
        p_lay.setContentsMargins(12, 12, 12, 12)
        p_lay.setSpacing(6)
        self.popover_provider_status = ProviderStatusBlock(self.provider_popover)
        p_lay.addWidget(self.popover_provider_status)

        p_form = QFormLayout()
        self.cmb_provider = QComboBox(self.provider_popover)
        for pid in ("local_offline", "gemini", "openai_compatible", "anthropic", "ollama_local"):
            self.cmb_provider.addItem(PROVIDER_LABELS[pid], pid)
        self.cmb_provider.setCurrentIndex(max(0, self.cmb_provider.findData(self._settings.provider_id)))
        self.ed_model = QLineEdit(self.provider_popover)
        self.ed_model.setText("" if looks_like_api_key(self._settings.model_id) else self._settings.model_id)
        self.ed_model.editingFinished.connect(self._save_model_setting)
        self.ed_api_key = QLineEdit(self.provider_popover)
        self.ed_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_api_key.setPlaceholderText("Saved in Windows Credential Manager")
        krow = QHBoxLayout()
        self.btn_save_key = QPushButton("Save Key", self.provider_popover)
        self.btn_save_key.clicked.connect(self._save_api_key)
        self.btn_test_key = QPushButton("Test", self.provider_popover)
        self.btn_test_key.clicked.connect(self._test_connection)
        self.btn_remove_key = QPushButton("Remove", self.provider_popover)
        self.btn_remove_key.clicked.connect(self._remove_key)
        for b in (self.btn_save_key, self.btn_test_key, self.btn_remove_key):
            krow.addWidget(b)
        self.chk_external = QCheckBox("Allow sending to online AI (asks each time)", self.provider_popover)
        self.chk_external.setChecked(self._settings.allow_external_transmission)
        p_form.addRow("Provider:", self.cmb_provider)
        p_form.addRow("Model ID:", self.ed_model)
        p_form.addRow("API Key:", self.ed_api_key)
        p_form.addRow("", krow)
        p_form.addRow("", self.chk_external)
        p_lay.addLayout(p_form)
        self.local_row = LocalModelPicker(self.provider_popover)
        self.local_row.hide()
        self.cmb_local, self.lbl_local_note = self.local_row.combo, self.local_row.note
        self.cmb_local.activated.connect(self._pick_local_model)
        p_lay.addWidget(self.local_row)
        self.btn_assistant = QPushButton(ai_labels.ASSISTANT_OPEN, self.provider_popover)
        self.btn_assistant.setObjectName("ghostButton")
        self.btn_assistant.clicked.connect(self._show_assistant)
        p_lay.addWidget(self.btn_assistant)

        self.options_popover = StudioPopover(self)
        o_lay = QVBoxLayout(self.options_popover)
        o_lay.setContentsMargins(12, 12, 12, 12)
        o_lbl = QLabel(
            "Teaching context (audience, level, duration, style) sits directly under the prompt box. "
            "Open Advanced settings below it for approach, depth, tone, interactivity, and theme.",
            self.options_popover,
        )
        o_lbl.setWordWrap(True)
        o_lay.addWidget(o_lbl)
        btn_open_adv = QPushButton(f"Open {ai_labels.ADVANCED_SETTINGS_LABEL}", self.options_popover)
        btn_open_adv.clicked.connect(lambda: (self.advanced_fold.set_open(True), self.options_popover.close()))
        o_lay.addWidget(btn_open_adv)

    def _link_settings(self) -> None:
        links = (
            ("ai_studio.provider", self.cmb_provider),
            ("ai_studio.learner_band", self.cmb_band),
            ("ai_studio.teaching_mode", self.cmb_mode),
            ("ai_studio.presentation_style", self.cmb_style),
            ("ai_studio.technical_depth", self.cmb_depth),
            ("ai_studio.tone", self.cmb_tone),
            ("ai_studio.interactivity_level", self.cmb_interactivity),
            ("ai_studio.deck_theme", self.cmb_theme),
        )
        for key, box in links:
            box.currentIndexChanged.connect(
                lambda _i, k=key, b=box: (self._save_setting(k, b.currentData()), self._refresh_provider_badges())
            )
        self.spn_duration.valueChanged.connect(
            lambda v: (self._save_setting("ai_studio.duration_min", int(v)), self._refresh_provider_badges())
        )
        self.chk_external.toggled.connect(
            lambda on: (self._save_setting("ai_studio.allow_external_transmission", bool(on)), self._refresh_provider_badges())
        )
        self.cmb_provider.currentIndexChanged.connect(lambda _i: self._refresh_local_models())
        self.refresh_why_skills()

    def _save_setting(self, key: str, value: Any) -> None:
        if self._on_setting_changed is not None and not self._applying_setting:
            self._on_setting_changed(key, value)

    def _save_model_setting(self) -> None:
        txt = self.ed_model.text().strip()
        if looks_like_api_key(txt):
            self.ed_model.clear()
            self.lbl_status.setText("Cleared API-key-like text from Model ID box.")
            txt = ""
        self._save_setting("ai_studio.model", txt)

    def apply_setting(self, key: str, value: Any) -> None:
        self._applying_setting = True
        try:
            mapping = {
                "ai_studio.provider": self.cmb_provider,
                "ai_studio.learner_band": self.cmb_band,
                "ai_studio.teaching_mode": self.cmb_mode,
                "ai_studio.presentation_style": self.cmb_style,
                "ai_studio.technical_depth": self.cmb_depth,
                "ai_studio.tone": self.cmb_tone,
                "ai_studio.interactivity_level": self.cmb_interactivity,
                "ai_studio.deck_theme": self.cmb_theme,
            }
            if key in mapping:
                idx = mapping[key].findData(value)
                if idx >= 0:
                    mapping[key].setCurrentIndex(idx)
            elif key == "ai_studio.duration_min":
                self.spn_duration.setValue(int(value))
            elif key == "ai_studio.allow_external_transmission":
                self.chk_external.setChecked(bool(value))
            elif key == "ai_studio.audience":
                self.ed_audience.setText(str(value))
                self.ed_audience.setCursorPosition(0)
            elif key in ("ai_studio.fallback_provider", "ai_studio.endpoint", "ai_studio.image_provider", "ai_studio.image_fallback"):
                self._settings = replace(self._settings, **{key.split(".", 1)[1]: str(value)})
            elif key == "ai_studio.class_notes":
                self.ed_class_notes.setText(str(value))
                self.ed_class_notes.setCursorPosition(0)
            elif key == "ai_studio.model":
                self.ed_model.setText("" if looks_like_api_key(str(value)) else str(value))
            elif key == "ai_studio.privacy_banner_dismissed":
                self.privacy_banner.setVisible(not bool(value))
            self._refresh_provider_badges()
        finally:
            self._applying_setting = False

    def set_output_dir(self, path: Optional[Path]) -> None:
        self._output_dir = path
        self._refresh_artifacts_summary()

    # -- Public Actions & Mode ----------------------------------------------------------

    def set_mode(self, mode: str) -> None:
        if mode not in ("build", "ask", "bridge"):
            mode = "build"
        self._mode = mode
        self.btn_mode_build.setChecked(mode == "build")
        self.btn_mode_ask.setChecked(mode == "ask")
        self.btn_bridge.setChecked(mode == "bridge")
        self._refresh_change_bar()

    def _on_bridge_mode_clicked(self) -> None:
        self.set_mode("bridge")
        self._insert_bridge_card(self.prompt_edit.toPlainText())

    def refresh_why_skills(self) -> None:
        text = self.prompt_edit.toPlainText().strip() or "Prepare a 50-minute lecture with slides"
        req = self._collect_request(text)
        sel = self._service.skill_selection(req)
        parts = []
        for a in sel.active:
            why = "; ".join(a.reasons) if a.reasons else "default skill"
            parts.append(f"• {a.name} — {why}")
        for sid, reason in sel.skipped:
            pkg = self._service.skills.get(sid)
            name = pkg.name if pkg else sid
            parts.append(f"• {name} (skipped: {reason})")
        self.lbl_why_skills.setText("\n".join(parts) if parts else "No extra skills match this request yet.")

    def set_preview_open(self, on: bool) -> None:
        self.preview_pane.setVisible(bool(on))
        if self.btn_toggle_preview.isChecked() != bool(on):
            self.btn_toggle_preview.blockSignals(True)
            self.btn_toggle_preview.setChecked(bool(on))
            self.btn_toggle_preview.blockSignals(False)
        if on:
            self._refresh_preview_default()

    def new_lesson(self) -> None:
        sess = _ChatSession(str(uuid.uuid4())[:8], f"{ai_labels.LESSONS_HEADING[:-1]} {len(self._chats) + 1}", fresh=True)
        self._chats.insert(0, sess)
        self._active_chat_idx = 0
        self.build_progress_card = None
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
        if self.options_popover.isVisible():
            self.options_popover.close()
            return
        self.back_requested.emit()

    def _dismiss_privacy(self) -> None:
        self.privacy_banner.hide()
        if self._on_dismiss_privacy_banner is not None:
            self._on_dismiss_privacy_banner()
        elif self._on_setting_changed is not None:
            self._on_setting_changed("ai_studio.privacy_banner_dismissed", True)

    def _use_suggestion(self, prompt: str) -> None:
        self.prompt_edit.setPlainText(prompt)
        if "Which ReplSlide features" in prompt:
            self.set_mode("ask")
        self.send_message()

    def _show_provider_popover(self) -> None:
        self._refresh_local_models()  # Ollama may have been started, or a model added, since last time
        self.provider_popover.popup_beside(self.btn_provider_pop, side="below")

    def _show_options_popover(self) -> None:
        self.options_popover.popup_beside(self.btn_send_mode_pop, side="below")

    def _open_skills(self) -> None:
        if self._on_open_skills is not None:
            self._on_open_skills()
        else:
            from ui.dialogs.skill_studio import SkillStudioDialog

            SkillStudioDialog(self._service.skills, parent=self).show()

    def _open_setup_guide(self) -> None:
        if self._on_open_setup_guide is not None:
            self._on_open_setup_guide()
        else:
            self.lbl_status.setText("Setup: choose Offline draft (default), Ollama, or connect an API key in Provider.")

    # -- Attachments & Request Construction ---------------------------------------------

    def _attach_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Attach teaching materials", "", FILE_DIALOG_FILTER)
        if paths:
            self.add_attachments(paths)

    def add_attachments(self, paths: list[str]) -> None:
        self._removed_files.difference_update(paths)
        for p in paths:
            if p not in self._attached:
                self._attached.append(p)
        self._rebuild_attach_chips()
        if self._attached:
            self.lbl_status.setText(f"{len(self._attached)} file(s) attached (read locally).")

    def _remove_attachment(self, path: str) -> None:
        self._attached = [p for p in self._attached if p != path]
        self._removed_files.add(path)
        self._rebuild_attach_chips()

    def _rebuild_attach_chips(self) -> None:
        while self.attach_bar.count():
            it = self.attach_bar.takeAt(0)
            if it.widget() is not None:
                it.widget().deleteLater()
        for p in self._attached:
            a = read_attachment(p)
            btn = QPushButton(f"{a.name} ×", self.attach_bar_widget)
            btn.setObjectName("ghostButton")
            btn.clicked.connect(lambda _c=False, path=p: self._remove_attachment(path))
            self.attach_bar.addWidget(btn)
        self.attach_bar_widget.setVisible(bool(self._attached))

    def _collect_request(self, prompt_text: str) -> StudioRequest:
        model = self.ed_model.text().strip()
        if looks_like_api_key(model):
            model = ""
        settings = StudioSettings(
            provider_id=str(self.cmb_provider.currentData() or "local_offline"),
            audience=self.ed_audience.text().strip() or "First-year university students",
            class_notes=self.ed_class_notes.text().strip(),
            learner_band=LearnerBand(str(self.cmb_band.currentData() or "novice")),
            teaching_mode=TeachingMode(str(self.cmb_mode.currentData() or "intuition_first")),
            duration_min=int(self.spn_duration.value()),
            technical_depth=str(self.cmb_depth.currentData() or self._settings.technical_depth),
            tone=str(self.cmb_tone.currentData() or self._settings.tone),
            interactivity_level=str(self.cmb_interactivity.currentData() or self._settings.interactivity_level),
            design_theme=str(self.cmb_theme.currentData() or self._settings.design_theme),
            presentation_style=str(self.cmb_style.currentData() or "auto"),
            model_id=model,
            endpoint=self._settings.endpoint,
            image_provider=self._settings.image_provider,
            image_fallback=self._settings.image_fallback,
            fallback_provider=self._settings.fallback_provider,
            allow_external_transmission=self.chk_external.isChecked(),
        )
        return StudioRequest(
            prompt=prompt_text,
            intent=IntentKind.COMPLETE_TEACHING_BUNDLE,
            settings=settings,
            attached_files=list(self._attached),
        )

    # -- Sending: Ask / Build / Bridge / Consent Gate -----------------------------------

    def _confirm_external(self, manifest, provider_id: str) -> Optional[ConsentToken]:
        if not self.chk_external.isChecked():
            self.lbl_status.setText("Sending to online AI is off — enable it under Provider first.")
            return None
        local = _stays_here(manifest)
        files = ", ".join(manifest.file_names)
        about_files = (
            f"Text from these attached files can be sent: {files}. The files themselves are not."
            if files else "Nothing from your files is sent."
        )
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(
            "Confirm: send to the model on this computer" if local else "Confirm External AI Transmission"
        )
        box.setText(
            f"{manifest.summary}\n\nDestination: {manifest.destination_host}\n"
            + ("It runs on this computer; nothing leaves it.\n" if local else "")
            + f"Categories: {', '.join(manifest.data_categories)}\n"
            f"{about_files}\nUse Show Details to read the exact message.\nProceed?"
        )
        box.setDetailedText(shown_before_sending(manifest))
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            self.lbl_status.setText("Nothing was sent.")
            return None
        return ConsentToken(manifest.digest, provider_id, confirmed_by_user=True)

    def send_message(self) -> None:
        text = self.prompt_edit.toPlainText().strip()
        if not text:
            self.lbl_status.setText("Type a teaching request first.")
            return
        if self._busy():
            return
        if self._mode == "bridge":  # sends nothing: the teacher copies the request into a chatbot
            self._take_prompt(text)
            self._insert_bridge_card(text)
            return
        if self._changing():
            self._send_change(text)
            return
        req = self._collect_request(text)
        provider = self._service.get_provider(req)
        token: Optional[ConsentToken] = None
        if provider.requires_network:
            manifest = (
                self._service.advisor_manifest(req, text)
                if self._mode == "ask"
                else self._service.prepare_transmission_manifest(req)
            )
            token = self._confirm_external(manifest, provider.provider_id)
            if token is None:
                return

        self._take_prompt(text)
        sess = self._current_chat()

        if self._mode == "ask":
            self._set_busy(True, "Asking advisor…")
            self._run_async(
                lambda: self._service.ask_ai(req, text, consent_token=token),
                self._on_ask_done,
            )
            return

        self._build(req, token)

    def _build(self, req: StudioRequest, token: Optional[ConsentToken]) -> None:
        self._replacing = bool(self._service.state.built_files)
        self._last_build_request = req
        self._set_busy(True, "Planning, gathering research & building artifacts…")
        self._current_chat().messages.append(_ChatMessage("progress", "Build progress", ""))
        self._render_thread()
        self._start_build_worker(req, token, stage=None)

    def _offer_build_fallback(self, err: str) -> None:
        """The service failed: offer the teacher's fallback, which asks before sending too."""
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
        self._build(alt, token)

    def _start_build_worker(
        self,
        req: StudioRequest,
        token: Optional[ConsentToken],
        *,
        stage: Optional[str] = None,
    ) -> None:
        thread = QThread(self)
        worker = _BuildWorker(self._service, req, self._output_dir, token, stage=stage)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.stage_changed.connect(self._on_stage_changed)
        worker.finished.connect(self._on_build_finished)
        worker.finished.connect(thread.quit)
        self._worker_thread = thread
        self._worker = worker
        self._threads = [(t, w) for (t, w) in self._threads if not t.isFinished()]
        self._threads.append((thread, worker))
        thread.start()

    def _on_stage_changed(self, stage_key: str, status: str, message: str) -> None:
        if self.build_progress_card is not None:
            self.build_progress_card.set_stage(stage_key, status, message)

    def retry_stage(self, stage_key: str) -> None:
        if self._busy():
            return
        req = self._service.state.request or self._collect_request(
            self.prompt_edit.toPlainText().strip() or "Prepare a 50-minute introductory lecture"
        )
        provider = self._service.get_provider(req)
        token: Optional[ConsentToken] = None
        if provider.requires_network and stage_key in ("build", "research"):
            manifest = self._service.prepare_transmission_manifest(req)
            token = self._confirm_external(manifest, provider.provider_id)
            if token is None:
                return
        self._set_busy(True, f"Retrying {stage_key}…")
        self._start_build_worker(req, token, stage=stage_key)

    def _inspect_stage(self, stage_key: str) -> None:
        st = self._service.state
        if stage_key == "plan" and st.plan is not None:
            self._show_artifact_preview("Stage 1 · Plan", json.dumps(st.plan.to_dict(), indent=2))
        elif stage_key == "research":
            data = {
                "sources": [s.to_dict() for s in st.sources],
                "claims": [c.to_dict() for c in st.claims],
            }
            self._show_artifact_preview("Stage 2 · Research", json.dumps(data, indent=2))
        elif stage_key == "build":
            self._show_artifact_preview("Stage 3 · Build", self._build_preview_summary() or "No artifacts built yet.")
        elif stage_key == "validate" and st.validation is not None:
            self._show_artifact_preview("Stage 4 · Validate", json.dumps(st.validation.to_dict(), indent=2))
        else:
            self._show_artifact_preview(f"Stage · {stage_key.title()}", "No data recorded for this stage yet.")

    def _on_ask_done(self, result, err: str) -> None:
        self._set_busy(False, "Ready.")
        sess = self._current_chat()
        if err or result is None:
            sess.messages.append(_ChatMessage("assistant", "Advisor error", err or "Request failed."))
        else:
            advice, who = result
            lines = [f"• {cap.name}: {why}" for cap, why in advice]
            cmds = [(cap.name, why, cap.command_id) for cap, why in advice]
            sess.messages.append(
                _ChatMessage("assistant", f"ReplSlide features ({who})", "\n".join(lines) or "No matching tools found.", command_items=cmds)
            )
        self._render_thread()

    def _on_build_finished(self, _state, err: str) -> None:
        self._worker_thread = None
        self._worker = None
        self._set_busy(False, "AI Studio artifacts built." if not err else f"Build failed: {err}")
        sess = self._current_chat()
        if err:
            sess.messages.append(_ChatMessage("assistant", "Build stopped with error (partial artifacts kept)", err))
        else:
            st = self._service.state
            plan_txt = json.dumps(st.plan.to_dict(), indent=2) if st.plan else ""
            sess.messages.append(_ChatMessage("step", "Step 1 · Plan", "Outline, objectives & slides structured.", plan_txt))
            src_cnt = len(st.sources)
            sess.messages.append(
                _ChatMessage("step", "Step 2 · Research", f"{src_cnt} source record(s), {len(st.claims)} claim(s) logged.", json.dumps([s.to_dict() for s in st.sources], indent=2))
            )
            built_lines = [f"{k}: {v}" for k, v in st.built_files.items()]
            detail = self._build_preview_summary()
            sess.messages.append(
                _ChatMessage("artifact", f"Built {len(st.built_files)} teaching artifact(s)", "\n".join(built_lines) or "Generated lesson artifacts.", detail, artifact_key="summary")
            )
            if st.validation:
                s_txt, c_txt, _ok = format_validation_badges(st.validation)
                sess.messages.append(
                    _ChatMessage("step", "Step 4 · Validate", f"{s_txt}  ·  {c_txt}", json.dumps(st.validation.to_dict(), indent=2))
                )
            sess.fresh = False  # the next message can change what was just built
            if self._replacing and self._service.undo_mark():
                view = ChangeView(
                    title=ai_labels.CHANGE_REPLACED, changes=[ai_labels.CHANGE_REPLACED_LINE],
                    finished=True, mark=self._service.undo_mark(),
                )
                sess.messages.append(_ChatMessage("change", view.title, "", change=view))
        self._replacing = False
        self._refresh_artifacts_summary()
        self._refresh_preview_default()
        self._render_thread()
        if err:
            self._offer_build_fallback(err)

    def wait_for_workers(self, timeout_ms: int = 3000) -> None:
        """Stop/wait on any background QThreads cleanly before window teardown."""
        if self._worker is not None:
            self._worker.cancel()
        self._stop_change.set()
        wt = self._worker_thread
        if wt is not None:
            try:
                wt.quit()
                wt.wait(timeout_ms)
            except RuntimeError:
                pass
            self._worker_thread = None
        for t, _w in list(self._threads):
            try:
                t.quit()
                t.wait(timeout_ms)
            except RuntimeError:
                pass
        self._threads = []

    def _cancel_build(self) -> None:
        if self._running is not None:
            self._stop_running()
        elif self._worker is not None:
            self._worker.cancel()
            self.lbl_status.setText("Cancelling build…")

    def _insert_bridge_card(self, prompt_text: str) -> None:
        """Offer the request to copy. Without a lesson there is nothing to ask for, so no card is made."""
        prompt_text = prompt_text.strip()
        if not prompt_text:
            self.lbl_status.setText(ai_labels.BRIDGE_DESCRIBE_FIRST)
            self.prompt_edit.setFocus()
            return
        changing = self._changing()
        if changing:
            request = self._service.change_request(self._collect_request(prompt_text).settings, self._attached, self._removed_files)
            bridge_txt = self._service.change_prompt(prompt_text, request)
        else:
            bridge_txt = self._service.bridge_prompt(self._collect_request(prompt_text))
        sess = self._current_chat()
        # Only one active Bridge card per lesson: collapse older ones (R2-3)
        for m in sess.messages:
            if m.role == "bridge":
                m.collapsed = True
        sess.messages.append(
            _ChatMessage("bridge", ai_labels.BRIDGE_TITLE, prompt_text, bridge_txt, collapsed=False, for_change=changing)
        )
        self._render_thread()

    def _expand_bridge_message(self, target_msg: _ChatMessage) -> None:
        sess = self._current_chat()
        for m in sess.messages:
            if m.role == "bridge":
                m.collapsed = m is not target_msg
        self._render_thread()

    def _build_from_bridge(self, reply: str, prompt_text: str) -> None:
        if not reply:
            self.lbl_status.setText("Paste the chatbot reply inside the Bridge card first.")
            return
        if self._busy():
            return
        found, why, fix = self._service.check_pasted(reply)
        msg = self._open_bridge_message()
        if msg is not None:
            msg.reply, msg.why, msg.fix = reply, why, fix
        if why:
            self.lbl_status.setText(why)
            self._render_thread()
            return
        req = self._collect_request(prompt_text or "Lesson from Bridge reply")
        self._current_chat().messages.append(_ChatMessage("step", ai_labels.PASTE_FOUND, found))
        self._render_thread()
        self._replacing = bool(self._service.state.built_files)
        self._last_build_request = None  # a pasted reply has no service to fall back from
        self._building = True
        self._set_busy(True, f"{found} Building from the pasted reply (nothing is sent)…")

        def job():
            self._service.create_plan(req)
            self._service.gather_research(req)
            return self._service.build_artifacts(output_dir=self._output_dir, bridge_reply=reply)

        self._run_async(job, self._on_bridge_built)

    def _on_bridge_built(self, state, err: str) -> None:
        self._building = False
        self._on_build_finished(state, err)

    def _open_bridge_message(self) -> Optional[_ChatMessage]:
        return next((m for m in reversed(self._current_chat().messages) if m.role == "bridge" and not m.collapsed), None)

    def _use_reply(self, msg: _ChatMessage, reply: str) -> None:
        if msg.for_change:
            self._change_from_reply(msg, reply)
        else:
            self._build_from_bridge(reply, msg.body)

    def _change_from_reply(self, msg: _ChatMessage, reply: str) -> None:
        if not reply:
            self.lbl_status.setText("Paste the chatbot reply inside the Bridge card first.")
            return
        if self._busy():
            return
        msg.reply = reply
        _found, why, fix = self._service.check_pasted(reply)
        msg.why, msg.fix = why, fix
        if why:
            self.lbl_status.setText(why)
            self._render_thread()
            return
        view = ChangeView(request=msg.body, stoppable=False)
        self._current_chat().messages.append(_ChatMessage("change", "Change", msg.body, change=view))
        self._running = view
        self._set_busy(True, "Changing the lesson from the pasted reply (nothing is sent)…")
        self._render_thread()
        instruction = msg.body
        self._run_async(lambda: self._service.apply_pasted_change(reply, instruction), self._on_change_done)

    # -- Changing the lesson that is there ------------------------------------------------

    def _busy(self) -> bool:
        return self._worker_thread is not None or self._running is not None or self._building

    def _changing(self) -> bool:
        """Does the next message change the lesson that is there, rather than make a new one?"""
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
        self.prompt_edit.setPlaceholderText(ai_labels.CHANGE_PLACEHOLDER if on else self._prompt_hint)
        self.why_skills_box.setVisible(not on)
        self.lbl_mode_description.setText(
            ai_labels.CHANGE_DESCRIPTION if on and self._mode == "build" else ai_labels.MODE_DESCRIPTIONS[self._mode]
        )

    def _start_fresh(self) -> None:
        self._current_chat().fresh = True
        self._refresh_change_bar()
        self.prompt_edit.setFocus()

    def _take_prompt(self, text: str) -> None:
        """Move what was typed out of the box and into the chat."""
        self.prompt_edit.clear()
        sess = self._current_chat()
        if sess.title.startswith("New lesson") or sess.title.startswith("Lesson "):
            sess.title = text[:34] + ("…" if len(text) > 34 else "")
            self._refresh_chats_list()
        sess.messages.append(_ChatMessage("user", "You", text))
        self._render_thread()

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
            self.lbl_status.setText(str(exc))
            return
        self._take_prompt(text)
        view = ChangeView(request=text)
        self._current_chat().messages.append(_ChatMessage("change", "Change", text, change=view))
        self._running = view
        stop = self._stop_change = threading.Event()
        slow = f" {ai_labels.LOCAL_SLOW}" if provider.provider_id == "ollama_local" else ""
        self._set_busy(True, f"Changing the lesson…{slow}")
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
        self.lbl_status.setText(ai_labels.CHANGE_STOPPING)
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
        self._set_busy(False, view.title)
        self._refresh_artifacts_summary()
        self._refresh_preview_default()
        self._render_thread()

    def _undo(self, view: ChangeView) -> None:
        if self._busy():
            return
        try:
            self._service.undo_change()
        except (AppError, OSError) as exc:
            self.lbl_status.setText(str(exc))
            return
        view.mark, view.note = "", ai_labels.CHANGE_UNDONE
        self.lbl_status.setText(ai_labels.CHANGE_UNDONE)
        self._refresh_artifacts_summary()
        self._refresh_preview_default()
        self._render_thread()

    # -- A model on this computer, and the teacher's own assistant -----------------------

    def _refresh_local_models(self) -> None:
        local = str(self.cmb_provider.currentData()) == "ollama_local"
        self.local_row.setVisible(local)
        if not local:
            return
        self.lbl_local_note.setText(ai_labels.LOCAL_LOOKING)
        endpoint = self._settings.endpoint
        self._run_async(lambda: self._service.local_models(endpoint), self._on_local_models)

    def _on_local_models(self, models, err: str) -> None:
        self.cmb_local.clear()
        if err or models is None:
            self.lbl_local_note.setText(f"{err} {ai_labels.LOCAL_NOT_RUNNING}".strip())
            return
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
            self.lbl_status.setText(ai_labels.ASSISTANT_NO_FOLDER)
            return
        self.provider_popover.close()
        AssistantDialog(folder, parent=self).exec()

    def _run_async(self, fn: Callable[[], object], done: Callable[[Any, str], None]) -> None:
        self._threads = [(t, w) for (t, w) in self._threads if not t.isFinished()]
        thread = QThread(self)
        worker = _CallWorker(fn)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(_Relay(done, self).deliver)
        worker.finished.connect(thread.quit)
        self._threads.append((thread, worker))
        thread.start()

    # -- Keys & Provider Testing --------------------------------------------------------

    def _save_api_key(self) -> None:
        pid = str(self.cmb_provider.currentData())
        store_key = API_KEY_NAMES.get(pid)
        if not store_key:
            self.lbl_status.setText(f"'{pid}' does not need an API key.")
            return
        secret = self.ed_api_key.text().strip()
        if not secret:
            return
        if self._on_store_secret is not None:
            self._on_store_secret(store_key, secret)
        else:
            self._service._secrets.set_secret(store_key, secret)
        self.ed_api_key.clear()
        self.lbl_status.setText(f"Saved key under '{store_key}' in Windows Credential Manager.")
        self._refresh_provider_badges()

    def _remove_key(self) -> None:
        pid = str(self.cmb_provider.currentData())
        name = self._service.remove_api_key(pid)
        self.lbl_status.setText(f"Removed key '{name}'." if name else f"No key saved for {pid}.")
        self._refresh_provider_badges()

    def _test_connection(self) -> None:
        req = self._collect_request("connection check")
        provider = self._service.get_provider(req)
        token = None
        if provider.requires_network:
            ok, msg = provider.health_check()
            if not ok:
                self.lbl_status.setText(msg)
                return
            token = self._confirm_external(self._service.test_manifest(req), provider.provider_id)
            if token is None:
                return
        self._set_busy(True, "Testing connection…")
        self._run_async(lambda: self._service.test_provider(req, consent_token=token), self._on_tested)

    def _on_tested(self, report, err: str) -> None:
        self._set_busy(False, "Ready.")
        if err or report is None:
            self.lbl_status.setText(f"Connection test failed: {err}")
        else:
            self.lbl_status.setText(str(report.get("message", "Tested.")))

    # -- Preview Pane Actions -----------------------------------------------------------

    def _show_artifact_preview(self, title: str, content: str) -> None:
        self.lbl_preview_title.setText(title)
        self.preview_text.setPlainText(content)
        self.set_preview_open(True)

    def _build_preview_summary(self) -> str:
        st = self._service.state
        parts: list[str] = []
        if st.lesson_plan is not None:
            parts.append(f"Lesson: {st.lesson_plan.title}\n")
        if st.deck_spec_dict:
            parts.append("Slides:")
            for i, s in enumerate(st.deck_spec_dict.get("slides", []), start=1):
                parts.append(f"  {i}. [{s.get('layout')}] {s.get('title')}")
        if st.code_artifacts:
            parts.append(f"\nCode artifacts: {len(st.code_artifacts)}")
        if st.built_files:
            parts.append("\nFiles:")
            for k, v in st.built_files.items():
                parts.append(f"  {k}: {v}")
        return "\n".join(parts)

    def _toggle_content_approval(self) -> None:
        rep = self._service.state.validation
        new_val = not bool(rep and rep.content_approved)
        self._service.approve_content(new_val)
        self._refresh_preview_default()

    def _on_artifact_selected(self, row: int) -> None:
        if row < 0:
            return
        item = self.artifact_list.item(row)
        if item is None:
            return
        key = str(item.data(Qt.ItemDataRole.UserRole) or "")
        text = self._artifact_previews.get(key)
        if text is not None:
            self.lbl_preview_title.setText(f"{ai_labels.ARTIFACT_INSPECTOR_TITLE} · {key}")
            self.preview_text.setPlainText(text)

    def _refresh_preview_default(self) -> None:
        st = self._service.state
        s_txt, c_txt, approved = format_validation_badges(st.validation)
        self.lbl_badge_structure.setText(s_txt)
        self.lbl_badge_content.setText(c_txt)
        self.btn_approve_content.setText(ai_labels.REVOKE_APPROVAL_LABEL if approved else ai_labels.APPROVE_CONTENT_LABEL)

        # Populate per-artifact inspector list with dedicated preview text (R2-6)
        self._artifact_previews.clear()
        self.artifact_list.blockSignals(True)
        self.artifact_list.clear()
        for key, path_str in st.built_files.items():
            p = Path(path_str)
            status = "Ready" if p.is_file() else "Missing"
            item = QListWidgetItem(f"{key} · {p.name} ({status})")
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.artifact_list.addItem(item)
            if key == "pptx" and st.deck_spec_dict:
                lines = [f"Deck: {p.name}", "Slides:"]
                for i, s in enumerate(st.deck_spec_dict.get("slides", []), start=1):
                    lines.append(f"  {i}. [{s.get('layout')}] {s.get('title')}")
                self._artifact_previews[key] = "\n".join(lines)
            elif p.is_file() and p.suffix.lower() in {".md", ".txt", ".json", ".py", ".c", ".cpp", ".h", ".js", ".java"}:
                try:
                    self._artifact_previews[key] = p.read_text(encoding="utf-8", errors="replace")[:4000]
                except OSError:
                    self._artifact_previews[key] = f"File: {p}"
            else:
                self._artifact_previews[key] = f"Artifact '{key}'\nPath: {p}\nStatus: {status}"
        self.artifact_list.blockSignals(False)

        summary = self._build_preview_summary()
        if summary and not self.preview_text.toPlainText().strip():
            self.preview_text.setPlainText(summary)
        self.btn_attach_deck.setEnabled(bool(st.built_files.get("pptx")) and self._on_attach_pptx is not None)
        self.btn_export_wb.setEnabled(bool(st.diagrams) and self._on_export_whiteboard is not None)
        self.btn_start_poll.setEnabled(bool(st.lesson_plan and st.lesson_plan.polls) and self._on_start_poll is not None)
        self.btn_open_complexity.setEnabled(bool(st.code_artifacts) and self._on_open_complexity is not None)
        self.btn_open_packager.setEnabled(bool(st.lesson_plan) and self._on_open_packager is not None)

    def _refresh_artifacts_summary(self) -> None:
        built = self._service.state.built_files
        if built:
            names = ", ".join(Path(str(v)).name for v in list(built.values())[:4])
            self.lbl_recent_artifacts.setText(f"Recent artifacts: {names}")
            self.recent_artifacts_box.show()
        else:
            self.recent_artifacts_box.hide()

    def _attach_deck(self) -> None:
        pptx_str = self._service.state.built_files.get("pptx")
        if pptx_str and self._on_attach_pptx is not None:
            self._on_attach_pptx(Path(pptx_str))
            self.lbl_status.setText(f"Attached deck: {Path(pptx_str).name}")

    def _push_whiteboard(self) -> None:
        if self._service.state.diagrams and self._on_export_whiteboard is not None:
            out = self._on_export_whiteboard(self._service.state.diagrams[0], True)
            self.lbl_status.setText(f"Whiteboard diagram written: {out.name}")

    def _start_poll(self) -> None:
        lp = self._service.state.lesson_plan
        if lp and lp.polls and self._on_start_poll is not None:
            self._on_start_poll(lp.polls[0])
            self.lbl_status.setText("Started Classroom Share poll.")

    def _open_complexity(self) -> None:
        spec = build_complexity_study_spec(self._service.state.code_artifacts)
        if spec is not None and self._on_open_complexity is not None:
            self._on_open_complexity(spec)

    def _open_packager(self) -> None:
        lp = self._service.state.lesson_plan
        if lp is None or self._on_open_packager is None:
            return
        from domain.ai_studio.deck_spec import DeckSpec

        dspec = DeckSpec.from_dict(self._service.state.deck_spec_dict) if self._service.state.deck_spec_dict else None
        pptx_str = self._service.state.built_files.get("pptx")
        opts = build_lesson_package_options(
            lesson=lp, deck_spec=dspec, deck_path=Path(pptx_str) if pptx_str else None,
            code_artifacts=self._service.state.code_artifacts, notes_markdown="",
        )
        self._on_open_packager(opts)

    # -- Thread & Sidebar Rendering -----------------------------------------------------

    def _current_chat(self) -> _ChatSession:
        return self._chats[self._active_chat_idx]

    def _set_busy(self, busy: bool, message: str) -> None:
        self.progress.setVisible(busy)
        self.lbl_status.set_shimmering(bool(busy))
        stoppable = self._worker is not None or (self._running is not None and self._running.stoppable)
        self.btn_stop.setVisible(busy and stoppable)
        self.btn_send.setEnabled(not busy)
        self.lbl_status.setText(message)

    def _refresh_provider_badges(self) -> None:
        from application.ai_studio.provider_status import ProviderStatusSummary, describe_provider_status

        req = self._collect_request("")
        summary = self._service.provider_status(req)
        if not isinstance(summary, ProviderStatusSummary):
            summary = describe_provider_status(req.settings, has_api_key=False)
        short = summary.selected_provider.split(" (")[0]
        self.btn_provider_pop.setText(short)
        self.header_provider_status.set_status(summary)
        self.sidebar_provider_status.set_status(summary)
        self.popover_provider_status.set_status(summary)
        band = str(self.cmb_band.currentData() or "novice")
        mins = int(self.spn_duration.value())
        self.lbl_setting_chips.setText(f"{band} · {mins}m")
        self._refresh_change_bar()

    def _refresh_chats_list(self) -> None:
        q = self.ed_search_chats.text().strip().lower()
        self.list_chats.blockSignals(True)
        self.list_chats.clear()
        ordered = sorted(self._chats, key=lambda c: (not c.pinned,))
        self._chats = ordered
        active_id = self._chats[self._active_chat_idx].chat_id if self._chats else ""
        sel_row = 0
        for i, c in enumerate(self._chats):
            if q and q not in c.title.lower() and not any(q in m.body.lower() for m in c.messages):
                continue
            prefix = "★ " if c.pinned else ""
            item = QListWidgetItem(prefix + c.title)
            item.setData(Qt.ItemDataRole.UserRole, c.chat_id)
            self.list_chats.addItem(item)
            if c.chat_id == active_id:
                sel_row = self.list_chats.count() - 1
        if self.list_chats.count():
            self.list_chats.setCurrentRow(sel_row)
        self.list_chats.blockSignals(False)

    def _on_chat_selected(self, row: int) -> None:
        if row < 0:
            return
        item = self.list_chats.item(row)
        if item is None:
            return
        cid = item.data(Qt.ItemDataRole.UserRole)
        for idx, c in enumerate(self._chats):
            if c.chat_id == cid:
                self._active_chat_idx = idx
                break
        self._render_thread()

    def _toggle_pin_current_chat(self) -> None:
        c = self._current_chat()
        c.pinned = not c.pinned
        self._refresh_chats_list()

    def _render_thread(self) -> None:
        while self.thread_items_layout.count():
            it = self.thread_items_layout.takeAt(0)
            if it.widget() is not None:
                it.widget().deleteLater()
        sess = self._current_chat()
        has_msgs = bool(sess.messages)
        self._place_composer(in_hero=not has_msgs)
        self.empty_state.setVisible(not has_msgs)
        self.thread_items_container.setVisible(has_msgs)
        self.build_progress_card = None
        stage_runs = self._service.state.extra.get("stage_runs") or {}
        for msg in sess.messages:
            if msg.role == "progress":
                pcard = _BuildProgressCard(parent=self.thread_items_container)
                pcard.sync_from_state(stage_runs)
                pcard.inspect_requested.connect(self._inspect_stage)
                pcard.retry_requested.connect(self.retry_stage)
                self.build_progress_card = pcard
                self.thread_items_layout.addWidget(pcard)
            elif msg.role in ("step", "artifact"):
                card = _CollapsibleCard(msg, parent=self.thread_items_container)
                card.preview_requested.connect(self._show_artifact_preview)
                self.thread_items_layout.addWidget(card)
            elif msg.role == "change" and msg.change is not None:
                view = msg.change
                ccard = ChangeCard(
                    view,
                    can_undo=bool(view.mark) and not self._busy() and view.mark == self._service.undo_mark(),
                    can_open=self._on_run_command is not None,
                    parent=self.thread_items_container,
                )
                ccard.stop_requested.connect(self._stop_running)
                ccard.undo_requested.connect(lambda v=view: self._undo(v))
                if self._on_run_command is not None:
                    ccard.open_requested.connect(self._on_run_command)
                self.thread_items_layout.addWidget(ccard)
            elif msg.role == "bridge":
                bcard = _BridgeCard(
                    msg.detail,
                    self.lbl_status.setText,
                    collapsed=msg.collapsed,
                    reply=msg.reply,
                    why=msg.why,
                    fix=msg.fix,
                    on_reply=lambda text, m=msg: setattr(m, "reply", text),
                    for_change=msg.for_change,
                    parent=self.thread_items_container,
                )
                bcard.build_requested.connect(lambda r, m=msg: self._use_reply(m, r))
                bcard.expand_requested.connect(lambda m=msg: self._expand_bridge_message(m))
                self.thread_items_layout.addWidget(bcard)
            else:
                card = QFrame(self.thread_items_container)
                card.setObjectName("ribbonCard" if msg.role == "user" else "toolbarStrip")
                cl = QVBoxLayout(card)
                cl.setContentsMargins(12, 8, 12, 8)
                cl.setSpacing(4)
                hdr = QLabel(msg.title, card)
                hdr.setObjectName("crumbSection")
                cl.addWidget(hdr)
                body = QLabel(card)
                body.setTextFormat(Qt.TextFormat.PlainText)  # what a model says is never markup
                body.setText(msg.body)
                body.setWordWrap(True)
                body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                cl.addWidget(body)
                for name, _why, cmd_id in msg.command_items:
                    if cmd_id and self._on_run_command is not None:
                        b = QPushButton(f"Open {name}", card)
                        b.setObjectName("ghostButton")
                        b.clicked.connect(lambda _c=False, cid=cmd_id: self._on_run_command(cid))
                        cl.addWidget(b)
                self.thread_items_layout.addWidget(card)
        self._refresh_change_bar()
        self.thread_scroll.verticalScrollBar().setValue(self.thread_scroll.verticalScrollBar().maximum())
