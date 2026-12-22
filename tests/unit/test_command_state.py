from __future__ import annotations

from dataclasses import replace

import pytest

from application.command_state import AppSnapshot, enablement_for, enablement_map
from contracts.commands import ALL_COMMAND_IDS, COMMAND_TABLE
from contracts.enums import (
    BackendMode,
    CapabilityName,
    CapabilityStatus,
    Correctness,
    FocusZone,
    RunState,
    SessionState,
)
from contracts.errors import ValidationError
from contracts.view_states import (
    AnnotationViewState,
    Capability,
    EditorViewState,
    PresentationViewState,
    ProjectViewState,
    RunViewState,
    SuggestionView,
    Provenance,
)


def project() -> ProjectViewState:
    return ProjectViewState("demo", "/demo")


def presentation(
    *,
    state: SessionState = SessionState.READY,
    backend: BackendMode = BackendMode.COM_LIVE,
    deck: str = "slides.pptx",
    capabilities: dict[str, Capability] | None = None,
) -> PresentationViewState:
    return PresentationViewState(
        deck_name=deck,
        backend_mode=backend,
        session_state=state,
        capabilities=capabilities or {},
    )


def supported(*names: CapabilityName) -> dict[str, Capability]:
    return {name.value: Capability(CapabilityStatus.SUPPORTED) for name in names}


def test_map_covers_every_command_and_disabled_results_have_reasons() -> None:
    results = enablement_map(AppSnapshot())
    assert set(results) == ALL_COMMAND_IDS
    assert len(results) == len(COMMAND_TABLE)
    assert all(result.reason for result in results.values() if not result.enabled)


def test_project_commands_enable_only_when_project_is_open() -> None:
    project_commands = [item.id for item in COMMAND_TABLE if item.enabled_when == "project open"]
    closed = enablement_map(AppSnapshot())
    opened = enablement_map(AppSnapshot(project=project()))
    assert project_commands
    assert all(not closed[command_id].enabled for command_id in project_commands)
    assert all(opened[command_id].enabled for command_id in project_commands)
    assert closed["file.close_project"].reason == "Open a project first."


def test_presentation_start_requires_deck_ready_session_and_backend() -> None:
    assert enablement_for("present.start", AppSnapshot()).reason == "No presentation attached."
    no_deck = presentation(deck="")
    assert not enablement_for("present.start", AppSnapshot(presentation=no_deck)).enabled
    no_backend = presentation(backend=BackendMode.NONE)
    assert enablement_for("present.start", AppSnapshot(presentation=no_backend)).reason == "Not verified on this machine."
    running = presentation(state=SessionState.RUNNING)
    assert not enablement_for("present.start", AppSnapshot(presentation=running)).enabled
    ready = presentation()
    assert enablement_for("present.start", AppSnapshot(presentation=ready)).enabled


def test_presentation_navigation_uses_only_supported_capabilities() -> None:
    unknown = presentation(state=SessionState.RUNNING)
    snap = AppSnapshot(presentation=unknown)
    assert enablement_for("present.next", snap).reason == "Not verified on this machine."
    assert enablement_for("present.prev", snap).reason == "Not verified on this machine."

    forward = presentation(
        state=SessionState.RUNNING,
        capabilities=supported(CapabilityName.ANIMATION_STEP_FORWARD),
    )
    assert enablement_for("present.next", AppSnapshot(presentation=forward)).enabled
    assert not enablement_for("present.prev", AppSnapshot(presentation=forward)).enabled

    slide_select = presentation(
        state=SessionState.RUNNING,
        capabilities=supported(CapabilityName.SLIDE_SELECTION),
    )
    snap = AppSnapshot(presentation=slide_select)
    assert enablement_for("present.next", snap).enabled
    assert enablement_for("present.prev", snap).enabled
    assert enablement_for("present.goto", snap).enabled

    unsupported = presentation(
        state=SessionState.RUNNING,
        capabilities={CapabilityName.SLIDE_SELECTION.value: Capability(CapabilityStatus.UNKNOWN)},
    )
    assert not enablement_for("present.goto", AppSnapshot(presentation=unsupported)).enabled


def test_presentation_blank_sorter_notes_and_running_rules() -> None:
    ready = presentation()
    assert not enablement_for("present.exit", AppSnapshot(presentation=ready)).enabled
    running = presentation(state=SessionState.RUNNING)
    assert not enablement_for("present.blank_black", AppSnapshot(presentation=running)).enabled
    blank = presentation(
        state=SessionState.RUNNING,
        capabilities=supported(CapabilityName.BLANK_SCREEN),
    )
    assert enablement_for("present.blank_white", AppSnapshot(presentation=blank)).enabled
    thumbs = presentation(capabilities=supported(CapabilityName.SLIDE_THUMBNAILS))
    assert enablement_for("view.slide_sorter", AppSnapshot(presentation=thumbs)).enabled
    assert not enablement_for("view.speaker_notes", AppSnapshot(presentation=thumbs)).enabled
    assert enablement_for("view.speaker_notes", AppSnapshot(notes_available=True)).enabled
    # v2.0 (spec 2.8): pre-show navigation works even with COM_LIVE when Ready.
    com_ready = presentation(
        state=SessionState.READY,
        backend=BackendMode.COM_LIVE,
        capabilities=supported(CapabilityName.SLIDE_SELECTION),
    )
    assert enablement_for("present.next", AppSnapshot(presentation=com_ready)).enabled
    assert enablement_for("present.goto", AppSnapshot(presentation=com_ready)).enabled


