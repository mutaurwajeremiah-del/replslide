"""Lane B (B6) tests: accessibility target sizes, names, dark focus rings, and Tab cycle."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QAbstractButton, QApplication

from contracts.enums import FocusZone
from theme.qss import build_qss
from theme.tokens import ThemeTokens, contrast_ratio

REPO_ROOT = Path(__file__).resolve().parents[2]


def _all_buttons(root) -> list[QAbstractButton]:
    return [b for b in root.findChildren(QAbstractButton) if b.isVisibleTo(root)]


def test_target_sizes_and_icon_only_accessible_names(teacher_win) -> None:
    w = teacher_win
    w.resize(1366, 768)
    w.show()
    w.activateWindow()
    QApplication.processEvents()

    row = w.ribbon_chrome.command_row
    for b in (row.btn_file, row.btn_run, *row.tab_buttons.values(), row.btn_command_palette, row.btn_present, row.btn_help):
        assert b.height() >= 30, f"Frequent control {b.objectName()} too short: {b.height()}"
        assert b.width() >= 24, f"Control {b.objectName()} too narrow: {b.width()}"
    assert row.btn_run_menu.width() >= 24 and row.btn_run_menu.height() >= 30

    w.execute_command("bench.mode_board")
    QApplication.processEvents()
    for tab_id in ("home", "code", "insert", "slide_show", "classroom", "tools"):
        w.ribbon_chrome.select_tab(tab_id, reveal=False)
        QApplication.processEvents()
        for btn in _all_buttons(w.ribbon_chrome):
            if btn.objectName() in ("ribbonGroupCollapse", "ribbonMoreButton") and btn.isHidden():
                continue
            assert btn.width() >= 24, f"{tab_id} button {btn.objectName()}:{btn.text()} w={btn.width()}"
            assert btn.height() >= 24, f"{tab_id} button {btn.objectName()}:{btn.text()} h={btn.height()}"
            if not btn.text():
                assert btn.accessibleName().strip(), f"Icon-only button missing accessibleName: {btn.objectName()}"

    for sw, _ in w.workbench._wb_swatches:
        assert sw.width() >= 24 and sw.height() >= 24
        assert sw.accessibleName().strip()


def test_dark_focus_rings_and_non_color_status_chips(teacher_win) -> None:
    tokens = ThemeTokens.load(REPO_ROOT / "design" / "design_tokens.json")
    dark = tokens.colors("dark")
    ratio = contrast_ratio(dark["accent"], dark["surface-elevated"])
    assert ratio >= 3.0, f"Focus accent contrast too low on dark surface: {ratio}"

    sizes = {
        "control": 36,
        "radius": 8,
        "radius_sm": 6,
        "radius_md": 8,
        "radius_large": 12,
        "radius_xl": 16,
        "tab": 36,
    }
    qss = build_qss(dark, sizes, touch=False, icon_dir=None)
    assert ":focus:hover" in qss
    assert "QToolButton#outlineButton:focus" in qss
    assert "QToolButton#chipSuccess:focus" in qss

    assert teacher_win.btn_toolchain.text().strip()
    assert teacher_win.lbl_projector_status.text().strip()


def test_touch_friendly_sizing_makes_the_top_row_bigger(teacher_win) -> None:
    w = teacher_win
    w.resize(1366, 768)
    w.show()
    row, settings = w.ribbon_chrome.command_row, w.controller.settings
    buttons = (row.btn_files, row.btn_file, *row.tab_buttons.values(), row.btn_command_palette, row.btn_layout,
               row.btn_help, row.btn_run, row.btn_run_menu, row.btn_present)
    before = [b.height() for b in buttons]
    settings.set("appearance.touch_friendly", True)
    w._apply_all_settings_and_theme()
    QApplication.processEvents()
    for b in buttons:
        assert b.height() >= 40, f"{b.objectName()}: {b.height()}"
        assert b.geometry().bottom() < b.parentWidget().height()
    settings.set("appearance.touch_friendly", False)
    w._apply_all_settings_and_theme()
    QApplication.processEvents()
    assert [b.height() for b in buttons] == before


def test_focus_zone_cycle_lab_stage_bottom_and_skips_hidden(teacher_win) -> None:
    w = teacher_win
    w.show()
    w.activateWindow()
    QApplication.processEvents()

    w.execute_command("view.restore_split")
    QApplication.processEvents()
    w._focus_zone = FocusZone.WORKBENCH

    w.execute_command("focus.next_zone")
    assert w._focus_zone is FocusZone.STAGE
    w.execute_command("focus.next_zone")
    assert w._focus_zone is FocusZone.BOTTOM_PANEL
    w.execute_command("focus.next_zone")
    assert w._focus_zone is FocusZone.WORKBENCH

    w.execute_command("focus.prev_zone")
    assert w._focus_zone is FocusZone.BOTTOM_PANEL

    # Hide Stage ("Lab only"): Stage is skipped in focus cycle.
    w.execute_command("view.max_workbench")
    QApplication.processEvents()
    w._focus_zone = FocusZone.WORKBENCH
    w.execute_command("focus.next_zone")
    assert w._focus_zone is FocusZone.BOTTOM_PANEL
    w.execute_command("focus.prev_zone")
    assert w._focus_zone is FocusZone.WORKBENCH
