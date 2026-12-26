"""AI Studio's Welcome window ("Setup guide").

Four short steps: what AI Studio does and what stays private; how AI should help (offline, a key, a model
on this computer, or a free chatbot account by copy and paste); the usual class; then a connection test or
an offline sample lesson. Every choice is written into AI Studio itself, so nothing set here is hidden later.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QComboBox, QGridLayout, QLineEdit, QVBoxLayout, QWidget

from ui import ai_studio_parts as parts
from ui.widgets.card_rows import CardRow, RowCard
from ui.widgets.choice_box import Choice, ChoiceBox
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.length_picker import LengthBox

PATHS = (
    ("offline", "Offline draft", "No AI. Nothing leaves this computer", "local_offline"),
    ("bridge", "My free ChatGPT, Claude or Gemini account", "Copy and paste, no key", "local_offline"),
    ("gemini", "Gemini", "Google, needs a key. Text and pictures", "gemini"),
    ("anthropic", "Claude", "Anthropic, needs a key", "anthropic"),
    ("openai", "OpenAI", "Needs a key. Text and pictures", "openai_compatible"),
    ("ollama", "Ollama", "AI that runs on this computer", "ollama_local"),
)
KEYED = ("openai", "anthropic", "gemini")
SAMPLE_PROMPT = (
    "Prepare a 50-minute introductory lecture on eigenvalues for first-year applied mathematics students, "
    "with intuition, a worked example, a Python demo and a poll."
)
TITLES = ("Welcome to AI Studio", "How should AI help?", "Your usual class", "Try it")


class AIStudioOnboarding(DialogShell):
    def __init__(self, studio, parent: Optional[QWidget] = None) -> None:
        super().__init__(TITLES[0], "Step 1 of 4", parent=parent or studio)
        self.studio = studio
        self.setFixedWidth(540)
        self.pages = [self._page_welcome(), self._page_path(), self._page_style(), self._page_try()]
        for page in self.pages:
            page.layout().setContentsMargins(0, 0, 0, 0)
            self.body.addWidget(page)
        self.btn_skip = self.add_button("Skip", "ghostButton", name="Skip the guide")
        self.buttons.addStretch(1)
        self.btn_back = self.add_button("Back", "plainButton")
        self.btn_next = self.add_button("Next", "primaryButton")
        self.btn_back.clicked.connect(lambda: self.go(self.step - 1))
        self.btn_next.clicked.connect(self._next)
        self.btn_skip.clicked.connect(self.reject)
        self.step = 0
        self.go(0)

    # -- pages --------------------------------------------------------------------------------

    def _page_welcome(self) -> QWidget:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        card = RowCard(w)
        for icon, name, line in (
            ("sparkles", "Builds real, editable files", "Slides, demos, a lesson plan, notes and a poll"),
            ("link", "Uses your own material", "Attach notes, handouts or slides"),
            ("shield-check", "Private by default", "It asks before sending anything and shows you the exact text"),
        ):
            card.add_row(CardRow(icon, name, line, card))
        lay.addWidget(card)
        return w

    def _page_path(self) -> QWidget:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setSpacing(2)
        self.path_buttons: dict[str, parts.ServiceRow] = {}
        current = self.studio.cmb_provider.currentData()
        for key, name, line, _service in PATHS:
            row = parts.ServiceRow(Choice(name, key, line), w)
            row.clicked.connect(lambda _c=False, r=row: r.setChecked(True))
            row.toggled.connect(lambda on, k=key: on and self._on_path(k))
            self.path_buttons[key] = row
            lay.addWidget(row)
        self.lbl_key = parts.label("Key, kept safe by Windows", w)
        self.ed_key = QLineEdit(w)
        self.ed_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_key.setPlaceholderText("Paste it here, or add it later")
        self.ed_key.setAccessibleName("Key")
        lay.addSpacing(8)
        lay.addWidget(self.lbl_key)
        lay.addSpacing(4)
        lay.addWidget(self.ed_key)
        self.path_buttons[next((k for k, _n, _l, p in PATHS if p == current), "offline")].setChecked(True)
        return w

    def _page_style(self) -> QWidget:
        w = QWidget(self)
        grid = QGridLayout(w)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(4)
        s = self.studio
        self.ed_audience = QLineEdit(s.guide_class(), w)
        self.cmb_band = self._copy_of(s.cmb_band, w)
        self.cmb_mode = self._copy_of(s.cmb_mode, w)
        self.spn_duration = LengthBox(s.spn_duration.value(), w)
        for name, field, row, column, wide in (
            ("Who they are", self.ed_audience, 0, 0, 2), ("Level", self.cmb_band, 3, 0, 1),
            ("Teaching approach", self.cmb_mode, 3, 1, 1), ("Lesson length", self.spn_duration, 6, 0, 2),
        ):
            field.setAccessibleName(name)
            grid.addWidget(parts.label(name, w), row, column, 1, wide)
            grid.addWidget(field, row + 1, column, 1, wide)
        for row in (2, 5):
            grid.setRowMinimumHeight(row, 6)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        return w

    @staticmethod
    def _copy_of(box: QComboBox, parent: QWidget) -> QComboBox:
        """The same menu, own words included, so passing through the guide changes nothing by itself."""
        if isinstance(box, ChoiceBox):
            copy = ChoiceBox(box.choices, name=box.accessibleName(), own_name=box.own_name, own_hint=box.own_hint,
                             own_example=box.own_example, field=True, parent=parent)
            copy.choose(box.currentData())
            copy.set_own_words(box.own_words())
            return copy
        copy = QComboBox(parent)
        for i in range(box.count()):
            copy.addItem(box.itemText(i), box.itemData(i))
        copy.setCurrentIndex(box.currentIndex())
        return copy

    def _page_try(self) -> QWidget:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.setSpacing(12)
        self.lbl_try = parts.label("", w, "bodyText", wrap=True)
        lay.addWidget(self.lbl_try)
        self.btn_sample = parts.button("Build a sample lesson, offline", w, icon="play")
        self.btn_sample.clicked.connect(self._build_sample)
        self.btn_test = parts.button("Test the connection", w, icon="activity")
        self.btn_test.clicked.connect(self._test)
        lay.addWidget(self.btn_sample)
        lay.addWidget(self.btn_test)
        return w

    # -- moving through it ----------------------------------------------------------------------

    def go(self, index: int) -> None:
        self.step = max(0, min(len(self.pages) - 1, index))
        last = self.step == len(self.pages) - 1
        for i, page in enumerate(self.pages):
            page.setVisible(i == self.step)
        self.lbl_title.setText(TITLES[self.step])
        self.set_purpose(f"Step {self.step + 1} of {len(self.pages)}")
        self.btn_back.setVisible(self.step > 0)
        self.btn_skip.setVisible(not last)
        self.btn_next.setText("Finish" if last else "Next")
        if last:
            path = self.chosen_path()
            self.btn_test.setVisible(path not in ("offline", "bridge"))
            self.lbl_try.setText(
                "A sample shows you everything AI Studio makes. Nothing is sent."
                + (" After that, describe your own lesson and follow the steps under it." if path == "bridge" else "")
                + (" The test checks your key, and whether pictures are possible." if path in KEYED else "")
            )
        self.fit_height()

    def _next(self) -> None:
        if self.step == 1:
            self.apply_path()
        elif self.step == 2:
            self.apply_style()
        elif self.step == len(self.pages) - 1:
            self.accept()
            return
        self.go(self.step + 1)

    def _on_path(self, key: str) -> None:
        for k, row in self.path_buttons.items():
            if k != key:
                row.setChecked(False)
        for w in (self.lbl_key, self.ed_key):
            w.setVisible(key in KEYED)
        if self.isVisible():
            self.fit_height()

    def chosen_path(self) -> str:
        return next((k for k, b in self.path_buttons.items() if b.isChecked()), "offline")

    # -- writing the choices into AI Studio ---------------------------------------------------------

    def _use_service(self, service: str) -> None:
        index = self.studio.cmb_provider.findData(service)
        if index >= 0:
            self.studio.cmb_provider.setCurrentIndex(index)

    def apply_path(self) -> None:
        s = self.studio
        key = self.chosen_path()
        self._use_service(next(p for k, _n, _l, p in PATHS if k == key))
        if key not in ("offline", "bridge"):
            s.chk_external.setChecked(True)
        secret = self.ed_key.text().strip()
        if secret and key in KEYED:
            s.ed_api_key.setText(secret)
            s._save_api_key()
        self.ed_key.clear()
        if key == "bridge":
            s.guide_web_account()

    def apply_style(self) -> None:
        s = self.studio
        s.set_guide_class(self.ed_audience.text().strip() or s.guide_class())
        for mine, theirs in ((self.cmb_band, s.cmb_band), (self.cmb_mode, s.cmb_mode)):
            if isinstance(mine, ChoiceBox):
                theirs.set_own_words("")
                theirs.choose(mine.currentData())
                theirs.set_own_words(mine.own_words())
            else:
                theirs.setCurrentIndex(mine.currentIndex())
        s.spn_duration.setValue(self.spn_duration.value())

    def _build_sample(self) -> None:
        self._use_service("local_offline")
        self.accept()
        self.studio.guide_build(SAMPLE_PROMPT)

    def _test(self) -> None:
        self.accept()
        self.studio._test_connection()
