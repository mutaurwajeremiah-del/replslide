"""R3-7 through the real window and real HTTP: students send code and answer a quiz from the
Classroom Share page; the lecturer reads, compares and opens an anonymous copy."""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from PySide6.QtWidgets import QApplication

from tests.fakes.raw_http import request as raw_request

QUIZ = [
    {"question": "What does 2+2 print?", "options": ["3", "4"], "correct_option": "4"},
    {"question": "Is a list mutable?", "options": ["Yes", "No"], "correct_option": "Yes", "timer_s": 20},
]


class Phone:
    def __init__(self, c) -> None:
        self.host, self.port = c.share._server.address
        self.token = None
        self.token = self.post("/auth", {"pin": c.share.view_state().pin})[1]["token"]

    def _send(self, method, path, body=None):
        h = {"Content-Type": "application/json"}
        if self.token:
            h["X-PW-Token"] = self.token
        status, data, _ = raw_request(self.host, self.port, method, path,
                                      json.dumps(body).encode() if body is not None else None, h)
        return status, json.loads(data)

    def post(self, path, body):
        return self._send("POST", path, body)

    def extra(self):
        return self._send("GET", "/state")[1]["extra"]

    def hand_in(self, code="print(1)\n", name="Tariro Moyo", filename="main.py"):
        got = self.post("/submit/code", {"session_code": self.extra()["submit"]["session"],
                                         "student_id": name, "filename": filename, "code": code})
        QApplication.processEvents()
        return got


@pytest.fixture
def lesson(teacher_win):
    w = teacher_win
    w.controller.share.start("127.0.0.1", port=0)
    assert w.controller.share.active
    yield w
    w.controller.share.stop()


@pytest.fixture
def handing_in(lesson):
    lesson.execute_command("share.submissions")
    lesson.student_work.window.btn_open.click()
    lesson.controller.share.refresh()
    return lesson


def test_phones_see_nothing_until_the_lecturer_opens_it(lesson) -> None:
    ph = Phone(lesson.controller)
    assert ph.extra().get("submit") is None and ph.extra().get("quiz") is None
    assert ph.post("/submit/code", {"code": "x"})[0] == 409


def test_a_student_hands_in_code_and_the_lecturer_sees_it(handing_in) -> None:
    w = handing_in
    status, body = Phone(w.controller).hand_in("print('hi')\n")
    assert status == 200 and body["ok"]
    win = w.student_work.window
    assert win.list_subs.count() == 1 and "Tariro Moyo" in win.list_subs.rows()[0].lbl_title.text()
    win.list_subs.setCurrentRow(0)
    assert win.txt_sub.toPlainText() == "print('hi')\n"
    root = w.controller.projects.root / "submissions"
    assert [p.read_text(encoding="utf-8") for p in root.rglob("*.py")] == ["print('hi')\n"]



@pytest.mark.parametrize("name", ["José Ncube", "数据", "O'Brien  Two"])
def test_real_names_are_accepted_and_shown_as_typed(handing_in, name) -> None:
    status, _ = Phone(handing_in.controller).hand_in(name=name)
    assert status == 200
    assert " ".join(name.split()) in handing_in.student_work.window.list_subs.rows()[0].lbl_title.text()


def test_a_full_size_program_fits_through_the_network_limit(handing_in) -> None:
    code = ('print("a\\tb")\n' * 3000)[: 32 * 1024 - 1] + "\n"
    assert Phone(handing_in.controller).hand_in(code)[0] == 200
    assert Phone(handing_in.controller).hand_in(code + "#" * 200)[0] == 413


def test_big_bodies_need_the_pin_first(handing_in) -> None:
    ph = Phone(handing_in.controller)
    ph.token = "nope"
    assert ph.post("/submit/code", {"code": "x" * 50_000})[0] == 401


def test_running_a_students_program_is_always_the_lecturers_choice(handing_in) -> None:
    w = handing_in
    runs: list = []
    w.controller.execution.run = lambda *a, **k: runs.append(a)
    Phone(w.controller).hand_in("print('student')\n", filename="tariro.py")
    win = w.student_work.window
    win.list_subs.setCurrentRow(0)
    win.btn_copy.click()
    active = w.controller.tabs.active
    assert w.controller.buffer_text(active) == "print('student')\n"
    assert "tariro" not in active.lower() and runs == []
    # A copy: changing it in class never changes what the student handed in.
    w.controller.replace_buffer_text(active, "changed\n")
    w.controller.save_file(active)
    win.list_subs.setCurrentRow(0)
    win._show_selected()
    assert win.txt_sub.toPlainText() == "print('student')\n"


def test_compare_shows_the_difference_from_the_open_file(handing_in) -> None:
    w = handing_in
    (w.controller.projects.root / "src/mine.py").write_text("print(1)\n", encoding="utf-8")
    w.controller.open_file("src/mine.py")
    Phone(w.controller).hand_in("print(2)\n")
    win = w.student_work.window
    win.list_subs.setCurrentRow(0)
    assert "-print(1)" in win.txt_diff.toPlainText() and "+print(2)" in win.txt_diff.toPlainText()


def test_stopping_the_share_closes_hand_ins_and_the_quiz(handing_in) -> None:
    w = handing_in
    w.controller.share.stop()
    QApplication.processEvents()
    assert not w.controller.submissions.active
    assert not w.student_work.window.btn_open.isChecked()


def test_earlier_sessions_can_be_read_after_a_restart(handing_in) -> None:
    w = handing_in
    root = w.controller.projects.root
    Phone(w.controller).hand_in("print('old')\n")
    w.controller.close_project()
    w._open_project_folder(root)
    w.execute_command("share.submissions")
    win = w.student_work.window
    assert win.session_combo.count() == 1 and win.list_subs.count() == 1
    win.list_subs.setCurrentRow(0)
    assert win.txt_sub.toPlainText() == "print('old')\n"


