"""ReplSlide AI Studio 7-workspace dialog (Create, Plan, Research, Build, Preview, Validate, Package)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from application.ai_studio.builders import build_complexity_study_spec, build_lesson_package_options
from application.ai_studio.consent import ConsentToken, shown_before_sending
from application.ai_studio.provider_status import PROVIDER_DISPLAY_NAMES, ProviderStatusSummary
from application.ai_studio.service import API_KEY_NAMES, AIStudioService
from domain.ai_studio.models import (
    TEXT_FALLBACKS,
    IntentKind,
    LearnerBand,
    StudioRequest,
    StudioSettings,
    TeachingMode,
    WorkspaceStage,
    looks_like_api_key,
)
from ui.dialogs.ai_studio_extras import AIStudioExtrasMixin
from ui.labels import ai_studio as ai_labels

PROVIDER_LABELS = dict(PROVIDER_DISPLAY_NAMES)


class ProviderStatusBlock(QFrame):
    """Fixed 3-line provider status block shared across AI Studio views (R2-1)."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("providerStatusBlock")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 5, 8, 5)
        lay.setSpacing(1)
        self.lbl_selected = QLabel("", self)
        self.lbl_will_run = QLabel("", self)
        self.lbl_network = QLabel("", self)
        for lbl in (self.lbl_selected, self.lbl_will_run, self.lbl_network):
            lbl.setObjectName("captionLabel")
            lbl.setWordWrap(True)
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lay.addWidget(lbl)
        self._text = ""

    def set_status(self, summary: ProviderStatusSummary) -> None:
        line0, line1, line2 = summary.lines
        self.lbl_selected.setText(line0)
        self.lbl_will_run.setText(line1)
        self.lbl_network.setText(line2)
        self._text = summary.text

    def text(self) -> str:
        return self._text


def format_validation_badges(report: Any) -> tuple[str, str, bool]:
    """Return (structure_badge_text, content_badge_text, is_content_approved)."""
    if report is None:
        return (ai_labels.BADGE_STRUCTURE_NOT_CHECKED, ai_labels.BADGE_CONTENT_NEEDS_REVIEW, False)
    ok = bool(getattr(report, "structure_ok", getattr(report, "ok", True)))
    n_skills = len(getattr(report, "skills_checked", ()) or ())
    plural = "skill" if n_skills == 1 else "skills"
    struct_label = ai_labels.BADGE_STRUCTURE_CHECKED if ok else ai_labels.BADGE_STRUCTURE_ISSUES
    struct_txt = f"{struct_label} ({n_skills} {plural})"
    if ok and not getattr(report, "structure_checked", True):
        struct_txt = ai_labels.BADGE_STRUCTURE_NOT_CHECKED  # a plan alone has nothing to check
    approved = bool(getattr(report, "content_approved", False))
    content_txt = ai_labels.BADGE_CONTENT_APPROVED if approved else ai_labels.BADGE_CONTENT_NEEDS_REVIEW
    return (struct_txt, content_txt, approved)


class _BuildWorker(QObject):
    finished = Signal(object, str)  # (state_or_none, error_message)
    stage_changed = Signal(str, str, str)  # (stage_key, status, message)

    def __init__(
        self,
        service: AIStudioService,
        request: StudioRequest,
        output_dir: Optional[Path],
        consent_token: Optional[ConsentToken],
        *,
        stage: Optional[str] = None,
    ) -> None:
        super().__init__()
        self._service = service
        self._request = request
        self._output_dir = output_dir
        self._consent = consent_token
        self._stage = stage
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def _emit_stage(self, key: str) -> None:
        runs = self._service.state.extra.get("stage_runs") or {}
        info = runs.get(key) or {}
        status = str(info.get("status", "done"))
        msg = str(info.get("error") or info.get("summary") or "")
        self.stage_changed.emit(key, status, msg)

    def run(self) -> None:
        try:
            if self._stage:
                key = self._stage.strip().lower()
                self.stage_changed.emit(key, "running", f"Retrying {key}…")
                state = self._service.run_stage(
                    key,
                    request=self._request,
                    output_dir=self._output_dir,
                    consent_token=self._consent,
                    cancelled=lambda: self._cancelled,
                )
                self._emit_stage(key)
                if key == "build":
                    self._emit_stage("validate")
                self.finished.emit(state, "")
                return

            self.stage_changed.emit("plan", "running", "Planning lesson…")
            self._service.create_plan(self._request)
            self._emit_stage("plan")

            self.stage_changed.emit("research", "running", "Gathering sources…")
            self._service.gather_research(
                self._request,
                consent_token=self._consent,
                cancelled=lambda: self._cancelled,
            )
            self._emit_stage("research")

            self.stage_changed.emit("build", "running", "Building lesson artifacts…")
            state = self._service.build_artifacts(
                output_dir=self._output_dir,
                consent_token=self._consent,
                cancelled=lambda: self._cancelled,
            )
            self._emit_stage("build")
            self._emit_stage("validate")
            self.finished.emit(state, "")
        except Exception as exc:
            for k in ("plan", "research", "build", "validate"):
                runs = self._service.state.extra.get("stage_runs") or {}
                if k in runs:
                    self._emit_stage(k)
            self.finished.emit(None, str(exc))


