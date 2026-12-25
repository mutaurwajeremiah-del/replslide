"""Mechanical checks of a drafted lesson.

These say whether it is complete and safe to show, not whether it is true or well taught:
that still needs the teacher.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, List, Mapping, Tuple

from application.ai_studio.guardrails import review
from application.ai_studio.outline import parse_outline
from application.ai_studio.reply_repair import read_pasted

_VAGUE = ("understand", "know", "learn", "appreciate", "be aware")


@dataclass
class Score:
    passed: List[str] = field(default_factory=list)
    failed: List[Tuple[str, str]] = field(default_factory=list)

    @property
    def value(self) -> float:
        total = len(self.passed) + len(self.failed)
        return len(self.passed) / total if total else 0.0

    def check(self, name: str, ok: bool, why: str) -> None:
        if ok:
            self.passed.append(name)
        else:
            self.failed.append((name, why))


def score_lesson(doc: Mapping[str, Any], given: str = "") -> Score:
    score = Score()
    slides = [s for s in doc.get("slides", []) if isinstance(s, Mapping)]
    polls = [p for p in doc.get("polls", []) if isinstance(p, Mapping)]
    objectives = [str(o) for o in doc.get("objectives", [])]
    titles = [str(s.get("title", "")).strip().lower() for s in slides]
    bullets = [[str(b) for b in s.get("bullets", [])] for s in slides]

    score.check("slides", len(slides) >= 4, f"{len(slides)} slide(s); a lesson needs at least 4")
    short = [s.get("title") for s in slides if len(str(s.get("notes", "")).split()) < 15]
    score.check("notes", bool(slides) and not short, f"speaker notes too thin on: {short[:4]}")
    crowded = [t for t, lines in zip(titles, bullets) if len(lines) > 6 or any(len(b.split()) > 18 for b in lines)]
    score.check("bullets", not crowded, f"too much text on: {crowded[:4]}")
    score.check("titles", len(titles) == len(set(titles)), "two slides have the same title")
    good_polls = [p for p in polls if 3 <= len(p.get("options", [])) <= 5 and p.get("correct_option")]
    score.check("poll", bool(good_polls), "no multiple-choice question with 3-5 options and an answer")
    vague = [o for o in objectives if o.strip().lower().startswith(_VAGUE)]
    score.check("objectives", 2 <= len(objectives) <= 4 and not vague, f"need 2-4 that can be observed; got {objectives}")
    broken = []
    for c in doc.get("code", []):
        if str(c.get("language", "")).lower() == "python":
            try:
                compile(str(c.get("source", "")), str(c.get("filename", "code.py")), "exec")  # never run
            except (SyntaxError, ValueError):
                broken.append(c.get("filename"))
    score.check("code", not broken, f"does not compile: {broken}")
    flagged = review(doc, given)
    score.check("links", not flagged, "; ".join(i.message for i in flagged[:3]))
    score.check("takeaway", bool(str(doc.get("takeaway", "")).strip()), "no one-sentence takeaway")
    return score


def score_reply(text: str, given: str = "") -> Score:
    """Score a chatbot or model answer as ReplSlide would read it."""
    payload, problem = read_pasted(text)
    draft, _issues = parse_outline(payload) if not problem else (None, [])
    if draft is None or not draft.teaches:
        return Score(failed=[("readable", "there is no lesson in this answer")])
    return score_lesson(
        {
            "objectives": draft.objectives,
            "slides": [s.to_dict() for s in draft.slides],
            "polls": [{"question": p.question, "options": p.options, "correct_option": p.correct_option, "explanation": p.explanation} for p in draft.polls],
            "code": [{"language": c.language, "filename": c.filename, "source": c.source} for c in draft.code],
            "takeaway": draft.takeaway,
        },
        given,
    )
