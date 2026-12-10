"""Skills phase: discovery, manifests, activation, dependencies, builds, QA and error recovery."""
from __future__ import annotations

import json
import os
import shutil
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from application.ai_studio import skill_builders as sb
from application.ai_studio.outline import parse_outline
from application.ai_studio.service import AIStudioService
from application.ai_studio.skill_orchestrator import provider_brief, select_skills
from application.ai_studio.skill_validators import VALIDATORS, SkillCheckContext, run_validators
from application.ai_studio.skills import SkillLibrary, bundled_skills_dir, check_skill_md, parse_frontmatter
from domain.ai_studio import json_schema_lite
from domain.ai_studio.deck_spec import DeckSpec, ImageSpec, SlideSpec
from domain.ai_studio.models import (
    IssueSeverity,
    LearnerBand,
    StudioProjectState,
    StudioRequest,
    StudioSettings,
    VideoReference,
)
from domain.ai_studio.skill_manifest import SkillSetting, parse_skill_manifest, validate_skill_manifest
from infrastructure.powerpoint import slide_render

BUNDLED = bundled_skills_dir()
EXPECTED = {
    "replslide.presentation-design",
    "replslide.pptx-builder",
    "replslide.pptx-visual-qa",
    "replslide.presentation-storytelling",
    "replslide.visual-explainer",
    "replslide.master-teacher",
    "replslide.lesson-planner",
    "replslide.concept-explainer",
    "replslide.active-learning-designer",
    "replslide.technical-lesson-designer",
    "replslide.assessment-designer",
    "replslide.research-media-curator",
}


def _lib(tmp_path: Path | None = None) -> SkillLibrary:
    return SkillLibrary(user_dir=(tmp_path / "skills") if tmp_path is not None else None)


def _codes(issues) -> list[str]:
    return [i.code for i in issues]


def _build(tmp_path: Path, prompt: str, *, settings: StudioSettings | None = None, lib: SkillLibrary | None = None):
    svc = AIStudioService(skills=lib or _lib())
    req = StudioRequest(prompt=prompt, settings=settings or StudioSettings())
    svc.create_plan(req)
    svc.gather_research(req)
    svc.build_artifacts(tmp_path)
    return svc


# -- discovery and manifests ----------------------------------------------------------------


def test_all_twelve_bundled_skills_load_without_problems() -> None:
    lib = _lib()
    assert lib.problems == []
    assert {p.id for p in lib.packages()} == EXPECTED
    for pkg in lib.packages():
        assert pkg.origin == "bundled"
        assert pkg.warnings == [], pkg.id
        assert 40 < len(pkg.brief) <= 900, pkg.id
        assert parse_frontmatter(pkg.instructions)["name"] == pkg.folder.name
        assert set(pkg.manifest.validators) <= set(VALIDATORS), pkg.id
        assert pkg.manifest.settings is not None


def test_bundled_manifests_are_valid_and_record_provenance() -> None:
    for mf in sorted(BUNDLED.glob("*/manifest.json")):
        m = parse_skill_manifest(mf.read_text(encoding="utf-8"))
        if mf.parent.name == "_template":
            continue
        assert validate_skill_manifest(m) == [], mf
        assert m.license == "MIT" and m.attribution
        for pv in m.provenance:
            assert pv["url"].startswith("https://github.com/") and len(pv["commit"]) == 40
            assert pv["license"] in ("MIT", "Apache-2.0") and pv["license_verified"] is True
            assert pv["copied"] is False


def test_skill_schemas_and_examples_are_valid_json_and_the_example_deck_passes() -> None:
    for f in BUNDLED.rglob("*.json"):
        json.loads(f.read_text(encoding="utf-8"))
    schema = json.loads((BUNDLED / "pptx-builder" / "schemas" / "deckspec.schema.json").read_text(encoding="utf-8"))
    example = json.loads((BUNDLED / "pptx-builder" / "examples" / "minimal_deckspec.json").read_text(encoding="utf-8"))
    assert json_schema_lite.check(example, schema) == []
    # the example is also a real DeckSpec that round-trips through the contract
    assert DeckSpec.from_dict(example).slides[1].right_bullets


