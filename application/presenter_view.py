"""Dual-display Presenter Command Center logic (P1-2). Qt-free.

Everything the laptop-side presenter window shows is computed here from
``PresentationViewState`` + the lecturer's Notes, so it is testable without screens.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Sequence, Union

from contracts.view_states import PresentationViewState, SlideSummary, TimerState

AMBER_AT_S = 5 * 60.0
RED_AT_S = 60.0


class PacingLevel(str, Enum):
    NONE = "none"  # no target length set
    OK = "ok"
    AMBER = "amber"
    RED = "red"


@dataclass(frozen=True)
class Pacing:
    elapsed_s: float
    remaining_s: Optional[float]
    fraction: float  # 0..1 of the target used; 0 when no target
    level: PacingLevel


def pacing(timer: TimerState) -> Pacing:
    """Amber at 5 min left, red at 1 min left (and when over time)."""
    elapsed = max(0.0, float(timer.elapsed_s))
    target = timer.target_s
    if not target or target <= 0:
        return Pacing(elapsed, None, 0.0, PacingLevel.NONE)
    remaining = target - elapsed
    if remaining <= RED_AT_S:
        level = PacingLevel.RED
    elif remaining <= AMBER_AT_S:
        level = PacingLevel.AMBER
    else:
        level = PacingLevel.OK
    return Pacing(elapsed, remaining, min(1.0, elapsed / target), level)


@dataclass(frozen=True)
class SlidePeek:
    slide: int
    step: Optional[int]
    title: str
    thumbnail_path: str
    caption: str  # e.g. "Slide 4 · build 2 of 3"


def _summary(st: PresentationViewState, index: int) -> Optional[SlideSummary]:
    return next((s for s in st.slides if s.index == index), None)


def _visible_after(st: PresentationViewState, index: int) -> Optional[int]:
    for s in sorted(st.slides, key=lambda x: x.index):
        if s.index > index and not s.hidden:
            return s.index
    if not st.slides and index < st.slide_count:
        return index + 1
    return None


def slide_picture_peek(st: PresentationViewState) -> Optional[SlidePeek]:
    """The current slide's exported picture. Not what the projector shows (it may show code
    or a board): the Presenter View uses it only as the labelled fallback when the live
    PowerPoint window can't be captured, and for the slide strip."""
    if st.slide_index <= 0:
        return None
    s = _summary(st, st.slide_index)
    caption = f"Slide {st.slide_index} of {st.slide_count}"
    if st.step_count:
        caption += f" · build {st.step_index or 0} of {st.step_count}"
    return SlidePeek(st.slide_index, st.step_index, s.title if s else "", s.thumbnail_path if s else "", caption)


def next_peek(st: PresentationViewState) -> Optional[SlidePeek]:
    """What Next will show: the next build on this slide, else the next visible slide."""
    if st.slide_index <= 0:
        return None
    cur = _summary(st, st.slide_index)
    if st.step_count and (st.step_index or 0) < st.step_count:
        nxt = (st.step_index or 0) + 1
        return SlidePeek(
            st.slide_index, nxt, cur.title if cur else "", cur.thumbnail_path if cur else "",
            f"Next: build {nxt} of {st.step_count}",
        )
    idx = _visible_after(st, st.slide_index)
    if idx is None:
        return SlidePeek(0, None, "", "", "End of show")
    s = _summary(st, idx)
    return SlidePeek(idx, None, s.title if s else "", s.thumbnail_path if s else "", f"Next: slide {idx}")


_SECTION_RE = re.compile(r"^#{1,3}\s*slide\s+(\d+)\b.*$", re.IGNORECASE | re.MULTILINE)


def slide_section(markdown: str, slide: int) -> Optional[str]:
    """Text under a ``## Slide N`` heading (up to the next slide heading), or None."""
    if not markdown or slide <= 0:
        return None
    heads = list(_SECTION_RE.finditer(markdown))
    for i, m in enumerate(heads):
        if int(m.group(1)) == slide:
            end = heads[i + 1].start() if i + 1 < len(heads) else len(markdown)
            return markdown[m.end():end].strip()
    return None


def private_notes(notes_markdown: str, st: PresentationViewState) -> str:
    """Notes for this slide: the ``## Slide N`` section of the Notes pane if there is one,
    otherwise the deck's own speaker notes."""
    section = slide_section(notes_markdown, st.slide_index)
    if section:
        return section
    return st.current_notes.strip()


# ---------------------------------------------------------------- v2.1 console rules

def badge_for(chosen_source: object) -> str:
    """"following" when the projector follows the lecturer (Follow me), else "fixed"."""
    from application.projector_layout import FOLLOW, normalize_source

    return "following" if normalize_source(chosen_source) == FOLLOW else "fixed"


def parse_slide_jump(typed: str, slide_count: int) -> Optional[int]:
    """Digits typed in the Presenter View, then Enter: the slide to go to (PowerPoint
    behaviour), or None when the number is not a slide of this deck."""
    text = (typed or "").strip()
    if not text.isdigit() or len(text) > 4:
        return None
    n = int(text)
    return n if 1 <= n <= max(0, int(slide_count)) else None


@dataclass(frozen=True)
class TimerReadout:
    elapsed: str
    remaining: Optional[str]  # None: no target, so no remaining time and no schedule label
    target: Optional[str]
    over: bool


def timer_readout(timer: TimerState) -> TimerReadout:
    from application.presenter_timer import format_clock

    p = pacing(timer)
    if p.remaining_s is None:
        return TimerReadout(format_clock(p.elapsed_s), None, None, False)
    return TimerReadout(
        format_clock(p.elapsed_s),
        format_clock(abs(p.remaining_s)),
        format_clock(float(timer.target_s or 0)),
        p.remaining_s < 0,
    )


@dataclass(frozen=True)
class ShowSnapshot:
    """What the room was looking at when the projector dropped, restored when it returns."""

    source: str  # the "Students see" setting (may be follow)
    mode: str  # the "My screen" choice
    slide: int
    step: int


# ---------------------------------------------------------------- screens

@dataclass(frozen=True)
class ScreenInfo:
    name: str
    is_primary: bool
    geometry: tuple[int, int, int, int]


def choose_presenter_screen(
    screens: Sequence[ScreenInfo], stage_screen: Optional[Union[str, ScreenInfo]]
) -> Optional[ScreenInfo]:
    """The laptop screen for the presenter window, or None on a single display (or when
    Stage Mode isn't on a separate screen). Prefers the primary screen.

    ``stage_screen`` is the screen Stage Mode is on: a ``ScreenInfo`` (matched by position, so
    two monitors that both call themselves "Generic PnP Monitor" are still told apart) or a
    screen name. When a name matches several screens the Stage is taken to be on the
    non-primary one, so the presenter window goes to the primary (laptop) screen."""
    if len(screens) < 2 or stage_screen is None:
        return None
    if isinstance(stage_screen, ScreenInfo):
        stage = [s for s in screens if s.geometry == stage_screen.geometry]
    else:
        stage = [s for s in screens if s.name == stage_screen]
    if not stage:  # stage screen unknown (unplugged)
        return None
    if len(stage) == 1:
        others = [s for s in screens if s is not stage[0]]
    else:
        others = [s for s in screens if s.is_primary] or [s for s in screens if s is not stage[-1]]
    return next((s for s in others if s.is_primary), others[0] if others else None)
