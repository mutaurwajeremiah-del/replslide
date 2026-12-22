"""The lecturer's Student Work window: code students hand in, and class quizzes (R3-7).

It stays open beside the main window while teaching. Nothing here runs a student's program:
"Open a copy in the Lab" puts an unnamed copy in the editor, where Run is the lecturer's choice
and has the usual time and memory limits."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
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

NEED_SHARE = "Start Classroom Share first (Classroom → Share), so students can join on their phones."
NO_QUIZ = "Open a quiz file. AI Studio makes one with every lesson: polls/conceptest_poll.json."


class SubmissionsQuizDialog(QDialog):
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
        super().__init__(parent)
        self._subs = submissions
        self._quizzes = quizzes
        self._share_active = share_active
        self._push = push_to_phones
        self._compare_with = compare_with
        self._open_copy = open_copy
        self._quiz_folder = quiz_folder
        self._items: dict[str, CodeSubmission] = {}
        self.setWindowTitle("Student Work")
        self.resize(860, 580)
        root = QVBoxLayout(self)
        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._build_code_tab(), "Student code")
        self.tabs.addTab(self._build_quiz_tab(), "Quiz")
        root.addWidget(self.tabs, 1)
        self.lbl_status = QLabel("", self)
        self.lbl_status.setObjectName("captionLabel")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setAccessibleName("Status")
        root.addWidget(self.lbl_status)
        self.refresh()

    # ------------------------------------------------------------------ student code
    def _build_code_tab(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        top = QHBoxLayout()
        self.btn_open = QPushButton("Accept code", page)
        self.btn_open.setObjectName("primaryButton")
        self.btn_open.clicked.connect(self._toggle_accepting)
        top.addWidget(self.btn_open)
        self.lbl_accepting = QLabel("", page)
        self.lbl_accepting.setWordWrap(True)
        top.addWidget(self.lbl_accepting, 1)
        self.session_combo = QComboBox(page)
        self.session_combo.setAccessibleName("Session")
        self.session_combo.setMinimumWidth(190)
        self.session_combo.currentIndexChanged.connect(lambda _i: self.refresh_submissions())
        top.addWidget(self.session_combo)
        lay.addLayout(top)

        split = QSplitter(page)
        self.list_subs = QListWidget(split)
        self.list_subs.setAccessibleName("Code handed in")
        self.list_subs.currentItemChanged.connect(lambda _c, _p: self._show_selected())
        self.views = QTabWidget(split)
        self.txt_sub, self.txt_diff = QPlainTextEdit(self.views), QPlainTextEdit(self.views)
        for box, title, name in ((self.txt_sub, "Code", "Student's code (read-only)"),
                                 (self.txt_diff, "Compare", "Differences from your file")):
            box.setReadOnly(True)
            box.setFont(chrome.monospace_font())
            box.setAccessibleName(name)
            self.views.addTab(box, title)
        split.setSizes([300, 540])
        lay.addWidget(split, 1)

        row = QHBoxLayout()
        self.btn_copy = QPushButton("Open a copy in the Lab", page)
        self.btn_copy.setToolTip("Opens an unnamed copy in the editor. It does not run until you press Run.")
        self.btn_copy.clicked.connect(self._copy_selected)
        row.addWidget(self.btn_copy)
        note = QLabel("Nothing a student sends is run by itself. Read it before you run a copy.", page)
        note.setObjectName("captionLabel")
        note.setWordWrap(True)
        row.addWidget(note, 1)
        lay.addLayout(row)
        return page

    def _toggle_accepting(self) -> None:
        self.lbl_status.setText("")
        if self._subs.active:
            self._subs.close_session()
        elif not self._share_active():
            self.lbl_status.setText(NEED_SHARE)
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
        self.btn_open.setText("Stop accepting" if accepting else "Accept code")
        self.lbl_accepting.setText(
            "Students see “Send code” on the Classroom Share page." if accepting else "Students cannot send code now."
        )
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

    def refresh_submissions(self) -> None:
        chosen = self.session_combo.currentData()
        items = self._subs.list_session(chosen) if chosen else []
        selected = self._selected_id()
        self._items = {s.sub_id: s for s in items}
        self.list_subs.blockSignals(True)
        self.list_subs.clear()
        for s in items:
            flag = "  (this name was used on another device)" if s.name_shared else ""
            li = QListWidgetItem(f"{s.display_name or s.student_id} · {s.filename}{flag}\n{_local_time(s.received_utc)} · {_size(s.size_bytes)}")
            li.setData(Qt.ItemDataRole.UserRole, s.sub_id)
            self.list_subs.addItem(li)
            if s.sub_id == selected:
                self.list_subs.setCurrentItem(li)
        self.list_subs.blockSignals(False)
        self._show_selected()

    def _selected_id(self) -> str:
        item = self.list_subs.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item is not None else ""

    def _show_selected(self) -> None:
        sid = self._selected_id()
        self.btn_copy.setEnabled(bool(sid))
        if not sid:
            self.txt_sub.setPlainText("" if self._items else "No code has been handed in yet.")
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
        self.views.setTabText(1, f"Compare with {Path(label).name}" if label else "Compare")
        self._set_text(self.txt_diff, diff or ("No differences." if label else "Open a file in the Lab to compare with it."))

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
            self.lbl_status.setText(f"The copy could not be opened: {_reason(exc)}")
            return
        self.lbl_status.setText("A copy is open in the Lab. It has not been run.")

    # ------------------------------------------------------------------ quiz
    def _build_quiz_tab(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        top = QHBoxLayout()
        self.btn_load_quiz = QPushButton("Open quiz…", page)
        self.btn_load_quiz.clicked.connect(self._pick_quiz)
        self.btn_quiz_start = QPushButton("Start quiz", page)
        self.btn_quiz_start.setObjectName("primaryButton")
        self.btn_quiz_start.clicked.connect(self._start_or_end_quiz)
        self.lbl_quiz_state = QLabel("", page)
        self.lbl_quiz_state.setWordWrap(True)
        top.addWidget(self.btn_load_quiz)
        top.addWidget(self.btn_quiz_start)
        top.addWidget(self.lbl_quiz_state, 1)
        lay.addLayout(top)
        self.lbl_question = QLabel("", page)
        self.lbl_question.setObjectName("sectionTitle")
        self.lbl_question.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_question.setWordWrap(True)
        lay.addWidget(self.lbl_question)
        self.lbl_answer = QLabel("", page)
        self.lbl_answer.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_answer.setWordWrap(True)
        lay.addWidget(self.lbl_answer)
        self.bars = _Bars(page)
        lay.addWidget(self.bars, 1)
        row = QHBoxLayout()
        self.btn_prev_q = QPushButton("Previous", page)
        self.btn_prev_q.clicked.connect(lambda: self._quiz_action(lambda: self._quizzes.advance(-1)))
        self.btn_reveal = QPushButton("Show answer", page)
        self.btn_reveal.setToolTip("Shows the totals and the right answer here and on the phones, and closes the question.")
        self.btn_reveal.clicked.connect(lambda: self._quiz_action(self._quizzes.reveal))
        self.btn_next_q = QPushButton("Next", page)
        self.btn_next_q.clicked.connect(lambda: self._quiz_action(lambda: self._quizzes.advance(1)))
        self.btn_export_csv = QPushButton("Export results…", page)
        self.btn_export_csv.clicked.connect(self._export_csv)
        for b in (self.btn_prev_q, self.btn_reveal, self.btn_next_q):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.btn_export_csv)
        lay.addLayout(row)
        return page

    def _quiz_action(self, act: Callable[[], object]) -> None:
        self.lbl_status.setText("")
        act()
        self._push()
        self.refresh_quiz()

    def _start_or_end_quiz(self) -> None:
        if self._quizzes.started:
            self._quiz_action(self._quizzes.close)
        elif not self._share_active():
            self.lbl_status.setText(NEED_SHARE)
        else:
            self._quiz_action(self._quizzes.start)

    def _pick_quiz(self) -> None:
        chosen, _filter = QFileDialog.getOpenFileName(self, "Open Quiz", self._quiz_folder(), "Quiz (*.json)")
        if chosen:
            self.load_quiz(Path(chosen))

    def load_quiz(self, path: Path) -> None:
        try:
            quiz = self._quizzes.load_from_poll_json(path)
        except (OSError, ValueError, TypeError) as exc:
            self.lbl_status.setText(f"This quiz could not be opened: {exc}")
            return
        self._push()
        self.lbl_status.setText(f"{path.name}: {len(quiz.spec.questions)} questions. Start the quiz when the class is ready.")
        self.refresh_quiz()

    def refresh_quiz(self) -> None:
        data = self._quizzes.summary()
        qs, started = data["questions"], self._quizzes.started
        self.btn_quiz_start.setEnabled(bool(qs))
        self.btn_quiz_start.setText("End quiz" if started else "Start quiz")
        self.btn_export_csv.setEnabled(any(q["total"] for q in qs))
        i = data["current_index"]
        self.btn_prev_q.setEnabled(started and i > 0)
        self.btn_next_q.setEnabled(started and i < len(qs) - 1)
        self.btn_reveal.setEnabled(started and not self._quizzes.revealed)
        if not qs:
            self.lbl_question.setText(NO_QUIZ)
            self.lbl_quiz_state.setText("")
            self.lbl_answer.setText("")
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
        self.lbl_quiz_state.setText(" · ".join(parts))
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
        dest, _filter = QFileDialog.getSaveFileName(self, "Export Quiz Results", "quiz_results.csv", "CSV (*.csv)")
        if not dest:
            return
        try:
            self._quizzes.export_csv(Path(dest))
        except (AppError, OSError, ValueError) as exc:
            self.lbl_status.setText(f"The results could not be saved: {_reason(exc)}")
            return
        self.lbl_status.setText(f"Results saved to {Path(dest).name}.")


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