def test_manifest_validation_rejects_bad_stage_settings_and_provenance() -> None:
    raw = json.loads((BUNDLED / "lesson-planner" / "manifest.json").read_text(encoding="utf-8"))
    raw["stage"] = "somewhere"
    raw["settings"] = [{"key": "Bad Key", "label": "", "type": "choice", "default": "x", "choices": ["a"]}]
    raw["provenance"] = [{"url": "http://example.com", "license": ""}]
    raw["dependencies"] = [raw["id"]]
    errs = " | ".join(validate_skill_manifest(parse_skill_manifest(raw)))
    for part in ("stage must be one of", "lower_snake_case", "needs a label", "include its default", "https url", "depend on itself"):
        assert part in errs


def test_setting_coercion_clamps_and_falls_back() -> None:
    s = SkillSetting("max_words", "Max", "int", 40, minimum=10, maximum=60)
    assert s.coerce("200") == 60 and s.coerce(3) == 10 and s.coerce("abc") == 40 and s.coerce(True) == 40
    c = SkillSetting("mode", "Mode", "choice", "info", choices=["info", "warning"])
    assert c.coerce("warning") == "warning" and c.coerce("loud") == "info"
    b = SkillSetting("on", "On", "bool", True)
    assert b.coerce("no") is False and b.coerce(1) is True


def test_check_skill_md_requires_header_and_brief() -> None:
    assert check_skill_md("# no header") != []
    ok = "---\nname: x\ndescription: y\n---\n# X\n\n## Brief for the AI\n\nDo this.\n"
    assert check_skill_md(ok) == []


# -- activation (Part E examples) -------------------------------------------------------------


def _sel(prompt: str, lib: SkillLibrary | None = None):
    from application.ai_studio.router import _modules_for_intent, classify_intent

    intent = classify_intent(prompt)
    return select_skills(lib or _lib(), intent.value, _modules_for_intent(intent, prompt), prompt)


def test_editable_lecture_pptx_activates_design_teaching_builder_and_qa() -> None:
    ids = _sel("Make an editable lecture PPTX on recursion for first-year students").ids()
    for sid in ("replslide.presentation-design", "replslide.pptx-builder", "replslide.pptx-visual-qa", "replslide.master-teacher", "replslide.presentation-storytelling"):
        assert sid in ids
    # pipeline order: planning before design before build before validation
    assert ids.index("replslide.master-teacher") < ids.index("replslide.presentation-design") < ids.index("replslide.pptx-builder") < ids.index("replslide.pptx-visual-qa")


def test_teaching_plan_activates_planner_and_master_teacher_without_pptx() -> None:
    ids = _sel("Write a lesson plan for teaching linked lists").ids()
    assert "replslide.lesson-planner" in ids and "replslide.master-teacher" in ids
    assert not {"replslide.pptx-builder", "replslide.pptx-visual-qa", "replslide.presentation-design"} & set(ids)


def test_explaining_a_concept_does_not_create_a_deck() -> None:
    ids = _sel("Explain what a hash table is").ids()
    assert "replslide.concept-explainer" in ids
    assert "replslide.pptx-builder" not in ids


def test_interactive_technical_lesson_combines_teaching_code_diagrams_polls_and_slides() -> None:
    ids = set(_sel("Prepare an interactive lesson on pointers in C with live coding, a diagram and a poll").ids())
    assert {
        "replslide.master-teacher",
        "replslide.technical-lesson-designer",
        "replslide.active-learning-designer",
        "replslide.visual-explainer",
        "replslide.presentation-design",
        "replslide.pptx-builder",
    } <= ids


def test_research_request_activates_the_curator() -> None:
    assert "replslide.research-media-curator" in _sel("Find sources and citations about spaced retrieval").ids()


