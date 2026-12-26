"""Course view dialog: ordered lesson list, status, open, reorder, remove ref (R3-2)."""
from __future__ import annotations

import functools
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QFileDialog, QInputDialog, QLabel, QMenu, QMessageBox, QWidget

from application.course_service import COURSE_FILE_NAME, CourseService, LessonRefStatus, is_network_path
from contracts.errors import AppError
from ui import chrome
from ui.widgets.card_list import CardList
from ui.widgets.card_rows import CardRow
from ui.widgets.dialog_shell import DialogShell


COURSE_ERRORS = (AppError, OSError, ValueError)


def _shows_errors(method):
    """The course file can be locked, moved or damaged while this window is open."""

    @functools.wraps(method)
    def guarded(self, *args):
        try:
            return method(self, *args)
        except COURSE_ERRORS as exc:
            self._say(f"That did not work: {_reason(exc)}")
            return None

    return guarded


def _reason(exc: Exception) -> str:
    return exc.info.safe_message if isinstance(exc, AppError) else str(exc)


def _day(stamp: str) -> str:
    """"18 December", with the year when it was another year."""
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return stamp[:10]
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    when = when.astimezone()
    return f"{when.day} {when:%B}" + ("" if when.year == datetime.now().year else f" {when.year}")


class CourseViewDialog(DialogShell):
    """The lessons of a course in order. The lesson folders stay where they are; the course only lists them."""

    lesson_open_requested = Signal(Path)

    def __init__(self, course_file: Path, service: Optional[CourseService] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__("Course", parent=parent)
        self._course_file = Path(course_file)
        self._course_dir = self._course_file.parent
        self._service = service or CourseService()
        self.resize(680, 336)

        self.list = CardList("Lessons in this course", self)
        self.list.itemActivated.connect(lambda _item: self._open_selected())
        self.list.currentRowChanged.connect(lambda _row: self._sync_buttons())
        self.list.menu_wanted.connect(lambda key, at: self.menu_for(key).exec(at))
        gone = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.list, self._remove_selected)
        gone.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.body.addWidget(self.list, 1)
        self.lbl_empty = QLabel("No lessons yet. Add one: its folder stays where it is.", self)
        self.lbl_empty.setObjectName("shellPurpose")
        self.body.addWidget(self.lbl_empty, 1, Qt.AlignmentFlag.AlignTop)
        self.lbl_status = QLabel("", self)
        self.lbl_status.setObjectName("shellPurpose")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setAccessibleName("Status")
        self.lbl_status.hide()
        self.body.addWidget(self.lbl_status)

        self.btn_add = self.add_button("Add lesson", "ghostButton")
        self.btn_add.clicked.connect(self._add_lesson)
        self.btn_taught = self.add_button("Mark as taught", "ghostButton")
        self.btn_taught.setToolTip("Records today as the last time you taught this lesson")
        self.btn_taught.clicked.connect(self._mark_taught)
        self.buttons.addStretch(1)
        self.add_button("Close", "ghostButton").clicked.connect(self.reject)
        self.btn_open = self.add_button("Open lesson", "primaryButton")
        self.btn_open.clicked.connect(self._open_selected)
        self.refresh()
        self.list.setCurrentRow(0)

    def _say(self, text: str) -> None:
        self.lbl_status.setText(text)
        self.lbl_status.setVisible(bool(text))

    def refresh(self) -> None:
        spec = self._service.load_course(self._course_file)
        self.setWindowTitle(spec.title)
        self.lbl_title.setText(spec.title)
        count = len(spec.lessons)
        self.set_purpose(", ".join(p for p in (spec.code, spec.term, f"{count} lesson{'' if count == 1 else 's'}") if p))
        self.lbl_purpose.setToolTip(f"Files the lessons share: {self._course_dir / spec.shared_assets_dir}")
        chosen = self.list.key()
        self.list.clear()
        for ref in spec.lessons:
            st = self._service.lesson_status(self._course_dir, ref)
            text, kind = self._chip(st, bool(ref.last_taught_utc))
            row = CardRow("book-open", ref.title,
                          f"Week {ref.week}, " + (f"taught {_day(ref.last_taught_utc)}" if ref.last_taught_utc else "not taught yet"),
                          self.list)
            row.lbl_title.setToolTip(str(st.resolved_path))
            row.chip = chrome.chip(row, text, kind)
            row.row.addWidget(row.chip)
            self.list.add(ref.lesson_id, row, text, more="Open, move or remove")
        self.list.fit(2, 6)
        self.list.setVisible(bool(count))
        self.lbl_empty.setVisible(not count)
        self.list.select(chosen)
        self._sync_buttons()

    @staticmethod
    def _chip(st: LessonRefStatus, taught: bool) -> tuple[str, str]:
        if is_network_path(st.resolved_path):  # looking inside one can take many seconds
            return ("Taught", "chipSuccess") if taught else ("On the network", "chip")
        if not st.exists:
            return "Missing", "chipWarning"
        return ("Taught", "chipSuccess") if taught else ("Ready", "chipAccent")

    def _sync_buttons(self) -> None:
        for button in (self.btn_open, self.btn_taught):
            button.setEnabled(bool(self.list.key()))

    def menu_for(self, lesson_id: str) -> QMenu:
        self.list.select(lesson_id)
        at = self.list.currentRow()
        menu = QMenu(self)
        menu.addAction("Open lesson", self._open_selected)
        menu.addAction("Mark as taught", self._mark_taught)
        menu.addSeparator()
        menu.addAction("Move up", lambda: self._move_selected(-1)).setEnabled(at > 0)
        menu.addAction("Move down", lambda: self._move_selected(1)).setEnabled(at < self.list.count() - 1)
        menu.addSeparator()
        menu.addAction("Remove from the course", self._remove_selected)
        return menu

    # -- actions -------------------------------------------------------------------------------

    @_shows_errors
    def _open_selected(self) -> None:
        lid = self.list.key()
        spec = self._service.load_course(self._course_file)
        ref = next((r for r in spec.lessons if r.lesson_id == lid), None)
        if ref is None:
            return
        st = self._service.lesson_status(self._course_dir, ref)
        if not st.exists:
            self._say(f"This lesson\u2019s folder is not there any more: {st.resolved_path}")
            return
        self.lesson_open_requested.emit(st.resolved_path.resolve())

    @_shows_errors
    def _add_lesson(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose the lesson\u2019s folder", str(self._course_dir))
        if not chosen:
            return
        p = Path(chosen)
        self._service.add_lesson_ref(self._course_file, title=p.name, path=p, week=self.list.count() + 1)
        self.refresh()
        self.list.setCurrentRow(self.list.count() - 1)
        self._say(f"{p.name} was added. Its folder stays where it is.")

    @_shows_errors
    def _move_selected(self, delta: int) -> None:
        lid = self.list.key()
        if lid:
            self._service.reorder_lesson(self._course_file, lid, delta)
            self.refresh()
            self._say("")

    @_shows_errors
    def _remove_selected(self) -> None:
        lid, at = self.list.key(), self.list.currentRow()
        if lid:
            self._service.remove_lesson_ref(self._course_file, lid)
            self.refresh()
            self.list.setCurrentRow(min(at, self.list.count() - 1))
            self._say("Taken off the course. The lesson\u2019s folder is still on the computer.")

    @_shows_errors
    def _mark_taught(self) -> None:
        lid = self.list.key()
        if lid:
            self._service.mark_taught(self._course_file, lid)
            self.refresh()
            self._say("")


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
