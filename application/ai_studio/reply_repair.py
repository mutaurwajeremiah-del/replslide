"""Read a chatbot's answer even when copying damaged it.

Only the format is repaired, never the content: an answer that is already valid keeps every
string as it was, and one that was cut off part-way is refused instead of being completed.
"""
from __future__ import annotations

import html
import json
import re
from typing import Any, Dict, List, Sequence, Tuple

#: The parts of an answer that hold lesson content.
SECTIONS = ("objectives", "misconceptions", "polls", "sources", "slides", "code", "takeaway", "transfer_question")
_TOP_NAMES = SECTIONS + ("schema", "title")
#: The parts that only a whole answer has (a slide or source inside one can have "title" or "code").
_MARKS = ("objectives", "misconceptions", "polls", "slides")
_ITEM_NAMES = (
    "question", "options", "correct_option", "explanation", "distractor_tags", "misconception", "probe_prompt",
    "counterexample", "repair_explanation", "title", "bullets", "notes", "filename", "language", "source",
    "explains", "author_or_institution", "year", "url",
)
_JSON_ESCAPES = set('"\\/bfnrtu')
_MAX_STARTS = 20

PROBLEMS = {
    "no_json": "there was no JSON object in it",
    "cut_off": "your answer was cut off before the end",
    "unreadable": "the JSON in it could not be read",
    "no_sections": "it had no objectives, misconceptions, polls or slides",
}


def repair_copied_json(text: str) -> str:
    """Undo what a chatbot's Copy button does to JSON shown as rich text (live round-trip with
    ChatGPT, 2026-12-10): indents copied as ``&#x20;``, a Markdown line break (a backslash) at the
    end of every line, and Markdown escapes such as ``https\\://``. Valid JSON has none of these
    (no raw newline can follow a backslash, and only ``"\\/bfnrtu`` may), so a reply that already
    parses never reaches this."""
    try:
        json.loads(text)
        return text  # already valid JSON: never touch its strings (HPB-010)
    except (ValueError, RecursionError):
        pass
    t = html.unescape(text).replace("\u00a0", " ")
    t = re.sub(r"\\[ \t]*(\r?\n)", r"\1", t)
    # Walk escape pairs left to right so an escaped backslash (two backslashes) is kept whole.
    return re.sub(r"\\(.)", lambda m: m.group(0) if m.group(1) in _JSON_ESCAPES else m.group(1), t, flags=re.DOTALL)


def _straight_quotes(t: str) -> str:
    """Curly quotes that stand where JSON needs a quote (those inside a sentence are left)."""
    t = re.sub(r"([{\[,:]\s*)[\u201c\u201d\u201e]", r'\1"', t)
    return re.sub(r"[\u201c\u201d](?=\s*[}\],:])", '"', t)


def _loads(text: str) -> Dict[str, Any] | None:
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def _scan(text: str, start: int) -> Tuple[List[str], str]:
    """(complete top-level {...} objects from ``start``, the unclosed last one or "").

    Inside an object: raw line breaks and tabs in strings are escaped, // comments and commas
    before a closing bracket are dropped. Outside one, everything but "{" is chat text.
    The unclosed tail is returned only when just the final bracket is missing."""
    found: List[str] = []
    out: List[str] = []
    stack: List[str] = []
    in_string = False
    i, n = start, len(text)
    while i < n:
        c = text[i]
        if not stack:
            if c == "{":
                stack, out, in_string = ["{"], ["{"], False
        elif in_string:
            if c == "\\" and i + 1 < n:
                out.append(text[i : i + 2])
                i += 2
                continue
            if c == '"':
                in_string = False
            out.append({"\n": "\\n", "\r": "\\r", "\t": "\\t"}.get(c, c))
        elif c == '"':
            in_string = True
            out.append(c)
        elif c == "/" and text[i : i + 2] == "//":
            end = text.find("\n", i)
            i = n if end < 0 else end
            continue
        elif c in "{[":
            stack.append(c)
            out.append(c)
        elif c in "}]":
            while out and out[-1].isspace():
                out.pop()
            if out and out[-1] == ",":
                out.pop()
            out.append(c)
            stack.pop()
            if not stack:
                found.append("".join(out))
        else:
            out.append(c)
        i += 1
    tail = "".join(out).rstrip() if stack else ""
    complete = stack == ["{"] and not in_string and not tail.endswith((",", ":", "{"))
    return found, (tail + "}" if complete else "")


