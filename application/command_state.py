from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from contracts.commands import ALL_COMMAND_IDS, COMMAND_TABLE
from contracts.enums import (
    BackendMode,
    CapabilityName,
    CapabilityStatus,
    FocusZone,
    RunState,
    SessionState,
)
from contracts.errors import ValidationError
from contracts.view_states import (
    AnnotationViewState,
    EditorViewState,
    PresentationViewState,
    ProjectViewState,
    RunViewState,
)


@dataclass(frozen=True)
class AppSnapshot:
    """The small, immutable portion of application state used for command gating."""

    project: Optional[ProjectViewState] = None
    presentation: Optional[PresentationViewState] = None
    editor: Optional[EditorViewState] = None
    run: Optional[RunViewState] = None
    annotation: Optional[AnnotationViewState] = None
    focus_zone: FocusZone = FocusZone.WORKBENCH
    editor_focus: bool = False
    console_focus: bool = False
    console_has_content: bool = False  # v2.0: Clear works from the ribbon / Run menu too
    stage_focus: bool = False
    active_dirty: bool = False
    any_dirty: bool = False
    has_history: bool = False
    active_is_buildable: bool = False  # C, C++ or Java
    active_is_runnable: bool = False
    active_writable_code: bool = False
    toolchain_ok: bool = False
    toolchain_missing: str = ""  # plain-language reason, when a specific tool was looked for
    has_reference: bool = False
    has_selection: bool = False
    tabs_open: int = 0
    implementations_count: int = 0
    marks_present: bool = False
    target_pane_exists: bool = False
    notes_available: bool = False
    spotlight_active: bool = False


@dataclass(frozen=True)
class Enablement:
    enabled: bool
    reason: str = ""


_ENABLED = Enablement(True)
_OPEN_PROJECT = Enablement(False, "Open a project first.")
_NO_PRESENTATION = Enablement(False, "No presentation attached.")
_NOT_VERIFIED = Enablement(False, "Not verified on this machine.")


def _result(condition: bool, reason: str) -> Enablement:
    return _ENABLED if condition else Enablement(False, reason)


def _capability(presentation: PresentationViewState, name: CapabilityName) -> bool:
    cap = presentation.capabilities.get(name.value)
    if cap is None:
        cap = presentation.capabilities.get(name)  # type: ignore[arg-type]
    return cap is not None and cap.status == CapabilityStatus.SUPPORTED


def _presentation(snap: AppSnapshot) -> Optional[PresentationViewState]:
    return snap.presentation


def _show_running(snap: AppSnapshot) -> bool:
    return snap.presentation is not None and snap.presentation.session_state == SessionState.RUNNING


def _can_browse(snap: AppSnapshot) -> bool:
    """Running show, or a ready deck whose backend can preview slides before F5."""
    pres = snap.presentation
    if pres is None or not pres.deck_name:
        return False
    if pres.session_state == SessionState.RUNNING:
        return True
    return pres.session_state == SessionState.READY and pres.backend_mode is not BackendMode.NONE


