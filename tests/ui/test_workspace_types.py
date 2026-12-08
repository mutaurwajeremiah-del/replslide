"""P2-19: New Project wizard creates Code + Presentation, Notes only, or Presentation only."""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from application.workspace_controller import WorkspacePaths
from bootstrap import create_application
from contracts.enums import WorkbenchMode
from domain.workspace_types import (
    CODE_AND_PRESENTATION,
    NOTES_ONLY,
    PRESENTATION_ONLY,
    effective_deck,
    effective_language,
    workspace_type,
)
from ui.dialogs.new_project_wizard import NewProjectDialog


def test_type_rules() -> None:
    assert workspace_type("").id == CODE_AND_PRESENTATION  # older projects
    assert workspace_type("bogus").id == CODE_AND_PRESENTATION
    assert effective_language(NOTES_ONLY, "c") == "" and effective_language(CODE_AND_PRESENTATION, "c") == "c"
    assert effective_deck(NOTES_ONLY, "d.pptx") is None and effective_deck(PRESENTATION_ONLY, "d.pptx") == "d.pptx"


def test_wizard_hides_fields_and_builds_spec(app, tmp_path: Path) -> None:
    dlg = NewProjectDialog(default_parent_dir=tmp_path)
    dlg.show()
    dlg.name_edit.setText("Week1")
    dlg.select_workspace_type(NOTES_ONLY)
    assert not dlg.deck_edit.isVisible() and not dlg.ref_edit.isVisible()
    assert all(not c.isVisible() for c in dlg._lang_cards)
    dlg._on_accept()
    spec = dlg.project_spec
    assert spec.workspace_type == NOTES_ONLY and spec.language == "" and spec.presentation_path is None

    dlg2 = NewProjectDialog(default_parent_dir=tmp_path)
    dlg2.show()
    dlg2.name_edit.setText("Week2")
    dlg2.select_workspace_type(PRESENTATION_ONLY)
    assert dlg2.deck_edit.isVisible() and not dlg2.ref_edit.isVisible()
    dlg2._on_accept()
    assert dlg2.project_spec.workspace_type == PRESENTATION_ONLY and dlg2.project_spec.language == ""

    dlg3 = NewProjectDialog(default_parent_dir=tmp_path)
    dlg3.show()
    dlg3.name_edit.setText("Week3")
    assert dlg3.workspace_type_id == CODE_AND_PRESENTATION and dlg3.deck_edit.isVisible()
    dlg3._on_accept()
    assert dlg3.project_spec.workspace_type == CODE_AND_PRESENTATION and dlg3.project_spec.language == "c"


@pytest.mark.parametrize(
    "type_id, mode, stage_visible, workbench_visible, has_src",
    [
        (NOTES_ONLY, WorkbenchMode.NOTES, False, True, False),
        (PRESENTATION_ONLY, WorkbenchMode.NOTES, True, False, False),
        (CODE_AND_PRESENTATION, WorkbenchMode.CODE, True, True, True),
    ],
)
def test_created_project_opens_in_its_layout(tmp_path: Path, type_id, mode, stage_visible, workbench_visible, has_src) -> None:
    from contracts.commands import ProjectSpec

    paths = WorkspacePaths(config_dir=tmp_path / "c", data_dir=tmp_path / "d", cache_dir=tmp_path / "k", log_dir=tmp_path / "l")
    boot = create_application(["--safe"], paths=paths)
    w = boot.window
    try:
        w.show()
        lang = effective_language(type_id, "c")
        boot.controller.create_project(ProjectSpec(name="L1", location=str(tmp_path / "p"), workspace_type=type_id, language=lang))
        for _ in range(5):
            QApplication.processEvents()
        root = tmp_path / "p" / "L1"
        data = json.loads((root / "project.pw.json").read_text(encoding="utf-8"))
        assert data["workspace_type"] == type_id
        assert bool(list((root / "src").glob("*"))) is has_src
        assert w.workbench.mode is mode
        assert w.stage.isVisible() is stage_visible
        assert w.workbench.isVisible() is workbench_visible
    finally:
        w.close()
        boot.uninstall_crash_hook()
