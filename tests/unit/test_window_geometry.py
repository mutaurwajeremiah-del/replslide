from __future__ import annotations

import pytest

from contracts.testing import FakeClock, FakeScheduler
from infrastructure.powerpoint.window_geometry import (
    LeadingTrailingThrottle,
    Rect,
    ScreenInfo,
    aligned_target_rect,
    choose_stage_screen,
    clamp_onscreen,
    logical_to_physical,
    physical_to_logical,
    stage_screen_lost_message,
)


@pytest.mark.parametrize(
    ("dpr", "rect", "expected"),
    [
        (1.0, Rect(-10, 20, 100, 50), Rect(-10, 20, 100, 50)),
        (1.25, Rect(-10, 10, 101, 51), Rect(-12, 13, 126, 64)),
        (1.5, Rect(-11, 11, 101, 51), Rect(-16, 17, 152, 77)),
        (2.0, Rect(-5, 7, 40, 30), Rect(-10, 14, 80, 60)),
    ],
)
def test_dpi_rounding_including_negative_origins(dpr: float, rect: Rect, expected: Rect) -> None:
    phys = logical_to_physical(rect, dpr)
    assert phys == expected
    assert aligned_target_rect(rect, dpr) == expected
    back = physical_to_logical(expected, dpr)
    assert abs(back.x - rect.x) <= 1
    assert abs(back.w - rect.w) <= 1


def test_clamp_onscreen_offscreen_partial_and_oversize() -> None:
    primary = ScreenInfo(
        name="DISPLAY1",
        geometry=Rect(0, 0, 1920, 1080),
        available=Rect(0, 0, 1920, 1040),
        dpr=1.0,
        dpi=96.0,
        is_primary=True,
    )

    offscreen = Rect(4000, 3000, 800, 600)
    clamped = clamp_onscreen(offscreen, [primary])
    assert clamped == Rect(1120, 440, 800, 600)

    partly_on = Rect(-700, 100, 800, 600)
    assert clamp_onscreen(partly_on, [primary], min_visible=64) == partly_on

    barely_on = Rect(-750, 100, 800, 600)
    clamped_barely = clamp_onscreen(barely_on, [primary], min_visible=64)
    assert clamped_barely == Rect(0, 100, 800, 600)

    oversize = Rect(-5000, -5000, 2500, 1500)
    clamped_big = clamp_onscreen(oversize, [primary])
    assert clamped_big == Rect(0, 0, 1920, 1040)


def test_choose_stage_screen_saved_removed_and_mirrored() -> None:
    primary = ScreenInfo("HDMI-1", Rect(0, 0, 1920, 1080), Rect(0, 0, 1920, 1040), 1.0, 96.0, True)
    ext_a = ScreenInfo("DP-1", Rect(1920, 0, 1920, 1080), Rect(1920, 0, 1920, 1080), 1.0, 96.0, False)
    ext_b = ScreenInfo("DP-2", Rect(3840, 0, 1280, 720), Rect(3840, 0, 1280, 720), 1.0, 96.0, False)

    assert (
        choose_stage_screen(
            [primary, ext_a, ext_b],
            saved_name="DP-2",
            saved_geometry=Rect(3900, 10, 400, 300),
            prefer_external=True,
        )
        == ext_b
    )
    # Saved screen was removed -> falls back to first external.
    assert (
        choose_stage_screen(
            [primary, ext_a],
            saved_name="DP-2",
            saved_geometry=Rect(3900, 10, 400, 300),
            prefer_external=True,
        )
        == ext_a
    )
    # Mirrored displays share identical geometry -> primary.
    mirrored = ScreenInfo("PROJ", Rect(0, 0, 1920, 1080), Rect(0, 0, 1920, 1040), 1.0, 96.0, False)
    assert (
        choose_stage_screen(
            [primary, mirrored],
            saved_name="PROJ",
            saved_geometry=Rect(0, 0, 1920, 1080),
            prefer_external=True,
        )
        == primary
    )
    assert (
        choose_stage_screen(
            [primary, ext_a],
            saved_name="DP-1",
            saved_geometry=None,
            prefer_external=False,
        )
        == primary
    )
    assert stage_screen_lost_message() == "External display disconnected. The stage moved to this screen."


def test_leading_trailing_throttle_burst_flush_and_cancel() -> None:
    clock = FakeClock(start_monotonic=10.0)
    scheduler = FakeScheduler(clock)
    latest_value = {"v": 0}
    applied: list[int] = []

    throttle = LeadingTrailingThrottle(
        lambda: applied.append(latest_value["v"]),
        scheduler,
        clock,
        interval_s=1 / 30,
    )

    for i in range(1, 101):
        latest_value["v"] = i
        throttle.request()

    assert applied == [1]
    assert scheduler.pending() == 1

    scheduler.advance(1 / 30)
    assert applied == [1, 100]
    assert scheduler.pending() == 0

    latest_value["v"] = 101
    throttle.request()
    assert applied == [1, 100, 101]

    latest_value["v"] = 102
    throttle.request()
    assert scheduler.pending() == 1
    throttle.flush()
    assert applied == [1, 100, 101, 102]
    assert scheduler.pending() == 0

    latest_value["v"] = 103
    throttle.request()
    assert scheduler.pending() == 1
    throttle.cancel()
    scheduler.advance(1.0)
    assert applied == [1, 100, 101, 102]
