"""Deterministic artifact builders owned by the teaching and presentation skills (Qt-free).

Every function here is pure: it reads specs (LessonPlanSpec, DeckSpec, sources) and returns text,
dicts or a modified spec. The service decides which ones run (from the skill selection) and
writes the files. Templates come from the skill folder, so a teacher's customized copy of a skill
changes the output; a broken template falls back to the built-in layout and says so.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from domain.ai_studio.deck_spec import DeckSpec, SlideSpec
from domain.ai_studio.models import (
    LearnerBand,
    LessonPlanSpec,
    PollSpec,
    ResearchSource,
    StudioSettings,
    VideoReference,
)

# -- evidence of learning --------------------------------------------------------------------

EVIDENCE_ORDER = ("not_covered", "exposed", "checked", "practised", "transferred")


@dataclass
class ObjectiveEvidence:
    objective_id: str
    statement: str
    status: str
    evidence: List[str] = field(default_factory=list)
    #: evidence by level, so a report can show what supports the final status
    by_level: Dict[str, List[str]] = field(default_factory=dict)

    def strongest(self) -> List[str]:
        return self.by_level.get(self.status, [])


def _poll_targets(poll: PollSpec, lesson: LessonPlanSpec) -> List[str]:
    ids = [o.id for o in lesson.objectives if poll.learning_objective and (poll.learning_objective.strip() == o.statement.strip() or o.id in poll.learning_objective)]
    return ids or ([lesson.objectives[-1].id] if lesson.objectives else [])


def evidence_map(lesson: LessonPlanSpec) -> List[ObjectiveEvidence]:
    """For each objective, the strongest evidence the *plan* provides (not what learners did).

    exposed: a segment teaches it; checked: a poll or a segment with a prediction pause targets
    it; practised: an exercise (rungs 1-4); transferred: a rung-5 task or the far-transfer
    prompt. Exercises and polls without an explicit link count for the final objective.
    """
    out: Dict[str, ObjectiveEvidence] = {o.id: ObjectiveEvidence(o.id, o.statement, "not_covered") for o in lesson.objectives}
    last = lesson.objectives[-1].id if lesson.objectives else ""

    def bump(oid: str, status: str, what: str) -> None:
        ev = out.get(oid)
        if ev is None:
            return
        if EVIDENCE_ORDER.index(status) > EVIDENCE_ORDER.index(ev.status):
            ev.status = status
        if what not in ev.evidence:
            ev.evidence.append(what)
        lv = ev.by_level.setdefault(status, [])
        if what not in lv:
            lv.append(what)

    for seg in lesson.segments:
        for oid in seg.objective_ids:
            bump(oid, "exposed", f"segment '{seg.title}'")
            if seg.prediction_prompt or "poll" in seg.modalities:
                bump(oid, "checked", f"check in '{seg.title}'")
    for poll in lesson.polls:
        for oid in _poll_targets(poll, lesson):
            bump(oid, "checked", f"poll {poll.id}")
    for ex in lesson.exercises:
        linked = [str(x) for x in ex.extra.get("objective_ids", [])] if isinstance(ex.extra.get("objective_ids"), list) else []
        for oid in linked or ([last] if last else []):
            bump(oid, "transferred" if ex.rung >= 5 else "practised", f"exercise {ex.id} (rung {ex.rung})")
    if lesson.far_transfer_prompt.strip() and last:
        bump(last, "transferred", "far-transfer prompt")
    return list(out.values())


# -- visual form ------------------------------------------------------------------------------

_VISUAL_RULES: Tuple[Tuple[str, Tuple[str, ...], str], ...] = (
    ("structure diagram", ("pointer", "memory", "stack", "heap", "array", "linked list", "hash", "struct"), "it is about how data sits in memory"),
    ("tree", ("recursion", "recursive", "tree", "hierarchy", "divide and conquer", "merge sort", "heap sort"), "it branches into sub-problems"),
    ("graph (line chart)", ("complexity", "growth", "runtime", "big-o", "big o", "rate", "convergence", "benchmark"), "a quantity changes with another"),
    ("geometric construction", ("eigen", "vector", "matrix", "transformation", "angle", "triangle", "geometry", "projection", "basis"), "it has a geometric meaning"),
    ("process flow", ("algorithm", "search", "sort", "pipeline", "protocol", "loop", "state machine", "procedure", "steps"), "it is a sequence of steps"),
    ("timeline", ("history", "timeline", "evolution", "era", "chronology"), "events happen in order of time"),
    ("comparison", (" vs ", "versus", "compare", "difference between", "trade-off", "tradeoff"), "two or more options are weighed"),
    ("concept map", ("relationship", "overview", "taxonomy", "ecosystem", "concepts"), "several ideas relate to one another"),
)


def recommend_visual(topic: str, text: str = "") -> Tuple[str, str]:
    """(visual form, reason) for a topic, from the visual-explainer table."""
    hay = f" {topic} {text} ".lower()
    for form, words, why in _VISUAL_RULES:
        hit = next((w.strip() for w in words if w in hay), "")
        if hit:
            return form, f"'{hit}' suggests {why}"
    return "visual metaphor", "no structural keyword found; use an analogy and state where it breaks"


# -- templates -------------------------------------------------------------------------------


class _Blank(dict):
    def __missing__(self, key: str) -> str:
        return ""


def fill_template(template: str, fallback: str, values: Mapping[str, str]) -> Tuple[str, Optional[str]]:
    """``template`` filled from ``values``; on a broken template, ``fallback`` and the problem."""
    if template.strip():
        try:
            return template.format_map(_Blank(values)), None
        except (ValueError, IndexError, KeyError, AttributeError) as exc:
            problem = f"template could not be used ({exc}); the built-in layout was used instead"
            return fallback.format_map(_Blank(values)), problem
    return fallback.format_map(_Blank(values)), None


def _bullets(items: Sequence[str]) -> str:
    items = [i for i in items if str(i).strip()]
    return "\n".join(f"- {i}" for i in items) if items else "- (none listed)"


# -- lesson plan (lesson-planner) -------------------------------------------------------------

_LESSON_PLAN_FALLBACK = """# {title}