def test_disabled_dependency_skips_dependents_with_a_reason(tmp_path: Path) -> None:
    lib = _lib(tmp_path)
    lib.set_enabled("replslide.master-teacher", False)
    lib.set_enabled("replslide.pptx-builder", False)
    sel = _sel("Prepare a 50-minute interactive lesson on recursion with an editable PPTX", lib)
    skipped = dict(sel.skipped)
    assert skipped["replslide.master-teacher"] == "turned off in Skill Studio"
    assert "Master Teacher" in skipped["replslide.lesson-planner"]
    assert "PPTX Builder" in skipped["replslide.pptx-visual-qa"]
    assert "replslide.lesson-planner" not in sel.ids()


def test_switches_and_settings_persist_across_restarts(tmp_path: Path) -> None:
    lib = _lib(tmp_path)
    lib.set_enabled("replslide.visual-explainer", False)
    assert lib.set_setting("replslide.presentation-design", "max_prose_words", 500) == 120  # clamped to max
    again = _lib(tmp_path)
    assert not again.is_enabled("replslide.visual-explainer")
    assert again.settings_for("replslide.presentation-design")["max_prose_words"] == 120
    again.reset_settings("replslide.presentation-design")
    assert _lib(tmp_path).settings_for("replslide.presentation-design")["max_prose_words"] == 40


# -- user skills: customize, create, import, reset ------------------------------------------


def test_customizing_a_bundled_skill_uses_the_teachers_copy_and_reset_sets_it_aside(tmp_path: Path) -> None:
    lib = _lib(tmp_path)
    pkg = lib.get("replslide.presentation-design")
    text = pkg.instructions.replace("one point per slide, stated", "one point per slide (DEPT RULE), stated")
    lib.save_instructions(pkg.id, text)
    mine = lib.get(pkg.id)
    assert mine.origin == "customized" and "DEPT RULE" in mine.brief
    assert (tmp_path / "skills" / "presentation-design" / "SKILL.md").is_file()
    with pytest.raises(ValueError):
        lib.save_instructions(pkg.id, "no header at all")
    moved = lib.reset_to_bundled(pkg.id)
    assert moved.parent.name == "_removed" and (moved / "SKILL.md").is_file()
    assert lib.get(pkg.id).origin == "bundled" and "DEPT RULE" not in lib.get(pkg.id).brief


def test_save_manifest_validates_and_keeps_the_id(tmp_path: Path) -> None:
    lib = _lib(tmp_path)
    raw = lib.get("replslide.lesson-planner").manifest.to_dict()
    raw["id"] = "replslide.other"
    with pytest.raises(ValueError, match="must stay"):
        lib.save_manifest("replslide.lesson-planner", json.dumps(raw))
    raw["id"] = "replslide.lesson-planner"
    raw["version"] = "1.1.0"
    lib.save_manifest("replslide.lesson-planner", json.dumps(raw))
    assert lib.get("replslide.lesson-planner").manifest.version == "1.1.0"


def test_a_new_user_skill_reaches_the_provider_prompt_and_consent_manifest(tmp_path: Path) -> None:
    lib = _lib(tmp_path)
    pkg = lib.create_skill("dept-notation", "Department notation")
    assert pkg.origin == "user" and pkg.id == "user.dept-notation"
    md = pkg.instructions.replace(
        pkg.brief[:40], "Always write vectors in bold and matrices in capitals. " + pkg.brief[:40], 1
    )
    lib.save_instructions(pkg.id, md)
    svc = AIStudioService(skills=lib)
    req = StudioRequest(prompt="Prepare a lecture on eigenvalues with an editable PPTX", settings=StudioSettings())
    system, user = svc.outbound_prompts(req)
    assert "[Department notation] Always write vectors in bold" in system
    assert "[Presentation Design]" in system and "Presentation style:" in user
    from application.ai_studio.consent import build_transmission_manifest

    manifest = svc.prepare_transmission_manifest(req)
    # the consent digest covers the system prompt that now carries the skill briefs
    plain = build_transmission_manifest(req, provider_id=manifest.provider_id, destination_host=manifest.destination_host,
                                        system_prompt=system.split("\n\nTeaching and design skills active")[0], user_prompt=user, file_names=[])
    assert manifest.digest != plain.digest and manifest.preview
    lib.set_enabled(pkg.id, False)
    assert "Department notation" not in svc.outbound_prompts(req)[0]
    moved = lib.remove_user_skill(pkg.id)
    assert moved.parent.name == "_removed" and lib.get(pkg.id) is None


