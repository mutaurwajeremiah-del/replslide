"""Named workspace arrangements for the 'Set up for:' picker (Build File §3.0)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Mapping, Optional, Sequence

from ui.labels import shell as shell_labels


@dataclass(frozen=True)
class WorkspaceProfile:
    """One named arrangement of workbench + layout + panel visibility (never touches Students see)."""

    id: str
    label: str
    workbench: str  # "code" | "notes" | "board" | "image"
    layout: str  # "split" | "lab_only" | "stage_only"
    workbench_share: float = 0.50
    explorer_visible: bool = False
    bottom_panel_collapsed: bool = False
    bottom_panel_size: str = "compact"  # "compact" | "expanded" | "max"
    speaker_notes: bool = False
    custom: bool = False


BUILTIN_PROFILES: tuple[WorkspaceProfile, ...] = (
    WorkspaceProfile(
        id="writing_code",
        label=shell_labels.WORKSPACE_PROFILES[0],
        workbench="code",
        layout="split",
        workbench_share=0.62,
        explorer_visible=True,
        bottom_panel_collapsed=False,
        bottom_panel_size="compact",
        speaker_notes=False,
    ),
    WorkspaceProfile(
        id="preparing_lesson",
        label=shell_labels.WORKSPACE_PROFILES[1],
        workbench="notes",
        layout="split",
        workbench_share=0.50,
        explorer_visible=True,
        bottom_panel_collapsed=True,
        bottom_panel_size="compact",
        speaker_notes=True,
    ),
    WorkspaceProfile(
        id="board_work",
        label=shell_labels.WORKSPACE_PROFILES[2],
        workbench="board",
        layout="split",
        workbench_share=0.54,
        explorer_visible=False,
        bottom_panel_collapsed=True,
        bottom_panel_size="compact",
        speaker_notes=False,
    ),
    WorkspaceProfile(
        id="rehearsing",
        label=shell_labels.WORKSPACE_PROFILES[3],
        workbench="notes",
        layout="split",
        workbench_share=0.36,
        explorer_visible=False,
        bottom_panel_collapsed=True,
        bottom_panel_size="compact",
        speaker_notes=True,
    ),
    WorkspaceProfile(
        id="debugging",
        label=shell_labels.WORKSPACE_PROFILES[4],
        workbench="code",
        layout="lab_only",
        workbench_share=1.0,
        explorer_visible=True,
        bottom_panel_collapsed=False,
        bottom_panel_size="expanded",
        speaker_notes=False,
    ),
)

BUILTIN_PROFILES_BY_ID: dict[str, WorkspaceProfile] = {p.id: p for p in BUILTIN_PROFILES}


def sanitize_profile_id(name: str) -> str:
    slug = "".join(ch.lower() if ch.isalnum() else "_" for ch in name.strip()).strip("_")
    while "__" in slug:
        slug = slug.replace("__", "_")
    return f"custom_{slug or 'arrangement'}"


def serialize_custom_profiles(profiles: Sequence[WorkspaceProfile]) -> dict[str, dict[str, Any]]:
    """Serialize custom WorkspaceProfiles to a JSON-safe dict for SettingsStore."""
    out: dict[str, dict[str, Any]] = {}
    for p in profiles:
        if not p.custom:
            continue
        data = asdict(p)
        data["custom"] = True
        out[p.id] = data
    return out


def deserialize_custom_profiles(raw: object) -> list[WorkspaceProfile]:
    """Parse custom profiles from settings, skipping malformed entries."""
    if not isinstance(raw, Mapping):
        return []
    out: list[WorkspaceProfile] = []
    for key, val in raw.items():
        if not isinstance(val, Mapping):
            continue
        pid = str(val.get("id") or key).strip()
        label = str(val.get("label") or pid).strip()
        if not pid or not label or pid in BUILTIN_PROFILES_BY_ID:
            continue
        wb = str(val.get("workbench") or "code")
        if wb not in ("code", "notes", "board", "image"):
            wb = "code"
        lay = str(val.get("layout") or "split")
        if lay not in ("split", "lab_only", "stage_only"):
            lay = "split"
        try:
            share = max(0.2, min(0.85, float(val.get("workbench_share", 0.50))))
        except (TypeError, ValueError):
            share = 0.50
        bp_size = str(val.get("bottom_panel_size") or "compact")
        if bp_size not in ("compact", "expanded", "max"):
            bp_size = "compact"
        out.append(
            WorkspaceProfile(
                id=pid,
                label=label,
                workbench=wb,
                layout=lay,
                workbench_share=share,
                explorer_visible=bool(val.get("explorer_visible", False)),
                bottom_panel_collapsed=bool(val.get("bottom_panel_collapsed", False)),
                bottom_panel_size=bp_size,
                speaker_notes=bool(val.get("speaker_notes", False)),
                custom=True,
            )
        )
    return out


def all_profiles(custom_raw: object = None) -> list[WorkspaceProfile]:
    return [*BUILTIN_PROFILES, *deserialize_custom_profiles(custom_raw)]


def profile_by_id(profile_id: str, custom_raw: object = None) -> Optional[WorkspaceProfile]:
    for p in all_profiles(custom_raw):
        if p.id == profile_id:
            return p
    return None
