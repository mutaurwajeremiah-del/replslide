"""Teaching Scenes (Build File 3.1.9): one click sets both screens.

A scene is a named preset of (what students see on the projector, what my laptop shows).
Built-ins live in ``resources/presenter/scenes.json``; names come from ``ui.labels.presenter``.
Pause & Predict is not a scene: it is an activity (3.1.13). Custom scenes come later. Qt-free.
"""
from __future__ import annotations

import json
import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

from application.projector_layout import FOLLOW, PROJECTOR_SOURCES, normalize_source

_log = logging.getLogger(__name__)

LAPTOP_MODES = ("slides", "app", "code")  # Presenter View / Whole app / Code only


@dataclass(frozen=True)
class Scene:
    id: str
    projector: str  # a PROJECTOR_SOURCES key, never Follow me (a scene fixes the projector)
    laptop: str  # one of LAPTOP_MODES


BUILT_IN_SCENES: tuple[Scene, ...] = (
    Scene("explain", "slides", "slides"),
    Scene("show_code", "slides_code", "code"),
    Scene("run_it", "code_output", "app"),
    Scene("board", "whiteboard", "app"),
)


def scenes_file() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    root = Path(base) if base else Path(__file__).resolve().parents[1]
    return root / "resources" / "presenter" / "scenes.json"


def load_scenes(path: Optional[Path] = None) -> tuple[Scene, ...]:
    """Scenes from JSON; invalid entries are skipped, an unreadable file gives the built-ins."""
    src = path or scenes_file()
    try:
        data = json.loads(src.read_text(encoding="utf-8"))
        rows = data["scenes"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
        _log.warning("Teaching scenes not loaded from %s (%s); using the built-ins.", src, exc)
        return BUILT_IN_SCENES
    out = []
    for row in rows if isinstance(rows, list) else []:
        try:
            scene = Scene(str(row["id"]), str(row["projector"]), str(row["laptop"]))
        except (KeyError, TypeError):
            continue
        if scene.projector in PROJECTOR_SOURCES and scene.projector != FOLLOW and scene.laptop in LAPTOP_MODES:
            out.append(scene)
    return tuple(out) or BUILT_IN_SCENES


def active_scene(scenes: Sequence[Scene], projector_setting: object, laptop_mode: str) -> Optional[str]:
    """The scene whose two screens both match now (shown pressed), or None."""
    src = normalize_source(projector_setting)
    return next((s.id for s in scenes if s.projector == src and s.laptop == laptop_mode), None)