class _CallWorker(QObject):
    """Runs one blocking service call off the UI thread (slide rendering through PowerPoint)."""

    finished = Signal(object, str)

    def __init__(self, fn: Callable[[], object]) -> None:
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            self.finished.emit(self._fn(), "")
        except Exception as exc:
            self.finished.emit(None, str(exc))


class _Relay(QObject):
    """Hands a worker's result to ``done`` on the screen's thread.

    Qt runs a callback on the thread of the object it belongs to. A nested function or lambda
    belongs to none, so it would run on the worker's thread and touch widgets from there.
    """

    def __init__(self, done: Callable[[Any, str], None], parent: QObject) -> None:
        super().__init__(parent)
        self._done = done

    @Slot(object, str)
    def deliver(self, result: object, err: str) -> None:
        self._done(result, err)
        self.deleteLater()


#: (value, label) choices for the teacher's style preferences
STYLE_CHOICES = (
    ("auto", "Chosen for the request"),
    ("academic_lecture", "Academic lecture"),
    ("technical", "Technical presentation"),
    ("research", "Research talk"),
    ("tutorial", "Tutorial"),
    ("workshop", "Workshop"),
    ("demonstration", "Demonstration"),
    ("product", "Product presentation"),
    ("concise_reference", "Concise reference (no story)"),
)
DEPTH_CHOICES = (("light", "Light"), ("balanced", "Balanced"), ("deep", "Deep"))
TONE_CHOICES = (("clear_academic", "Clear academic"), ("conversational", "Conversational"), ("formal", "Formal"), ("energetic", "Energetic"))
INTERACTIVITY_CHOICES = (("low", "Low"), ("medium", "Medium"), ("high", "High"))


