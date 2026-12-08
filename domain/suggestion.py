from __future__ import annotations

# NOTE: Pure value object representing a deterministic reference-backed completion candidate.
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class Suggestion:
    """A ranked completion candidate with provenance and score breakdown."""

    text: str
    full: str
    provenance_file: str
    provenance_line: int
    reason: str
    score: float
    components: Mapping[str, float]
