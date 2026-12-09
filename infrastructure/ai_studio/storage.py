"""Atomic persistence for AI Studio project state, provenance, and revisions."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from core.atomicio import atomic_write_text, read_text_limited
from domain.ai_studio.models import StudioProjectState


class AIStudioStorage:
    """Stores AI Studio state under <project_root>/.pw/ai_studio/."""

    def __init__(self, project_root: Path) -> None:
        self._root = Path(project_root)
        self._dir = self._root / ".pw" / "ai_studio"

    @property
    def studio_dir(self) -> Path:
        return self._dir

    @property
    def state_path(self) -> Path:
        return self._dir / "state.json"

    def load_state(self) -> Optional[StudioProjectState]:
        if not self.state_path.is_file():
            return None
        raw = read_text_limited(self.state_path, max_bytes=4 * 1024 * 1024)
        data = json.loads(raw)
        if not isinstance(data, dict):
            return None
        return StudioProjectState.from_dict(data)

    def save_state(self, state: StudioProjectState) -> Path:
        self._dir.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(state.to_dict(), indent=2, ensure_ascii=False)
        atomic_write_text(self.state_path, payload)
        return self.state_path

    def save_revision(self, artifact_id: str, revision: int, content: str, ext: str = ".json") -> Path:
        rev_dir = self._dir / "revisions"
        rev_dir.mkdir(parents=True, exist_ok=True)
        safe_id = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in artifact_id) or "artifact"
        dest = rev_dir / f"{safe_id}_r{revision}{ext}"
        atomic_write_text(dest, content)
        return dest
