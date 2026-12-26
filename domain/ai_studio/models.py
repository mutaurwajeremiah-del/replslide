"""Versioned domain models and intermediate representations for ReplSlide AI Studio."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

AI_STUDIO_SCHEMA_VERSION = 2


class IntentKind(str, Enum):
    PRESENTATION = "presentation"
    LESSON_PLAN = "lesson_plan"
    CONCEPT_EXPLANATION = "concept_explanation"
    CODE_EXAMPLE = "code_example"
    DIAGRAM = "diagram"
    ASSESSMENT = "assessment"
    POLL = "poll"
    RESEARCH = "research"
    VIDEO_REFERENCE = "video_reference"
    INTERACTIVE_LESSON = "interactive_lesson"
    COMPLETE_TEACHING_BUNDLE = "complete_teaching_bundle"
    REVISE_EXISTING_ARTIFACT = "revise_existing_artifact"


class TeachingMode(str, Enum):
    INTUITION_FIRST = "intuition_first"
    FORMAL_FIRST = "formal_first"
    WORKED_EXAMPLE = "worked_example"
    SOCRATIC = "socratic"
    DEMONSTRATION = "demonstration"
    PROBLEM_BASED = "problem_based"
    RETRIEVAL = "retrieval"
    TECHNICAL_WORKSHOP = "technical_workshop"


class LearnerBand(str, Enum):
    NOVICE = "novice"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"


class WorkspaceStage(str, Enum):
    CREATE = "create"
    PLAN = "plan"
    RESEARCH = "research"
    BUILD = "build"
    PREVIEW = "preview"
    VALIDATE = "validate"
    PACKAGE = "package"


class IssueSeverity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


def _is_list(value: Any) -> bool:
    """A JSON array. A bare string is a Sequence too, but must not be split into characters."""
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes))


def _split_extra(raw: Mapping[str, Any], known: set[str]) -> Dict[str, Any]:
    return {k: v for k, v in raw.items() if k not in known}


@dataclass
class ValidationIssue:
    code: str
    message: str
    severity: IssueSeverity = IssueSeverity.WARNING
    artifact_id: str = ""
    field_path: str = ""
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "code": self.code,
                "message": self.message,
                "severity": self.severity.value,
                "artifact_id": self.artifact_id,
                "field_path": self.field_path,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "ValidationIssue":
        known = {"code", "message", "severity", "artifact_id", "field_path"}
        sev_raw = str(raw.get("severity", "warning")).lower()
        try:
            sev = IssueSeverity(sev_raw)
        except ValueError:
            sev = IssueSeverity.WARNING
        return cls(
            code=str(raw.get("code", "")),
            message=str(raw.get("message", "")),
            severity=sev,
            artifact_id=str(raw.get("artifact_id", "")),
            field_path=str(raw.get("field_path", "")),
            extra=_split_extra(raw, known),
        )


@dataclass
class ValidationReport:
    ok: bool
    summary: str = ""
    issues: List[ValidationIssue] = field(default_factory=list)
    checked_utc: str = ""
    structure_ok: Optional[bool] = None
    structure_checked: bool = True  # False while nothing is built, so there was nothing to check
    skills_checked: List[str] = field(default_factory=list)
    checks_run: int = 0
    content_approved: bool = False
    content_approved_utc: str = ""
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        if self.structure_ok is None:
            self.structure_ok = bool(self.ok)

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == IssueSeverity.ERROR)

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == IssueSeverity.WARNING)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "ok": self.ok,
                "structure_ok": bool(self.structure_ok),
                "structure_checked": bool(self.structure_checked),
                "summary": self.summary,
                "issues": [i.to_dict() for i in self.issues],
                "checked_utc": self.checked_utc,
                "skills_checked": list(self.skills_checked),
                "checks_run": int(self.checks_run),
                "content_approved": bool(self.content_approved),
                "content_approved_utc": self.content_approved_utc,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "ValidationReport":
        known = {
            "ok",
            "structure_ok",
            "structure_checked",
            "summary",
            "issues",
            "checked_utc",
            "skills_checked",
            "checks_run",
            "content_approved",
            "content_approved_utc",
        }
        issues = [
            ValidationIssue.from_dict(x)
            for x in raw.get("issues", [])
            if isinstance(x, Mapping)
        ]
        ok = bool(raw.get("ok", True))
        raw_skills = raw.get("skills_checked")
        return cls(
            ok=ok,
            summary=str(raw.get("summary", "")),
            issues=issues,
            checked_utc=str(raw.get("checked_utc", "")),
            structure_ok=bool(raw.get("structure_ok", ok)),
            structure_checked=bool(raw.get("structure_checked", True)),
            skills_checked=[str(x) for x in raw_skills] if _is_list(raw_skills) else [],
            checks_run=int(raw.get("checks_run", 0) or 0),
            content_approved=bool(raw.get("content_approved", False)),
            content_approved_utc=str(raw.get("content_approved_utc", "")),
            extra=_split_extra(raw, known),
        )


# Picture services ("same" = the text provider draws them) and the fallback choices.
IMAGE_PROVIDERS: Tuple[str, ...] = ("same_as_text", "cloudflare", "pollinations", "openai_compatible", "gemini")
IMAGE_FALLBACKS: Tuple[str, ...] = ("none", "pollinations", "cloudflare", "openai_compatible", "gemini")
TEXT_FALLBACKS: Tuple[str, ...] = ("none", "local_offline", "gemini", "openai_compatible", "anthropic", "ollama_local")

_KEY_PREFIXES = ("AIza", "sk-", "sk_", "sk-ant-", "gsk_", "hf_", "pk_")


def looks_like_api_key(text: str) -> bool:
    """True when a value typed as a model name is really an API key (a common mix-up)."""
    t = (text or "").strip()
    if not t or " " in t:
        return False
    if t.startswith(_KEY_PREFIXES) and len(t) >= 20:
        return True
    # model ids are short and readable (gemini-2.5-flash, gpt-4o-mini); keys are long random runs
    return len(t) >= 32 and not re.search(r"[-./:]", t) and bool(re.search(r"\d", t)) and bool(re.search(r"[A-Za-z]", t))


#: The teacher's own words for each choice, and the setting each one takes the place of.
OWN_WORDS = ("level_note", "approach_note", "style_note", "depth_note", "tone_note", "activity_note")
OWN_WORDS_MAX = 160


def tidy_words(text: str) -> str:
    """One short line, so own words can never look like another part of the request."""
    return " ".join(str(text or "").split())[:OWN_WORDS_MAX].strip()


@dataclass
class StudioSettings:
    audience: str = "First-year university students"
    subject: str = "Computer Science & Mathematics"
    learner_band: LearnerBand = LearnerBand.NOVICE
    duration_min: int = 50
    technical_depth: str = "balanced"
    tone: str = "clear_academic"
    language: str = "en"
    design_theme: str = "studio_light"
    teaching_mode: TeachingMode = TeachingMode.INTUITION_FIRST
    interactivity_level: str = "high"
    #: auto | academic_lecture | technical | product | research | tutorial | workshop | demonstration | concise_reference
    presentation_style: str = "auto"
    #: the teacher's own words about their class; sent with requests, and shown in the consent box
    class_notes: str = ""
    # Own words written under "Custom"; the listed choice next to each stays as the nearest one.
    level_note: str = ""
    approach_note: str = ""
    style_note: str = ""
    depth_note: str = ""
    tone_note: str = ""
    activity_note: str = ""
    output_artifacts: List[str] = field(
        default_factory=lambda: [
            "deck",
            "lesson_plan",
            "code",
            "diagram",
            "poll",
            "assessment",
            "notes",
        ]
    )
    require_citations: bool = True
    provider_id: str = "local_offline"
    model_id: str = ""
    endpoint: str = ""
    image_provider: str = "same_as_text"
    image_fallback: str = "none"
    fallback_provider: str = "none"
    allow_external_research: bool = False
    allow_external_transmission: bool = False
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "audience": self.audience,
                "subject": self.subject,
                "learner_band": self.learner_band.value,
                "duration_min": int(self.duration_min),
                "technical_depth": self.technical_depth,
                "tone": self.tone,
                "language": self.language,
                "design_theme": self.design_theme,
                "teaching_mode": self.teaching_mode.value,
                "interactivity_level": self.interactivity_level,
                "presentation_style": self.presentation_style,
                "class_notes": self.class_notes,
                **{name: getattr(self, name) for name in OWN_WORDS},
                "output_artifacts": list(self.output_artifacts),
                "require_citations": bool(self.require_citations),
                "provider_id": self.provider_id,
                "model_id": self.model_id,
                "endpoint": self.endpoint,
                "image_provider": self.image_provider,
                "image_fallback": self.image_fallback,
                "fallback_provider": self.fallback_provider,
                "allow_external_research": bool(self.allow_external_research),
                "allow_external_transmission": bool(self.allow_external_transmission),
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "StudioSettings":
        known = {
            *OWN_WORDS,
            "audience",
            "subject",
            "learner_band",
            "duration_min",
            "technical_depth",
            "tone",
            "language",
            "design_theme",
            "teaching_mode",
            "interactivity_level",
            "presentation_style",
            "class_notes",
            "output_artifacts",
            "require_citations",
            "provider_id",
            "model_id",
            "endpoint",
            "image_provider",
            "image_fallback",
            "fallback_provider",
            "allow_external_research",
            "allow_external_transmission",
        }
        try:
            band = LearnerBand(str(raw.get("learner_band", "novice")))
        except ValueError:
            band = LearnerBand.NOVICE
        try:
            mode = TeachingMode(str(raw.get("teaching_mode", "intuition_first")))
        except ValueError:
            mode = TeachingMode.INTUITION_FIRST
        artifacts = raw.get("output_artifacts")
        out_arts = (
            [str(x) for x in artifacts]
            if isinstance(artifacts, Sequence) and not isinstance(artifacts, (str, bytes))
            else ["deck", "lesson_plan", "code", "diagram", "poll", "assessment", "notes"]
        )
        return cls(
            audience=str(raw.get("audience", "First-year university students")),
            subject=str(raw.get("subject", "Computer Science & Mathematics")),
            learner_band=band,
            duration_min=max(5, int(raw.get("duration_min", 50))),
            technical_depth=str(raw.get("technical_depth", "balanced")),
            tone=str(raw.get("tone", "clear_academic")),
            language=str(raw.get("language", "en")),
            design_theme=str(raw.get("design_theme", "studio_light")),
            teaching_mode=mode,
            interactivity_level=str(raw.get("interactivity_level", "high")),
            presentation_style=str(raw.get("presentation_style", "auto")),
            class_notes=str(raw.get("class_notes", "")),
            **{name: str(raw.get(name) or "") for name in OWN_WORDS},
            output_artifacts=out_arts,
            require_citations=bool(raw.get("require_citations", True)),
            provider_id=str(raw.get("provider_id", "local_offline")),
            model_id=str(raw.get("model_id", "")),
            endpoint=str(raw.get("endpoint", "")),
            image_provider=str(raw.get("image_provider", "same_as_text")),
            image_fallback=str(raw.get("image_fallback", "none")),
            fallback_provider=str(raw.get("fallback_provider", "none")),
            allow_external_research=bool(raw.get("allow_external_research", False)),
            allow_external_transmission=bool(raw.get("allow_external_transmission", False)),
            extra=_split_extra(raw, known),
        )


@dataclass
class StudioRequest:
    prompt: str
    intent: IntentKind = IntentKind.COMPLETE_TEACHING_BUNDLE
    settings: StudioSettings = field(default_factory=StudioSettings)
    target_artifact_id: str = ""
    attached_files: List[str] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "prompt": self.prompt,
                "intent": self.intent.value,
                "settings": self.settings.to_dict(),
                "target_artifact_id": self.target_artifact_id,
                "attached_files": list(self.attached_files),
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "StudioRequest":
        known = {"prompt", "intent", "settings", "target_artifact_id", "attached_files"}
        try:
            intent = IntentKind(str(raw.get("intent", "complete_teaching_bundle")))
        except ValueError:
            intent = IntentKind.COMPLETE_TEACHING_BUNDLE
        settings_raw = raw.get("settings")
        settings = StudioSettings.from_dict(settings_raw) if isinstance(settings_raw, Mapping) else StudioSettings()
        attached = [str(x) for x in raw.get("attached_files", [])] if _is_list(raw.get("attached_files")) else []
        return cls(
            prompt=str(raw.get("prompt", "")),
            intent=intent,
            settings=settings,
            target_artifact_id=str(raw.get("target_artifact_id", "")),
            attached_files=attached,
            extra=_split_extra(raw, known),
        )


@dataclass
class MissingInfoQuestion:
    key: str
    question: str
    choices: List[str] = field(default_factory=list)
    default_value: str = ""
    required: bool = False


@dataclass
class ResearchSource:
    id: str
    title: str
    author_or_institution: str
    url: str = ""
    year_or_date: str = ""
    source_type: str = "reference"
    license_note: str = ""
    verified: bool = False
    summary: str = ""
    provenance: str = ""
    fact_checked: Optional[bool] = None
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        if self.fact_checked is None:
            self.fact_checked = bool(self.verified)
        else:
            self.verified = bool(self.fact_checked)
            self.fact_checked = bool(self.fact_checked)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "id": self.id,
                "title": self.title,
                "author_or_institution": self.author_or_institution,
                "url": self.url,
                "year_or_date": self.year_or_date,
                "source_type": self.source_type,
                "license_note": self.license_note,
                "provenance": self.provenance,
                "fact_checked": bool(self.fact_checked),
                "verified": bool(self.verified),
                "summary": self.summary,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "ResearchSource":
        known = {
            "id",
            "title",
            "author_or_institution",
            "url",
            "year_or_date",
            "source_type",
            "license_note",
            "provenance",
            "fact_checked",
            "verified",
            "summary",
        }
        has_fc = "fact_checked" in raw and raw.get("fact_checked") is not None
        fc_val: Optional[bool] = bool(raw["fact_checked"]) if has_fc else None
        return cls(
            id=str(raw.get("id", "")),
            title=str(raw.get("title", "")),
            author_or_institution=str(raw.get("author_or_institution", "")),
            url=str(raw.get("url", "")),
            year_or_date=str(raw.get("year_or_date", "")),
            source_type=str(raw.get("source_type", "reference")),
            license_note=str(raw.get("license_note", "")),
            verified=bool(raw.get("verified", False)),
            summary=str(raw.get("summary", "")),
            provenance=str(raw.get("provenance", "")),
            fact_checked=fc_val,
            extra=_split_extra(raw, known),
        )


@dataclass
class VideoReference:
    id: str
    title: str
    creator: str
    url: str
    start_time: str = "00:00"
    end_time: str = ""
    published_date: str = ""
    description: str = ""
    is_external_link: bool = True
    local_asset_path: str = ""
    requires_internet: bool = True
    license_note: str = ""
    pedagogical_focus: str = ""
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "id": self.id,
                "title": self.title,
                "creator": self.creator,
                "url": self.url,
                "start_time": self.start_time,
                "end_time": self.end_time,
                "published_date": self.published_date,
                "description": self.description,
                "is_external_link": bool(self.is_external_link),
                "local_asset_path": self.local_asset_path,
                "requires_internet": bool(self.requires_internet),
                "license_note": self.license_note,
                "pedagogical_focus": self.pedagogical_focus,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "VideoReference":
        known = {
            "id",
            "title",
            "creator",
            "url",
            "start_time",
            "end_time",
            "published_date",
            "description",
            "is_external_link",
            "local_asset_path",
            "requires_internet",
            "license_note",
            "pedagogical_focus",
        }
        return cls(
            id=str(raw.get("id", "")),
            title=str(raw.get("title", "")),
            creator=str(raw.get("creator", "")),
            url=str(raw.get("url", "")),
            start_time=str(raw.get("start_time", "00:00")),
            end_time=str(raw.get("end_time", "")),
            published_date=str(raw.get("published_date", "")),
            description=str(raw.get("description", "")),
            is_external_link=bool(raw.get("is_external_link", True)),
            local_asset_path=str(raw.get("local_asset_path", "")),
            requires_internet=bool(raw.get("requires_internet", True)),
            license_note=str(raw.get("license_note", "")),
            pedagogical_focus=str(raw.get("pedagogical_focus", "")),
            extra=_split_extra(raw, known),
        )


@dataclass
class ClaimRecord:
    claim: str
    source_ids: List[str] = field(default_factory=list)
    status: str = "unverified"  # grounded (checked against a cited source) | unverified | inferred
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update({"claim": self.claim, "source_ids": list(self.source_ids), "status": self.status})
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "ClaimRecord":
        known = {"claim", "source_ids", "status"}
        return cls(
            claim=str(raw.get("claim", "")),
            source_ids=[str(x) for x in raw.get("source_ids", [])] if _is_list(raw.get("source_ids")) else [],
            status=str(raw.get("status", "unverified")),
            extra=_split_extra(raw, known),
        )


@dataclass
class LearningObjective:
    id: str
    statement: str
    prerequisites: List[str] = field(default_factory=list)
    evidence_tier: str = "level_2_trace"
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "id": self.id,
                "statement": self.statement,
                "prerequisites": list(self.prerequisites),
                "evidence_tier": self.evidence_tier,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "LearningObjective":
        known = {"id", "statement", "prerequisites", "evidence_tier"}
        return cls(
            id=str(raw.get("id", "")),
            statement=str(raw.get("statement", "")),
            prerequisites=[str(x) for x in raw.get("prerequisites", [])] if _is_list(raw.get("prerequisites")) else [],
            evidence_tier=str(raw.get("evidence_tier", "level_2_trace")),
            extra=_split_extra(raw, known),
        )


@dataclass
class LessonSegment:
    phase_id: str
    title: str
    duration_min: int
    view_mode: str  # slides | split | code_full | whiteboard | poll
    modalities: List[str] = field(default_factory=list)
    objective_ids: List[str] = field(default_factory=list)
    instructor_moves: List[str] = field(default_factory=list)
    exit_gate: str = ""
    prediction_prompt: str = ""
    scaffold_note: str = ""
    scaffold_removal: str = ""
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "phase_id": self.phase_id,
                "title": self.title,
                "duration_min": int(self.duration_min),
                "view_mode": self.view_mode,
                "modalities": list(self.modalities),
                "objective_ids": list(self.objective_ids),
                "instructor_moves": list(self.instructor_moves),
                "exit_gate": self.exit_gate,
                "prediction_prompt": self.prediction_prompt,
                "scaffold_note": self.scaffold_note,
                "scaffold_removal": self.scaffold_removal,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "LessonSegment":
        known = {
            "phase_id",
            "title",
            "duration_min",
            "view_mode",
            "modalities",
            "objective_ids",
            "instructor_moves",
            "exit_gate",
            "prediction_prompt",
            "scaffold_note",
            "scaffold_removal",
        }
        return cls(
            phase_id=str(raw.get("phase_id", "")),
            title=str(raw.get("title", "")),
            duration_min=max(1, int(raw.get("duration_min", 5))),
            view_mode=str(raw.get("view_mode", "slides")),
            modalities=[str(x) for x in raw.get("modalities", [])] if _is_list(raw.get("modalities")) else [],
            objective_ids=[str(x) for x in raw.get("objective_ids", [])] if _is_list(raw.get("objective_ids")) else [],
            instructor_moves=[str(x) for x in raw.get("instructor_moves", [])] if _is_list(raw.get("instructor_moves")) else [],
            exit_gate=str(raw.get("exit_gate", "")),
            prediction_prompt=str(raw.get("prediction_prompt", "")),
            scaffold_note=str(raw.get("scaffold_note", "")),
            scaffold_removal=str(raw.get("scaffold_removal", "")),
            extra=_split_extra(raw, known),
        )


@dataclass
class WorkedExample:
    id: str
    title: str
    tier: str
    subgoals: List[str] = field(default_factory=list)
    steps: List[str] = field(default_factory=list)
    contrasting_case: str = ""
    self_explanation_prompt: str = ""
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "id": self.id,
                "title": self.title,
                "tier": self.tier,
                "subgoals": list(self.subgoals),
                "steps": list(self.steps),
                "contrasting_case": self.contrasting_case,
                "self_explanation_prompt": self.self_explanation_prompt,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "WorkedExample":
        known = {"id", "title", "tier", "subgoals", "steps", "contrasting_case", "self_explanation_prompt"}
        return cls(
            id=str(raw.get("id", "")),
            title=str(raw.get("title", "")),
            tier=str(raw.get("tier", "tier_2")),
            subgoals=[str(x) for x in raw.get("subgoals", [])] if _is_list(raw.get("subgoals")) else [],
            steps=[str(x) for x in raw.get("steps", [])] if _is_list(raw.get("steps")) else [],
            contrasting_case=str(raw.get("contrasting_case", "")),
            self_explanation_prompt=str(raw.get("self_explanation_prompt", "")),
            extra=_split_extra(raw, known),
        )


@dataclass
class MisconceptionCheck:
    id: str
    misconception: str
    category: str  # syntactic | conceptual | strategic
    probe_prompt: str
    counterexample: str
    repair_explanation: str
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "id": self.id,
                "misconception": self.misconception,
                "category": self.category,
                "probe_prompt": self.probe_prompt,
                "counterexample": self.counterexample,
                "repair_explanation": self.repair_explanation,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "MisconceptionCheck":
        known = {"id", "misconception", "category", "probe_prompt", "counterexample", "repair_explanation"}
        return cls(
            id=str(raw.get("id", "")),
            misconception=str(raw.get("misconception", "")),
            category=str(raw.get("category", "conceptual")),
            probe_prompt=str(raw.get("probe_prompt", "")),
            counterexample=str(raw.get("counterexample", "")),
            repair_explanation=str(raw.get("repair_explanation", "")),
            extra=_split_extra(raw, known),
        )


@dataclass
class FormativeQuestion:
    id: str
    rung: int  # 1..5
    kind: str  # predict_trace | parsons_2d | faded_completion | modify_bughunt | far_transfer
    prompt: str
    starter_or_blocks: List[str] = field(default_factory=list)
    answer: str = ""
    explanation: str = ""
    rubric: str = ""
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "id": self.id,
                "rung": int(self.rung),
                "kind": self.kind,
                "prompt": self.prompt,
                "starter_or_blocks": list(self.starter_or_blocks),
                "answer": self.answer,
                "explanation": self.explanation,
                "rubric": self.rubric,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "FormativeQuestion":
        known = {"id", "rung", "kind", "prompt", "starter_or_blocks", "answer", "explanation", "rubric"}
        return cls(
            id=str(raw.get("id", "")),
            rung=max(1, min(5, int(raw.get("rung", 1)))),
            kind=str(raw.get("kind", "predict_trace")),
            prompt=str(raw.get("prompt", "")),
            starter_or_blocks=[str(x) for x in raw.get("starter_or_blocks", [])] if _is_list(raw.get("starter_or_blocks")) else [],
            answer=str(raw.get("answer", "")),
            explanation=str(raw.get("explanation", "")),
            rubric=str(raw.get("rubric", "")),
            extra=_split_extra(raw, known),
        )


@dataclass
class PollSpec:
    id: str
    question: str
    kind: str = "predict"  # predict | first_minute | exit_ticket (domain.polls.KINDS)
    options: List[str] = field(default_factory=list)
    distractor_tags: Dict[str, str] = field(default_factory=dict)
    correct_option: str = ""
    learning_objective: str = ""
    explanation: str = ""
    mazur_branches: Dict[str, str] = field(default_factory=dict)
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "id": self.id,
                "question": self.question,
                "kind": self.kind,
                "options": list(self.options),
                "distractor_tags": dict(self.distractor_tags),
                "correct_option": self.correct_option,
                "learning_objective": self.learning_objective,
                "explanation": self.explanation,
                "mazur_branches": dict(self.mazur_branches),
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "PollSpec":
        known = {
            "id",
            "question",
            "kind",
            "options",
            "distractor_tags",
            "correct_option",
            "learning_objective",
            "explanation",
            "mazur_branches",
        }
        return cls(
            id=str(raw.get("id", "")),
            question=str(raw.get("question", "")),
            kind=str(raw.get("kind", "predict")),
            options=[str(x) for x in raw.get("options", [])] if _is_list(raw.get("options")) else [],
            distractor_tags={str(k): str(v) for k, v in raw.get("distractor_tags", {}).items()} if isinstance(raw.get("distractor_tags"), Mapping) else {},
            correct_option=str(raw.get("correct_option", "")),
            learning_objective=str(raw.get("learning_objective", "")),
            explanation=str(raw.get("explanation", "")),
            mazur_branches={str(k): str(v) for k, v in raw.get("mazur_branches", {}).items()} if isinstance(raw.get("mazur_branches"), Mapping) else {},
            extra=_split_extra(raw, known),
        )


@dataclass
class LessonPlanSpec:
    title: str
    topic: str
    audience: str
    learner_band: LearnerBand
    teaching_mode: TeachingMode
    duration_min: int
    objectives: List[LearningObjective] = field(default_factory=list)
    prerequisites: List[str] = field(default_factory=list)
    segments: List[LessonSegment] = field(default_factory=list)
    tier_explanations: Dict[str, str] = field(default_factory=dict)
    worked_examples: List[WorkedExample] = field(default_factory=list)
    misconceptions: List[MisconceptionCheck] = field(default_factory=list)
    exercises: List[FormativeQuestion] = field(default_factory=list)
    polls: List[PollSpec] = field(default_factory=list)
    instructor_notes: str = ""
    student_explanation: str = ""
    structural_compression: str = ""
    far_transfer_prompt: str = ""
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "title": self.title,
                "topic": self.topic,
                "audience": self.audience,
                "learner_band": self.learner_band.value,
                "teaching_mode": self.teaching_mode.value,
                "duration_min": int(self.duration_min),
                "objectives": [o.to_dict() for o in self.objectives],
                "prerequisites": list(self.prerequisites),
                "segments": [s.to_dict() for s in self.segments],
                "tier_explanations": dict(self.tier_explanations),
                "worked_examples": [w.to_dict() for w in self.worked_examples],
                "misconceptions": [m.to_dict() for m in self.misconceptions],
                "exercises": [e.to_dict() for e in self.exercises],
                "polls": [p.to_dict() for p in self.polls],
                "instructor_notes": self.instructor_notes,
                "student_explanation": self.student_explanation,
                "structural_compression": self.structural_compression,
                "far_transfer_prompt": self.far_transfer_prompt,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "LessonPlanSpec":
        known = {
            "title",
            "topic",
            "audience",
            "learner_band",
            "teaching_mode",
            "duration_min",
            "objectives",
            "prerequisites",
            "segments",
            "tier_explanations",
            "worked_examples",
            "misconceptions",
            "exercises",
            "polls",
            "instructor_notes",
            "student_explanation",
            "structural_compression",
            "far_transfer_prompt",
        }
        try:
            band = LearnerBand(str(raw.get("learner_band", "novice")))
        except ValueError:
            band = LearnerBand.NOVICE
        try:
            mode = TeachingMode(str(raw.get("teaching_mode", "intuition_first")))
        except ValueError:
            mode = TeachingMode.INTUITION_FIRST
        return cls(
            title=str(raw.get("title", "")),
            topic=str(raw.get("topic", "")),
            audience=str(raw.get("audience", "")),
            learner_band=band,
            teaching_mode=mode,
            duration_min=max(5, int(raw.get("duration_min", 50))),
            objectives=[LearningObjective.from_dict(x) for x in raw.get("objectives", []) if isinstance(x, Mapping)],
            prerequisites=[str(x) for x in raw.get("prerequisites", [])] if _is_list(raw.get("prerequisites")) else [],
            segments=[LessonSegment.from_dict(x) for x in raw.get("segments", []) if isinstance(x, Mapping)],
            tier_explanations={str(k): str(v) for k, v in raw.get("tier_explanations", {}).items()} if isinstance(raw.get("tier_explanations"), Mapping) else {},
            worked_examples=[WorkedExample.from_dict(x) for x in raw.get("worked_examples", []) if isinstance(x, Mapping)],
            misconceptions=[MisconceptionCheck.from_dict(x) for x in raw.get("misconceptions", []) if isinstance(x, Mapping)],
            exercises=[FormativeQuestion.from_dict(x) for x in raw.get("exercises", []) if isinstance(x, Mapping)],
            polls=[PollSpec.from_dict(x) for x in raw.get("polls", []) if isinstance(x, Mapping)],
            instructor_notes=str(raw.get("instructor_notes", "")),
            student_explanation=str(raw.get("student_explanation", "")),
            structural_compression=str(raw.get("structural_compression", "")),
            far_transfer_prompt=str(raw.get("far_transfer_prompt", "")),
            extra=_split_extra(raw, known),
        )


@dataclass
class CodeArtifactSpec:
    id: str
    language: str
    runtime_assumptions: str
    file_name: str
    project_rel_path: str
    purpose: str
    learning_objective: str
    source_code: str
    dependencies: List[str] = field(default_factory=list)
    io_contract: str = ""
    example_io: str = ""
    validation_cases: List[Dict[str, str]] = field(default_factory=list)
    design_explanation: str = ""
    known_limitations: str = ""
    test_file_rel_path: str = ""
    test_source_code: str = ""
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "id": self.id,
                "language": self.language,
                "runtime_assumptions": self.runtime_assumptions,
                "file_name": self.file_name,
                "project_rel_path": self.project_rel_path,
                "purpose": self.purpose,
                "learning_objective": self.learning_objective,
                "source_code": self.source_code,
                "dependencies": list(self.dependencies),
                "io_contract": self.io_contract,
                "example_io": self.example_io,
                "validation_cases": [dict(c) for c in self.validation_cases],
                "design_explanation": self.design_explanation,
                "known_limitations": self.known_limitations,
                "test_file_rel_path": self.test_file_rel_path,
                "test_source_code": self.test_source_code,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "CodeArtifactSpec":
        known = {
            "id",
            "language",
            "runtime_assumptions",
            "file_name",
            "project_rel_path",
            "purpose",
            "learning_objective",
            "source_code",
            "dependencies",
            "io_contract",
            "example_io",
            "validation_cases",
            "design_explanation",
            "known_limitations",
            "test_file_rel_path",
            "test_source_code",
        }
        return cls(
            id=str(raw.get("id", "")),
            language=str(raw.get("language", "python")),
            runtime_assumptions=str(raw.get("runtime_assumptions", "")),
            file_name=str(raw.get("file_name", "")),
            project_rel_path=str(raw.get("project_rel_path", "")),
            purpose=str(raw.get("purpose", "")),
            learning_objective=str(raw.get("learning_objective", "")),
            source_code=str(raw.get("source_code", "")),
            dependencies=[str(x) for x in raw.get("dependencies", [])] if _is_list(raw.get("dependencies")) else [],
            io_contract=str(raw.get("io_contract", "")),
            example_io=str(raw.get("example_io", "")),
            validation_cases=[dict(c) for c in raw.get("validation_cases", []) if isinstance(c, Mapping)],
            design_explanation=str(raw.get("design_explanation", "")),
            known_limitations=str(raw.get("known_limitations", "")),
            test_file_rel_path=str(raw.get("test_file_rel_path", "")),
            test_source_code=str(raw.get("test_source_code", "")),
            extra=_split_extra(raw, known),
        )


@dataclass
class DiagramNode:
    id: str
    label: str
    x: float
    y: float
    width: float = 140.0
    height: float = 64.0
    kind: str = "rect"  # rect | ellipse
    color_token: str = "accent"


@dataclass
class DiagramEdge:
    source_id: str
    target_id: str
    label: str = ""
    color_token: str = "text"


@dataclass
class DiagramSpec:
    id: str
    title: str
    caption: str = ""
    nodes: List[DiagramNode] = field(default_factory=list)
    edges: List[DiagramEdge] = field(default_factory=list)
    equations: List[str] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "id": self.id,
                "title": self.title,
                "caption": self.caption,
                "nodes": [
                    {
                        "id": n.id,
                        "label": n.label,
                        "x": n.x,
                        "y": n.y,
                        "width": n.width,
                        "height": n.height,
                        "kind": n.kind,
                        "color_token": n.color_token,
                    }
                    for n in self.nodes
                ],
                "edges": [
                    {
                        "source_id": e.source_id,
                        "target_id": e.target_id,
                        "label": e.label,
                        "color_token": e.color_token,
                    }
                    for e in self.edges
                ],
                "equations": list(self.equations),
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "DiagramSpec":
        known = {"id", "title", "caption", "nodes", "edges", "equations"}
        nodes = [
            DiagramNode(
                id=str(n.get("id", "")),
                label=str(n.get("label", "")),
                x=float(n.get("x", 0.0)),
                y=float(n.get("y", 0.0)),
                width=float(n.get("width", 140.0)),
                height=float(n.get("height", 64.0)),
                kind=str(n.get("kind", "rect")),
                color_token=str(n.get("color_token", "accent")),
            )
            for n in raw.get("nodes", [])
            if isinstance(n, Mapping)
        ]
        edges = [
            DiagramEdge(
                source_id=str(e.get("source_id", "")),
                target_id=str(e.get("target_id", "")),
                label=str(e.get("label", "")),
                color_token=str(e.get("color_token", "text")),
            )
            for e in raw.get("edges", [])
            if isinstance(e, Mapping)
        ]
        return cls(
            id=str(raw.get("id", "")),
            title=str(raw.get("title", "")),
            caption=str(raw.get("caption", "")),
            nodes=nodes,
            edges=edges,
            equations=[str(x) for x in raw.get("equations", [])] if _is_list(raw.get("equations")) else [],
            extra=_split_extra(raw, known),
        )


@dataclass
class ArtifactProvenance:
    artifact_id: str
    artifact_kind: str
    request_summary: str
    spec_path: str = ""
    output_path: str = ""
    provider_id: str = "local_offline"
    model_id: str = ""
    source_ids: List[str] = field(default_factory=list)
    third_party_attributions: List[str] = field(default_factory=list)
    created_utc: str = ""
    revision: int = 1
    validation: Optional[ValidationReport] = None
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "artifact_id": self.artifact_id,
                "artifact_kind": self.artifact_kind,
                "request_summary": self.request_summary,
                "spec_path": self.spec_path,
                "output_path": self.output_path,
                "provider_id": self.provider_id,
                "model_id": self.model_id,
                "source_ids": list(self.source_ids),
                "third_party_attributions": list(self.third_party_attributions),
                "created_utc": self.created_utc,
                "revision": int(self.revision),
                "validation": self.validation.to_dict() if self.validation else None,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "ArtifactProvenance":
        known = {
            "artifact_id",
            "artifact_kind",
            "request_summary",
            "spec_path",
            "output_path",
            "provider_id",
            "model_id",
            "source_ids",
            "third_party_attributions",
            "created_utc",
            "revision",
            "validation",
        }
        val_raw = raw.get("validation")
        return cls(
            artifact_id=str(raw.get("artifact_id", "")),
            artifact_kind=str(raw.get("artifact_kind", "")),
            request_summary=str(raw.get("request_summary", "")),
            spec_path=str(raw.get("spec_path", "")),
            output_path=str(raw.get("output_path", "")),
            provider_id=str(raw.get("provider_id", "local_offline")),
            model_id=str(raw.get("model_id", "")),
            source_ids=[str(x) for x in raw.get("source_ids", [])] if _is_list(raw.get("source_ids")) else [],
            third_party_attributions=[str(x) for x in raw.get("third_party_attributions", [])] if _is_list(raw.get("third_party_attributions")) else [],
            created_utc=str(raw.get("created_utc", "")),
            revision=max(1, int(raw.get("revision", 1))),
            validation=ValidationReport.from_dict(val_raw) if isinstance(val_raw, Mapping) else None,
            extra=_split_extra(raw, known),
        )


@dataclass
class StudioPlan:
    plan_id: str
    title: str
    intent: IntentKind
    selected_modules: Tuple[str, ...]
    missing_questions: List[MissingInfoQuestion] = field(default_factory=list)
    objectives: List[LearningObjective] = field(default_factory=list)
    artifact_targets: List[str] = field(default_factory=list)
    requires_research: bool = False
    requires_network: bool = False
    estimated_duration_min: int = 50
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "plan_id": self.plan_id,
                "title": self.title,
                "intent": self.intent.value,
                "selected_modules": list(self.selected_modules),
                "missing_questions": [
                    {
                        "key": q.key,
                        "question": q.question,
                        "choices": list(q.choices),
                        "default_value": q.default_value,
                        "required": q.required,
                    }
                    for q in self.missing_questions
                ],
                "objectives": [o.to_dict() for o in self.objectives],
                "artifact_targets": list(self.artifact_targets),
                "requires_research": bool(self.requires_research),
                "requires_network": bool(self.requires_network),
                "estimated_duration_min": int(self.estimated_duration_min),
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "StudioPlan":
        known = {
            "plan_id",
            "title",
            "intent",
            "selected_modules",
            "missing_questions",
            "objectives",
            "artifact_targets",
            "requires_research",
            "requires_network",
            "estimated_duration_min",
        }
        try:
            intent = IntentKind(str(raw.get("intent", "complete_teaching_bundle")))
        except ValueError:
            intent = IntentKind.COMPLETE_TEACHING_BUNDLE
        mq = [
            MissingInfoQuestion(
                key=str(q.get("key", "")),
                question=str(q.get("question", "")),
                choices=[str(c) for c in q.get("choices", [])],
                default_value=str(q.get("default_value", "")),
                required=bool(q.get("required", False)),
            )
            for q in raw.get("missing_questions", [])
            if isinstance(q, Mapping)
        ]
        return cls(
            plan_id=str(raw.get("plan_id", "")),
            title=str(raw.get("title", "")),
            intent=intent,
            selected_modules=tuple(str(x) for x in raw.get("selected_modules", ())),
            missing_questions=mq,
            objectives=[LearningObjective.from_dict(x) for x in raw.get("objectives", []) if isinstance(x, Mapping)],
            artifact_targets=[str(x) for x in raw.get("artifact_targets", [])],
            requires_research=bool(raw.get("requires_research", False)),
            requires_network=bool(raw.get("requires_network", False)),
            estimated_duration_min=max(1, int(raw.get("estimated_duration_min", 50))),
            extra=_split_extra(raw, known),
        )


@dataclass
class StudioProjectState:
    schema_version: int = AI_STUDIO_SCHEMA_VERSION
    stage: WorkspaceStage = WorkspaceStage.CREATE
    request: Optional[StudioRequest] = None
    plan: Optional[StudioPlan] = None
    sources: List[ResearchSource] = field(default_factory=list)
    video_references: List[VideoReference] = field(default_factory=list)
    claims: List[ClaimRecord] = field(default_factory=list)
    lesson_plan: Optional[LessonPlanSpec] = None
    code_artifacts: List[CodeArtifactSpec] = field(default_factory=list)
    diagrams: List[DiagramSpec] = field(default_factory=list)
    deck_spec_dict: Optional[Dict[str, Any]] = None
    built_files: Dict[str, str] = field(default_factory=dict)
    provenance: List[ArtifactProvenance] = field(default_factory=list)
    validation: Optional[ValidationReport] = None
    extra: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "schema_version": int(self.schema_version),
                "stage": self.stage.value,
                "request": self.request.to_dict() if self.request else None,
                "plan": self.plan.to_dict() if self.plan else None,
                "sources": [s.to_dict() for s in self.sources],
                "video_references": [v.to_dict() for v in self.video_references],
                "claims": [c.to_dict() for c in self.claims],
                "lesson_plan": self.lesson_plan.to_dict() if self.lesson_plan else None,
                "code_artifacts": [c.to_dict() for c in self.code_artifacts],
                "diagrams": [d.to_dict() for d in self.diagrams],
                "deck_spec_dict": self.deck_spec_dict,
                "built_files": dict(self.built_files),
                "provenance": [p.to_dict() for p in self.provenance],
                "validation": self.validation.to_dict() if self.validation else None,
            }
        )
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "StudioProjectState":
        migrated = migrate_studio_state(dict(raw))
        known = {
            "schema_version",
            "stage",
            "request",
            "plan",
            "sources",
            "video_references",
            "claims",
            "lesson_plan",
            "code_artifacts",
            "diagrams",
            "deck_spec_dict",
            "built_files",
            "provenance",
            "validation",
        }
        try:
            stage = WorkspaceStage(str(migrated.get("stage", "create")))
        except ValueError:
            stage = WorkspaceStage.CREATE
        req_raw = migrated.get("request")
        plan_raw = migrated.get("plan")
        lp_raw = migrated.get("lesson_plan")
        val_raw = migrated.get("validation")
        deck_raw = migrated.get("deck_spec_dict")
        return cls(
            schema_version=int(migrated.get("schema_version", AI_STUDIO_SCHEMA_VERSION)),
            stage=stage,
            request=StudioRequest.from_dict(req_raw) if isinstance(req_raw, Mapping) else None,
            plan=StudioPlan.from_dict(plan_raw) if isinstance(plan_raw, Mapping) else None,
            sources=[ResearchSource.from_dict(x) for x in migrated.get("sources", []) if isinstance(x, Mapping)],
            video_references=[VideoReference.from_dict(x) for x in migrated.get("video_references", []) if isinstance(x, Mapping)],
            claims=[ClaimRecord.from_dict(x) for x in migrated.get("claims", []) if isinstance(x, Mapping)],
            lesson_plan=LessonPlanSpec.from_dict(lp_raw) if isinstance(lp_raw, Mapping) else None,
            code_artifacts=[CodeArtifactSpec.from_dict(x) for x in migrated.get("code_artifacts", []) if isinstance(x, Mapping)],
            diagrams=[DiagramSpec.from_dict(x) for x in migrated.get("diagrams", []) if isinstance(x, Mapping)],
            deck_spec_dict=dict(deck_raw) if isinstance(deck_raw, Mapping) else None,
            built_files={str(k): str(v) for k, v in migrated.get("built_files", {}).items()} if isinstance(migrated.get("built_files"), Mapping) else {},
            provenance=[ArtifactProvenance.from_dict(x) for x in migrated.get("provenance", []) if isinstance(x, Mapping)],
            validation=ValidationReport.from_dict(val_raw) if isinstance(val_raw, Mapping) else None,
            extra=_split_extra(migrated, known),
        )


def migrate_studio_state(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Migrate older StudioProjectState payloads forward safely."""
    out = dict(raw)
    ver = out.get("schema_version", 1)
    if not isinstance(ver, int) or isinstance(ver, bool) or ver < 1:
        ver = 1
    sources = out.get("sources")
    if isinstance(sources, list):
        migrated_sources: List[Any] = []
        for item in sources:
            if not isinstance(item, Mapping):
                migrated_sources.append(item)
                continue
            s = dict(item)
            sid = str(s.get("id", ""))
            stype = str(s.get("source_type", ""))
            needs_mig = ver < 2 or not str(s.get("provenance", "")).strip()
            if needs_mig:
                if stype == "teacher_material" or sid.startswith("teacher_file_"):
                    s["provenance"] = s.get("provenance") or "teacher"
                    s["fact_checked"] = False
                    s["verified"] = False
                elif sid.startswith("commons_"):
                    s["provenance"] = s.get("provenance") or "wikimedia_commons"
                    s["fact_checked"] = False
                    s["verified"] = False
                elif sid.startswith("web_"):
                    found_by = str(s.get("found_by", "")).strip()
                    s["provenance"] = s.get("provenance") or (f"web_search:{found_by}" if found_by else "web_search")
                    fc = bool(s.get("fact_checked", s.get("verified", False)))
                    s["fact_checked"] = fc
                    s["verified"] = fc
                elif stype == "library_reference":
                    s["provenance"] = s.get("provenance") or "library"
                    fc = bool(s.get("fact_checked", s.get("verified", False)))
                    s["fact_checked"] = fc
                    s["verified"] = fc
                elif stype == "model_suggested":
                    s["provenance"] = s.get("provenance") or "model_suggested"
                    fc = bool(s.get("fact_checked", s.get("verified", False)))
                    s["fact_checked"] = fc
                    s["verified"] = fc
                else:
                    s["provenance"] = s.get("provenance") or (stype or "unknown")
                    fc = bool(s.get("fact_checked", s.get("verified", False)))
                    s["fact_checked"] = fc
                    s["verified"] = fc
            migrated_sources.append(s)
        out["sources"] = migrated_sources
    out["schema_version"] = max(ver, AI_STUDIO_SCHEMA_VERSION)
    return out
