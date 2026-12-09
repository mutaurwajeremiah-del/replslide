"""What ReplSlide can do, as data: the AI Studio "tool registry".

Each entry names a real app command (checked against the command table by the tests), says
what it is for and when it helps a lesson. Two consumers:

* the offline advisor (:func:`recommend`) matches a lecture description against the
  ``use_when`` keywords and explains each suggestion;
* the provider path (:func:`catalogue_prompt`) gives a model the same catalogue, so "Ask AI"
  answers can only point at features that exist, each with its command id.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Dict, List, Sequence, Tuple


@dataclass(frozen=True)
class AppCapability:
    id: str
    name: str
    command_id: str  # executed by the app when the teacher presses "Open"
    summary: str
    use_when: Tuple[str, ...]  # keywords in a lecture description that make it useful
    teaching_value: str

    def to_dict(self) -> Dict[str, object]:
        d = asdict(self)
        d["use_when"] = list(self.use_when)
        return d


CATALOGUE: Tuple[AppCapability, ...] = (
    AppCapability("slides", "Slides on the Stage + Presenter View", "present.start",
                  "Run the PowerPoint deck on the projector with notes, timer and next-slide peek on the laptop.",
                  ("lecture", "presentation", "slides", "deck", "talk", "seminar", "introduction"),
                  "Keeps the story on screen while your notes stay private."),
    AppCapability("live_code", "Live coding with Run", "run.run",
                  "Edit and run Python, C or C++ in the Lab; the output can be projected.",
                  ("code", "coding", "program", "python", "c++", "java", "algorithm", "function", "loop", "recursion", "debug"),
                  "Students predict the output, then see it run: prediction before execution."),
    AppCapability("projector_code_output", "Project code and its output", "projector.show_code_output",
                  "Put the editor and the console side by side on the projector.",
                  ("demo", "demonstration", "output", "run", "live"),
                  "The room sees the code and its result together."),
    AppCapability("whiteboard", "Whiteboard with handwriting tidy", "bench.mode_board",
                  "Draw, write and derive by hand; auto-tidy makes handwriting level and readable on the projector.",
                  ("derive", "derivation", "proof", "sketch", "diagram", "draw", "geometry", "worked example", "by hand", "graph"),
                  "Slow, visible reasoning for derivations and worked examples."),
    AppCapability("math_ink", "Math Ink (handwriting to LaTeX)", "edit.math_ink",
                  "Turn handwritten maths into clean LaTeX for notes.",
                  ("equation", "formula", "latex", "integral", "matrix", "eigen", "calculus", "algebra", "notation"),
                  "Clean notation students can copy into their notes."),
    AppCapability("poll", "Live poll (Classroom Share)", "share.poll",
                  "Ask a multiple-choice question; students answer on their phones.",
                  ("poll", "quiz", "question", "check understanding", "misconception", "concept test", "vote", "interactive", "engagement"),
                  "A ConcepTest surfaces misconceptions before you move on."),
    AppCapability("classroom_share", "Classroom Share (join slide with QR)", "share.start",
                  "Students follow the slides, code and board on their phones; a QR join slide goes on the projector.",
                  ("share", "phones", "students follow", "large class", "accessibility", "back row", "interactive"),
                  "Students who cannot see the screen follow on their own device."),
    AppCapability("complexity", "Empirical Complexity Studio", "tools.complexity_studio",
                  "Time programs on growing inputs and fit O(n), O(n log n), O(n²)... with error bars.",
                  ("complexity", "big o", "runtime", "performance", "sorting", "search", "efficiency", "benchmark", "scaling"),
                  "Measured growth makes asymptotic analysis concrete."),
    AppCapability("benchmark", "Benchmark", "tools.benchmark",
                  "Compare the speed of two or more programs.",
                  ("compare", "faster", "speed", "benchmark", "optimise", "optimize"),
                  "Evidence instead of claims when comparing approaches."),
    AppCapability("execution_lens", "Execution Lens (trace)", "run.trace",
                  "Step through a program and see variables change.",
                  ("trace", "step through", "variables", "memory", "pointer", "stack", "recursion", "debug"),
                  "Makes hidden program state visible."),
    AppCapability("notes", "Shareable notes with equations", "bench.mode_notes",
                  "Markdown notes with LaTeX, tied to slides; can be shared with students.",
                  ("notes", "handout", "summary", "reading", "definitions"),
                  "A written record students can revisit."),
    AppCapability("spotlight", "Spotlight and annotation ink", "annot.toggle",
                  "Draw on the live slide or dim everything except one area.",
                  ("highlight", "focus", "point at", "annotate", "emphasise", "emphasize"),
                  "Directs attention to the one thing that matters now."),
    AppCapability("cues", "Presenter cues", "cue.list",
                  "Slide-linked reminders (switch to code, start a poll) that fire at the right moment.",
                  ("switch", "cue", "reminder", "flow", "timing"),
                  "Smooth hand-offs between slides, code and board."),
    AppCapability("replay", "Session recording and replay", "session.record",
                  "Record the session with chapters for students to revisit.",
                  ("record", "recording", "revision", "revisit", "absent", "replay"),
                  "Students who missed it, or need it twice, can catch up."),
    AppCapability("clip_studio", "Lesson-to-Clip Studio", "tools.clip_studio",
                  "Cut short video clips from a lesson.",
                  ("clip", "video", "short", "flipped", "pre-class"),
                  "Short clips for flipped or pre-class viewing."),
    AppCapability("lesson_pack", "Student lesson pack", "file.export_lesson",
                  "Bundle slides, code, notes and boards into one pack for students.",
                  ("pack", "export", "materials", "handout", "after class", "share files"),
                  "Everything students need after class, in one file."),
    AppCapability("presenter_phone", "Presenter phone remote", "share.remote",
                  "Change slides from your phone while you walk around.",
                  ("remote", "walk", "move around", "clicker", "phone"),
                  "Teach from anywhere in the room."),
    AppCapability("preflight", "Rehearsal and preflight", "tools.preflight",
                  "Check projector, fonts, toolchains and the deck before class.",
                  ("rehearse", "rehearsal", "check", "before class", "projector", "practice"),
                  "No surprises in the first five minutes."),
)

_BY_ID = {c.id: c for c in CATALOGUE}


def capability(cap_id: str) -> AppCapability:
    return _BY_ID[cap_id]


def _norm(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9+²]+", " ", text.lower()) + " "


def recommend(description: str, *, limit: int = 6, always: Sequence[str] = ("slides",)) -> List[Tuple[AppCapability, str]]:
    """Offline advice: (feature, why) for the features a lecture description calls for."""
    text = _norm(description)
    scored: List[Tuple[int, int, AppCapability, List[str]]] = []
    for order, cap in enumerate(CATALOGUE):
        hits = [k for k in cap.use_when if _norm(k) in text]
        if hits:
            scored.append((len(hits), -order, cap, hits))
    scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
    out: List[Tuple[AppCapability, str]] = []
    for _n, _o, cap, hits in scored[:limit]:
        out.append((cap, f"You mention {', '.join(repr(h) for h in hits[:3])}: {cap.teaching_value}"))
    for cid in always:
        if cid in _BY_ID and all(c.id != cid for c, _ in out) and len(out) < limit:
            out.append((_BY_ID[cid], _BY_ID[cid].teaching_value))
    return out


ADVISOR_SYSTEM_PROMPT = (
    "You advise a university teacher on which features of the ReplSlide teaching app to use for a "
    "lesson. You may ONLY recommend features from the catalogue given, by their id. Reply with ONE "
    'JSON object and nothing else: {"recommendations": [{"id": string, "why": string, "when": string}, ...]} '
    "with 3-6 items, most useful first. 'why' is one sentence on the learning benefit for THIS lesson; "
    "'when' says at which point of the lesson to use it."
)


def catalogue_prompt(description: str) -> str:
    """The exact user message for "Ask AI" (shown in the consent dialog before sending)."""
    cat = [{"id": c.id, "name": c.name, "does": c.summary} for c in CATALOGUE]
    return "Lesson description:\n" + description.strip() + "\n\nReplSlide feature catalogue:\n" + json.dumps(cat, ensure_ascii=False)


def parse_advice(payload: Dict[str, object]) -> List[Tuple[AppCapability, str]]:
    """Keep only recommendations that name a real feature (a model cannot invent one)."""
    items = payload.get("recommendations") if isinstance(payload, dict) else None
    out: List[Tuple[AppCapability, str]] = []
    if not isinstance(items, list):
        return out
    for it in items:
        if not isinstance(it, dict):
            continue
        cap = _BY_ID.get(str(it.get("id", "")))
        if cap is None or any(c.id == cap.id for c, _ in out):
            continue
        why = " ".join(str(it.get("why", "")).split())[:240]
        when = " ".join(str(it.get("when", "")).split())[:160]
        out.append((cap, why + (f" (When: {when})" if when else "")))
    return out[:8]
