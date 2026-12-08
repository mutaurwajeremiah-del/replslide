"""Controller-level regression tests for audit defects (CRIT-01/03/06, B-01, B-02)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from application.workspace_controller import WorkspaceController, WorkspacePaths
from contracts.testing import FakeClock, FakeScheduler
from infrastructure.powerpoint.fake_backend import FakeDeck, FakePresentationBackend, FakeSlide


def _controller(tmp_path: Path, backend=None) -> WorkspaceController:
    clock = FakeClock()
    paths = WorkspacePaths(
        config_dir=tmp_path / "cfg",
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        log_dir=tmp_path / "logs",
    )
    ctrl = WorkspaceController(
        clock=clock,
        scheduler=FakeScheduler(clock),
        paths=paths,
        backend_override=backend,
        safe_mode=backend is None,
    )
    ctrl.probe_environment(run_com_probe=False)
    return ctrl


def test_runnable_files_with_same_basename_get_distinct_ids(tmp_path: Path) -> None:
    ctrl = _controller(tmp_path)
    try:
        ctrl.create_or_open_sample_project(tmp_path / "samples")
        root = ctrl.projects.root
        assert root is not None
        (root / "src" / "alt").mkdir()
        (root / "src" / "alt" / "main.c").write_text("int main(void){return 0;}\n", encoding="utf-8")
        ctrl.invalidate_runnable_files()
        impls = ctrl.runnable_project_files()
        ids = [i.id for i in impls]
        assert len(ids) == len(set(ids)), ids
        assert "main.c" in ids and "alt/main.c" in ids
    finally:
        ctrl.shutdown()


def test_dismissed_problem_marks_survive_reopen(tmp_path: Path) -> None:
    ctrl = _controller(tmp_path)
    try:
        ctrl.create_or_open_sample_project(tmp_path / "samples")
        root = ctrl.projects.root
        assert root is not None
        items = ctrl.diagnostics.view_state().items
        assert items, "sample project should report at least one reference difference"
        target = items[0]
        ctrl.dismiss_problem(target.id)
        marks_file = root / ".pw" / "diagnostic_marks.json"
        assert marks_file.is_file()
        assert json.loads(marks_file.read_text(encoding="utf-8"))["marks"]

        ctrl.close_project()
        ctrl.open_project(root)
        reopened = [i for i in ctrl.diagnostics.view_state().items if i.file == target.file and i.message == target.message]
        assert reopened and all(i.dismissed for i in reopened)
    finally:
        ctrl.shutdown()


def test_last_slide_is_remembered_and_resumed(tmp_path: Path) -> None:
    backend = FakePresentationBackend(
        deck=FakeDeck(slides=tuple(FakeSlide(clicks=0, notes=f"N{i}") for i in range(1, 6)))
    )
    ctrl = _controller(tmp_path, backend)
    try:
        ctrl.create_or_open_sample_project(tmp_path / "samples")
        root = ctrl.projects.root
        assert root is not None
        if ctrl.presentation.view_state().slide_count < 4:
            pytest.skip("sample project has no attached deck in this configuration")
        ctrl.presentation.goto_slide(4)
        assert ctrl.presentation.view_state().slide_index == 4
        ctrl.close_project()
        ctrl.open_project(root)
        assert ctrl.presentation.view_state().slide_index == 4
    finally:
        ctrl.shutdown()


def test_project_switch_bumps_buffer_epoch_and_clears_buffers(tmp_path: Path) -> None:
    ctrl = _controller(tmp_path)
    try:
        ctrl.create_or_open_sample_project(tmp_path / "samples")
        before = ctrl.editor_view_state().buffer_epoch
        ctrl.close_project()
        assert ctrl._buffers == {}
        assert ctrl.editor_view_state().buffer_epoch > before
    finally:
        ctrl.shutdown()


def test_checkpoint_restore_does_not_leave_a_recovery_prompt(tmp_path: Path) -> None:
    ctrl = _controller(tmp_path)
    try:
        ctrl.create_or_open_sample_project(tmp_path / "samples")
        key = ctrl.tabs.active
        assert key is not None
        original = ctrl.buffer_text(key)
        entry = ctrl.checkpoints.create(ctrl.projects.root, rel_path=key, label="v1", content=original)
        ctrl.update_buffer(key, original + "\n// edited\n")
        ctrl.save_file(key)
        epoch = ctrl.editor_view_state().buffer_epoch
        ctrl.restore_checkpoint(entry.id)
        assert ctrl.buffer_text(key) == original
        assert ctrl.editor_view_state().buffer_epoch > epoch  # editor reloads the text
        assert key not in ctrl.pending_recovery_paths()
    finally:
        ctrl.shutdown()
