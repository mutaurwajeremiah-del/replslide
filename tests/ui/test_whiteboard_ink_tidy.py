"""Whiteboard handwriting cleaner: auto-tidy, preview/accept/cancel, restore, menu and saved settings."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import WorkbenchMode
from domain.ink_refinement import RefineSettings
from domain.whiteboard import Stroke, WhiteboardDoc
from ui.widgets.whiteboard_view import WhiteboardView

COLORS = {"text": "black", "surface": "white", "ed-bg": "white", "border": "gray", "accent": "blue"}


def _write_word(v: WhiteboardView, x0: int = 30, y: int = 120, letters: int = 3, h: int = 50) -> None:
    """Draw arch-shaped 'letters' with real mouse events."""
    vp = v.viewport()
    for k in range(letters):
        x = x0 + k * (h + 6)
        QTest.mousePress(vp, Qt.MouseButton.LeftButton, pos=QPoint(x, y))
        for i in range(1, 13):
            t = i / 12
            QTest.mouseMove(vp, QPoint(int(x + t * h * 0.8), int(y - h * (1 - (2 * t - 1) ** 2) + (i % 2) * 2)))
        QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=QPoint(int(x + h * 0.8), y))


@pytest.fixture()
def view(app):
    v = WhiteboardView(WhiteboardDoc(), COLORS)
    v.resize(600, 400)
    v.show()
    QApplication.processEvents()
    yield v
    v.close()


def test_auto_tidy_runs_after_the_pause_and_undo_reverts_it(view) -> None:
    view.set_refine(True, RefineSettings(24, "balanced"))
    _write_word(view)
    strokes = [i for i in view._doc.items if isinstance(i, Stroke)]
    assert len(strokes) == 3 and all(s.original is None for s in strokes)  # not yet: still writing
    assert view._refine_timer.isActive()
    seen = []
    view.ink_tidied.connect(lambda n, how: seen.append((n, how)))
    view._refine_timer.timeout.emit()  # the pause elapsed
    tidied = [i for i in view._doc.items if isinstance(i, Stroke)]
    assert seen == [(3, "auto")] and all(s.original is not None for s in tidied)
    # the scene shows the tidied geometry (graphic rebuilt for the swapped item)
    g = view._graphics[tidied[0].id]
    assert view._graphic_src[tidied[0].id] is tidied[0]
    assert g.path().boundingRect().height() < 40
    assert view.undo()
    assert all(i.original is None for i in view._doc.items)
    assert not view._refine_timer.isActive()


def test_auto_tidy_off_leaves_writing_alone(view) -> None:
    _write_word(view)
    assert not view._refine_timer.isActive()
    assert all(i.original is None for i in view._doc.items)


def test_highlighter_is_never_queued(view) -> None:
    view.set_refine(True)
    view.set_tool("highlighter")
    _write_word(view, letters=1)
    assert view._refine_pending == set()


def test_preview_accept_cancel_and_restore(view) -> None:
    _write_word(view)
    before = [i.points for i in view._doc.items]
    states = []
    view.preview_changed.connect(states.append)
    assert view.preview_tidy() == 3
    assert view.preview_active and states == [True]
    assert [i.points for i in view._doc.items] == before  # nothing committed yet
    assert view._graphics[view._doc.items[0].id].opacity() < 0.5  # raw ink dimmed
    view.cancel_preview()
    assert not view.preview_active and states == [True, False]
    assert [i.points for i in view._doc.items] == before
    assert view._graphics[view._doc.items[0].id].opacity() == 1.0
    view.preview_tidy()
    assert view.accept_preview() == 3
    assert view.tidied_count() == 3
    assert view.restore_original_writing() == 3
    assert [i.points for i in view._doc.items] == before and view.tidied_count() == 0


def test_drawing_cancels_a_preview(view) -> None:
    _write_word(view, letters=2)
    view.preview_tidy()
    _write_word(view, x0=300, letters=1)
    assert not view.preview_active and view.tidied_count() == 0


def test_tidy_now_is_one_undo_step(view) -> None:
    _write_word(view)
    assert view.tidy_now() == 3 and view.tidied_count() == 3
    assert view.tidy_now() == 0  # already tidy
    view.undo()
    assert view.tidied_count() == 0


@pytest.fixture()
def win(tmp_path: Path):
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    w.show()
    w.home_view.btn_sample.click()
    w.workbench.set_mode(WorkbenchMode.BOARD)
    QApplication.processEvents()
    try:
        yield boot, w
    finally:
        w.close()
        boot.uninstall_crash_hook()


def test_toolbar_menu_sets_and_saves_choices(win) -> None:
    boot, w = win
    wb = w.workbench
    assert not wb.whiteboard.refine_enabled
    wb._sync_tidy_menu()
    wb.act_tidy_sizes[32].setChecked(True)
    wb.act_tidy_strengths["enhanced"].setChecked(True)
    wb.act_tidy_auto.setChecked(True)  # toggled -> applied and saved
    assert wb.whiteboard.refine_enabled
    assert wb.whiteboard.refine_settings == RefineSettings(32, "enhanced")
    s = boot.controller.settings
    assert s.get("whiteboard.ink_refine") is True
    assert s.get("whiteboard.ink_refine_size") == 32
    assert s.get("whiteboard.ink_refine_strength") == "enhanced"
    assert wb.btn_wb_tidy.isChecked()
    # menu items are enabled only when they make sense
    wb._sync_tidy_menu()
    assert not wb.act_tidy_restore.isEnabled()
    assert not wb.act_tidy_preview.isEnabled()  # auto-tidy on: preview is pointless


def test_preview_buttons_show_only_during_preview(win) -> None:
    _boot, w = win
    wb = w.workbench
    _write_word(wb.whiteboard)
    assert wb.btn_tidy_accept.isHidden()
    wb.whiteboard.preview_tidy()
    assert not wb.btn_tidy_accept.isHidden() and not wb.btn_tidy_cancel.isHidden()
    wb.btn_tidy_accept.click()
    assert wb.btn_tidy_accept.isHidden() and wb.whiteboard.tidied_count() == 3


def test_saved_choices_are_applied_on_start(tmp_path: Path) -> None:
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    s = boot.controller.settings
    s.set("whiteboard.ink_refine", True)
    s.set("whiteboard.ink_refine_size", 40)
    s.set("whiteboard.ink_refine_strength", "conservative")
    boot.window.close()
    boot.uninstall_crash_hook()
    boot2 = create_application(["--safe"], paths=paths)
    try:
        wbv = boot2.window.workbench.whiteboard
        assert wbv.refine_enabled and wbv.refine_settings == RefineSettings(40, "conservative")
    finally:
        boot2.window.close()
        boot2.uninstall_crash_hook()


def test_tidy_button_is_an_icon_like_its_neighbours(win) -> None:
    """Live run C1: an "Aa" text button squeezed in the Split layout showed nothing."""
    _boot, w = win
    b = w.workbench.btn_wb_tidy
    assert b.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert not b.icon().isNull()
    assert b.accessibleName() == "Tidy handwriting"


def test_accept_and_cancel_are_on_screen_at_a_normal_window_size(win) -> None:
    """Live run C4: at 1712 px wide the toolbar was full and the two buttons were squeezed out of sight."""
    _boot, w = win
    w.resize(1712, 1007)
    wb = w.workbench
    QApplication.processEvents()  # let the sample project finish loading, then show the board
    wb.set_mode(WorkbenchMode.BOARD)
    QApplication.processEvents()
    assert wb.btn_wb_tidy.isVisible()
    _write_word(wb.whiteboard)
    wb.whiteboard.preview_tidy()
    QApplication.processEvents()
    assert wb.wb_tidy_bar.isVisible()
    rects = []
    for b in (wb.btn_tidy_accept, wb.btn_tidy_cancel):
        assert b.isVisible() and b.width() >= b.minimumSizeHint().width()
        r = b.rect().translated(b.mapTo(w, b.rect().topLeft()))
        assert w.rect().contains(r)
        rects.append(r)
    assert not rects[0].intersects(rects[1])
    wb.btn_tidy_cancel.click()
    QApplication.processEvents()
    assert not wb.wb_tidy_bar.isVisible()