- **Audience:** {audience} ({learner_band})
- **Duration:** {duration_min} min
- **Teaching approach:** {teaching_mode}

## Objectives

{objectives_table}

## Prerequisites

{prerequisites}

## Sequence

{sequence_table}

## Demonstrations and worked examples

{worked_examples}

## Practice and formative checks

{practice}

## Recap

{recap}

## Extension

{extension}
"""

_STATUS_WORDS = {
    "not_covered": "not covered",
    "exposed": "explained only (no check yet)",
    "checked": "checked",
    "practised": "practised",
    "transferred": "transfer task",
}


def _cell(s: str) -> str:
    return " ".join(str(s).replace("|", "/").split())


def lesson_plan_values(lesson: LessonPlanSpec) -> Dict[str, str]:
    ev = evidence_map(lesson)
    obj_rows = ["| Objective | Evidence the plan provides |", "|---|---|"]
    obj_rows += [f"| **{e.objective_id}** {_cell(e.statement)} | {_STATUS_WORDS[e.status]}: {_cell(', '.join(e.strongest()[:3]) or '-')} |" for e in ev]
    seq = ["| Minutes | Block | View | Teacher does | Learners do | Check |", "|---|---|---|---|---|---|"]
    t = 0
    for seg in lesson.segments:
        start, t = t, t + int(seg.duration_min)
        learners = seg.prediction_prompt or ("answer the poll" if "poll" in seg.modalities else "follow, trace, ask")
        seq.append(
            f"| {start}-{t} | {_cell(seg.title)} | {seg.view_mode} | {_cell('; '.join(seg.instructor_moves) or '-')} "
            f"| {_cell(learners)} | {_cell(seg.exit_gate or '-')} |"
        )
    we_parts = []
    for we in lesson.worked_examples:
        we_parts.append(f"**{we.title}**\n\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(we.steps, start=1)))
        if we.contrasting_case:
            we_parts.append(f"Contrasting cases: {we.contrasting_case}")
        if we.self_explanation_prompt:
            we_parts.append(f"Ask: {we.self_explanation_prompt}")
    practice = [f"- Rung {ex.rung} ({ex.kind.replace('_', ' ')}): {ex.prompt}" for ex in lesson.exercises]
    practice += [f"- Poll {p.id}: {p.question} ({len(p.options)} options)" for p in lesson.polls]
    return {
        "title": lesson.title,
        "audience": lesson.audience,
        "learner_band": lesson.learner_band.value,
        "duration_min": str(lesson.duration_min),
        "teaching_mode": lesson.teaching_mode.value.replace("_", " "),
        "objectives_table": "\n".join(obj_rows),
        "prerequisites": _bullets(lesson.prerequisites),
        "sequence_table": "\n".join(seq) + f"\n\nTotal: {t} of {lesson.duration_min} minutes.",
        "worked_examples": "\n\n".join(we_parts) or "- (none)",
        "practice": "\n".join(practice) or "- (none)",
        "recap": lesson.structural_compression or "(add the one sentence learners should remember)",
        "extension": lesson.far_transfer_prompt or "(add a task for learners who finish early)",
    }


def render_lesson_plan(lesson: LessonPlanSpec, template: str = "") -> Tuple[str, Optional[str]]:
    return fill_template(template, _LESSON_PLAN_FALLBACK, lesson_plan_values(lesson))


# -- concept explanation (concept-explainer) --------------------------------------------------

_CONCEPT_FALLBACK = """# {topic}

