"""The projector (ReplSlide Stage): slides, live mirrors of code / board, side by side, Follow me."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import FocusZone, WorkbenchMode


def _boot(tmp_path: Path):
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    w.show()
    w.home_view.btn_sample.click()
    QApplication.processEvents()
    return w


def test_projector_shows_slides_and_code_side_by_side(tmp_path: Path) -> None:
    w = _boot(tmp_path)
    pw = w.stage_mode_window
    try:
        w.execute_command("projector.show_slides_code")
        QApplication.processEvents()
        assert pw.isVisible()
        assert w.controller.settings.get("display.projector_source") == "slides_code"
        lay = pw.projector_layout
        assert lay.slides and lay.mirror == "code"
        assert pw.canvas.isVisible() and pw.mirror.isVisible()
        assert pw.canvas.width() > 0 and pw.mirror.width() > 0
        assert pw.canvas.geometry().right() < pw.mirror.geometry().left() + 1  # slides left, code right
        pw.mirror.refresh()
        assert pw.mirror._frames, "the code surface is copied onto the projector"
        assert "Slides + Code" in pw.btn_source.text()

        w.execute_command("projector.show_whiteboard")
        QApplication.processEvents()
        assert not pw.canvas.isVisible() and pw.mirror.surface == "whiteboard"
        assert not pw.overlay.isVisible(), "slide ink layer is hidden with the slides"
    finally:
        w.close()


def test_follow_me_tracks_the_working_surface_and_never_projects_notes(tmp_path: Path) -> None:
    w = _boot(tmp_path)
    pw = w.stage_mode_window
    try:
        w.execute_command("projector.show_follow")
        QApplication.processEvents()
        assert pw.isVisible()

        w._focus_zone = FocusZone.WORKBENCH
        w.workbench.set_mode(WorkbenchMode.BOARD)
        QApplication.processEvents()
        assert pw.projector_layout.mirror == "whiteboard"
        assert pw.btn_source.text() == "Students see: Whiteboard · following you"

        w.workbench.set_mode(WorkbenchMode.NOTES)
        QApplication.processEvents()
        assert pw.projector_layout.mirror is None and pw.projector_layout.slides

        w._focus_zone = FocusZone.BOTTOM_PANEL
        w._refresh_projector_layout()
        assert pw.projector_layout.mirror == "code_output"
        # 2.0.3: the code is copied; the output under it is drawn by the projector itself.
        assert len(w._projector_surfaces("code_output")) == 1
        assert pw.mirror.surface == "code" and pw.output_view.isVisible()
    finally:
        w.close()


def test_next_view_cycles_and_projector_opens_without_a_deck_choice(tmp_path: Path) -> None:
    w = _boot(tmp_path)
    pw = w.stage_mode_window
    try:
        w.controller.settings.set("display.projector_source", "image")
        w.execute_command("projector.next_source")
        QApplication.processEvents()
        assert w.controller.settings.get("display.projector_source") == "slides_code"
        assert pw.isVisible()
        w.execute_command("view.stage_mode")
        QApplication.processEvents()
        assert not pw.isVisible()
    finally:
        w.close()


def test_projector_output_only_draws_terminal_and_viz_full_size(tmp_path: Path) -> None:
    from contracts.enums import RunState, StreamTag
    from contracts.view_states import OutputLine, RunViewState

    w = _boot(tmp_path)
    pw = w.stage_mode_window
    try:
        w.execute_command("projector.show_output")
        QApplication.processEvents()
        assert pw.isVisible()
        assert w.controller.settings.get("display.projector_source") == "output"
        lay = pw.projector_layout
        assert not lay.slides and lay.mirror == "output"
        out = pw.output_view
        assert out.isVisible() and not pw.mirror.isVisible() and not pw.canvas.isVisible()
        assert out.width() > 0.9 * pw.width(), "the output fills the projector"
        assert pw.btn_source.text() == "Students see: Output"

        lines = ["sorting 4 values", "@viz array [4,3,2,1]", "@viz array swap=0,3", "done"]
        w.bottom_panel.apply_run_state(
            RunViewState(
                state=RunState.RUNNING,
                run_id="r1",
                output_stream=tuple(OutputLine(i + 1, StreamTag.STDOUT, t) for i, t in enumerate(lines)),
            )
        )
        w.bottom_panel.console._flush_output()
        out.refresh()
        shown = [t for t, _c in out.text.lines]
        assert shown[-2:] == ["sorting 4 values", "done"], shown  # @viz lines go to the animation
        assert out.showing_viz and out.viz.frame is not None
        assert list(out.viz.frame.array) == list(w.bottom_panel.visualizer.canvas.frame.array)
        assert out.viz.height() > out.text.height(), "the animation gets most of the screen"
        assert out.viz.scale >= 1.0
        assert not out.grab().isNull()

        # A run without @viz lines: the text fills the projector.
        w.bottom_panel.visualizer.reset()
        out.refresh()
        assert not out.showing_viz and out.text.height() == out.height()

        # Leaving Output hides the view and stops its refresh timer.
        w.execute_command("projector.show_code")
        QApplication.processEvents()
        assert not out.isVisible() and not out._timer.isActive()
        assert pw.mirror.isVisible() and pw.mirror.surface == "code"
    finally:
        w.close()


def test_projector_caption_names_the_code_file_and_studio_graph_goes_full_size(tmp_path: Path) -> None:
    from application.complexity_service import StudySpec, run_study
    from ui.dialogs.complexity_studio import ComplexityChart

    w = _boot(tmp_path)
    pw = w.stage_mode_window
    try:
        active = w.controller.tabs.active
        assert active, "the sample opens a code file"
        w.execute_command("projector.show_code")
        QApplication.processEvents()
        assert pw.caption.isVisible()
        name = Path(active).name
        assert name in pw.caption.text() and w.file_colors.hex(active).lower() in pw.caption.text().lower()

        w.execute_command("projector.show_slides")
        QApplication.processEvents()
        assert not pw.caption.isVisible(), "no caption over slides (it would move the live show)"

        res = run_study(
            StudySpec(("src/a.c", "src/b.py"), (100, 200, 400, 800)),
            lambda n, _d: {"src/a.c": (n * n, 1_000_000), "src/b.py": (n * 50, 2_000_000 + n * 100)},
        )
        chart = ComplexityChart()
        chart.color_for = w.file_colors.color
        chart.set_result(res)
        w._show_chart_on_projector(chart)
        QApplication.processEvents()
        out = pw.output_view
        assert pw.projector_layout.mirror == "output" and out.showing_chart
        assert out.chart.geometry() == out.rect() and out.chart.scale >= 1.0
        assert "a.c" in pw.caption.text() and "b.py" in pw.caption.text() and "runtime" in pw.caption.text()
        assert not out.grab().isNull()

        # The next program output takes the projector back.
        w.bottom_panel.console._append_line("hello", __import__("contracts.enums", fromlist=["StreamTag"]).StreamTag.STDOUT)
        w.bottom_panel.console._flush_output()
        out.refresh()
        assert not out.showing_chart
    finally:
        w.close()
