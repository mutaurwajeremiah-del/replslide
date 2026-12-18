"""Pause & Predict on screen (Build File 3.1.13).

* ``StartPredictDialog``: pick a question from AI Studio's ``polls/conceptest_poll.json`` or
  type one on the spot.
* ``PredictCardWindow``: the projector card - question and A/B/C options; the distribution
  only after Reveal; "Output matches B" after Run cue. Laid over the projector like the join
  slide, so the projector underneath is untouched.
* ``PredictPanel``: the lecturer's private view - counts (vote 1 vs vote 2), show-of-hands
  entry, the explanation note, Reveal, Vote again, Close. Lives in the Presenter View's right
  column during a show, else in a small tool window over the main window.
* ``MainWindowPredict``: the glue - Fixed projector while a round runs, program output to
  the service, the activity pressed state.
"""
from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Callable, Optional, Sequence

from PySide6.QtCore import QEvent, QObject, QRect, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

import ui.labels.presenter as L
from application.pause_predict import PredictViewState
from application.projector_layout import FOLLOW, normalize_source
from contracts.enums import RunState, StreamTag
from contracts.view_states import RunViewState
from domain.polls import PollResults
from domain.predict import PredictQuestion, load_questions
from ui import chrome
from ui.polls import _Bars

QUESTION_FILE = Path("polls") / "conceptest_poll.json"


def find_questions(root: Optional[Path]) -> tuple[PredictQuestion, ...]:
    """Questions from AI Studio's ConcepTest file in the project (and one folder down, where
    AI Studio writes lesson outputs)."""
    if root is None:
        return ()
    root = Path(root)
    files = [root / QUESTION_FILE] + sorted(root.glob(f"*/{QUESTION_FILE.as_posix()}"))
    out: list[PredictQuestion] = []
    seen = set()
    for f in files:
        for q in load_questions(f) if f.is_file() else ():
            key = (q.question, q.options)
            if key not in seen:
                seen.add(key)
                out.append(q)
    return tuple(out)


def parse_options(text: str) -> tuple[str, ...]:
    return tuple(line.strip() for line in str(text).splitlines() if line.strip())


# ---------------------------------------------------------------- start dialog

class StartPredictDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None, *, questions: Sequence[PredictQuestion] = ()) -> None:
        super().__init__(parent)
        self.setWindowTitle(L.ACTIVITIES["predict"])
        self._questions = tuple(questions)
        form = QFormLayout(self)
        self.pick = QComboBox(self)
        self.pick.addItem(L.PREDICT_TYPE_NEW)
        for q in self._questions:
            self.pick.addItem(q.question)
        self.pick.setAccessibleName("Saved questions")
        self.pick.setVisible(bool(self._questions))
        if self._questions:
            form.addRow("From lesson", self.pick)
        self.question = QLineEdit(self)
        self.question.setAccessibleName(L.PREDICT_QUESTION)
        self.question.setPlaceholderText("What does this program print?")
        form.addRow(L.PREDICT_QUESTION, self.question)
        self.options = QPlainTextEdit(self)
        self.options.setAccessibleName(L.PREDICT_OPTIONS)
        self.options.setPlaceholderText("[12, 8, 42]\n[8, 12, 42]\nIt crashes")
        self.options.setTabChangesFocus(True)
        form.addRow(L.PREDICT_OPTIONS, self.options)
        self.explanation = QPlainTextEdit(self)
        self.explanation.setAccessibleName(L.PREDICT_EXPLANATION)
        self.explanation.setTabChangesFocus(True)
        self.explanation.setMaximumHeight(80)
        form.addRow(L.PREDICT_EXPLANATION, self.explanation)
        self.lbl_error = QLabel("", self)
        self.lbl_error.setObjectName("mutedLabel")
        self.lbl_error.setWordWrap(True)
        form.addRow(self.lbl_error)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        self.btn_start = self.buttons.addButton(L.PREDICT_START, QDialogButtonBox.ButtonRole.AcceptRole)
        self.btn_start.setObjectName("primaryButton")
        self.btn_start.setDefault(True)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        self.pick.currentIndexChanged.connect(self._fill)
        if self._questions:
            self.pick.setCurrentIndex(1)

    def _fill(self, index: int) -> None:
        if index <= 0:
            return
        q = self._questions[index - 1]
        self.question.setText(q.question)
        self.options.setPlainText("\n".join(q.options))
        self.explanation.setPlainText(q.explanation)

    def values(self) -> tuple[str, tuple[str, ...], str]:
        return self.question.text().strip(), parse_options(self.options.toPlainText()), self.explanation.toPlainText().strip()

    def _accept(self) -> None:
        q, opts, _ = self.values()
        if not q:
            self.lbl_error.setText("Type the question students answer.")
            return
        if len(opts) < 2 or len({o.lower() for o in opts}) != len(opts):
            self.lbl_error.setText("Give at least two different options, one per line.")
            return
        self.accept()


