"""Intent router and minimal missing-info planner for ReplSlide AI Studio."""
from __future__ import annotations

import re
import uuid
from typing import List, Tuple

from domain.ai_studio.models import (
    IntentKind,
    LearningObjective,
    MissingInfoQuestion,
    StudioPlan,
    StudioRequest,
)

_DURATION_RE = re.compile(r"\b(\d{1,3})\s*(?:min|minute|minutes)\b", re.IGNORECASE)


def classify_intent(prompt: str, *, explicit_intent: IntentKind | None = None) -> IntentKind:
    """Route a user prompt to the minimal matching IntentKind."""
    if explicit_intent is not None:
        return explicit_intent
    p = prompt.lower().strip()
    if any(k in p for k in ("revise ", "edit existing", "update slide", "fix slide", "refactor ")):
        return IntentKind.REVISE_EXISTING_ARTIFACT
    has_deck = any(k in p for k in ("deck", "powerpoint", "pptx", "slides", "presentation", "lecture"))
    has_lesson = any(k in p for k in ("lesson plan", "speaker notes", "worked example", "misconception"))
    has_code = any(k in p for k in ("python", "c++", "code", "demo", "benchmark", "algorithm"))
    has_poll = any(k in p for k in ("poll", "conceptest", "vote"))
    if has_deck and (has_lesson or has_code or has_poll or "bundle" in p):
        return IntentKind.COMPLETE_TEACHING_BUNDLE
    if "interactive lesson" in p:
        return IntentKind.INTERACTIVE_LESSON
    if "video" in p or "youtube" in p or "timestamp" in p:
        return IntentKind.VIDEO_REFERENCE
    if "research" in p or "sources" in p or "citations" in p:
        return IntentKind.RESEARCH
    if has_poll and not has_deck:
        return IntentKind.POLL
    if any(k in p for k in ("quiz", "assessment", "parsons", "rubric", "practice exercise")):
        return IntentKind.ASSESSMENT
    if any(k in p for k in ("diagram", "whiteboard", "flowchart", "visual explanation")):
        return IntentKind.DIAGRAM
    if has_code and not has_deck and not has_lesson:
        return IntentKind.CODE_EXAMPLE
    if has_lesson and not has_deck:
        return IntentKind.LESSON_PLAN
    if has_deck:
        return IntentKind.PRESENTATION
    return IntentKind.CONCEPT_EXPLANATION


def _modules_for_intent(intent: IntentKind, prompt: str) -> Tuple[str, ...]:
    p = prompt.lower()
    wants_video = any(k in p for k in ("video", "youtube", "clip"))
    wants_research = any(k in p for k in ("research", "cite", "citation", "source"))
    if intent == IntentKind.CONCEPT_EXPLANATION:
        return ("pedagogy", "notes")
    if intent == IntentKind.CODE_EXAMPLE:
        return ("code", "notes")
    if intent == IntentKind.DIAGRAM:
        return ("diagram", "whiteboard")
    if intent == IntentKind.POLL:
        return ("poll", "pedagogy")
    if intent == IntentKind.ASSESSMENT:
        return ("assessment", "pedagogy", "notes")
    if intent == IntentKind.RESEARCH:
        return ("research", "notes")
    if intent == IntentKind.VIDEO_REFERENCE:
        return ("video_reference", "research")
    if intent == IntentKind.LESSON_PLAN:
        mods = ["pedagogy", "notes", "assessment"]
        if wants_research:
            mods.append("research")
        return tuple(mods)
    if intent == IntentKind.PRESENTATION:
        mods = ["design", "deck", "notes"]
        if wants_video:
            mods.extend(["video_reference", "research"])
        elif wants_research:
            mods.append("research")
        return tuple(mods)
    if intent == IntentKind.INTERACTIVE_LESSON:
        return ("pedagogy", "design", "deck", "diagram", "whiteboard", "poll", "assessment", "notes")
    if intent == IntentKind.REVISE_EXISTING_ARTIFACT:
        return ("revise",)
    # COMPLETE_TEACHING_BUNDLE
    mods = ["pedagogy", "design", "deck", "code", "diagram", "whiteboard", "poll", "assessment", "notes"]
    if wants_video or wants_research:
        mods.insert(0, "research")
    if wants_video:
        mods.append("video_reference")
    return tuple(mods)


