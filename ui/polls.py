"""Poll UI (P3-25): start a poll, and a results panel on the Stage. Bars stay hidden until the
lecturer presses Reveal (students never see counts before that either)."""
from __future__ import annotations

from dataclasses import replace
from html import escape
from typing import Optional

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from application.classroom_share import ShareViewState
from application.polls import PollViewState
from domain.polls import KINDS, PollResults
import ui.labels.presenter as PL
from ui import chrome
from ui.activity_card import ActivityCardWindow, CardHost, ShowWatch, answered
from ui.chart_style import (
    gradient_pair,
    horizontal_bar_gradient,
    is_dark_surface,
    rounded_right_bar_path,
    token_color,
)
from ui.dialogs.help_dialogs import field
from ui.file_colors import palette_gradient_hex
from ui.widgets.answer_rows import AnswerRows
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.info_line import InfoLine


class StartPollDialog(DialogShell):
    def __init__(self, parent: Optional[QWidget] = None, *, question: str = "") -> None:
        super().__init__("Start a poll", "Answers are anonymous. Only the totals are kept.", parent=parent)
        self.setFixedWidth(500)
        self.kind = QComboBox(self)
        self.kind.setAccessibleName("Type of poll")
        for k, label in KINDS.items():
            self.kind.addItem(label, k)
        self.body.addLayout(field("Type", self.kind, self))
        self.question = QLineEdit(question, self)
        self.question.setAccessibleName("Question")
        self.question.setPlaceholderText("What does this program print?")
        self.body.addLayout(field("Question", self.question, self))
        self.answers = AnswerRows(self)
        self.answers.set_hint("Leave these empty for a short typed answer")
        self.body.addLayout(field("Answers", self.answers, self))
        self.lbl_error = InfoLine("", "warning", parent=self)
        self.lbl_error.hide()
        self.body.addWidget(self.lbl_error)
        self.body.addStretch(1)
        self.buttons.addStretch(1)
        self.add_button("Cancel", "ghostButton").clicked.connect(self.reject)
        self.btn_start = self.add_button("Start poll", "primaryButton")
        self.btn_start.clicked.connect(self._start)
        self.answers.resized.connect(self.fit_height)
        self.fit_height()

    def values(self):
        return self.question.text().strip(), str(self.kind.currentData()), self.answers.texts()

    def _start(self) -> None:
        question, _kind, answers = self.values()
        if not question:
            wrong = "Type the question first."
        elif len(answers) == 1:
            wrong = "Give at least two answers, or none for a short typed one."
        elif len({a.lower() for a in answers}) != len(answers):
            wrong = "Two answers are the same."
        else:
            self.accept()
            return
        self.lbl_error.say(wrong, "warning")
        self.lbl_error.show()
        self.fit_height()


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

    def apply(self, r: PollResults, joined: int = 0) -> None:
        letters = [(chr(65 + i), o) for i, o in enumerate(r.options)]
        shown = r
        if r.options:  # the letters students voted with
            shown = replace(r, counts=tuple((f"{a}  {label}", n) for (a, _o), (label, n) in zip(letters, r.counts)))
        hint = PL.POLL_CLOSED_HINT if not r.open else PL.POLL_CARD_HINT if r.options else PL.POLL_CARD_TYPE_HINT
        self.set_content(r.question, letters, hint=hint, results=shown if r.revealed else None,
                         note=PL.POLL_NO_ANSWERS if r.revealed and not r.counts else "",
                         count=answered(r.total, joined))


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
        self.btn_reveal = QPushButton(PL.PREDICT_REVEAL, self)
        self.btn_reveal.setObjectName("primaryButton")
        self.btn_close = QPushButton(PL.POLL_CLOSE, self)
        self.btn_save = QPushButton(PL.POLL_SAVE, self)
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
        self.btn_reveal.setText(PL.PREDICT_HIDE if r.revealed else PL.PREDICT_REVEAL)
        self.btn_close.setEnabled(r.open)
        self.btn_save.setToolTip("Append the totals (no identities) to .pw/poll_results.jsonl")
        self._place()
        self.raise_()
        self.bars.update()