def test_import_checks_the_folder_and_bad_skills_do_not_break_the_rest(tmp_path: Path) -> None:
    src = tmp_path / "incoming" / "my-skill"
    shutil.copytree(BUNDLED / "_template", src)
    mf = json.loads((src / "manifest.json").read_text(encoding="utf-8"))
    mf["id"] = "user.my-skill"
    (src / "manifest.json").write_text(json.dumps(mf), encoding="utf-8")
    lib = _lib(tmp_path)
    assert lib.import_skill(src).id == "user.my-skill"
    bad = tmp_path / "skills" / "broken"
    bad.mkdir()
    (bad / "manifest.json").write_text("{not json", encoding="utf-8")
    (bad / "SKILL.md").write_text("x", encoding="utf-8")
    lib.reload()
    assert any("broken" in p.folder for p in lib.problems)
    assert EXPECTED <= {p.id for p in lib.packages()}
    with pytest.raises(ValueError):
        lib.import_skill(bad)


# -- builds and artifacts ---------------------------------------------------------------------


def test_lecture_build_writes_native_pptx_beside_its_spec_and_retains_content(tmp_path: Path) -> None:
    svc = _build(tmp_path, "Prepare a 50-minute lecture on eigenvalues with an editable PPTX and a poll")
    pptx = Path(svc.state.built_files["pptx"])
    spec = Path(svc.state.built_files["deckspec"])
    assert pptx.is_file() and spec.parent == pptx.parent
    with zipfile.ZipFile(pptx) as zf:
        assert zf.testzip() is None
        names = zf.namelist()
        assert "[Content_Types].xml" in names and "ppt/presentation.xml" in names
    codes = _codes(svc.state.validation.issues)
    assert not [c for c in codes if c.startswith("SKILL_QA_") and c not in ("SKILL_QA_NOT_INSPECTED",)]
    assert "SKILL_BUILDER_NO_SOURCE" not in codes and "SKILL_BUILDER_SCHEMA" not in codes
    assert svc.state.validation.ok
    # storytelling added the opening question and the closing takeaway for a lecture
    ids = [s["slide_id"] for s in svc.state.deck_spec_dict["slides"]]
    assert "s_question" in ids and "s_takeaway" in ids and ids.index("s_takeaway") < len(ids) - 1


def test_concise_reference_style_adds_no_story_slides(tmp_path: Path) -> None:
    svc = _build(tmp_path, "Make a PPTX cheat sheet presentation on Python list methods", settings=StudioSettings(presentation_style="concise_reference"))
    ids = [s["slide_id"] for s in svc.state.deck_spec_dict["slides"]]
    assert "s_question" not in ids and "s_takeaway" not in ids
    assert svc.state.extra["storytelling"] == []


def test_lesson_plan_request_writes_plan_and_assessment_but_no_deck(tmp_path: Path) -> None:
    svc = _build(tmp_path, "Write a 30-minute lesson plan on binary search with a quiz")
    files = svc.state.built_files
    assert "pptx" not in files
    plan = Path(files["lesson_plan"]).read_text(encoding="utf-8")
    for part in ("## Objectives", "## Prerequisites", "## Sequence", "## Practice and formative checks", "## Recap", "## Extension", "Total: 30 of 30 minutes"):
        assert part in plan
    student = Path(files["assessment"]).read_text(encoding="utf-8")
    key = Path(files["answer_key"]).read_text(encoding="utf-8")
    assert "**Answer:**" not in student and "Rubric:" not in student
    assert "**Answer:**" in key and "suggests:" in key
    assert "SKILL_ASSESS_ANSWERS_LEAKED" not in _codes(svc.state.validation.issues)


