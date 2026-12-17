"""Lane B (B3) regression tests: Run program / Present lesson buttons, live chips, Run menu descriptions."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from ui.labels import shell as shell_labels
from ui.widgets.ribbon import format_projector_chip, format_toolchain_chip


@dataclass
class _FakeTool:
    found: bool
    name: str = ""
    version: str = ""


@dataclass
class _FakeEnv:
    c_compiler: _FakeTool
    python: _FakeTool


@dataclass
class _FakeScreen:
    name: str
    is_primary: bool
    logical_geometry: QRect = QRect(0, 0, 1920, 1080)
    available_geometry: QRect = QRect(0, 0, 1920, 1040)
    dpr: float = 1.0


def test_format_toolchain_chip_variants() -> None:
    env_both = _FakeEnv(
        c_compiler=_FakeTool(found=True, name="gcc", version="gcc (Rev3) 14.2.0"),
        python=_FakeTool(found=True, name="python", version="3.13.1"),
    )
    assert format_toolchain_chip(env_both, "main.c") == ("GCC 14.2 · C", True)
    assert format_toolchain_chip(env_both, "lab.cpp") == ("GCC 14.2 · C++", True)
    assert format_toolchain_chip(env_both, "demo.py") == ("Python 3.13", True)

    env_py_only = _FakeEnv(
        c_compiler=_FakeTool(found=False),
        python=_FakeTool(found=True, name="python", version="3.12.4"),
    )
    assert format_toolchain_chip(env_py_only, "main.c") == (shell_labels.NO_COMPILER_LABEL, False)
    assert format_toolchain_chip(env_py_only, "main.py") == ("Python 3.12", True)

    env_none = _FakeEnv(c_compiler=_FakeTool(found=False), python=_FakeTool(found=False))
    assert format_toolchain_chip(env_none, "") == (shell_labels.NO_COMPILER_LABEL, False)


def test_format_projector_chip_and_live_screen_change(teacher_win, monkeypatch) -> None:
    w = teacher_win
    rc = w.ribbon_chrome

    assert format_projector_chip([_FakeScreen("eDP-1", True)]) == (shell_labels.NO_PROJECTOR_LABEL, False)
    assert format_projector_chip([
        _FakeScreen("eDP-1", True),
        _FakeScreen("HDMI-1", False),
    ]) == ("Projector: HDMI-1, connected", True)

    screens = [_FakeScreen("eDP-1", True), _FakeScreen("HDMI-1", False)]
    monkeypatch.setattr(w.display_manager, "descriptors", lambda: list(screens))
    w.display_manager.screens_changed.emit()
    QApplication.processEvents()
    assert rc.lbl_projector_chip.text() == "Projector: HDMI-1, connected"
    assert rc.lbl_projector_chip.objectName() == "chipLive"

    screens[:] = [_FakeScreen("eDP-1", True)]
    w.display_manager.screens_changed.emit()
    QApplication.processEvents()
    assert rc.lbl_projector_chip.text() == shell_labels.NO_PROJECTOR_LABEL
    assert rc.lbl_projector_chip.objectName() == "chip"


def test_separate_run_and_present_controls_and_run_menu(teacher_win) -> None:
    w = teacher_win
    rc = w.ribbon_chrome
    row = rc.command_row

    assert row.btn_run is not row.btn_present
    assert "Run program" in row.btn_run.text()
    assert "Ctrl+F5" in row.btn_run.text()
    assert "Present lesson" in row.btn_present.text()
    assert "F5" in row.btn_present.text()

    pop = rc.show_run_menu()
    QApplication.processEvents()
    by_cid = {r.item.command_id: r for r in pop.row_widgets if r.item.command_id}
    assert "Build" in by_cid["run.build"].item.title
    assert by_cid["run.build"].item.description
    assert "Trace" in by_cid["run.trace"].item.title
    assert by_cid["run.trace"].item.description
    assert by_cid["run.run"].item.shortcut == "Ctrl+F5"
    pop.close_popover()


def test_command_row_and_utility_chips_no_overlap_at_1024(teacher_win) -> None:
    w = teacher_win
    w.resize(1024, 720)
    QApplication.processEvents()

    row = w.ribbon_chrome.command_row
    controls = [
        row.btn_file,
        row.btn_run.parentWidget(),
        *row.tab_buttons.values(),
        row.btn_command_palette,
        row.btn_present,
        row.btn_help,
    ]
    for prev_w, next_w in zip(controls, controls[1:]):
        assert prev_w.geometry().right() <= next_w.geometry().left() + 1

    picker = w.workspace_picker
    tc_chip = w.ribbon_chrome.btn_toolchain_chip
    proj_chip = w.ribbon_chrome.lbl_projector_chip
    assert picker.geometry().right() <= tc_chip.geometry().left()
    assert tc_chip.geometry().right() <= proj_chip.geometry().left()