class AIStudioDialog(AIStudioExtrasMixin, QDialog):
    """Integrated 7-workspace AI Studio dialog adhering to ReplSlide tokens and offline-first privacy."""

    def __init__(
        self,
        service: AIStudioService,
        *,
        initial_settings: Optional[StudioSettings] = None,
        output_dir: Optional[Path] = None,
        on_attach_pptx: Optional[Callable[[Path], None]] = None,
        on_export_whiteboard: Optional[Callable[[object, bool], Path]] = None,
        on_start_poll: Optional[Callable[[object], None]] = None,
        on_open_complexity: Optional[Callable[[object], None]] = None,
        on_open_packager: Optional[Callable[[object], None]] = None,
        on_store_secret: Optional[Callable[[str, str], None]] = None,
        on_run_command: Optional[Callable[[str], object]] = None,
        on_setting_changed: Optional[Callable[[str, Any], object]] = None,
        show_onboarding: bool = False,
        on_onboarded: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("ReplSlide AI Studio")
        self.resize(940, 680)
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
        self._applying_setting = False
        self._on_onboarded = on_onboarded
        self._settings = initial_settings or StudioSettings()
        self._worker_thread: Optional[QThread] = None
        self._worker: Optional[_BuildWorker] = None
        self._consent_token: Optional[ConsentToken] = None
        self._render_thread: Optional[QThread] = None
        self._render_worker: Optional[_CallWorker] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header banner
        self.banner = QFrame(self)
        self.banner.setObjectName("bannerInfo")
        bl = QHBoxLayout(self.banner)
        from ui.motion import ShimmerLabel

        self.lbl_status = ShimmerLabel("Offline-first AI Studio ready. External providers require explicit confirmation.", self.banner)
        self.lbl_status.setWordWrap(True)
        bl.addWidget(self.lbl_status, 1)
        self.progress = QProgressBar(self.banner)
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        self.progress.setFixedWidth(140)
        bl.addWidget(self.progress)
        self.btn_cancel_op = QPushButton("Cancel", self.banner)
        self.btn_cancel_op.setVisible(False)
        self.btn_cancel_op.clicked.connect(self._cancel_build)
        bl.addWidget(self.btn_cancel_op)
        self.btn_setup_guide = QPushButton("Setup Guide", self.banner)
        self.btn_setup_guide.setToolTip("How AI Studio works, how to connect AI (or stay offline), and a sample lesson")
        self.btn_setup_guide.clicked.connect(lambda: self._run_onboarding())
        bl.addWidget(self.btn_setup_guide)
        self.btn_skills = QPushButton("Skills…", self.banner)
        self.btn_skills.setToolTip("Skill Studio: which teaching and design skills AI Studio uses, and how")
        self.btn_skills.clicked.connect(self.open_skill_studio)
        bl.addWidget(self.btn_skills)
        root.addWidget(self.banner)

        # Single-source 3-line provider status block (R2-1)
        self.provider_status_block = ProviderStatusBlock(self)
        root.addWidget(self.provider_status_block)

        self.tabs = QTabWidget(self)
        root.addWidget(self.tabs, 1)

        self._build_tab_create()
        self._build_tab_bridge()
        self.tab_bridge = self.tabs.widget(self.tabs.count() - 1)
        self._build_tab_plan()
        self._build_tab_research()
        self._build_tab_build()
        self._build_tab_preview()
        self._build_tab_validate()
        self._build_tab_package()
        self._build_tab_ask()
        self._make_tabs_scroll()
        self.tab_bridge = self.tabs.widget(1)
        self._link_settings()

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.accept)
        btns.accepted.connect(self.accept)
        root.addWidget(btns)

        self._refresh_views()
        if show_onboarding:
            from PySide6.QtCore import QTimer

            QTimer.singleShot(0, self._run_onboarding)

    def _run_onboarding(self):
        """Open the setup guide (window-modal, non-blocking); it counts as seen once closed."""
        dlg = self.open_onboarding(exec_dialog=False)
        if self._on_onboarded is not None:
            dlg.finished.connect(lambda _r: self._on_onboarded())  # shown once; Setup Guide reopens it
        self.onboarding = dlg
        dlg.open()
        return dlg

    # -- 1. Create
    def _build_tab_create(self) -> None:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Describe your lecture, presentation, code demo, or teaching bundle:", w))
        self.prompt_edit = QPlainTextEdit(w)
        self.prompt_edit.setAccessibleName("Lecture or presentation request")
        self.prompt_edit.setPlaceholderText(
            "Example: Prepare a 50-minute introductory lecture on eigenvalues for first-year applied mathematics students. "
            "Include intuition, formal definitions, worked matrix examples, Python & C++ demos, a poll, speaker notes, and an editable PPTX deck."
        )
        self.prompt_edit.setMaximumHeight(120)
        lay.addWidget(self.prompt_edit)
        lay.addWidget(QLabel("Your materials (optional): notes, handouts, slides or papers to build from:", w))
        lay.addWidget(self._build_attach_row(w))

        form = QFormLayout()
        self.cmb_intent = QComboBox(w)
        self.cmb_intent.addItem("Auto-detect from request", "auto")
        for ik in IntentKind:
            self.cmb_intent.addItem(ik.value.replace("_", " ").title(), ik.value)
        form.addRow("Intent:", self.cmb_intent)

        self.ed_audience = QLineEdit(self._settings.audience, w)
        form.addRow("Audience:", self.ed_audience)

        self.cmb_band = QComboBox(w)
        for b in LearnerBand:
            self.cmb_band.addItem(b.value.title(), b.value)
        self.cmb_band.setCurrentText(self._settings.learner_band.value.title())
        form.addRow("Learner level:", self.cmb_band)

        self.cmb_mode = QComboBox(w)
        for tm in TeachingMode:
            self.cmb_mode.addItem(tm.value.replace("_", " ").title(), tm.value)
        self.cmb_mode.setCurrentIndex(max(0, self.cmb_mode.findData(self._settings.teaching_mode.value)))
        form.addRow("Teaching mode:", self.cmb_mode)

        self.spn_duration = QSpinBox(w)
        self.spn_duration.setRange(5, 240)
        self.spn_duration.setValue(self._settings.duration_min)
        form.addRow("Duration (min):", self.spn_duration)

        self.cmb_theme = QComboBox(w)
        for th in ("studio_light", "slate_clean", "high_contrast", "chalk_dark"):
            self.cmb_theme.addItem(th, th)
        self.cmb_theme.setCurrentText(self._settings.design_theme)
        form.addRow("Deck theme:", self.cmb_theme)

        def combo(choices, current: str) -> QComboBox:
            box = QComboBox(w)
            for val, label in choices:
                box.addItem(label, val)
            box.setCurrentIndex(max(0, box.findData(current)))
            return box

        self.cmb_style = combo(STYLE_CHOICES, self._settings.presentation_style)
        self.cmb_style.setToolTip("How the deck tells its story; 'Concise reference' skips the storytelling")
        form.addRow("Presentation style:", self.cmb_style)
        self.cmb_depth = combo(DEPTH_CHOICES, self._settings.technical_depth)
        form.addRow("Technical detail:", self.cmb_depth)
        self.cmb_tone = combo(TONE_CHOICES, self._settings.tone)
        form.addRow("Tone:", self.cmb_tone)
        self.cmb_interactivity = combo(INTERACTIVITY_CHOICES, self._settings.interactivity_level)
        form.addRow("Interactivity:", self.cmb_interactivity)

        self.cmb_provider = QComboBox(w)
        for pid in ("local_offline", "openai_compatible", "anthropic", "gemini", "ollama_local"):
            self.cmb_provider.addItem(pid, pid)
        self.cmb_provider.setCurrentText(self._settings.provider_id)
        form.addRow("Provider:", self.cmb_provider)

        self.cmb_fallback = QComboBox(w)
        for pid in TEXT_FALLBACKS:
            self.cmb_fallback.addItem(PROVIDER_LABELS.get(pid, pid), pid)
        idx = self.cmb_fallback.findData(self._settings.fallback_provider)
        self.cmb_fallback.setCurrentIndex(max(0, idx))
        self.cmb_fallback.setToolTip("If the provider above fails (no key, quota, no connection), offer to build with this one instead")
        form.addRow("If it fails, try:", self.cmb_fallback)

        self.ed_model = QLineEdit(self._settings.model_id, w)
        self.ed_model.setPlaceholderText("Optional model name, e.g. gemini-3.8-flash (empty = provider default). Not your key.")
        form.addRow("Model ID:", self.ed_model)

        self.chk_external = QCheckBox("Allow sending prompt/context to external provider (prompts before sending)", w)
        self.chk_external.setChecked(self._settings.allow_external_transmission)
        form.addRow("Privacy:", self.chk_external)

        key_row = QHBoxLayout()
        self.ed_api_key = QLineEdit(w)
        self.ed_api_key.setAccessibleName("Provider API key")
        self.ed_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_api_key.setPlaceholderText("API key (stored only in OS Credential Manager, never in project files)")
        self.btn_save_key = QPushButton("Save Key to OS Store", w)
        self.btn_save_key.clicked.connect(self._save_api_key)
        key_row.addWidget(self.ed_api_key, 1)
        key_row.addWidget(self.btn_save_key)
        self._build_key_buttons(key_row, w)
        form.addRow("Credential:", key_row)

        lay.addLayout(form)

        act_row = QHBoxLayout()
        self.btn_plan = QPushButton("1. Generate Plan", w)
        self.btn_plan.clicked.connect(self._generate_plan)
        self.btn_build_all = QPushButton("2. Research, Build && Validate", w)
        self.btn_build_all.setObjectName("primaryButton")
        self.btn_build_all.clicked.connect(self._run_full_build)
        act_row.addWidget(self.btn_plan)
        act_row.addWidget(self.btn_build_all)
        act_row.addStretch(1)
        lay.addLayout(act_row)
        self.tabs.addTab(w, "Create")

    # -- 2. Plan
    def _build_tab_plan(self) -> None:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        self.txt_plan = QPlainTextEdit(w)
        self.txt_plan.setReadOnly(True)
        lay.addWidget(self.txt_plan, 1)
        self.tabs.addTab(w, "Plan")

    # -- 3. Research
    def _build_tab_research(self) -> None:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        self.txt_research = QPlainTextEdit(w)
        self.txt_research.setReadOnly(True)
        lay.addWidget(self.txt_research, 1)
        self._build_source_section(lay, w)
        self._build_media_section(lay, w)
        self.tabs.addTab(w, "Research")

    # -- 4. Build
    def _build_tab_build(self) -> None:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        self.list_built = QListWidget(w)
        lay.addWidget(self.list_built, 1)

        rev_row = QHBoxLayout()
        self.ed_revise_slide_id = QLineEdit("s1_title", w)
        self.ed_revise_title = QLineEdit(w)
        self.ed_revise_title.setPlaceholderText("New title for selected slide_id...")
        self.btn_revise = QPushButton("Revise Slide && Rebuild PPTX", w)
        self.btn_revise.clicked.connect(self._revise_slide)
        rev_row.addWidget(QLabel("Slide ID:", w))
        rev_row.addWidget(self.ed_revise_slide_id)
        rev_row.addWidget(self.ed_revise_title, 1)
        rev_row.addWidget(self.btn_revise)
        lay.addLayout(rev_row)
        self.tabs.addTab(w, "Build")

    # -- 5. Preview
    def _build_tab_preview(self) -> None:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        self.txt_preview = QPlainTextEdit(w)
        self.txt_preview.setReadOnly(True)
        lay.addWidget(self.txt_preview, 1)

        row = QHBoxLayout()
        self.btn_attach_deck = QPushButton("Attach PPTX to Stage", w)
        self.btn_attach_deck.clicked.connect(self._attach_deck)
        self.btn_push_board = QPushButton("Export Diagram to Whiteboard", w)
        self.btn_push_board.clicked.connect(self._push_whiteboard)
        self.btn_launch_poll = QPushButton("Start Generated Poll", w)
        self.btn_launch_poll.clicked.connect(self._start_poll)
        self.btn_open_complex = QPushButton("Benchmark in Complexity Studio", w)
        self.btn_open_complex.clicked.connect(self._open_complexity)
        for b in (self.btn_attach_deck, self.btn_push_board, self.btn_launch_poll, self.btn_open_complex):
            row.addWidget(b)
        lay.addLayout(row)
        self.tabs.addTab(w, "Preview")

    # -- 6. Validate
    def _build_tab_validate(self) -> None:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        badge_row = QHBoxLayout()
        self.lbl_badge_structure = QLabel("", w)
        self.lbl_badge_structure.setObjectName("statusBadge")
        self.lbl_badge_content = QLabel("", w)
        self.lbl_badge_content.setObjectName("statusBadge")
        self.btn_approve_content = QPushButton(ai_labels.APPROVE_CONTENT_LABEL, w)
        self.btn_approve_content.clicked.connect(self._toggle_content_approval)
        badge_row.addWidget(self.lbl_badge_structure)
        badge_row.addWidget(self.lbl_badge_content)
        badge_row.addStretch(1)
        badge_row.addWidget(self.btn_approve_content)
        lay.addLayout(badge_row)
        self.txt_validate = QPlainTextEdit(w)
        self.txt_validate.setReadOnly(True)
        lay.addWidget(self.txt_validate, 1)
        row = QHBoxLayout()
        btn = QPushButton("Re-run Validators && PPTX QA", w)
        btn.clicked.connect(self._rerun_validate)
        row.addWidget(btn)
        self.btn_render_qa = QPushButton("Render && Inspect Slides", w)
        self.btn_render_qa.setToolTip(
            "Export every slide to a picture through PowerPoint (hidden, read-only) and check for blank, clipped or crowded slides. "
            "A deck is not finished until its slides have been looked at."
        )
        self.btn_render_qa.clicked.connect(self._render_and_inspect)
        row.addWidget(self.btn_render_qa)
        self.btn_open_renders = QPushButton("Open Slide Pictures", w)
        self.btn_open_renders.clicked.connect(self._open_renders)
        self.btn_open_renders.setEnabled(False)
        row.addWidget(self.btn_open_renders)
        row.addStretch(1)
        lay.addLayout(row)
        self.tabs.addTab(w, "Validate")

    # -- 7. Package
    def _build_tab_package(self) -> None:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        self.txt_package = QPlainTextEdit(w)
        self.txt_package.setReadOnly(True)
        lay.addWidget(self.txt_package, 1)
        row = QHBoxLayout()
        self.btn_open_packager = QPushButton("Open Student Lesson Packager…", w)
        self.btn_open_packager.clicked.connect(self._open_packager)
        self.btn_export_spec = QPushButton("Export DeckSpec JSON…", w)
        self.btn_export_spec.clicked.connect(self._export_deckspec)
        row.addWidget(self.btn_open_packager)
        row.addWidget(self.btn_export_spec)
        row.addStretch(1)
        lay.addLayout(row)
        self.tabs.addTab(w, "Package")

    # -- Helpers
    def _collect_request(self) -> StudioRequest:
        settings = StudioSettings(
            audience=self.ed_audience.text().strip() or "First-year university students",
            class_notes=self._settings.class_notes,
            learner_band=LearnerBand(self.cmb_band.currentData()),
            teaching_mode=TeachingMode(self.cmb_mode.currentData()),
            duration_min=int(self.spn_duration.value()),
            design_theme=str(self.cmb_theme.currentData()),
            presentation_style=str(self.cmb_style.currentData()),
            technical_depth=str(self.cmb_depth.currentData()),
            tone=str(self.cmb_tone.currentData()),
            interactivity_level=str(self.cmb_interactivity.currentData()),
            provider_id=str(self.cmb_provider.currentData()),
            model_id=self._model_id(),
            endpoint=self._settings.endpoint,
            image_provider=str(self.cmb_image_service.currentData()) if hasattr(self, "cmb_image_service") else self._settings.image_provider,
            image_fallback=str(self.cmb_image_fallback.currentData()) if hasattr(self, "cmb_image_fallback") else self._settings.image_fallback,
            fallback_provider=str(self.cmb_fallback.currentData()),
            allow_external_transmission=self.chk_external.isChecked(),
        )
        intent_val = str(self.cmb_intent.currentData())
        intent = IntentKind.COMPLETE_TEACHING_BUNDLE if intent_val == "auto" else IntentKind(intent_val)
        return StudioRequest(
            prompt=self.prompt_edit.toPlainText().strip(), intent=intent, settings=settings, attached_files=self.attached_paths()
        )

    # -- fitting small screens ------------------------------------------------------------

    def _make_tabs_scroll(self) -> None:
        """Every tab scrolls, so the window never needs to be taller than the screen."""
        for i in range(self.tabs.count()):
            page, text = self.tabs.widget(i), self.tabs.tabText(i)
            self.tabs.removeTab(i)
            area = QScrollArea(self.tabs)
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.setWidget(page)
            self.tabs.insertTab(i, area, text)
        self.tabs.setCurrentIndex(0)

    def keyPressEvent(self, event) -> None:  # noqa: N802 (Qt override)
        # QDialog presses its "default" button on Enter, and which button that is drifts with focus
        # (Setup Guide at first, later whatever was clicked last, even a hidden one). In a dialog
        # this full of fields, Enter in a box must never press a button the teacher did not touch.
        # A focused button still handles its own Enter before the event reaches here.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            return
        super().keyPressEvent(event)

    def show_tab(self, name: str) -> bool:
        """Switch to the tab with this label. By name, never by number: tabs get added over time."""
        for i in range(self.tabs.count()):
            if self.tabs.tabText(i).replace("&&", "&") == name:
                self.tabs.setCurrentIndex(i)
                return True
        return False

    def fit_to_screen(self) -> None:
        """Keep the whole window, title bar to Close button, inside the screen it opens on."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        w = min(self.width(), int(avail.width() * 0.96))
        h = min(self.height(), int(avail.height() * 0.94))
        self.resize(w, h)
        frame = self.frameGeometry()
        x = min(max(frame.x(), avail.x()), avail.right() - frame.width() + 1)
        y = min(max(frame.y(), avail.y()), avail.bottom() - frame.height() + 1)
        self.move(max(avail.x(), x), max(avail.y(), y))

    def showEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().showEvent(event)
        self.fit_to_screen()
        from ui import motion

        motion.animate_dialog_open(self)

    # -- one set of AI Studio settings: this window and Settings > AI Studio stay in step ------

    #: (setting key, combo box attribute): the combo's item data is the setting's value
    _LINKED_COMBOS = (
        ("ai_studio.provider", "cmb_provider"),
        ("ai_studio.fallback_provider", "cmb_fallback"),
        ("ai_studio.image_provider", "cmb_image_service"),
        ("ai_studio.image_fallback", "cmb_image_fallback"),
        ("ai_studio.learner_band", "cmb_band"),
        ("ai_studio.teaching_mode", "cmb_mode"),
        ("ai_studio.deck_theme", "cmb_theme"),
        ("ai_studio.presentation_style", "cmb_style"),
        ("ai_studio.technical_depth", "cmb_depth"),
        ("ai_studio.tone", "cmb_tone"),
        ("ai_studio.interactivity_level", "cmb_interactivity"),
    )

    def _refresh_provider_status(self) -> None:
        if hasattr(self, "provider_status_block") and hasattr(self, "cmb_provider"):
            self.provider_status_block.set_status(self._service.provider_status(self._collect_request()))

    def _toggle_content_approval(self) -> None:
        rep = self._service.state.validation
        new_val = not bool(rep and rep.content_approved)
        self._service.approve_content(new_val)
        self._refresh_views()

    def _link_settings(self) -> None:
        for key, name in self._LINKED_COMBOS:
            box = getattr(self, name, None)
            if box is not None:
                box.currentIndexChanged.connect(
                    lambda _i, k=key, b=box: (self._save_setting(k, b.currentData()), self._refresh_provider_status())
                )
        self.spn_duration.valueChanged.connect(lambda v: self._save_setting("ai_studio.duration_min", int(v)))
        self.chk_external.toggled.connect(
            lambda on: (self._save_setting("ai_studio.allow_external_transmission", bool(on)), self._refresh_provider_status())
        )
        self.ed_audience.editingFinished.connect(lambda: self._save_setting("ai_studio.audience", self.ed_audience.text().strip()))
        self.ed_model.editingFinished.connect(self._save_model_setting)

    def _save_setting(self, key: str, value: Any) -> None:
        if self._on_setting_changed is not None and not self._applying_setting:
            self._on_setting_changed(key, value)

    def _save_model_setting(self) -> None:
        # _model_id() clears (and never saves) a key typed into the model box
        self._save_setting("ai_studio.model", self._model_id())

    def apply_setting(self, key: str, value: Any) -> None:
        """Settings changed elsewhere (Settings > AI Studio): show it here without saving it back."""
        self._applying_setting = True
        try:
            for k, name in self._LINKED_COMBOS:
                box = getattr(self, name, None)
                if k == key and box is not None:
                    idx = box.findData(value)
                    if idx >= 0:
                        box.setCurrentIndex(idx)
            if key == "ai_studio.duration_min":
                self.spn_duration.setValue(int(value))
            elif key == "ai_studio.allow_external_transmission":
                self.chk_external.setChecked(bool(value))
            elif key == "ai_studio.audience":
                self.ed_audience.setText(str(value))
            elif key == "ai_studio.model":
                self.ed_model.setText("" if looks_like_api_key(str(value)) else str(value))
            elif key == "ai_studio.endpoint":
                self._settings.endpoint = str(value or "")
        finally:
            self._applying_setting = False

    def _model_id(self) -> str:
        """The Model ID box, unless what was typed there is really an API key (never sent)."""
        text = self.ed_model.text().strip()
        if looks_like_api_key(text):
            self.ed_model.clear()
            self.lbl_status.setText("The Model ID box held what looks like an API key, so it was cleared and not used. Paste keys in the Credential box.")
            return ""
        return text

    def _save_api_key(self) -> None:
        pid = str(self.cmb_provider.currentData())
        store_key = API_KEY_NAMES.get(pid)
        if not store_key:
            QMessageBox.information(self, "AI Studio", f"Provider '{pid}' does not require an API key.")
            return
        secret = self.ed_api_key.text().strip()
        if not secret:
            return
        if self._on_store_secret is not None:
            self._on_store_secret(store_key, secret)
        else:
            self._service._secrets.set_secret(store_key, secret)
        self.ed_api_key.clear()
        self.lbl_status.setText(f"API key saved to OS credential store under '{store_key}'.")
        self._refresh_provider_status()

    def _generate_plan(self) -> None:
        req = self._collect_request()
        if not req.prompt:
            req.prompt = "Prepare a 50-minute introductory lecture on eigenvalues"
            self.prompt_edit.setPlainText(req.prompt)
        self._service.create_plan(req)
        self._refresh_views()
        self.show_tab("Plan")

    def _confirm_external_if_needed(self, req: StudioRequest) -> Optional[ConsentToken]:
        provider = self._service.get_provider(req)
        if not provider.requires_network:
            return None
        if not req.settings.allow_external_transmission:
            raise PermissionError("External transmission is disabled. Enable it in the Create tab or use local_offline.")
        manifest = self._service.prepare_transmission_manifest(req)
        if self._consent_box(manifest).exec() != QMessageBox.StandardButton.Yes:
            raise PermissionError("External transmission declined by user.")
        return ConsentToken(manifest.digest, provider.provider_id, confirmed_by_user=True)

    def _consent_box(self, manifest) -> QMessageBox:
        """The consent prompt. 'Show Details' holds the exact text that would be sent."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Confirm External AI Transmission")
        files = ", ".join(manifest.file_names)
        about_files = (
            f"Text from these attached files can be sent: {files}. The files themselves are not."
            if files else "No files are sent."
        )
        box.setText(
            f"{manifest.summary}\n\nDestination: {manifest.destination_host}\n"
            f"Categories: {', '.join(manifest.data_categories)}\n"
            f"{about_files}\nUse Show Details to read the exact message.\nProceed?"
        )
        box.setDetailedText(shown_before_sending(manifest))
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box

    def _run_full_build(self) -> None:
        if self._worker_thread is not None:
            return
        req = self._collect_request()
        if not req.prompt:
            req.prompt = "Prepare a 50-minute introductory lecture on eigenvalues"
            self.prompt_edit.setPlainText(req.prompt)
        self._start_build(req)

    def _start_build(self, req: StudioRequest) -> None:
        try:
            token = self._confirm_external_if_needed(req)
        except Exception as exc:
            self.lbl_status.setText(str(exc))
            return

        self._last_build_request = req
        self.progress.setVisible(True)
        self.btn_cancel_op.setVisible(True)
        self.btn_build_all.setEnabled(False)
        self.lbl_status.setText("Generating plan, research records, and artifacts...")
        self.lbl_status.set_shimmering(True)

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
        thread.start()

    def _cancel_build(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            self.lbl_status.setText("Cancelling build...")

    def _on_build_finished(self, _state, err: str) -> None:
        self.progress.setVisible(False)
        self.lbl_status.set_shimmering(False)
        self.btn_cancel_op.setVisible(False)
        self.btn_build_all.setEnabled(True)
        self._worker_thread = None
        self._worker = None
        if err:
            self.lbl_status.setText(f"Build failed: {err}")
            self._offer_build_fallback(err)
        else:
            self.lbl_status.setText("AI Studio artifacts built and validated.")
            self._service.state.stage = WorkspaceStage.PREVIEW
        self._refresh_views()

    def _offer_build_fallback(self, err: str) -> None:
        """The provider failed: offer the teacher's fallback provider (it asks consent again)."""
        last = getattr(self, "_last_build_request", None)
        alt = self._service.fallback_request(last) if last is not None else None
        if alt is None:
            return
        name = PROVIDER_LABELS.get(alt.settings.provider_id, alt.settings.provider_id)
        failed = PROVIDER_LABELS.get(last.settings.provider_id, last.settings.provider_id)
        answer = QMessageBox.question(self, "AI Studio", f"{failed} could not build the lesson:\n{err}\n\nTry {name} instead?")
        if answer == QMessageBox.StandardButton.Yes:
            self._start_build(alt)

    def _revise_slide(self) -> None:
        sid = self.ed_revise_slide_id.text().strip()
        title = self.ed_revise_title.text().strip()
        if not sid or not title:
            return
        try:
            self._service.revise_deck_slide_title(sid, title, output_dir=self._output_dir)
            self._refresh_views()
            self.lbl_status.setText(f"Updated slide '{sid}' and regenerated PPTX.")
        except Exception as exc:
            self.lbl_status.setText(f"Revision failed: {exc}")

    def _rerun_validate(self) -> None:
        self._service.validate_all()
        self._refresh_views()

    # -- skills ---------------------------------------------------------------------------

    def open_skill_studio(self, *, exec_dialog: bool = True):
        from ui.dialogs.skill_studio import SkillStudioDialog

        dlg = SkillStudioDialog(self._service.skills, parent=self)
        self.skill_studio = dlg
        if exec_dialog:
            dlg.exec()
            self._refresh_views()
        return dlg

    def _render_and_inspect(self) -> None:
        if self._render_thread is not None:
            return
        if not self._service.state.built_files.get("pptx"):
            self.lbl_status.setText("Build the deck first, then render and inspect its slides.")
            return
        self.btn_render_qa.setEnabled(False)
        self.progress.setVisible(True)
        self.lbl_status.setText("Rendering every slide through PowerPoint (hidden, read-only)…")
        self.lbl_status.set_shimmering(True)
        thread = QThread(self)
        worker = _CallWorker(self._service.render_and_inspect)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_render_finished)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        self._render_thread, self._render_worker = thread, worker
        thread.start()

    def _on_render_finished(self, rep, err: str) -> None:
        self._render_thread = self._render_worker = None
        self.btn_render_qa.setEnabled(True)
        self.progress.setVisible(False)
        self.lbl_status.set_shimmering(False)
        if err:
            self.lbl_status.setText(f"Slide rendering failed: {err}")
        elif isinstance(rep, dict) and rep.get("status") == "rendered":
            n = len(rep.get("files", []))
            f = len(rep.get("findings", []))
            self.lbl_status.setText(f"Rendered {n} slide(s); {f} finding(s). Open the slide pictures and look at each one before you present.")
        else:
            self.lbl_status.setText(f"Slides could not be rendered here: {(rep or {}).get('message', '')}")
        self._refresh_views()

    def _open_renders(self) -> None:
        rep = self._service.state.extra.get("render_qa") or {}
        folder = rep.get("dir")
        if folder and Path(folder).is_dir():
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices

            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _attach_deck(self) -> None:
        pptx_str = self._service.state.built_files.get("pptx")
        if pptx_str and self._on_attach_pptx is not None:
            self._on_attach_pptx(Path(pptx_str))
            self.lbl_status.setText(f"Attached presentation: {Path(pptx_str).name}")

    def _push_whiteboard(self) -> None:
        if not self._service.state.diagrams or self._on_export_whiteboard is None:
            return
        reply = QMessageBox.question(
            self,
            "Export Diagram to Whiteboard",
            "Write the AI Studio diagram to a whiteboard board file in the project? Existing board with the same name will only be overwritten if you confirm.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        out = self._on_export_whiteboard(self._service.state.diagrams[0], True)
        self.lbl_status.setText(f"Whiteboard diagram written: {out.name}")

    def _start_poll(self) -> None:
        lp = self._service.state.lesson_plan
        if lp is None or not lp.polls or self._on_start_poll is None:
            return
        try:
            self._on_start_poll(lp.polls[0])
            self.lbl_status.setText("Started poll on Classroom Share.")
        except Exception as exc:
            self.lbl_status.setText(f"Poll error: {exc}")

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
            lesson=lp,
            deck_spec=dspec,
            deck_path=Path(pptx_str) if pptx_str else None,
            code_artifacts=self._service.state.code_artifacts,
            notes_markdown="",
        )
        self._on_open_packager(opts)

    def _export_deckspec(self) -> None:
        if not self._service.state.deck_spec_dict:
            return
        dest, _ = QFileDialog.getSaveFileName(self, "Export DeckSpec JSON", "deckspec.json", "JSON (*.json)")
        if dest:
            Path(dest).write_text(json.dumps(self._service.state.deck_spec_dict, indent=2), encoding="utf-8")

    def _refresh_views(self) -> None:
        st = self._service.state
        if st.plan:
            from application.ai_studio.skill_orchestrator import SkillSelection

            sel = SkillSelection.from_dict(st.extra.get("skills"))
            head = ["Skills for this request (in pipeline order):"] + [f"  {ln}" for ln in sel.summary_lines()] if (sel.active or sel.skipped) else []
            self.txt_plan.setPlainText("\n".join(head + ([""] if head else []) + [json.dumps(st.plan.to_dict(), indent=2)]))
        else:
            self.txt_plan.setPlainText("No plan generated yet.")
        rq = st.extra.get("render_qa") or {}
        self.btn_open_renders.setEnabled(bool(rq.get("files")))
        res_obj = {
            "attached_files": st.extra.get("attachments", []),
            "pictures_for_slides": st.extra.get("images", []),
            "sources": [s.to_dict() for s in st.sources],
            "video_references": [v.to_dict() for v in st.video_references],
            "claims": [c.to_dict() for c in st.claims],
        }
        self.txt_research.setPlainText(json.dumps(res_obj, indent=2))
        self.list_built.clear()
        for k, v in st.built_files.items():
            self.list_built.addItem(f"{k}: {v}")
        if st.lesson_plan is not None:
            lines = [f"Lesson: {st.lesson_plan.title}", f"Compression: {st.lesson_plan.structural_compression}", ""]
            if st.deck_spec_dict:
                for i, s in enumerate(st.deck_spec_dict.get("slides", []), start=1):
                    lines.append(f"Slide {i} [{s.get('slide_id')} | {s.get('layout')}]: {s.get('title')} (hidden={s.get('hidden')})")
            self.txt_preview.setPlainText("\n".join(lines))
        else:
            self.txt_preview.setPlainText("Build artifacts to preview slides, code, diagrams, and polls.")
        self.txt_validate.setPlainText(json.dumps(st.validation.to_dict(), indent=2) if st.validation else "Not validated yet.")
        s_txt, c_txt, approved = format_validation_badges(st.validation)
        self.lbl_badge_structure.setText(s_txt)
        self.lbl_badge_content.setText(c_txt)
        self.btn_approve_content.setText(ai_labels.REVOKE_APPROVAL_LABEL if approved else ai_labels.APPROVE_CONTENT_LABEL)
        self._refresh_provider_status()
        self.txt_package.setPlainText(
            json.dumps(
                {"built_files": st.built_files, "provenance": [p.to_dict() for p in st.provenance]},
                indent=2,
            )
        )