def test_concept_explanation_has_every_section(tmp_path: Path) -> None:
    svc = _build(tmp_path, "Explain eigenvalues with worked examples and intuition")
    text = Path(svc.state.built_files["concept_explanation"]).read_text(encoding="utf-8")
    for h in ("## Intuition", "## Formal definition", "## Worked examples", "## Counterexample", "## Visual reasoning", "## Applications", "## Misconceptions", "## Try it yourself"):
        assert h in text
    assert "geometric construction" in text  # visual explainer picked a form for eigenvalues
    assert "pptx" not in svc.state.built_files


def test_interactive_blueprint_links_slides_code_and_poll_and_matches_its_schema(tmp_path: Path) -> None:
    svc = _build(tmp_path, "Prepare a 40-minute interactive lesson on binary search with live coding in Python and a poll")
    bp = json.loads(Path(svc.state.built_files["blueprint"]).read_text(encoding="utf-8"))
    schema = json.loads((BUNDLED / "technical-lesson-designer" / "schemas" / "blueprint.schema.json").read_text(encoding="utf-8"))
    assert json_schema_lite.check(bp, schema) == []
    assert bp["steps"][-1]["end_min"] == 40
    assert any(s.get("poll_id") for s in bp["steps"])
    assert any(s.get("slide_ids") for s in bp["steps"])
    code_steps = [s for s in bp["steps"] if s.get("code_files")]
    assert code_steps and all(s["prediction_prompt"] for s in code_steps if s["view_mode"] == "code_full")
    assert "SKILL_TECH_BLUEPRINT_SCHEMA" not in _codes(svc.state.validation.issues)


def test_source_register_marks_unverified_sources(tmp_path: Path) -> None:
    svc = _build(tmp_path, "Find sources and citations about retrieval practice, with a video https://www.youtube.com/watch?v=abc123&t=90")
    reg = Path(svc.state.built_files["source_register"]).read_text(encoding="utf-8")
    assert "| **no** |" in reg and "from 01:30" in reg and "none are guessed" in reg
    assert "SKILL_RESEARCH_UNSOURCED_TIMESTAMP" not in _codes(svc.state.validation.issues)


# -- QA failures ----------------------------------------------------------------------------


def _ctx(deck: DeckSpec, **kw) -> SkillCheckContext:
    return SkillCheckContext(state=StudioProjectState(), deck=deck, settings=kw.pop("settings", StudioSettings()), **kw)


def test_design_checks_flag_density_repetition_and_label_titles() -> None:
    wordy = " ".join(["word"] * 60)
    deck = DeckSpec(deck_id="d", title="T", slides=[SlideSpec("s0", "title", "Opening question")] + [SlideSpec(f"s{i}", "bullets", "Overview", bullets=[wordy]) for i in range(1, 6)])
    issues = run_validators(["design.slide_density", "design.layout_variety", "design.action_titles"], _ctx(deck), {"max_prose_words": 40, "max_same_layout_run": 2, "max_bullet_share": 0.4, "require_action_titles": True})
    codes = _codes(issues)
    assert codes.count("SKILL_DESIGN_DENSITY") == 5
    assert "SKILL_DESIGN_LAYOUT_RUN" in codes and "SKILL_DESIGN_BULLET_HEAVY" in codes and "SKILL_DESIGN_LABEL_TITLES" in codes
    assert all(i.message.startswith("[Presentation Design]") for i in issues)


