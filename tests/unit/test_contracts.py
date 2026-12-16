import dataclasses

import pytest

from contracts.commands import ALL_COMMAND_IDS, COMMAND_TABLE, CommandId, Next, Run
from contracts.enums import ErrorClass, InputPolicy
from contracts.errors import PersistenceError, ValidationError
from contracts.settings_schema import SETTINGS_BY_KEY, SETTINGS_TABLE
from contracts.testing import FakeClock, FakeScheduler, RecordingPublisher
from contracts.view_states import PresentationViewState, RunViewState


def test_error_carries_info():
    e = ValidationError("NAME_INVALID", "Bad name", "retry", detail="x")
    assert e.info.error_class is ErrorClass.VALIDATION
    assert str(e) == "Bad name" and e.info.code == "NAME_INVALID"
    assert PersistenceError("A", "b").info.error_class is ErrorClass.PERSISTENCE


def test_commands_unique_op_ids_and_defaults():
    assert Next().op_id != Next().op_id
    assert Run(path="a.c").input_policy is InputPolicy.INTERACTIVE
    with pytest.raises(dataclasses.FrozenInstanceError):
        Next().op_id = "x"  # type: ignore[misc]


def test_command_table_is_consistent():
    assert len(ALL_COMMAND_IDS) == len(COMMAND_TABLE) == 132  # +2 v2.0 tools.visualizer / tools.execution_lens; +1 v2.0 view.toggle_ribbon; +3 v2.0 welcome (new_from_template, restore_samples, machine_readiness); # +1 tools.skill_studio; +1 share.join_slide (class join slide); +1 tools.ai_studio; +1 view.presenter_view, +1 projector.show_output, +2 share.remote / share.remote_revoke (presenter remote) ++9 projector.* (ReplSlide Stage sources) + 75 + 6 cue commands (P1-1) + tools.preflight (P1-4) + +1 P2-21 edit.insert_equation + +1 P2-21 edit.insert_equation, +1 P2-9 edit.math_ink + tools.complexity_studio (P2-10) + edit.pace_along (P2-12) + file.export_lesson (P2-13) + box/arrow/pin (P2-14) + 5 layout presets (P2-15) + view.code_focus (P2-16) + notes.add_slide_section (P2-17) + +3 P3-22 session.* + +1 P3-23 run.trace + +2 P3-24 share.* + +2 P3-24 share.*, +1 P3-25 share.poll + +1 P2-21 edit.insert_equation, +1 P2-9 edit.math_ink, +1 P3-27 edit.formula_from_image + +2 P3-28 language services + +1 P4-31 tools.clip_studio + +1 P2-21 edit.insert_equation, +1 P2-9 edit.math_ink, +1 P3-27 edit.formula_from_image, +1 P4-32 notes.equation_history + +1 P4-33 help.focus_tip
    assert CommandId.PRESENT_NEXT == "present.next"
    assert CommandId.ANNOT_SPOTLIGHT_TOGGLE == "annot.spotlight_toggle"
    assert CommandId.TOOLS_EXTENSIONS == "tools.extensions"
    shortcuts = [c.shortcut for c in COMMAND_TABLE if c.shortcut]
    assert "Alt+Right" in shortcuts
    assert "Ctrl+Shift+L" in shortcuts


def test_settings_table_defaults_valid():
    assert len(SETTINGS_BY_KEY) == len(SETTINGS_TABLE)
    for s in SETTINGS_TABLE:
        if s.kind == "enum":
            assert s.default in s.choices, s.key
        if s.kind in ("int", "float") and s.default is not None and s.minimum is not None:
            assert s.minimum <= s.default <= s.maximum, s.key


def test_fake_scheduler_orders_and_cancels():
    clock = FakeClock()
    sch = FakeScheduler(clock)
    seen = []
    sch.call_later(2.0, lambda: seen.append("b"))
    h = sch.call_later(1.0, lambda: seen.append("a"))
    sch.call_later(1.5, lambda: sch.call_later(0.1, lambda: seen.append("nested")))
    h.cancel()
    t0 = clock.monotonic()
    sch.advance(5.0)
    assert seen == ["nested", "b"]
    assert clock.monotonic() == pytest.approx(t0 + 5.0)


def test_publisher_and_view_state_defaults():
    p = RecordingPublisher()
    p.publish(PresentationViewState())
    p.publish(RunViewState())
    assert isinstance(p.last(), RunViewState) and len(p.of_type(PresentationViewState)) == 1
