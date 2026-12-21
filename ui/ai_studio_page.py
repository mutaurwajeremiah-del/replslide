"""Full-window ReplSlide AI Studio chat workspace (Slice G, spec 2.10, W27-W35)."""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt, QThread, QUrl, Signal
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
from application.ai_studio.consent import ConsentToken
from application.ai_studio.service import API_KEY_NAMES, AIStudioService
from domain.ai_studio.models import (
    IntentKind,
    LearnerBand,
    StudioRequest,
    StudioSettings,
    TeachingMode,
    looks_like_api_key,
)
from ui import chrome
from ui.dialogs.ai_studio_dialog import (
    PROVIDER_LABELS,
    STYLE_CHOICES,
    _BuildWorker,
    _CallWorker,
)
from ui.widgets.shared_chrome import StudioPopover


SUGGESTION_PROMPTS = (
    ("Eigenvalues (50-min lecture)", "Prepare a 50-minute introductory lecture on eigenvalues with worked examples"),
    ("Sorting Lab (Bubble vs Quick)", "Design a C/Python sorting algorithms lab comparing O(n²) and O(n log n) with Complexity Studio"),
    ("Binary Search Socratic Guide", "Build a Socratic tutorial on binary search invariants and edge cases"),
    ("Recursion Visual Deck", "Create slides and whiteboard diagrams explaining recursion trees and stack frames"),
    ("Ask ReplSlide Features", "Which ReplSlide features should I use for an interactive algorithms demo?"),
)


@dataclass
class _ChatMessage:
    role: str  # "user" | "assistant" | "step" | "artifact" | "bridge"
    title: str
    body: str
    detail: str = ""
    artifact_key: str = ""
    command_items: list[tuple[str, str, str]] = field(default_factory=list)


@dataclass
class _ChatSession:
    chat_id: str
    title: str
    pinned: bool = False
    messages: list[_ChatMessage] = field(default_factory=list)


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