def test_missing_picture_is_an_error_not_a_silent_drop(tmp_path: Path) -> None:
    deck = DeckSpec(deck_id="d", title="T", slides=[SlideSpec("s1", "bullets", "A picture", image=ImageSpec(str(tmp_path / "gone.png"), alt_text="x", provenance="p"))])
    issues = run_validators(["builder.missing_assets"], _ctx(deck), {})
    assert [(i.code, i.severity) for i in issues] == [("SKILL_BUILDER_MISSING_ASSET", IssueSeverity.ERROR)]


def test_empty_and_title_only_slides_are_reported() -> None:
    deck = DeckSpec(deck_id="d", title="T", slides=[SlideSpec("s1", "bullets", ""), SlideSpec("s2", "bullets", "Just a title")])
    codes = _codes(run_validators(["qa.empty_slides"], _ctx(deck), {}))
    assert codes == ["SKILL_QA_EMPTY_SLIDE", "SKILL_QA_TITLE_ONLY"]


def test_content_retention_catches_text_lost_between_spec_and_pptx(tmp_path: Path) -> None:
    svc = _build(tmp_path, "Prepare a lecture on binary search with an editable PPTX")
    spec = DeckSpec.from_dict(svc.state.deck_spec_dict)
    spec.slides[2].title = "A title that never reached the deck"
    ctx = SkillCheckContext(state=svc.state, deck=spec)
    issues = run_validators(["qa.content_retention"], ctx, {})
    assert ("SKILL_QA_TITLE_LOST", IssueSeverity.ERROR) in [(i.code, i.severity) for i in issues]


def test_fabricated_video_timestamp_is_an_error() -> None:
    st = StudioProjectState()
    st.request = StudioRequest(prompt="Use https://youtu.be/xyz in the lesson")
    st.video_references = [VideoReference("V1", "t", "c", "https://youtu.be/xyz", start_time="05:00", license_note="link")]
    issues = run_validators(["research.video_timestamps"], SkillCheckContext(state=st), {})
    assert _codes(issues) == ["SKILL_RESEARCH_UNSOURCED_TIMESTAMP"]
    st.video_references[0].url = "https://youtu.be/xyz?t=300"
    assert run_validators(["research.video_timestamps"], SkillCheckContext(state=st), {}) == []


def test_teaching_checks_flag_vague_objectives_and_exposure_only(tmp_path: Path) -> None:
    svc = _build(tmp_path, "Write a lesson plan on recursion")
    les = svc.state.lesson_plan
    les.objectives[0].statement = "Understand recursion and build intuition"
    les.segments[0].objective_ids.append("obj_9")
    from domain.ai_studio.models import LearningObjective

    les.objectives.append(LearningObjective(id="obj_9", statement="Trace a recursive call stack"))
    les.polls.clear()
    les.exercises.clear()
    les.far_transfer_prompt = ""
    for seg in les.segments:
        seg.prediction_prompt = ""
        seg.modalities = [m for m in seg.modalities if m != "poll"]
    issues = run_validators(["teach.objectives_measurable", "teach.evidence_of_mastery"], SkillCheckContext(state=svc.state), {"require_evidence_per_objective": True})
    codes = _codes(issues)
    assert "SKILL_TEACH_VAGUE_OBJECTIVE" in codes and codes.count("SKILL_TEACH_EXPOSURE_ONLY") == 3


def test_evidence_map_levels(tmp_path: Path) -> None:
    svc = _build(tmp_path, "Write a lesson plan on binary search")
    ev = {e.objective_id: e.status for e in sb.evidence_map(svc.state.lesson_plan)}
    assert ev == {"obj_1": "checked", "obj_2": "transferred"}


def test_plan_timing_and_pacing_checks(tmp_path: Path) -> None:
    svc = _build(tmp_path, "Write a lesson plan on binary search")
    les = svc.state.lesson_plan
    les.segments[0].duration_min += 20
    assert "SKILL_PLAN_TIMING" in _codes(run_validators(["plan.timing"], SkillCheckContext(state=svc.state), {"timing_tolerance_pct": 10}))
    for s in les.segments:
        s.prediction_prompt, s.modalities = "", ["slides"]
    assert "SKILL_ACTIVE_LONG_STRETCH" in _codes(run_validators(["active.pacing"], SkillCheckContext(state=svc.state), {"max_minutes_without_interaction": 10}))


