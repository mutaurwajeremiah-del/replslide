"""P1-1 Cue Engine UI: pill, applying without stealing focus, Auto-Sync undo, dialogs."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QDialog

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import WorkbenchMode
from domain.cues import Cue, CueKind
from ui.cue_ui import CueEditDialog, CueListDialog


@pytest.fixture(autouse=True)
def _no_blocking_boxes(monkeypatch: pytest.MonkeyPatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    def _fail(_parent, title: str, text: str, *_a, **_k):
        raise AssertionError(f"Unexpected QMessageBox [{title}]: {text}")

    for name in ("warning", "critical", "information", "question"):
        monkeypatch.setattr(QMessageBox, name, _fail)


@pytest.fixture()
def sample(tmp_path: Path):
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg", data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache", log_dir=tmp_path / "logs",
    )
    boot = create_application(["--safe"], paths=paths)
    win = boot.window
    win.show()
    win.home_view.btn_sample.click()
    QApplication.processEvents()
    try:
        yield boot, win
    finally:
        win.close()
        boot.uninstall_crash_hook()


def _settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def test_prompt_pill_applies_cue_without_stealing_focus(sample) -> None:
    boot, win = sample
    ctrl = boot.controller
    ctrl.cues.add(Cue(id="", slide=2, kind=CueKind.OPEN_FILE, file="src/main.c", line_start=3, line_end=5))
    win.workbench.set_mode(WorkbenchMode.NOTES)
    win.stage.canvas.setFocus()
    _settle()
    focus_before = QApplication.focusWidget()

    ctrl.presentation.goto_slide(2)
    _settle()
    pill = win.cue_ui.pill
    assert pill.isVisible()
    assert pill.lbl.text() == "Slide 2 cue: open main.c:3-5"
    assert QApplication.focusWidget() is focus_before  # showing the pill took no focus

    assert win.execute_command("cue.apply")
    _settle()
    assert not pill.isVisible()
    assert win.workbench.mode is WorkbenchMode.CODE
    assert ctrl.tabs.active == "src/main.c"
    cur = win.workbench.editor.textCursor()
    doc = win.workbench.editor.document()
    assert doc.findBlock(cur.selectionStart()).blockNumber() + 1 == 3
    assert doc.findBlock(cur.selectionEnd()).blockNumber() + 1 == 5
    assert QApplication.focusWidget() is focus_before  # applying kept focus on the Stage


def test_escape_routes_to_dismiss_while_pill_shows(sample) -> None:
    boot, win = sample
    ctrl = boot.controller
    ctrl.cues.add(Cue(id="", slide=2, kind=CueKind.BOTTOM_TAB, tab="problems"))
    ctrl.presentation.goto_slide(2)
    _settle()
    assert win.cue_ui.pending
    assert win.execute_command("cue.dismiss")
    _settle()
    assert not win.cue_ui.pending and not win.cue_ui.pill.isVisible()


def test_auto_sync_applies_and_undo_restores_mode(sample) -> None:
    boot, win = sample
    ctrl = boot.controller
    ctrl.settings.set("cues.mode", "auto")
    ctrl.cues.add(Cue(id="", slide=3, kind=CueKind.WORKBENCH_MODE, mode="board"))
    win.workbench.set_mode(WorkbenchMode.CODE)
    ctrl.presentation.goto_slide(3)
    _settle()
    assert win.workbench.mode is WorkbenchMode.BOARD
    assert not win.cue_ui.pill.isVisible()
    assert win.execute_command("cue.undo")
    assert win.workbench.mode is WorkbenchMode.CODE


def test_spotlight_cue_pins_at_saved_spot(sample) -> None:
    boot, win = sample
    ctrl = boot.controller
    ctrl.cues.add(Cue(id="", slide=2, kind=CueKind.SPOTLIGHT, pane="stage", x=0.25, y=0.75))
    ctrl.presentation.goto_slide(2)
    _settle()
    win.execute_command("cue.apply")
    _settle()
    ov = win.stage.stage_overlay
    st = ov.spotlight_view_state()
    assert st.active and st.pinned
    cx, cy = ov.spotlight_machine.centre
    assert abs(cx - 0.25 * ov.width()) < 1 and abs(cy - 0.75 * ov.height()) < 1


def test_add_cue_captures_editor_selection_and_list_dialog_edits(sample) -> None:
    boot, win = sample
    ctrl = boot.controller
    ed = win.workbench.editor
    cur = ed.textCursor()
    block = ed.document().findBlockByNumber(1)
    cur.setPosition(block.position())
    cur.setPosition(ed.document().findBlockByNumber(3).position() + 1, cur.MoveMode.KeepAnchor)
    ed.setTextCursor(cur)
    captured = win.cue_ui.capture()
    assert captured.kind is CueKind.OPEN_FILE
    assert (captured.file, captured.line_start, captured.line_end) == ("src/main.c", 2, 4)

    class _AutoAccept(CueEditDialog):
        def exec(self) -> int:  # noqa: D401 - test double
            self.edit_label.setText("Show the loop")
            return QDialog.DialogCode.Accepted

    win.cue_ui._dialog_factory = _AutoAccept
    assert win.execute_command("cue.add_for_slide")
    assert [c.label for c in ctrl.cues.cues] == ["Show the loop"]

    dlg = CueListDialog(win, win.cue_ui)
    assert dlg.list.count() == 1
    assert dlg.list.itemWidget(dlg.list.item(0)).chip.text() == "Ready"
    dlg.list.setCurrentRow(0)
    dlg._delete()
    assert dlg.list.count() == 0 and ctrl.cues.cues == ()
    dlg.combo_mode.setCurrentIndex(dlg.combo_mode.findData("off"))
    assert ctrl.settings.get("cues.mode") == "off"
    dlg.close()


def test_edit_dialog_round_trip(sample) -> None:
    _boot, win = sample
    cue = Cue(id="x1", slide=3, build_step=2, kind=CueKind.RUN_FILE, file="src/main.c", label="Run it")
    dlg = CueEditDialog(win, cue, slide_count=4, files=["src/main.c"], checkpoints=[])
    out = dlg.result_cue()
    assert (out.id, out.slide, out.build_step, out.kind, out.file, out.label) == (
        "x1", 3, 2, CueKind.RUN_FILE, "src/main.c", "Run it"
    )
    dlg.spin_step.setValue(0)
    assert dlg.result_cue().build_step is None
    dlg.close()
