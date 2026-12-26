"""Which skills run for a request, in what order, and what a provider is told about them.

Pipeline (each stage is optional and only runs when a selected skill needs it)::

    teacher request -> intent + modules (router) -> skill selection (this module)
      -> research & sources        (stage "research")
      -> content & narrative plan  (stage "planning")
      -> pedagogy / design choices (stages "pedagogy", "design")
      -> structured artifact specs (stage "specification": LessonPlanSpec, DeckSpec, ...)
      -> deterministic builders    (stage "build": PPTX, notes, blueprint, assessment)
      -> validation + rendered-slide inspection (stage "validation")
      -> final artifacts and their source files

Selection is data-driven: a skill activates when its manifest's ``activation_triggers`` name the
request's intent (``lesson_plan``), one of the planned modules (``module:deck``) or ``always``, or
when one of its ``activation_keywords`` appears as a whole word in the request. Dependencies are
pulled in; a skill that is switched off (or whose dependency is) is listed as skipped, with the
reason, instead of failing the build.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from domain.ai_studio.models import StudioSettings, tidy_words
from domain.ai_studio.skill_manifest import SKILL_STAGES

PIPELINE_STEPS: Tuple[Tuple[str, str], ...] = (
    ("intent", "Read the request: intent, topic, modules"),
    ("selection", "Choose skills"),
    ("research", "Gather sources and media"),
    ("planning", "Plan content and narrative"),
    ("pedagogy", "Teaching decisions"),
    ("design", "Design decisions"),
    ("specification", "Write structured specs (lesson plan, DeckSpec)"),
    ("build", "Build artifacts deterministically"),
    ("validation", "Validate and inspect rendered slides"),
)


@dataclass
class SkillActivation:
    skill_id: str
    name: str
    stage: str
    reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"skill_id": self.skill_id, "name": self.name, "stage": self.stage, "reasons": list(self.reasons)}


@dataclass
class SkillSelection:
    active: List[SkillActivation] = field(default_factory=list)
    skipped: List[Tuple[str, str]] = field(default_factory=list)  # (skill id, why)

    def ids(self) -> List[str]:
        return [a.skill_id for a in self.active]

    def has(self, skill_id: str) -> bool:
        return any(a.skill_id == skill_id for a in self.active)

    def stages(self) -> List[str]:
        used = {a.stage for a in self.active}
        return [s for s in SKILL_STAGES if s in used]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "active": [a.to_dict() for a in self.active],
            "skipped": [{"skill_id": s, "reason": r} for s, r in self.skipped],
            "stages": self.stages(),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "SkillSelection":
        if not isinstance(raw, dict):
            return cls()
        act = [
            SkillActivation(str(a.get("skill_id", "")), str(a.get("name", "")), str(a.get("stage", "")), [str(r) for r in a.get("reasons", [])])
            for a in raw.get("active", [])
            if isinstance(a, dict)
        ]
        sk = [(str(s.get("skill_id", "")), str(s.get("reason", ""))) for s in raw.get("skipped", []) if isinstance(s, dict)]
        return cls(active=act, skipped=sk)

    def summary_lines(self) -> List[str]:
        lines = []
        for a in self.active:
            lines.append(f"{a.name} [{a.stage}] - " + "; ".join(a.reasons))
        for sid, why in self.skipped:
            lines.append(f"(skipped) {sid} - {why}")
        return lines


def _word_in(prompt: str, phrase: str) -> bool:
    return re.search(r"(?<![\w+])" + re.escape(phrase.lower()) + r"(?![\w+])", prompt) is not None


def match_reasons(manifest, intent: str, modules: Sequence[str], prompt: str) -> List[str]:
    """Why a skill's manifest matches this request ([] = it does not)."""
    reasons: List[str] = []
    mods = set(modules)
    for trig in manifest.activation_triggers:
        if trig == "always":
            reasons.append("runs for every request")
        elif trig.startswith("module:"):
            if trig[len("module:"):] in mods:
                reasons.append(f"the plan includes {trig[len('module:'):].replace('_', ' ')}")
        elif trig == intent:
            reasons.append(f"request kind is {intent.replace('_', ' ')}")
    p = prompt.lower()
    words = [kw for kw in manifest.activation_keywords if kw and _word_in(p, kw)]
    if words:
        reasons.append("request mentions " + ", ".join(f'"{w}"' for w in words[:3]))
    return reasons