def _has_sections(data: Dict[str, Any]) -> bool:
    return any(str(k).lower() in _MARKS for k in data)


def _renamed(item: Any, names: Sequence[str]) -> Any:
    if not isinstance(item, dict):
        return item
    return {(str(k).lower() if str(k).lower() in names else k): v for k, v in item.items()}


def _tidy(data: Dict[str, Any]) -> Dict[str, Any]:
    """Undo one wrapper object and capitalised section names (keys only, never values)."""
    if not _has_sections(data) and len(data) == 1:
        inner = next(iter(data.values()))
        if isinstance(inner, dict) and _has_sections(inner):
            data = inner
    out = _renamed(data, _TOP_NAMES)
    for key in SECTIONS:
        if isinstance(out.get(key), list):
            out[key] = [_renamed(x, _ITEM_NAMES) for x in out[key]]
    return out


def _weight(data: Dict[str, Any]) -> Tuple[int, int]:
    return sum(1 for k in SECTIONS if data.get(k)), len(json.dumps(data))


def read_pasted(text: str) -> Tuple[Dict[str, Any], str]:
    """(the answer's JSON object, "") or ({}, why not): no_json, cut_off or unreadable."""
    t = str(text or "").strip().lstrip("\ufeff")
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", t, re.DOTALL)
    for candidate in (t, fence.group(1) if fence else ""):
        data = _loads(candidate) if candidate else None
        if data is not None:
            return _tidy(data), ""
    if "{" not in t:
        return {}, "no_json"
    cleaned = repair_copied_json(t)
    spare: List[Dict[str, Any]] = []  # readable objects with no lesson section in them
    cut_off = False
    for variant in (cleaned, _straight_quotes(cleaned)):
        variant = re.sub(r"(?m)^[ \t]*>[ \t]?", "", variant)  # copied as a quote
        starts = [m.start() for m in re.finditer(r"\{", variant)][:_MAX_STARTS]
        for n, start in enumerate(starts):
            objects, tail = _scan(variant, start)
            if n == 0:
                opened = variant[start:]
                cut_off = cut_off or (opened.count("{") + opened.count("[") > opened.count("}") + opened.count("]"))
            read = [_tidy(d) for d in (_loads(o) for o in [*objects, tail] if o) if d is not None]
            good = [d for d in read if _has_sections(d)]
            if good:
                return max(good, key=_weight), ""
            if n == 0:  # only whole objects, never pieces of one that could not be read
                spare.extend(d for d in read if d)
    if spare and not cut_off:
        return max(spare, key=_weight), ""
    return {}, "cut_off" if cut_off else "unreadable"


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def describe_found(draft: Any, issues: Sequence[Any]) -> str:
    """What the answer holds and what was left out, said before anything is built."""
    parts = [
        _count(len(getattr(draft, name, []) or []), one, many)
        for name, one, many in (
            ("objectives", "objective", "objectives"),
            ("misconceptions", "misconception", "misconceptions"),
            ("polls", "poll", "polls"),
            ("slides", "slide", "slides"),
            ("code", "code example", "code examples"),
        )
        if getattr(draft, name, None)
    ]
    said = "Found " + (", ".join(parts) if parts else "nothing to teach") + "."
    skipped = [str(i.message).replace("Provider ", "", 1) for i in issues if i.code == "PROVIDER_OUTLINE_ITEM_DROPPED"]
    if skipped:
        said += f" {len(skipped)} skipped: " + "; ".join(skipped) + "."
    return said


def fix_request(problem: str) -> str:
    """A short message for the chatbot. It names the problem and holds none of the teacher's files."""
    why = PROBLEMS.get(problem, problem.strip() or PROBLEMS["unreadable"])
    return (
        f"Please send the same answer again: {why}. Reply with one complete JSON object only, "
        "in a code block, with the same sections as before and nothing before or after it."
    )
