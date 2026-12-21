"""Lecturer dialog for student code submissions & multi-question quizzes (R3-7)."""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from application.submissions import QuizService, SubmissionService


class SubmissionsQuizDialog(QDialog):
    """Read-only inspection, diff, explicit sandboxed run, and quiz CSV export."""

    def __init__(
        self,
        submissions: SubmissionService,
        quizzes: QuizService,
        *,
        on_run_sandboxed: Optional[Callable[[str], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._subs = submissions
        self._quizzes = quizzes
        self._on_run = on_run_sandboxed
        self.setWindowTitle("Student Submissions & Quizzes")
        self.resize(820, 560)

        root = QVBoxLayout(self)
        self.tabs = QTabWidget(self)
        root.addWidget(self.tabs, 1)

        # Submissions tab
        w_sub = QWidget(self)
        sl = QVBoxLayout(w_sub)
        self.lbl_sub_note = QLabel(
            "Received code is NEVER run automatically. Inspect read-only, diff against reference, or run explicitly inside the sandbox.",
            w_sub,
        )
        self.lbl_sub_note.setWordWrap(True)
        sl.addWidget(self.lbl_sub_note)
        self.list_subs = QListWidget(w_sub)
        self.list_subs.currentItemChanged.connect(self._on_select_sub)
        sl.addWidget(self.list_subs, 1)
        self.txt_sub = QPlainTextEdit(w_sub)
        self.txt_sub.setReadOnly(True)
        sl.addWidget(self.txt_sub, 2)
        srow = QHBoxLayout()
        self.btn_refresh_subs = QPushButton("Refresh", w_sub)
        self.btn_refresh_subs.clicked.connect(self.refresh_submissions)
        self.btn_run_sandbox = QPushButton("Run in sandbox", w_sub)
        self.btn_run_sandbox.setEnabled(on_run_sandboxed is not None)
        self.btn_run_sandbox.clicked.connect(self._run_selected)
        srow.addWidget(self.btn_refresh_subs)
        srow.addWidget(self.btn_run_sandbox)
        srow.addStretch(1)
        sl.addLayout(srow)
        self.tabs.addTab(w_sub, "Submissions")

        # Quizzes tab
        w_quiz = QWidget(self)
        ql = QVBoxLayout(w_quiz)
        self.txt_quiz = QPlainTextEdit(w_quiz)
        self.txt_quiz.setReadOnly(True)
        ql.addWidget(self.txt_quiz, 1)
        qrow = QHBoxLayout()
        self.btn_load_quiz = QPushButton("Load conceptest_poll.json…", w_quiz)
        self.btn_load_quiz.clicked.connect(self._load_quiz)
        self.btn_prev_q = QPushButton("Previous", w_quiz)
        self.btn_prev_q.clicked.connect(lambda: (self._quizzes.advance(-1), self.refresh_quiz()))
        self.btn_next_q = QPushButton("Next", w_quiz)
        self.btn_next_q.clicked.connect(lambda: (self._quizzes.advance(1), self.refresh_quiz()))
        self.btn_export_csv = QPushButton("Export CSV…", w_quiz)
        self.btn_export_csv.clicked.connect(self._export_csv)
        for b in (self.btn_load_quiz, self.btn_prev_q, self.btn_next_q, self.btn_export_csv):
            qrow.addWidget(b)
        qrow.addStretch(1)
        ql.addLayout(qrow)
        self.tabs.addTab(w_quiz, "Quizzes")

        self.lbl_status = QLabel("", self)
        root.addWidget(self.lbl_status)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.accept)
        root.addWidget(btns)

        self.refresh_submissions()
        self.refresh_quiz()

    def refresh_submissions(self) -> None:
        self.list_subs.clear()
        for item in self._subs.list_submissions():
            li = QListWidgetItem(f"{item.student_id} · {item.filename} ({item.size_bytes} B)")
            li.setData(256, item.sub_id)
            self.list_subs.addItem(li)

    def _on_select_sub(self, item: Optional[QListWidgetItem], _prev) -> None:
        if item is None:
            return
        sid = str(item.data(256))
        try:
            self.txt_sub.setPlainText(self._subs.read_submission(sid))
        except Exception as exc:
            self.txt_sub.setPlainText(f"Could not read submission: {exc}")

    def _run_selected(self) -> None:
        item = self.list_subs.currentItem()
        if item is not None and self._on_run is not None:
            self._on_run(str(item.data(256)))

    def _load_quiz(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(self, "Load Quiz JSON", "", "JSON (*.json)")
        if not chosen:
            return
        try:
            self._quizzes.load_from_poll_json(Path(chosen))
            self.refresh_quiz()
            self.lbl_status.setText(f"Loaded quiz from {Path(chosen).name}.")
        except Exception as exc:
            self.lbl_status.setText(f"Could not load quiz: {exc}")

    def refresh_quiz(self) -> None:
        data = self._quizzes.summary()
        qs = data.get("questions", [])
        if not qs:
            self.txt_quiz.setPlainText("No quiz loaded. Load a conceptest_poll.json file from AI Studio.")
            return
        cur = data.get("current_index", 0)
        lines = [f"Quiz: {data.get('title', '')}  (Question {cur + 1} / {len(qs)})", ""]
        for q in qs:
            mark = "→ " if q["index"] == cur else "  "
            lines.append(f"{mark}Q{q['index'] + 1}: {q['question']} ({q['total']} votes, {q['correct_count']} correct)")
        self.txt_quiz.setPlainText("\n".join(lines))

    def _export_csv(self) -> None:
        dest, _ = QFileDialog.getSaveFileName(self, "Export Quiz CSV", "quiz_results.csv", "CSV (*.csv)")
        if not dest:
            return
        try:
            self._quizzes.export_csv(Path(dest))
            self.lbl_status.setText(f"Exported CSV to {Path(dest).name}.")
        except Exception as exc:
            self.lbl_status.setText(f"Could not export CSV: {exc}")
