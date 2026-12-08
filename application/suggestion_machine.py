from __future__ import annotations

# NOTE: Single deterministic state machine governing Tab request, Tab accept, and Escape dismissal.
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from domain.suggestion import Suggestion
from infrastructure.analysis.completion_engine import (
    CompletionEngine,
    build_context,
)


@dataclass(frozen=True)
class SuggestionToken:
    """Validation token binding a shown suggestion to an exact editor and reference state."""

    revision: int
    line: int
    col: int
    language: str
    reference_set_version: int


@dataclass(frozen=True)
class EditorSnapshot:
    """Point-in-time state of the code editor when a key or change event occurs."""

    revision: int
    line: int
    col: int
    language: str
    reference_set_version: int
    has_selection: bool
    ime_active: bool
    read_only: bool
    has_references: bool
    text: str


class TabKind(str, Enum):
    """Action selected by the Tab state machine."""

    INDENT = "indent"
    INDENT_SELECTION = "indent_selection"
    SHOW_SUGGESTION = "show_suggestion"
    ACCEPT_SUGGESTION = "accept_suggestion"
    IGNORE = "ignore"


@dataclass(frozen=True)
class TabOutcome:
    """Result returned by SuggestionMachine.on_tab."""

    kind: TabKind
    suggestion: Optional[Suggestion] = None
    token: Optional[SuggestionToken] = None


class SuggestionMachine:
    """Two-state (NONE / SHOWN) Tab interaction state machine guarded by SuggestionToken."""

    def __init__(self, engine: CompletionEngine) -> None:
        """Initialise the state machine in the NONE state."""
        self._engine = engine
        self._shown: Optional[Suggestion] = None
        self._token: Optional[SuggestionToken] = None

    @property
    def shown(self) -> Optional[Suggestion]:
        """Return the currently displayed suggestion, or None."""
        return self._shown

    def token_for(self, snap: EditorSnapshot) -> SuggestionToken:
        """Build a SuggestionToken from an EditorSnapshot."""
        return SuggestionToken(
            revision=snap.revision,
            line=snap.line,
            col=snap.col,
            language=snap.language,
            reference_set_version=snap.reference_set_version,
        )

    def on_tab(self, snap: EditorSnapshot) -> TabOutcome:
        """Advance the state machine on a Tab key press and return the required outcome."""
        if snap.ime_active or snap.read_only:
            self.invalidate("ime_or_read_only")
            return TabOutcome(kind=TabKind.IGNORE)

        if snap.has_selection:
            self.invalidate("selection")
            return TabOutcome(kind=TabKind.INDENT_SELECTION)

        current_token = self.token_for(snap)
        if self._shown is not None and self._token is not None:
            if current_token == self._token:
                accepted = self._shown
                accepted_token = self._token
                self._shown = None
                self._token = None
                return TabOutcome(
                    kind=TabKind.ACCEPT_SUGGESTION,
                    suggestion=accepted,
                    token=accepted_token,
                )
            self.invalidate("stale_token")

        if not snap.has_references:
            return TabOutcome(kind=TabKind.INDENT)

        ctx = build_context(
            snap.text,
            snap.line,
            snap.col,
            language=snap.language,
            revision=snap.revision,
            reference_set_version=snap.reference_set_version,
        )
        candidate = self._engine.suggest(ctx)
        if candidate is None:
            return TabOutcome(kind=TabKind.INDENT)

        self._shown = candidate
        self._token = current_token
        return TabOutcome(
            kind=TabKind.SHOW_SUGGESTION,
            suggestion=candidate,
            token=current_token,
        )

    def on_escape(self) -> bool:
        """Dismiss an active suggestion on Escape; return True if consumed."""
        if self._shown is not None:
            self.invalidate("escape")
            return True
        return False

    def notify(self, snap: EditorSnapshot) -> None:
        """Invalidate the shown suggestion if the editor snapshot no longer matches its token."""
        if self._shown is None:
            return
        if (
            snap.ime_active
            or snap.read_only
            or snap.has_selection
            or not snap.has_references
            or self.token_for(snap) != self._token
        ):
            self.invalidate("snapshot_changed")

    def invalidate(self, reason: str) -> None:
        """Idempotently clear any shown suggestion and its token."""
        _ = reason
        self._shown = None
        self._token = None
