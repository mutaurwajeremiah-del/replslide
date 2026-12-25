"""Lecture Cue Engine domain model (P1-1). Pure, deterministic, Qt-free.

A cue binds a slide (and optionally one build/click step) to a workspace action:
open a file at a line range, restore a checkpoint, switch the Workbench mode, show a
Bottom Panel tab, place the Spotlight, or run a file.

Cues are stored as a ``cues`` array in ``project.pw.json`` (schema v2). Parsing is
lenient: an entry that can't be understood is kept verbatim (so saving never loses
it) and reported as broken instead of raising.
"""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence


class CueKind(str, Enum):
    OPEN_FILE = "open_file"
    RESTORE_CHECKPOINT = "restore_checkpoint"
    WORKBENCH_MODE = "workbench_mode"
    BOTTOM_TAB = "bottom_tab"
    SPOTLIGHT = "spotlight"
    RUN_FILE = "run_file"


WORKBENCH_MODES: tuple[str, ...] = ("code", "notes", "board", "image")
BOTTOM_TABS: tuple[str, ...] = ("terminal", "output", "problems", "benchmark")
SPOTLIGHT_PANES: tuple[str, ...] = ("stage", "workbench")
_MODE_LABELS = {"code": "Code", "notes": "Notes", "board": "Whiteboard", "image": "Image"}
_TAB_LABELS = {"terminal": "Terminal", "output": "Output", "problems": "Problems", "benchmark": "Benchmark"}


class CueFormatError(ValueError):
    """Raised by ``Cue.from_dict`` for an entry that can't be read."""


def _clamp01(value: float) -> float:
    return min(1.0, max(0.0, float(value)))


@dataclass(frozen=True)
class Cue:
    id: str
    slide: int  # 1-based
    kind: CueKind
    build_step: Optional[int] = None  # None = on arrival at the slide (step 0 / no builds)
    label: str = ""
    file: str = ""  # project-relative
    line_start: int = 0  # 1-based; 0 = no line
    line_end: int = 0
    checkpoint_id: str = ""
    checkpoint_label: str = ""
    mode: str = ""
    tab: str = ""
    pane: str = ""
    x: float = 0.5  # spotlight centre, fraction of pane width
    y: float = 0.5
    radius_pct: int = 0  # 0 = keep current radius
    extra: Mapping[str, Any] = field(default_factory=dict, compare=False, repr=False)

    # ------------------------------------------------------------ serialisation

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = dict(self.extra)
        out.update({"id": self.id, "slide": self.slide, "kind": self.kind.value})
        if self.build_step is not None:
            out["build_step"] = self.build_step
        if self.label:
            out["label"] = self.label
        if self.kind in (CueKind.OPEN_FILE, CueKind.RUN_FILE):
            out["file"] = self.file
        if self.kind is CueKind.OPEN_FILE and self.line_start:
            out["line_start"] = self.line_start
            out["line_end"] = max(self.line_start, self.line_end)
        if self.kind is CueKind.RESTORE_CHECKPOINT:
            out["checkpoint_id"] = self.checkpoint_id
            if self.checkpoint_label:
                out["checkpoint_label"] = self.checkpoint_label
        if self.kind is CueKind.WORKBENCH_MODE:
            out["mode"] = self.mode
        if self.kind is CueKind.BOTTOM_TAB:
            out["tab"] = self.tab
        if self.kind is CueKind.SPOTLIGHT:
            out.update({"pane": self.pane, "x": round(self.x, 4), "y": round(self.y, 4)})
            if self.radius_pct:
                out["radius_pct"] = self.radius_pct
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "Cue":
        if not isinstance(raw, Mapping):
            raise CueFormatError("cue is not an object")
        known = {
            "id", "slide", "kind", "build_step", "label", "file", "line_start", "line_end",
            "checkpoint_id", "checkpoint_label", "mode", "tab", "pane", "x", "y", "radius_pct",
        }
        slide = raw.get("slide")
        if not isinstance(slide, int) or isinstance(slide, bool) or slide < 1:
            raise CueFormatError("slide must be a positive integer")
        try:
            kind = CueKind(raw.get("kind"))
        except ValueError as exc:
            raise CueFormatError(f"unknown cue kind {raw.get('kind')!r}") from exc
        step = raw.get("build_step")
        if step is not None and (not isinstance(step, int) or isinstance(step, bool) or step < 0):
            raise CueFormatError("build_step must be a non-negative integer")

        def _int(key: str) -> int:
            v = raw.get(key, 0)
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                return 0
            return int(v) if math.isfinite(v) else 0  # JSON NaN / Infinity are not line numbers

        def _num(key: str, default: float) -> float:
            v = raw.get(key, default)
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                return default
            f = float(v)
            return f if math.isfinite(f) else default

        def _str(key: str) -> str:
            v = raw.get(key, "")
            return v if isinstance(v, str) else ""

        cue_id = _str("id") or uuid.uuid4().hex[:12]
        return cls(
            id=cue_id,
            slide=slide,
            kind=kind,
            build_step=step,
            label=_str("label"),
            file=_str("file"),
            line_start=max(0, _int("line_start")),
            line_end=max(0, _int("line_end")),
            checkpoint_id=_str("checkpoint_id"),
            checkpoint_label=_str("checkpoint_label"),
            mode=_str("mode"),
            tab=_str("tab"),
            pane=_str("pane"),
            x=_clamp01(_num("x", 0.5)),
            y=_clamp01(_num("y", 0.5)),
            radius_pct=max(0, _int("radius_pct")),
            extra={k: v for k, v in raw.items() if k not in known},
        )

    # ------------------------------------------------------------ presentation

    def position_text(self) -> str:
        return f"Slide {self.slide}" + (f", step {self.build_step}" if self.build_step else "")

    def describe(self) -> str:
        """Short action text for pills and lists, e.g. ``open main.c:9``."""
        if self.label:
            return self.label
        name = self.file.replace("\\", "/").rsplit("/", 1)[-1]
        if self.kind is CueKind.OPEN_FILE:
            if self.line_start and self.line_end > self.line_start:
                return f"open {name}:{self.line_start}-{self.line_end}"
            return f"open {name}:{self.line_start}" if self.line_start else f"open {name}"
        if self.kind is CueKind.RUN_FILE:
            return f"run {name}"
        if self.kind is CueKind.RESTORE_CHECKPOINT:
            return f"restore checkpoint '{self.checkpoint_label or self.checkpoint_id}'"
        if self.kind is CueKind.WORKBENCH_MODE:
            return f"switch to {_MODE_LABELS.get(self.mode, self.mode)}"
        if self.kind is CueKind.BOTTOM_TAB:
            return f"show {_TAB_LABELS.get(self.tab, self.tab)}"
        return f"spotlight on {'Stage' if self.pane == 'stage' else 'Workbench'}"