def test_a_whole_class_handing_in_at_once(handing_in) -> None:
    phones = [Phone(handing_in.controller) for _ in range(4)]
    with ThreadPoolExecutor(4) as pool:
        got = [r[0] for r in pool.map(lambda p: p.post("/submit/code", {
            "session_code": handing_in.controller.submissions.session_code,
            "student_id": "same", "filename": "a.py", "code": "x=1\n"}), phones)]
    QApplication.processEvents()
    assert got == [200] * 4 and handing_in.student_work.window.list_subs.count() == 4


# ---------------------------------------------------------------- quiz

@pytest.fixture
def quiz(lesson):
    path = lesson.controller.projects.root / "conceptest_poll.json"
    path.write_text(json.dumps(QUIZ), encoding="utf-8")
    lesson.execute_command("share.quiz")
    lesson.student_work.window.load_quiz(path)
    lesson.student_work.window.btn_quiz_start.click()
    lesson.controller.share.refresh()
    return lesson


def test_quiz_runs_question_by_question(quiz, tmp_path) -> None:
    w, win = quiz, quiz.student_work.window
    ph = Phone(w.controller)
    q = ph.extra()["quiz"]
    assert q["question"] == "What does 2+2 print?" and q["options"] == ["3", "4"]
    assert ph.post("/quiz/vote", {"quiz": q["id"], "question_idx": 0, "answer": 1})[0] == 200
    assert ph.post("/quiz/vote", {"quiz": q["id"], "question_idx": 0, "answer": 0})[0] == 409
    QApplication.processEvents()
    assert "1 answer" in win.lbl_quiz_state.text()
    win.btn_next_q.click()
    q2 = ph.extra()["quiz"]
    assert q2["index"] == 1 and 0 < q2["remaining"] <= 20
    out = tmp_path / "r.csv"
    w.controller.quizzes.export_csv(out)
    assert "What does 2+2 print?,1,4,1" in out.read_text(encoding="utf-8")


def test_the_answer_never_reaches_a_phone_before_it_is_shown(quiz) -> None:
    ph = Phone(quiz.controller)
    q = ph.extra()["quiz"]
    assert "correct" not in q and "counts" not in q
    quiz.student_work.window.btn_reveal.click()
    q = ph.extra()["quiz"]
    assert q["correct"] == 1 and q["counts"] == [0, 0]
    # The answer is on the screen now, so it is too late to vote.
    assert ph.post("/quiz/vote", {"quiz": q["id"], "question_idx": 0, "answer": 1})[0] == 409


def test_a_question_closes_when_its_time_is_up(quiz) -> None:
    ph = Phone(quiz.controller)
    quiz.student_work.window.btn_next_q.click()
    svc = quiz.controller.quizzes
    real = svc._clock
    svc._clock = lambda: real() + 21
    q = svc.public_state()
    assert q["remaining"] == 0 and not q["open"]
    assert ph.post("/quiz/vote", {"quiz": q["id"], "question_idx": 1, "answer": 0})[0] == 409


def test_a_phone_still_showing_the_last_quiz_cannot_vote_in_the_new_one(quiz) -> None:
    assert Phone(quiz.controller).post("/quiz/vote", {"quiz": "old", "question_idx": 0, "answer": 0})[0] == 409


def test_a_bad_quiz_file_gives_a_message(quiz) -> None:
    bad = quiz.controller.projects.root / "bad.json"
    bad.write_text('[{"question":"q","options":["a","b"],"timer_s":"soon"}]', encoding="utf-8")
    quiz.student_work.window.load_quiz(bad)
    assert "could not" in quiz.student_work.window.lbl_status.text().lower()


def test_without_a_share_the_buttons_explain_what_to_do(teacher_win) -> None:
    teacher_win.execute_command("share.submissions")
    teacher_win.student_work.window.btn_open.click()
    assert not teacher_win.controller.submissions.active
    assert "Start sharing" in teacher_win.student_work.window.lbl_status.text()


def test_a_destroyed_window_is_not_updated(handing_in, caplog) -> None:
    import shiboken6

    shiboken6.delete(handing_in.student_work.window)
    handing_in.controller.submissions.close_session()
    QApplication.processEvents()
    assert "Event handler failed" not in caplog.text


def test_two_shares_on_one_computer_never_mix_up_their_students() -> None:
    """Windows lets a second program bind a busy port unless it is opened exclusively."""
    from application.classroom_page import render_page
    from infrastructure.network.lan_server import ClassroomServer

    def server(port: int) -> ClassroomServer:
        return ClassroomServer("127.0.0.1", port, "111111", lambda: {}, render_page(), clock=time.monotonic)

    first = server(0)
    second = None
    try:
        with pytest.raises(OSError):
            second = server(first.address[1])
    finally:
        for srv in filter(None, (first, second)):
            srv.start()
            srv.stop()


def test_exporting_the_project_leaves_out_students_names_and_code(handing_in, tmp_path) -> None:
    import zipfile

    from infrastructure.persistence.project_archive import export_project

    Phone(handing_in.controller).hand_in()
    out = tmp_path / "project.zip"
    export_project(handing_in.controller.projects.root, out)
    names = zipfile.ZipFile(out).namelist()
    assert names and not [n for n in names if n.startswith("submissions/")]


def test_the_lecturer_sees_the_choices_before_the_answer(quiz) -> None:
    win = quiz.student_work.window
    assert "A.  3" in win.lbl_answer.text() and "B.  4" in win.lbl_answer.text()
    assert "Answer" not in win.lbl_answer.text()
    win.btn_reveal.click()
    assert win.lbl_answer.text() == "Answer: 4"
