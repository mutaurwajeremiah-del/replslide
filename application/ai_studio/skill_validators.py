"""Offline validators named in skill manifests (Qt-free).

Each validator takes a :class:`SkillCheckContext` and the skill's settings and returns
``ValidationIssue`` records. Codes start with ``SKILL_`` and messages with the skill's name, so
the Validate tab shows which skill raised them. Validators never change artifacts.
"""
from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
from xml.etree import ElementTree as ET

from application.ai_studio.diagram_layouts import node_count
from domain.ai_studio import json_schema_lite
from domain.ai_studio.deck_spec import DeckSpec, contrast_ratio
from domain.ai_studio.models import (
    IssueSeverity,
    LessonPlanSpec,
    StudioProjectState,
    StudioSettings,
    ValidationIssue,
)

E, W, I = IssueSeverity.ERROR, IssueSeverity.WARNING, IssueSeverity.INFO


@dataclass
class SkillCheckContext:
    state: StudioProjectState
    deck: Optional[DeckSpec] = None
    settings: StudioSettings = field(default_factory=StudioSettings)
    intent: str = ""
    #: the skills' folders (schemas are read from them)
    schema_dirs: Dict[str, Path] = field(default_factory=dict)
    #: the teacher's attached files, which a slide may cite by name
    files: Tuple[str, ...] = ()
    _slide_text: Optional[List[str]] = None

    @property
    def lesson(self) -> Optional[LessonPlanSpec]:
        return self.state.lesson_plan

    @property
    def pptx(self) -> Optional[Path]:
        p = self.state.built_files.get("pptx")
        return Path(p) if p else None

    def slide_texts(self) -> List[str]:
        """All text runs of each slide in the built PPTX, in slide order ([] if none)."""
        if self._slide_text is None:
            self._slide_text = []
            if self.pptx is not None and self.pptx.is_file():
                try:
                    with zipfile.ZipFile(self.pptx) as zf:
                        i = 1
                        while f"ppt/slides/slide{i}.xml" in zf.namelist():
                            root = ET.fromstring(zf.read(f"ppt/slides/slide{i}.xml"))
                            runs = [el.text or "" for el in root.iter() if el.tag.endswith("}t")]
                            self._slide_text.append(" ".join(" ".join(runs).split()))
                            i += 1
                except (zipfile.BadZipFile, ET.ParseError, OSError):
                    self._slide_text = []
        return self._slide_text


Validator = Callable[[SkillCheckContext, Mapping[str, Any]], List[ValidationIssue]]
VALIDATORS: Dict[str, Validator] = {}
_OWNER: Dict[str, str] = {}


def validator(name: str, owner: str) -> Callable[[Validator], Validator]:
    def deco(fn: Validator) -> Validator:
        VALIDATORS[name] = fn
        _OWNER[name] = owner
        return fn

    return deco


def _issue(owner: str, code: str, msg: str, sev: IssueSeverity, artifact: str = "", path: str = "") -> ValidationIssue:
    return ValidationIssue(f"SKILL_{code}", f"[{owner}] {msg}", sev, artifact, path)


def _norm(s: str) -> str:
    return " ".join(str(s).split()).lower()


# -- presentation-design ---------------------------------------------------------------------

D = "Presentation Design"


