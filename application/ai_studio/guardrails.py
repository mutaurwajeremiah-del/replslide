"""Checks on text a model wrote before a teacher shows it to a room.

Hidden characters are removed. Links and order-like sentences are only pointed out: the
teacher decides, nothing is rewritten behind their back.
"""
from __future__ import annotations

import re
from typing import Any, List, Mapping

from domain.ai_studio.models import IssueSeverity, ValidationIssue

# Controls, zero-width space, direction overrides, word joiner, BOM and "tag" characters:
# invisible on a slide, readable by the next model. The zero-width joiners stay (Persian,
# Indic scripts and emoji need them).
_HIDDEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u00ad\u200b\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\U000e0000-\U000e007f]")
_LINK = re.compile(r"\b(?:https?://|www\.)[^\s<>\"'\])]+", re.IGNORECASE)
_ORDER = re.compile(
    r"\b(?:ignore|disregard|forget|override)\b[^.\n]{0,40}\b(?:instructions?|prompts?|rules)\b|\bsystem prompt\b|\byou are now\b",
    re.IGNORECASE,
)


def visible(text: str) -> str:
    return _HIDDEN.sub("", text)


def _spoken(doc: Mapping[str, Any]) -> List[tuple]:
    """(where, text) for everything a class could see or the teacher would read out."""
    out = [(f"slide “{s.get('title', '')}”", " ".join([s.get("title", ""), *s.get("bullets", []), s.get("notes", "")]))
           for s in doc.get("slides", [])]
    for p in doc.get("polls", []):
        out.append((f"poll “{p.get('question', '')[:60]}”", " ".join([p.get("question", ""), *p.get("options", []), p.get("explanation", "")])))
    out.append(("the takeaway", f"{doc.get('takeaway', '')} {doc.get('transfer_question', '')}"))
    return out


def review(doc: Mapping[str, Any], given: str) -> List[ValidationIssue]:
    """What to check by eye. ``given`` is what the teacher supplied, whose links are theirs."""
    issues: List[ValidationIssue] = []
    for where, text in _spoken(doc):
        for link in _LINK.findall(text):
            link = link.rstrip(".,;:!?")
            if link not in given:
                issues.append(ValidationIssue(
                    "AI_LINK_UNCHECKED", f"Check this link on {where}: {link} (the AI wrote it and it may not exist).",
                    IssueSeverity.WARNING, "lesson"))
        if _ORDER.search(text):
            issues.append(ValidationIssue(
                "AI_TEXT_LOOKS_LIKE_ORDER",
                f"Read {where}: part of it reads like an instruction to an AI, which can come from an attached file.",
                IssueSeverity.WARNING, "lesson"))
    return issues
