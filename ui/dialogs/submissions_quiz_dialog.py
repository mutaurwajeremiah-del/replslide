"""The lecturer's Student Work window: code students hand in, and class quizzes (R3-7).

It stays open beside the main window while teaching. Nothing here runs a student's program:
"Open a copy in the editor" puts an unnamed copy in the editor, where Run is the lecturer's choice
and has the usual time and memory limits."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from application.classroom_share import ShareViewState
from application.submissions import QuizService, StudentWorkViewState, SubmissionService
from contracts.errors import AppError
from domain.polls import PollResults
from domain.submissions import CodeSubmission
from ui import chrome
from ui.polls import _Bars
from ui.widgets.card_list import CardList
from ui.widgets.card_rows import CardRow
from ui.widgets.controls import Switch
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.info_line import InfoLine

NEED_SHARE = "Start sharing with the class first, so students can join on their phones."
NO_QUIZ = "Open a quiz file. AI Studio makes one with every lesson, in the lesson\u2019s polls folder."
NOTHING_YET = "No code has been handed in yet."


class SubmissionsQuizDialog(DialogShell):
    def __init__(
        self,
        submissions: SubmissionService,
        quizzes: QuizService,
        *,
        share_active: Callable[[], bool] = lambda: False,
        push_to_phones: Callable[[], object] = lambda: None,
        compare_with: Callable[[], Tuple[str, str]] = lambda: ("", ""),
        open_copy: Callable[[str], None] = lambda _sub_id: None,
        quiz_folder: Callable[[], str] = lambda: "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__("Student work", parent=parent)
        self._subs = submissions
        self._quizzes = quizzes
        self._share_active = share_active
        self._push = push_to_phones
        self._compare_with = compare_with
        self._open_copy = open_copy
        self._quiz_folder = quiz_folder
        self._items: dict[str, CodeSubmission] = {}
        self._lines: dict[str, int] = {}
        self.setModal(False)
        self.setMinimumWidth(640)
        self.resize(820, 486)
        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._build_code_tab(), "Student code")
        self.tabs.addTab(self._build_quiz_tab(), "Quiz")
        self.body.addWidget(self.tabs, 1)

        self.accepting = QWidget(self.tabs)
        side = QHBoxLayout(self.accepting)
        side.setContentsMargins(0, 0, 0, 6)
        side.setSpacing(6)
        self.lbl_accepting = QLabel("Accept code", self.accepting)
        self.lbl_accepting.setObjectName("shellPurpose")
        self.btn_open = Switch(self.accepting)
        self.btn_open.setAccessibleName("Accept code from students")
        self.btn_open.clicked.connect(lambda _on: self._toggle_accepting())
        side.addWidget(self.lbl_accepting)
        side.addWidget(self.btn_open)
        self.tabs.setCornerWidget(self.accepting, Qt.Corner.TopRightCorner)

        self.lbl_status = InfoLine("", parent=self)
        self.lbl_status.label.setAccessibleName("Status")
        self.lbl_status.hide()
        self.body.addWidget(self.lbl_status)
        self.note = InfoLine("Student code never runs by itself. Read it before you run a copy.", icon="shield-check", parent=self)
        self.body.addWidget(self.note)

        self.btn_load_quiz = self.add_button("Open a quiz", "ghostButton")
        self.btn_load_quiz.clicked.connect(self._pick_quiz)
        self.btn_export_csv = self.add_button("Export results", "ghostButton")
        self.btn_export_csv.clicked.connect(self._export_csv)
        self.buttons.addStretch(1)
        self.add_button("Close", "ghostButton").clicked.connect(self.reject)
        self.btn_copy = self.add_button("Open a copy in the editor", "primaryButton")
        self.btn_copy.setToolTip("Opens an unnamed copy. It does not run until you press Run.")
        self.btn_copy.clicked.connect(self._copy_selected)
        self.btn_quiz_start = self.add_button("Start quiz", "primaryButton")
        self.btn_quiz_start.clicked.connect(self._start_or_end_quiz)
        self.tabs.currentChanged.connect(self._tab_changed)
        self._tab_changed(0)
        self.refresh()

    def _tab_changed(self, index: int) -> None:
        code = index == 0
        for w in (self.accepting, self.note, self.btn_copy):
            w.setVisible(code)
        for w in (self.btn_load_quiz, self.btn_export_csv, self.btn_quiz_start):
            w.setVisible(not code)
        self._say("")

    def _say(self, text: str, tone: str = "") -> None:
        self.lbl_status.say(text, tone)
        self.lbl_status.setVisible(bool(text))

    # ------------------------------------------------------------------ student code
    def _build_code_tab(self) -> QWidget:
        page = QWidget(self)
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(8)
        self.session_combo = QComboBox(page)
        self.session_combo.setAccessibleName("Lesson the code was handed in")
        self.session_combo.currentIndexChanged.connect(lambda _i: self.refresh_submissions())
        left.addWidget(self.session_combo)
        self.list_subs = CardList("Code handed in", page)
        self.list_subs.currentItemChanged.connect(lambda _c, _p: self._show_selected())
        self.list_subs.itemActivated.connect(lambda _i: self._copy_selected())
        left.addWidget(self.list_subs, 1)
        self.lbl_empty = QLabel(NOTHING_YET, page)
        self.lbl_empty.setObjectName("shellPurpose")
        self.lbl_empty.setWordWrap(True)
        left.addWidget(self.lbl_empty, 1, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(left, 32)

        right = QVBoxLayout()
        right.setSpacing(8)
        pills = QHBoxLayout()
        pills.setSpacing(2)
        self.views = QStackedWidget(page)
        self.txt_sub, self.txt_diff = QPlainTextEdit(self.views), QPlainTextEdit(self.views)
        self.btn_view_code, self.btn_view_diff = QPushButton("Code", page), QPushButton("Compare with mine", page)
        self._pills = QButtonGroup(self)
        for at, (box, pill, name) in enumerate(((self.txt_sub, self.btn_view_code, "Student\u2019s code, to read"),
                                                (self.txt_diff, self.btn_view_diff, "Differences from your file"))):
            box.setReadOnly(True)
            box.setObjectName("reportText")
            box.setAccessibleName(name)
            self.views.addWidget(box)
            pill.setObjectName("ghostButton")
            pill.setCheckable(True)
            pill.setAutoDefault(False)
            self._pills.addButton(pill, at)
            pills.addWidget(pill)
        self.btn_view_code.setChecked(True)
        self._pills.idClicked.connect(self.views.setCurrentIndex)
        pills.addStretch(1)
        right.addLayout(pills)
        right.addWidget(self.views, 1)
        lay.addLayout(right, 68)
        return page

    def _toggle_accepting(self) -> None:
        self._say("")
        if self._subs.active:
            self._subs.close_session()
        elif not self._share_active():
            self._say(NEED_SHARE, "warning")
            self.btn_open.setChecked(False)
            return
        else:
            self._subs.start_session()
        self._push()
        self.refresh(newest=True)

    def refresh(self, *, newest: bool = False) -> None:
        self._refresh_sessions(newest)
        self.refresh_submissions()
        self.refresh_quiz()

    def _refresh_sessions(self, newest: bool = False) -> None:
        accepting = self._subs.active
        self.btn_open.setChecked(accepting)
        self.accepting.setToolTip("Students see \u201cSend code\u201d on their phones" if accepting
                                  else "Turn this on to let students send their code")
        sessions = self._subs.sessions()
        current = self._subs.session_id
        if accepting and current not in sessions:
            sessions.insert(0, current)
        if sessions == [self.session_combo.itemData(i) for i in range(self.session_combo.count())] and not newest:
            return
        keep = current if newest and accepting else self.session_combo.currentData()
        self.session_combo.blockSignals(True)
        self.session_combo.clear()
        for s in sessions:
            self.session_combo.addItem(_session_label(s), s)
        self.session_combo.setCurrentIndex(max(0, self.session_combo.findData(keep)) if sessions else -1)
        self.session_combo.blockSignals(False)
        self.session_combo.setVisible(len(sessions) > 1)

    def refresh_submissions(self) -> None:
        chosen = self.session_combo.currentData()
        items = self._subs.list_session(chosen) if chosen else []
        selected = self._selected_id()
        self._items = {s.sub_id: s for s in items}
        self.list_subs.blockSignals(True)
        self.list_subs.clear()
        for s in items:
            row = CardRow("code", s.display_name or s.student_id, self._about(s), self.list_subs)
            row.lbl_line.setToolTip(f"{s.filename}, {_size(s.size_bytes)}")
            if s.name_shared:
                row.row.addWidget(chrome.chip(row, "Same name", "chipWarning"))
                row.setToolTip("This name was also used on another device")
            self.list_subs.add(s.sub_id, row, "This name was also used on another device" if s.name_shared else "")
        if not self.list_subs.select(selected):
            self.list_subs.setCurrentRow(0)
        self.list_subs.blockSignals(False)
        self.list_subs.setVisible(bool(items))
        self.lbl_empty.setVisible(not items)
        self._show_selected()

    def _about(self, s: CodeSubmission) -> str:
        if s.sub_id not in self._lines:  # what was handed in never changes
            try:
                self._lines[s.sub_id] = len(self._subs.read_submission(s.sub_id).splitlines())
            except (OSError, KeyError, ValueError):
                return _local_time(s.received_utc)
        count = self._lines[s.sub_id]
        return ", ".join(p for p in (f"{count} line{'' if count == 1 else 's'}", _local_time(s.received_utc)) if p)

    def _selected_id(self) -> str:
        return self.list_subs.key()

    def _show_selected(self) -> None:
        sid = self._selected_id()
        self.btn_copy.setEnabled(bool(sid))
        if not sid:
            self.txt_sub.setPlainText("")
            self.txt_diff.setPlainText("")
            return
        try:
            text = self._subs.read_submission(sid)
            label, mine = self._compare_with()
            diff = self._subs.diff_against_reference(sid, mine) if label else ""
        except (OSError, KeyError, ValueError) as exc:
            self._set_text(self.txt_sub, f"This file could not be read: {exc}")
            self._set_text(self.txt_diff, "")
            return
        self._set_text(self.txt_sub, text)
        self.btn_view_diff.setToolTip(f"Compare with {Path(label).name}" if label else "Compare with the file you have open")
        self._set_text(self.txt_diff, diff or ("No differences." if label else "Open your own file in the editor to compare with it."))

    @staticmethod
    def _set_text(box: QPlainTextEdit, text: str) -> None:
        if box.toPlainText() != text:  # keep the lecturer's place while more work arrives
            box.setPlainText(text)

    def _copy_selected(self) -> None:
        sid = self._selected_id()
        if not sid:
            return
        try:
            self._open_copy(sid)
        except (AppError, OSError, KeyError, ValueError) as exc:
            self._say(f"The copy could not be opened: {_reason(exc)}", "error")
            return
        self._say("A copy is open in the editor. It has not been run.", "success")

    # ------------------------------------------------------------------ quiz
    def _build_quiz_tab(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(10)
        self.lbl_quiz_state = QLabel("", page)
        self.lbl_quiz_state.setObjectName("shellPurpose")
        lay.addWidget(self.lbl_quiz_state)
        self.lbl_question = QLabel("", page)
        self.lbl_question.setObjectName("pageTitle")
        self.lbl_answer = QLabel("", page)
        self.lbl_answer.setObjectName("bodyText")
        for lbl in (self.lbl_question, self.lbl_answer):
            lbl.setTextFormat(Qt.TextFormat.PlainText)
            lbl.setWordWrap(True)
            lay.addWidget(lbl)
        self.bars = _Bars(page)
        lay.addWidget(self.bars, 1)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_prev_q = QPushButton("Back", page)
        self.btn_prev_q.clicked.connect(lambda: self._quiz_action(lambda: self._quizzes.advance(-1)))
        self.btn_reveal = QPushButton("Show answer", page)
        self.btn_reveal.setToolTip("Shows the totals and the right answer here and on the phones, and closes the question")
        self.btn_reveal.clicked.connect(lambda: self._quiz_action(self._quizzes.reveal))
        self.btn_next_q = QPushButton("Next", page)
        self.btn_next_q.clicked.connect(lambda: self._quiz_action(lambda: self._quizzes.advance(1)))
        for b in (self.btn_prev_q, self.btn_reveal, self.btn_next_q):
            b.setAutoDefault(False)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        return page

    def _quiz_action(self, act: Callable[[], object]) -> None:
        self._say("")
        act()
        self._push()
        self.refresh_quiz()

    def _start_or_end_quiz(self) -> None:
        if self._quizzes.started:
            self._quiz_action(self._quizzes.close)
        elif not self._share_active():
            self._say(NEED_SHARE, "warning")
        else:
            self._quiz_action(self._quizzes.start)

    def _pick_quiz(self) -> None:
        chosen, _filter = QFileDialog.getOpenFileName(self, "Open a quiz", self._quiz_folder(), "Quiz (*.json)")
        if chosen:
            self.load_quiz(Path(chosen))

    def load_quiz(self, path: Path) -> None:
        try:
            quiz = self._quizzes.load_from_poll_json(path)
        except (OSError, ValueError, TypeError) as exc:
            self._say(f"This quiz could not be opened: {exc}", "error")
            return
        self._push()
        count = len(quiz.spec.questions)
        self._say(f"{path.name} is open, with {count} question{'' if count == 1 else 's'}. Start it when the class is ready.", "success")
        self.refresh_quiz()

    def refresh_quiz(self) -> None:
        data = self._quizzes.summary()
        qs, started = data["questions"], self._quizzes.started
        self.btn_quiz_start.setEnabled(bool(qs))
        self.btn_quiz_start.setText("End quiz" if started else "Start quiz")
        self.btn_export_csv.setEnabled(any(q["total"] for q in qs))
        for b in (self.btn_prev_q, self.btn_reveal, self.btn_next_q):
            b.setVisible(bool(qs))
        i = data["current_index"]
        self.btn_prev_q.setEnabled(started and i > 0)
        self.btn_next_q.setEnabled(started and i < len(qs) - 1)
        self.btn_reveal.setEnabled(started and not self._quizzes.revealed)
        if not qs:
            self.lbl_question.setText("No quiz is open")
            self.lbl_quiz_state.setText("")
            self.lbl_answer.setText(NO_QUIZ)
            self.bars.results = None
            self.bars.update()
            return
        q, revealed = qs[i], self._quizzes.revealed
        self.lbl_question.setText(q["question"])
        left = self._quizzes.remaining_s()
        parts = [f"Question {i + 1} of {len(qs)}", f"{q['total']} answer{'' if q['total'] == 1 else 's'}"]
        if started and left is not None and not revealed:
            parts.append(f"{left} seconds left" if left else "time is up")
        if not started:
            parts.append("not on the phones")
        self.lbl_quiz_state.setText(", ".join(parts))
        # The totals stay hidden here too until they are shown: this screen may be mirrored.
        counts = tuple(zip(q["options"], q["counts"]))
        self.bars.results = PollResults("", "quiz", q["question"], tuple(q["options"]), counts, q["total"],
                                        started and not revealed, revealed)
        self.bars.update()
        self.lbl_answer.setText(
            f"Answer: {q['correct_option'] or 'not given in the quiz file'}" if revealed
            else "\n".join(f"{chr(65 + n)}.  {text}" for n, text in enumerate(q["options"]))
        )

    def _export_csv(self) -> None:
        dest, _filter = QFileDialog.getSaveFileName(self, "Export the quiz results", "quiz_results.csv", "CSV (*.csv)")
        if not dest:
            return
        try:
            self._quizzes.export_csv(Path(dest))
        except (AppError, OSError, ValueError) as exc:
            self._say(f"The results could not be saved: {_reason(exc)}", "error")
            return
        self._say(f"The results are saved in {Path(dest).name}.", "success")


def _reason(exc: Exception) -> str:
    return exc.info.safe_message if isinstance(exc, AppError) else str(exc)


def _session_label(session_id: str) -> str:
    try:
        return datetime.strptime(session_id, "session-%Y%m%d-%H%M%S").strftime("%d %b %Y, %H:%M")
    except ValueError:
        return session_id


def _local_time(utc: str) -> str:
    try:
        return datetime.fromisoformat(utc.replace("Z", "+00:00")).astimezone().strftime("%H:%M")
    except ValueError:
        return ""


def _size(n: int) -> str:
    return f"{n} bytes" if n < 1024 else f"{n / 1024:.1f} KB"


class MainWindowStudentWork:
    """Thin glue: one window, kept up to date while students answer."""

    def __init__(self, window) -> None:
        self.w = window
        self.c = window.controller
        self._window: Optional[SubmissionsQuizDialog] = None
        self._quiz_seconds: Optional[int] = None
        self.c.bus.subscribe(StudentWorkViewState, lambda _st: self._refresh())
        self.c.bus.subscribe(ShareViewState, self._on_share)

    @property
    def window(self) -> SubmissionsQuizDialog:
        if self._window is None:
            c = self.c
            self._window = SubmissionsQuizDialog(
                c.submissions, c.quizzes,
                share_active=lambda: c.share.active,
                push_to_phones=c.share.refresh,
                compare_with=self._active_file,
                open_copy=self._open_copy,
                quiz_folder=lambda: str(c.projects.root or ""),
                parent=self.w,
            )
            self._window.destroyed.connect(self._forget_window)
        return self._window

    def _forget_window(self, *_a) -> None:
        self._window = None  # work can still arrive while the app is closing

    def show(self, tab: str) -> None:
        win = self.window
        win.tabs.setCurrentIndex(1 if tab == "quiz" else 0)
        win.refresh()
        win.show()
        win.raise_()
        win.activateWindow()

    def close(self) -> None:
        if self._window is not None:
            self._window.hide()

    def _refresh(self) -> None:
        if self._window is not None:
            self._window.refresh()

    def _on_share(self, _st: ShareViewState) -> None:
        """Published every second while sharing: enough to run the countdown."""
        left = self.c.quizzes.remaining_s()
        if self._window is not None and left != self._quiz_seconds:
            self._quiz_seconds = left
            self._window.refresh_quiz()

    def _active_file(self) -> Tuple[str, str]:
        key = self.c.tabs.active or ""
        # Comparing work with the copy made from it says nothing.
        if not key or key.startswith("submissions/"):
            return "", ""
        return key, self.c.buffer_text(key)

    def _open_copy(self, sub_id: str) -> None:
        rel = self.c.submissions.copy_for_class(sub_id)
        self.c.open_file(rel, activate=True)
        self.w.workbench.set_mode("code")
