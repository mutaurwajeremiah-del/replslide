"""v2.8.1 audit: the AI Studio badges may only claim what was really checked (R2-7)."""
from __future__ import annotations

from pathlib import Path

import pytest

from application.ai_studio.service import AIStudioService
from domain.ai_studio.models import StudioRequest, ValidationReport
from infrastructure.ai_studio.secrets_store import MemorySecretStore
from ui.labels import ai_studio as labels

PROMPT = "Prepare a 45-minute lecture on sorting with Python demo, poll and PPTX"


@pytest.fixture
def service(tmp_path: Path) -> AIStudioService:
    svc = AIStudioService(secrets=MemorySecretStore())
    svc.bind_project(tmp_path)
    return svc


def _build(svc: AIStudioService, out: Path) -> None:
    req = StudioRequest(prompt=PROMPT)
    svc.create_plan(req)
    svc.gather_research(req)
    svc.build_artifacts(output_dir=out)


def _badges(report):
    pytest.importorskip("PySide6")
    from ui.dialogs.ai_studio_dialog import format_validation_badges

    return format_validation_badges(report)


def test_no_report_says_not_checked_yet() -> None:
    structure, _content, approved = _badges(None)
    assert structure == labels.BADGE_STRUCTURE_NOT_CHECKED
    assert not approved


def test_a_plan_without_files_is_not_called_checked(service: AIStudioService) -> None:
    service.create_plan(StudioRequest(prompt=PROMPT))
    report = service.validate_all()
    assert report.structure_checked is False
    assert _badges(report)[0] == labels.BADGE_STRUCTURE_NOT_CHECKED


def test_report_saved_by_an_older_version_still_counts_as_checked() -> None:
    old = ValidationReport.from_dict({"ok": True, "summary": "0 error(s)", "issues": [], "checked_utc": "2026-01-01"})
    assert _badges(old)[0].startswith(labels.BADGE_STRUCTURE_CHECKED)


def test_built_lesson_is_checked(service: AIStudioService, tmp_path: Path) -> None:
    _build(service, tmp_path)
    assert _badges(service.validate_all())[0].startswith(labels.BADGE_STRUCTURE_CHECKED)


def test_deleted_deck_is_reported_instead_of_passed(service: AIStudioService, tmp_path: Path) -> None:
    _build(service, tmp_path)
    Path(service.state.built_files["pptx"]).unlink()
    report = service.validate_all()
    missing = [i for i in report.issues if i.code == "ARTIFACT_MISSING"]
    assert [i.artifact_id for i in missing] == ["pptx"]
    assert not report.structure_ok
    assert _badges(report)[0].startswith(labels.BADGE_STRUCTURE_ISSUES)


def test_editing_a_slide_withdraws_the_teachers_approval(service: AIStudioService, tmp_path: Path) -> None:
    _build(service, tmp_path)
    service.approve_content(True)
    slide_id = service.state.deck_spec_dict["slides"][1]["slide_id"]
    service.revise_deck_slide_title(slide_id, "A completely different title")
    assert service.state.validation.content_approved is False
    assert service.state.validation.content_approved_utc == ""


def test_checking_again_without_changes_keeps_the_approval(service: AIStudioService, tmp_path: Path) -> None:
    _build(service, tmp_path)
    service.approve_content(True)
    assert service.validate_all().content_approved is True
