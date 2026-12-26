"""The slides and code a model wrote: checked on the way in, marked as AI-written on the way out.

Nothing here is run. Python is only parsed (``compile``) so that a broken example is left out
with a reason instead of reaching the class.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, List, Mapping, Sequence

from application.ai_studio.guardrails import visible
from domain.ai_studio.models import CodeArtifactSpec

MAX_SLIDES = 12
MAX_CODE = 3
MAX_POLLS = 4  # each question a lesson holds gets a slide
MAX_CODE_CHARS = 8000
#: language -> (file extension, comment marker)
LANGUAGES = {"python": (".py", "#"), "cpp": (".cpp", "//"), "c": (".c", "//"), "java": (".java", "//"), "javascript": (".js", "//")}
_ALIASES = {"c++": "cpp", "py": "python", "python3": "python", "js": "javascript"}
_DEVICE_NAMES = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)$", re.IGNORECASE)


@dataclass
class DraftSlide:
    title: str
    bullets: List[str] = field(default_factory=list)
    notes: str = ""
    cite: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DraftCode:
    language: str
    filename: str
    source: str
    explains: str = ""


def one_line(value: Any, limit: int = 400) -> str:
    return " ".join(visible(str(value)).split())[:limit] if isinstance(value, (str, int, float)) else ""


def paragraphs(value: Any, limit: int = 1500) -> str:
    """Speaker notes: line breaks kept, but no line may read as a Markdown slide heading."""
    if not isinstance(value, str):
        return ""
    lines = [" ".join(visible(line).split()).lstrip("#").strip() for line in value.splitlines()]
    return "\n".join(line for line in lines if line)[:limit]


def read_slide(raw: Any) -> DraftSlide | str:
    """A slide, or why it was left out."""
    if not isinstance(raw, Mapping) or not one_line(raw.get("title")):
        return "missing 'title'"
    bullets = raw.get("bullets")
    lines = [one_line(b, 160) for b in bullets if one_line(b, 160)] if isinstance(bullets, list) else []
    notes = paragraphs(raw.get("notes"))
    if not lines and not notes:
        return "it has no bullets or notes"
    return DraftSlide(one_line(raw.get("title"), 90), lines[:6], notes, one_line(raw.get("cite"), 160).strip("[] "))


def edit_slide(was: Mapping[str, Any], given: Mapping[str, Any]) -> dict | str:
    """``was`` with only the ``given`` fields changed, each held to a new slide's limits.

    Text nobody asked to change is kept as it is, however long: the limits are for drafting.
    """
    new = dict(was)
    if not given:
        return new
    probe = read_slide({"title": "x", "bullets": ["x"], "notes": "x", **given})
    if isinstance(probe, str):
        return probe
    clean = probe.to_dict()
    new.update({key: clean[key] for key in given})
    if not (new.get("bullets") or new.get("notes")):
        return "it has no bullets or notes"
    return new


def safe_file_name(given: Any, extension: str, fallback: str) -> str:
    """A plain file name inside the project, whatever was asked for."""
    base = re.split(r"[\\/]", str(given or ""))[-1]
    stem = re.sub(r"[^A-Za-z0-9_]+", "_", base.rsplit(".", 1)[0]).strip("_")[:40] or fallback
    if _DEVICE_NAMES.match(stem):  # Windows keeps these names for devices
        stem = f"ai_{stem}"
    return stem + extension


def read_code(raw: Any, number: int) -> DraftCode | str:
    """A code example, or why it was left out."""
    if not isinstance(raw, Mapping) or not isinstance(raw.get("source"), str):
        return "missing 'source'"
    language = one_line(raw.get("language"), 20).lower()
    language = _ALIASES.get(language, language)
    if language not in LANGUAGES:
        return f"the language '{language or '?'}' is not one ReplSlide opens"
    source = raw["source"].replace("\r\n", "\n")
    source = re.sub(r"[\x00-\x08\x0b-\x1f\u202a-\u202e\u2066-\u2069]", "", source).strip("\n")
    if not source.strip():
        return "it is empty"
    if len(source) > MAX_CODE_CHARS:
        return "it is too long for a lesson example"
    if language == "python":
        try:
            compile(source, "<ai example>", "exec")  # parses only; nothing is executed
        except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
            line = getattr(exc, "lineno", None)
            return f"a syntax error{f' on line {line}' if line else ''}"
    name = safe_file_name(raw.get("filename"), LANGUAGES[language][0], f"example_{number}")
    return DraftCode(language, name, source + "\n", one_line(raw.get("explains"), 200))


def code_artifacts(topic: str, drafts: Sequence[DraftCode], model: str) -> List[CodeArtifactSpec]:
    """Files for the model's examples, under src/ai/, each saying at the top who wrote it."""
    out: List[CodeArtifactSpec] = []
    taken: set[str] = set()
    for i, d in enumerate(drafts, start=1):
        extension, comment = LANGUAGES[d.language]
        name, n = d.filename, 1
        while name.lower() in taken:
            n += 1
            name = f"{d.filename[: -len(extension)]}_{n}{extension}"
        taken.add(name.lower())
        out.append(
            CodeArtifactSpec(
                id=f"code_ai_{i}",
                language=d.language,
                runtime_assumptions="Not run or compiled by ReplSlide.",
                file_name=name,
                project_rel_path=f"src/ai/{name}",
                purpose=d.explains or f"Example for {topic}",
                learning_objective="",
                source_code=f"{comment} Written by AI ({model}). Read it before you run it.\n{d.source}",
                known_limitations="Written by an AI model and not run: read it first.",
                extra={"ai_written": True},
            )
        )
    return out


def without_header(source: str) -> str:
    """A code file's text without the line ReplSlide puts on top of what a model wrote."""
    first, _, rest = source.partition("\n")
    return rest if "Written by AI (" in first else source


def citation_ok(cite: str, sent: Sequence[Any]) -> bool:
    """True when a citation names a file that was sent, and a page or slide of it that was sent."""
    low = cite.lower()
    mine = [p for p in sent if p.file.lower() in low]
    if not mine:
        return False
    named = re.search(r"\b(page|slide)\s*(\d+)", low.replace(mine[0].file.lower(), ""))
    return not named or any(p.where == f"{named.group(1)} {named.group(2)}" for p in mine)
