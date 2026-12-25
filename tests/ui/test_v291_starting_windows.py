"""v2.9.1 stage 3: New project, Welcome and Recover, as drawn."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from contracts.view_states import CompilerEnv, EnvironmentViewState, EnvItem, PythonEnv


def _pump(n: int = 6) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _words(w) -> str:
    return "\n".join(lbl.text() for lbl in w.findChildren(QLabel) if lbl.isVisibleTo(w))


# -- new project -------------------------------------------------------------

@pytest.fixture
def new(shared_win, tmp_path, monkeypatch):
    from ui.dialogs.new_project_wizard import NewProjectDialog

    monkeypatch.setattr(NewProjectDialog, "_stay_on_screen", lambda self: None)  # the test screen is only 640 wide
    d = NewProjectDialog(default_parent_dir=tmp_path, parent=shared_win)
    d.show()
    _pump()
    yield d
    d.close()


def test_new_project_is_one_round_window_with_the_drawn_words(new) -> None:
    from ui.widgets.dialog_shell import DialogShell

    assert isinstance(new, DialogShell) and new.width() == 720
    text = _words(new)
    for line in (
        "New project", "Name your lesson and choose what goes in it. You can change all of this later.",
        "Project name", "Folder", "What will you teach with?", "Code + slides", "Live coding beside a deck",
        "Notes and whiteboard", "A deck you can draw on", "Starter language", "GCC or Clang", "Runs instantly",
        "No starter file", "Slides (optional)", "Lesson template",
    ):
        assert line in text, line
    assert new.btn_ok.text() == "Create project" and new.cmb_template.currentText() == "None"
    assert new.lbl_resolved_path.text().startswith("Creates ")
    assert new.form_scroll.verticalScrollBar().maximum() == 0, "all of it shows without scrolling"


def test_the_chosen_cards_are_marked_and_can_be_picked_with_the_keyboard(new) -> None:
    assert [c.lang_id for c in new._type_cards if c.isChecked()] == ["code_and_presentation"]
    assert [c.lang_id for c in new._lang_cards if c.isChecked()] == ["c"]
    python = next(c for c in new._lang_cards if c.lang_id == "python")
    python.setFocus()
    QTest.keyClick(python, Qt.Key.Key_Space)
    assert [c.lang_id for c in new._lang_cards if c.isChecked()] == ["python"]
    python.click()
    assert python.isChecked(), "a second press does not leave it with none"
    assert python.accessibleName() == "Python 3 starter language"


def test_extra_choices_appear_only_when_they_matter(new) -> None:
    before = new.height()
    assert not new.rad_link.isVisible() and not new.ed_template_topic.isVisible() and not new.ref_edit.isVisible()
    new.deck_edit.setText("C:/decks/week3.pptx")
    _pump()
    assert new.rad_link.isVisible() and new.rad_copy.isVisible()
    new.cmb_template.setCurrentIndex(new.cmb_template.findData("python_lab"))
    new.btn_add_ref.click()
    _pump()
    assert new.ed_template_topic.isVisible() and new.ref_edit.isVisible() and not new.btn_add_ref.isVisible()
    assert new.height() > before and new.form_scroll.verticalScrollBar().maximum() == 0, "the window makes room"
    new.deck_edit.clear()
    new.cmb_template.setCurrentIndex(0)
    assert not new.rad_link.isVisible() and not new.ed_template_topic.isVisible()


def test_what_is_wrong_is_said_beside_the_button(new, tmp_path) -> None:
    (tmp_path / "Taken").mkdir()
    new.name_edit.setText("Taken")
    assert "already exists" in new.lbl_resolved_path.text() and not new.btn_ok.isEnabled()
    new.name_edit.setText("Free")
    new.ref_edit.setText(str(tmp_path / "missing.c"))
    assert "missing.c" in new.lbl_resolved_path.text() and not new.btn_ok.isEnabled()
    assert new.ref_edit.isVisible(), "the field with the problem is on screen"
    new.ref_edit.clear()
    assert new.btn_ok.isEnabled()


def test_a_template_card_names_its_template(shared_win, tmp_path) -> None:
    from application.samples_and_templates import TEMPLATE_BY_ID
    from ui.dialogs.new_project_wizard import NewProjectDialog

    d = NewProjectDialog(default_parent_dir=tmp_path, template=TEMPLATE_BY_ID["maths_chalk_talk"], parent=shared_win)
    d.show()
    _pump()
    assert TEMPLATE_BY_ID["maths_chalk_talk"].title in d.lbl_purpose.text()
    assert not d.cmb_template.isVisible()
    d.close()


# -- welcome -----------------------------------------------------------------

ENV = EnvironmentViewState(
    powerpoint=EnvItem(True, "16.0"), python=PythonEnv(True, "3.13.9"), c_compiler=CompilerEnv(True, "GCC", "14.2")
)


def test_welcome_shows_what_is_ready(shared_win) -> None:
    from ui.dialogs import FirstRunNoticeDialog

    d = FirstRunNoticeDialog(ENV, shared_win)
    d.show()
    _pump()
    text = _words(d)
    for line in ("Welcome to ReplSlide", "Live code, slides, notes and a whiteboard in one window.", "Microsoft PowerPoint",
                 "Version 16", "Version 3.13.9", "C and C++ compiler", "GCC 14.2", "It is not a sandbox."):
        assert line in text, line
    assert text.count("Ready") == 3
    assert d.btn_start.text() == "Get started" and not d.wants_sample
    d.btn_start.click()
    assert d.result() == 1 and not d.wants_sample


def test_welcome_says_what_is_missing_and_what_still_works(shared_win) -> None:
    from ui.dialogs import FirstRunNoticeDialog

    d = FirstRunNoticeDialog(EnvironmentViewState(), shared_win)
    d.show()
    text = _words(d)
    assert text.count("Not found") == 3 and "outline" in text
    d.close()


def test_the_sample_button_opens_the_first_sample(teacher_win, monkeypatch, tmp_path) -> None:
    from application.samples_and_templates import SAMPLE_PROJECTS
    from ui import main_window as mw

    w = teacher_win
    w._samples_root = tmp_path / "Samples"
    monkeypatch.setattr(mw.FirstRunNoticeDialog, "exec", lambda self: self.btn_sample.click())
    w._show_welcome()
    assert w.controller.projects.root == tmp_path / "Samples" / SAMPLE_PROJECTS[0].folder_name


# -- recover -----------------------------------------------------------------

def _found(rel: str, reason: str = "journal_newer_than_file", ago: timedelta = timedelta()) -> SimpleNamespace:
    stamp = (datetime.now(timezone.utc) - ago).isoformat()
    return SimpleNamespace(rel_path=rel, reason=reason, entry=SimpleNamespace(timestamp_utc=stamp))


@pytest.fixture
def recover(shared_win):
    from ui.dialogs import RecoveryDialog

    made = []

    def make(found, **kw):
        d = RecoveryDialog(found, shared_win, **kw)
        d.show()
        _pump()
        made.append(d)
        return d

    yield make
    for d in made:
        d.close()


def test_recover_lists_each_file_and_restores_the_ticked_ones(recover) -> None:
    d = recover([_found("src/main.c"), _found("notes/notes.md")])
    now = datetime.now().strftime("%H:")
    text = _words(d)
    assert "main.c" in text and "notes.md" in text and f"Saved copy from {now}" in text and "newer than the file" in text
    assert d.btn_restore.text() == "Restore 2 files"
    d.rows[1].tick.setChecked(False)
    assert d.btn_restore.text() == "Restore 1 file"
    d.rows[0].tick.setChecked(False)
    assert not d.btn_restore.isEnabled()
    d.rows[0].tick.setChecked(True)
    d.btn_restore.click()
    assert d.choice == "restore_all" and d.picked == ("src/main.c",)


def test_a_file_that_is_newer_than_its_copy_cannot_be_ticked(recover) -> None:
    d = recover([_found("a.c"), _found("b.c", "file_newer_than_snapshot")])
    assert not d.rows[1].tick.isEnabled() and not d.rows[1].tick.isChecked()
    assert d.btn_restore.text() == "Restore 1 file"
    only = recover([_found("b.c", "file_newer_than_snapshot")])
    assert not only.btn_restore.isEnabled() and "newer" in only.lbl_purpose.text()


def test_the_day_is_named_when_the_copy_is_older(recover) -> None:
    d = recover([_found("a.c", ago=timedelta(days=40))])
    then = datetime.now() - timedelta(days=40)
    assert f"{then.day} {then:%B}" in _words(d)


def test_compare_shows_one_files_changes_and_hides_them_again(recover) -> None:
    d = recover([_found("a.c"), _found("b.c")], diff_for=lambda rel: f"+{rel}")
    assert not d.diff_view.isVisible()
    d.rows[1].btn_compare.click()
    assert d.diff_view.isVisible() and d.diff_view.toPlainText() == "+b.c"
    d.rows[0].btn_compare.click()
    assert d.diff_view.toPlainText() == "+a.c" and not d.rows[1].btn_compare.isChecked()
    d.rows[0].btn_compare.click()
    assert not d.diff_view.isVisible()


def test_many_files_scroll_instead_of_filling_the_screen(recover) -> None:
    d = recover([_found(f"src/f{i}.c") for i in range(40)])
    assert d.height() <= 520 and len(d.rows) == 40


def test_nothing_to_restore_is_said_plainly(recover) -> None:
    d = recover([])
    assert "did not close" in d.lbl_purpose.text() and d.btn_restore.isEnabled()
    d.btn_restore.click()
    assert d.choice == "restore_all"


@pytest.mark.parametrize("name, version, shown", [
    ("gcc", "gcc.EXE (MinGW-W64 x86_64-ucrt-posix-seh, built by Brecht Sanders, r2) 14.2.0", "GCC 14.2"),
    ("clang", "clang version 18.1.8", "Clang 18.1"),
    ("GCC", "14.2", "GCC 14.2"),
    ("cl", "", "Microsoft C++"),
    ("gcc", "", "GCC"),
])
def test_the_compiler_is_named_in_two_words(name, version, shown) -> None:
    from ui.dialogs.starting_dialogs import compiler_name

    assert compiler_name(name, version) == shown
