"""Where the pictures of a deck's slides are kept inside a project."""
from __future__ import annotations

import hashlib
from pathlib import Path


def slide_folder(cache_dir: Path, deck_path: Path, kind: str = "thumbs") -> Path:
    """``kind``: "thumbs" (640x360) or "stills" (1280x720)."""
    key = hashlib.sha256(str(deck_path.resolve()).encode("utf-8")).hexdigest()[:12]
    return cache_dir / kind / key
