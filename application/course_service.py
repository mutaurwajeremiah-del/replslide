"""Course management service: references only, never copies lessons (R3-2)."""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

from core.atomicio import atomic_write_text, read_text_limited
from domain.course import CourseLessonRef, CourseSpec, parse_course_json

COURSE_FILE_NAME = "course.json"
MAX_COURSE_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class LessonRefStatus:
    lesson_id: str
    resolved_path: Path
    exists: bool
    last_taught_utc: str


def is_network_path(path: Path) -> bool:
    return str(path).replace("/", "\\").startswith("\\\\")


class CourseService:
    """Create, load, edit, and check status of ``course.json`` lesson lists (Qt-free)."""

    def create_course(
        self,
        course_dir: Path,
        title: str,
        *,
        code: str = "",
        term: str = "",
        shared_assets_dir: str = "shared_assets",
    ) -> Path:
        root = Path(course_dir)
        root.mkdir(parents=True, exist_ok=True)
        spec = CourseSpec(title=title, code=code, term=term, shared_assets_dir=shared_assets_dir)
        # Validate shared_assets_dir via parser rules
        spec = parse_course_json(spec.to_dict())
        (root / spec.shared_assets_dir).mkdir(parents=True, exist_ok=True)
        course_file = root / COURSE_FILE_NAME
        self.save_course(course_file, spec)
        return course_file

    def load_course(self, course_file: Path) -> CourseSpec:
        raw = read_text_limited(Path(course_file), max_bytes=MAX_COURSE_BYTES)
        return parse_course_json(raw)

    def save_course(self, course_file: Path, spec: CourseSpec) -> Path:
        target = Path(course_file)
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(target, json.dumps(spec.to_dict(), indent=2, ensure_ascii=False))
        return target

    def add_lesson_ref(
        self,
        course_file: Path,
        *,
        title: str,
        path: Path | str,
        week: int = 1,
        notes: str = "",
    ) -> CourseSpec:
        spec = self.load_course(course_file)
        folder = Path(path).resolve()
        try:  # inside the course folder: keep it relative, so the whole course can be moved or copied
            stored = folder.relative_to(Path(course_file).resolve().parent).as_posix()
        except ValueError:
            stored = str(folder)
        ref = CourseLessonRef(
            lesson_id=f"les_{uuid.uuid4().hex[:8]}",
            title=title.strip() or Path(path).name,
            path=stored,
            week=max(1, int(week)),
            notes=notes,
        )
        updated = replace(spec, lessons=(*spec.lessons, ref))
        self.save_course(course_file, updated)
        return updated

    def remove_lesson_ref(self, course_file: Path, lesson_id: str) -> CourseSpec:
        spec = self.load_course(course_file)
        updated = replace(spec, lessons=tuple(lr for lr in spec.lessons if lr.lesson_id != lesson_id))
        self.save_course(course_file, updated)
        return updated

    def reorder_lesson(self, course_file: Path, lesson_id: str, delta: int) -> CourseSpec:
        spec = self.load_course(course_file)
        items = list(spec.lessons)
        idx = next((i for i, lr in enumerate(items) if lr.lesson_id == lesson_id), -1)
        if idx < 0:
            return spec
        target = max(0, min(len(items) - 1, idx + delta))
        if target == idx:
            return spec
        item = items.pop(idx)
        items.insert(target, item)
        updated = replace(spec, lessons=tuple(items))
        self.save_course(course_file, updated)
        return updated

    def mark_taught(self, course_file: Path, lesson_id: str, *, when_utc: str = "") -> CourseSpec:
        spec = self.load_course(course_file)
        stamp = when_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        items = [
            replace(lr, last_taught_utc=stamp) if lr.lesson_id == lesson_id else lr
            for lr in spec.lessons
        ]
        updated = replace(spec, lessons=tuple(items))
        self.save_course(course_file, updated)
        return updated

    def resolve_lesson_path(self, course_dir: Path, ref: CourseLessonRef) -> Path:
        p = Path(ref.path)
        return p if p.is_absolute() else (Path(course_dir) / p)

    def lesson_status(self, course_dir: Path, ref: CourseLessonRef) -> LessonRefStatus:
        resolved = self.resolve_lesson_path(course_dir, ref)
        return LessonRefStatus(
            lesson_id=ref.lesson_id,
            resolved_path=resolved,
            # Only looking at \\\\server\\share makes Windows contact that server, and a course file
            # can come from anyone: a network folder is checked when the teacher opens it.
            exists=is_network_path(resolved) or resolved.is_dir(),
            last_taught_utc=ref.last_taught_utc,
        )