def select_skills(library, intent: str, modules: Iterable[str], prompt: str) -> SkillSelection:
    """Pick the skills for one request from ``library`` (a :class:`SkillLibrary`)."""
    modules = list(modules)
    reasons: Dict[str, List[str]] = {}
    for pkg in library.packages():
        r = match_reasons(pkg.manifest, intent, modules, prompt)
        if r:
            reasons[pkg.id] = r

    # pull in dependencies of everything matched
    queue = list(reasons)
    while queue:
        sid = queue.pop()
        pkg = library.get(sid)
        if pkg is None:
            continue
        for dep in pkg.manifest.dependencies:
            if dep not in reasons:
                reasons[dep] = [f"needed by {pkg.name}"]
                queue.append(dep)
            elif f"needed by {pkg.name}" not in reasons[dep]:
                reasons[dep].append(f"needed by {pkg.name}")

    skipped: Dict[str, str] = {}
    for sid in reasons:
        pkg = library.get(sid)
        if pkg is None:
            skipped[sid] = "not installed"
        elif not library.is_enabled(sid):
            skipped[sid] = "turned off in Skill Studio"
    # anything depending (directly or not) on a skipped skill is skipped too
    changed = True
    while changed:
        changed = False
        for sid in reasons:
            if sid in skipped:
                continue
            pkg = library.get(sid)
            bad = [d for d in pkg.manifest.dependencies if d in skipped] if pkg else []
            if bad:
                dep = library.get(bad[0])
                skipped[sid] = f"needs {dep.name if dep else bad[0]}, which is {skipped[bad[0]].replace('turned off in Skill Studio', 'turned off')}"
                changed = True

    stage_order = {s: i for i, s in enumerate(SKILL_STAGES)}
    keep = [library.get(sid) for sid in reasons if sid not in skipped]
    # stable order: stage, then dependencies before dependents, then name
    ordered: List[Any] = []
    placed: set[str] = set()

    def place(pkg) -> None:
        if pkg.id in placed:
            return
        placed.add(pkg.id)
        for dep in pkg.manifest.dependencies:
            d = library.get(dep)
            if d is not None and d in keep:
                place(d)
        ordered.append(pkg)

    for pkg in sorted(keep, key=lambda p: (stage_order.get(p.manifest.stage, 99), p.name.lower())):
        place(pkg)
    return SkillSelection(
        active=[SkillActivation(p.id, p.name, p.manifest.stage, reasons[p.id]) for p in ordered],
        skipped=sorted(skipped.items()),
    )


_STYLE_LABELS = {
    "auto": "chosen by the app",
    "academic_lecture": "academic lecture",
    "technical": "technical presentation",
    "product": "product presentation",
    "research": "research presentation",
    "tutorial": "tutorial",
    "workshop": "workshop",
    "demonstration": "demonstration",
    "concise_reference": "concise reference (no storytelling)",
}


def who_lines(settings: StudioSettings) -> Tuple[str, str]:
    """What the class knows and how to teach them, with the teacher's own words where they wrote any."""
    known = tidy_words(settings.level_note)
    level = f"level: {settings.learner_band.value}" + (f"; in the teacher's words: {known}" if known else "")
    return level, f"Teaching approach: {tidy_words(settings.approach_note) or settings.teaching_mode.value}"