@validator("design.slide_density", D)
def _design_density(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    if ctx.deck is None:
        return []
    limit = int(cfg.get("max_prose_words", 40))
    out = []
    for i, s in enumerate(ctx.deck.slides, start=1):
        if s.layout in ("citations", "title") or s.hidden:
            continue  # hidden slides are teacher-only and never projected
        n = s.prose_word_count()
        cap = int(limit * 1.5) if s.layout == "poll" else limit  # a poll needs room for its options
        if n > cap:
            out.append(_issue(D, "DESIGN_DENSITY", f"Slide {i} ('{s.title[:50]}') has {n} words of prose; the limit is {cap}. Move detail to the speaker notes or split the slide.", W, s.slide_id))
    return out


@validator("design.layout_variety", D)
def _design_variety(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    if ctx.deck is None or len(ctx.deck.slides) < 3:
        return []
    max_run = int(cfg.get("max_same_layout_run", 2))
    out: List[ValidationIssue] = []
    run, prev = 0, ""
    for i, s in enumerate(ctx.deck.slides, start=1):
        run = run + 1 if s.layout == prev else 1
        prev = s.layout
        if run == max_run + 1:
            out.append(_issue(D, "DESIGN_LAYOUT_RUN", f"Slides {i - max_run}-{i} all use the '{s.layout}' layout (limit {max_run} in a row). Give one of them a different job.", W, s.slide_id))
    content = [s for s in ctx.deck.slides if s.layout not in ("title", "citations") and not s.hidden]
    if len(content) >= 5:
        share = sum(1 for s in content if s.layout == "bullets") / len(content)
        cap = float(cfg.get("max_bullet_share", 0.4))
        if share > cap + 1e-9:
            out.append(_issue(D, "DESIGN_BULLET_HEAVY", f"{share:.0%} of content slides are bullet lists (limit {cap:.0%}). Use a diagram, comparison or chart where the content allows.", W))
    return out


_LABEL_EXEMPT = ("title", "citations", "poll")


@validator("design.action_titles", D)
def _design_titles(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    if ctx.deck is None or not bool(cfg.get("require_action_titles", True)):
        return []
    labels = [f"{i} ('{s.title}')" for i, s in enumerate(ctx.deck.slides, start=1) if s.layout not in _LABEL_EXEMPT and len(s.title.split()) < 3]
    if not labels:
        return []
    return [_issue(D, "DESIGN_LABEL_TITLES", "Slide(s) " + ", ".join(labels[:6]) + " have label titles. A full-sentence title that states the point reads better.", I)]


@validator("design.theme_contrast", D)
def _design_contrast(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    if ctx.deck is None:
        return []
    th = ctx.deck.theme
    out = []
    for label, fg, bg, need in (
        ("muted text", th.muted_hex, th.bg_hex, 4.5),
        ("accent", th.accent_hex, th.bg_hex, 3.0),
        ("code text", th.text_hex, th.code_bg_hex, 4.5),
    ):
        r = contrast_ratio(fg, bg)
        if r < need:
            out.append(_issue(D, "DESIGN_CONTRAST", f"Theme '{th.name}': {label} contrast is {r:.1f}:1 (needs {need}:1).", W, "theme"))
    return out


# -- presentation-storytelling ---------------------------------------------------------------

ST = "Presentation Storytelling"


@validator("story.arc", ST)
def _story_arc(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    if ctx.deck is None or not ctx.deck.slides:
        return []
    from application.ai_studio.skill_builders import resolved_style

    out = []
    style = resolved_style(ctx.settings, ctx.intent)
    if ctx.deck.slides[0].layout != "title":
        out.append(_issue(ST, "STORY_NO_OPENING", "The deck does not open with a title slide that names the question.", W, ctx.deck.slides[0].slide_id))
    for s in ctx.deck.slides:
        if re.fullmatch(r"\s*(any\s+)?questions\??\s*|\s*thank\s*you!?\s*", s.title, re.IGNORECASE):
            out.append(_issue(ST, "STORY_EMPTY_ENDING", f"'{s.title}' slide: end on the one sentence to remember instead.", W, s.slide_id))
    if style != "concise_reference" and bool(cfg.get("require_closing", True)):
        compression = _norm(ctx.lesson.structural_compression) if ctx.lesson else ""
        has_close = any(s.slide_id == "s_takeaway" or (compression and compression[:40] in _norm(" ".join([s.title, *s.bullets]))) for s in ctx.deck.slides[1:])
        if not has_close:
            out.append(_issue(ST, "STORY_NO_CLOSING", "No closing slide states the one sentence learners should remember.", W))
    return out


# -- visual-explainer ------------------------------------------------------------------------

V = "Visual Explainer"


@validator("visual.diagram_budget", V)
def _visual_budget(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    limit = int(cfg.get("max_initial_nodes", 9))
    out = []
    for d in ctx.state.diagrams:
        ids = {n.id for n in d.nodes}
        if len(d.nodes) > limit:
            out.append(_issue(V, "VISUAL_TOO_MANY_NODES", f"Diagram '{d.title}' shows {len(d.nodes)} nodes at once (limit {limit}); reveal it in steps.", W, d.id))
        if any(not n.label.strip() for n in d.nodes):
            out.append(_issue(V, "VISUAL_UNLABELLED", f"Diagram '{d.title}' has a node without a label.", W, d.id))
        for e in d.edges:
            if e.source_id not in ids or e.target_id not in ids:
                out.append(_issue(V, "VISUAL_BROKEN_EDGE", f"Diagram '{d.title}' has an arrow to a missing node ({e.source_id} -> {e.target_id}).", E, d.id))
    if ctx.deck is not None:
        for i, s in enumerate(ctx.deck.slides, start=1):
            nodes = node_count(s.shapes)
            if s.layout == "shapes_diagram" and nodes > limit:
                out.append(_issue(V, "VISUAL_TOO_MANY_NODES", f"Slide {i} diagram has {nodes} labelled shapes (limit {limit}); reveal it in steps.", W, s.slide_id))
            if s.chart is not None and s.chart.series and not (s.chart.x_axis_label.strip() and s.chart.y_axis_label.strip()):
                out.append(_issue(V, "VISUAL_AXIS_LABELS", f"Slide {i} chart '{s.chart.title}' needs labelled axes with units.", W, s.slide_id))
    return out


# -- pptx-builder ----------------------------------------------------------------------------

B = "PPTX Builder"


@validator("builder.rebuildable_source", B)
def _builder_source(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    if ctx.pptx is None or not bool(cfg.get("keep_spec_beside_pptx", True)):
        return []
    spec_path = ctx.state.built_files.get("deckspec", "")
    if not spec_path or not Path(spec_path).is_file():
        return [_issue(B, "BUILDER_NO_SOURCE", "The deck's DeckSpec source file is missing, so the deck cannot be rebuilt.", E, "deck_pptx")]
    if Path(spec_path).parent != ctx.pptx.parent:
        return [_issue(B, "BUILDER_SOURCE_ELSEWHERE", f"The DeckSpec is not next to the deck ({spec_path}).", W, "deck_pptx")]
    try:
        saved = DeckSpec.from_dict(json.loads(Path(spec_path).read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        return [_issue(B, "BUILDER_SOURCE_UNREADABLE", f"The DeckSpec next to the deck cannot be read: {exc}", E, "deck_pptx")]
    if ctx.deck is not None and [s.title for s in saved.slides] != [s.title for s in ctx.deck.slides]:
        return [_issue(B, "BUILDER_SOURCE_STALE", "The DeckSpec next to the deck does not match the current deck; rebuild it.", W, "deck_pptx")]
    return []


@validator("builder.spec_schema", B)
def _builder_schema(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    schema_file = ctx.schema_dirs.get("replslide.pptx-builder", Path()) / "schemas" / "deckspec.schema.json"
    if ctx.deck is None or not schema_file.is_file():
        return []
    schema = json.loads(schema_file.read_text(encoding="utf-8"))
    errs = json_schema_lite.check(ctx.deck.to_dict(), schema)
    return [_issue(B, "BUILDER_SCHEMA", f"DeckSpec does not match its schema: {e}", E, "deck_spec") for e in errs[:10]]


def _local_missing(path_or_url: str) -> bool:
    p = path_or_url.strip()
    return bool(p) and not re.match(r"^[a-z]+://", p, re.IGNORECASE) and not Path(p).is_file()


@validator("builder.missing_assets", B)
def _builder_assets(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    if ctx.deck is None:
        return []
    out = []
    for i, s in enumerate(ctx.deck.slides, start=1):
        if s.image is not None and _local_missing(s.image.path_or_url):
            out.append(_issue(B, "BUILDER_MISSING_ASSET", f"Slide {i} picture file is missing: {s.image.path_or_url}", E, s.slide_id))
        if s.media is not None and s.media.local_path and _local_missing(s.media.local_path):
            out.append(_issue(B, "BUILDER_MISSING_ASSET", f"Slide {i} video file is missing: {s.media.local_path}", E, s.slide_id))
    return out


# -- pptx-visual-qa --------------------------------------------------------------------------

Q = "PPTX Visual QA"


@validator("qa.content_retention", Q)
def _qa_retention(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    if ctx.deck is None or ctx.pptx is None:
        return []
    texts = ctx.slide_texts()
    if not texts:
        return []
    out = []
    known = {s.id for s in ctx.state.sources}
    for i, s in enumerate(ctx.deck.slides, start=1):
        if i > len(texts):
            break
        body = texts[i - 1].lower()
        if s.title.strip() and _norm(s.title)[:60] not in body:
            out.append(_issue(Q, "QA_TITLE_LOST", f"Slide {i} title '{s.title[:50]}' is not in the built slide.", E, s.slide_id))
        lost = [b for b in [*s.bullets, *s.right_bullets] if b.strip() and _norm(b)[:40] not in body]
        if lost:
            out.append(_issue(Q, "QA_TEXT_LOST", f"Slide {i}: {len(lost)} line(s) of the source are missing from the built slide (first: '{lost[0][:50]}').", W, s.slide_id))
        # a slide may name the teacher's own file, or a page or line range of it
        unknown = [c for c in s.citations if c not in known and not any(c == f or c.startswith(f + ",") for f in ctx.files)]
        if unknown and known:
            out.append(_issue(Q, "QA_BROKEN_CITATION", f"Slide {i} cites unknown source(s): {', '.join(unknown[:4])}.", W, s.slide_id))
    return out


@validator("qa.empty_slides", Q)
def _qa_empty(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    out = []
    if ctx.deck is not None:
        for i, s in enumerate(ctx.deck.slides, start=1):
            has_body = any([s.subtitle.strip(), s.bullets, s.right_bullets, s.code_blocks, s.table, s.chart, s.shapes, s.equations, s.image, s.media])
            if not s.title.strip() and not has_body:
                out.append(_issue(Q, "QA_EMPTY_SLIDE", f"Slide {i} is empty.", E, s.slide_id))
            elif not has_body and s.layout not in ("title",):
                out.append(_issue(Q, "QA_TITLE_ONLY", f"Slide {i} ('{s.title[:40]}') has a title and nothing else.", W, s.slide_id))
    texts = ctx.slide_texts()
    for i, t in enumerate(texts, start=1):
        if not t.strip():
            out.append(_issue(Q, "QA_EMPTY_SLIDE", f"Built slide {i} has no text at all.", W, f"slide_{i}"))
    return out


@validator("qa.missing_assets", Q)
def _qa_assets(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    out = []
    for img in ctx.state.extra.get("images", []):
        p = str(img.get("path", ""))
        if p and _local_missing(p):
            out.append(_issue(Q, "QA_MISSING_ASSET", f"Picture '{img.get('title') or p}' is no longer on disk: {p}", E, "images"))
    return out


@validator("qa.rendered_inspection", Q)
def _qa_rendered(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    if ctx.pptx is None or not ctx.pptx.is_file():
        return []
    rep = ctx.state.extra.get("render_qa")
    fresh = isinstance(rep, Mapping) and rep.get("pptx") == str(ctx.pptx) and float(rep.get("pptx_mtime", -1)) == ctx.pptx.stat().st_mtime
    if not fresh:
        if not bool(cfg.get("require_rendered_inspection", True)):
            return []
        return [_issue(Q, "QA_NOT_INSPECTED", "Slides not visually inspected yet. Use 'Render && Inspect Slides' (needs PowerPoint) and look at the pictures before calling the deck finished.", W, "deck_pptx")]
    if rep.get("status") != "rendered":
        return [_issue(Q, "QA_RENDER_UNAVAILABLE", f"Slides could not be rendered: {rep.get('message', 'unknown reason')}. Open the deck in PowerPoint and check each slide by eye.", W, "deck_pptx")]
    out = []
    for f in rep.get("findings", []):
        sev = {"error": E, "warning": W}.get(str(f.get("severity")), I)
        out.append(_issue(Q, str(f.get("code", "QA_RENDER")), f"Rendered slide {f.get('slide')}: {f.get('message')}", sev, f"slide_{f.get('slide')}"))
    return out


# -- master-teacher --------------------------------------------------------------------------

T = "Master Teacher"
_OBSERVABLE = (
    "trace", "predict", "compute", "calculate", "implement", "write", "explain", "compare", "apply", "verify", "identify",
    "derive", "prove", "solve", "classify", "debug", "fix", "construct", "design", "evaluate", "analyse", "analyze",
    "state", "describe", "distinguish", "estimate", "measure", "justify", "diagnose", "build", "choose", "convert", "use",
    "list", "define", "contrast", "test", "sketch", "draw", "translate", "interpret", "refactor", "modify", "run",
)
_VAGUE = ("understand", "know", "learn about", "appreciate", "be aware", "be familiar", "get a feel", "grasp", "intuition", "notional model", "gain insight")


def _leading_observable(words: List[str]) -> bool:
    """An observable verb leads the objective ("Trace ... to build intuition" is fine;
    "Build intuition ..." is not)."""
    return bool(words) and (words[0] in _OBSERVABLE and words[0] not in ("build", "use", "list"))


@validator("teach.objectives_measurable", T)
def _teach_objectives(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    if ctx.lesson is None:
        return []
    out = []
    for o in ctx.lesson.objectives:
        words = re.findall(r"[a-z]+", o.statement.lower())
        observable = any(w in _OBSERVABLE or w.rstrip("s") in _OBSERVABLE for w in words)
        vague = any(v in o.statement.lower() for v in _VAGUE)
        if not observable or (vague and not _leading_observable(words)):
            out.append(_issue(T, "TEACH_VAGUE_OBJECTIVE", f"Objective {o.id} ('{o.statement[:70]}') has no observable verb such as trace, predict, implement or explain.", W, o.id))
    return out


@validator("teach.evidence_of_mastery", T)
def _teach_evidence(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    if ctx.lesson is None or not bool(cfg.get("require_evidence_per_objective", True)):
        return []
    from application.ai_studio.skill_builders import evidence_map

    out = []
    for ev in evidence_map(ctx.lesson):
        if ev.status in ("not_covered", "exposed"):
            what = "is not taught in any segment" if ev.status == "not_covered" else "is explained but never checked"
            out.append(_issue(T, "TEACH_EXPOSURE_ONLY", f"Objective {ev.objective_id} {what}; add a poll, prediction or task that would show a learner can do it.", W, ev.objective_id))
    return out


# -- lesson-planner --------------------------------------------------------------------------

LP = "Lesson Planner"


@validator("plan.timing", LP)
def _plan_timing(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    if ctx.lesson is None or not ctx.lesson.segments:
        return []
    total = sum(int(s.duration_min) for s in ctx.lesson.segments)
    want = int(ctx.lesson.duration_min)
    tol = max(1.0, want * int(cfg.get("timing_tolerance_pct", 10)) / 100.0)
    out = []
    if abs(total - want) > tol:
        out.append(_issue(LP, "PLAN_TIMING", f"Blocks add up to {total} min but the lesson is {want} min.", W, "lesson_plan"))
    for s in ctx.lesson.segments:
        if int(s.duration_min) <= 0:
            out.append(_issue(LP, "PLAN_ZERO_BLOCK", f"Block '{s.title}' has no time.", E, s.phase_id))
    return out


@validator("plan.sequence", LP)
def _plan_sequence(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    les = ctx.lesson
    if les is None:
        return []
    out = []
    known = {o.id for o in les.objectives}
    for s in les.segments:
        if not any(o in known for o in s.objective_ids):
            out.append(_issue(LP, "PLAN_UNLINKED_BLOCK", f"Block '{s.title}' does not name an objective it serves.", W, s.phase_id))
    limit = int(cfg.get("max_block_without_check_min", 12))
    for s in les.segments:
        if int(s.duration_min) > limit and not (s.exit_gate.strip() or s.prediction_prompt.strip() or "poll" in s.modalities):
            out.append(_issue(LP, "PLAN_LONG_BLOCK", f"Block '{s.title}' runs {s.duration_min} min with no check.", W, s.phase_id))
    for ok, what in (
        (bool(les.exercises), "practice"),
        (bool(les.polls) or any(s.prediction_prompt for s in les.segments), "a formative check"),
        (bool(les.structural_compression.strip()), "a recap sentence"),
        (bool(les.far_transfer_prompt.strip()), "an extension task"),
        (bool(les.worked_examples), "a worked example or demonstration"),
    ):
        if not ok:
            out.append(_issue(LP, "PLAN_MISSING_PART", f"The plan has no {what}.", W, "lesson_plan"))
    return out


# -- concept-explainer -----------------------------------------------------------------------

C = "Concept Explainer"


@validator("concept.completeness", C)
def _concept_complete(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    les = ctx.lesson
    if les is None:
        return []
    out = []
    if not (les.tier_explanations.get("tier_1") or les.tier_explanations.get("tier_2")):
        out.append(_issue(C, "CONCEPT_NO_INTUITION", "No intuitive starting point is given.", W))
    if not les.tier_explanations.get("tier_3"):
        out.append(_issue(C, "CONCEPT_NO_DEFINITION", "No formal definition is given.", W))
    if not any(len(w.steps) >= 2 for w in les.worked_examples):
        out.append(_issue(C, "CONCEPT_NO_WORKED_EXAMPLE", "No worked example with at least two steps.", W))
    if bool(cfg.get("require_counterexample", True)) and not any(m.counterexample.strip() for m in les.misconceptions):
        out.append(_issue(C, "CONCEPT_NO_COUNTEREXAMPLE", "No counterexample shows where the naive idea fails.", W))
    for m in les.misconceptions:
        if not (m.probe_prompt.strip() and m.repair_explanation.strip()):
            out.append(_issue(C, "CONCEPT_THIN_MISCONCEPTION", f"Misconception '{m.misconception[:50]}' needs a probe question and a repair.", W, m.id))
    return out


# -- active-learning-designer ----------------------------------------------------------------

A = "Active Learning Designer"


@validator("active.poll_quality", A)
def _active_polls(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    if ctx.lesson is None:
        return []
    lo, hi = int(cfg.get("min_options", 3)), int(cfg.get("max_options", 5))
    out = []
    for p in ctx.lesson.polls:
        if not lo <= len(p.options) <= hi:
            out.append(_issue(A, "ACTIVE_OPTION_COUNT", f"Poll {p.id} has {len(p.options)} options (use {lo}-{hi}).", W, p.id))
        if len({_norm(o) for o in p.options}) != len(p.options):
            out.append(_issue(A, "ACTIVE_DUPLICATE_OPTION", f"Poll {p.id} repeats an option.", E, p.id))
        if p.correct_option and p.correct_option not in p.options:
            out.append(_issue(A, "ACTIVE_BAD_ANSWER", f"Poll {p.id}'s correct answer is not one of its options.", E, p.id))
        if not p.learning_objective.strip():
            out.append(_issue(A, "ACTIVE_NO_OBJECTIVE", f"Poll {p.id} does not say which objective it checks.", W, p.id))
        if not p.explanation.strip():
            out.append(_issue(A, "ACTIVE_NO_DEBRIEF", f"Poll {p.id} has no explanation for the debrief.", W, p.id))
    return out


@validator("active.pacing", A)
def _active_pacing(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    if ctx.lesson is None:
        return []
    limit = int(cfg.get("max_minutes_without_interaction", 10))
    since, out = 0, []
    for s in ctx.lesson.segments:
        since += int(s.duration_min)
        if s.prediction_prompt.strip() or "poll" in s.modalities or "assessment" in s.modalities:
            since = 0
        elif since > limit:
            out.append(_issue(A, "ACTIVE_LONG_STRETCH", f"About {since} minutes pass by the end of '{s.title}' without a prediction, poll or task.", W, s.phase_id))
            since = 0
    return out


# -- technical-lesson-designer ---------------------------------------------------------------

TL = "Technical Lesson Designer"


@validator("technical.modality_budget", TL)
def _technical_budget(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    out = []
    max_lines = int(cfg.get("max_code_lines_on_slide", 12))
    if ctx.deck is not None:
        for i, s in enumerate(ctx.deck.slides, start=1):
            long = [(cb.language or "code", len(cb.code.splitlines())) for cb in s.code_blocks if len(cb.code.splitlines()) > max_lines]
            if long:  # one finding per slide, naming each block that is too long
                what = ", ".join(f"{lang} {n} lines" for lang, n in long)
                out.append(_issue(TL, "TECH_CODE_ON_SLIDE", f"Slide {i} shows too much code ({what}; limit {max_lines}); run longer code in the editor.", W, s.slide_id))
    vids = len(ctx.state.video_references)
    allowed = int(cfg.get("max_videos_per_20_min", 1)) * max(1, int(ctx.settings.duration_min) // 20)
    if vids > allowed:
        out.append(_issue(TL, "TECH_TOO_MANY_VIDEOS", f"{vids} video clips for a {ctx.settings.duration_min}-minute lesson (budget {allowed}).", W, "video_references"))
    bp_path = ctx.state.built_files.get("blueprint", "")
    if bp_path and Path(bp_path).is_file():
        schema_file = ctx.schema_dirs.get("replslide.technical-lesson-designer", Path()) / "schemas" / "blueprint.schema.json"
        bp = json.loads(Path(bp_path).read_text(encoding="utf-8"))
        if schema_file.is_file():
            for e in json_schema_lite.check(bp, json.loads(schema_file.read_text(encoding="utf-8")))[:5]:
                out.append(_issue(TL, "TECH_BLUEPRINT_SCHEMA", f"Blueprint does not match its schema: {e}", E, "blueprint"))
        for st in bp.get("steps", []):
            if st.get("code_files") and st.get("view_mode") == "code_full" and not str(st.get("prediction_prompt", "")).strip():
                out.append(_issue(TL, "TECH_NO_PREDICTION", f"Code runs in '{st.get('phase')}' without a prediction first.", W, "blueprint"))
    return out


# -- assessment-designer ---------------------------------------------------------------------

AS = "Assessment Designer"


@validator("assess.alignment", AS)
def _assess_alignment(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    les = ctx.lesson
    if les is None:
        return []
    out = []
    if not les.exercises and not les.polls:
        return [_issue(AS, "ASSESS_EMPTY", "There are no assessment items.", W, "assessment")]
    rungs = {e.rung for e in les.exercises}
    need = int(cfg.get("min_difficulty_levels", 2))
    if les.exercises and len(rungs) < need:
        out.append(_issue(AS, "ASSESS_ONE_LEVEL", f"Items cover {len(rungs)} difficulty level(s); use at least {need}.", W, "assessment"))
    if les.exercises and not any(e.rung >= 4 for e in les.exercises) and not les.far_transfer_prompt.strip():
        out.append(_issue(AS, "ASSESS_NO_TRANSFER", "No application, bug-hunt or transfer task.", W, "assessment"))
    if not les.objectives:
        out.append(_issue(AS, "ASSESS_NO_OBJECTIVES", "Items cannot be aligned: the lesson has no objectives.", E, "assessment"))
    return out


@validator("assess.answer_key", AS)
def _assess_key(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    les = ctx.lesson
    if les is None:
        return []
    out = []
    for e in les.exercises:
        if not e.answer.strip():
            out.append(_issue(AS, "ASSESS_NO_ANSWER", f"Item {e.id} has no answer in the key.", E, e.id))
        if not e.explanation.strip():
            out.append(_issue(AS, "ASSESS_NO_FEEDBACK", f"Item {e.id} has no feedback explanation.", W, e.id))
        if e.rung >= 4 and not e.rubric.strip():
            out.append(_issue(AS, "ASSESS_NO_RUBRIC", f"Open item {e.id} needs a rubric.", W, e.id))
    for p in les.polls:
        if not p.correct_option.strip():
            out.append(_issue(AS, "ASSESS_NO_ANSWER", f"Poll {p.id} has no correct answer.", E, p.id))
    key = ctx.state.built_files.get("answer_key", "")
    student = ctx.state.built_files.get("assessment", "")
    if key and student and Path(student).is_file():
        txt = Path(student).read_text(encoding="utf-8")
        if "**Answer:**" in txt or "Rubric:" in txt:
            out.append(_issue(AS, "ASSESS_ANSWERS_LEAKED", "The learner version contains answers.", E, "assessment"))
    return out


# -- research-media-curator ------------------------------------------------------------------

R = "Research & Media Curator"


@validator("research.provenance", R)
def _research_provenance(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    out = []
    for s in ctx.state.sources:
        if s.url and not re.match(r"^https?://", s.url):
            out.append(_issue(R, "RESEARCH_BAD_URL", f"Source {s.id} has an unusable link: {s.url}", W, s.id))
        if not s.source_type.strip():
            out.append(_issue(R, "RESEARCH_NO_ORIGIN", f"Source {s.id} does not say where it came from.", W, s.id))
    if str(cfg.get("unverified_severity", "info")) == "warning":
        bad = [s.id for s in ctx.state.sources if not s.verified]
        if bad:
            out.append(_issue(R, "RESEARCH_UNVERIFIED", f"{len(bad)} source(s) are unverified: {', '.join(bad[:6])}.", W, "research"))
    for img in ctx.state.extra.get("images", []):
        if not str(img.get("provenance", "")).strip():
            out.append(_issue(R, "RESEARCH_NO_MEDIA_PROVENANCE", f"Picture '{img.get('title') or img.get('path')}' has no provenance.", W, "images"))
    for v in ctx.state.video_references:
        if not v.license_note.strip():
            out.append(_issue(R, "RESEARCH_NO_RIGHTS_NOTE", f"Video {v.id} has no rights note (link only, or licence).", I, v.id))
    return out


def _secs(ts: str) -> Optional[int]:
    parts = ts.strip().split(":")
    if not parts or not all(p.isdigit() for p in parts):
        return None
    n = 0
    for p in parts:
        n = n * 60 + int(p)
    return n


@validator("research.video_timestamps", R)
def _research_timestamps(ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    prompt = ctx.state.request.prompt if ctx.state.request else ""
    out = []
    for v in ctx.state.video_references:
        for label, ts in (("start", v.start_time), ("end", v.end_time)):
            secs = _secs(ts) if ts else None
            if not secs:
                continue
            from_link = re.search(r"[?&](?:t|start)=" + str(secs) + r"s?\b", v.url) is not None
            if not (from_link or ts in prompt or v.extra.get("timestamps_from") == "metadata"):
                out.append(_issue(R, "RESEARCH_UNSOURCED_TIMESTAMP", f"Video {v.id} {label} time {ts} came from neither the teacher's link nor the video's data; it may be invented.", E, v.id))
    return out


def run_validators(names: List[str], ctx: SkillCheckContext, cfg: Mapping[str, Any]) -> List[ValidationIssue]:
    out: List[ValidationIssue] = []
    for n in names:
        fn = VALIDATORS.get(n)
        if fn is None:
            continue
        try:
            out.extend(fn(ctx, cfg))
        except Exception as exc:  # a validator bug must not hide the others
            out.append(_issue(_OWNER.get(n, n), "VALIDATOR_FAILED", f"Check '{n}' could not run: {exc}", W))
    return out
