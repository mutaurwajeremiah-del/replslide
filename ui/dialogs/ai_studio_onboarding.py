"""AI Studio setup guide (first open, or the "Setup Guide" button).

Four short steps: what AI Studio does and what stays private; how AI should help (offline, an API
key, a local Ollama model, or a free chatbot account by copy-and-paste); your usual audience and
teaching style; then a capability test or an offline sample lesson. Every choice is written into
the AI Studio form, so the guide never hides a setting the teacher cannot see afterwards.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

PATHS = (
    ("offline", "Offline only: no AI account, nothing leaves this computer", "local_offline"),
    ("openai", "My OpenAI API key (text and pictures)", "openai_compatible"),
    ("anthropic", "My Anthropic (Claude) API key", "anthropic"),
    ("gemini", "My Google Gemini API key (text and pictures)", "gemini"),
    ("ollama", "A local model with Ollama on this computer", "ollama_local"),
    ("bridge", "My free ChatGPT / Claude / Gemini account (copy and paste, no key)", "local_offline"),
)
SAMPLE_PROMPT = (
    "Prepare a 50-minute introductory lecture on eigenvalues for first-year applied mathematics students, "
    "with intuition, a worked example, a Python demo and a poll."
)


class AIStudioOnboarding(QDialog):
    def __init__(self, studio, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent or studio)
        self.setWindowTitle("AI Studio Setup Guide")
        self.resize(620, 420)
        self.studio = studio
        root = QVBoxLayout(self)
        self.lbl_step = QLabel(self)
        self.lbl_step.setObjectName("captionLabel")
        root.addWidget(self.lbl_step)
        self.pages = QStackedWidget(self)
        root.addWidget(self.pages, 1)
        self.pages.addWidget(self._page_welcome())
        self.pages.addWidget(self._page_path())
        self.pages.addWidget(self._page_style())
        self.pages.addWidget(self._page_try())
        nav = QHBoxLayout()
        self.btn_back = QPushButton("Back", self)
        self.btn_next = QPushButton("Next", self)
        self.btn_next.setObjectName("primaryButton")
        self.btn_skip = QPushButton("Skip Guide", self)
        nav.addWidget(self.btn_skip)
        nav.addStretch(1)
        nav.addWidget(self.btn_back)
        nav.addWidget(self.btn_next)
        root.addLayout(nav)
        self.btn_back.clicked.connect(lambda: self.go(self.pages.currentIndex() - 1))
        self.btn_next.clicked.connect(self._next)
        self.btn_skip.clicked.connect(self.reject)
        self.go(0)

    # -- pages --------------------------------------------------------------------------------

    def _page_welcome(self) -> QWidget:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        text = QLabel(
            "<h3>Welcome to AI Studio</h3>"
            "<p>Say what your lecture is about. AI Studio plans it and builds real, editable files: a "
            "PowerPoint deck, Python and C++ demos, a lesson plan, speaker notes and a poll, then checks them.</p>"
            "<p>You can attach your own notes, handouts or slides, add free-licensed pictures and videos, "
            "and ask which ReplSlide features suit the lesson. AI pictures can come from a free service "
            "(Cloudflare or Pollinations, chosen in the Research tab) whichever AI writes the slides.</p>"
            "<p><b>Privacy:</b> it works offline. Nothing is sent to an online AI unless you allow it, and "
            "every time it shows you the exact text first. API keys are kept in Windows Credential Manager, "
            "never in project files.</p>",
            w,
        )
        text.setWordWrap(True)
        lay.addWidget(text)
        lay.addStretch(1)
        return w

    def _page_path(self) -> QWidget:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("<h3>How should AI help?</h3>", w))
        self.path_group = QButtonGroup(self)
        self.path_buttons = {}
        current = str(self.studio.cmb_provider.currentData())
        for key, label, pid in PATHS:
            rb = QRadioButton(label, w)
            self.path_group.addButton(rb)
            self.path_buttons[key] = rb
            lay.addWidget(rb)
            if pid == current and key != "bridge" and not any(b.isChecked() for b in self.path_buttons.values()):
                rb.setChecked(True)
        self.ed_key = QLineEdit(w)
        self.ed_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_key.setPlaceholderText("Paste the API key here (saved to Windows Credential Manager)")
        lay.addWidget(self.ed_key)
        note = QLabel("A key is optional: offline mode and the free-account path need none. You can change this later in the Create tab.", w)
        note.setWordWrap(True)
        note.setObjectName("captionLabel")
        lay.addWidget(note)
        lay.addStretch(1)
        return w

    def _page_style(self) -> QWidget:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("<h3>Your usual class</h3>", w))
        form = QFormLayout()
        s = self.studio
        self.ed_audience = QLineEdit(s.ed_audience.text(), w)
        form.addRow("Audience:", self.ed_audience)
        self.cmb_band = QComboBox(w)
        for i in range(s.cmb_band.count()):
            self.cmb_band.addItem(s.cmb_band.itemText(i), s.cmb_band.itemData(i))
        self.cmb_band.setCurrentIndex(s.cmb_band.currentIndex())
        form.addRow("Learner level:", self.cmb_band)
        self.cmb_mode = QComboBox(w)
        for i in range(s.cmb_mode.count()):
            self.cmb_mode.addItem(s.cmb_mode.itemText(i), s.cmb_mode.itemData(i))
        self.cmb_mode.setCurrentIndex(s.cmb_mode.currentIndex())
        form.addRow("Teaching style:", self.cmb_mode)
        self.spn_duration = QSpinBox(w)
        self.spn_duration.setRange(5, 240)
        self.spn_duration.setValue(s.spn_duration.value())
        form.addRow("Lesson length (min):", self.spn_duration)
        lay.addLayout(form)
        lay.addStretch(1)
        return w

    def _page_try(self) -> QWidget:
        w = QWidget(self)
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("<h3>Try it</h3>", w))
        self.lbl_try = QLabel("", w)
        self.lbl_try.setWordWrap(True)
        lay.addWidget(self.lbl_try)
        self.btn_sample = QPushButton("Build a Sample Lesson (offline)", w)
        self.btn_sample.clicked.connect(self._build_sample)
        self.btn_test = QPushButton("Test My Connection", w)
        self.btn_test.clicked.connect(self._test)
        lay.addWidget(self.btn_sample)
        lay.addWidget(self.btn_test)
        lay.addStretch(1)
        return w

    # -- navigation ---------------------------------------------------------------------------

    def go(self, index: int) -> None:
        from ui import motion

        index = max(0, min(self.pages.count() - 1, index))
        direction = 1 if index >= self.pages.currentIndex() else -1
        motion.animate_stack_slide(self.pages, index, direction=direction)
        self.lbl_step.setText(f"Step {index + 1} of {self.pages.count()}")
        self.btn_back.setEnabled(index > 0)
        last = index == self.pages.count() - 1
        self.btn_next.setText("Finish" if last else "Next")
        if last:
            online = self.chosen_path() not in ("offline", "bridge")
            self.btn_test.setVisible(online)
            self.lbl_try.setText(
                "Build the sample to see every artifact AI Studio makes, or test your key: it checks text, "
                "the JSON format ReplSlide needs, and whether pictures are possible."
                if online
                else "Build the sample to see every artifact AI Studio makes, all offline."
                + (" Then use the Free Account tab to draft with your chatbot." if self.chosen_path() == "bridge" else "")
            )

    def _next(self) -> None:
        if self.pages.currentIndex() == 1:
            self.apply_path()
        if self.pages.currentIndex() == 2:
            self.apply_style()
        if self.pages.currentIndex() == self.pages.count() - 1:
            self.accept()
            return
        self.go(self.pages.currentIndex() + 1)

    def chosen_path(self) -> str:
        return next((k for k, b in self.path_buttons.items() if b.isChecked()), "offline")

    def apply_path(self) -> None:
        s = self.studio
        key = self.chosen_path()
        pid = dict((k, p) for k, _l, p in PATHS)[key]
        idx = s.cmb_provider.findData(pid)
        if idx >= 0:
            s.cmb_provider.setCurrentIndex(idx)
        if key not in ("offline", "bridge"):
            s.chk_external.setChecked(True)
        secret = self.ed_key.text().strip()
        if secret and key in ("openai", "anthropic", "gemini"):
            s.ed_api_key.setText(secret)
            s._save_api_key()
            self.ed_key.clear()
        if key == "bridge":
            s.show_tab("Free Account")

    def apply_style(self) -> None:
        s = self.studio
        s.ed_audience.setText(self.ed_audience.text().strip() or s.ed_audience.text())
        s.cmb_band.setCurrentIndex(self.cmb_band.currentIndex())
        s.cmb_mode.setCurrentIndex(self.cmb_mode.currentIndex())
        s.spn_duration.setValue(self.spn_duration.value())

    def _build_sample(self) -> None:
        s = self.studio
        offline = s.cmb_provider.findData("local_offline")
        if offline >= 0:
            s.cmb_provider.setCurrentIndex(offline)
        s.prompt_edit.setPlainText(SAMPLE_PROMPT)
        self.accept()
        s._run_full_build()

    def _test(self) -> None:
        self.accept()
        self.studio._test_connection()
