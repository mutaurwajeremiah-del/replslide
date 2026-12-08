from __future__ import annotations

import pytest

from application.command_state import AppSnapshot, enablement_for
from application.keyboard_router import (
    EscapeAction,
    RoutingContext,
    default_bindings,
    escape_action,
    parse_chord,
    route_key,
)
from contracts.enums import (
    FocusZone,
    SpotlightClickMode,
    SpotlightInputMode,
    SpotlightStateName,
    TargetPane,
)
from contracts.testing import FakeClock, FakeScheduler
from domain.annotations import (
    AnnotationStore,
    Mark,
    SpotlightConfig,
    SpotlightMachine,
    clamp_spotlight_centre,
    spotlight_bounds,
    spotlight_dirty_rect,
    spotlight_radius_px,
)
from contracts.enums import AnnotationTool


def test_spotlight_radius_centre_and_dirty_rect_math() -> None:
    # 14% of min(1000, 500) = 70 px
    assert spotlight_radius_px(1000.0, 500.0, 14) == pytest.approx(70.0)
    # Clamped [5..35]
    assert spotlight_radius_px(1000.0, 500.0, 1) == pytest.approx(25.0)
    assert spotlight_radius_px(1000.0, 500.0, 99) == pytest.approx(175.0)
    assert clamp_spotlight_centre((-20.0, 620.0), 800.0, 600.0) == (0.0, 600.0)

    b1 = spotlight_bounds((100.0, 100.0), 50.0, 20.0, 2.0)
    b2 = spotlight_bounds((140.0, 120.0), 50.0, 20.0, 2.0)
    union = spotlight_dirty_rect(b1, b2)
    assert union is not None
    assert union[0] == pytest.approx(b1[0])
    assert union[2] == pytest.approx(b2[0] + b2[2] - b1[0])


def test_spotlight_machine_mouse_follow_pin_slide_change_and_clear_independence() -> None:
    clock = FakeClock()
    scheduler = FakeScheduler(clock)
    store = AnnotationStore(clock, scheduler, lambda: None)
    machine = SpotlightMachine(clock, scheduler)

    assert machine.state is SpotlightStateName.OFF
    assert not machine.active

    # Activate in mouse-follow mode
    machine.set_active(True, initial_point=(200.0, 150.0), pointer_inside=True)
    assert machine.state is SpotlightStateName.FOLLOWING
    assert machine.centre == (200.0, 150.0)
    clock.advance(0.20)
    assert machine.opacity() == pytest.approx(1.0)

    # Add a drawn mark and clear_all -> Spotlight remains active & untouched!
    store.add(
        Mark(
            id="m1",
            tool=AnnotationTool.RED_CIRCLE,
            pane=TargetPane.STAGE,
            points=(),
            bounds=(10.0, 10.0, 40.0, 40.0),
            color="red",
            width=2.0,
            created=clock.monotonic(),
            expires=clock.monotonic() + 2.5,
        )
    )
    assert store.count() == 1
    store.clear_all()
    assert store.count() == 0
    assert machine.active and machine.state is SpotlightStateName.FOLLOWING

    # Pointer leaves -> fades to AWAY; re-enters -> FOLLOWING
    machine.pointer_leave()
    assert machine.state is SpotlightStateName.AWAY
    clock.advance(0.20)
    assert machine.opacity() == pytest.approx(0.0)
    machine.pointer_enter(320.0, 240.0)
    assert machine.state is SpotlightStateName.FOLLOWING
    assert machine.centre == (320.0, 240.0)

    # Pin freezes centre against pointer_move & pointer_leave
    assert machine.toggle_pin() is True
    assert machine.pinned and machine.state is SpotlightStateName.PINNED
    machine.pointer_move(600.0, 400.0, inside=True)
    machine.pointer_leave()
    assert machine.centre == (320.0, 240.0)
    assert machine.pinned

    # Slide change releases pin when release_pin_on_slide_change=True
    machine.on_slide_changed()
    assert not machine.pinned
    assert machine.state is SpotlightStateName.AWAY


def test_spotlight_touch_pen_linger_and_idle_auto_off() -> None:
    clock = FakeClock()
    scheduler = FakeScheduler(clock)
    cfg = SpotlightConfig(
        input_mode=SpotlightInputMode.TOUCH_PEN,
        click_mode=SpotlightClickMode.CAPTURE_SPOTLIGHT,
        linger_s=1.5,
        idle_off_s=10,
    )
    machine = SpotlightMachine(clock, scheduler, config=cfg)
    machine.set_active(True)
    # In touch/pen mode, Spotlight stays unobtrusive until contact begins
    assert machine.state is SpotlightStateName.AWAY
    assert machine.opacity() == pytest.approx(0.0)

    machine.touch_down(120.0, 90.0)
    assert machine.state is SpotlightStateName.HELD
    clock.advance(0.20)
    assert machine.opacity() == pytest.approx(1.0)

    machine.touch_move(180.0, 110.0)
    assert machine.centre == (180.0, 110.0)

    machine.touch_up(180.0, 110.0)
    assert machine.state is SpotlightStateName.LINGERING
    scheduler.advance(1.5)
    assert machine.state is SpotlightStateName.AWAY
    clock.advance(0.20)
    assert machine.opacity() == pytest.approx(0.0)

    # Idle auto-off turns Spotlight completely off after remaining idle window
    scheduler.advance(10.0)
    assert not machine.active
    assert machine.state is SpotlightStateName.OFF


def test_spotlight_escape_ladder_and_command_enablement() -> None:
    bindings = default_bindings()

    # Step 3 of Escape ladder: release pinned spotlight before exiting annotation/stage/show
    ctx_pinned = RoutingContext(
        FocusZone.STAGE,
        annotation_armed=True,
        spotlight_active=True,
        spotlight_pinned=True,
        stage_mode=True,
        show_running=True,
    )
    assert escape_action(ctx_pinned) is EscapeAction.RELEASE_SPOTLIGHT_PIN
    assert route_key(parse_chord("Esc"), ctx_pinned, bindings) == "annot.spotlight_pin"

    # Unpinned Spotlight without armed drawing -> Esc toggles Spotlight off
    ctx_spot_only = RoutingContext(FocusZone.STAGE, spotlight_active=True, show_running=True)
    assert escape_action(ctx_spot_only) is EscapeAction.EXIT_ANNOTATION
    assert route_key(parse_chord("Esc"), ctx_spot_only, bindings) == "annot.spotlight_toggle"

    # F pins/unpins when Spotlight active and not typing in editor
    assert route_key(parse_chord("F"), ctx_spot_only, bindings) == "annot.spotlight_pin"
    assert (
        route_key(
            parse_chord("F"),
            RoutingContext(FocusZone.WORKBENCH, spotlight_active=True, text_input_focused=True),
            bindings,
        )
        is None
    )

    # Tool 4 selects Spotlight when annotation armed
    assert (
        route_key(
            parse_chord("4"),
            RoutingContext(FocusZone.STAGE, annotation_armed=True),
            bindings,
        )
        == "annot.tool_spotlight"
    )

    # Command gating
    assert not enablement_for("annot.spotlight_pin", AppSnapshot()).enabled
    assert enablement_for("annot.spotlight_pin", AppSnapshot(spotlight_active=True)).enabled
    assert enablement_for("annot.spotlight_larger", AppSnapshot(spotlight_active=True)).enabled
