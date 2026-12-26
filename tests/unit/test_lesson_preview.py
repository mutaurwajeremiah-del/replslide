"""v2.9.1 stage 3: what Home knows about a lesson without opening it."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from application.lesson_preview import LessonPreview, opened_words, read_preview, shown_name
from application.slide_cache import slide_folder


def _lesson(root: Path, *, last_slide=None, language="c", kind="code_and_presentation", deck=True) -> Path:
    root.mkdir(parents=True)
    data = {"schema_version": 2, "name": root.name, "workspace_type": kind, "language": language,
            "ui": {"last_slide": last_slide}}
    if deck:
        (root / "slides.pptx").write_bytes(b"x")
        data["presentation"] = {"mode": "copy", "path": "slides.pptx"}
    (root / "project.pw.json").write_text(json.dumps(data), encoding="utf-8")
    return root


def _picture(root: Path, slide: int, kind: str = "thumbs") -> Path:
    folder = slide_folder(root / ".pw" / "cache", root / "slides.pptx", kind)
    folder.mkdir(parents=True, exist_ok=True)
    pic = folder / (f"slide_{slide:03d}.png" if kind == "thumbs" else f"slide_{slide:03d}_hd.png")
    pic.write_bytes(b"png")
    return pic


def test_the_preview_shows_the_slide_the_teacher_stopped_at(tmp_path) -> None:
    root = _lesson(tmp_path / "Sorting", last_slide=2)
    _picture(root, 1)
    second = _picture(root, 2)
    assert read_preview(root) == LessonPreview(slide=2, picture=str(second), kind="C", has_deck=True)


def test_the_sharper_picture_is_used_when_there_is_one(tmp_path) -> None:
    root = _lesson(tmp_path / "Sorting", last_slide=2)
    _picture(root, 2)
    sharp = _picture(root, 2, "stills")
    assert read_preview(root).picture == str(sharp)


def test_without_a_remembered_slide_the_first_one_is_shown_and_nothing_is_claimed(tmp_path) -> None:
    root = _lesson(tmp_path / "Sorting")
    first = _picture(root, 1)
    p = read_preview(root)
    assert p.slide == 0 and p.picture == str(first)
    assert read_preview(_lesson(tmp_path / "Odd", last_slide=True)).slide == 0
    assert read_preview(_lesson(tmp_path / "Minus", last_slide=-3)).slide == 0


def test_an_open_lesson_can_give_a_newer_slide_than_its_file(tmp_path) -> None:
    root = _lesson(tmp_path / "Sorting", last_slide=2)
    third = _picture(root, 3)
    p = read_preview(root, slide=3)
    assert (p.slide, p.picture) == (3, str(third))


@pytest.mark.parametrize("kind,language,words", [
    ("code_and_presentation", "c", "C"), ("code_and_presentation", "cpp", "C++"),
    ("code_and_presentation", "python", "Python"), ("notes_only", "", "Notes"),
    ("presentation_only", "", "Slides"), ("code_and_presentation", "", "Code and slides"),
])
def test_the_kind_is_said_in_plain_words(tmp_path, kind, language, words) -> None:
    assert read_preview(_lesson(tmp_path / "L", kind=kind, language=language)).kind == words


def test_a_missing_or_damaged_lesson_gives_an_empty_preview(tmp_path) -> None:
    assert read_preview(tmp_path / "gone") == LessonPreview()
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "project.pw.json").write_text("{ not json", encoding="utf-8")
    assert read_preview(bad) == LessonPreview()
    (bad / "project.pw.json").write_text('{"presentation": 5, "ui": [], "language": {}}', encoding="utf-8")
    assert read_preview(bad).has_deck is False


def test_a_lesson_whose_slides_file_is_gone_has_no_deck_to_present(tmp_path) -> None:
    root = _lesson(tmp_path / "Sorting", last_slide=2)
    (root / "slides.pptx").unlink()
    p = read_preview(root)
    assert not p.has_deck and p.slide == 0


def test_when_a_lesson_was_opened_reads_as_a_sentence() -> None:
    now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
    ago = lambda **k: opened_words((now - timedelta(**k)).isoformat(), now)  # noqa: E731
    assert ago(seconds=20) == "opened just now"
    assert ago(minutes=1, seconds=61) == "opened 2 minutes ago"
    assert ago(hours=3) == "opened today"
    assert ago(days=1) == "opened yesterday"
    assert ago(days=10) == "6 December"
    assert opened_words("2025-11-06T10:00:00+00:00", now) == "6 November 2025"
    assert opened_words("", now) == opened_words("rubbish", now) == ""


def test_file_style_names_are_shown_as_words() -> None:
    assert shown_name("Sorting_Algorithms") == "Sorting Algorithms"
    assert shown_name("Week 3: trees") == "Week 3: trees"
    assert shown_name("___") == "___"
