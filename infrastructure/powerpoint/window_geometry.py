from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from contracts.errors import ValidationError
from contracts.ports import Clock, Scheduler, TimerHandle


def _round_half_up(value: float) -> int:
    return math.floor(value + 0.5)


@dataclass(frozen=True)
class Rect:
    """Axis-aligned integer rectangle defined by top-left origin and size."""

    x: int
    y: int
    w: int
    h: int

    @property
    def right(self) -> int:
        """Return the exclusive right edge coordinate."""
        return self.x + self.w

    @property
    def bottom(self) -> int:
        """Return the exclusive bottom edge coordinate."""
        return self.y + self.h

    def intersects(self, other: "Rect") -> bool:
        """Return True when this rectangle overlaps other with positive area."""
        return self.intersection_area(other) > 0

    def contains_point(self, px: int, py: int) -> bool:
        """Return True when (px, py) lies inside this half-open rectangle."""
        return self.x <= px < self.right and self.y <= py < self.bottom

    def intersection_area(self, other: "Rect") -> int:
        """Return the overlapping pixel area between this rectangle and other."""
        iw = max(0, min(self.right, other.right) - max(self.x, other.x))
        ih = max(0, min(self.bottom, other.bottom) - max(self.y, other.y))
        return iw * ih


@dataclass(frozen=True)
class ScreenInfo:
    """Logical display geometry, available work area, and scale metadata."""

    name: str
    geometry: Rect
    available: Rect
    dpr: float
    dpi: float
    is_primary: bool


def logical_to_physical(rect: Rect, dpr: float) -> Rect:
    """Convert a logical-coordinate rectangle to physical pixels using round-half-up."""
    if dpr <= 0:
        raise ValidationError("INVALID_DPR", "Display scale factor must be positive.")
    return Rect(
        x=_round_half_up(rect.x * dpr),
        y=_round_half_up(rect.y * dpr),
        w=_round_half_up(rect.w * dpr),
        h=_round_half_up(rect.h * dpr),
    )


def physical_to_logical(rect: Rect, dpr: float) -> Rect:
    """Convert a physical-pixel rectangle to logical coordinates using round-half-up."""
    if dpr <= 0:
        raise ValidationError("INVALID_DPR", "Display scale factor must be positive.")
    return Rect(
        x=_round_half_up(rect.x / dpr),
        y=_round_half_up(rect.y / dpr),
        w=_round_half_up(rect.w / dpr),
        h=_round_half_up(rect.h / dpr),
    )


def aligned_target_rect(host_content_rect_global_logical: Rect, dpr: float) -> Rect:
    """Map the host content rect to physical pixels suitable for Win32 SetWindowPos."""
    # Win32 SetWindowPos operates in physical pixels on per-monitor DPI-aware hosts.
    return logical_to_physical(host_content_rect_global_logical, dpr)


def clamp_onscreen(
    rect: Rect, screens: Sequence[ScreenInfo], *, min_visible: int = 64
) -> Rect:
    """Ensure rect has at least min_visible pixels on-screen in both axes."""
    if not screens:
        return rect

    best_screen = max(screens, key=lambda s: rect.intersection_area(s.available))
    iw = max(0, min(rect.right, best_screen.available.right) - max(rect.x, best_screen.available.x))
    ih = max(
        0, min(rect.bottom, best_screen.available.bottom) - max(rect.y, best_screen.available.y)
    )
    req_w = min(min_visible, max(1, rect.w))
    req_h = min(min_visible, max(1, rect.h))
    if iw >= req_w and ih >= req_h:
        return rect

    primary = next((s for s in screens if s.is_primary), screens[0])
    avail = primary.available
    new_w = min(rect.w, avail.w)
    new_h = min(rect.h, avail.h)
    new_x = max(avail.x, min(rect.x, avail.right - new_w))
    new_y = max(avail.y, min(rect.y, avail.bottom - new_h))
    return Rect(x=new_x, y=new_y, w=new_w, h=new_h)


def choose_stage_screen(
    screens: Sequence[ScreenInfo],
    *,
    saved_name: Optional[str],
    saved_geometry: Optional[Rect],
    prefer_external: bool,
) -> ScreenInfo:
    """Select the display for the presentation stage, falling back to primary safely."""
    if not screens:
        raise ValidationError("NO_SCREENS", "No displays are available.")

    primary = next((s for s in screens if s.is_primary), screens[0])
    if not prefer_external or len(screens) == 1:
        return primary

    # Mirrored displays share identical geometries; treat them as a single primary screen.
    if len({s.geometry for s in screens}) == 1:
        return primary

    externals = [s for s in screens if not s.is_primary and s.geometry != primary.geometry]
    if not externals:
        return primary

    if saved_name is not None:
        for ext in externals:
            if ext.name == saved_name:
                if saved_geometry is None or ext.geometry.intersects(saved_geometry):
                    return ext
    return externals[0]


def stage_screen_lost_message() -> str:
    """Return the user-facing notice when an external stage display disconnects."""
    return "External display disconnected. The stage moved to this screen."


class LeadingTrailingThrottle:
    """Coalescing ~30 Hz throttle that fires on the leading edge and once on the trailing edge."""

    def __init__(
        self,
        fn: Callable[[], None],
        scheduler: Scheduler,
        clock: Clock,
        *,
        interval_s: float = 1 / 30,
    ) -> None:
        """Initialize the throttle with callback, injected scheduler, clock, and interval."""
        if interval_s <= 0:
            raise ValidationError("INVALID_INTERVAL", "Throttle interval must be positive.")
        self._fn = fn
        self._scheduler = scheduler
        self._clock = clock
        self._interval_s = float(interval_s)
        self._last_run: Optional[float] = None
        self._pending_handle: Optional[TimerHandle] = None

    def request(self) -> None:
        """Run fn immediately if the interval elapsed, else schedule one coalesced trailing call."""
        now = self._clock.monotonic()
        elapsed = None if self._last_run is None else now - self._last_run
        interval_elapsed = elapsed is not None and (
            elapsed >= self._interval_s
            or math.isclose(elapsed, self._interval_s, rel_tol=1e-12, abs_tol=1e-12)
        )
        if self._last_run is None or interval_elapsed:
            if self._pending_handle is not None:
                self._pending_handle.cancel()
                self._pending_handle = None
            self._last_run = now
            self._fn()
            return

        if self._pending_handle is None:
            remaining = max(0.0, self._interval_s - (now - self._last_run))
            self._pending_handle = self._scheduler.call_later(remaining, self._trailing)

    def _trailing(self) -> None:
        self._pending_handle = None
        self._fn()

    def flush(self) -> None:
        """Run any pending trailing call immediately."""
        if self._pending_handle is not None:
            self._pending_handle.cancel()
            self._pending_handle = None
            self._last_run = self._clock.monotonic()
            self._fn()

    def cancel(self) -> None:
        """Cancel any pending trailing call without invoking fn."""
        if self._pending_handle is not None:
            self._pending_handle.cancel()
            self._pending_handle = None
