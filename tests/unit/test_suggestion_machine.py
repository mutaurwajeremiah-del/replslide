from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from application.suggestion_machine import (
    EditorSnapshot,
    SuggestionMachine,
    TabKind,
)
from infrastructure.analysis.completion_engine import CompletionEngine
from infrastructure.analysis.reference_index import ReferenceStore


def _make_machine_and_snapshot() -> tuple[SuggestionMachine, EditorSnapshot]:
    """Create a SuggestionMachine loaded with sort_ref.c and a matching EditorSnapshot."""
    store = ReferenceStore()
    store.add(Path("tests/fixtures/reference/sort_ref.c"), "c")
    engine = CompletionEngine(store)
    machine = SuggestionMachine(engine)
    snap = EditorSnapshot(
        revision=1,
        line=1,
        col=8,
        language="c",
        reference_set_version=store.version,
        has_selection=False,
        ime_active=False,
        read_only=False,
        has_references=True,
        text="int main(void) {\n    part\n}\n",
    )
    return (machine, snap)


def test_tab_with_no_references_or_selection() -> None:
    """Tab indents when no references are loaded and indents selection when text is selected."""
    machine, snap = _make_machine_and_snapshot()

    no_ref_snap = replace(snap, has_references=False)
    assert machine.on_tab(no_ref_snap).kind == TabKind.INDENT

    sel_snap = replace(snap, has_selection=True)
    assert machine.on_tab(sel_snap).kind == TabKind.INDENT_SELECTION


def test_tab_shows_and_second_tab_accepts_exact_text() -> None:
    """First Tab shows a suggestion; second Tab with identical token accepts that exact suggestion."""
    machine, snap = _make_machine_and_snapshot()

    first = machine.on_tab(snap)
    assert first.kind == TabKind.SHOW_SUGGESTION
    assert first.suggestion is not None
    assert machine.shown == first.suggestion

    second = machine.on_tab(snap)
    assert second.kind == TabKind.ACCEPT_SUGGESTION
    assert second.suggestion == first.suggestion
    assert second.suggestion is not None
    assert second.suggestion.text == first.suggestion.text
    assert machine.shown is None


def test_notify_invalidates_on_edit_caret_language_or_ref_version_change() -> None:
    """notify() clears the shown suggestion whenever revision, caret, language, or reference_set_version changes."""
    machine, snap = _make_machine_and_snapshot()

    for mutated_field in (
        {"revision": 2},
        {"col": 7},
        {"line": 0},
        {"language": "python"},
        {"reference_set_version": 99},
    ):
        shown_outcome = machine.on_tab(snap)
        assert shown_outcome.kind == TabKind.SHOW_SUGGESTION
        assert machine.shown is not None

        changed_snap = replace(snap, **mutated_field)
        machine.notify(changed_snap)
        assert machine.shown is None


def test_stale_token_on_tab_never_accepts_previous_suggestion() -> None:
    """If Tab is pressed with a changed token before notify(), it invalidates and requests anew instead of accepting."""
    machine, snap = _make_machine_and_snapshot()

    first = machine.on_tab(snap)
    assert first.kind == TabKind.SHOW_SUGGESTION

    stale_snap = replace(snap, revision=2)
    outcome = machine.on_tab(stale_snap)
    assert outcome.kind == TabKind.SHOW_SUGGESTION
    assert outcome.token == machine.token_for(stale_snap)


def test_escape_dismisses_and_ime_or_read_only_ignored() -> None:
    """Escape consumes the key only when a suggestion is shown; IME and read-only snapshots return IGNORE."""
    machine, snap = _make_machine_and_snapshot()
    assert machine.on_escape() is False

    machine.on_tab(snap)
    assert machine.shown is not None
    assert machine.on_escape() is True
    assert machine.shown is None
    assert machine.on_escape() is False

    machine.on_tab(snap)
    ime_outcome = machine.on_tab(replace(snap, ime_active=True))
    assert ime_outcome.kind == TabKind.IGNORE
    assert machine.shown is None

    machine.on_tab(snap)
    ro_outcome = machine.on_tab(replace(snap, read_only=True))
    assert ro_outcome.kind == TabKind.IGNORE
    assert machine.shown is None