# ---------------------------------------------------------------- projector card

def _as_results(st: PredictViewState) -> PollResults:
    counts = tuple((f"{a}  {o}", n) for a, o, n in zip(st.letters, st.options, st.shown))
    return PollResults("predict", "predict", st.question, st.options, counts, sum(st.shown), False, True)


class PredictCardWindow(QWidget):
    """Full-screen card on the projector. Showing it never takes the keyboard from the laptop."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setObjectName("predictCard")
        self.setAccessibleName("Pause & Predict question on the projector")
        self.setWindowTitle(L.PREDICT_CARD_TITLE)
        self._follow: Optional[QWidget] = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(48, 32, 48, 32)
        lay.setSpacing(14)
        self.lbl_title = QLabel(L.PREDICT_CARD_TITLE, self)
        self.lbl_title.setObjectName("predictMuted")
        lay.addWidget(self.lbl_title)
        self.lbl_question = QLabel("", self)
        self.lbl_question.setWordWrap(True)
        lay.addWidget(self.lbl_question)
        self.lbl_options = QLabel("", self)
        self.lbl_options.setWordWrap(True)
        self.lbl_options.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.lbl_options)
        self.bars = _Bars(self)
        self.bars.setAccessibleName("Prediction results")
        lay.addWidget(self.bars, 1)
        self.lbl_match = QLabel("", self)
        self.lbl_match.setObjectName("chipSuccess")
        lay.addWidget(self.lbl_match, 0, Qt.AlignmentFlag.AlignLeft)
        self.lbl_hint = QLabel(L.PREDICT_CARD_HINT, self)
        self.lbl_hint.setObjectName("predictMuted")
        self.lbl_hint.setWordWrap(True)
        lay.addWidget(self.lbl_hint)
        lay.addStretch(0)

    def apply(self, st: PredictViewState) -> None:
        self.lbl_question.setText(st.question)
        rows = "<br>".join(f"<b>{escape(a)}</b>&nbsp;&nbsp;{escape(o)}" for a, o in zip(st.letters, st.options))
        self.lbl_options.setText(rows)
        self.lbl_options.setVisible(not st.revealed)
        self.bars.results = _as_results(st) if st.revealed else None
        self.bars.setVisible(st.revealed)
        self.bars.update()
        text = ""
        if st.revealed and st.match_text:
            text = L.output_matches(st.letters[st.matched]) if st.matched is not None else L.PREDICT_NO_MATCH
        self.lbl_match.setText(text)
        self.lbl_match.setVisible(bool(text))
        self.lbl_hint.setVisible(not st.revealed)

    def apply_colors(self, colors: dict) -> None:
        bg = colors.get("surface", "black")
        fg = colors.get("text", "white")
        muted = colors.get("text-muted", fg)
        self.setStyleSheet(
            f"QWidget#predictCard {{ background: {bg}; }}"
            f" QLabel {{ color: {fg}; background: transparent; }}"
            f" QLabel#predictMuted {{ color: {muted}; }}"
        )
        self.setAutoFillBackground(True)

    def _fit_fonts(self) -> None:
        h = max(240, self.height())
        for label, share, bold in ((self.lbl_title, 0.035, False), (self.lbl_question, 0.06, True),
                                   (self.lbl_options, 0.05, False), (self.lbl_match, 0.045, True),
                                   (self.lbl_hint, 0.028, False), (self.bars, 0.04, False)):
            f = QFont(label.font())
            f.setPixelSize(max(12, int(h * share)))
            f.setBold(bold)
            label.setFont(f)

    def show_on(self, rect: QRect, follow: Optional[QWidget] = None) -> None:
        if self._follow is not None and self._follow is not follow:
            self._follow.removeEventFilter(self)
        self._follow = follow
        if follow is not None:
            follow.installEventFilter(self)
        self.setGeometry(rect)
        self._fit_fonts()
        self.show()
        self.raise_()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is self._follow and self.isVisible() and event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            self.setGeometry(self._follow.geometry())
        return False

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_fonts()


# ---------------------------------------------------------------- lecturer panel

class PredictPanel(QFrame):
    revote_requested = Signal()
    reveal_requested = Signal(bool)
    hands_changed = Signal(tuple)
    card_requested = Signal(bool)
    close_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("cardSurface")
        self.setAccessibleName(L.ACTIVITIES["predict"])
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)
        body = QWidget(scroll)
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)
        head = QHBoxLayout()
        cap = QLabel(L.ACTIVITIES["predict"].upper(), body)
        cap.setObjectName("captionLabel")
        head.addWidget(cap)
        self.lbl_students = QLabel("", body)
        self.lbl_students.setObjectName("chip")
        head.addWidget(self.lbl_students)
        head.addStretch(1)
        self.btn_close = QPushButton(L.PREDICT_CLOSE, body)
        self.btn_close.setObjectName("ghostButton")
        self.btn_close.clicked.connect(self.close_requested.emit)
        head.addWidget(self.btn_close)
        lay.addLayout(head)
        self.lbl_question = QLabel("", body)
        self.lbl_question.setWordWrap(True)
        lay.addWidget(self.lbl_question)
        self.lbl_private = QLabel(L.PREDICT_PRIVATE, body)
        self.lbl_private.setObjectName("mutedLabel")
        self.lbl_private.setWordWrap(True)
        lay.addWidget(self.lbl_private)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(2)
        lay.addLayout(self.grid)
        self.lbl_match = QLabel("", body)
        self.lbl_match.setObjectName("chipSuccess")
        lay.addWidget(self.lbl_match, 0, Qt.AlignmentFlag.AlignLeft)
        self.lbl_why = QLabel("", body)
        self.lbl_why.setWordWrap(True)
        self.lbl_why.setAccessibleName(L.PREDICT_WHY)
        lay.addWidget(self.lbl_why)
        row = QGridLayout()  # two per row: fits the Presenter View's right column at 911x512
        row.setHorizontalSpacing(4)
        row.setVerticalSpacing(4)
        self.btn_revote = QPushButton(L.PREDICT_REVOTE, body)
        self.btn_revote.setToolTip(L.PREDICT_REVOTE)
        self.btn_revote.clicked.connect(self.revote_requested.emit)
        self.btn_reveal = QPushButton(L.PREDICT_REVEAL, body)
        self.btn_reveal.setObjectName("primaryButton")
        self.btn_reveal.clicked.connect(lambda: self.reveal_requested.emit(not self._revealed))
        self.btn_hands = QPushButton(L.PREDICT_HANDS, body)
        self.btn_hands.setCheckable(True)
        self.btn_hands.setToolTip(L.PREDICT_HANDS_TIP)
        self.btn_hands.toggled.connect(self._show_hands)
        self.btn_card = QPushButton(L.PREDICT_SHOW_CARD, body)
        self.btn_card.setCheckable(True)
        self.btn_card.setChecked(True)
        self.btn_card.toggled.connect(self.card_requested.emit)
        row.addWidget(self.btn_reveal, 0, 0)
        row.addWidget(self.btn_hands, 0, 1)
        row.addWidget(self.btn_revote, 1, 0, 1, 2)
        row.addWidget(self.btn_card, 2, 0, 1, 2)
        lay.addLayout(row)
        lay.addStretch(1)
        self._revealed = False
        self._rows: list[tuple[QLabel, QLabel, QLabel, QSpinBox]] = []
        self._hands_visible = False
        self._head = (QLabel("", body), QLabel(L.VOTE_1, body), QLabel(L.VOTE_2, body), QLabel(L.PREDICT_HANDS, body))
        for i, w in enumerate(self._head):
            w.setObjectName("captionLabel")
            self.grid.addWidget(w, 0, i)
        self._body = body
        self.state = PredictViewState()

    def _ensure_rows(self, n: int) -> None:
        while len(self._rows) < n:
            r = len(self._rows) + 1
            opt, v1, v2 = QLabel("", self._body), QLabel("", self._body), QLabel("", self._body)
            opt.setWordWrap(True)
            spin = QSpinBox(self._body)
            spin.setRange(0, 999)
            spin.setAccessibleName(f"Hands for option {chr(64 + r)}")
            spin.valueChanged.connect(self._emit_hands)
            for c, w in enumerate((opt, v1, v2, spin)):
                self.grid.addWidget(w, r, c)
            self._rows.append((opt, v1, v2, spin))
        for i, row in enumerate(self._rows):
            for w in row[:3]:
                w.setVisible(i < n)
            row[3].setVisible(i < n and self._hands_visible)

    def _show_hands(self, on: bool) -> None:
        self._hands_visible = bool(on)
        self._head[3].setVisible(self._hands_visible)
        self._ensure_rows(len(self.state.options))

    def _emit_hands(self, *_a) -> None:
        if self._applying:
            return
        n = len(self.state.options)
        self.hands_changed.emit(tuple(self._rows[i][3].value() for i in range(n)))

    _applying = False

    def apply(self, st: PredictViewState) -> None:
        self.state = st
        if not st.active:
            return
        self._applying = True
        try:
            if st.phones:
                self.lbl_students.setText(L.students_connected(st.students) if st.students else L.PREDICT_NO_STUDENTS)
            else:
                self.lbl_students.setText(L.PREDICT_PHONES_OFF)
            self.lbl_question.setText(f"<b>{escape(st.question)}</b>")
            self._ensure_rows(len(st.options))
            two = st.vote2 is not None
            self._head[2].setVisible(two)
            self._head[3].setVisible(self._hands_visible)
            v1 = st.vote1 or tuple(0 for _ in st.options)
            for i, (a, o) in enumerate(zip(st.letters, st.options)):
                opt, l1, l2, _spin = self._rows[i]
                mark = " ✓" if st.matched == i else ""
                opt.setText(f"<b>{escape(a)}</b>  {escape(o)}{mark}")
                l1.setText(str(v1[i]))
                l2.setText(str(st.vote2[i]) if two else "")
                l2.setVisible(two)
            if not self._hands_visible:
                for row in self._rows:
                    row[3].blockSignals(True)
                    row[3].setValue(0)
                    row[3].blockSignals(False)
            self._revealed = st.revealed
            self.btn_reveal.setText(L.PREDICT_HIDE if st.revealed else L.PREDICT_REVEAL)
            self.btn_revote.setEnabled(st.phase == "vote1")
            self.lbl_private.setVisible(not st.revealed)
            text = ""
            if st.match_text:
                text = L.output_matches(st.letters[st.matched]) if st.matched is not None else L.PREDICT_NO_MATCH
            self.lbl_match.setText(text)
            self.lbl_match.setObjectName("chipSuccess" if st.matched is not None else "chip")
            self.lbl_match.style().unpolish(self.lbl_match)
            self.lbl_match.style().polish(self.lbl_match)
            self.lbl_match.setVisible(bool(text))
            self.lbl_why.setText(f"<b>{L.PREDICT_WHY}:</b> {escape(st.explanation)}" if st.explanation else "")
            self.lbl_why.setVisible(bool(st.explanation))
        finally:
            self._applying = False


# ---------------------------------------------------------------- main window glue

class _ShowWatch(QObject):
    """Calls ``fn`` when the watched window is shown or hidden."""

    def __init__(self, fn: Callable[[], None]) -> None:
        super().__init__()
        self._fn = fn

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802
        if ev.type() in (QEvent.Type.Show, QEvent.Type.Hide):
            self._fn()
        return False


class MainWindowPredict:
    """Runs one Pause & Predict round from the Presenter View (Activities row), the main
    window, or Ctrl+Shift+Q."""

    def __init__(self, window) -> None:
        self.w = window
        c = self.c = window.controller
        self.card = PredictCardWindow(window)
        self.panel = PredictPanel()
        self.panel.revote_requested.connect(c.predict.revote)
        self.panel.reveal_requested.connect(c.predict.reveal)
        self.panel.hands_changed.connect(c.predict.set_hands)
        self.panel.card_requested.connect(self._card_wanted)
        self.panel.close_requested.connect(self.end)
        self.float_host = QDialog(window)
        self.float_host.setWindowTitle(L.ACTIVITIES["predict"])
        self.float_host.setModal(False)
        QVBoxLayout(self.float_host).setContentsMargins(0, 0, 0, 0)
        self.float_host.rejected.connect(self.end)
        self.choose: Callable[[StartPredictDialog], bool] = lambda d: d.exec() == QDialog.DialogCode.Accepted
        self._restore_follow = False
        self._card_on = True
        self._watched = None
        self._watch = _ShowWatch(self._replace)
        self._run_id: Optional[str] = None
        self._run_ignore: Optional[str] = None
        self._last_run_id: Optional[str] = None
        self._out: list[str] = []
        self._pending = ""
        from application.polls import PollViewState

        c.bus.subscribe(PredictViewState, self._apply)
        c.bus.subscribe(PollViewState, self._hide_poll_panel)
        c.bus.subscribe(RunViewState, self._on_run)

    @property
    def active(self) -> bool:
        return self.c.predict.round is not None

    # -- start / end
    def start(self) -> bool:
        if self.active:
            self._place_panel()
            return True
        dlg = StartPredictDialog(self.w, questions=find_questions(self.c.projects.root))
        if not self.choose(dlg):
            return False
        q, opts, why = dlg.values()
        self._run_ignore = self._last_run_id  # only runs started after the question count
        self._run_id, self._out, self._pending = None, [], ""
        self._fix_projector()
        try:
            self.c.predict.start(q, opts, why)
        except ValueError as exc:
            self.w.toast.show_toast(str(exc))
            self._unfix_projector()
            return False
        self._card_on = True
        self.panel.btn_card.setChecked(True)
        self._place_panel()
        return True

    def end(self) -> None:
        if not self.active:
            return
        path = self.c.predict.end()
        if path:
            self.w.toast.show_toast(L.PREDICT_SAVED)
        elif self.c.predict.last_save_error:
            self.w.toast.show_toast(L.PREDICT_NOT_SAVED)

    def toggle(self) -> bool:
        if self.active:
            self.end()
            return False
        return self.start()

    # -- the projector stays put while students think
    def _fix_projector(self) -> None:
        s = self.c.settings
        self._restore_follow = False
        if normalize_source(s.get("display.projector_source")) == FOLLOW:
            s.set("display.projector_source", self.w.stage_mode_window.projector_layout.source)
            self._restore_follow = True

    def _unfix_projector(self) -> None:
        if self._restore_follow:
            self._restore_follow = False
            self.c.settings.set("display.projector_source", FOLLOW)

    # -- where things go
    def _card_target(self):
        stage = self.w.stage_mode_window
        if stage.isVisible():
            return stage.geometry(), stage
        s = self.c.settings
        geom = self.w.display_manager.select_stage_geometry(
            preferred_name=str(s.get("presentation.stage_display") or "primary"),
            stage_on_external=bool(s.get("display.stage_on_external")),
        )
        return geom, None

    def _card_wanted(self, on: bool) -> None:
        self._card_on = bool(on)
        self._sync_card(self.c.predict.view_state())

    def _sync_card(self, st: PredictViewState) -> None:
        if not st.active or not self._card_on:
            self.card.hide()
            return
        self.card.apply(st)
        if not self.card.isVisible():
            self.card.apply_colors(chrome.current_colors())
            rect, follow = self._card_target()
            self.card.show_on(rect, follow)
            own = self.w.screen()
            if own is not None and not own.geometry().intersects(rect):
                self.w.activateWindow()

    def _presenter_view(self):
        p = getattr(self.w, "presenter", None)
        view = getattr(p, "view", None)
        if view is None or not hasattr(view, "host_predict"):
            return None
        if self._watched is not view:
            self._watched = view
            view.installEventFilter(self._watch)
        return view if view.isVisible() else None

    def _replace(self) -> None:
        if self.active:
            from PySide6.QtCore import QTimer

            QTimer.singleShot(0, self._place_panel)  # after the show/hide settles

    def _place_panel(self) -> None:
        view = self._presenter_view()
        if view is not None:
            self.float_host.hide()
            view.host_predict(self.panel)
        else:
            pv = getattr(getattr(self.w, "presenter", None), "view", None)
            if pv is not None and hasattr(pv, "host_predict") and self.panel.parent() is pv.predict_host:
                pv.host_predict(None)
            lay = self.float_host.layout()
            if self.panel.parent() is not self.float_host:
                self.panel.setParent(self.float_host)
                lay.addWidget(self.panel)
            self.panel.show()
            self.float_host.resize(520, 360)
            self.float_host.show()
            self.float_host.raise_()

    # -- events
    def _apply(self, st: PredictViewState) -> None:
        self.panel.apply(st)
        self._sync_card(st)
        if not st.active:
            self.float_host.hide()
            view = getattr(getattr(self.w, "presenter", None), "view", None)
            if view is not None and hasattr(view, "host_predict"):
                view.host_predict(None)
            self._unfix_projector()
        self._hide_poll_panel()
        presenter = getattr(self.w, "presenter", None)
        if presenter is not None:
            presenter.sync_header()

    def _hide_poll_panel(self, *_a) -> None:
        polls_ui = getattr(self.w, "polls_ui", None)
        if polls_ui is not None and self.active:
            polls_ui.panel.hide()  # the round's poll is shown in the Pause & Predict panel

    def _on_run(self, st: RunViewState) -> None:
        if st.run_id:
            self._last_run_id = st.run_id
        if not self.active or not st.run_id or st.run_id == self._run_ignore:
            return
        if st.run_id != self._run_id:
            self._run_id, self._out, self._pending = st.run_id, [], ""
        self._out.extend(ln.text for ln in st.output_stream if ln.stream == StreamTag.STDOUT)
        self._pending = st.pending_text
        if st.state == RunState.FINISHED:
            text = "\n".join(self._out + ([self._pending] if self._pending else []))
            self._run_ignore, self._run_id = st.run_id, None
            self.c.predict.record_output(text)

    def current(self) -> Optional[str]:
        """The activity running now, for the Presenter View's pressed state."""
        if self.active:
            return "predict"
        polls = getattr(self.c, "polls", None)
        return "poll" if polls is not None and polls.poll is not None else None