def _artifact_targets_for_modules(modules: Tuple[str, ...]) -> List[str]:
    mapping = {
        "deck": "presentation/deck.pptx",
        "code": "src/ (Python & C++ + tests)",
        "diagram": "whiteboards/concept_diagram.board.json",
        "poll": "polls/conceptest_poll.json",
        "assessment": "notes/exercises_and_rubric.md",
        "notes": "notes/lesson_plan_and_notes.md",
        "research": "notes/source_register.md",
        "video_reference": "notes/video_references.json",
    }
    out: List[str] = []
    for m in modules:
        if m in mapping and mapping[m] not in out:
            out.append(mapping[m])
    return out


def identify_missing_info(request: StudioRequest) -> List[MissingInfoQuestion]:
    """Ask only for genuinely missing essential parameters."""
    questions: List[MissingInfoQuestion] = []
    p = request.prompt.strip()
    if len(p) < 8:
        questions.append(
            MissingInfoQuestion(
                key="topic",
                question="What core topic or concept should this teaching artifact cover?",
                default_value="Eigenvalues and Eigenvectors",
                required=True,
            )
        )
    if request.intent in (
        IntentKind.PRESENTATION,
        IntentKind.LESSON_PLAN,
        IntentKind.INTERACTIVE_LESSON,
        IntentKind.COMPLETE_TEACHING_BUNDLE,
    ):
        if not request.settings.audience.strip():
            questions.append(
                MissingInfoQuestion(
                    key="audience",
                    question="Who is the target audience and what prior knowledge can be assumed?",
                    choices=["CS1 / First-year beginners", "Intermediate undergrads", "Advanced / Graduate"],
                    default_value="First-year university students",
                    required=False,
                )
            )
    return questions


def _infer_topic_title(prompt: str) -> str:
    cleaned = " ".join(prompt.strip().split())
    if not cleaned:
        return "Untitled Technical Lesson"
    m = re.search(r"(?:lecture|lesson|presentation|explain|teach|demo|on|about)\s+(?:on|about)?\s*([^.;,\n]+)", cleaned, re.IGNORECASE)
    if m:
        candidate = m.group(1).strip()
        if 3 <= len(candidate) <= 72:
            return candidate[0].upper() + candidate[1:]
    return cleaned[:72]


def plan_from_request(request: StudioRequest, *, auto_route: bool = True) -> StudioPlan:
    """Translate a StudioRequest into an inspectable StudioPlan."""
    intent = classify_intent(request.prompt, explicit_intent=None if auto_route else request.intent)
    modules = _modules_for_intent(intent, request.prompt)
    duration = request.settings.duration_min
    m_dur = _DURATION_RE.search(request.prompt)
    if m_dur:
        duration = max(5, min(240, int(m_dur.group(1))))
    topic_title = _infer_topic_title(request.prompt)
    requires_research = "research" in modules or "video_reference" in modules or request.settings.require_citations
    requires_network = request.settings.provider_id != "local_offline" or request.settings.allow_external_research

    objectives = [
        LearningObjective(
            id="obj_1",
            statement=f"Build intuition and a concrete notional model for {topic_title}.",
            prerequisites=["Basic algebra and introductory programming"],
            evidence_tier="level_2_trace",
        ),
        LearningObjective(
            id="obj_2",
            statement=f"Apply formal definitions and verify edge cases/misconceptions in {topic_title}.",
            prerequisites=["obj_1"],
            evidence_tier="level_3_diagnosis_transfer",
        ),
    ]
    return StudioPlan(
        plan_id=f"plan_{uuid.uuid4().hex[:8]}",
        title=topic_title,
        intent=intent,
        selected_modules=modules,
        missing_questions=identify_missing_info(request),
        objectives=objectives,
        artifact_targets=_artifact_targets_for_modules(modules),
        requires_research=requires_research,
        requires_network=requires_network,
        estimated_duration_min=duration,
    )