def new_cue_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass(frozen=True)
class RawCue:
    """An unreadable entry, kept verbatim so saving never drops it."""

    index: int
    raw: Any
    error: str


def parse_cues(raw_list: Any) -> tuple[list[Cue], list[RawCue]]:
    """Leniently parse the manifest ``cues`` array (never raises)."""
    if not isinstance(raw_list, list):
        return [], ([] if raw_list in (None, []) else [RawCue(0, raw_list, "cues is not a list")])
    cues: list[Cue] = []
    bad: list[RawCue] = []
    seen: set[str] = set()
    for i, raw in enumerate(raw_list):
        try:
            cue = Cue.from_dict(raw)
        except CueFormatError as exc:
            bad.append(RawCue(i, raw, str(exc)))
            continue
        if cue.id in seen:  # duplicate ids would make edit/delete ambiguous
            cue = replace(cue, id=new_cue_id())
        seen.add(cue.id)
        cues.append(cue)
    return cues, bad


def serialise_cues(cues: Sequence[Cue], bad: Sequence[RawCue] = ()) -> list[Any]:
    return [c.to_dict() for c in cues] + [b.raw for b in bad]


def cues_for_position(cues: Iterable[Cue], slide: int, step: Optional[int]) -> list[Cue]:
    """Cues that match a show position, in list order.

    Slide-level cues (``build_step is None``) match on arrival (step 0, or unknown in
    static backends). A step cue matches only that build step of that slide.
    """
    if slide < 1:
        return []
    step_now = step or 0
    out: list[Cue] = []
    for cue in cues:
        if cue.slide != slide:
            continue
        if cue.build_step is None or cue.build_step == 0:
            if step_now == 0:
                out.append(cue)
        elif cue.build_step == step_now:
            out.append(cue)
    return out


def broken_reason(
    cue: Cue,
    *,
    file_exists: Callable[[str], bool],
    checkpoint_exists: Callable[[str], bool],
    slide_count: int = 0,
) -> Optional[str]:
    """Why a cue can't be applied right now, or None when it's fine."""
    if slide_count and cue.slide > slide_count:
        return f"the deck has only {slide_count} slides"
    if cue.kind in (CueKind.OPEN_FILE, CueKind.RUN_FILE):
        if not cue.file:
            return "no file is chosen"
        if not file_exists(cue.file):
            return f"{cue.file} is missing"
    if cue.kind is CueKind.RESTORE_CHECKPOINT and not checkpoint_exists(cue.checkpoint_id):
        return "the checkpoint was deleted"
    if cue.kind is CueKind.WORKBENCH_MODE and cue.mode not in WORKBENCH_MODES:
        return f"unknown mode '{cue.mode}'"
    if cue.kind is CueKind.BOTTOM_TAB and cue.tab not in BOTTOM_TABS:
        return f"unknown tab '{cue.tab}'"
    if cue.kind is CueKind.SPOTLIGHT and cue.pane not in SPOTLIGHT_PANES:
        return f"unknown pane '{cue.pane}'"
    return None
