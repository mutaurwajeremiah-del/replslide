"""What the projector (ReplSlide Stage) shows, and how its screen is split.

Pure rules, no Qt: the UI asks which source is active and which regions it needs.

* ``slides`` region: the slide canvas. With live PowerPoint the windowed slide show is
  placed exactly over it, so animations and video still play while the app drives the show.
* ``mirror`` region: a live copy of a workbench surface (code, output, whiteboard, image),
  annotations and Spotlight included, because those are drawn on the surface itself.
  "Output" alone is redrawn at projector size (program output and the @viz animation).

Speaker notes are never a projector source: they are private to the presenter.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from contracts.enums import FocusZone, WorkbenchMode

FOLLOW = "follow"

# Order of the "Projector shows" menu and of the Next View cycle.
PROJECTOR_SOURCES: Tuple[str, ...] = (
    FOLLOW,
    "slides",
    "code",
    "code_output",
    "output",
    "whiteboard",
    "image",
    "slides_code",
    "slides_whiteboard",
)

SOURCE_LABELS = {
    FOLLOW: "Follow me",
    "slides": "Slides",
    "code": "Code",
    "code_output": "Code and output",
    "output": "Output",
    "whiteboard": "Whiteboard",
    "image": "Picture",
    "slides_code": "Slides and code",
    "slides_whiteboard": "Slides and whiteboard",
}

# Mirror surfaces the UI knows how to copy.
MIRROR_CODE = "code"
MIRROR_CODE_OUTPUT = "code_output"
MIRROR_OUTPUT = "output"  # drawn at projector size by its own view, not copied as pixels
MIRROR_WHITEBOARD = "whiteboard"
MIRROR_IMAGE = "image"


@dataclass(frozen=True)
class ProjectorLayout:
    """Regions of the projector screen, left to right."""

    source: str  # the concrete source (never "follow")
    slides: bool  # a slide canvas is shown
    mirror: Optional[str]  # which workbench surface is mirrored, if any

    @property
    def split(self) -> bool:
        return self.slides and self.mirror is not None


def normalize_source(value: object) -> str:
    text = str(value or "").strip().lower()
    return text if text in PROJECTOR_SOURCES else FOLLOW


def next_source(current: object) -> str:
    cur = normalize_source(current)
    idx = PROJECTOR_SOURCES.index(cur)
    return PROJECTOR_SOURCES[(idx + 1) % len(PROJECTOR_SOURCES)]


def follow_source(
    zone: Optional[FocusZone],
    workbench_mode: WorkbenchMode,
    *,
    has_slides: bool,
) -> str:
    """Follow me: project whatever the presenter is working in right now."""
    if zone is FocusZone.BOTTOM_PANEL:
        return "code_output"
    if zone is FocusZone.WORKBENCH:
        if workbench_mode is WorkbenchMode.CODE:
            return "code"
        if workbench_mode is WorkbenchMode.BOARD:
            return "whiteboard"
        if workbench_mode is WorkbenchMode.IMAGE:
            return "image"
        # Notes are private: fall through to the slides (or code with no deck).
    if has_slides:
        return "slides"
    return "code"


def resolve_layout(
    setting: object,
    *,
    zone: Optional[FocusZone],
    workbench_mode: WorkbenchMode,
    has_slides: bool,
) -> ProjectorLayout:
    """Turn the chosen source (or Follow me) into concrete projector regions."""
    source = normalize_source(setting)
    if source == FOLLOW:
        source = follow_source(zone, workbench_mode, has_slides=has_slides)
    if not has_slides and source.startswith("slides"):
        # No deck: show the other half alone rather than an empty slide frame.
        source = {"slides": "code", "slides_code": "code", "slides_whiteboard": "whiteboard"}[source]
    mirror = {
        "slides": None,
        "code": MIRROR_CODE,
        "code_output": MIRROR_CODE_OUTPUT,
        "output": MIRROR_OUTPUT,
        "whiteboard": MIRROR_WHITEBOARD,
        "image": MIRROR_IMAGE,
        "slides_code": MIRROR_CODE,
        "slides_whiteboard": MIRROR_WHITEBOARD,
    }[source]
    return ProjectorLayout(source=source, slides=source.startswith("slides"), mirror=mirror)
