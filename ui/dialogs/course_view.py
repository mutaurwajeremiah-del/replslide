"""Course view dialog: ordered lesson list, status, open, reorder, remove ref (R3-2)."""
from __future__ import annotations

import functools
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from application.course_service import COURSE_FILE_NAME, CourseService, LessonRefStatus, is_network_path
from contracts.errors import AppError
from ui import chrome


COURSE_ERRORS = (AppError, OSError, ValueError)


def _shows_errors(method):
    """The course file can be locked, moved or damaged while this window is open."""

    @functools.wraps(method)
    def guarded(self, *args):
        try:
            return method(self, *args)
        except COURSE_ERRORS as exc:
            self.lbl_status.setText(f"That did not work: {_reason(exc)}")
            return None

    return guarded


def _reason(exc: Exception) -> str:
    return exc.info.safe_message if isinstance(exc, AppError) else str(exc)


class CourseViewDialog(QDialog):
    """Displays a ``course.json`` lesson list without copying any lesson folders."""

    lesson_open_requested = Signal(Path)

    def __init__(
        self,
        course_file: Path,
        service: Optional[CourseService] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._course_file = Path(course_file)
        self._course_dir = self._course_file.parent
        self._service = service or CourseService()
        self._lesson_ids: list[str] = []

        self.setWindowTitle("Course View")
        self.resize(740, 440)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        self.lbl_header = QLabel("", self)
        self.lbl_header.setObjectName("sectionTitle")
        root.addWidget(self.lbl_header)

        self.lbl_shared = QLabel("", self)
        self.lbl_shared.setObjectName("captionLabel")
        self.lbl_shared.setWordWrap(True)
        root.addWidget(self.lbl_shared)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["Week", "Lesson", "Status", "Last taught"])
        self.table.verticalHeader().setVisible(False)
        chrome.narrow_columns(self.table)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemDoubleClicked.connect(lambda _it: self._open_selected())
        root.addWidget(self.table, 1)

        row = QHBoxLayout()
        self.btn_open = QPushButton("Open lesson", self)
        self.btn_open.setObjectName("primaryButton")
        self.btn_open.clicked.connect(self._open_selected)
        self.btn_add = QPushButton("Add lesson…", self)
        self.btn_add.clicked.connect(self._add_lesson)
        self.btn_move_up = QPushButton("Move up", self)
        self.btn_move_up.clicked.connect(lambda: self._move_selected(-1))
        self.btn_move_down = QPushButton("Move down", self)
        self.btn_move_down.clicked.connect(lambda: self._move_selected(1))
        self.btn_remove = QPushButton("Remove reference", self)
        self.btn_remove.setToolTip("Removes this link from course.json without deleting the lesson folder.")
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_taught = QPushButton("Mark as taught", self)
        self.btn_taught.setToolTip("Records today as the last time you taught this lesson.")
        self.btn_taught.clicked.connect(self._mark_taught)
        for b in (self.btn_open, self.btn_taught, self.btn_add, self.btn_move_up, self.btn_move_down, self.btn_remove):
            row.addWidget(b)
        row.addStretch(1)
        root.addLayout(row)

        self.lbl_status = QLabel("", self)
        self.lbl_status.setObjectName("captionLabel")
        root.addWidget(self.lbl_status)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.accept)
        root.addWidget(btns)

        self.refresh()

    def refresh(self) -> None:
        spec = self._service.load_course(self._course_file)
        title_parts = [p for p in (spec.code, spec.title, spec.term) if p]
        self.lbl_header.setText(" · ".join(title_parts) or spec.title)
        self.lbl_shared.setText(f"Shared assets folder: {self._course_dir / spec.shared_assets_dir}")

        self._lesson_ids = []
        self.table.setRowCount(len(spec.lessons))
        for i, ref in enumerate(spec.lessons):
            st = self._service.lesson_status(self._course_dir, ref)
            self._lesson_ids.append(ref.lesson_id)
            self.table.setItem(i, 0, QTableWidgetItem(str(ref.week)))
            item_title = QTableWidgetItem(ref.title)
            item_title.setToolTip(str(st.resolved_path))
            self.table.setItem(i, 1, item_title)
            self.table.setItem(i, 2, QTableWidgetItem(self._status_text(st)))
            taught = ref.last_taught_utc[:10] if ref.last_taught_utc else "Not taught yet"
            self.table.setItem(i, 3, QTableWidgetItem(taught))
        if spec.lessons and self.table.currentRow() < 0:
            self.table.selectRow(0)

    @staticmethod
    def _status_text(st: LessonRefStatus) -> str:
        if is_network_path(st.resolved_path):
            return "Network folder"
        return "Ready" if st.exists else "Missing folder"

    def _selected_id(self) -> Optional[str]:
        row = self.table.currentRow()
        if 0 <= row < len(self._lesson_ids):
            return self._lesson_ids[row]
        return None

    @_shows_errors
    def _open_selected(self) -> None:
        lid = self._selected_id()
        if not lid:
            return
        spec = self._service.load_course(self._course_file)
        ref = next((r for r in spec.lessons if r.lesson_id == lid), None)
        if ref is None:
            return
        st = self._service.lesson_status(self._course_dir, ref)
        if not st.exists:
            self.lbl_status.setText(f"Folder not found: {st.resolved_path}")
            return
        self.lesson_open_requested.emit(st.resolved_path.resolve())

    @_shows_errors
    def _add_lesson(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose lesson project folder", str(self._course_dir))
        if not chosen:
            return
        p = Path(chosen)
        week = self.table.rowCount() + 1
        self._service.add_lesson_ref(self._course_file, title=p.name, path=p, week=week)
        self.refresh()
        self.lbl_status.setText(f"Added reference to {p.name} (not copied).")

    @_shows_errors
    def _move_selected(self, delta: int) -> None:
        lid = self._selected_id()
        if not lid:
            return
        self._service.reorder_lesson(self._course_file, lid, delta)
        self.refresh()
        if lid in self._lesson_ids:
            self.table.selectRow(self._lesson_ids.index(lid))

    @_shows_errors
    def _remove_selected(self) -> None:
        lid = self._selected_id()
        if not lid:
            return
        self._service.remove_lesson_ref(self._course_file, lid)
        self.refresh()
        self.lbl_status.setText("Reference removed. The lesson folder on disk was kept intact.")

    @_shows_errors
    def _mark_taught(self) -> None:
        lid = self._selected_id()
        if not lid:
            return
        self._service.mark_taught(self._course_file, lid)
        self.refresh()
        self.lbl_status.setText("Marked as taught today.")


# ---------------------------------------------------------------- opened from the File menu

def new_course(window) -> None:
    """Ask for a name and a folder, then show the new course."""
    title, ok = QInputDialog.getText(window, "New Course", "Course name:")
    if not ok or not title.strip():
        return
    folder = QFileDialog.getExistingDirectory(window, "Choose a folder for the course", str(Path.home()))
    if not folder:
        return
    course_file = Path(folder) / COURSE_FILE_NAME
    if course_file.exists():
        window.toast.show_toast("This folder already has a course, so ReplSlide opened it instead.")
    else:
        try:
            CourseService().create_course(Path(folder), title.strip())
        except COURSE_ERRORS as exc:
            QMessageBox.warning(window, "New Course", f"The course could not be created: {_reason(exc)}")
            return
    show_course(window, course_file)


def open_course(window) -> None:
    chosen, _filter = QFileDialog.getOpenFileName(
        window, "Open Course", str(Path.home()), f"ReplSlide course ({COURSE_FILE_NAME})"
    )
    if chosen:
        show_course(window, Path(chosen))


def show_course(window, course_file: Path) -> None:
    """Show the lesson list; the lesson picked there opens after the window has closed."""
    try:
        dlg = CourseViewDialog(course_file, parent=window)
    except COURSE_ERRORS as exc:
        QMessageBox.warning(window, "Open Course", f"This course file could not be read: {_reason(exc)}")
        return
    picked: list[Path] = []

    def pick(folder: Path) -> None:
        picked.append(folder)
        dlg.accept()

    dlg.lesson_open_requested.connect(pick)
    try:
        dlg.exec()
    finally:
        dlg.setParent(None)
        dlg.deleteLater()
    if picked:
        window._open_project_folder(picked[0])
