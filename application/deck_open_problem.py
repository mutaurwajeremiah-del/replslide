"""Why the deck is not showing in PowerPoint (Build File 3.1.10), published when ReplSlide
falls back to another way of showing slides, and cleared (info None) when it tries again."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from contracts.enums import BackendMode
from contracts.errors import ErrorInfo


@dataclass(frozen=True)
class DeckOpenProblem:
    info: Optional[ErrorInfo] = None  # None: no problem (any banner goes away)
    path: str = ""
    fell_back_to: Optional[BackendMode] = None

    @property
    def can_unblock(self) -> bool:
        return self.info is not None and self.info.recovery_action == "unblock"
