from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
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
    PRESENTATION_ONLY,
    WORKSPACE_TYPES,
    effective_deck,
    effective_language,
    workspace_type,
)
from ui import chrome
from ui.widgets.choice_card import ChoiceCard
from ui.widgets.dialog_shell import DialogShell

_TYPE_ICONS = {CODE_AND_PRESENTATION: "code", NOTES_ONLY: "book-open", PRESENTATION_ONLY: "presentation"}
_PURPOSE = "Name your lesson and choose what goes in it. You can change all of this later."
_LANGUAGES = (("c", "C17", "GCC or Clang"), ("cpp", "C++17", "Modern C++"), ("python", "Python 3", "Runs instantly"), ("", "Empty", "No starter file"))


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


class NewProjectDialog(DialogShell):
    """Name, folder, what the lesson is taught with, and what goes in it. The form scrolls; the buttons stay."""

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
        super().__init__("New project", _PURPOSE, parent=parent)
        self.setModal(True)
        self.setMinimumSize(660, 420)  # fits 1366x768 at 150% (911x512)
        self.resize(720, 550)
        self._template = template
        self._submitting = False
        self._cloud_checker = cloud_sync_checker
        self._result_spec: Optional[ProjectSpec] = None
        self._reference_path: Optional[Path] = None
        self._resolved_path_full = ""
        self._workspace_type = CODE_AND_PRESENTATION

        self.form_scroll = QScrollArea(self)
        self.form_scroll.setObjectName("bareScroll")
        self.form_scroll.setWidgetResizable(True)
        self.form_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.form_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._form = QWidget(self.form_scroll)
        self._form.setObjectName("bareBody")
        form = QVBoxLayout(self._form)
        form.setContentsMargins(0, 2, 0, 4)
        form.setSpacing(14)
        self.form_scroll.setWidget(self._form)
        self.body.addWidget(self.form_scroll, 1)

        form.addLayout(self._identity(default_parent_dir))
        form.addLayout(self._types())
        self._language_part = self._languages(cpp_available)
        form.addWidget(self._language_part)
        form.addLayout(self._contents(default_link_or_copy, template is None))
        self._ref_part = self._reference()
        form.addWidget(self._ref_part)
        self.warn_frame = QFrame(self._form)
        self.warn_frame.setObjectName("bannerWarning")
        warn = QHBoxLayout(self.warn_frame)
        warn.setContentsMargins(12, 8, 12, 8)
        self.lbl_warn = QLabel("", self.warn_frame)
        self.lbl_warn.setWordWrap(True)
        warn.addWidget(self.lbl_warn, 1)
        self.warn_frame.hide()
        form.addWidget(self.warn_frame)
        form.addStretch(1)
        self._footer()

        self._sync_lang_cards_from_combo()
        self.select_workspace_type(CODE_AND_PRESENTATION)
        if template is not None:
            self.apply_template(template)
        self._validate_inputs()

    # -- the parts of the form --------------------------------------------------------------
    def _part(self, label: str, parent: QWidget) -> tuple[QVBoxLayout, QLabel]:
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        lbl = QLabel(label, parent)
        lbl.setObjectName("formLabel")
        col.addWidget(lbl)
        return col, lbl

    def _identity(self, folder: Path) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        name, _ = self._part("Project name", self._form)
        self.name_edit = QLineEdit(free_name(folder, "Lecture_01"), self._form)
        self.name_edit.setPlaceholderText("e.g. Week03_Sorting")
        self.name_edit.setAccessibleName("Project name")
        self.name_edit.textChanged.connect(self._validate_inputs)
        name.addWidget(self.name_edit)
        where, _ = self._part("Folder", self._form)
        pick = QHBoxLayout()
        pick.setSpacing(8)
        self.loc_edit = QLineEdit(str(folder), self._form)
        self.loc_edit.setAccessibleName("Parent folder")
        self.loc_edit.textChanged.connect(self._validate_inputs)
        pick.addWidget(self.loc_edit, 1)
        pick.addWidget(self._plain_button("Browse", self._browse_location, "Choose the folder"))
        where.addLayout(pick)
        row.addLayout(name, 1)
        row.addLayout(where, 1)
        return row

    def _plain_button(self, text: str, press: Callable[[], None], name: str) -> QPushButton:
        button = QPushButton(text, self._form)
        button.setAccessibleName(name)
        button.setAutoDefault(False)
        button.clicked.connect(lambda _c=False: press())
        return button

    def _types(self) -> QVBoxLayout:
        col, _ = self._part("What will you teach with?", self._form)
        col.setSpacing(11)
        row = QHBoxLayout()
        row.setSpacing(12)
        self._type_cards: list[ChoiceCard] = []
        for wt in WORKSPACE_TYPES:
            card = ChoiceCard(_TYPE_ICONS[wt.id], wt.title, wt.subtitle, wt.id, self._form)
            card.setAccessibleName(f"Workspace type: {wt.title}")
            card.clicked.connect(lambda _c=False, tid=wt.id: self.select_workspace_type(tid))
            self._type_cards.append(card)
            row.addWidget(card, 1)
        col.addLayout(row)
        return col

    def _languages(self, cpp_available: bool) -> QWidget:
        host = QWidget(self._form)
        host.setObjectName("bareBody")
        col, lbl = self._part("Starter language", host)
        host.setLayout(col)
        col.removeWidget(lbl)
        col.setSpacing(11)
        head = QHBoxLayout()
        head.addWidget(lbl, 1)
        self.btn_add_ref = QPushButton("Add a reference solution", host)
        self.btn_add_ref.setObjectName("linkButton")
        self.btn_add_ref.setToolTip("A finished file (.c, .cpp or .py) to compare your code with while you teach")
        self.btn_add_ref.setAutoDefault(False)
        self.btn_add_ref.clicked.connect(self._show_reference)
        head.addWidget(self.btn_add_ref)
        col.addLayout(head)
        self.lang_combo = QComboBox(host)  # holds the choice; the cards show it
        self.lang_combo.hide()
        row = QHBoxLayout()
        row.setSpacing(12)
        self._lang_cards: list[ChoiceCard] = []
        for lang, title, line in _LANGUAGES:
            if lang == "cpp" and not cpp_available:
                continue
            self.lang_combo.addItem(title, lang)
            card = ChoiceCard("file-code" if lang else "folder-open", title, line, lang, host)
            card.setAccessibleName(f"{title} starter language")
            card.clicked.connect(lambda _c=False, choice=lang: self._select_language(choice))
            self._lang_cards.append(card)
            row.addWidget(card, 1)
        self.lang_combo.currentIndexChanged.connect(self._sync_lang_cards_from_combo)
        col.addLayout(row)
        return host

    def _contents(self, link_or_copy: str, offer_templates: bool) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        self._deck_part = QWidget(self._form)
        self._deck_part.setObjectName("bareBody")
        deck, _ = self._part("Slides (optional)", self._deck_part)
        self._deck_part.setLayout(deck)
        pick = QHBoxLayout()
        pick.setSpacing(8)
        self.deck_edit = QLineEdit("", self._deck_part)
        self.deck_edit.setPlaceholderText("A PowerPoint file")
        self.deck_edit.setAccessibleName("Presentation file path")
        self.deck_edit.textChanged.connect(self._on_deck_changed)
        pick.addWidget(self.deck_edit, 1)
        pick.addWidget(self._plain_button("Choose", self._browse_deck, "Choose slides"))
        deck.addLayout(pick)
        self._storage = QWidget(self._deck_part)
        self._storage.setObjectName("bareBody")
        store = QHBoxLayout(self._storage)
        store.setContentsMargins(0, 4, 0, 0)
        store.setSpacing(16)
        self.rad_link = QRadioButton("Use the original", self._storage)
        self.rad_link.setToolTip("The lesson points to your file. ReplSlide never changes it.")
        self.rad_copy = QRadioButton("Copy into the lesson", self._storage)
        self.rad_copy.setToolTip("The lesson folder can then be moved to another PC with its slides.")
        (self.rad_copy if link_or_copy == "copy" else self.rad_link).setChecked(True)
        store.addWidget(self.rad_link)
        store.addWidget(self.rad_copy)
        store.addStretch(1)
        self._storage.hide()
        deck.addWidget(self._storage)
        deck.addStretch(1)
        row.addWidget(self._deck_part, 1)

        self._template_part = QWidget(self._form)
        self._template_part.setObjectName("bareBody")
        col, _ = self._part("Lesson template", self._template_part)
        self._template_part.setLayout(col)
        self.cmb_template = QComboBox(self._template_part)
        self.cmb_template.setAccessibleName("Lesson template")
        self.cmb_template.addItem("None", "")
        for tpl in BUILTIN_TEMPLATES:
            self.cmb_template.addItem(f"{tpl.name} ({tpl.subject})", tpl.id)
        self.cmb_template.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        col.addWidget(self.cmb_template)
        self.ed_template_topic = QLineEdit("", self._template_part)
        self.ed_template_topic.setPlaceholderText("Lesson topic")
        self.ed_template_topic.setAccessibleName("Lesson template topic")
        self.ed_template_topic.hide()
        self.cmb_template.currentIndexChanged.connect(self._on_template_changed)
        col.addWidget(self.ed_template_topic)
        col.addStretch(1)
        self._template_part.setVisible(offer_templates)  # opened from a template card: that one is already chosen
        row.addWidget(self._template_part, 1)
        return row

    def _reference(self) -> QWidget:
        host = QWidget(self._form)
        host.setObjectName("bareBody")
        col, _ = self._part("Reference solution (optional)", host)
        host.setLayout(col)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.ref_edit = QLineEdit("", host)
        self.ref_edit.setPlaceholderText("A finished .c, .cpp or .py file to compare with")
        self.ref_edit.setAccessibleName("Reference file path")
        self.ref_edit.textChanged.connect(self._validate_inputs)
        row.addWidget(self.ref_edit, 1)
        row.addWidget(self._plain_button("Choose", self._browse_ref, "Choose a reference solution"))
        col.addLayout(row)
        host.hide()
        return host

    def _footer(self) -> None:
        self.lbl_resolved_path = QLabel("", self)
        self.lbl_resolved_path.setObjectName("resolvedPath")
        self.lbl_resolved_path.setAccessibleName("Project will be created at")
        self.lbl_resolved_path.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.buttons.addWidget(self.lbl_resolved_path, 1)
        self.btn_copy_path = QToolButton(self)
        self.btn_copy_path.setToolTip("Copy this path")
        self.btn_copy_path.setAccessibleName("Copy project path")
        chrome.decorate(self.btn_copy_path, "copy", size=14)
        self.btn_copy_path.clicked.connect(self._copy_resolved_path)
        self.buttons.addWidget(self.btn_copy_path)
        self.btn_cancel = self.add_button("Cancel", "ghostButton")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_ok = self.add_button("Create project", "primaryButton")
        self.btn_ok.clicked.connect(self._on_accept)

    # -- template pre-selection (spec 2.1.2 / 2.3) ----------------------------------------
    @property
    def template_id(self) -> str:
        return str(getattr(self._template, "id", "") or "")

    def apply_template(self, template: object) -> None:
        """Name the template and choose what it needs."""
        self._template = template
        title = str(getattr(template, "title", ""))
        self.set_purpose(f"Starts from the template “{title}”. You can change all of this later.")
        self.select_workspace_type(str(getattr(template, "workspace_type", CODE_AND_PRESENTATION)))
        if workspace_type(self._workspace_type).uses_code:
            self._select_language(str(getattr(template, "language", "")))
        suggested = str(getattr(template, "suggested_name", "") or "")
        if suggested:
            self.name_edit.setText(free_name(self.loc_edit.text(), suggested))
        self.setWindowTitle(f"New project from {title}")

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
        chrome.repolish((self.lbl_resolved_path,))
        self.lbl_resolved_path.setWordWrap(not ok)
        shown = f"Creates {text}" if ok else text
        if ok:
            avail = max(120, self.lbl_resolved_path.width())
            shown = self.lbl_resolved_path.fontMetrics().elidedText(shown, Qt.TextElideMode.ElideMiddle, avail)
        self.lbl_resolved_path.setText(shown)
        self.lbl_resolved_path.setToolTip(text)
        self.btn_copy_path.setVisible(ok)

    FORM_MIN_WIDTH = 600

    def _form_width(self) -> int:
        """Width at which nothing in the form is cut off, scroll bar included."""
        return max(self.FORM_MIN_WIDTH, self._form.minimumSizeHint().width() + 12)

    def _make_room(self) -> None:
        """Grow so that everything shows without scrolling, as far as the screen allows. It never shrinks by itself."""
        if not self.isVisible():
            return
        self._form.layout().activate()
        missing = self._form.minimumSizeHint().height() - self.form_scroll.viewport().height()
        if missing > 0:
            self.resize(self.width(), self.height() + missing)
            self._stay_on_screen()

    def _stay_on_screen(self) -> None:
        from ui.widgets.shared_chrome import clamp_dialog_to_screen

        owner = self.parentWidget()
        clamp_dialog_to_screen(self, owner.window() if owner is not None else None, preferred_height=self.height())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._validate_inputs()

    def showEvent(self, event) -> None:  # noqa: N802
        first = not getattr(self, "_placed", False)
        if first:
            self._placed = True
            for child in (self, *self.findChildren(QWidget)):
                child.ensurePolished()  # the final fonts decide how wide the form is
            self.resize(max(self.width(), self._form_width() + 48), self.height())
            self._stay_on_screen()
        super().showEvent(event)
        self._make_room()
        self._validate_inputs()
        if first:
            from ui import motion

            motion.animate_dialog_open(self)

    # -- choices ----------------------------------------------------------------------------
    def select_workspace_type(self, type_id: str) -> None:
        """P2-19: show only the fields that this kind of workspace uses."""
        wt = workspace_type(type_id)
        self._workspace_type = wt.id
        for card in self._type_cards:
            card.set_selected(card.lang_id == wt.id)
        self._language_part.setVisible(wt.uses_code)
        self._deck_part.setVisible(wt.uses_deck)
        self._ref_part.setVisible(wt.uses_code and self.btn_add_ref.isHidden())
        self._validate_inputs()
        self._make_room()

    @property
    def workspace_type_id(self) -> str:
        return self._workspace_type

    def _show_reference(self) -> None:
        self.btn_add_ref.hide()
        self._ref_part.show()
        self.ref_edit.setFocus()
        self._make_room()

    def _on_deck_changed(self, text: str) -> None:
        self._storage.setVisible(bool(text.strip()))
        self._make_room()

    def _on_template_changed(self) -> None:
        tid = self.selected_template_id()
        self.ed_template_topic.setVisible(bool(tid))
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
        self._make_room()

    def selected_template_id(self) -> str:
        return str(self.cmb_template.currentData() or "")

    def selected_topic(self) -> str:
        return self.ed_template_topic.text().strip()

    def _select_language(self, lang_id: str) -> None:
        idx = self.lang_combo.findData(lang_id)
        if idx >= 0:
            self.lang_combo.setCurrentIndex(idx)
        self._sync_lang_cards_from_combo()

    def _sync_lang_cards_from_combo(self) -> None:
        cur = str(self.lang_combo.currentData() or "")
        for card in self._lang_cards:
            card.set_selected(card.lang_id == cur)

    @property
    def project_spec(self) -> Optional[ProjectSpec]:
        return self._result_spec

    @property
    def reference_path(self) -> Optional[Path]:
        return self._reference_path

    def _browse_location(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose a folder", self.loc_edit.text())
        if chosen:
            self.loc_edit.setText(chosen)

    def _browse_deck(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Choose slides",
            self.loc_edit.text(),
            "PowerPoint Presentations (*.pptx *.pptm)",
        )
        if chosen:
            self.deck_edit.setText(chosen)

    def _browse_ref(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Choose a reference solution",
            self.loc_edit.text(),
            "Source Files (*.c *.h *.cpp *.cc *.cxx *.hpp *.py)",
        )
        if chosen:
            self.ref_edit.setText(chosen)

    def _problem(self) -> str:
        """What stops this project from being created, or nothing."""
        name, loc = self.name_edit.text().strip(), self.loc_edit.text().strip()
        if not name:
            return "Enter a project name."
        if not loc:
            return "Choose a folder."
        try:  # the project service's own rules, said while typing instead of after "Create"
            validate_name(name, what="project name")
        except AppError as exc:
            return exc.safe_message
        ref = self.ref_edit.text().strip() if workspace_type(self._workspace_type).uses_code else ""
        if ref and not Path(ref).is_file():
            if self._ref_part.isHidden():
                self._show_reference()
            return f"The reference file “{Path(ref).name}” was not found. Choose another, or clear the field."
        if (Path(loc) / name).exists():
            return f"A folder named “{name}” already exists there. Choose another name."
        return ""

    def _validate_inputs(self) -> None:
        if not hasattr(self, "btn_ok"):
            return  # still being built
        problem = self._problem()
        loc = self.loc_edit.text().strip()
        self._resolved_path_full = "" if problem else str(Path(loc) / self.name_edit.text().strip())
        self._set_path_line(problem or self._resolved_path_full, ok=not problem)
        self.btn_ok.setEnabled(not problem and not self._submitting)
        provider = self._cloud_checker(Path(loc)) if loc else None
        if provider:
            self.lbl_warn.setText(f"This folder is synced by {provider}. Code builds faster in a folder that is not synced.")
        if self.warn_frame.isHidden() == bool(provider):
            self.warn_frame.setVisible(bool(provider))
            self._make_room()

    def _on_accept(self) -> None:
        if self._submitting or not self.btn_ok.isEnabled():
            return  # prevent double submission
        self._submitting = True
        self.btn_ok.setEnabled(False)
        self.btn_ok.setText("Creating…")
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
