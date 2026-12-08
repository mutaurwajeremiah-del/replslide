from __future__ import annotations

import pytest

from contracts.commands import COMMAND_TABLE
from contracts.enums import FocusZone
from contracts.errors import ValidationError
from application.keyboard_router import (
    EscapeAction,
    RoutingContext,
    audit_shortcuts,
    default_bindings,
    effective_bindings,
    escape_action,
    parse_chord,
    route_key,
)


def test_parse_and_format_chords_canonically() -> None:
    assert str(parse_chord("alt+shift+ctrl+right")) == "Ctrl+Shift+Alt+Right"
    assert str(parse_chord("pgdn")) == "PageDown"
    assert str(parse_chord("control+return")) == "Ctrl+Enter"
    assert str(parse_chord("ctrl+=")) == "Ctrl+="

    with pytest.raises(ValidationError) as exc_info:
        parse_chord("Ctrl+NotAKey")
    assert exc_info.value.info.code == "BAD_SHORTCUT"


def test_parse_rejects_empty_duplicate_and_modifier_only_chords() -> None:
    for text in ("", "Ctrl++N", "Ctrl+Ctrl+N", "Ctrl+Shift"):
        with pytest.raises(ValidationError):
            parse_chord(text)


def test_default_bindings_keep_first_context_duplicate() -> None:
    bindings = default_bindings()
    assert bindings["Esc"] == "edit.dismiss"
    assert bindings["F5"] == "present.start"
    assert len(bindings) < sum(item.shortcut is not None for item in COMMAND_TABLE)


def test_effective_bindings_override_and_remove_commands() -> None:
    bindings = effective_bindings(
        {"file.new_project": "alt+n", "file.open_project": ""}
    )
    assert bindings["Alt+N"] == "file.new_project"
    assert "Ctrl+N" not in bindings
    assert "Ctrl+O" not in bindings
    with pytest.raises(ValidationError) as exc_info:
        effective_bindings({"unknown.command": "Ctrl+X"})
    assert exc_info.value.info.code == "UNKNOWN_COMMAND"


def test_dialog_and_ime_own_all_keys() -> None:
    chord = parse_chord("Ctrl+S")
    assert route_key(chord, RoutingContext(FocusZone.WORKBENCH, dialog_open=True), default_bindings()) is None
    assert route_key(chord, RoutingContext(FocusZone.WORKBENCH, ime_composing=True), default_bindings()) is None


def test_modified_editor_shortcut_is_routed_but_typing_is_not() -> None:
    bindings = default_bindings()
    ctx = RoutingContext(FocusZone.WORKBENCH, text_input_focused=True)
    assert route_key(parse_chord("Ctrl+S"), ctx, bindings) == "file.save"
    assert route_key(parse_chord("q"), ctx, bindings) is None


def test_stage_keys_only_route_in_stage_context() -> None:
    bindings = default_bindings()
    assert route_key(parse_chord("n"), RoutingContext(FocusZone.WORKBENCH), bindings) is None
    assert route_key(parse_chord("n"), RoutingContext(FocusZone.STAGE, show_running=True), bindings) == "present.next"
    assert route_key(parse_chord("b"), RoutingContext(FocusZone.STAGE, show_running=True), bindings) == "present.blank_black"
    assert route_key(parse_chord("left"), RoutingContext(FocusZone.WORKBENCH, stage_mode=True, show_running=True), bindings) == "present.prev"
    assert route_key(parse_chord("n"), RoutingContext(FocusZone.STAGE, show_running=False), bindings) is None


def test_stage_keys_yield_to_focused_text_input() -> None:
    assert route_key(
        parse_chord("n"),
        RoutingContext(FocusZone.STAGE, text_input_focused=True, show_running=True),
        default_bindings(),
    ) is None


def test_global_presentation_chord_requires_running_show() -> None:
    chord = parse_chord("Alt+Right")
    assert route_key(chord, RoutingContext(FocusZone.WORKBENCH), default_bindings()) is None
    assert route_key(chord, RoutingContext(FocusZone.WORKBENCH, show_running=True), default_bindings()) == "present.next"


def test_page_keys_drive_a_running_show_from_any_pane() -> None:
    bindings = default_bindings()
    in_editor = RoutingContext(FocusZone.WORKBENCH, text_input_focused=True, show_running=True, show_live=True)
    assert route_key(parse_chord("PageDown"), in_editor, bindings) == "present.next"
    assert route_key(parse_chord("PageUp"), in_editor, bindings) == "present.prev"
    # Arrows keep moving the caret in the editor during a show.
    assert route_key(parse_chord("Right"), in_editor, bindings) is None
    assert route_key(parse_chord("Left"), in_editor, bindings) is None
    # No running show (a deck merely open for browsing): PageDown pages the editor as usual.
    browsing = RoutingContext(FocusZone.WORKBENCH, text_input_focused=True, show_running=True)
    assert route_key(parse_chord("PageDown"), browsing, bindings) is None
    # The Stage pane keeps all of its keys.
    stage = RoutingContext(FocusZone.STAGE, show_running=True, show_live=True)
    assert route_key(parse_chord("Right"), stage, bindings) == "present.next"


