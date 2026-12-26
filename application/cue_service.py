"""Lecture Cue Engine service (P1-1). Qt-free.

Watches the show position (slide + build step) from ``PresentationViewState`` and, when a
cue matches, either offers it (Prompt mode, the default), applies it straight away
(Auto-Sync, with Undo) or does nothing (Off). Applying is delegated to a ``CueApplier``
supplied by the UI so this module stays free of Qt and widgets.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any, Callable, Optional, Protocol, Sequence

from domain.cues import (
    Cue,
    RawCue,
    broken_reason,
    cues_for_position,
    new_cue_id,
    parse_cues,
    serialise_cues,
)

logger = logging.getLogger(__name__)


class CueMode(str, Enum):
    PROMPT = "prompt"
    AUTO = "auto"
    OFF = "off"

    @classmethod
    def parse(cls, value: object) -> "CueMode":
        try:
            return cls(str(value))
        except ValueError:
            return cls.PROMPT


class CueApplier(Protocol):
    """Implemented by the UI. ``snapshot``/``restore`` back Auto-Sync Undo."""

    def apply_cue(self, cue: Cue) -> None: ...

    def snapshot(self) -> Any: ...

    def restore(self, snapshot: Any) -> None: ...


@dataclass(frozen=True)
class CueOffer:
    slide: int
    step: Optional[int]
    cues: tuple[Cue, ...]  # applicable, in list order
    broken: tuple[tuple[Cue, str], ...] = ()

    @property
    def text(self) -> str:
        """Pill text, e.g. ``Slide 4 cue: open main.c:9`` or ``… (+1 more)``."""
        where = f"Slide {self.slide}" + (f" · build {self.step}" if self.step else "")
        if not self.cues:
            cue, why = self.broken[0]
            return f"{where} cue broken: {cue.describe()} ({why})"
        more = len(self.cues) - 1
        suffix = f" (+{more} more)" if more > 0 else ""
        return f"{where} cue: {self.cues[0].describe()}{suffix}"


@dataclass(frozen=True)
class CueRow:
    cue: Cue
    broken: Optional[str] = None


@dataclass(frozen=True)
class CueViewState:
    mode: CueMode = CueMode.PROMPT
    offer: Optional[CueOffer] = None
    can_undo: bool = False
    rows: tuple[CueRow, ...] = ()
    unreadable: int = 0  # entries kept verbatim because they couldn't be parsed
    last_applied: str = ""


class CueService:
    def __init__(
        self,
        *,
        load: Callable[[], Any],
        save: Callable[[list[Any]], None],
        file_exists: Callable[[str], bool],
        checkpoint_exists: Callable[[str], bool],
        mode: Callable[[], object],
        publish: Callable[[CueViewState], None] = lambda _s: None,
        slide_count: Callable[[], int] = lambda: 0,
        defer: Callable[[Callable[[], None]], None] = lambda fn: fn(),
        position: Callable[[], Optional[tuple[int, Optional[int], bool]]] = lambda: None,
    ) -> None:
        self._load = load
        self._save = save
        self._file_exists = file_exists
        self._checkpoint_exists = checkpoint_exists
        self._mode = mode
        self._publish_cb = publish
        self._slide_count = slide_count
        # Auto-Sync applies on the next event-loop turn so slide-change handlers (which
        # e.g. release a pinned Spotlight) run first and never undo what a cue did.
        self._defer = defer
        self._position = position
        self._applier: Optional[CueApplier] = None
        self._cues: list[Cue] = []
        self._bad: list[RawCue] = []
        self._offer: Optional[CueOffer] = None
        self._undo: Optional[Any] = None
        self._last_key: Optional[tuple[int, int]] = None
        self._last_running = False
        self._last_applied = ""
        self.reload()

    # ------------------------------------------------------------------ setup

    def set_applier(self, applier: Optional[CueApplier]) -> None:
        self._applier = applier

    @property
    def mode(self) -> CueMode:
        return CueMode.parse(self._mode())

    def reload(self) -> None:
        """Re-read cues from the project (call after a project opens or closes)."""
        try:
            self._cues, self._bad = parse_cues(self._load())
        except Exception as exc:  # never let a bad manifest entry break the app
            logger.warning("Could not read cues: %s", exc)
            self._cues, self._bad = [], []
        self._offer = None
        self._undo = None
        self._last_key = None
        self._last_running = False
        # Seed with where the show is now, so the next real move fires but the current
        # (resumed) slide doesn't.
        try:
            pos = self._position()
        except Exception:
            pos = None
        if pos is not None and pos[0] > 0:
            self._last_key = (int(pos[0]), int(pos[1] or 0))
            self._last_running = bool(pos[2])
        self._publish()

    # ------------------------------------------------------------------ list editing

    @property
    def cues(self) -> tuple[Cue, ...]:
        return tuple(self._cues)

    def broken_reason(self, cue: Cue) -> Optional[str]:
        try:
            return broken_reason(
                cue,
                file_exists=self._file_exists,
                checkpoint_exists=self._checkpoint_exists,
                slide_count=self._slide_count(),
            )
        except Exception as exc:  # defensive: a missing project root etc.
            return f"can't check ({exc})"

    def rows(self) -> tuple[CueRow, ...]:
        return tuple(CueRow(c, self.broken_reason(c)) for c in self._cues)

    def add(self, cue: Cue) -> Cue:
        if not cue.id or any(c.id == cue.id for c in self._cues):
            cue = replace(cue, id=new_cue_id())
        self._cues.append(cue)
        self._persist()
        return cue

    def update(self, cue: Cue) -> None:
        for i, existing in enumerate(self._cues):
            if existing.id == cue.id:
                self._cues[i] = cue
                if self._offer is not None and any(c.id == cue.id for c in self._offer.cues + tuple(b[0] for b in self._offer.broken)):
                    self._set_offer(None)  # the pill must not apply the old version of this cue
                self._persist()
                return
        raise KeyError(cue.id)

    def remove(self, cue_id: str) -> bool:
        before = len(self._cues)
        self._cues = [c for c in self._cues if c.id != cue_id]
        if len(self._cues) != before:
            if self._offer is not None and any(
                    c.id == cue_id for c in self._offer.cues + tuple(b[0] for b in self._offer.broken)):
                self._set_offer(None)
            self._persist()
            return True
        return False

    def move(self, cue_id: str, delta: int) -> bool:
        idx = next((i for i, c in enumerate(self._cues) if c.id == cue_id), -1)
        if idx < 0:
            return False
        new = max(0, min(len(self._cues) - 1, idx + delta))
        if new == idx:
            return False
        cue = self._cues.pop(idx)
        self._cues.insert(new, cue)
        self._persist()
        return True

    def _persist(self) -> None:
        try:
            self._save(serialise_cues(self._cues, self._bad))
        except Exception as exc:
            logger.warning("Could not save cues: %s", exc)
        self._publish()

    # ------------------------------------------------------------------ show position

    def observe(self, slide: int, step: Optional[int], *, running: bool) -> Optional[CueOffer]:
        """Feed every presentation update. Fires only when the position changes, or when a
        show starts. The first sighting after a deck opens is only recorded, so opening a
        project never springs a cue on the lecturer."""
        key = (int(slide or 0), int(step or 0))
        started = running and not self._last_running
        first = self._last_key is None
        changed = key != self._last_key
        self._last_key = key
        self._last_running = running
        if not (started or (changed and not first)):
            return None
        return self._arrive(key[0], step)

    def _arrive(self, slide: int, step: Optional[int]) -> Optional[CueOffer]:
        mode = self.mode
        if mode is CueMode.OFF:
            self._set_offer(None)
            return None
        matches = cues_for_position(self._cues, slide, step)
        if not matches:
            self._set_offer(None)
            return None
        ok: list[Cue] = []
        broken: list[tuple[Cue, str]] = []
        for cue in matches:
            why = self.broken_reason(cue)
            (broken.append((cue, why)) if why else ok.append(cue))
        offer = CueOffer(slide, step, tuple(ok), tuple(broken))
        if mode is CueMode.AUTO and ok:
            self._offer = offer
            self._defer(lambda o=offer: self._apply_if_current(o))
            return offer
        self._set_offer(offer)
        return offer

    def _set_offer(self, offer: Optional[CueOffer]) -> None:
        if offer != self._offer:
            self._offer = offer
            self._publish()

    # ------------------------------------------------------------------ actions

    @property
    def pending(self) -> Optional[CueOffer]:
        return self._offer

    def _apply_if_current(self, offer: CueOffer) -> None:
        if self._offer is offer:
            self.apply_pending()

    def apply_pending(self) -> bool:
        offer = self._offer
        if offer is None or not offer.cues or not self._apply(offer.cues):
            return False
        self._offer = None
        self._publish()
        return bool(self._last_applied)

    def apply_one(self, cue_id: str) -> bool:
        """Apply one cue the teacher pressed, wherever the show is now."""
        cue = next((c for c in self._cues if c.id == cue_id), None)
        if cue is None or self.broken_reason(cue) or not self._apply((cue,)):
            return False
        self._publish()
        return bool(self._last_applied)

    def _apply(self, cues: Sequence[Cue]) -> bool:
        if self._applier is None:
            return False
        try:
            self._undo = self._applier.snapshot()
        except Exception as exc:
            logger.debug("Cue snapshot failed: %s", exc)
            self._undo = None
        applied = []
        for cue in cues:
            try:
                self._applier.apply_cue(cue)
                applied.append(cue.describe())
            except Exception as exc:  # one failing cue must not block the rest
                logger.warning("Cue %s failed: %s", cue.id, exc)
        self._last_applied = ", ".join(applied)
        return True

    def dismiss_pending(self) -> bool:
        if self._offer is None:
            return False
        self._offer = None
        self._publish()
        return True

    def undo_last(self) -> bool:
        if self._undo is None or self._applier is None:
            return False
        snap, self._undo = self._undo, None
        try:
            self._applier.restore(snap)
        except Exception as exc:
            logger.warning("Cue undo failed: %s", exc)
            self._publish()
            return False
        self._last_applied = ""
        self._publish()
        return True

    # ------------------------------------------------------------------ state

    def view_state(self) -> CueViewState:
        return CueViewState(
            mode=self.mode,
            offer=self._offer,
            can_undo=self._undo is not None,
            rows=self.rows(),
            unreadable=len(self._bad),
            last_applied=self._last_applied,
        )

    def _publish(self) -> None:
        try:
            self._publish_cb(self.view_state())
        except Exception as exc:
            logger.debug("Cue publish failed: %s", exc)


def match_text(cues: Sequence[Cue]) -> str:
    return ", ".join(c.describe() for c in cues)
