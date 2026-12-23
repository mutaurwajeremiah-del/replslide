"""Poll UI (P3-25): start a poll, and a results panel on the Stage. Bars stay hidden until the
lecturer presses Reveal (students never see counts before that either)."""
from __future__ import annotations

from dataclasses import replace
from html import escape
from typing import Optional

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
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
import ui.labels.presenter as PL
from ui import chrome
from ui.activity_card import ActivityCardWindow, CardHost
from ui.chart_style import (
    gradient_pair,
    horizontal_bar_gradient,
    is_dark_surface,
    rounded_right_bar_path,
    token_color,
)
from ui.file_colors import palette_gradient_hex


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
        acc = token_color(colors, "accent", self.palette().color(self.palette().ColorRole.Highlight))
        fg = token_color(colors, "text", self.palette().color(self.palette().ColorRole.Text))
        muted = token_color(colors, "text-muted", fg)
        surface = token_color(colors, "surface", self.palette().color(self.backgroundRole()))
        dark = is_dark_surface(colors, surface)
        track_c = token_color(
            colors,
            "chart-track",
            surface.lighter(130) if dark else surface.darker(108),
        )
        track_c.setAlpha(165)

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        fm = QFontMetricsF(p.font())
        n = len(r.counts)
        row_h = max(18.0, min(36.0, self.height() / max(1, n)))
        label_w = min(220.0, self.width() * 0.38)
        right_gutter = 84.0
        track_w = max(20.0, self.width() - label_w - right_gutter)
        top = max(1, max(c for _, c in r.counts))
        total_votes = sum(c for _, c in r.counts)

        for i, (label, count) in enumerate(r.counts):
            y = i * row_h
            bar_h = max(10.0, row_h - 10.0)
            bar_y = y + (row_h - bar_h) / 2.0
            rad = min(5.0, bar_h * 0.4)

            p.setPen(fg)
            lbl = fm.elidedText(label, Qt.TextElideMode.ElideRight, max(12.0, label_w - 10.0))
            p.drawText(QRectF(0, y, label_w - 10.0, row_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, lbl)

            track_rect = QRectF(label_w, bar_y, track_w, bar_h)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(track_c)
            p.drawRoundedRect(track_rect, rad, rad)

            s_hex, e_hex = palette_gradient_hex(i, colors)
            c_start = QColor(s_hex) if s_hex else acc
            c_end = QColor(e_hex) if e_hex else c_start
            if not c_start.isValid():
                c_start, c_end = gradient_pair(acc, colors)

            w = track_w * count / top
            if count > 0 and w > 0.5:
                bar_rect = QRectF(label_w, bar_y, max(4.0, w), bar_h)
                bar_path = rounded_right_bar_path(bar_rect, min(rad, bar_rect.width() * 0.5))
                p.setBrush(horizontal_bar_gradient(bar_rect, c_start, c_end, dark=dark))
                p.drawPath(bar_path)
                if count == top:
                    p.setPen(QPen(c_end.lighter(125), 1.2))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawPath(bar_path)

            pct = int(round(100.0 * count / total_votes)) if total_votes > 0 else 0
            p.setPen(fg if count == top else muted)
            p.drawText(QRectF(label_w + track_w + 8.0, y, right_gutter - 10.0, row_h), Qt.AlignmentFlag.AlignVCenter, f"{count} ({pct}%)")
        p.end()

    def bar_count(self) -> int:
        return len(self.results.counts) if self.results and self.results.revealed else 0


class PollCardWindow(ActivityCardWindow):
    """The poll's question on the projector, then its results after Show results."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__("Poll", parent)
        self.setAccessibleName("Poll question on the projector")
        self.bars.setAccessibleName("Poll results")

    def apply(self, r: PollResults) -> None:
        letters = [(chr(65 + i), o) for i, o in enumerate(r.options)]
        shown = r
        if r.options:  # the letters students voted with
            shown = replace(r, counts=tuple((f"{a}  {label}", n) for (a, _o), (label, n) in zip(letters, r.counts)))
        self.lbl_title.setText(KINDS[r.kind])
        hint = PL.POLL_CLOSED_HINT if not r.open else PL.POLL_CARD_HINT if r.options else PL.POLL_CARD_TYPE_HINT
        self.set_content(r.question, letters, hint=hint, results=shown if r.revealed else None,
                         note=PL.POLL_NO_ANSWERS if r.revealed and not r.counts else "")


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
        self.card = PollCardWindow(window)
        self._card_host = CardHost(window, self.card)
        self.card_on = True
        self._poll_id = ""
        self.card.dismissed.connect(lambda: self.show_card(False))
        c.bus.subscribe(PollViewState, self.panel.apply)
        c.bus.subscribe(PollViewState, self._sync_card)
        c.bus.subscribe(ShareViewState, self._on_share)
        self.choose = lambda d: d.exec() == QDialog.DialogCode.Accepted

    def show_card(self, on: bool) -> None:
        self.card_on = bool(on)
        self._sync_card(self.c.polls.view_state())

    def _sync_card(self, st: PollViewState) -> None:
        r = st.results
        if r is not None and r.poll_id != self._poll_id:  # every new poll starts on the projector
            self._poll_id, self.card_on = r.poll_id, True
        if r is None or not self.card_on or self.c.predict.round is not None:  # Pause & Predict has its own card
            self._card_host.hide()
            return
        self.card.apply(r)
        self._card_host.show()

    def _on_share(self, st: ShareViewState) -> None:
        if not st.active and self.c.polls.poll is not None:
            self.c.polls.end()  # no share, no poll

    def start(self) -> bool:
        if not self.c.share.active:
            self.w.toast.show_toast("Start Classroom Share first (Classroom → Share), then start a poll.")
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