class PollPanel(QFrame):
    """The lecturer's own view of the poll, in Presenter View: votes as they come in, and the
    buttons. The counts are on the projector only after Show results."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("cardSurface")
        self.setAccessibleName("Poll")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 6, 8, 6)
        outer.setSpacing(4)
        head = QHBoxLayout()
        cap = QLabel("POLL", self)
        cap.setObjectName("captionLabel")
        head.addWidget(cap)
        self.lbl_total = QLabel("", self)
        self.lbl_total.setObjectName("chip")
        head.addWidget(self.lbl_total)
        head.addStretch(1)
        self.btn_end = QPushButton(PL.POLL_END, self)
        self.btn_end.setObjectName("ghostButton")
        head.addWidget(self.btn_end)
        outer.addLayout(head)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setMinimumHeight(48)
        self._body = QWidget(scroll)
        scroll.setWidget(self._body)
        self._grid = QGridLayout(self._body)
        self._grid.setContentsMargins(0, 0, 8, 0)
        self._grid.setHorizontalSpacing(12)
        self._grid.setVerticalSpacing(2)
        self._grid.setColumnStretch(0, 1)
        self.lbl_question = QLabel("", self._body)
        self.lbl_question.setWordWrap(True)
        self._grid.addWidget(self.lbl_question, 0, 0, 1, 2)
        self.lbl_private = QLabel(PL.PREDICT_PRIVATE, self._body)
        self.lbl_private.setObjectName("mutedLabel")
        self.lbl_private.setWordWrap(True)
        self._grid.addWidget(self.lbl_private, 1, 0, 1, 2)
        self._grid.setRowStretch(99, 1)
        outer.addWidget(scroll, 1)
        self.rows: list[tuple[QLabel, QLabel]] = []
        foot = QGridLayout()
        foot.setHorizontalSpacing(4)
        foot.setVerticalSpacing(4)
        self.btn_reveal = QPushButton(PL.PREDICT_REVEAL, self)
        self.btn_reveal.setObjectName("primaryButton")
        self.btn_close = QPushButton(PL.POLL_CLOSE, self)
        self.btn_card = QPushButton(PL.PREDICT_SHOW_CARD, self)
        self.btn_card.setCheckable(True)
        self.btn_save = QPushButton(PL.POLL_SAVE, self)
        for i, b in enumerate((self.btn_reveal, self.btn_close, self.btn_card, self.btn_save)):
            foot.addWidget(b, i // 2, i % 2)
        outer.addLayout(foot)

    def apply(self, r: PollResults, card_on: bool) -> None:
        self.lbl_question.setText(f"<b>{escape(r.question)}</b>")
        self.lbl_total.setText(PL.answers(r.total, r.open))
        self.lbl_private.setVisible(not r.revealed)
        while len(self.rows) < len(r.counts):
            row = (QLabel("", self._body), QLabel("", self._body))
            row[0].setWordWrap(True)
            row[1].setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            for col, w in enumerate(row):
                self._grid.addWidget(w, 2 + len(self.rows), col)
            self.rows.append(row)
        for i, row in enumerate(self.rows):
            on = i < len(r.counts)
            if on:
                label, n = r.counts[i]
                letter = f"<b>{chr(65 + i)}</b>  " if r.options else ""
                row[0].setText(f"{letter}{escape(label)}")
                row[1].setText(str(n))
            for w in row:
                w.setVisible(on)
        self.btn_reveal.setText(PL.PREDICT_HIDE if r.revealed else PL.PREDICT_REVEAL)
        self.btn_close.setEnabled(r.open)
        self.btn_card.setChecked(card_on)


class MainWindowPolls:
    def __init__(self, window) -> None:
        self.w = window
        c = self.c = window.controller
        self.panel = PollStagePanel(window.stage)
        self.presenter_panel = PollPanel(window)
        self.presenter_panel.hide()
        for panel in (self.panel, self.presenter_panel):
            panel.btn_reveal.clicked.connect(lambda: c.polls.reveal(not (c.polls.poll and c.polls.poll.revealed)))
            panel.btn_close.clicked.connect(c.polls.close)
            panel.btn_save.clicked.connect(self.save)
            panel.btn_end.clicked.connect(c.polls.end)
        self.presenter_panel.btn_card.clicked.connect(self.show_card)
        self._watch = ShowWatch(lambda: QTimer.singleShot(0, self.panel, self._place_presenter_panel))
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

    def _place_presenter_panel(self) -> None:
        r = self.c.polls.view_state().results
        view = self._watch.presenter_view(self.w)
        if r is None or view is None or self.c.predict.round is not None:
            pv = getattr(getattr(self.w, "presenter", None), "view", None)
            if pv is not None and hasattr(pv, "release_activity"):
                pv.release_activity(self.presenter_panel)
            return
        self.presenter_panel.apply(r, self.card_on)
        view.host_activity(self.presenter_panel)

    def _sync_card(self, st: PollViewState) -> None:
        r = st.results
        if r is not None and r.poll_id != self._poll_id:  # every new poll starts on the projector
            self._poll_id, self.card_on = r.poll_id, True
        self._place_presenter_panel()
        if r is None or not self.card_on or self.c.predict.round is not None:  # Pause & Predict has its own card
            self._card_host.hide()
            return
        self.card.apply(r, self.c.share.view_state().devices)
        self._card_host.show()

    def _on_share(self, st: ShareViewState) -> None:
        if not st.active and self.c.polls.poll is not None:
            self.c.polls.end()  # no share, no poll

    def start(self) -> bool:
        if not self.c.share.active:
            self.w.toast.show_toast("Start sharing with the class first, so students can answer on their phones.")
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
