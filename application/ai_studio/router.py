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

_DURATION_RE = re.compile(r"\b(\d{1,3})\s*-?\s*(?:min|mins|minute|minutes)\b", re.IGNORECASE)


def _has(p: str, *phrases: str) -> bool:
    """Whole-word / whole-phrase match: "code" must not fire on "decode", "vote" on "devote"."""
    return any(re.search(r"(?<![\w+])" + re.escape(ph) + r"(?![\w+])", p) for ph in phrases)


def classify_intent(prompt: str, *, explicit_intent: IntentKind | None = None) -> IntentKind:
    """Route a user prompt to the minimal matching IntentKind."""
    if explicit_intent is not None:
        return explicit_intent
    p = prompt.lower().strip()
    if _has(p, "revise", "edit the existing", "edit existing", "update slide", "update the slide", "fix slide", "fix the slide", "rewrite slide"):
        return IntentKind.REVISE_EXISTING_ARTIFACT
    has_deck = _has(p, "deck", "powerpoint", "pptx", "slides", "presentation", "lecture")
    has_lesson = _has(p, "lesson plan", "speaker notes", "worked example", "worked examples", "misconception", "misconceptions")
    has_code = _has(p, "python", "c++", "cpp", "code", "live coding", "benchmark", "algorithm", "algorithms", "program")
    has_poll = _has(p, "poll", "polls", "conceptest", "vote")
    if has_deck and (has_lesson or has_code or has_poll or _has(p, "bundle")):
        return IntentKind.COMPLETE_TEACHING_BUNDLE
    if _has(p, "interactive lesson", "interactive session"):
        return IntentKind.INTERACTIVE_LESSON
    if _has(p, "video", "videos", "youtube", "timestamp", "timestamps"):
        return IntentKind.VIDEO_REFERENCE
    if _has(p, "research", "sources", "citations", "literature"):
        return IntentKind.RESEARCH
    if has_poll and not has_deck:
        return IntentKind.POLL
    if _has(p, "quiz", "assessment", "parsons", "rubric", "practice exercise", "practice exercises", "exam questions"):
        return IntentKind.ASSESSMENT
    if _has(p, "diagram", "whiteboard", "flowchart", "visual explanation"):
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
    wants_video = _has(p, "video", "videos", "youtube", "clip")
    wants_research = _has(p, "research", "cite", "citation", "citations", "source", "sources", "references")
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
        mods = ["pedagogy", "design", "deck", "diagram", "whiteboard", "poll", "assessment", "notes"]
        if _has(p, "python", "c++", "cpp", "code", "coding", "live coding", "program", "programming"):
            mods.insert(3, "code")  # "an interactive lesson ... with live coding" needs the code files
        if wants_video:
            mods.append("video_reference")
        return tuple(mods)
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
                default_value="",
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


_TOPIC_RE = re.compile(
    r"\b(?:on|about|of|explaining|explain|teach|teaching|introduce|introducing|covering|comparing|compare|contrasting)\s+"
    r"(?:the\s+|an?\s+|how\s+(?:to\s+)?)?(?P<topic>[^.;,:\n]+)",
    re.IGNORECASE,
)
# What ends a topic phrase: "eigenvalues for first-year students" -> "eigenvalues".
_TOPIC_STOP = re.compile(r"\s+(?:for|to|with|using|that|which|including|in\s+\d)\b.*$", re.IGNORECASE)


def _infer_topic_title(prompt: str) -> str:
    cleaned = " ".join(prompt.strip().split())
    if not cleaned:
        return "Untitled Technical Lesson"
    for m in _TOPIC_RE.finditer(cleaned):
        candidate = _TOPIC_STOP.sub("", m.group("topic")).strip(" -")
        if 3 <= len(candidate) <= 72:
            return candidate[0].upper() + candidate[1:]
    first = re.split(r"[.;:\n]", cleaned)[0].strip()
    if len(first) <= 72:
        return first
    # Cut at a word boundary, never mid-word, and say it was shortened.
    return first[:72].rsplit(" ", 1)[0].rstrip(" ,-") + "…"


def asked_minutes(request: StudioRequest) -> int:
    """The lesson length: what the teacher typed, else the setting."""
    typed = _DURATION_RE.search(request.prompt)
    if typed:
        return max(5, min(240, int(typed.group(1))))
    return int(request.settings.duration_min)


def plan_from_request(request: StudioRequest, *, auto_route: bool = True) -> StudioPlan:
    """Translate a StudioRequest into an inspectable StudioPlan."""
    intent = classify_intent(request.prompt, explicit_intent=None if auto_route else request.intent)
    modules = _modules_for_intent(intent, request.prompt)
    duration = asked_minutes(request)
    topic_title = _infer_topic_title(request.prompt)
    requires_research = "research" in modules or "video_reference" in modules or request.settings.require_citations
    requires_network = request.settings.provider_id != "local_offline" or request.settings.allow_external_research

    objectives = [
        LearningObjective(
            id="obj_1",
            statement=f"Trace a minimal example of {topic_title} by hand and predict its result before running it.",
            prerequisites=["Basic algebra and introductory programming"],
            evidence_tier="level_2_trace",
        ),
        LearningObjective(
            id="obj_2",
            statement=f"Apply the formal definition of {topic_title} and explain why a common misconception fails on an edge case.",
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