def preference_lines(settings: StudioSettings) -> List[str]:
    """The teacher's style choices, in words (sent with the request; also shown in the plan)."""
    notes = " ".join(settings.class_notes.split())[:600]
    return ([f"About this class, in the teacher's words: {notes}"] if notes else []) + [
        f"Technical depth: {tidy_words(settings.depth_note) or settings.technical_depth}",
        f"Tone: {tidy_words(settings.tone_note) or settings.tone.replace('_', ' ')}",
        f"Interactivity: {tidy_words(settings.activity_note) or settings.interactivity_level}",
        f"Presentation style: {tidy_words(settings.style_note) or _STYLE_LABELS.get(settings.presentation_style, settings.presentation_style)}",
        f"Slide design theme: {settings.design_theme}",
    ]


BUILD_PREAMBLE = (
    "Teaching and design skills active for this request. Follow their rules inside the JSON "
    "you return; the reply must still be the single JSON object described above. Where a rule asks "
    "for something that shape has no field for (timed blocks, an extension task, which objective "
    "a question checks), say it in a slide's notes."
)
CHANGE_PREAMBLE = (
    "Teaching and design skills of this lesson. Follow their rules in whatever you write or rewrite. "
    "They are not a reason to change anything the teacher did not ask for."
)
ASSISTANT_PREAMBLE = "The teacher's teaching skills. Follow their rules in anything you write with these tools."
_OWN_HEADING = "The teacher's own rules. Where one disagrees with a skill above, follow the teacher's:"

#: A small model follows a few rules far better than many, and reads them slowly.
LOCAL_BRIEF_CHARS = 2000
_MATTERS_MOST = (
    "replslide.master-teacher",
    "replslide.active-learning-designer",
    "replslide.presentation-design",
    "replslide.assessment-designer",
    "replslide.concept-explainer",
    "replslide.technical-lesson-designer",
    "replslide.pptx-visual-qa",
)


def provider_brief(
    library, selection: SkillSelection, *, preamble: str = BUILD_PREAMBLE, budget: Optional[int] = None
) -> str:
    """The skills block appended to a system prompt ('' when no skill has a brief).

    The teacher's own and edited skills come last and win. With a ``budget`` (characters) the
    teacher's are all kept and the built-in ones fill what is left, the most useful first.
    Deterministic for a given selection and skill files, so the consent box shows exactly what
    is later sent.
    """
    built_in: List[Tuple[str, str]] = []
    own: List[str] = []
    for a in selection.active:
        pkg = library.get(a.skill_id)
        if pkg is None or not pkg.brief:
            continue
        line = f"[{pkg.name}] {pkg.brief}"
        if pkg.origin == "bundled":
            built_in.append((pkg.id, line))
        else:
            own.append(line)
    if budget is not None:
        room = budget - sum(len(line) for line in own)
        rank = {sid: i for i, sid in enumerate(_MATTERS_MOST)}
        kept = set()
        for sid, line in sorted(built_in, key=lambda item: rank.get(item[0], len(rank))):
            if len(line) <= room:
                kept.add(sid)
                room -= len(line)
        built_in = [item for item in built_in if item[0] in kept]
    parts = [line for _sid, line in built_in]
    if own:
        parts += [_OWN_HEADING, *own]
    if not parts:
        return ""
    return "\n\n" + preamble + "\n" + "\n".join(parts)


def extended_selection(library, base: SkillSelection, instruction: str) -> SkillSelection:
    """``base`` plus the skills the words of ``instruction`` call for; switched-off ones left out."""
    found = {a.skill_id: a for a in base.active}
    for extra in select_skills(library, "", (), instruction).active:
        found.setdefault(extra.skill_id, extra)
    active = [found[p.id] for p in library.packages() if p.id in found and library.is_enabled(p.id)]
    return SkillSelection(active=active, skipped=list(base.skipped))


def selection_for(library, intent: str, modules: Iterable[str], prompt: str, stored: Optional[dict] = None) -> SkillSelection:
    """A stored selection (from the last build) if there is one, else a fresh one."""
    if stored:
        sel = SkillSelection.from_dict(stored)
        if sel.active or sel.skipped:
            return sel
    return select_skills(library, intent, modules, prompt)