def test_clicker_and_annotation_shortcuts() -> None:
    bindings = default_bindings()
    assert route_key(parse_chord("."), RoutingContext(FocusZone.WORKBENCH, clicker_mode=True, text_input_focused=True), bindings) == "present.next"
    assert route_key(parse_chord("PageUp"), RoutingContext(FocusZone.WORKBENCH, clicker_mode=True), bindings) == "present.prev"
    assert route_key(parse_chord("1"), RoutingContext(FocusZone.WORKBENCH, annotation_armed=True), bindings) == "annot.tool_red"
    assert route_key(parse_chord("2"), RoutingContext(FocusZone.WORKBENCH), bindings) is None
    assert route_key(parse_chord("3"), RoutingContext(FocusZone.WORKBENCH, annotation_armed=True, text_input_focused=True), bindings) is None


def test_tab_suggestion_and_function_key_bindings() -> None:
    bindings = default_bindings()
    assert route_key(parse_chord("Tab"), RoutingContext(FocusZone.WORKBENCH, text_input_focused=True), bindings) == "edit.suggest"
    assert route_key(parse_chord("F1"), RoutingContext(FocusZone.WORKBENCH), bindings) == "help.help"
    assert route_key(parse_chord("F5"), RoutingContext(FocusZone.STAGE), bindings) == "present.start"


@pytest.mark.parametrize(
    ("context", "expected"),
    [
        (RoutingContext(FocusZone.WORKBENCH, popup_open=True, suggestion_shown=True), EscapeAction.CLOSE_POPUP),
        (RoutingContext(FocusZone.WORKBENCH, suggestion_shown=True, annotation_armed=True), EscapeAction.DISMISS_SUGGESTION),
        (RoutingContext(FocusZone.WORKBENCH, annotation_armed=True, drag_in_progress=True), EscapeAction.EXIT_ANNOTATION),
        (RoutingContext(FocusZone.WORKBENCH, drag_in_progress=True, stage_mode=True), EscapeAction.CANCEL_DRAG),
        (RoutingContext(FocusZone.WORKBENCH, stage_mode=True, show_running=True), EscapeAction.EXIT_STAGE_MODE),
        (RoutingContext(FocusZone.STAGE, show_running=True), EscapeAction.END_SHOW),
        (RoutingContext(FocusZone.WORKBENCH), EscapeAction.NONE),
    ],
)
def test_escape_action_priority(context: RoutingContext, expected: EscapeAction) -> None:
    assert escape_action(context) is expected


def test_escape_routes_to_commands_or_stays_with_widget() -> None:
    bindings = default_bindings()
    assert route_key(parse_chord("Esc"), RoutingContext(FocusZone.WORKBENCH, popup_open=True), bindings) is None
    assert route_key(parse_chord("Esc"), RoutingContext(FocusZone.WORKBENCH, suggestion_shown=True), bindings) == "edit.dismiss"
    assert route_key(parse_chord("Esc"), RoutingContext(FocusZone.WORKBENCH, annotation_armed=True), bindings) == "annot.toggle"
    assert route_key(parse_chord("Esc"), RoutingContext(FocusZone.WORKBENCH, drag_in_progress=True), bindings) is None
    assert route_key(parse_chord("Esc"), RoutingContext(FocusZone.STAGE, show_running=True), bindings) == "present.exit"


def test_default_shortcuts_have_no_unintended_conflicts() -> None:
    by_command = {
        item.id: item.shortcut
        for item in COMMAND_TABLE
        if item.shortcut is not None
    }
    conflicts = audit_shortcuts(by_command)
    assert not [item for item in conflicts if item.kind == "duplicate"]
    assert not [item for item in conflicts if item.kind == "system_reserved"]


def test_audit_reports_duplicates_altgr_reserved_and_show_key_risks() -> None:
    conflicts = audit_shortcuts(
        {
            "file.new_project": "Ctrl+Alt+K",
            "file.open_project": "Ctrl+Alt+K",
            "file.close_project": "Alt+F4",
            "file.new_file": "B",
        }
    )
    kinds = {item.kind for item in conflicts}
    assert {"duplicate", "altgr_risk", "system_reserved", "powerpoint_show_key"} <= kinds