def test_poll_quality_rejects_answers_outside_the_options(tmp_path: Path) -> None:
    svc = _build(tmp_path, "Write a lesson plan on binary search with a poll")
    p = svc.state.lesson_plan.polls[0]
    p.correct_option = "Not an option"
    p.options.append(p.options[0])
    codes = _codes(run_validators(["active.poll_quality"], SkillCheckContext(state=svc.state), {"min_options": 3, "max_options": 5}))
    assert "SKILL_ACTIVE_BAD_ANSWER" in codes and "SKILL_ACTIVE_DUPLICATE_OPTION" in codes


# -- rendered inspection --------------------------------------------------------------------


def _fake_png(path: Path, rects, size=(320, 180)) -> Path:
    from PySide6.QtGui import QColor, QImage, QPainter

    img = QImage(size[0], size[1], QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    for r in rects:
        p.fillRect(*r, QColor("black"))
    p.end()
    img.save(str(path))
    return path


def test_pixel_inspection_finds_blank_and_clipped_slides_but_ignores_design_bars(tmp_path: Path) -> None:
    bar = (0, 0, 320, 6)  # a full-width top bar on every slide is design, not clipping
    files = [
        _fake_png(tmp_path / "s1.png", [bar, (60, 60, 120, 40)]),
        _fake_png(tmp_path / "s2.png", [bar, (60, 60, 260, 40)]),  # runs into the right edge
        _fake_png(tmp_path / "s3.png", [bar]),
    ]
    blank = _fake_png(tmp_path / "s4.png", [])
    found = slide_render.inspect_renders(files + [blank], edge_px=6, min_ink=0.01)
    got = {(f["slide"], f["code"]) for f in found}
    assert (2, "QA_RENDER_EDGE") in got and (1, "QA_RENDER_EDGE") not in got
    assert (4, "QA_RENDER_BLANK") in got
    assert not any(f["code"] == "QA_RENDER_EDGE" and "top" in f["message"] for f in found if f["slide"] != 4)


def test_render_status_drives_the_not_inspected_warning(tmp_path: Path) -> None:
    svc = _build(tmp_path, "Prepare a lecture on binary search with an editable PPTX")
    assert "SKILL_QA_NOT_INSPECTED" in _codes(svc.state.validation.issues)

    def fake_renderer(pptx: Path, out_dir: Path):
        out_dir.mkdir(parents=True, exist_ok=True)
        n = len(svc.state.deck_spec_dict["slides"])
        return [_fake_png(out_dir / f"slide-{i:02d}.png", [(40, 40, 200, 60)]) for i in range(1, n + 1)]

    rep = svc.render_and_inspect(renderer=fake_renderer)
    assert rep["status"] == "rendered" and rep["findings"] == []
    assert "SKILL_QA_NOT_INSPECTED" not in _codes(svc.state.validation.issues)
    # rebuilding the deck makes the inspection stale again
    svc.revise_deck_slide_title("s_takeaway", "Halving the range finds any item in about log2(n) steps")
    assert "SKILL_QA_NOT_INSPECTED" in _codes(svc.state.validation.issues)


def test_render_unavailable_is_reported_not_raised(tmp_path: Path) -> None:
    svc = _build(tmp_path, "Prepare a lecture on binary search with an editable PPTX")

    def no_powerpoint(_p, _d):
        raise slide_render.RenderUnavailable("PowerPoint is not installed")

    rep = svc.render_and_inspect(renderer=no_powerpoint)
    assert rep["status"] == "unavailable"
    assert "SKILL_QA_RENDER_UNAVAILABLE" in _codes(svc.state.validation.issues)


@pytest.mark.requires_powerpoint
@pytest.mark.skipif(os.environ.get("PW_POWERPOINT_TESTS") != "1", reason="set PW_POWERPOINT_TESTS=1 to drive desktop PowerPoint")
def test_real_powerpoint_render(tmp_path: Path) -> None:
    svc = _build(tmp_path, "Prepare a lecture on binary search with an editable PPTX")
    rep = svc.render_and_inspect()
    assert rep["status"] == "rendered", rep.get("message")
    assert len(rep["files"]) == len(svc.state.deck_spec_dict["slides"])


# -- error recovery -------------------------------------------------------------------------


def test_broken_user_template_falls_back_and_warns(tmp_path: Path) -> None:
    lib = _lib(tmp_path)
    folder = lib.customize("replslide.lesson-planner")
    (folder / "templates" / "lesson_plan.md").write_text("# {title}\n{unclosed", encoding="utf-8")
    svc = _build(tmp_path / "out", "Write a lesson plan on binary search", lib=lib)
    assert "## Sequence" in Path(svc.state.built_files["lesson_plan"]).read_text(encoding="utf-8")
    assert "SKILL_TEMPLATE_FALLBACK" in _codes(svc.state.validation.issues)


def test_a_customized_template_changes_the_output(tmp_path: Path) -> None:
    lib = _lib(tmp_path)
    folder = lib.customize("replslide.lesson-planner")
    (folder / "templates" / "lesson_plan.md").write_text("# DEPARTMENT FORMAT: {title}\n\n{sequence_table}\n", encoding="utf-8")
    svc = _build(tmp_path / "out", "Write a lesson plan on binary search", lib=lib)
    assert Path(svc.state.built_files["lesson_plan"]).read_text(encoding="utf-8").startswith("# DEPARTMENT FORMAT:")


def test_a_failing_validator_is_contained(monkeypatch) -> None:
    def boom(ctx, cfg):
        raise RuntimeError("bug")

    monkeypatch.setitem(VALIDATORS, "design.slide_density", boom)
    deck = DeckSpec(deck_id="d", title="T", slides=[SlideSpec("s1", "title", "T")])
    issues = run_validators(["design.slide_density", "design.theme_contrast"], _ctx(deck), {})
    assert _codes(issues) == ["SKILL_VALIDATOR_FAILED"]


def test_switching_a_skill_off_stops_its_outputs_and_checks(tmp_path: Path) -> None:
    lib = _lib(tmp_path)
    lib.set_enabled("replslide.assessment-designer", False)
    svc = _build(tmp_path / "out", "Write a 30-minute lesson plan on binary search with a quiz", lib=lib)
    assert "assessment" not in svc.state.built_files
    assert not [c for c in _codes(svc.state.validation.issues) if c.startswith("SKILL_ASSESS")]


def test_outline_keeps_distractor_tags_from_the_provider() -> None:
    draft, issues = parse_outline(
        {
            "polls": [
                {"question": "What is 2+2?", "options": ["4", "22", "5"], "correct_option": "4", "explanation": "sum",
                 "distractor_tags": {"22": "concatenates digits", "5": "off by one", "99": "not an option"}}
            ]
        }
    )
    assert issues == []
    assert draft.polls[0].distractor_tags == {"22": "concatenates digits", "5": "off by one", "4": "correct"}


def test_provider_brief_is_deterministic_and_bounded() -> None:
    lib = _lib()
    sel = _sel("Prepare an interactive lesson on recursion with a poll and an editable PPTX", lib)
    a, b = provider_brief(lib, sel), provider_brief(lib, sel)
    assert a == b and "single JSON object" in a
    assert len(a) < 12 * 900 + 400


def test_advanced_learners_get_no_everyday_analogy_in_the_explanation(tmp_path: Path) -> None:
    svc = _build(tmp_path, "Explain eigenvalues with intuition", settings=StudioSettings(learner_band=LearnerBand.ADVANCED))
    text = Path(svc.state.built_files["concept_explanation"]).read_text(encoding="utf-8")
    assert "left out for advanced learners" in text
