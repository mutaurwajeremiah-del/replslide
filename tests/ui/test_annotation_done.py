"""Done ends the whole annotate + Spotlight session; the ribbon groups come back on the next toggle.
v2.0: the controls are the Home ribbon's contextual Annotation and Spotlight groups, not a
floating bar. Also: the whiteboard stamp picker is a plain button plus a symbol grid."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from ui.widgets.whiteboard_view import MATH_STAMPS


def _boot(tmp_path: Path):
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    w.resize(1600, 900)
    w.show()
    w.home_view.btn_sample.click()
    QApplication.processEvents()
    return boot, w


def _close(boot, w) -> None:
    w._confirm_unsaved_before_close = lambda *_a, **_k: True
    w.close()
    boot.uninstall_crash_hook()


def test_done_hides_toolbar_and_settings_in_spotlight(tmp_path: Path) -> None:
    boot, w = _boot(tmp_path)
    try:
        # Wide enough that Annotation and Spotlight both fit with the real theme font. At 1600
        # this passed only when it ran first, before any window had applied that font; the
        # tight case is test_spotlight_settings_stay_open_when_the_ribbon_is_tight.
        w.resize(1920, 1000)
        QApplication.processEvents()
        for pane in (w.workbench, w.stage):
            pal = pane.palette_overlay
            pane.btn_annot.setChecked(True)
            pane.btn_spot.setChecked(True)
            pal.btn_spot_opts.setChecked(True)  # the settings row (gear) open
            QApplication.processEvents()
            assert pal.isVisible() and pal.spot_frame.isVisible()

            pal.btn_exit.click()  # Done
            QApplication.processEvents()
            assert not pal.isVisible() and not pal.session_active
            assert not pal.btn_spot_opts.isChecked() and not pal.spot_frame.isVisible()
            assert not pane.btn_annot.isChecked() and not pane.btn_spot.isChecked()

            # It comes back when annotate is switched on again, compact.
            pane.btn_annot.setChecked(True)
            QApplication.processEvents()
            assert pal.isVisible() and not pal.spot_frame.isVisible()

            # Turning annotate off from its button also ends Spotlight and hides the bar.
            pane.btn_spot.setChecked(True)
            pane.btn_annot.setChecked(False)
            QApplication.processEvents()
            assert not pane.btn_spot.isChecked() and not pal.isVisible()

            # Spotlight on its own shows only the Spotlight group; its Done ends it too.
            pane.btn_spot.setChecked(True)
            QApplication.processEvents()
            assert pal.spot_frame.isVisible() and not pal.isVisible()
            pal.btn_spot_done.click()
            QApplication.processEvents()
            assert not pane.btn_spot.isChecked() and not pal.spot_frame.isVisible()
    finally:
        _close(boot, w)


def test_stamp_picker_is_a_symbol_grid(tmp_path: Path) -> None:
    boot, w = _boot(tmp_path)
    try:
        wb = w.workbench
        assert wb.btn_wb_stamp.menu() is None  # no split button
        assert wb.btn_wb_stamp_pick.menu() is wb.stamp_menu
        cells = wb._stamp_cells
        assert [c.text() for c in cells] == list(MATH_STAMPS)
        cells[3].click()  # "π"
        assert wb.whiteboard.stamp == MATH_STAMPS[3]
        assert wb.btn_wb_stamp.text() == MATH_STAMPS[3] and wb.btn_wb_stamp.isChecked()
    finally:
        _close(boot, w)


def test_spotlight_settings_stay_open_when_the_ribbon_is_tight(tmp_path: Path) -> None:
    """v2.4 merge: with Annotate and Spotlight both on, a tight ribbon folded the Spotlight group
    (the one the lecturer just opened) and kept Annotation open. Spotlight now outranks it."""
    boot, w = _boot(tmp_path)
    try:
        w.resize(1366, 900)  # laptop width; tall enough that the ribbon is shown (auto mode)
        QApplication.processEvents()
        pane = w.stage
        pal = pane.palette_overlay
        pane.btn_annot.setChecked(True)
        pane.btn_spot.setChecked(True)
        pal.btn_spot_opts.setChecked(True)
        QApplication.processEvents()
        assert pal.spot_frame.isVisible(), "the Spotlight settings the lecturer opened stay visible"
    finally:
        _close(boot, w)
