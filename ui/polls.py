"""Poll UI (P3-25): start a poll, and a results panel on the Stage. Bars stay hidden until the
lecturer presses Reveal (students never see counts before that either)."""
from __future__ import annotations

from html import escape
from typing import Optional

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from application.classroom_share import ShareViewState
from application.polls import PollViewState
from domain.polls import KINDS, PollResults
from ui import chrome


class StartPollDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None, *, question: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("Start Poll")
        self.resize(480, 380)
        lay = QVBoxLayout(self)
        self.kind = QComboBox(self)
        for k, label in KINDS.items():
            self.kind.addItem(label, k)
        lay.addWidget(self.kind)
        lay.addWidget(QLabel("Question:", self))
        self.question = QLineEdit(question, self)
        self.question.setPlaceholderText("What does this program print?")
        lay.addWidget(self.question)
        lay.addWidget(QLabel("Options, one per line (leave empty for a short typed answer):", self))
        self.options = QPlainTextEdit(self)
        self.options.setPlaceholderText("3\n6\n9\nIt does not compile")
        lay.addWidget(self.options, 1)
        note = QLabel("Students answer anonymously on the Classroom Share page. Only the totals are kept.", self)
        note.setObjectName("captionLabel")
        note.setWordWrap(True)
        lay.addWidget(note)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        ok = btns.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText("Start Poll")
        ok.setObjectName("primaryButton")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def values(self):
        opts = [l for l in self.options.toPlainText().splitlines() if l.strip()]
        return self.question.text(), str(self.kind.currentData()), opts


class _Bars(QWidget):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.results: Optional[PollResults] = None
        self.setMinimumHeight(60)
        self.setAccessibleName("Poll results")

    def paintEvent(self, _e) -> None:  # noqa: N802
        r = self.results
        if r is None or not r.revealed or not r.counts:
            return
        colors = chrome.current_colors()
        acc = QColor(colors.get("accent") or self.palette().color(self.palette().ColorRole.Highlight))
        fg = QColor(colors.get("text") or self.palette().color(self.palette().ColorRole.Text))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        n = len(r.counts)
        row_h = max(16.0, min(34.0, self.height() / max(1, n)))
        label_w = min(220.0, self.width() * 0.4)
        top = max(1, max(c for _, c in r.counts))
        for i, (label, count) in enumerate(r.counts):
            y = i * row_h
            p.setPen(fg)
            p.drawText(QRectF(0, y, label_w - 8, row_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, label)
            w = (self.width() - label_w - 60) * count / top
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(acc)
            p.drawRoundedRect(QRectF(label_w, y + 4, max(2.0, w), row_h - 8), 3, 3)
            p.setPen(fg)
            p.drawText(QRectF(label_w + w + 6, y, 54, row_h), Qt.AlignmentFlag.AlignVCenter, str(count))
        p.end()

    def bar_count(self) -> int:
        return len(self.results.counts) if self.results and self.results.revealed else 0


class PollStagePanel(QFrame):
    """Floats over the bottom of the Stage while a poll runs."""

    def __init__(self, stage: QWidget) -> None:
        super().__init__(stage)
        self.setObjectName("cardSurface")
        self.setAutoFillBackground(True)
        lay = QVBoxLayout(self)
        head = QHBoxLayout()
        self.lbl = QLabel("", self)
        self.lbl.setWordWrap(True)
        head.addWidget(self.lbl, 1)
        self.btn_reveal = QPushButton("Reveal Results", self)
        self.btn_reveal.setObjectName("primaryButton")
        self.btn_close = QPushButton("Close Voting", self)
        self.btn_save = QPushButton("Save Totals", self)
        self.btn_end = chrome.tool_button(self, icon="x", tip="End poll")
        self.btn_end.setAccessibleName("End poll")
        for b in (self.btn_reveal, self.btn_close, self.btn_save, self.btn_end):
            head.addWidget(b)
        lay.addLayout(head)
        self.bars = _Bars(self)
        lay.addWidget(self.bars, 1)
        self.hide()
        stage.installEventFilter(self)

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802 - keep docked to the stage bottom
        from PySide6.QtCore import QEvent

        if obj is self.parentWidget() and ev.type() == QEvent.Type.Resize:
            self._place()
        return False

    def _place(self) -> None:
        p = self.parentWidget()
        h = min(int(p.height() * 0.55), 90 + 30 * max(1, self.bars.bar_count()))
        self.setGeometry(12, p.height() - h - 12, p.width() - 24, h)

    def apply(self, st: PollViewState) -> None:
        r = st.results
        self.setVisible(r is not None)
        if r is None:
            return
        self.bars.results = r
        state = "open" if r.open else "closed"
        self.lbl.setText(f"<b>{KINDS[r.kind]}</b> · {escape(r.question)}<br>{r.total} answer{'s' if r.total != 1 else ''} · voting {state}")
        self.btn_reveal.setText("Hide Results" if r.revealed else "Reveal Results")
        self.btn_close.setEnabled(r.open)
        self.btn_save.setToolTip("Append the totals (no identities) to .pw/poll_results.jsonl")
        self._place()
        self.raise_()
        self.bars.update()


class MainWindowPolls:
    def __init__(self, window) -> None:
        self.w = window
        c = self.c = window.controller
        self.panel = PollStagePanel(window.stage)
        self.panel.btn_reveal.clicked.connect(lambda: c.polls.reveal(not (c.polls.poll and c.polls.poll.revealed)))
        self.panel.btn_close.clicked.connect(c.polls.close)
        self.panel.btn_save.clicked.connect(self.save)
        self.panel.btn_end.clicked.connect(c.polls.end)
        c.bus.subscribe(PollViewState, self.panel.apply)
        c.bus.subscribe(ShareViewState, self._on_share)
        self.choose = lambda d: d.exec() == QDialog.DialogCode.Accepted

    def _on_share(self, st: ShareViewState) -> None:
        if not st.active and self.c.polls.poll is not None:
            self.c.polls.end()  # no share, no poll

    def start(self) -> bool:
        if not self.c.share.active:
            self.w.toast.show_toast("Start Classroom Share first (Tools → Start Classroom Share…), then start a poll.")
            return False
        dlg = StartPollDialog(self.w)
        if not self.choose(dlg):
            return False
        q, kind, opts = dlg.values()
        try:
            self.c.polls.start(q, kind, opts)
        except Exception as exc:
            self.w.toast.show_toast(str(exc))
            return False
        return True

    def save(self) -> None:
        path = self.c.polls.save_results()
        if path:
            self.w.toast.show_toast("Poll totals saved (no names or devices).")
