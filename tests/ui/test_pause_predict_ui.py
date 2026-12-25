"""A11 Pause & Predict on screen (Build File 3.1.13): Activities row, projector card, the
lecturer's private panel next to the notes, Fixed projector, show of hands, reveal, the
output match, and closing. Fake two-screen setup as in test_presenter_console_ui.py."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect, QSize
from PySide6.QtWidgets import QApplication

from application.presenter_view import ScreenInfo
from application.projector_layout import FOLLOW, normalize_source
from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.commands import COMMAND_BY_ID
from contracts.enums import RunState, StreamTag
from contracts.view_states import OutputLine, RunViewState
from ui.labels import presenter as L
from ui.presenter_preview import image_hash, render_widget_image
from ui.presenter_window import PresenterCoordinator

LAPTOP = ScreenInfo("laptop", True, (0, 0, 1366, 768))
PROJ = ScreenInfo("proj", False, (1366, 0, 1280, 720))
OPTIONS = ("[12, 8, 42]", "[8, 12, 42]", "It crashes")


def _pump(n: int = 3) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _fill(dlg, why: str = "The biggest value bubbles to the end first.") -> bool:
    dlg.question.setText("What does bubble pass 1 print?")
    dlg.options.setPlainText("\n".join(OPTIONS))
    dlg.explanation.setPlainText(why)
    dlg._accept()
    return dlg.result() == dlg.DialogCode.Accepted


@pytest.fixture()
def show(tmp_path: Path):
    paths = WorkspacePaths(config_dir=tmp_path / "cfg", data_dir=tmp_path / "data",
                           cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs")
    boot = create_application(["--safe"], paths=paths)
    win = boot.window
    win.show()
    win.home_view.btn_sample.click()
    _pump()
    boot.controller.settings.set("display.projector_source", FOLLOW)
    boot.controller.presentation.start_show(from_current=True)
    _pump()
    win.presenter.view.close()
    coord = PresenterCoordinator(win, screens=lambda: [LAPTOP, PROJ], stage_screen=lambda: "proj",
                                 output_names=lambda: {"proj": "HDMI-1"})
    coord.set_activity_source(win.predict_ui.current)
    win.presenter = coord
    win.stage_mode_window.enter_on_geometry(QRect(1366, 0, 1280, 720))
    win.predict_ui.choose = _fill
    _pump()
    try:
        yield boot, win, coord
    finally:
        win._confirm_unsaved_before_close = lambda: True
        win.predict_ui.card.close()
        coord.view.close()
        win.stage_mode_window.close()
        win.close()
        boot.uninstall_crash_hook()


def test_command_and_key() -> None:
    spec = COMMAND_BY_ID["share.predict"]
    assert spec.label == "Pause & Predict…" and spec.shortcut == "Ctrl+Shift+Q"


def test_activities_row_starts_a_round_beside_the_notes_with_the_projector_fixed(show) -> None:
    boot, win, coord = show
    view, ui = coord.view, win.predict_ui
    assert not ui.card.isVisible() and not view.predict_host.isVisible(), "no round, no card"
    view.btn_predict.click()
    _pump()
    assert ui.active
    # Fixed: the projector no longer follows the lecturer while students think
    assert normalize_source(boot.controller.settings.get("display.projector_source")) != FOLLOW
    assert view.show_bar.btn_more.text() != "Follow me"
    # the card covers the projector; the panel replaces Next up; the notes stay
    assert ui.card.isVisible() and ui.card.geometry() == win.stage_mode_window.geometry()
    assert view.predict_host.isVisible() and not view.next.isVisible() and view.notes.isVisible()
    assert ui.panel.isVisibleTo(view)
    assert view.btn_predict.isChecked() and not view.btn_poll.isChecked()
    # Students see now shows the card, not what is under it
    size = QSize(320, 180)
    img, note = view.preview.capture(size)
    assert note == "" and image_hash(img) == image_hash(render_widget_image(ui.card, size))
    # private: no share, so the panel says hands; no counts on the card before Reveal
    assert ui.panel.lbl_students.text() == L.PREDICT_PHONES_OFF
    assert ui.panel.lbl_private.isVisible() and not ui.card.bars.isVisible()
    assert "<b>A</b>" in ui.card.lbl_options.text() and "[12, 8, 42]" in ui.card.lbl_options.text()


def test_hands_reveal_vote_again_and_output_match(show) -> None:
    boot, win, coord = show
    ui, c = win.predict_ui, boot.controller
    assert ui.start()
    _pump()
    ui.panel.btn_hands.click()
    spins = [r[3] for r in ui.panel._rows[:3]]
    assert all(s.isVisible() for s in spins)
    for s, n in zip(spins, (5, 9, 2)):
        s.setValue(n)
    assert c.predict.view_state().counts == (5, 9, 2)
    assert ui.panel._rows[1][1].text() == "9"
    # vote again: vote 1 kept, a fresh count for vote 2
    ui.panel.btn_revote.click()
    _pump()
    st = c.predict.view_state()
    assert st.phase == "vote2" and st.vote1 == (5, 9, 2) and st.counts == (0, 0, 0)
    assert ui.panel._head[2].isVisible() and not ui.panel.btn_revote.isEnabled()
    for s, n in zip(spins, (12, 3, 1)):
        s.setValue(n)
    # reveal puts the distribution on the projector; the explanation stays for the lecturer
    ui.panel.btn_reveal.click()
    _pump()
    assert ui.card.bars.isVisible() and [n for _l, n in ui.card.bars.results.counts] == [12, 3, 1]
    assert ui.panel.btn_reveal.text() == L.PREDICT_HIDE
    assert ui.panel.lbl_why.isVisible() and "bubbles" in ui.panel.lbl_why.text()
    # run cue: the program output is compared with the options
    c.bus.publish(RunViewState(state=RunState.RUNNING, run_id="r1",
                               output_stream=(OutputLine(1, StreamTag.STDOUT, "pass 1"),)))
    c.bus.publish(RunViewState(state=RunState.FINISHED, run_id="r1",
                               output_stream=(OutputLine(2, StreamTag.STDOUT, "12 8 42"),)))
    _pump()
    assert ui.panel.lbl_match.text() == "Output matches A" and ui.panel.lbl_match.isVisible()
    assert ui.card.lbl_match.text() == "Output matches A"
    # no match is said plainly
    c.bus.publish(RunViewState(state=RunState.FINISHED, run_id="r2",
                               output_stream=(OutputLine(1, StreamTag.STDOUT, "Segmentation fault"),)))
    _pump()
    assert ui.card.lbl_match.text() == L.PREDICT_NO_MATCH


def test_close_restores_follow_next_up_and_saves_totals(show) -> None:
    boot, win, coord = show
    ui, view, c = win.predict_ui, coord.view, boot.controller
    assert ui.start()
    ui.panel.btn_hands.click()
    ui.panel._rows[0][3].setValue(4)
    toasts = []
    win.toast.show_toast = lambda msg, *a, **k: toasts.append(msg)
    ui.panel.btn_close.click()
    _pump()
    assert not ui.active and not ui.card.isVisible()
    assert normalize_source(c.settings.get("display.projector_source")) == FOLLOW
    assert view.next.isVisible() and not view.predict_host.isVisible()
    assert not view.btn_predict.isChecked()
    saved = Path(c.projects.root) / ".pw" / "predict_results.jsonl"
    assert saved.is_file() and '"vote1": [4, 0, 0]' in saved.read_text(encoding="utf-8")
    assert toasts == [L.PREDICT_SAVED]


def test_without_presenter_view_the_panel_floats_over_the_main_window(show) -> None:
    boot, win, coord = show
    coord.view.hide()
    _pump()
    win.execute_command("share.predict")
    _pump()
    ui = win.predict_ui
    assert ui.active and ui.float_host.isVisible() and ui.panel.isVisibleTo(ui.float_host)
    win.execute_command("share.predict")  # pressed again: ends the round
    _pump()
    assert not ui.active and not ui.float_host.isVisible()


def test_bad_question_is_refused_in_the_dialog() -> None:
    from ui.pause_predict import StartPredictDialog, find_questions

    QApplication.instance() or QApplication([])
    dlg = StartPredictDialog(None)
    dlg.question.setText("Q?")
    dlg.options.setPlainText("same\nSame")
    dlg._accept()
    assert dlg.result() != dlg.DialogCode.Accepted and "two different" in dlg.lbl_error.text()
    assert find_questions(None) == ()
    dlg.deleteLater()


def test_close_with_a_read_only_results_file_says_the_totals_were_not_saved(show) -> None:
    """HP2-002: OneDrive or an antivirus holding predict_results.jsonl raised out of the close
    button; now the round ends, the teacher is told, and the earlier rounds stay as they were."""
    import stat

    boot, win, coord = show
    ui, c = win.predict_ui, boot.controller
    saved = Path(c.projects.root) / ".pw" / "predict_results.jsonl"
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text('{"earlier": "round"}\n', encoding="utf-8")
    os.chmod(saved, stat.S_IREAD)
    try:
        assert ui.start()
        ui.panel.btn_hands.click()
        ui.panel._rows[0][3].setValue(4)
        toasts = []
        win.toast.show_toast = lambda msg, *a, **k: toasts.append(msg)
        ui.end()  # what the Close button calls
        _pump()
        assert not ui.active and not ui.card.isVisible()
        assert toasts == [L.PREDICT_NOT_SAVED]
        assert saved.read_text(encoding="utf-8") == '{"earlier": "round"}\n'
    finally:
        os.chmod(saved, stat.S_IWRITE | stat.S_IREAD)
