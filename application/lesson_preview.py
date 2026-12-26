"""What Home shows of a lesson without opening it: its last slide, a picture and its kind (v2.9.1).

Reads only the project file and the slide pictures already saved beside it. Anything missing or
damaged gives an empty preview, never an error: Home must always open.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Mapping, Optional

from application.lesson_cover import LessonWords, read_words
from application.slide_cache import slide_folder
from domain.workspace_types import CODE_AND_PRESENTATION, workspace_type

_LANGUAGES = {"c": "C", "cpp": "C++", "c++": "C++", "python": "Python", "java": "Java", "javascript": "JavaScript", "r": "R"}
_ONLINE_ONLY = 0x00400000  # FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS: reading it would wait for OneDrive


@dataclass(frozen=True)
class LessonPreview:
    slide: int = 0  # the slide the teacher stopped at; 0 = not known
    picture: str = ""
    kind: str = ""
    has_deck: bool = False
    words: LessonWords = LessonWords()  # read only when there is no picture


def read_preview(root: Path, *, slide: Optional[int] = None) -> LessonPreview:
    """``slide`` replaces the remembered one, for a lesson that is open now."""
    root = Path(root)
    path = root / "project.pw.json"
    try:
        if getattr(path.stat(), "st_file_attributes", 0) & _ONLINE_ONLY:
            return LessonPreview()
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return LessonPreview()
    if not isinstance(raw, Mapping):
        return LessonPreview()
    deck = _deck_path(root, raw.get("presentation"))
    if deck is None:
        return LessonPreview(kind=_kind(raw), words=read_words(root, _active_file(raw)))
    ui = raw.get("ui")
    last = slide if slide is not None else (ui.get("last_slide") if isinstance(ui, Mapping) else None)
    stopped = last if isinstance(last, int) and not isinstance(last, bool) and last > 0 else 0
    picture = _picture(root, deck, stopped or 1)
    words = LessonWords() if picture else read_words(root, _active_file(raw))
    return LessonPreview(stopped, picture, _kind(raw), True, words)


def _active_file(raw: Mapping) -> str:
    files = raw.get("files")
    active = files.get("active") if isinstance(files, Mapping) else None
    return active if isinstance(active, str) else ""


def _deck_path(root: Path, ref: object) -> Optional[Path]:
    if not isinstance(ref, Mapping) or not isinstance(ref.get("path"), str) or not ref["path"]:
        return None
    deck = Path(ref["path"]) if ref.get("mode", "link") == "link" else root / ref["path"]
    try:
        return deck if deck.is_file() else None
    except OSError:
        return None


def _picture(root: Path, deck: Path, slide: int) -> str:
    cache = root / ".pw" / "cache"
    try:
        for kind, name in (("stills", f"slide_{slide:03d}_hd.png"), ("thumbs", f"slide_{slide:03d}.png")):
            pic = slide_folder(cache, deck, kind) / name
            if pic.is_file():
                return str(pic)
    except OSError:
        pass
    return ""


def _kind(raw: Mapping) -> str:
    type_id, language = raw.get("workspace_type"), raw.get("language")
    kind = workspace_type(type_id if isinstance(type_id, str) else "")
    if kind.id == CODE_AND_PRESENTATION:
        name = _LANGUAGES.get(language.lower()) if isinstance(language, str) else None
        return name or "Code and slides"
    return "Slides" if kind.uses_deck else "Notes"


def shown_name(name: str) -> str:
    """Folder-style names read as words: Sorting_Algorithms is shown as "Sorting Algorithms"."""
    return " ".join(name.replace("_", " ").split()) or name


def _parse(text: str) -> Optional[datetime]:
    try:
        when = datetime.fromisoformat((text or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def opened_words(iso_text: str, now: Optional[datetime] = None) -> str:
    """"opened yesterday" for the last week, then the date."""
    when = _parse(iso_text)
    if when is None:
        return ""
    now = now or datetime.now(timezone.utc)
    here, today = when.astimezone(), now.astimezone()
    ago = today - here
    if timedelta(0) <= ago < timedelta(minutes=2):
        return "opened just now"
    if timedelta(0) <= ago < timedelta(hours=1):
        return f"opened {int(ago.total_seconds() // 60)} minutes ago"
    if here.date() == today.date():
        return "opened today"
    if here.date() == (today - timedelta(days=1)).date():
        return "opened yesterday"
    if timedelta(0) <= ago < timedelta(days=7):
        return f"opened on {here.strftime('%A')}"
    return f"{here.day} {here.strftime('%B')}" + ("" if here.year == today.year else f" {here.year}")
