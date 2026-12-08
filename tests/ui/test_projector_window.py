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
        assert pw.btn_source.text().startswith("Follow:")

        w.workbench.set_mode(WorkbenchMode.NOTES)
        QApplication.processEvents()
        assert pw.projector_layout.mirror is None and pw.projector_layout.slides

        w._focus_zone = FocusZone.BOTTOM_PANEL
        w._refresh_projector_layout()
        assert pw.projector_layout.mirror == "code_output"
        assert len(w._projector_surfaces("code_output")) == 2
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
