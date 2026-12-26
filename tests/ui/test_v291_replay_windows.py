"""v2.9.1 stage 7: Session replay, its two exports and Clip Studio, as drawn."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from domain.clip_studio import Scene
from domain.session_timeline import Delta, Marker, Session, Snap
from ui.widgets.dialog_shell import DialogShell


def _pump(n: int = 4) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _words(w) -> str:
    return "\n".join(x.text() for x in w.findChildren(QLabel) if x.isVisibleTo(w))


def _button(w, text: str) -> QPushButton:
    return next(b for b in w.findChildren(QPushButton) if b.text() == text)


def _session() -> Session:
    s = Session("s1", "2026-12-24T09:00:00")
    s.events += [Marker(0.0, "slide", "Slide 1: Sorting"), Snap(1.0, "src/main.c", "int a;\n"), Snap(1.0, "src/sort_demo.py", "a = 1\n"),
                 Marker(725.0, "run", "Ran main.c"), Delta(800.0, "src/main.c", 6, 0, " int b;"),
                 Marker(1100.0, "slide", "Slide 2: Merge"), Delta(2882.0, "src/main.c", 13, 0, " int c;")]
    return s


@pytest.fixture
def show(themed):
    opened = []

    def _show(dlg):
        opened.append(dlg)
        dlg.setModal(False)
        dlg.show()
        _pump()
        return dlg

    yield _show
    for dlg in opened:
        dlg.close()
        dlg.deleteLater()
    _pump()


# -- Session replay ------------------------------------------------------------------------------

@pytest.fixture
def replay(show):
    from ui.session_replay import ReplayDialog

    return show(ReplayDialog([_session()], lambda _f: "int a; int b; int c;\nint d;\n"))


def test_replay_reads_like_a_player(replay) -> None:
    assert isinstance(replay, DialogShell) and replay.lbl_title.text() == "Session replay"
    assert replay.session_combo.currentText() == "24 December, 09:00 (48 min)"
    assert replay.lbl_total.text() == "48:02" and replay.lbl_time.text() == "48:02"
    rows = replay.chapters.rows()
    assert [(r.lbl_title.text(), r.lbl_line.text()) for r in rows] == [
        ("Slide 1: Sorting", "00:00"), ("Ran main.c", "12:05"), ("Slide 2: Merge", "18:20")]
    assert _button(replay, "Export web page").objectName() == "ghostButton" and _button(replay, "Close")


def test_a_moment_moves_the_time_and_the_time_marks_its_moment(replay) -> None:
    replay.chapters.setCurrentRow(0)
    _pump()
    assert "int b" not in replay.view.toPlainText()
    replay.slider.setValue(replay.slider.maximum())
    _pump()
    assert "int c" in replay.view.toPlainText() and replay.chapters.currentRow() == 2, "the moment before this time"


def test_as_it_was_and_changes_since(replay) -> None:
    assert replay.btn_then.text() == "As it was" and replay.btn_then.isChecked() and replay.view.isVisible()
    replay.btn_since.click()
    assert replay.diff.isVisible() and not replay.view.isVisible() and "+int d;" in replay.diff.toPlainText()


def test_play_steps_through_the_changes_and_stops_at_the_end(replay) -> None:
    replay.step_ms = 5
    replay.btn_play.click()  # at the end: starts again from the beginning
    assert replay.playing and replay.slider.value() == 0
    for _ in range(200):
        QTest.qWait(5)
        if not replay.playing:
            break
    assert not replay.playing and replay.slider.value() == replay.slider.maximum()


def test_playing_keeps_the_changed_line_in_sight(show, monkeypatch) -> None:
    import ui.session_replay as sr

    long = "".join(f"line {i}\n" for i in range(400))
    s = Session("s2", "2026-12-24T09:00:00")
    s.events += [Snap(0.0, "a.py", long), Delta(1.0, "a.py", len(long), 0, "last"), Marker(2.0, "run", "Ran a.py"),
                 Delta(3.0, "a.py", 0, 0, "first ")]
    diffs = []
    real = sr.unified_diff
    monkeypatch.setattr(sr, "unified_diff", lambda *a, **k: (diffs.append(1), real(*a, **k))[1])
    dlg = show(sr.ReplayDialog([s], lambda _f: long))
    bar = dlg.view.verticalScrollBar()
    dlg.slider.setValue(0)
    _pump()
    assert bar.value() == 0
    dlg.slider.setValue(1)
    _pump()
    assert bar.value() > 300, "the change at the end of the file is on screen"
    at = bar.value()
    dlg.slider.setValue(2)  # nothing in this file changed
    _pump()
    assert bar.value() == at
    dlg.slider.setValue(3)
    _pump()
    assert bar.value() == 0
    assert not diffs, "nobody is looking at the changes"
    dlg.btn_since.click()
    assert diffs and "first" in dlg.diff.toPlainText()


def test_replay_without_recordings_says_how_to_make_one(show) -> None:
    from ui.session_replay import ReplayDialog

    dlg = show(ReplayDialog([], lambda _f: ""))
    assert "Record" in dlg.lbl_note.text() and not dlg.btn_export.isEnabled() and not dlg.btn_play.isEnabled()


def test_export_page_lists_the_files_and_keeps_the_promise(show) -> None:
    from ui.session_replay import ExportPreviewDialog

    dlg = show(ExportPreviewDialog(_session()))
    assert dlg.lbl_title.text() == "Export replay page" and dlg.lbl_purpose.text() == "A web page students can open offline."
    words = _words(dlg)
    assert "main.c" in words and "2 changes" in words and "no changes" in words.lower()
    assert "Private and speaker notes are never recorded." in words
    dlg.rows["src/main.c"].box.setChecked(False)
    assert [f for f, _e, _c in dlg.plan().files] == ["src/sort_demo.py"]
    dlg.rows["src/sort_demo.py"].box.setChecked(False)
    assert not dlg.btn_ok.isEnabled()


def test_export_video_says_what_is_in_it(show, teacher_win) -> None:
    from ui.session_replay import ReplayVideoDialog

    dlg = show(ReplayVideoDialog(teacher_win.controller, _session(), teacher_win))
    assert dlg.lbl_title.text() == "Export replay video"
    assert dlg.lbl_purpose.text() == "Shows the code, slides and runs. Drawings aren't included."
    words = _words(dlg)
    for text in ("Title", "Size", "Sound (optional)", "Files to show"):
        assert text in words, text
    assert dlg.size_combo.currentText() == "720p, smaller file" and dlg.btn_audio.text() == "Choose"
    assert dlg.btn_export.text() == "Export video"


# -- Clip Studio ---------------------------------------------------------------------------------

@pytest.fixture
def clip(show, teacher_win):
    from ui.clip_studio import ClipStudioDialog

    scenes = [Scene("title", "Sorting", duration_s=5.0), Scene("notes", "The invariant", body="After pass k", duration_s=9.0),
              Scene("code", "Watch it run", body="int a;", duration_s=12.0)]
    return show(ClipStudioDialog(teacher_win.controller, scenes, teacher_win))


def test_clip_studio_lists_the_scenes_with_their_seconds(clip) -> None:
    assert isinstance(clip, DialogShell) and clip.lbl_purpose.text() == "Turn a lesson into a short video."
    assert [(r.lbl_title.text(), r.lbl_line.text()) for r in clip.list.rows()] == [
        ("Sorting", "5 s"), ("The invariant", "9 s"), ("Watch it run", "12 s")]
    assert clip.lbl_total.text() == "3 scenes, 25 seconds"
    words = _words(clip)
    for text in ("Shape", "Heading", "On the card", "Narration and captions"):
        assert text in words, text
    clip.btn_tall.click()
    assert clip.plan.size == (1080, 1920)


def test_scenes_are_left_out_moved_and_added(clip) -> None:
    menu = {a.text(): a for a in clip.menu_for(1).actions() if a.text()}
    assert list(menu) == ["Move up", "Move down", "Leave out"]
    menu["Leave out"].trigger()
    assert not clip.plan.scenes[1].enabled and clip.list.rows()[1].lbl_line.text() == "Left out"
    assert clip.lbl_total.text() == "2 scenes, 16 seconds"
    {a.text(): a for a in clip.menu_for(1).actions()}["Put back"].trigger()
    assert clip.plan.scenes[1].enabled
    clip.btn_add.click()
    assert len(clip.plan.scenes) == 4 and clip.list.currentRow() == 3 and clip.ed_title.hasFocus()
    clip.ed_title.setText("Summary")
    assert clip.list.rows()[3].lbl_title.text() == "Summary"


def test_the_clip_can_be_looked_through(clip) -> None:
    clip.slider.setValue(5000)
    assert clip.list.currentRow() == 1 and clip.lbl_time.text() == "0:05 of 0:25"
    clip.list.setCurrentRow(2)
    assert clip.slider.value() == 13000
    clip.btn_play.click()
    assert clip.playing
    clip.btn_play.click()
    assert not clip.playing
