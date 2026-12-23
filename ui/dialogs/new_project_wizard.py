from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from contracts.commands import ProjectSpec
from contracts.errors import AppError
from core.pathsafe import validate_name
from domain.lesson_templates import BUILTIN_TEMPLATES
from domain.workspace_types import (
    CODE_AND_PRESENTATION,
    NOTES_ONLY,
    WORKSPACE_TYPES,
    effective_deck,
    effective_language,
    workspace_type,
)
from ui import chrome
from ui.studio_art import (
    BrandEmblemWidget,
    ProjectPreviewCanvas,
    apply_windows_titlebar_theme,
    fallback_colors,
    is_dark_colors,
    paint_studio_backdrop,
)


class _LanguageCard(QPushButton):
    """Interactive visual card for choosing the project's starter language."""

    def __init__(self, badge: str, title: str, subtitle: str, lang_id: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.lang_id = lang_id
        self.setObjectName("langCard")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(68)
        self.setAccessibleName(f"{title} starter language")

        row = QHBoxLayout(self)
        row.setContentsMargins(9, 8, 9, 8)
        row.setSpacing(8)

        self.badge_lbl = QLabel(badge, self)
        self.badge_lbl.setObjectName("langBadge")
        self.badge_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row.addWidget(self.badge_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        col = QVBoxLayout()
        col.setSpacing(1)
        col.setContentsMargins(0, 0, 0, 0)
        self.title_lbl = QLabel(title, self)
        self.title_lbl.setObjectName("fieldLabel")
        self.sub_lbl = QLabel(subtitle, self)
        self.sub_lbl.setObjectName("captionLabel")
        for w in (self.title_lbl, self.sub_lbl):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        col.addWidget(self.title_lbl)
        col.addWidget(self.sub_lbl)
        row.addLayout(col, 1)

    def set_selected(self, selected: bool) -> None:
        self.setChecked(selected)
        target_name = "langCardSelected" if selected else "langCard"
        if self.objectName() != target_name:
            self.setObjectName(target_name)
            chrome.repolish((self, self.badge_lbl))


class _BlueprintCard(QFrame):
    """Translucent glass-tinted folder blueprint panel painted on the showcase."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._colors: dict[str, str] = {}
        self._is_dark = True

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(5)

        hdr = QLabel("PROJECT STRUCTURE", self)
        hdr.setObjectName("crumbSection")
        lay.addWidget(hdr)

        self.lbl_root = QLabel("Lecture_01/", self)
        self.lbl_root.setObjectName("fieldLabel")
        lay.addWidget(self.lbl_root)

        self.lbl_code = QLabel("  src/main.c", self)
        self.lbl_code.setObjectName("captionLabel")
        self.lbl_slides = QLabel("  slides/  (ready for .pptx)", self)
        self.lbl_slides.setObjectName("captionLabel")
        self.lbl_notes = QLabel("  notes/lecture.md", self)
        self.lbl_notes.setObjectName("captionLabel")
        self.lbl_ref = QLabel("", self)
        self.lbl_ref.setObjectName("captionLabel")
        self.lbl_ref.hide()

        for lbl in (self.lbl_code, self.lbl_slides, self.lbl_notes, self.lbl_ref):
            lbl.setWordWrap(False)
            lay.addWidget(lbl)

    def set_theme(self, colors: dict[str, str], is_dark: bool) -> None:
        self._colors = dict(colors)
        self._is_dark = is_dark
        self.update()

    def update_blueprint(
        self,
        *,
        project_name: str,
        language: str,
        deck_name: str,
        ref_name: str,
        storage_mode: str,
        uses_code: bool = True,
        uses_deck: bool = True,
    ) -> None:
        clean = project_name.strip() or "Untitled_Project"
        self.lbl_root.setText(f"{clean}/")
        code_file = {
            "c": "src/main.c  ·  C17 starter",
            "cpp": "src/main.cpp  ·  C++17 starter",
            "python": "src/main.py  ·  Python 3 starter",
            "": "src/  ·  empty folder",
        }.get(language, "src/main.c")
        self.lbl_code.setText(f"  ├─ {code_file}")
        self.lbl_code.setVisible(uses_code)  # P2-19: only what this workspace type creates
        self.lbl_slides.setVisible(uses_deck)
        if deck_name:
            tag = "copied" if storage_mode == "copy" else "linked"
            self.lbl_slides.setText(f"  ├─ slides/{deck_name} ({tag})")
        else:
            self.lbl_slides.setText("  ├─ slides/  (attach .pptx anytime)")
        if ref_name:
            self.lbl_notes.setText("  ├─ notes/lecture.md")
            self.lbl_ref.setText(f"  └─ reference/{ref_name}")
            self.lbl_ref.show()
        else:
            self.lbl_notes.setText("  └─ notes/lecture.md")
            self.lbl_ref.hide()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self._is_dark:
            fill = QColor(19, 22, 30, 175)
            rim = QColor(255, 255, 255, 24)
        else:
            fill = QColor(255, 255, 255, 210)
            rim = QColor(20, 24, 36, 22)
        painter.setBrush(fill)
        painter.setPen(QPen(rim, 1.0))
        painter.drawRoundedRect(rect, 12.0, 12.0)
        painter.end()


class _OnboardingShowcasePanel(QWidget):
    """Left atmospheric showcase column with live dual-pane workspace preview."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setFixedWidth(360)
        self._colors = fallback_colors()
        self._is_dark = True

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 20)
        lay.setSpacing(14)

        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        self.emblem = BrandEmblemWidget(36, self)
        self.eyebrow = QLabel("NEW STUDIO PROJECT", self)
        self.eyebrow.setObjectName("eyebrowPill")
        top_row.addWidget(self.emblem, 0, Qt.AlignmentFlag.AlignVCenter)
        top_row.addWidget(self.eyebrow, 0, Qt.AlignmentFlag.AlignVCenter)
        top_row.addStretch(1)
        lay.addLayout(top_row)

        hdr_col = QVBoxLayout()
        hdr_col.setSpacing(4)
        self.lbl_heading = QLabel("Everything in one lecture folder", self)
        self.lbl_heading.setObjectName("dialogTitle")
        self.lbl_heading.setWordWrap(True)
        self.lbl_tagline = QLabel(
            "Live code, slides, speaker notes, and classroom annotations stay unified and offline.",
            self,
        )
        self.lbl_tagline.setObjectName("mutedLabel")
        self.lbl_tagline.setWordWrap(True)
        hdr_col.addWidget(self.lbl_heading)
        hdr_col.addWidget(self.lbl_tagline)
        lay.addLayout(hdr_col)

        self.preview = ProjectPreviewCanvas(self)
        lay.addWidget(self.preview)
        # Filled when the dialog is opened from a template card (spec 2.3).
        self.template_slot = QVBoxLayout()
        self.template_slot.setSpacing(6)
        lay.addLayout(self.template_slot)

        self.blueprint = _BlueprintCard(self)
        lay.addWidget(self.blueprint)

        lay.addStretch(1)

        self.lbl_trust = QLabel("Offline-first  ·  Instant local builds  ·  Portable", self)
        self.lbl_trust.setObjectName("captionLabel")
        self.lbl_trust.setWordWrap(True)
        lay.addWidget(self.lbl_trust)

    def set_theme(self, colors: dict[str, str]) -> None:
        merged = fallback_colors()
        merged.update(colors)
        self._colors = merged
        self._is_dark = is_dark_colors(merged)
        self.emblem.set_colors(merged)
        self.blueprint.set_theme(merged, self._is_dark)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        paint_studio_backdrop(
            painter,
            QRectF(self.rect()),
            self._colors,
            is_dark=self._is_dark,
            variant="onboarding",
        )
        painter.end()


def free_name(folder: object, name: str) -> str:
    """``name``, or the next one that is not taken in ``folder`` (Lecture_01 -> Lecture_02)."""
    root = Path(str(folder))
    m = re.search(r"(\d+)$", name)
    stem, number, pad = (name[: m.start()], int(m.group(1)), len(m.group(1))) if m else (f"{name}_", 1, 1)
    found = name
    while (root / found).exists():
        number += 1
        found = f"{stem}{number:0{pad}d}"
    return found


class NewProjectDialog(QDialog):
    """Classroom New Project wizard with live preview, cloud-sync detection and deck/reference attach."""

    def __init__(
        self,
        *,
        default_parent_dir: Path,
        cloud_sync_checker: Callable[[Path], Optional[str]] = lambda _p: None,
        default_link_or_copy: str = "link",
        cpp_available: bool = True,
        template: Optional[object] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("New Classroom Project")
        self.setModal(True)
        # Spec 2.3 / 2.17: fits 1366x768 at 150% (911x512 logical); the form scrolls, the footer stays.
        self.setMinimumSize(760, 480)
        self.resize(1000, 636)
        self._template = template
        self._submitting = False
        self._cloud_checker = cloud_sync_checker
        self._result_spec: Optional[ProjectSpec] = None
        self._reference_path: Optional[Path] = None
        self._colors = chrome.current_colors() or fallback_colors()

        shell = QHBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # Left atmospheric studio showcase
        self.showcase = _OnboardingShowcasePanel(self)
        self.showcase.set_theme(self._colors)
        shell.addWidget(self.showcase)

        # Right crisp configuration pane: a scrolling form above a footer that never scrolls away.
        outer_pane = QFrame(self)
        outer_pane.setObjectName("onboardingFormPane")
        outer_lay = QVBoxLayout(outer_pane)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        outer_lay.setSpacing(0)
        self.form_scroll = QScrollArea(outer_pane)
        self.form_scroll.setWidgetResizable(True)
        self.form_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.form_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        form_pane = QWidget(self.form_scroll)
        form_pane.setObjectName("onboardingFormBody")
        root = QVBoxLayout(form_pane)
        root.setSpacing(14)
        root.setContentsMargins(28, 24, 28, 12)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        title = QLabel("Create a new project", form_pane)
        title.setObjectName("dialogTitle")
        sub = QLabel(
            "Name your lecture workspace, choose a starter language, and optionally attach slides or a reference file.",
            form_pane,
        )
        sub.setObjectName("mutedLabel")
        sub.setWordWrap(True)
        title_col.addWidget(title)
        title_col.addWidget(sub)
        root.addLayout(title_col)

        # Section 1: Project Identity (Name + Parent Location)
        id_grid = QGridLayout()
        id_grid.setHorizontalSpacing(12)
        id_grid.setVerticalSpacing(6)

        lbl_name = QLabel("Project name", form_pane)
        lbl_name.setObjectName("fieldLabel")
        lbl_loc = QLabel("Parent folder", form_pane)
        lbl_loc.setObjectName("fieldLabel")
        id_grid.addWidget(lbl_name, 0, 0)
        id_grid.addWidget(lbl_loc, 0, 1)

        self.name_edit = QLineEdit(free_name(default_parent_dir, "Lecture_01"), form_pane)
        self.name_edit.setPlaceholderText("e.g. Week03_Sorting")
        self.name_edit.setAccessibleName("Project name")
        self.name_edit.setMinimumHeight(36)
        self.name_edit.textChanged.connect(self._validate_inputs)
        id_grid.addWidget(self.name_edit, 1, 0)

        loc_row = QHBoxLayout()
        loc_row.setSpacing(8)
        self.loc_edit = QLineEdit(str(default_parent_dir), form_pane)
        self.loc_edit.setAccessibleName("Parent folder")
        self.loc_edit.setMinimumHeight(36)
        self.loc_edit.textChanged.connect(self._validate_inputs)
        btn_browse_loc = QPushButton("Browse…", form_pane)
        btn_browse_loc.setMinimumHeight(36)
        chrome.decorate(btn_browse_loc, "folder-open")
        btn_browse_loc.clicked.connect(self._browse_location)
        loc_row.addWidget(self.loc_edit, 1)
        loc_row.addWidget(btn_browse_loc)
        id_grid.addLayout(loc_row, 1, 1)
        id_grid.setColumnStretch(0, 4)
        id_grid.setColumnStretch(1, 6)
        root.addLayout(id_grid)

        # Row 2 (spec 2.3): the live resolved path, right below name and folder.
        path_row = QHBoxLayout()
        path_row.setSpacing(6)
        self.lbl_path_caption = QLabel("Will be created at:", form_pane)
        self.lbl_path_caption.setObjectName("captionLabel")
        path_row.addWidget(self.lbl_path_caption)
        self.lbl_resolved_path = QLabel("", form_pane)
        self.lbl_resolved_path.setObjectName("resolvedPath")
        self.lbl_resolved_path.setAccessibleName("Project will be created at")
        self.lbl_resolved_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_resolved_path.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        path_row.addWidget(self.lbl_resolved_path, 1)
        self.btn_copy_path = QToolButton(form_pane)
        self.btn_copy_path.setToolTip("Copy this path")
        self.btn_copy_path.setAccessibleName("Copy project path")
        chrome.decorate(self.btn_copy_path, "copy", size=14)
        self.btn_copy_path.clicked.connect(self._copy_resolved_path)
        path_row.addWidget(self.btn_copy_path)
        root.addLayout(path_row)
        self._resolved_path_full = ""

        # Section 1b (P2-19): workspace type
        type_hdr = QLabel("Workspace", form_pane)
        type_hdr.setObjectName("fieldLabel")
        root.addWidget(type_hdr)
        type_row = QHBoxLayout()
        type_row.setSpacing(8)
        self._workspace_type = CODE_AND_PRESENTATION
        self._type_cards: list[_LanguageCard] = []
        for wt in WORKSPACE_TYPES:
            card = _LanguageCard(wt.badge, wt.title, wt.subtitle, wt.id, form_pane)
            card.setAccessibleName(f"Workspace type: {wt.title}")
            card.clicked.connect(lambda _c=False, tid=wt.id: self.select_workspace_type(tid))
            self._type_cards.append(card)
            type_row.addWidget(card, 1)
        root.addLayout(type_row)

        # Section 1c (R3-1): Lesson template library (optional)
        tpl_row = QHBoxLayout()
        tpl_row.setSpacing(8)
        lbl_tpl = QLabel("Lesson template:", form_pane)
        lbl_tpl.setObjectName("fieldLabel")
        self.cmb_template = QComboBox(form_pane)
        self.cmb_template.setAccessibleName("Lesson template")
        self.cmb_template.addItem("None — blank workspace", "")
        for tpl in BUILTIN_TEMPLATES:
            self.cmb_template.addItem(f"{tpl.name} ({tpl.subject})", tpl.id)
        self.ed_template_topic = QLineEdit("", form_pane)
        self.ed_template_topic.setPlaceholderText("Lesson topic")
        self.ed_template_topic.setAccessibleName("Lesson template topic")
        self.ed_template_topic.setEnabled(False)
        self.cmb_template.currentIndexChanged.connect(self._on_template_changed)
        for w in (lbl_tpl, self.cmb_template, self.ed_template_topic):
            w.setVisible(template is None)  # opened from a template card: that one is already chosen
        tpl_row.addWidget(lbl_tpl)
        tpl_row.addWidget(self.cmb_template, 1)
        tpl_row.addWidget(self.ed_template_topic, 1)
        root.addLayout(tpl_row)

        # Section 2: Starter Language Cards (+ hidden QComboBox synced for compatibility)
        lang_hdr = QLabel("Starter language", form_pane)
        lang_hdr.setObjectName("fieldLabel")
        root.addWidget(lang_hdr)

        self.lang_combo = QComboBox(form_pane)
        self.lang_combo.setAccessibleName("Starter language")
        self.lang_combo.addItem("C (C17)", "c")
        if cpp_available:
            self.lang_combo.addItem("C++ (C++17)", "cpp")
        self.lang_combo.addItem("Python 3", "python")
        self.lang_combo.addItem("Empty (no starter code)", "")
        self.lang_combo.hide()
        self.lang_combo.currentIndexChanged.connect(self._sync_lang_cards_from_combo)

        lang_row = QHBoxLayout()
        lang_row.setSpacing(8)
        self._lang_cards: list[_LanguageCard] = []
        specs = [("C", "C17", "GCC / Clang", "c")]
        if cpp_available:
            specs.append(("C++", "C++17", "Modern C++", "cpp"))
        specs.extend([
            ("Py", "Python 3", "Instant run", "python"),
            ("∅", "Empty", "Blank folder", ""),
        ])
        for badge, ltitle, lsub, lid in specs:
            card = _LanguageCard(badge, ltitle, lsub, lid, form_pane)
            card.clicked.connect(lambda _c=False, lang=lid: self._select_language(lang))
            self._lang_cards.append(card)
            lang_row.addWidget(card, 1)
        root.addLayout(lang_row)
        self._code_widgets: list[QWidget] = [lang_hdr, *self._lang_cards]

        # Section 3: Presentation & Reference Card
        assets_card = QFrame(form_pane)
        assets_card.setObjectName("cardSurface")
        al = QVBoxLayout(assets_card)
        al.setContentsMargins(16, 14, 16, 14)
        al.setSpacing(10)

        lbl_deck = QLabel("Presentation deck (optional)", assets_card)
        lbl_deck.setObjectName("fieldLabel")
        al.addWidget(lbl_deck)

        deck_row = QHBoxLayout()
        deck_row.setSpacing(8)
        self.deck_edit = QLineEdit("", assets_card)
        self.deck_edit.setPlaceholderText("Attach a .pptx presentation file…")
        self.deck_edit.setAccessibleName("Presentation file path")
        self.deck_edit.setMinimumHeight(34)
        self.deck_edit.textChanged.connect(self._refresh_preview)
        btn_browse_deck = QPushButton("Choose .pptx…", assets_card)
        btn_browse_deck.setMinimumHeight(34)
        chrome.decorate(btn_browse_deck, "presentation")
        btn_browse_deck.clicked.connect(self._browse_deck)
        deck_row.addWidget(self.deck_edit, 1)
        deck_row.addWidget(btn_browse_deck)
        al.addLayout(deck_row)

        storage_box = QFrame(assets_card)
        storage_box.setObjectName("storageOption")
        srow = QHBoxLayout(storage_box)
        srow.setContentsMargins(12, 8, 12, 8)
        srow.setSpacing(16)
        self.rad_link = QRadioButton("Link original (never modified)", storage_box)
        self.rad_copy = QRadioButton("Copy into folder (portable)", storage_box)
        if default_link_or_copy == "copy":
            self.rad_copy.setChecked(True)
        else:
            self.rad_link.setChecked(True)
        self.rad_link.toggled.connect(self._refresh_preview)
        self.rad_copy.toggled.connect(self._refresh_preview)
        srow.addWidget(self.rad_link, 1)
        srow.addWidget(self.rad_copy, 1)
        al.addWidget(storage_box)
        self._deck_widgets: list[QWidget] = [lbl_deck, self.deck_edit, btn_browse_deck, storage_box]

        lbl_ref = QLabel("Reference solution (optional)", assets_card)
        lbl_ref.setObjectName("fieldLabel")
        al.addWidget(lbl_ref)

        ref_row = QHBoxLayout()
        ref_row.setSpacing(8)
        self.ref_edit = QLineEdit("", assets_card)
        self.ref_edit.setPlaceholderText("Optional reference solution (.c / .py) for live diffs…")
        self.ref_edit.setAccessibleName("Reference file path")
        self.ref_edit.setMinimumHeight(34)
        self.ref_edit.textChanged.connect(self._validate_inputs)
        btn_browse_ref = QPushButton("Choose Reference…", assets_card)
        btn_browse_ref.setMinimumHeight(34)
        chrome.decorate(btn_browse_ref, "code")
        btn_browse_ref.clicked.connect(self._browse_ref)
        ref_row.addWidget(self.ref_edit, 1)
        ref_row.addWidget(btn_browse_ref)
        al.addLayout(ref_row)
        self._code_widgets += [lbl_ref, self.ref_edit, btn_browse_ref]

        root.addWidget(assets_card)
        self._assets_card = assets_card

        # Cloud-sync / validation warning banner
        self.warn_frame = QFrame(form_pane)
        self.warn_frame.setObjectName("bannerWarning")
        wl = QHBoxLayout(self.warn_frame)
        wl.setContentsMargins(12, 8, 12, 8)
        wl.setSpacing(8)
        self.lbl_warn = QLabel("", self.warn_frame)
        self.lbl_warn.setWordWrap(True)
        wl.addWidget(self.lbl_warn, 1)
        self.warn_frame.hide()
        root.addWidget(self.warn_frame)

        root.addStretch(1)
        self.form_scroll.setWidget(form_pane)
        outer_lay.addWidget(self.form_scroll, 1)

        divider = QFrame(outer_pane)
        divider.setObjectName("hairline")
        outer_lay.addWidget(divider)

        footer_host = QWidget(outer_pane)
        footer = QHBoxLayout(footer_host)
        footer.setContentsMargins(28, 10, 28, 16)
        footer.setSpacing(10)
        # Kept for callers; the path itself now lives on the line under name/folder.
        self.lbl_dest_preview = QLabel("", footer_host)
        self.lbl_dest_preview.setObjectName("captionLabel")
        self.lbl_dest_preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_dest_preview.hide()
        footer.addStretch(1)
        self.lbl_progress = QLabel("", footer_host)
        self.lbl_progress.setObjectName("captionLabel")
        footer.addWidget(self.lbl_progress)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            footer_host,
        )
        self.btn_ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.btn_ok.setText("Create Project")
        self.btn_ok.setObjectName("primaryButton")
        self.btn_ok.setMinimumHeight(36)
        chrome.decorate(self.btn_ok, "sparkles", role="on-accent")
        btn_cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if btn_cancel is not None:
            btn_cancel.setObjectName("ghostButton")
            btn_cancel.setMinimumHeight(36)
        self.buttons.accepted.connect(self._on_accept)
        self.buttons.rejected.connect(self.reject)
        footer.addWidget(self.buttons)
        outer_lay.addWidget(footer_host)

        shell.addWidget(outer_pane, 1)

        self._sync_lang_cards_from_combo()
        self.select_workspace_type(CODE_AND_PRESENTATION)
        if template is not None:
            self.apply_template(template)
        self._validate_inputs()

    # -- template pre-selection (spec 2.1.2 / 2.3) ----------------------------------------
    @property
    def template_id(self) -> str:
        return str(getattr(self._template, "id", "") or "")

    def apply_template(self, template: object) -> None:
        """Show the template's name and thumbnail on the left and pre-select its workspace/language."""
        from ui.widgets.shared_chrome import ThumbnailCard

        self._template = template
        while self.showcase.template_slot.count():
            it = self.showcase.template_slot.takeAt(0)
            if it.widget() is not None:
                it.widget().deleteLater()
        cap = QLabel("TEMPLATE", self.showcase)
        cap.setObjectName("crumbSection")
        card = ThumbnailCard(
            str(getattr(template, "title", "")),
            str(getattr(template, "subtitle", "")),
            motif=str(getattr(template, "motif", "blank")),
            badge=str(getattr(template, "badge", "")),
            card_width=220,
            parent=self.showcase,
        )
        card.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        card.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.showcase.template_slot.addWidget(cap)
        self.showcase.template_slot.addWidget(card)
        self.template_card = card
        self.select_workspace_type(str(getattr(template, "workspace_type", CODE_AND_PRESENTATION)))
        lang = str(getattr(template, "language", ""))
        if workspace_type(self._workspace_type).uses_code:
            self._select_language(lang)
        suggested = str(getattr(template, "suggested_name", "") or "")
        if suggested:
            self.name_edit.setText(free_name(self.loc_edit.text(), suggested))
        self.setWindowTitle(f"New Project from Template: {getattr(template, 'title', '')}")

    # -- path line --------------------------------------------------------------------------
    @property
    def resolved_path(self) -> str:
        return self._resolved_path_full

    def _copy_resolved_path(self) -> None:
        from PySide6.QtWidgets import QApplication

        if self._resolved_path_full:
            QApplication.clipboard().setText(self._resolved_path_full)

    def _set_path_line(self, text: str, *, ok: bool) -> None:
        self.lbl_resolved_path.setProperty("state", "ok" if ok else "error")
        self.lbl_resolved_path.style().unpolish(self.lbl_resolved_path)
        self.lbl_resolved_path.style().polish(self.lbl_resolved_path)
        avail = max(120, self.lbl_resolved_path.width() or 360)
        shown = self.lbl_resolved_path.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, avail)
        self.lbl_resolved_path.setText(shown)
        self.lbl_resolved_path.setToolTip(text)
        self.btn_copy_path.setEnabled(ok)

    # The form needs about this much width; below it the showcase column gives way (1366x768 at 150%).
    FORM_MIN_WIDTH = 600

    def _form_width(self) -> int:
        """Width at which nothing in the form is cut off, scroll bar included."""
        return max(self.FORM_MIN_WIDTH, self.form_scroll.widget().minimumSizeHint().width() + 12)

    def _fit_showcase(self) -> None:
        wide_enough = self.width() - self.showcase.minimumWidth() >= self._form_width()
        if self.showcase.isVisibleTo(self) != wide_enough:
            self.showcase.setVisible(wide_enough)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_showcase()
        if hasattr(self, "lbl_resolved_path"):
            self._validate_inputs()

    # -- placement (spec 2.3): centred on the owner, clamped to the available screen ----------
    def place_on_screen(self) -> None:
        from ui.widgets.shared_chrome import clamp_dialog_to_screen

        owner = self.parentWidget()
        clamp_dialog_to_screen(self, owner.window() if owner is not None else None, preferred_height=636)

    def showEvent(self, event) -> None:  # noqa: N802
        if not getattr(self, "_placed", False):
            self._placed = True
            for child in (self, *self.findChildren(QWidget)):
                child.ensurePolished()  # the final fonts decide how wide the form is
            self.resize(max(self.width(), self.showcase.minimumWidth() + self._form_width()), self.height())
            self.place_on_screen()
        super().showEvent(event)
        colors = chrome.current_colors() or self._colors
        self._colors = colors
        self.showcase.set_theme(colors)
        apply_windows_titlebar_theme(self, is_dark_colors(colors))
        self._validate_inputs()
        from ui import motion

        motion.animate_dialog_open(self)

    def select_workspace_type(self, type_id: str) -> None:
        """P2-19: show only the fields that this kind of workspace uses."""
        wt = workspace_type(type_id)
        self._workspace_type = wt.id
        for card in self._type_cards:
            card.set_selected(card.lang_id == wt.id)
        for w in self._code_widgets:
            w.setVisible(wt.uses_code)
        for w in self._deck_widgets:
            w.setVisible(wt.uses_deck)
        self._assets_card.setVisible(wt.uses_code or wt.uses_deck)
        if hasattr(self, "btn_ok"):
            self._validate_inputs()
        if hasattr(self, "showcase"):
            from ui import motion

            prev_pix = self.showcase.grab() if (self.showcase.isVisible() and motion.duration_for("t-fast") > 0) else None
            self._refresh_preview()
            if prev_pix is not None:
                motion.crossfade_widget(self.showcase, prev_pix, token="t-fast")

    @property
    def workspace_type_id(self) -> str:
        return self._workspace_type

    def _on_template_changed(self) -> None:
        tid = self.selected_template_id()
        self.ed_template_topic.setEnabled(bool(tid))
        if tid:
            for tpl in BUILTIN_TEMPLATES:
                if tpl.id == tid:
                    # The template decides what kind of project it needs; the teacher can still change it.
                    if not tpl.language:
                        self.select_workspace_type(NOTES_ONLY)
                    elif not workspace_type(self._workspace_type).uses_code:
                        self.select_workspace_type(CODE_AND_PRESENTATION)
                    if tpl.language:
                        self._select_language(tpl.language)
                    if not self.ed_template_topic.text().strip():
                        self.ed_template_topic.setPlaceholderText(f"Topic (default: {tpl.default_topic})")
                    break

    def selected_template_id(self) -> str:
        return str(self.cmb_template.currentData() or "")

    def selected_topic(self) -> str:
        return self.ed_template_topic.text().strip()

    def _select_language(self, lang_id: str) -> None:
        idx = self.lang_combo.findData(lang_id)
        if idx >= 0:
            self.lang_combo.setCurrentIndex(idx)
        self._sync_lang_cards_from_combo()
        self._refresh_preview()

    def _sync_lang_cards_from_combo(self) -> None:
        cur = str(self.lang_combo.currentData() or "")
        for card in self._lang_cards:
            card.set_selected(card.lang_id == cur)
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        wt = workspace_type(getattr(self, "_workspace_type", CODE_AND_PRESENTATION))
        name = self.name_edit.text().strip()
        # P2-19: fields hidden for this workspace type are not used, so don't preview them.
        lang = str(self.lang_combo.currentData() or "") if wt.uses_code else ""
        deck_raw = self.deck_edit.text().strip() if wt.uses_deck else ""
        deck_name = Path(deck_raw).name if deck_raw else ""
        ref_raw = self.ref_edit.text().strip() if wt.uses_code else ""
        ref_name = Path(ref_raw).name if ref_raw else ""
        storage = "copy" if self.rad_copy.isChecked() else "link"
        self.showcase.preview.update_preview(
            project_name=name,
            language=lang,
            deck_name=deck_name,
            ref_name=ref_name,
            storage_mode=storage,
            colors=self._colors,
            is_dark=is_dark_colors(self._colors),
        )
        self.showcase.blueprint.update_blueprint(
            project_name=name,
            language=lang,
            deck_name=deck_name,
            ref_name=ref_name,
            storage_mode=storage,
            uses_code=wt.uses_code,
            uses_deck=wt.uses_deck,
        )

    @property
    def project_spec(self) -> Optional[ProjectSpec]:
        return self._result_spec

    @property
    def reference_path(self) -> Optional[Path]:
        return self._reference_path

    def _browse_location(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose Parent Folder", self.loc_edit.text())
        if chosen:
            self.loc_edit.setText(chosen)

    def _browse_deck(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Select PowerPoint Presentation",
            self.loc_edit.text(),
            "PowerPoint Presentations (*.pptx *.pptm)",
        )
        if chosen:
            self.deck_edit.setText(chosen)

    def _browse_ref(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Select Reference Source File",
            self.loc_edit.text(),
            "Source Files (*.c *.h *.cpp *.cc *.cxx *.hpp *.py)",
        )
        if chosen:
            self.ref_edit.setText(chosen)

    def _validate_inputs(self) -> None:
        name = self.name_edit.text().strip()
        loc = self.loc_edit.text().strip()
        valid = bool(name and loc)
        warn_msgs: list[str] = []
        name_error = ""
        if name:
            # Same rules the project service enforces, shown while typing instead of
            # failing after "Create" (illegal characters, CON/PRN/..., trailing dot, length).
            try:
                validate_name(name, what="project name")
            except AppError as exc:
                valid = False
                name_error = exc.safe_message
        ref_str = self.ref_edit.text().strip() if workspace_type(getattr(self, "_workspace_type", "")).uses_code else ""
        if ref_str and not Path(ref_str).is_file():
            valid = False
            warn_msgs.append(f"Reference file '{ref_str}' was not found. Choose a file or clear the field.")
        path_error = ""
        if valid:
            target = Path(loc) / name
            self._resolved_path_full = str(target)
            dest_str = f"Creates: {target}"
            self.lbl_dest_preview.setText(dest_str)
            self.lbl_dest_preview.setToolTip(str(target))
            if target.exists():
                valid = False
                path_error = f"A folder named “{name}” already exists there. Choose another name."
            provider = self._cloud_checker(Path(loc))
            if provider:
                warn_msgs.append(
                    f"Note: '{loc}' is inside a {provider}-synced folder. "
                    "Frequent compiler builds work fastest in a non-synced local folder."
                )
        else:
            self._resolved_path_full = ""
            self.lbl_dest_preview.setText("Enter a project name and destination folder.")
            if name_error:
                path_error = name_error  # the name problem shows inline on the path line
            elif name and loc:
                path_error = "Fix the problem below to continue."
            elif not name:
                path_error = "Enter a project name."
            else:
                path_error = "Choose a parent folder."
        if path_error:
            self._set_path_line(path_error, ok=False)
        else:
            self._set_path_line(self._resolved_path_full, ok=True)
        if warn_msgs:
            self.lbl_warn.setText("\n".join(warn_msgs))
            self.warn_frame.show()
        else:
            self.warn_frame.hide()
        self.btn_ok.setEnabled(valid and not self._submitting)
        self._refresh_preview()

    def _on_accept(self) -> None:
        if self._submitting or not self.btn_ok.isEnabled():
            return  # prevent double submission
        self._submitting = True
        self.btn_ok.setEnabled(False)
        self.lbl_progress.setText("Creating project…")
        wt = self._workspace_type
        pres = effective_deck(wt, self.deck_edit.text().strip() or None)
        ref_str = self.ref_edit.text().strip() if workspace_type(wt).uses_code else ""
        self._reference_path = Path(ref_str) if ref_str else None
        self._result_spec = ProjectSpec(
            name=self.name_edit.text().strip(),
            location=self.loc_edit.text().strip(),
            presentation_path=pres,
            presentation_mode="copy" if self.rad_copy.isChecked() else "link",
            workspace_type=wt,
            language=effective_language(wt, str(self.lang_combo.currentData() or "")),
        )
        self.accept()