class _BridgeCard(QFrame):
    """Inline Free-Account Chatbot Bridge card (copy prompt -> open chatbot -> paste reply -> build)."""

    build_requested = Signal(str)

    def __init__(self, prompt_text: str, on_status: Callable[[str], None], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("ribbonCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        hdr = QLabel("Free Account Bridge — copy prompt, ask any web chatbot, paste JSON reply below", self)
        hdr.setObjectName("crumbSection")
        hdr.setWordWrap(True)
        lay.addWidget(hdr)

        row = QHBoxLayout()
        self.btn_copy = QPushButton("1. Copy Prompt", self)
        self.btn_copy.clicked.connect(
            lambda: (
                QGuiApplication.clipboard().setText(prompt_text),
                on_status("Bridge prompt copied to clipboard."),
            )
        )
        row.addWidget(self.btn_copy)
        for name, url in CHATBOTS.items():
            b = QPushButton(f"Open {name}", self)
            b.setObjectName("ghostButton")
            b.clicked.connect(lambda _c=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        self.ed_prompt = QPlainTextEdit(self)
        self.ed_prompt.setReadOnly(True)
        self.ed_prompt.setPlainText(prompt_text)
        self.ed_prompt.setMaximumHeight(96)
        lay.addWidget(self.ed_prompt)

        self.ed_reply = QPlainTextEdit(self)
        self.ed_reply.setPlaceholderText('Paste the chatbot JSON reply here (e.g. {"schema": 1, ...})')
        self.ed_reply.setMaximumHeight(110)
        lay.addWidget(self.ed_reply)

        self.btn_build = QPushButton("Build From Pasted Reply", self)
        self.btn_build.setObjectName("primaryButton")
        self.btn_build.clicked.connect(lambda: self.build_requested.emit(self.ed_reply.toPlainText().strip()))
        lay.addWidget(self.btn_build)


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


class AIStudioPage(QWidget):
    """Full-window Claude-style AI Studio workspace embedded in MainWindow.pages."""

    back_requested = Signal()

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
        self._mode = "build"  # "ask" | "build"
        self._worker_thread: Optional[QThread] = None
        self._worker: Optional[_BuildWorker] = None
        self._threads: list[tuple[QThread, _CallWorker]] = []
        self._chats: list[_ChatSession] = [_ChatSession(str(uuid.uuid4())[:8], "New lesson", messages=[])]
        self._active_chat_idx = 0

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

        self.btn_toggle_sidebar = chrome.tool_button(top, icon="layout-grid", tip="Toggle chats sidebar")
        self.btn_toggle_sidebar.setAccessibleName("Toggle AI Studio sidebar")
        self.btn_toggle_sidebar.clicked.connect(lambda: self.sidebar.setVisible(not self.sidebar.isVisible()))
        tl.addWidget(self.btn_toggle_sidebar)

        title = QLabel("AI Studio", top)
        title.setObjectName("crumbSection")
        tl.addWidget(title)

        from ui.motion import ShimmerLabel

        self.lbl_status = ShimmerLabel("Ready — offline draft mode (zero network sent without confirmation).", top)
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

        self.btn_toggle_preview = QPushButton("Artifacts Preview", top)
        self.btn_toggle_preview.setObjectName("outlineButton")
        self.btn_toggle_preview.setCheckable(True)
        self.btn_toggle_preview.toggled.connect(self.set_preview_open)
        tl.addWidget(self.btn_toggle_preview)
        root.addWidget(top)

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

    # -- Left Sidebar -------------------------------------------------------------------

    def _build_sidebar(self) -> None:
        sb = QFrame(self)
        sb.setObjectName("toolbarStrip")
        sb.setMinimumWidth(220)
        sb.setMaximumWidth(300)
        lay = QVBoxLayout(sb)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        self.btn_new_chat = QPushButton("+ New chat", sb)
        self.btn_new_chat.setObjectName("primaryButton")
        self.btn_new_chat.clicked.connect(self.new_chat)
        lay.addWidget(self.btn_new_chat)

        self.ed_search_chats = QLineEdit(sb)
        self.ed_search_chats.setPlaceholderText("Search chats…")
        self.ed_search_chats.setAccessibleName("Search AI Studio chats")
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

        lbl_chats = QLabel("Pinned & Recents", sb)
        lbl_chats.setObjectName("captionLabel")
        lay.addWidget(lbl_chats)

        self.list_chats = QListWidget(sb)
        self.list_chats.setAccessibleName("Pinned and recent chats")
        self.list_chats.currentRowChanged.connect(self._on_chat_selected)
        lay.addWidget(self.list_chats, 1)

        self.btn_pin_chat = QPushButton("Pin / Unpin chat", sb)
        self.btn_pin_chat.setObjectName("ghostButton")
        self.btn_pin_chat.clicked.connect(self._toggle_pin_current_chat)
        lay.addWidget(self.btn_pin_chat)

        self.btn_provider_status = QPushButton("Provider: Offline draft", sb)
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
        col.setMaximumWidth(760)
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
        prompt_icons = ("book-open", "bar-chart-2", "code", "layers", "sparkles")
        self.suggestion_buttons: list[QPushButton] = []
        for idx, (label, prompt) in enumerate(SUGGESTION_PROMPTS):
            chip = QPushButton(label, chips_box)
            chip.setObjectName("aiPromptRow")
            chip.setToolTip(prompt)
            chrome.bind_icon(chip, prompt_icons[idx % len(prompt_icons)], size=15)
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
        self.prompt_edit.setPlaceholderText("Ask AI Studio or describe a lecture…")
        self.prompt_edit.setAccessibleName("AI Studio prompt")
        self.prompt_edit.setMinimumHeight(34)
        self.prompt_edit.setMaximumHeight(56)
        self.prompt_edit.submit_requested.connect(self.send_message)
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

        self.mode_bar = QWidget(col)
        mbl = QHBoxLayout(self.mode_bar)
        mbl.setContentsMargins(2, 0, 2, 0)
        mbl.setSpacing(10)

        pill = QFrame(self.mode_bar)
        pill.setObjectName("aiModePill")
        pl = QHBoxLayout(pill)
        pl.setContentsMargins(4, 3, 4, 3)
        pl.setSpacing(2)
        self.btn_mode_ask = QPushButton("Ask", pill)
        self.btn_mode_ask.setCheckable(True)
        self.btn_mode_ask.clicked.connect(lambda: self.set_mode("ask"))
        self.btn_mode_build = QPushButton("Build", pill)
        self.btn_mode_build.setCheckable(True)
        self.btn_mode_build.setChecked(True)
        self.btn_mode_build.clicked.connect(lambda: self.set_mode("build"))
        self.btn_bridge = QPushButton("Bridge", pill)
        self.btn_bridge.setToolTip("Use your free ChatGPT/Claude/Gemini account via copy-paste")
        self.btn_bridge.clicked.connect(self._insert_bridge_card)
        pl.addWidget(self.btn_mode_ask)
        pl.addWidget(self.btn_mode_build)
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

        self.bottom_composer_dock = QWidget(col)
        self.bottom_composer_layout = QVBoxLayout(self.bottom_composer_dock)
        self.bottom_composer_layout.setContentsMargins(0, 0, 0, 0)
        self.bottom_composer_layout.setSpacing(8)
        self.bottom_composer_dock.hide()
        cl.addWidget(self.bottom_composer_dock)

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

    # -- Right Resizable Artifact Preview Pane ------------------------------------------

    def _build_preview_pane(self) -> None:
        pane = QFrame(self)
        pane.setObjectName("toolbarStrip")
        pane.setMinimumWidth(280)
        pl = QVBoxLayout(pane)
        pl.setContentsMargins(10, 10, 10, 10)
        pl.setSpacing(8)

        ph = QHBoxLayout()
        self.lbl_preview_title = QLabel("Artifact Preview", pane)
        self.lbl_preview_title.setObjectName("crumbSection")
        ph.addWidget(self.lbl_preview_title, 1)
        btn_close = chrome.tool_button(pane, icon="x", tip="Hide preview")
        btn_close.clicked.connect(lambda: self.set_preview_open(False))
        ph.addWidget(btn_close)
        pl.addLayout(ph)

        self.preview_text = QPlainTextEdit(pane)
        self.preview_text.setReadOnly(True)
        self.preview_text.setPlaceholderText("Select an artifact card or build a lesson to inspect slides, code, diagrams, or validation.")
        pl.addWidget(self.preview_text, 1)

        actions = QVBoxLayout()
        actions.setSpacing(4)
        self.btn_attach_deck = QPushButton("Attach Generated Deck", pane)
        self.btn_attach_deck.clicked.connect(self._attach_deck)
        self.btn_export_wb = QPushButton("Export Diagram to Whiteboard", pane)
        self.btn_export_wb.clicked.connect(self._push_whiteboard)
        self.btn_start_poll = QPushButton("Start First Poll", pane)
        self.btn_start_poll.clicked.connect(self._start_poll)
        self.btn_open_complexity = QPushButton("Open Complexity Studio", pane)
        self.btn_open_complexity.clicked.connect(self._open_complexity)
        self.btn_open_packager = QPushButton("Open Lesson Packager", pane)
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

    # -- StudioPopovers (Provider & Keys / Teaching Options) ----------------------------

    def _build_popovers(self) -> None:
        self.provider_popover = StudioPopover(self)
        p_form = QFormLayout(self.provider_popover)
        p_form.setContentsMargins(12, 12, 12, 12)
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

        self.options_popover = StudioPopover(self)
        o_form = QFormLayout(self.options_popover)
        o_form.setContentsMargins(12, 12, 12, 12)
        self.ed_audience = QLineEdit(self._settings.audience, self.options_popover)
        self.ed_audience.editingFinished.connect(
            lambda: self._save_setting("ai_studio.audience", self.ed_audience.text().strip())
        )
        self.cmb_band = QComboBox(self.options_popover)
        for b in LearnerBand:
            self.cmb_band.addItem(b.value.capitalize(), b.value)
        self.cmb_band.setCurrentIndex(max(0, self.cmb_band.findData(self._settings.learner_band.value)))
        self.cmb_mode = QComboBox(self.options_popover)
        for m in TeachingMode:
            self.cmb_mode.addItem(m.value.replace("_", " ").capitalize(), m.value)
        self.cmb_mode.setCurrentIndex(max(0, self.cmb_mode.findData(self._settings.teaching_mode.value)))
        self.spn_duration = QSpinBox(self.options_popover)
        self.spn_duration.setRange(5, 240)
        self.spn_duration.setValue(self._settings.duration_min)
        self.cmb_style = QComboBox(self.options_popover)
        for k, label in STYLE_CHOICES:
            self.cmb_style.addItem(label, k)
        self.cmb_style.setCurrentIndex(max(0, self.cmb_style.findData(self._settings.presentation_style)))
        o_form.addRow("Audience:", self.ed_audience)
        o_form.addRow("Level:", self.cmb_band)
        o_form.addRow("Teaching style:", self.cmb_mode)
        o_form.addRow("Duration (min):", self.spn_duration)
        o_form.addRow("Deck style:", self.cmb_style)

    def _link_settings(self) -> None:
        links = (
            ("ai_studio.provider", self.cmb_provider),
            ("ai_studio.learner_band", self.cmb_band),
            ("ai_studio.teaching_mode", self.cmb_mode),
            ("ai_studio.presentation_style", self.cmb_style),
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
        self._mode = "ask" if mode == "ask" else "build"
        self.btn_mode_ask.setChecked(self._mode == "ask")
        self.btn_mode_build.setChecked(self._mode == "build")

    def set_preview_open(self, on: bool) -> None:
        self.preview_pane.setVisible(bool(on))
        if self.btn_toggle_preview.isChecked() != bool(on):
            self.btn_toggle_preview.blockSignals(True)
            self.btn_toggle_preview.setChecked(bool(on))
            self.btn_toggle_preview.blockSignals(False)
        if on:
            self._refresh_preview_default()

    def new_chat(self) -> None:
        sess = _ChatSession(str(uuid.uuid4())[:8], f"Lesson {len(self._chats) + 1}")
        self._chats.insert(0, sess)
        self._active_chat_idx = 0
        self._refresh_chats_list()
        self._render_thread()
        self.prompt_edit.setFocus()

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
        for p in paths:
            if p not in self._attached:
                self._attached.append(p)
        self._rebuild_attach_chips()
        if self._attached:
            self.lbl_status.setText(f"{len(self._attached)} file(s) attached (read locally).")

    def _remove_attachment(self, path: str) -> None:
        self._attached = [p for p in self._attached if p != path]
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
            learner_band=LearnerBand(str(self.cmb_band.currentData() or "novice")),
            teaching_mode=TeachingMode(str(self.cmb_mode.currentData() or "intuition_first")),
            duration_min=int(self.spn_duration.value()),
            design_theme=self._settings.design_theme,
            presentation_style=str(self.cmb_style.currentData() or "auto"),
            technical_depth=self._settings.technical_depth,
            tone=self._settings.tone,
            interactivity_level=self._settings.interactivity_level,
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
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Confirm External AI Transmission")
        box.setText(
            f"{manifest.summary}\n\nDestination: {manifest.destination_host}\n"
            f"Categories: {', '.join(manifest.data_categories)}\n"
            "No files are sent. Use Show Details to read the exact message.\nProceed?"
        )
        box.setDetailedText(manifest.preview or "(nothing beyond the categories listed)")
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
        if self._worker_thread is not None:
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

        self.prompt_edit.clear()
        sess = self._current_chat()
        if sess.title.startswith("New lesson") or sess.title.startswith("Lesson "):
            sess.title = text[:34] + ("…" if len(text) > 34 else "")
            self._refresh_chats_list()
        sess.messages.append(_ChatMessage("user", "You", text))
        self._render_thread()

        if self._mode == "ask":
            self._set_busy(True, "Asking advisor…")
            self._run_async(
                lambda: self._service.ask_ai(req, text, consent_token=token),
                self._on_ask_done,
            )
            return

        self._set_busy(True, "Planning, gathering research & building artifacts…")
        thread = QThread(self)
        worker = _BuildWorker(self._service, req, self._output_dir, token)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_build_finished)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        self._worker_thread = thread
        self._worker = worker
        self._threads = [(t, w) for (t, w) in self._threads if not t.isFinished()]
        self._threads.append((thread, worker))
        thread.start()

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
            sess.messages.append(_ChatMessage("assistant", "Build failed", err))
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
                v_ok = st.validation.valid if hasattr(st.validation, "valid") else True
                sess.messages.append(
                    _ChatMessage("step", "Step 4 · Validate", "Passed checks." if v_ok else "See validation findings.", json.dumps(st.validation.to_dict(), indent=2))
                )
            self._refresh_artifacts_summary()
            self._refresh_preview_default()
        self._render_thread()

    def wait_for_workers(self, timeout_ms: int = 3000) -> None:
        """Stop/wait on any background QThreads cleanly before window teardown."""
        if self._worker is not None:
            self._worker.cancel()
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
        if self._worker is not None:
            self._worker.cancel()
            self.lbl_status.setText("Cancelling build…")

    def _insert_bridge_card(self) -> None:
        prompt_text = self.prompt_edit.toPlainText().strip() or "Prepare a 50-minute introductory lecture on eigenvalues"
        req = self._collect_request(prompt_text)
        bridge_txt = self._service.bridge_prompt(req)
        sess = self._current_chat()
        sess.messages.append(_ChatMessage("bridge", "Free Account Bridge", prompt_text, bridge_txt))
        self._render_thread()

    def _build_from_bridge(self, reply: str, prompt_text: str) -> None:
        if not reply:
            self.lbl_status.setText("Paste the chatbot reply inside the Bridge card first.")
            return
        req = self._collect_request(prompt_text or "Lesson from Bridge reply")
        self._set_busy(True, "Building from pasted chatbot reply (offline)…")

        def job():
            self._service.create_plan(req)
            self._service.gather_research(req)
            return self._service.build_artifacts(output_dir=self._output_dir, bridge_reply=reply)

        def done(_res, err: str) -> None:
            self._on_build_finished(_res, err)

        self._run_async(job, done)

    def _run_async(self, fn: Callable[[], object], done: Callable[[Any, str], None]) -> None:
        self._threads = [(t, w) for (t, w) in self._threads if not t.isFinished()]
        thread = QThread(self)
        worker = _CallWorker(fn)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(done)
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

    def _remove_key(self) -> None:
        pid = str(self.cmb_provider.currentData())
        name = self._service.remove_api_key(pid)
        self.lbl_status.setText(f"Removed key '{name}'." if name else f"No key saved for {pid}.")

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

    def _refresh_preview_default(self) -> None:
        summary = self._build_preview_summary()
        if summary and not self.preview_text.toPlainText().strip():
            self.preview_text.setPlainText(summary)
        st = self._service.state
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
        self.btn_stop.setVisible(busy and self._worker is not None)
        self.btn_send.setEnabled(not busy)
        self.lbl_status.setText(message)

    def _refresh_provider_badges(self) -> None:
        pid = str(self.cmb_provider.currentData() or "local_offline")
        short = PROVIDER_LABELS.get(pid, pid).split(" (")[0]
        self.btn_provider_pop.setText(short)
        self.btn_provider_status.setText(f"Provider: {short}")
        band = str(self.cmb_band.currentData() or "novice")
        mins = int(self.spn_duration.value())
        self.lbl_setting_chips.setText(f"{band} · {mins}m")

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
        for msg in sess.messages:
            if msg.role in ("step", "artifact"):
                card = _CollapsibleCard(msg, parent=self.thread_items_container)
                card.preview_requested.connect(self._show_artifact_preview)
                self.thread_items_layout.addWidget(card)
            elif msg.role == "bridge":
                bcard = _BridgeCard(
                    msg.detail,
                    self.lbl_status.setText,
                    parent=self.thread_items_container,
                )
                bcard.build_requested.connect(lambda r, p=msg.body: self._build_from_bridge(r, p))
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
                body = QLabel(msg.body, card)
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
        self.thread_scroll.verticalScrollBar().setValue(self.thread_scroll.verticalScrollBar().maximum())
