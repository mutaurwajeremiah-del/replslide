"""P2-11: Visualizer — stdout @viz lines animate and are stripped from the Terminal.
v2.0: the Visualizer is a Lab tool tab (spec 2.7)."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import RunState, StreamTag
from contracts.view_states import OutputLine, RunViewState
from ui.widgets.viz_view import VisualizerView


def _state(lines, run_id="r1") -> RunViewState:
    return RunViewState(
        state=RunState.RUNNING, run_id=run_id,
        output_stream=tuple(OutputLine(i + 1, StreamTag.STDOUT, t) for i, t in enumerate(lines)),
    )


def test_bottom_panel_routes_viz_lines(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        w.show()
        bp = w.bottom_panel
        bp.apply_run_state(_state(["start", "@viz array [4,3,2,1]", "@viz array swap=0,3", "done"]))
        QApplication.processEvents()
        assert bp.tabs.indexOf(bp.visualizer) < 0
        assert w.workbench.active_tool == "visualizer" and w.workbench.tool_stack.currentWidget() is bp.visualizer
        assert len(bp.visualizer.timeline.frames) == 2
        bp.console._flush_output()
        text = bp.console.output.toPlainText()
        assert "@viz" not in text and "start" in text and "done" in text
        # Turned off: lines stay in the Terminal and nothing animates.
        boot.controller.settings.set("run.visualizer", False)
        w._apply_all_settings_and_theme()
        bp.apply_run_state(_state(["@viz array [1]"], run_id="r2"))
        assert bp.visualizer.timeline.frames == []
        bp.console._flush_output()
        assert "@viz array [1]" in bp.console.output.toPlainText()
        w.workbench.close_tool_tab("visualizer")
        assert not w.workbench.has_tool_tab("visualizer")
        bp.select_tab("visualizer")
        assert w.workbench.active_tool == "visualizer"
    finally:
        w.close()
        boot.uninstall_crash_hook()


def test_play_step_back_forward(app) -> None:
    v = VisualizerView()
    v.resize(500, 200)
    v.show()
    for line in ("@viz array [3,1,2]", "@viz array cmp=0,1", "@viz array swap=0,1", "@viz stack push 9"):
        v.feed(line)
    assert v.index == 3 and v.lbl_pos.text() == "Frame 4 of 4"
    v.step(-1)
    v.step(-1)
    assert v.index == 1 and v.canvas.frame.cmp == (0, 1)
    v.step(1)
    assert v.canvas.frame.array == (1, 3, 2)
    v.set_playing(True)
    assert v.btn_play.isChecked()
    for _ in range(3):
        v._tick()
    assert v.index == 3 and not v.btn_play.isChecked()
    img = QImage(v.canvas.size(), QImage.Format.Format_ARGB32)
    v.canvas.render(img)
    v.feed("@viz array swap=0,99")
    assert "1 @viz line(s) ignored" in v.lbl_err.text()
    v.close()
