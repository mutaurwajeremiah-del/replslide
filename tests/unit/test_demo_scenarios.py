from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from contracts.enums import BackendMode, DiagnosticCategory, RunEnd, RunState, Severity
from tests.fakes.demo_scenarios import SCENARIOS, DemoState, banner_variants, demo_state


def test_every_scenario_builds_and_is_frozen() -> None:
    """Every scenario name produces a frozen DemoState without error."""
    for name in SCENARIOS:
        state = demo_state(name)
        assert isinstance(state, DemoState)
        with pytest.raises(FrozenInstanceError):
            state.project = state.project  # type: ignore[misc]


def test_all_ok_problems_include_all_five_categories() -> None:
    """all_ok includes one ProblemItem per DiagnosticCategory with reference metadata on diffs."""
    state = demo_state("all_ok")
    categories = {item.category for item in state.problems.items}
    assert categories == set(DiagnosticCategory)

    diff_items = [
        item
        for item in state.problems.items
        if item.category == DiagnosticCategory.DIFFERS_FROM_REFERENCE
    ]
    assert len(diff_items) == 1
    assert diff_items[0].reference_location is not None
    assert diff_items[0].severity == Severity.INFO


def test_no_powerpoint_has_no_com_mode() -> None:
    """no_powerpoint uses a non-COM backend mode."""
    state = demo_state("no_powerpoint")
    assert state.presentation.backend_mode not in (BackendMode.COM_LIVE, BackendMode.COM_STILLS)
    assert state.environment.powerpoint.found is False


def test_input_wait_and_other_key_scenarios() -> None:
    """input_wait, compile_error, timeout, recovery_available, and banner_variants match spec."""
    wait_state = demo_state("input_wait")
    assert wait_state.run.state == RunState.RUNNING
    assert wait_state.run.pending_text == "Enter n: "
    assert wait_state.run.waiting_hint is not None

    ce_state = demo_state("compile_error")
    assert ce_state.run.state == RunState.FINISHED
    assert ce_state.run.summary is not None
    assert ce_state.run.summary.kind == RunEnd.BUILD_FAILED
    assert len(ce_state.problems.items) == 2

    to_state = demo_state("timeout")
    assert to_state.run.summary is not None
    assert to_state.run.summary.kind == RunEnd.TIMED_OUT

    rec_state = demo_state("recovery_available")
    assert rec_state.project.recovery_available is True

    variants = banner_variants()
    assert set(variants.keys()) == {
        "aligned",
        "separate_window",
        "stills_only",
        "static_pdf",
        "none",
        "closed_unexpectedly",
    }
