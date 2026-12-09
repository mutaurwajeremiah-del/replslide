"""Tests for versioned SkillManifest schema validation, enable/disable, and dependency resolution."""
from __future__ import annotations

from pathlib import Path

import pytest

from domain.ai_studio.skill_manifest import (
    SkillManifest,
    SkillRegistry,
    parse_skill_manifest,
    validate_skill_manifest,
)


_FALLBACK_EXAMPLE_MANIFEST = {
    "schema_version": 1,
    "id": "replslide.lesson-architect",
    "name": "ReplSlide Lesson Architect",
    "version": "1.0.0",
    "description": "Designs gated 7-phase technical lessons with modality budgets and exit checks.",
    "activation_triggers": ["lesson_plan", "interactive_lesson", "complete_teaching_bundle"],
    "inputs": ["StudioRequest", "ResearchSource[]"],
    "outputs": ["LessonPlanSpec", "DeckSpec"],
    "dependencies": [],
    "required_tools": ["pedagogy_engine", "deck_spec_validator"],
    "optional_tools": ["pptx_builder", "poll_service"],
    "permissions": ["read_project", "write_studio_artifacts"],
    "external_transmission": False,
    "license": "MIT",
    "source": "replslide/docs/ai-studio/research/teaching-methodology.md",
    "attribution": "ReplSlide AI Studio",
    "validation": {"max_slide_prose_words": 40, "require_prediction_pause": True},
    "enabled": True,
}


def test_example_skill_manifest_is_valid() -> None:
    ex_path = Path(__file__).resolve().parents[2] / "docs" / "ai-studio" / "examples" / "skill_manifest_example.json"
    raw = ex_path.read_text(encoding="utf-8") if ex_path.is_file() else _FALLBACK_EXAMPLE_MANIFEST
    manifest = parse_skill_manifest(raw)
    assert validate_skill_manifest(manifest) == []
    assert manifest.id == "replslide.lesson-architect"
    assert manifest.external_transmission is False


def test_invalid_manifest_reports_specific_errors() -> None:
    bad = SkillManifest(
        id="Invalid ID!",
        name="",
        version="not-semver",
        description="",
        activation_triggers=[],
        inputs=[],
        outputs=[],
        license="",
        source="",
    )
    errs = validate_skill_manifest(bad)
    assert len(errs) >= 7


def test_registry_dependency_order_enable_disable_and_cycle_detection() -> None:
    base = SkillManifest(
        id="replslide.base",
        name="Base",
        version="1.0.0",
        description="Base",
        activation_triggers=["plan"],
        inputs=["req"],
        outputs=["plan"],
        license="MIT",
        source="internal",
    )
    top = SkillManifest(
        id="replslide.top",
        name="Top",
        version="1.0.0",
        description="Top",
        activation_triggers=["build"],
        inputs=["plan"],
        outputs=["deck"],
        dependencies=["replslide.base"],
        license="MIT",
        source="internal",
    )
    reg = SkillRegistry([top, base])
    order = reg.resolve_execution_order(["replslide.top"])
    assert [m.id for m in order] == ["replslide.base", "replslide.top"]

    reg.set_enabled("replslide.base", False)
    with pytest.raises(ValueError):
        reg.resolve_execution_order(["replslide.top"])

    # Cycle check
    c1 = SkillManifest(
        id="replslide.c1",
        name="C1",
        version="1.0.0",
        description="C1",
        activation_triggers=["a"],
        inputs=["x"],
        outputs=["y"],
        dependencies=["replslide.c2"],
        license="MIT",
        source="internal",
    )
    c2 = SkillManifest(
        id="replslide.c2",
        name="C2",
        version="1.0.0",
        description="C2",
        activation_triggers=["a"],
        inputs=["x"],
        outputs=["y"],
        dependencies=["replslide.c1"],
        license="MIT",
        source="internal",
    )
    cyc_reg = SkillRegistry([c1, c2])
    with pytest.raises(ValueError, match="Cyclic"):
        cyc_reg.resolve_execution_order(["replslide.c1"])