def _command_enablement(command_id: str, snap: AppSnapshot) -> Enablement:
    spec = next(item for item in COMMAND_TABLE if item.id == command_id)
    condition = spec.enabled_when

    if condition == "always":
        return _ENABLED
    if condition == "project open":
        return _result(snap.project is not None, _OPEN_PROJECT.reason)

    if command_id in {"present.start", "present.start_current"}:
        presentation = _presentation(snap)
        if presentation is None or not presentation.deck_name:
            return _NO_PRESENTATION
        if presentation.session_state != SessionState.READY:
            return _result(False, "The presentation is not ready to start.")
        return _result(presentation.backend_mode != BackendMode.NONE, _NOT_VERIFIED.reason)

    if command_id in {"present.next", "present.prev"}:
        if not _can_browse(snap):
            return Enablement(False, "Start the slide show first.")
        presentation = snap.presentation
        assert presentation is not None
        step_name = (
            CapabilityName.ANIMATION_STEP_FORWARD
            if command_id == "present.next"
            else CapabilityName.ANIMATION_STEP_BACKWARD
        )
        supported = _capability(presentation, step_name) or _capability(
            presentation, CapabilityName.SLIDE_SELECTION
        )
        return _result(supported, _NOT_VERIFIED.reason)

    if command_id in {
        "present.first",
        "present.last",
        "present.goto",
        "present.blank_black",
        "present.blank_white",
        "present.exit",
        "present.clicker_mode",
    }:
        browse_ok = command_id in {"present.first", "present.last", "present.goto"} and _can_browse(snap)
        if not browse_ok and not _show_running(snap):
            return Enablement(False, "Start the slide show first.")
        if command_id == "present.goto":
            presentation = snap.presentation
            assert presentation is not None
            return _result(
                _capability(presentation, CapabilityName.SLIDE_SELECTION),
                _NOT_VERIFIED.reason,
            )
        if command_id in {"present.blank_black", "present.blank_white"}:
            presentation = snap.presentation
            assert presentation is not None
            return _result(
                _capability(presentation, CapabilityName.BLANK_SCREEN),
                _NOT_VERIFIED.reason,
            )
        return _ENABLED

    if command_id == "view.slide_sorter":
        presentation = _presentation(snap)
        if presentation is None:
            return _NO_PRESENTATION
        available = _capability(presentation, CapabilityName.SLIDE_SELECTION) or _capability(
            presentation, CapabilityName.SLIDE_THUMBNAILS
        )
        return _result(available, _NOT_VERIFIED.reason)
    if command_id == "view.speaker_notes":
        return _result(snap.notes_available, "Speaker notes are not available.")

    if command_id == "edit.suggest":
        if not snap.active_writable_code:
            return Enablement(False, "This file is read-only.")
        if snap.has_selection:
            return Enablement(False, "Clear the selection first.")
        return _result(snap.has_reference, "Attach a reference file first.")
    if command_id in {"edit.undo", "edit.redo"}:
        if not snap.has_history:
            return Enablement(False, "Nothing to undo." if command_id == "edit.undo" else "Nothing to redo.")
        return _result(snap.editor_focus, "Click in the code editor first.")
    if command_id in {"edit.find", "edit.replace", "edit.goto_line", "edit.tab_moves_focus"}:
        return _result(snap.editor_focus, "Click in the code editor first.")
    if command_id == "edit.toggle_comment":
        return _result(snap.active_writable_code, "This file is read-only.")
    if command_id == "edit.pace_along":  # P2-12
        if not snap.active_writable_code:
            return Enablement(False, "This file is read-only.")
        return _result(snap.has_reference, "Attach a reference file first.")
    if command_id == "edit.dismiss":
        has_suggestion = snap.editor is not None and snap.editor.suggestion is not None
        return _result(has_suggestion, "No suggestion is open.")

    if command_id == "file.save":
        return _result(snap.active_dirty, "No changes to save.")
    if command_id == "file.save_all":
        return _result(snap.any_dirty, "No changes to save.")

    if command_id == "run.build":
        if not snap.active_is_buildable:
            return Enablement(False, "Select a C, C++ or Java file.")
        if not snap.toolchain_ok:
            return Enablement(False, snap.toolchain_missing or "No compiler found.")
        state = snap.run.state if snap.run is not None else RunState.IDLE
        return _result(
            state not in {RunState.COMPILING, RunState.RUNNING},
            "A run is already in progress.",
        )
    if command_id == "run.run":
        if not snap.active_is_runnable:
            return Enablement(False, "Select a runnable file.")
        if not snap.toolchain_ok:
            return Enablement(False, snap.toolchain_missing or "The required toolchain is not available.")
        state = snap.run.state if snap.run is not None else RunState.IDLE
        return _result(
            state in {RunState.IDLE, RunState.FINISHED},
            "A run is already in progress.",
        )
    if command_id == "run.stop":
        state = snap.run.state if snap.run is not None else RunState.IDLE
        return _result(
            state in {RunState.RUNNING, RunState.COMPILING},
            "Nothing is running.",
        )
    if command_id == "run.clear_console":
        return _result(
            snap.console_focus or snap.console_has_content,
            "The console is already empty.",
        )

    if command_id in {"annot.toggle", "annot.spotlight_toggle"}:
        return _result(snap.target_pane_exists, "Choose a target pane first.")
    if command_id in {"annot.tool_red", "annot.tool_green", "annot.tool_highlight", "annot.tool_spotlight"}:
        armed = snap.annotation is not None and snap.annotation.armed
        return _result(armed, "Turn annotation mode on first.")
    if command_id in {"annot.spotlight_pin", "annot.spotlight_larger", "annot.spotlight_smaller"}:
        spot_on = snap.spotlight_active or (
            snap.annotation is not None and snap.annotation.spotlight.active
        )
        return _result(spot_on, "Turn Spotlight on first.")
    if command_id == "annot.clear":
        return _result(snap.marks_present, "No marks to clear.")
    if command_id in {"tabs.next", "tabs.prev", "tabs.close"}:
        return _result(snap.tabs_open > 0, "Open a file tab first.")
    if command_id in {"view.zoom_in", "view.zoom_out", "view.zoom_reset"}:
        return _result(
            snap.editor_focus or snap.console_focus,
            "Click in the editor or console first.",
        )

    # The command table is the contract for the remaining always/project items.
    if condition == "presentation attached":
        return _result(snap.presentation is not None, _NO_PRESENTATION.reason)
    if condition == "editor focus":
        return _result(snap.editor_focus, "Click in the code editor first.")
    if condition == "editor/console focus":
        return _result(
            snap.editor_focus or snap.console_focus,
            "Click in the editor or console first.",
        )
    if condition == "tabs open":
        return _result(snap.tabs_open > 0, "Open a file tab first.")
    if condition == "suggestion shown":
        has_suggestion = snap.editor is not None and snap.editor.suggestion is not None
        return _result(has_suggestion, "No suggestion is open.")
    if condition == "annotation mode on":
        armed = snap.annotation is not None and snap.annotation.armed
        return _result(armed, "Turn annotation mode on first.")
    if condition == "marks present":
        return _result(snap.marks_present, "No marks to clear.")
    if condition == "a target pane exists":
        return _result(snap.target_pane_exists, "Choose a target pane first.")
    if condition == "spotlight active":
        spot_on = snap.spotlight_active or (
            snap.annotation is not None and snap.annotation.spotlight.active
        )
        return _result(spot_on, "Turn Spotlight on first.")
    if condition == "notes available":
        return _result(snap.notes_available, "Speaker notes are not available.")
    if condition == ">= 2 implementations":
        return _result(snap.implementations_count >= 2, "Add at least two implementations.")
    raise AssertionError(f"No enablement rule for command {command_id!r} ({condition!r}).")


def enablement_for(command_id: str, snap: AppSnapshot) -> Enablement:
    """Return whether a command can run now, with a short tooltip when disabled."""
    if command_id not in ALL_COMMAND_IDS:
        raise ValidationError("UNKNOWN_COMMAND", "The command is not in the command catalogue.")
    return _command_enablement(command_id, snap)


def enablement_map(snap: AppSnapshot) -> dict[str, Enablement]:
    """Return an enablement result for every command in the shared catalogue."""
    return {item.id: enablement_for(item.id, snap) for item in COMMAND_TABLE}
