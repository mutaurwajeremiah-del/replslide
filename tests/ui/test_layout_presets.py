"""P2-15: one-click workspace layout presets."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from domain.layout_presets import LAYOUT_PRESETS, matching_preset, preset, split_sizes


def test_preset_table_matches_the_spec() -> None:
    shares = {p.id: p.workbench_share for p in LAYOUT_PRESETS}
    assert shares == {
        "presentation_focus": 0.44, "balanced": 0.50, "slide_heavy": 0.36,
        "live_coding": 0.62, "chalk_talk": 0.54,
    }
    assert preset("nope") is None


def test_split_sizes_and_matching() -> None:
    assert split_sizes(1000, 0.62) == (620, 380)
    assert split_sizes(1000, 0.05) == (240, 760)  # both panes stay usable
    assert split_sizes(300, 0.62) == (150, 150)
    assert matching_preset(440, 560) == "presentation_focus"
    assert matching_preset(470, 530) is None


@pytest.fixture()
def win(tmp_path: Path):
    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    w.resize(1600, 900)
    w.show()
    w.home_view.btn_sample.click()
    QApplication.processEvents()
    try:
        yield boot, w
    finally:
        w.close()
        boot.uninstall_crash_hook()


def test_presets_set_split_in_one_click_and_are_remembered(win) -> None:
    boot, w = win
    for p in LAYOUT_PRESETS:
        assert w.execute_command(f"view.layout_{p.id}")
        QApplication.processEvents()
        left, right = w.h_splitter.sizes()
        assert abs(left / (left + right) - p.workbench_share) < 0.02, p.id
    assert boot.controller.settings.get("view.layout_preset") == "chalk_talk"
    # Works even from a maximised pane.
    w.execute_command("view.max_stage")
    w.execute_command("view.layout_live_coding")
    QApplication.processEvents()
    assert w.workbench.isVisible() and w.stage.isVisible()
    menu = w.btn_layout_presets.menu()
    assert [a.data() for a in menu.actions()] == [f"view.layout_{p.id}" for p in LAYOUT_PRESETS]
    menu.actions()[1].trigger()
    left, right = w.h_splitter.sizes()
    assert abs(left / (left + right) - 0.5) < 0.02
