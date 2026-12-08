"""New Project workspace types (P2-19). Stored in the manifest's existing ``workspace_type``
field, so no schema change is needed."""
from __future__ import annotations

from dataclasses import dataclass

CODE_AND_PRESENTATION = "code_and_presentation"
NOTES_ONLY = "notes_only"
PRESENTATION_ONLY = "presentation_only"


@dataclass(frozen=True)
class WorkspaceType:
    id: str
    title: str
    subtitle: str
    badge: str
    uses_code: bool
    uses_deck: bool
    start_mode: str  # Workbench mode on open: "code" | "notes"
    start_layout: str  # "split" | "workbench" | "stage"


WORKSPACE_TYPES: tuple[WorkspaceType, ...] = (
    WorkspaceType(CODE_AND_PRESENTATION, "Code + Slides", "Live coding beside a deck", "</>", True, True, "code", "split"),
    WorkspaceType(NOTES_ONLY, "Notes only", "Lecture notes and whiteboard", "¶", False, False, "notes", "workbench"),
    WorkspaceType(PRESENTATION_ONLY, "Slides only", "Present a deck with ink", "▶", False, True, "notes", "stage"),
)
TYPES_BY_ID = {t.id: t for t in WORKSPACE_TYPES}


def workspace_type(type_id: str) -> WorkspaceType:
    """Unknown or missing ids (older projects) behave as Code + Presentation."""
    return TYPES_BY_ID.get(type_id or "", TYPES_BY_ID[CODE_AND_PRESENTATION])


def effective_language(type_id: str, language: str) -> str:
    """Only code workspaces get starter code."""
    return language if workspace_type(type_id).uses_code else ""


def effective_deck(type_id: str, deck_path: str | None) -> str | None:
    return deck_path if workspace_type(type_id).uses_deck else None
