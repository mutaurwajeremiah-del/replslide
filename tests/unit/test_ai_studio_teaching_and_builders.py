"""Tests for AI Studio pedagogy engine, linter, whiteboard export, and lesson packager bridge."""
from __future__ import annotations

from pathlib import Path

import pytest

from application.ai_studio.builders import (
    build_complexity_study_spec,
    build_lesson_package_options,
    export_diagram_to_whiteboard,
    render_lesson_markdown,
)
from application.ai_studio.pedagogy_engine import build_lesson_plan, lint_pedagogy
from application.lesson_packager import plan_package, write_package
from application.notes_sections import slide_sections
from domain.ai_studio.models import (
    CodeArtifactSpec,
    DiagramEdge,
    DiagramNode,
    DiagramSpec,
    LearnerBand,
    LearningObjective,
    LessonSegment,
    PollSpec,
    StudioSettings,
)
from domain.whiteboard import load_board


def test_pedagogy_engine_builds_7_phases_and_respects_expertise_reversal() -> None:
    objs = [LearningObjective("o1", "Understand eigenvalues")]
    novice = build_lesson_plan("Eigenvalues", StudioSettings(learner_band=LearnerBand.NOVICE, duration_min=50), objs)
    adv = build_lesson_plan("Eigenvalues", StudioSettings(learner_band=LearnerBand.ADVANCED, duration_min=50), objs)

    assert len(novice.segments) == 7
    assert sum(s.duration_min for s in novice.segments) == 50
    assert any(e.rung == 2 for e in novice.exercises)
    assert "tier_1" in novice.tier_explanations

    # Advanced learners skip Tier 1 novice analogies & 1D/2D Parsons puzzles
    assert "tier_1" not in adv.tier_explanations
    assert not any(e.rung == 2 for e in adv.exercises)
    assert lint_pedagogy(novice) == []
    assert lint_pedagogy(adv) == []


def test_pedagogy_linter_catches_monologue_unfaded_scaffold_and_filler_poll() -> None:
    objs = [LearningObjective("o1", "Obj")]
    plan = build_lesson_plan("Binary Search", StudioSettings(duration_min=50), objs)
    plan.segments.append(
        LessonSegment(
            phase_id="bad",
            title="Long Monologue",
            duration_min=20,
            view_mode="slides",
            modalities=["slides"],
            scaffold_note="Using temp helper",
            scaffold_removal="",
        )
    )
    plan.polls.append(
        PollSpec(
            id="bad_poll",
            question="Test?",
            options=["A", "All of the above"],
            distractor_tags={"A": "ok"},
        )
    )
    issues = lint_pedagogy(plan)
    codes = {i.code for i in issues}
    assert {"PED_MONOLOGUE_RISK", "PED_UNFADED_SCAFFOLD", "PED_FILLER_DISTRACTOR", "PED_UNTAGGED_DISTRACTOR"} <= codes


def test_lesson_markdown_contains_slide_sections_for_notes_sync() -> None:
    objs = [LearningObjective("o1", "Obj")]
    plan = build_lesson_plan("Eigenvalues", StudioSettings(duration_min=30), objs)
    md = render_lesson_markdown(plan, [])
    sections = slide_sections(md)
    assert len(sections) == 7


def test_whiteboard_export_requires_confirmation_to_overwrite_and_roundtrips(tmp_path: Path) -> None:
    diag = DiagramSpec(
        id="d1",
        title="Test Diagram",
        nodes=[DiagramNode("a", "Start", 40, 40), DiagramNode("b", "End", 260, 40)],
        edges=[DiagramEdge("a", "b", "step")],
        equations=["x^2 + 1 = 0"],
    )
    dest = tmp_path / "board.board.json"
    export_diagram_to_whiteboard(diag, dest, overwrite_confirmed=False)
    doc = load_board(dest)
    assert len(doc.items) >= 4

    with pytest.raises(FileExistsError):
        export_diagram_to_whiteboard(diag, dest, overwrite_confirmed=False)

    export_diagram_to_whiteboard(diag, dest, overwrite_confirmed=True)


def test_lesson_packager_and_complexity_bridge(tmp_path: Path) -> None:
    objs = [LearningObjective("o1", "Obj")]
    plan = build_lesson_plan("Binary Search", StudioSettings(duration_min=40), objs)
    code = [
        CodeArtifactSpec(
            id="c1",
            language="python",
            runtime_assumptions="Python 3.10+",
            file_name="bs.py",
            project_rel_path="src/bs.py",
            purpose="Binary search",
            learning_objective="O(log n)",
            source_code="print(1)\n",
        )
    ]
    src_file = tmp_path / "src" / "bs.py"
    src_file.parent.mkdir(parents=True)
    src_file.write_text("print(1)\n", encoding="utf-8")

    study = build_complexity_study_spec(code)
    assert study is not None and study.implementations == ("src/bs.py",)

    opts = build_lesson_package_options(
        lesson=plan,
        deck_spec=None,
        deck_path=None,
        code_artifacts=code,
        notes_markdown="# Notes\n",
    )
    assert opts.include_private_notes is False
    pplan = plan_package(tmp_path, opts)
    zpath = write_package(pplan, tmp_path / "pack.zip")
    assert zpath.is_file()