_For {audience} ({learner_band}). Generated by ReplSlide AI Studio; check before use._

## Intuition

{intuition}

## Formal definition

{definition}

## Worked examples

{worked_examples}

## Counterexample

{counterexample}

## Visual reasoning

{visual}

## Applications

{applications}

## Misconceptions

{misconceptions}

## Try it yourself

{practice}
"""


def concept_values(lesson: LessonPlanSpec) -> Dict[str, str]:
    tiers = lesson.tier_explanations
    intuition = tiers.get("tier_1", "") or tiers.get("tier_2", "")
    if lesson.learner_band == LearnerBand.ADVANCED and not tiers.get("tier_1"):
        intuition = (tiers.get("tier_2", "") + "\n\n_(Everyday analogy left out for advanced learners.)_").strip()
    definition = tiers.get("tier_3", "") or (lesson.objectives[-1].statement if lesson.objectives else "")
    form, why = recommend_visual(lesson.topic)
    we_parts = []
    for we in lesson.worked_examples:
        steps = "\n".join(f"{i}. {s}" for i, s in enumerate(we.steps, start=1))
        labels = ", ".join(we.subgoals)
        we_parts.append(f"**{we.title}**" + (f"\n\nSubgoals: {labels}" if labels else "") + f"\n\n{steps}")
        if we.self_explanation_prompt:
            we_parts.append(f"Explain to yourself: {we.self_explanation_prompt}")
    counter = "\n".join(f"- {m.counterexample}" for m in lesson.misconceptions if m.counterexample.strip())
    misc = "\n".join(
        f"- **{m.misconception}**\n  - Ask: {m.probe_prompt}\n  - Repair: {m.repair_explanation}" for m in lesson.misconceptions
    )
    apps = tiers.get("tier_4", "") or lesson.far_transfer_prompt
    ladder = sorted(lesson.exercises, key=lambda e: e.rung)
    practice = "\n".join(f"{i}. ({ex.kind.replace('_', ' ')}) {ex.prompt}" for i, ex in enumerate(ladder, start=1))
    return {
        "topic": lesson.topic,
        "audience": lesson.audience,
        "learner_band": lesson.learner_band.value,
        "intuition": intuition or "(add an everyday starting point and where it stops working)",
        "definition": definition or "(add the precise definition)",
        "worked_examples": "\n\n".join(we_parts) or "(add a worked example)",
        "counterexample": counter or "(add a minimal case where the naive idea fails)",
        "visual": f"Draw a **{form}**: {why}.",
        "applications": apps or "(add where this is used)",
        "misconceptions": misc or "(add common mistakes and how to expose them)",
        "practice": practice or "(add practice from easy to transfer)",
    }


def render_concept_explanation(lesson: LessonPlanSpec, template: str = "") -> Tuple[str, Optional[str]]:
    return fill_template(template, _CONCEPT_FALLBACK, concept_values(lesson))


# -- assessment (assessment-designer) ---------------------------------------------------------

_KIND_WORDS = {
    "predict_trace": "Trace and predict",
    "parsons_2d": "Put the steps in order",
    "faded_completion": "Complete the solution",
    "modify_bughunt": "Find and fix the bug",
    "far_transfer": "Apply it to a new problem",
}


def render_assessment(lesson: LessonPlanSpec) -> Tuple[str, str]:
    """(learner version without answers, separate answer key with feedback and rubrics)."""
    last = lesson.objectives[-1] if lesson.objectives else None
    student = [f"# Practice: {lesson.topic}", "", f"_{lesson.audience}. Answer every question; show your reasoning._", ""]
    key = [f"# Answer key: {lesson.topic}", "", "_For the teacher. Do not share with learners before they answer._", ""]
    n = 0
    for poll in lesson.polls:
        n += 1
        letters = "ABCDEFGH"
        student += [f"## Question {n} (multiple choice)", "", poll.question, ""]
        student += [f"{letters[i]}. {o}" for i, o in enumerate(poll.options)]
        student.append("")
        right = next((letters[i] for i, o in enumerate(poll.options) if o == poll.correct_option), "?")
        key += [f"## Question {n}", "", f"**Answer:** {right}. {poll.correct_option}", "", f"Why: {poll.explanation or '(add an explanation)'}", ""]
        for i, o in enumerate(poll.options):
            if o != poll.correct_option:
                tag = poll.distractor_tags.get(o, "")
                key.append(f"- {letters[i]} suggests: {tag or '(misconception not tagged)'}")
        key += ["", f"Measures: {poll.learning_objective or (last.statement if last else '-')}", ""]
    for ex in sorted(lesson.exercises, key=lambda e: e.rung):
        n += 1
        student += [f"## Question {n} ({_KIND_WORDS.get(ex.kind, ex.kind)})", "", ex.prompt, ""]
        if ex.starter_or_blocks:
            blocks = list(ex.starter_or_blocks)
            if ex.kind == "parsons_2d":
                blocks = blocks[1::2] + blocks[0::2]  # deterministic shuffle so the order is not the answer
            student += [f"    {b}" for b in blocks] + [""]
        key += [f"## Question {n} (rung {ex.rung})", "", f"**Answer:** {ex.answer or '(add the answer)'}", "", f"Feedback: {ex.explanation or '(add feedback)'}", ""]
        if ex.rubric:
            key += [f"Rubric: {ex.rubric}", ""]
        key += [f"Measures: {last.statement if last else '-'}", ""]
    return "\n".join(student), "\n".join(key)


# -- lesson blueprint (technical-lesson-designer) ---------------------------------------------

_WHY = {
    "slides": "frames the question with one idea on screen",
    "split": "keeps the model and the code side by side so references stay in view",
    "code_full": "running code shows the real output instead of describing it",
    "whiteboard": "tracing by hand exposes the state the code hides",
    "poll": "every learner commits to an answer, which shows what to teach next",
}


def _slides_for_segment(seg_view: str, deck: Optional[Mapping[str, Any]]) -> List[str]:
    if not deck:
        return []
    want = {
        "slides": ("title", "bullets", "two_column", "citations"),
        "split": ("shapes_diagram", "two_column"),
        "code_full": ("code_compare", "chart_table"),
        "poll": ("poll",),
        "whiteboard": ("shapes_diagram",),
    }.get(seg_view, ())
    return [str(s.get("slide_id")) for s in deck.get("slides", []) if s.get("layout") in want][:3]


def build_blueprint(
    lesson: LessonPlanSpec,
    *,
    deck: Optional[Mapping[str, Any]] = None,
    code_files: Sequence[str] = (),
    board_file: str = "",
    videos: Sequence[VideoReference] = (),
    skills: Sequence[str] = (),
) -> Dict[str, Any]:
    """The minute-by-minute interactive lesson blueprint (matches blueprint.schema.json)."""
    form, why_visual = recommend_visual(lesson.topic)
    steps: List[Dict[str, Any]] = []
    t = 0
    poll_ids = [p.id for p in lesson.polls]
    for seg in lesson.segments:
        start, t = t, t + int(seg.duration_min)
        uses_code = "code" in seg.modalities and bool(code_files)
        step: Dict[str, Any] = {
            "start_min": start,
            "end_min": t,
            "phase": seg.title,
            "view_mode": seg.view_mode,
            "modalities": [m for m in seg.modalities if m != "code" or code_files],
            "slide_ids": _slides_for_segment(seg.view_mode, deck),
            "code_files": list(code_files) if uses_code else [],
            "teacher_move": "; ".join(seg.instructor_moves) or seg.title,
            "prediction_prompt": seg.prediction_prompt or ("Predict the output before we run it." if uses_code and seg.view_mode == "code_full" else ""),
            "check": seg.exit_gate or "Ask one learner to explain the last step.",
            "why": _WHY.get(seg.view_mode, "serves the objective"),
        }
        if "poll" in seg.modalities and poll_ids:
            step["poll_id"] = poll_ids[0]
        if ("whiteboard" in seg.modalities or "diagram" in seg.modalities) and board_file:
            step["board_file"] = board_file
            step["visual"] = f"{form}: {why_visual}"
        steps.append(step)
    if videos and steps:
        v = videos[0]
        steps[min(2, len(steps) - 1)]["modalities"].append("video")
        steps[min(2, len(steps) - 1)]["teacher_move"] += f"; short clip: {v.url} (ask a focus question first, check after)"
    return {
        "schema": 1,
        "title": lesson.title,
        "duration_min": int(lesson.duration_min),
        "learner_band": lesson.learner_band.value,
        "skills": list(skills),
        "steps": steps,
    }


def render_blueprint_markdown(bp: Mapping[str, Any]) -> str:
    lines = [f"# Lesson blueprint: {bp.get('title', '')}", "", f"{bp.get('duration_min')} minutes, {bp.get('learner_band')} learners.", ""]
    lines += ["| Min | Phase | View | Uses | Teacher move | Predict | Check | Why this view |", "|---|---|---|---|---|---|---|---|"]
    for s in bp.get("steps", []):
        uses = list(s.get("slide_ids", [])) + list(s.get("code_files", []))
        if s.get("poll_id"):
            uses.append(f"poll {s['poll_id']}")
        if s.get("board_file"):
            uses.append(s["board_file"])
        lines.append(
            f"| {s['start_min']}-{s['end_min']} | {_cell(s['phase'])} | {s['view_mode']} | {_cell(', '.join(uses) or '-')} "
            f"| {_cell(s['teacher_move'])} | {_cell(s.get('prediction_prompt') or '-')} | {_cell(s['check'])} | {_cell(s['why'])} |"
        )
    vis = next((s["visual"] for s in bp.get("steps", []) if s.get("visual")), "")
    if vis:
        lines += ["", f"Visual: {vis}."]
    return "\n".join(lines) + "\n"


# -- source register (research-media-curator) -------------------------------------------------


def render_source_register(sources: Sequence[ResearchSource], videos: Sequence[VideoReference], images: Sequence[Mapping[str, Any]] = ()) -> str:
    lines = ["# Source register", "", "Every source, where it came from (provenance), and whether anyone has fact-checked it. Unverified items must be checked before they are cited.", ""]
    lines += ["## References (other people's work)", "", "| Id | Title | By | Year | Provenance | Fact-checked | Licence / note |", "|---|---|---|---|---|---|---|"]
    for s in sources:
        title = f"[{_cell(s.title)}]({s.url})" if s.url else _cell(s.title)
        prov = s.provenance or s.source_type
        lines.append(
            f"| {s.id} | {title} | {_cell(s.author_or_institution)} | {_cell(s.year_or_date) or '-'} | {prov} "
            f"| {'yes' if s.fact_checked else '**no**'} | {_cell(s.license_note) or '-'} |"
        )
    if not sources:
        lines.append("| - | (no sources) | | | | | |")
    lines += ["", "## Videos (linked, not downloaded)", ""]
    if videos:
        for v in videos:
            when = f" from {v.start_time}" if v.start_time and v.start_time not in ("00:00", "0:00") else ""
            lines.append(f"- {v.id}: {v.url}{when} - {_cell(v.title)}; {_cell(v.license_note)}")
        lines.append("")
        lines.append("Start times come only from the link the teacher gave; none are guessed.")
    else:
        lines.append("- (none)")
    lines += ["", "## Original media made for this lesson", ""]
    if images:
        for img in images:
            lines.append(f"- {img.get('title') or 'Picture'}: {img.get('path', '')} - {img.get('provenance', '') or 'provenance missing'}")
    else:
        lines.append("- (none)")
    return "\n".join(lines) + "\n"


# -- storytelling (presentation-storytelling) -------------------------------------------------

STORY_STYLES = ("auto", "academic_lecture", "technical", "product", "research", "tutorial", "workshop", "demonstration", "concise_reference")
_AGENDA_STYLES = ("academic_lecture", "tutorial", "workshop")


def resolved_style(settings: StudioSettings, intent: str) -> str:
    s = settings.presentation_style if settings.presentation_style in STORY_STYLES else "auto"
    if s != "auto":
        return s
    teaching = intent in ("lesson_plan", "interactive_lesson", "complete_teaching_bundle", "concept_explanation")
    return "academic_lecture" if teaching else "technical"


def apply_storytelling(deck: DeckSpec, lesson: LessonPlanSpec, style: str, cfg: Mapping[str, Any]) -> List[str]:
    """Add the opening question and closing takeaway slides the arc needs; returns what changed."""
    changes: List[str] = []
    if style == "concise_reference" or not deck.slides:
        return changes
    ids = {s.slide_id for s in deck.slides}
    min_slides = int(cfg.get("agenda_min_slides", 6))
    if style in _AGENDA_STYLES and len(deck.slides) > min_slides and lesson.objectives and "s_question" not in ids:
        first_q = lesson.polls[0].question if lesson.polls else ""
        deck.slides.insert(
            1,
            SlideSpec(
                slide_id="s_question",
                layout="title",
                title=(first_q[:110] if first_q else f"What can {lesson.topic} do that we cannot do yet?"),
                subtitle="Make a guess before we start.",
                speaker_notes="Open with the question; let the room guess before anything is explained. By the end learners "
                "will be able to: " + " | ".join(o.statement for o in lesson.objectives[:3]),
            ),
        )
        changes.append("added a 'Today's question' slide after the title")
    if bool(cfg.get("require_closing", True)) and "s_takeaway" not in ids and lesson.structural_compression.strip():
        closing = next((i for i, s in enumerate(deck.slides) if s.layout == "citations"), len(deck.slides))
        already = any(s.title.strip() == lesson.structural_compression.strip() for s in deck.slides)
        if not already:
            sentence = " ".join(lesson.structural_compression.split())
            short = len(sentence) <= 110
            deck.slides.insert(
                closing,
                SlideSpec(
                    slide_id="s_takeaway",
                    layout="title",
                    title=sentence if short else "The one thing to remember",
                    subtitle=("Try next: " + " ".join(lesson.far_transfer_prompt.split())[:140]) if short and lesson.far_transfer_prompt.strip() else ("" if short else sentence[:220]),
                    speaker_notes="Say the one sentence, then give the transfer question as the last thing they hear. "
                    + (f"Transfer question: {lesson.far_transfer_prompt.strip()}" if lesson.far_transfer_prompt.strip() else ""),
                ),
            )
            changes.append("added a 'Key takeaway' closing slide")
    # never end on an empty-handed "questions?" slide
    for s in list(deck.slides):
        if re.fullmatch(r"\s*(any\s+)?questions\??\s*|\s*thank\s*you!?\s*", s.title, re.IGNORECASE) and not (s.bullets or s.code_blocks or s.chart or s.table):
            deck.slides.remove(s)
            changes.append(f"removed the empty '{s.title.strip()}' slide")
    return changes
