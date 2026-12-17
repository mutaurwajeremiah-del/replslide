"""B2 regression tests: 'Set up for:' workspace picker, persistence, independence, and <=150ms switch."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import WorkbenchMode
from domain.workspace_profiles import BUILTIN_PROFILES


def _flush() -> None:
    for _ in range(5):
        QApplication.processEvents()


def test_picker_lists_all_profiles_applies_them_quickly_and_never_changes_students_see(teacher_win) -> None:
    w = teacher_win
    w.resize(1366, 900)
    _flush()

    picker = w.workspace_picker
    assert picker.lbl_title.text() == "Set up for:"
    menu_labels = [a.text() for a in picker.menu.actions() if a.data() and not str(a.data()).startswith("__")]
    assert menu_labels == [
        "Writing code",
        "Preparing a lesson",
        "Board work",
        "Rehearsing",
        "Debugging",
    ]

    w.controller.settings.set("display.projector_source", "slides_code")
    coord = w.workspace_profile_coordinator

    for prof in BUILTIN_PROFILES:
        elapsed_ms = coord.apply_by_id(prof.id)
        _flush()
        assert elapsed_ms <= 150.0, f"{prof.label} switch took {elapsed_ms:.1f} ms (> 150 ms)"
        assert w.workbench.mode.value == prof.workbench
        assert not w.workbench.explorer_sidebar.isHidden() == prof.explorer_visible
        assert bool(w.bottom_panel.is_collapsed) == prof.bottom_panel_collapsed
        assert bool(w.stage.btn_notes.isChecked()) == prof.speaker_notes
        if prof.layout == "lab_only":
            assert not w.workbench.isHidden() and w.stage.isHidden()
        elif prof.layout == "stage_only":
            assert w.workbench.isHidden() and not w.stage.isHidden()
        else:
            assert not w.workbench.isHidden() and not w.stage.isHidden()
        assert w.controller.settings.get("display.projector_source") == "slides_code"
        assert picker.btn_picker.text() == prof.label


def test_custom_workspace_profile_survives_restart(tmp_path: Path) -> None:
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg",
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        log_dir=tmp_path / "logs",
    )
    boot1 = create_application(["--safe"], paths=paths, run_com_probe=False)
    w1 = boot1.window
    try:
        w1.resize(1366, 900)
        w1.show()
        w1.home_view.btn_sample.click()
        _flush()

        w1.workbench.set_mode(WorkbenchMode.IMAGE)
        w1.workbench.explorer_sidebar.show()
        w1.bottom_panel.set_collapsed(True)
        _flush()

        saved = w1.workspace_profile_coordinator.save_current("Diagram Review")
        assert saved is not None
        assert saved.workbench == "image"
        assert saved.explorer_visible is True
        assert saved.bottom_panel_collapsed is True
    finally:
        w1._confirm_unsaved_before_close = lambda *a, **k: True
        w1.close()
        boot1.uninstall_crash_hook()

    boot2 = create_application(["--safe"], paths=paths, run_com_probe=False)
    w2 = boot2.window
    try:
        w2.resize(1366, 900)
        w2.show()
        w2.home_view.btn_sample.click()
        _flush()

        labels = [a.text() for a in w2.workspace_picker.menu.actions() if not a.isSeparator()]
        assert "Diagram Review" in labels
        w2.workbench.set_mode(WorkbenchMode.CODE)
        w2.workbench.explorer_sidebar.hide()
        ms = w2.workspace_profile_coordinator.apply_by_id(saved.id)
        _flush()
        assert ms <= 150.0
        assert w2.workbench.mode is WorkbenchMode.IMAGE
        assert not w2.workbench.explorer_sidebar.isHidden()
        assert w2.bottom_panel.is_collapsed
    finally:
        w2._confirm_unsaved_before_close = lambda *a, **k: True
        w2.close()
        boot2.uninstall_crash_hook()
