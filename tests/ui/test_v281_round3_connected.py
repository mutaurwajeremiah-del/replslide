"""v2.8.1 audit: breakpoints, lesson templates and courses work from the main window.

v2.7.0 built these as separate parts that no menu, button or command reached."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog

from application.course_service import CourseService
from application.execution_lens import LensState

LOOP = "total = 0\nfor i in range(3):\n    total += i\nprint(total)\n"


def _open(w, rel: str, text: str) -> None:
    path = w.controller.projects.root / rel
    path.write_text(text, encoding="utf-8")
    w.controller.open_file(rel, activate=True)
    QApplication.processEvents()


def _click_gutter(w, line: int) -> None:
    ed = w.workbench.editor
    block = ed.document().findBlockByNumber(line - 1)
    y = ed.blockBoundingGeometry(block).translated(ed.contentOffset()).center().y()
    QTest.mouseClick(ed.line_area, Qt.MouseButton.LeftButton, pos=QPointF(4, y).toPoint())
    QApplication.processEvents()


def _trace(w) -> None:
    w.execute_command("run.trace")
    end = time.monotonic() + 30
    while w.controller.lens.view_state().state is not LensState.READY and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)
    assert w.controller.lens.view_state().state is LensState.READY


# ---------------------------------------------------------------- breakpoints (R3-6)

def test_continue_stops_at_a_clicked_breakpoint(teacher_win) -> None:
    w = teacher_win
    _open(w, "src/loop.py", LOOP)
    _click_gutter(w, 3)
    _trace(w)
    panel = w.bottom_panel.lens
    for hit in (1, 2, 3):
        panel.btn_continue.click()
        st = w.controller.lens.view_state()
        assert (st.step.line, st.hit_count) == (3, hit)
        assert f"hit {hit}" in panel.lbl_pos.text()
    panel.btn_continue.click()
    assert "No more breakpoints" in panel.lbl_pos.text()


def test_stepping_on_clears_the_breakpoint_message(teacher_win) -> None:
    w = teacher_win
    _open(w, "src/loop.py", LOOP)
    _click_gutter(w, 3)
    _trace(w)
    w.bottom_panel.lens.btn_continue.click()
    w.bottom_panel.lens.btn_step.click()
    assert "Breakpoint" not in w.bottom_panel.lens.lbl_pos.text()


def test_continue_without_breakpoints_says_how_to_set_one(teacher_win) -> None:
    w = teacher_win
    _open(w, "src/loop.py", LOOP)
    _trace(w)
    w.bottom_panel.lens.btn_continue.click()
    assert "line number" in w.bottom_panel.lens.lbl_pos.text()


def test_breakpoints_belong_to_their_file_and_survive_reopening(teacher_win) -> None:
    w = teacher_win
    root = w.controller.projects.root
    _open(w, "src/one.py", LOOP)
    _click_gutter(w, 3)
    _open(w, "src/two.py", LOOP)
    gutter = w.workbench.editor.line_area
    assert gutter.breakpoints == set()
    w.controller.open_file("src/one.py", activate=True)
    assert gutter.breakpoints == {3}
    w.controller.close_project()
    assert w.controller.lens.breakpoints_for("src/one.py") == set()
    w._open_project_folder(root)
    w.controller.open_file("src/one.py", activate=True)
    assert gutter.breakpoints == {3}


def test_breakpoint_follows_its_line_while_editing(teacher_win) -> None:
    w = teacher_win
    _open(w, "src/loop.py", LOOP)
    _click_gutter(w, 3)
    ed = w.workbench.editor
    cur = QTextCursor(ed.document())
    cur.insertText("# a new first line\n")
    assert ed.line_area.breakpoints == {4}
    assert w.controller.lens.breakpoints_for("src/loop.py") == {4}
    cur.movePosition(QTextCursor.MoveOperation.Start)
    cur.movePosition(QTextCursor.MoveOperation.NextBlock, QTextCursor.MoveMode.KeepAnchor)
    cur.removeSelectedText()
    assert ed.line_area.breakpoints == {3}


def test_moved_breakpoint_is_kept_when_quitting_with_the_project_open(teacher_win) -> None:
    w = teacher_win
    _open(w, "src/loop.py", LOOP)
    _click_gutter(w, 3)
    QTextCursor(w.workbench.editor.document()).insertText("# a new first line\n")
    saved = w.controller.projects.root / ".pw" / "breakpoints.json"
    w.controller.shutdown()
    assert json.loads(saved.read_text(encoding="utf-8")) == {"src/loop.py": [4]}


def test_f9_toggles_a_breakpoint_from_the_keyboard(teacher_win) -> None:
    w = teacher_win
    _open(w, "src/loop.py", LOOP)
    w.workbench.editor.goto_line(2)
    w.execute_command("run.toggle_breakpoint")
    assert w.workbench.editor.line_area.breakpoints == {2}
    w.execute_command("run.toggle_breakpoint")
    assert w.workbench.editor.line_area.breakpoints == set()


def test_no_fake_dot_in_files_the_lens_cannot_trace(teacher_win) -> None:
    w = teacher_win
    _open(w, "src/a.js", "let a = 1;\nlet b = 2;\n")
    _click_gutter(w, 2)
    assert w.workbench.editor.line_area.breakpoints == set()
    assert any("Python, C and C++" in s for s in w._seen)


# ---------------------------------------------------------------- lesson templates (R3-1)

@pytest.fixture
def new_project(teacher_win, tmp_path, monkeypatch):
    """Create a project through the real New Project dialog with a lesson template chosen."""
    from ui.dialogs.new_project_wizard import NewProjectDialog

    def create(template_id: str, topic: str, name: str = "Templated"):
        def fill(dlg, *_a):
            dlg.name_edit.setText(name)
            dlg.loc_edit.setText(str(tmp_path / "made"))
            dlg.cmb_template.setCurrentIndex(dlg.cmb_template.findData(template_id))
            dlg.ed_template_topic.setText(topic)
            dlg.btn_ok.click()
            return dlg.result()

        (tmp_path / "made").mkdir(exist_ok=True)
        monkeypatch.setattr(NewProjectDialog, "exec", fill)
        teacher_win._open_new_project_dialog()
        QApplication.processEvents()
        assert teacher_win.controller.projects.root == tmp_path / "made" / name
        return teacher_win

    return create


def test_choosing_a_lesson_template_fills_the_project(new_project) -> None:
    w = new_project("python_lab", "Merge Sort")
    root = w.controller.projects.root
    assert w.controller.tabs.active == "src/merge_sort.py"
    assert "Merge Sort" in (root / "src/merge_sort.py").read_text(encoding="utf-8")
    assert "Merge Sort" in w.workbench.notes_view.text()  # visible in the Notes pane, not a stray file


def test_a_topic_with_quotes_still_gives_code_that_compiles(new_project) -> None:
    w = new_project("python_lab", 'The "Big O" \\ notation')
    src = w.controller.projects.root / w.controller.tabs.active
    compile(src.read_text(encoding="utf-8"), str(src), "exec")


def test_a_maths_template_makes_a_notes_project(new_project) -> None:
    w = new_project("maths_derivation", "Eigenvalues")
    assert w.controller.projects.manifest.workspace_type == "notes_only"
    assert "Derivation" in w.workbench.notes_view.text() and "Exit Check" in w.workbench.notes_view.text()


@pytest.mark.parametrize("topic", ["100% of */ comments", "con", "x" * 300, "数据结构"])
def test_awkward_topics_still_make_a_c_lab_that_prints_them(new_project, topic) -> None:
    w = new_project("c_lab", topic)
    text = (w.controller.projects.root / w.controller.tabs.active).read_text(encoding="utf-8")
    assert "%" not in text and text.count("*/") == 1


def test_no_template_leaves_the_normal_starter(new_project) -> None:
    w = new_project("", "")
    assert not (w.controller.projects.root / "notes/lesson_notes.md").exists()


# ---------------------------------------------------------------- courses (R3-2)

@pytest.fixture
def shown(monkeypatch):
    """Capture the Course window the command opens."""
    from ui.dialogs.course_view import CourseViewDialog

    dialogs: list = []

    def fake_exec(self, *_a):
        dialogs.append(self)
        self.titles = [self.table.item(r, 1).text() for r in range(self.table.rowCount())]
        action = getattr(fake_exec, "action", None)
        if action:
            action(self)
        return self.result()

    monkeypatch.setattr(CourseViewDialog, "exec", fake_exec)
    return dialogs, fake_exec


def test_new_course_from_the_menu(teacher_win, tmp_path, monkeypatch, shown) -> None:
    dialogs, _ = shown
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Algorithms", True))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path / "course"))
    teacher_win.execute_command("file.new_course")
    assert len(dialogs) == 1
    assert json.loads((tmp_path / "course/course.json").read_text(encoding="utf-8"))["title"] == "Algorithms"


def test_new_course_never_replaces_an_existing_one(teacher_win, tmp_path, monkeypatch, shown) -> None:
    dialogs, _ = shown
    svc = CourseService()
    course = svc.create_course(tmp_path / "course", "Last year")
    svc.add_lesson_ref(course, title="Week one", path=tmp_path)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Oops", True))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path / "course"))
    teacher_win.execute_command("file.new_course")
    assert svc.load_course(course).title == "Last year"
    assert dialogs[0].titles == ["Week one"]


def test_opening_a_lesson_from_its_course(teacher_win, tmp_path, monkeypatch, shown) -> None:
    _dialogs, fake_exec = shown
    w = teacher_win
    lesson = w.controller.projects.root
    course = CourseService().create_course(tmp_path / "course", "Algorithms")
    CourseService().add_lesson_ref(course, title="Sorting", path=lesson)
    w.controller.close_project()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(course), ""))
    fake_exec.action = lambda dlg: dlg.btn_open.click()
    w.execute_command("file.open_course")
    assert w.controller.projects.root == lesson


def test_marking_a_lesson_as_taught(teacher_win, tmp_path, monkeypatch, shown) -> None:
    _dialogs, fake_exec = shown
    course = CourseService().create_course(tmp_path / "course", "Algorithms")
    CourseService().add_lesson_ref(course, title="Sorting", path=tmp_path)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(course), ""))
    fake_exec.action = lambda dlg: dlg.btn_taught.click()
    teacher_win.execute_command("file.open_course")
    assert CourseService().load_course(course).lessons[0].last_taught_utc


def test_a_damaged_course_file_gives_a_message(teacher_win, tmp_path, monkeypatch, shown) -> None:
    dialogs, _ = shown
    bad = tmp_path / "course.json"
    bad.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(bad), ""))
    teacher_win.execute_command("file.open_course")
    assert dialogs == []
    assert any(s.startswith("warning:") and "course" in s.lower() for s in teacher_win._seen)


def test_lessons_inside_the_course_folder_move_with_it(tmp_path) -> None:
    svc = CourseService()
    course = svc.create_course(tmp_path / "course", "Algorithms")
    (tmp_path / "course/week1").mkdir()
    ref = svc.add_lesson_ref(course, title="W1", path=tmp_path / "course/week1").lessons[0]
    assert ref.path == "week1"


def test_opening_a_course_never_contacts_a_network_server(tmp_path, monkeypatch) -> None:
    course = CourseService().create_course(tmp_path / "course", "Algorithms")
    data = json.loads(course.read_text(encoding="utf-8"))
    data["lessons"] = [{"lesson_id": "a", "title": "L", "path": "//someone-else/share/x", "week": 1}]
    course.write_text(json.dumps(data), encoding="utf-8")
    probed: list[str] = []
    real = Path.is_dir
    monkeypatch.setattr(Path, "is_dir", lambda self, **k: (probed.append(str(self)), real(self, **k))[1])
    ref = CourseService().load_course(course).lessons[0]
    CourseService().lesson_status(course.parent, ref)
    assert probed == []


# ---------------------------------------------------------------- the check that was missing

def test_every_feature_module_is_reachable_from_the_app() -> None:
    """A module nothing imports is a feature nobody can open. Entry points: app and bootstrap."""
    import ast

    root = Path(__file__).resolve().parents[2]
    packages = ("application", "contracts", "core", "domain", "infrastructure", "ui")
    modules = {}
    for pkg in packages:
        for path in (root / pkg).rglob("*.py"):
            parts = path.relative_to(root).with_suffix("").parts
            modules[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = path
    todo = [root / "app.py", root / "bootstrap.py"]
    reached: set[str] = set()
    while todo:
        for node in ast.walk(ast.parse(todo.pop().read_text(encoding="utf-8-sig"))):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            for name in names:
                if name in modules and name not in reached:
                    reached.add(name)
                    todo.append(modules[name])
    features = {m for m in modules if m.startswith(("application.", "ui.dialogs.")) and m not in reached}
    assert features == NOT_CONNECTED_YET


# Built, but not reachable from the app yet. Remove a line when its feature is connected.
NOT_CONNECTED_YET = {
    "application.replay_video",
    "application.submissions",
    "application.update_service",
    "ui.dialogs.submissions_quiz_dialog",
}
