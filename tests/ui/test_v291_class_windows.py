"""v2.9.1 stage 7: Course, Student lesson pack, Share, Sharing is on, Connect your phone, Start a poll,
Pause and predict, and Student work, as drawn."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QTableWidget, QTreeWidget

from ui.widgets.controls import Switch
from ui.widgets.dialog_shell import DialogShell


def _pump(n: int = 4) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _words(w) -> str:
    return "\n".join(x.text() for x in w.findChildren(QLabel) if x.isVisibleTo(w))


def _button(w, text: str) -> QPushButton:
    return next(b for b in w.findChildren(QPushButton) if b.text() == text)


@pytest.fixture
def show(app):
    opened = []

    def _show(dlg):
        opened.append(dlg)
        if hasattr(dlg, "setModal"):
            dlg.setModal(False)
        dlg.show()
        _pump()
        return dlg

    yield _show
    for dlg in opened:
        dlg.close()
        dlg.deleteLater()
    _pump()


# -- Course --------------------------------------------------------------------------------------

@pytest.fixture
def course(show, tmp_path):
    from application.course_service import CourseService
    from ui.dialogs.course_view import CourseViewDialog

    svc = CourseService()
    file = svc.create_course(tmp_path / "course", "Algorithms", code="CS201")
    for week, name in enumerate(("Sorting", "Searching", "Recursion"), 1):
        (tmp_path / name).mkdir()
        svc.add_lesson_ref(file, title=name, path=tmp_path / name, week=week)
    return show(CourseViewDialog(file, svc)), tmp_path


def _course_rows(dlg) -> list[tuple[str, str, str]]:
    return [(r.lbl_title.text(), r.lbl_line.text(), r.chip.text()) for r in dlg.list.rows()]


def test_a_course_is_its_lessons_with_what_was_taught(course) -> None:
    dlg, _tmp = course
    assert isinstance(dlg, DialogShell) and not dlg.findChildren(QTableWidget)
    assert dlg.lbl_title.text() == "Algorithms" and dlg.lbl_purpose.text() == "CS201, 3 lessons"
    assert _course_rows(dlg)[0] == ("Sorting", "Week 1, not taught yet", "Ready")
    dlg.list.setCurrentRow(0)
    dlg.btn_taught.click()
    now = datetime.now()
    assert _course_rows(dlg)[0] == ("Sorting", f"Week 1, taught {now.day} {now:%B}", "Taught")


def test_a_lesson_s_menu_moves_it_and_takes_it_off_the_list(course) -> None:
    dlg, tmp = course
    second = dlg.list.keys()[1]
    names = [a.text() for a in dlg.menu_for(second).actions() if a.text()]
    assert names == ["Open lesson", "Mark as taught", "Move up", "Move down", "Remove from the course"]
    next(a for a in dlg.menu_for(second).actions() if a.text() == "Move up").trigger()
    assert [t for t, _l, _c in _course_rows(dlg)][:2] == ["Searching", "Sorting"] and dlg.list.key() == second
    next(a for a in dlg.menu_for(second).actions() if a.text() == "Remove from the course").trigger()
    assert len(dlg.list.keys()) == 2 and (tmp / "Searching").is_dir()


def test_a_lesson_whose_folder_is_gone_says_so(course) -> None:
    dlg, tmp = course
    (tmp / "Recursion").rmdir()
    dlg.refresh()
    assert _course_rows(dlg)[2][2] == "Missing"
    opened = []
    dlg.lesson_open_requested.connect(opened.append)
    dlg.list.setCurrentRow(2)
    dlg.btn_open.click()
    assert opened == [] and "Recursion" in dlg.lbl_status.text() and dlg.lbl_status.isVisible()


# -- Student lesson pack -------------------------------------------------------------------------

@pytest.fixture
def pack(show, tmp_path):
    from application.lesson_packager import PackageOptions, SlideInfo
    from ui.dialogs.lesson_packager_dialog import LessonPackagerDialog

    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.c").write_text("int main(void) { return 0; }\n", encoding="utf-8")
    (tmp_path / "src" / "demo.py").write_text("print(1)\n", encoding="utf-8")
    (tmp_path / "sort_ref.c").write_text("/* answer */\n", encoding="utf-8")
    deck = tmp_path / "Sorting.pptx"
    deck.write_bytes(b"x" * 2048)
    base = PackageOptions("Sorting", slides=[SlideInfo(i, f"Slide {i}") for i in (1, 2, 3)], deck_path=deck,
                          starter_files=("src/main.c", "src/demo.py"), reference_files=(tmp_path / "sort_ref.c",),
                          notes_markdown="# mine")
    return show(LessonPackagerDialog(tmp_path, base, checkpoints=[("c1", "Before sorting")]))


def test_answers_and_private_notes_stay_out_until_ticked(pack) -> None:
    assert not pack.findChildren(QTreeWidget)
    assert not pack.chk_refs.isChecked() and not pack.chk_notes.isChecked()
    assert not any("sort_ref" in n or n.startswith("notes") for n in pack.plan.names())
    assert "hidden unless you tick this" in _words(pack)
    pack.chk_refs.setChecked(True)
    assert any("sort_ref" in n for n in pack.plan.names())


def test_the_list_beside_shows_exactly_what_students_get(pack) -> None:
    shown = [r.toolTip() for r in pack.preview.rows]
    assert shown == [e.arcname for e in pack.plan.entries]
    assert pack.lbl_total.text().startswith(f"{len(shown)} files, ")
    pack.chk_starter.setChecked(False)
    assert not any(n.endswith("main.c") for n in pack.plan.names())
    assert [r.toolTip() for r in pack.preview.rows] == [e.arcname for e in pack.plan.entries]


def test_single_slides_and_files_can_still_be_chosen(pack) -> None:
    assert not pack.starter_list.isVisible()
    pack.btn_choose_starter.click()
    assert pack.starter_list.isVisible()
    pack.starter_list.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert not any(n.endswith("main.c") for n in pack.plan.names()) and any(n.endswith("demo.py") for n in pack.plan.names())
    assert pack.chk_starter.isChecked() and "demo.py" in _words(pack) and "1 of 2" in _words(pack)
    pack.chk_slides.setChecked(False)
    assert pack.options().chosen_slides == set()


def test_changes_since_belongs_to_the_end_of_class_bundle(pack) -> None:
    assert not pack.combo_cp.isEnabled()
    pack.chk_end.setChecked(True)
    assert pack.combo_cp.isEnabled() and pack.combo_cp.itemText(1) == "Before sorting"


# -- Share ---------------------------------------------------------------------------------------

def test_share_says_what_students_see_and_keeps_notes_off(show) -> None:
    from ui.classroom_share import StartShareDialog

    dlg = show(StartShareDialog(["192.168.1.20"]))
    said = _words(dlg)
    for text in ("Share with the class", "Nothing goes to the internet", "What students see", "Slides, with your drawings",
                 "Code in the open tab", "Only while you show it", "Notes you marked for sharing", "private networks only"):
        assert text in said, text
    opts = dlg.options()
    assert opts.slide and opts.code and opts.board and opts.benchmarks and not opts.notes
    assert dlg.host() == "192.168.1.20" and dlg.net.findData("127.0.0.1") > 0 and dlg.net.findData("0.0.0.0") > 0
    _button(dlg, "Start sharing").click()
    assert dlg.result() == 1


def test_sharing_is_on_can_stop_it_and_show_it_on_the_projector(teacher_win) -> None:
    w = teacher_win
    ui = w.share_ui
    ui.exec_dialogs = False
    ui.choose = lambda dlg: (dlg.net.setCurrentIndex(dlg.net.findData("127.0.0.1")), True)[1]
    assert ui.start(show_info=False)
    info = ui.show_info()
    info.show()
    _pump()
    assert info.lbl_title.text() == "Sharing is on" and info.lbl_purpose.text() == "No phones joined yet"
    assert info.btn_projector.text() == "Show on projector"
    info.btn_projector.click()
    _pump()
    assert ui.join_visible and info.btn_projector.text() == "Hide from projector"
    info.btn_projector.click()
    assert not ui.join_visible
    info.btn_stop.click()
    _pump()
    assert not w.controller.share.active and not info.isVisible()


def test_joined_phones_are_counted_in_words() -> None:
    from ui.classroom_share import phones_joined

    assert [phones_joined(n) for n in (0, 1, 12)] == ["No phones joined yet", "1 phone joined", "12 phones joined"]


# -- Connect your phone --------------------------------------------------------------------------

def test_the_phone_window_waits_asks_and_shows_who_is_connected(show) -> None:
    from application.presenter_remote import RemoteViewState
    from ui.presenter_remote_ui import ConnectPhoneDialog

    calls = []
    ui = SimpleNamespace(begin=lambda: calls.append("begin"), approve=lambda: calls.append("approve"),
                         reject=lambda: calls.append("reject"), revoke=lambda: calls.append("revoke"),
                         c=SimpleNamespace(share_qr=lambda _u: [[True, False], [False, True]]))
    dlg = show(ConnectPhoneDialog(ui))
    dlg.apply(RemoteViewState(waiting_for_phone=True, code="482913", url="http://x/#k", plain_url="http://x", seconds_left=61))
    said = _words(dlg)
    assert "Keep this off the projector" in said and dlg.lbl_code.text() == "482 913" and "1:01" in dlg.lbl_wait.text()
    dlg.btn_new.click()
    dlg.apply(RemoteViewState(pending_device="Pixel 8"))
    assert dlg.lbl_device.text() == "Pixel 8" and not dlg.btn_new.isVisible()
    dlg.btn_approve.click()
    dlg.apply(RemoteViewState(connected_device="Pixel 8"))
    assert "Pixel 8" in dlg.lbl_connected.text()
    dlg.btn_revoke.click()
    assert calls == ["begin", "approve", "revoke"]


# -- Start a poll, Pause and predict -------------------------------------------------------------

def test_answers_have_a_letter_each_and_can_be_added_and_removed(show) -> None:
    from ui.widgets.answer_rows import AnswerRows

    rows = show(AnswerRows())
    assert len(rows.boxes) == 3 and rows.texts() == []
    rows.set_texts(["O(n)", "O(n log n)", "O(n\u00b2)", "O(1)"])
    assert [b.accessibleName() for b in rows.boxes] == [f"Answer {x}" for x in "ABCD"]
    rows.remove(1)
    assert rows.texts() == ["O(n)", "O(n\u00b2)", "O(1)"] and [x.text() for x in rows.letters] == ["A", "B", "C"]
    rows.btn_add.click()
    assert len(rows.boxes) == 4 and rows.boxes[3].hasFocus()
    rows.set_texts([str(i) for i in range(8)])
    assert not rows.btn_add.isEnabled(), "a poll has at most eight answers"


def test_several_answers_can_be_pasted_at_once(show) -> None:
    from ui.widgets.answer_rows import AnswerRows

    rows = show(AnswerRows())
    QApplication.clipboard().setText("3\n6\nIt does not compile\n")
    rows.boxes[0].setFocus()
    QTest.keyClick(rows.boxes[0], Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert rows.texts() == ["3", "6", "It does not compile"]


def test_a_poll_is_checked_before_it_starts(show) -> None:
    from ui.polls import StartPollDialog

    dlg = show(StartPollDialog())
    assert dlg.lbl_title.text() == "Start a poll" and "Only the totals are kept" in _words(dlg)
    dlg.btn_start.click()
    assert dlg.isVisible() and "question" in dlg.lbl_error.text()
    dlg.question.setText("What is the worst case?")
    dlg.answers.set_texts(["O(n)"])
    dlg.btn_start.click()
    assert dlg.isVisible() and "two" in dlg.lbl_error.text()
    dlg.answers.set_texts([])  # students type a short answer
    dlg.btn_start.click()
    assert dlg.result() == 1 and dlg.values() == ("What is the worst case?", "predict", [])


def test_pause_and_predict_is_filled_from_the_lesson(show) -> None:
    from domain.predict import PredictQuestion
    from ui.pause_predict import StartPredictDialog

    dlg = show(StartPredictDialog(questions=[PredictQuestion("q1", "What does it print?", ("1", "2"), explanation="Loops start at 0.")]))
    assert dlg.lbl_title.text() == "Pause and predict"
    assert dlg.values() == ("What does it print?", ("1", "2"), "Loops start at 0.")
    dlg.answers.set_texts(["same", "Same"])
    dlg.btn_start.click()
    assert dlg.isVisible() and "two different" in dlg.lbl_error.text()


# -- Student work --------------------------------------------------------------------------------

def test_student_work_shows_who_sent_what_and_when(teacher_win) -> None:
    from domain.submissions import CodeSubmission
    from ui.dialogs.submissions_quiz_dialog import SubmissionsQuizDialog

    work = [CodeSubmission(str(i), "s", f"st{i}", "main.c", f"{i}/main.c", 40, "2026-12-18T11:5%d:00Z" % i, name_shared=i == 2,
                           display_name=name) for i, name in enumerate(("Tariro", "Rudo", "Farai"))]
    subs = SimpleNamespace(active=True, session_id="s", sessions=lambda: ["s"], list_session=lambda _s: work,
                           read_submission=lambda i: "a\nb\n" * (int(i) + 1), diff_against_reference=lambda _i, _m: "-a\n+b\n")
    dlg = SubmissionsQuizDialog(subs, teacher_win.controller.quizzes, compare_with=lambda: ("src/main.c", "a"), parent=teacher_win)
    dlg.show()
    _pump()
    rows = [(r.lbl_title.text(), r.lbl_line.text().split(",")[0]) for r in dlg.list_subs.rows()]
    assert rows == [("Tariro", "2 lines"), ("Rudo", "4 lines"), ("Farai", "6 lines")] and "Same name" in _words(dlg)
    assert dlg.btn_open.isChecked() and isinstance(dlg.btn_open, Switch) and not dlg.session_combo.isVisible()
    assert "never runs by itself" in _words(dlg) and dlg.txt_sub.toPlainText() == "a\nb\n", "the first one is open"
    dlg.list_subs.setCurrentRow(1)
    assert dlg.btn_copy.isEnabled() and dlg.txt_sub.isVisible()
    dlg.btn_view_diff.click()
    assert dlg.txt_diff.isVisible() and dlg.txt_diff.toPlainText() == "-a\n+b\n"
    dlg.tabs.setCurrentIndex(1)
    assert dlg.btn_quiz_start.isVisible() and not dlg.btn_copy.isVisible() and not dlg.accepting.isVisible()
    dlg.close()
    dlg.deleteLater()
