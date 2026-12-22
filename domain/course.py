"""Course manifest domain models & strict parser (Build File §3.4.6, R3-2).

A course is a ``course.json`` referencing lesson folders in order (with week numbers
and a shared assets folder). Lessons are NEVER copied into the course folder.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Tuple

from domain.lesson_templates import validate_safe_rel_path

COURSE_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class CourseLessonRef:
    lesson_id: str
    title: str
    path: str  # absolute or course-relative reference path (never copied)
    week: int = 1
    last_taught_utc: str = ""
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "lesson_id": self.lesson_id,
            "title": self.title,
            "path": self.path,
            "week": int(self.week),
            "last_taught_utc": self.last_taught_utc,
            "notes": self.notes,
        }


@dataclass(frozen=True)
class CourseSpec:
    title: str
    code: str = ""
    term: str = ""
    shared_assets_dir: str = "shared_assets"
    lessons: Tuple[CourseLessonRef, ...] = ()
    schema_version: int = COURSE_SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": int(self.schema_version),
            "title": self.title,
            "code": self.code,
            "term": self.term,
            "shared_assets_dir": self.shared_assets_dir,
            "lessons": [lr.to_dict() for lr in self.lessons],
        }


def parse_course_json(raw: str | Mapping[str, Any]) -> CourseSpec:
    """Strictly parse ``course.json`` while refusing deep JSON and unsafe shared_assets_dir."""
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except RecursionError as exc:
        raise ValueError("course.json is nested too deeply.") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"course.json is invalid: {exc}") from exc
    if not isinstance(parsed, Mapping):
        raise ValueError("course.json root must be an object.")

    ver = parsed.get("schema_version", 1)
    if isinstance(ver, bool) or not isinstance(ver, int) or ver < 1:
        raise ValueError("schema_version must be a positive integer.")
    title = parsed.get("title", "")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Course title is required.")
    code = parsed.get("code", "")
    term = parsed.get("term", "")
    if not isinstance(code, str) or not isinstance(term, str):
        raise ValueError("Course code and term must be strings.")

    shared_raw = str(parsed.get("shared_assets_dir", "shared_assets"))
    shared_safe = validate_safe_rel_path(shared_raw, what="shared_assets_dir")

    raw_lessons = parsed.get("lessons", [])
    if not isinstance(raw_lessons, list):
        raise ValueError("Course lessons must be a list.")
    lessons: list[CourseLessonRef] = []
    for i, entry in enumerate(raw_lessons, start=1):
        if not isinstance(entry, Mapping):
            raise ValueError(f"Lesson entry {i} must be an object.")
        lid = str(entry.get("lesson_id", "")).strip()
        ltitle = str(entry.get("title", "")).strip()
        lpath = str(entry.get("path", "")).strip()
        week = entry.get("week", i)
        if not lid or not ltitle or not lpath:
            raise ValueError(f"Lesson entry {i} requires lesson_id, title, and path.")
        if "\x00" in lpath:
            raise ValueError(f"Lesson entry {i} path contains null byte.")
        if not re.match(r"^[A-Za-z]:", lpath) and not lpath.startswith("/"):
            # Relative lesson reference must not traverse upwards outside expectations
            if ".." in lpath.replace("\\", "/").split("/"):
                raise ValueError(f"Lesson entry {i} relative path cannot contain '..'.")
        if isinstance(week, bool) or not isinstance(week, int) or week < 1:
            raise ValueError(f"Lesson entry {i} week must be a positive integer.")
        lessons.append(
            CourseLessonRef(
                lesson_id=lid,
                title=ltitle,
                path=lpath,
                week=week,
                last_taught_utc=str(entry.get("last_taught_utc", "")),
                notes=str(entry.get("notes", "")),
            )
        )

    return CourseSpec(
        schema_version=ver,
        title=title.strip(),
        code=code.strip(),
        term=term.strip(),
        shared_assets_dir=shared_safe,
        lessons=tuple(lessons),
    )