def test_run_build_run_and_stop_matrix() -> None:
    assert enablement_for("run.build", AppSnapshot(active_is_buildable=True)).reason == "No compiler found."
    assert enablement_for("run.build", AppSnapshot(toolchain_ok=True)).reason == "Select a C, C++ or Java file."
    ready_c = AppSnapshot(active_is_buildable=True, toolchain_ok=True)
    assert enablement_for("run.build", ready_c).enabled
    compiling = replace(ready_c, run=RunViewState(state=RunState.COMPILING))
    assert enablement_for("run.build", compiling).reason == "A run is already in progress."
    assert enablement_for("run.stop", compiling).enabled

    assert enablement_for("run.run", AppSnapshot()).reason == "Select a runnable file."
    runnable = AppSnapshot(active_is_runnable=True, toolchain_ok=True)
    assert enablement_for("run.run", runnable).enabled
    assert not enablement_for("run.run", replace(runnable, run=RunViewState(state=RunState.RUNNING))).enabled
    assert enablement_for("run.run", replace(runnable, run=RunViewState(state=RunState.FINISHED))).enabled
    assert enablement_for("run.stop", AppSnapshot()).reason == "Nothing is running."
    assert enablement_for("run.clear_console", AppSnapshot()).reason == "The console is already empty."
    assert enablement_for("run.clear_console", AppSnapshot(console_focus=True)).enabled
    # v2.0: Clear runs from the ribbon / Run menu whenever there is something to clear.
    assert enablement_for("run.clear_console", AppSnapshot(console_has_content=True)).enabled


def test_editing_enablement_requires_focus_writable_file_and_reference() -> None:
    assert enablement_for("edit.undo", AppSnapshot(has_history=True)).reason == "Click in the code editor first."
    assert enablement_for("edit.undo", AppSnapshot(editor_focus=True)).reason == "Nothing to undo."
    assert enablement_for("edit.undo", AppSnapshot(editor_focus=True, has_history=True)).enabled
    assert enablement_for("edit.find", AppSnapshot()).reason == "Click in the code editor first."
    assert enablement_for("edit.find", AppSnapshot(editor_focus=True)).enabled
    assert not enablement_for("edit.suggest", AppSnapshot(active_writable_code=True, has_reference=True, has_selection=True)).enabled
    assert enablement_for("edit.suggest", AppSnapshot(active_writable_code=True)).reason == "Attach a reference file first."
    assert enablement_for("edit.suggest", AppSnapshot(active_writable_code=True, has_reference=True)).enabled
    assert enablement_for("edit.toggle_comment", AppSnapshot(active_writable_code=True)).enabled


def test_file_annotation_tabs_and_benchmark_gates() -> None:
    assert enablement_for("file.save", AppSnapshot()).reason == "No changes to save."
    assert enablement_for("file.save", AppSnapshot(active_dirty=True)).enabled
    assert enablement_for("file.save_all", AppSnapshot(any_dirty=True)).enabled
    assert enablement_for("annot.toggle", AppSnapshot()).reason == "Choose a target pane first."
    assert enablement_for("annot.toggle", AppSnapshot(target_pane_exists=True)).enabled
    assert enablement_for("annot.tool_red", AppSnapshot()).reason == "Turn annotation mode on first."
    assert enablement_for("annot.tool_red", AppSnapshot(annotation=AnnotationViewState(armed=True))).enabled
    assert enablement_for("annot.clear", AppSnapshot(marks_present=True)).enabled
    assert enablement_for("tabs.next", AppSnapshot()).reason == "Open a file tab first."
    assert enablement_for("tabs.close", AppSnapshot(tabs_open=1)).enabled
    # v2.0 (spec 2.7): Benchmark opens as a Lab tool tab whose empty state explains the two-
    # implementation rule and offers Add implementation…; it is not disabled for that.
    assert not enablement_for("tools.benchmark", AppSnapshot()).enabled
    assert enablement_for("tools.benchmark", AppSnapshot(implementations_count=1, project=project())).enabled


def test_unknown_command_has_stable_validation_error() -> None:
    with pytest.raises(ValidationError) as exc_info:
        enablement_for("missing.command", AppSnapshot())
    assert exc_info.value.info.code == "UNKNOWN_COMMAND"
