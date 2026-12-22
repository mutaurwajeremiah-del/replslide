"""Stage 4 (v2.7.0) Batch A unit & threat tests: R3-1 Lesson templates & R3-2 Courses."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest


def test_builtin_templates_and_token_substitution(tmp_path: Path) -> None:
    from application.lesson_template_service import LessonTemplateService
    from domain.lesson_templates import BUILTIN_TEMPLATES

    ids = {t.id for t in BUILTIN_TEMPLATES}
    assert {"c_lab", "python_lab", "maths_derivation", "slides_code_lecture"} <= ids

    svc = LessonTemplateService()
    assert len(svc.list_templates()) >= 4

    proj_dir = svc.create_project_from_template(
        "python_lab",
        tmp_path,
        "Week03_BinarySearch",
        topic="Binary Search",
    )
    assert proj_dir.is_dir()
    assert (proj_dir / "project.json").is_file()
    meta = json.loads((proj_dir / "project.json").read_text(encoding="utf-8"))
    assert meta["template_id"] == "python_lab"
    assert meta["topic"] == "Binary Search"

    py_files = list(proj_dir.rglob("*.py"))
    assert py_files
    content = py_files[0].read_text(encoding="utf-8")
    assert "Binary Search" in content
    assert "{{TOPIC}}" not in content
    assert "{{TOPIC_SLUG}}" not in content
    assert "{{PROJECT_NAME}}" not in content


def test_template_zip_roundtrip_and_hostile_rejection(tmp_path: Path) -> None:
    from application.lesson_template_service import LessonTemplateService
    from domain.lesson_templates import get_builtin_template, parse_template_json

    svc = LessonTemplateService()
    tpl = get_builtin_template("c_lab")
    zpath = tmp_path / "c_lab_export.zip"
    svc.export_zip(tpl, zpath)
    loaded = svc.load_zip(zpath)
    assert loaded.id == tpl.id
    assert len(loaded.files) == len(tpl.files)

    # Hostile deep JSON
    with pytest.raises(ValueError):
        parse_template_json("{" * 1500 + "}" * 1500)

    # Hostile path traversal in template.json
    bad_json = json.dumps(
        {
            "schema_version": 1,
            "id": "bad_tpl",
            "name": "Bad",
            "subject": "CS",
            "language": "python",
            "files": [{"path": "../escape.txt", "content": "pwn"}],
        }
    )
    with pytest.raises(ValueError):
        parse_template_json(bad_json)

    # Absolute path refused
    abs_json = json.dumps(
        {
            "schema_version": 1,
            "id": "abs_tpl",
            "name": "Abs",
            "subject": "CS",
            "language": "python",
            "files": [{"path": "C:/Windows/evil.txt", "content": "pwn"}],
        }
    )
    with pytest.raises(ValueError):
        parse_template_json(abs_json)

    # Zip-slip archive refused
    slip_zip = tmp_path / "slip.zip"
    with zipfile.ZipFile(slip_zip, "w") as z:
        z.writestr("template.json", json.dumps({"schema_version": 1, "id": "ok", "name": "Ok", "subject": "CS", "language": "python", "files": []}))
        z.writestr("../../outside.txt", "evil")
    with pytest.raises(ValueError):
        svc.load_zip(slip_zip)

    # Oversized zip refused (> 2 MB uncompressed)
    huge_zip = tmp_path / "huge.zip"
    with zipfile.ZipFile(huge_zip, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("template.json", json.dumps({"schema_version": 1, "id": "h", "name": "H", "subject": "CS", "language": "python", "files": []}))
        z.writestr("big.txt", "A" * (3 * 1024 * 1024))
    with pytest.raises(ValueError):
        svc.load_zip(huge_zip)


def test_course_service_references_only_and_hostile_rejection(tmp_path: Path) -> None:
    from application.course_service import CourseService
    from domain.course import parse_course_json

    course_dir = tmp_path / "CS101_Course"
    lesson1 = tmp_path / "Lesson_01"
    lesson2 = tmp_path / "Lesson_02"
    lesson1.mkdir()
    lesson2.mkdir()
    (lesson1 / "notes.md").write_text("Intro notes", encoding="utf-8")

    svc = CourseService()
    course_file = svc.create_course(course_dir, "Intro to Programming", code="CS101", term="2026-S1")
    assert course_file.is_file()
    assert (course_dir / "shared_assets").is_dir()

    spec = svc.add_lesson_ref(course_file, title="Variables", path=lesson1, week=1)
    spec = svc.add_lesson_ref(course_file, title="Loops", path=lesson2, week=2)
    assert len(spec.lessons) == 2

    # Never copies lesson folders into course_dir
    assert not (course_dir / "Lesson_01").exists()
    assert not (course_dir / "Lesson_02").exists()

    # Reorder & mark taught
    spec = svc.reorder_lesson(course_file, spec.lessons[1].lesson_id, -1)
    assert spec.lessons[0].title == "Loops"
    spec = svc.mark_taught(course_file, spec.lessons[0].lesson_id)
    assert bool(spec.lessons[0].last_taught_utc)

    # Missing lesson folder reported honestly
    lesson2.rmdir()
    st_missing = svc.lesson_status(course_dir, spec.lessons[0])
    assert st_missing.exists is False
    st_ok = svc.lesson_status(course_dir, spec.lessons[1])
    assert st_ok.exists is True

    # Removing reference does NOT delete the lesson folder
    spec = svc.remove_lesson_ref(course_file, spec.lessons[1].lesson_id)
    assert len(spec.lessons) == 1
    assert lesson1.is_dir() and (lesson1 / "notes.md").is_file()

    # Hostile course.json rejected
    with pytest.raises(ValueError):
        parse_course_json("{" * 1500 + "}" * 1500)
    with pytest.raises(ValueError):
        parse_course_json(json.dumps({"schema_version": 1, "title": "Bad", "shared_assets_dir": "../../etc", "lessons": []}))
