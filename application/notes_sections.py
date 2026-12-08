"""Per-slide sections in Notes (P2-17). Qt-free.

A section starts at a heading such as ``## Slide 4`` (any level 1-3, optional title after
the number: ``## Slide 4 — Pointers``) and runs to the next slide heading.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

SECTION_RE = re.compile(r"^#{1,3}[ \t]+slide[ \t]+([0-9]+)(?![0-9A-Za-z_]).*$", re.IGNORECASE)
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
# Lines as QTextDocument blocks see them (str.splitlines also splits on U+2028, VT,
# FF, NEL and so on), so line numbers match the editor's block numbers.
_LINE_SPLIT = re.compile("\r\n|\n|\r|\u2029")


def _lines(text: str) -> list[str]:
    if not text:
        return []
    parts = _LINE_SPLIT.split(text)
    if parts[-1] == "":
        parts.pop()
    return parts


@dataclass(frozen=True)
class SlideSection:
    slide: int
    line: int  # 0-based line index of the heading


def slide_sections(text: str) -> list[SlideSection]:
    out: list[SlideSection] = []
    fence: Optional[str] = None  # the opening run, e.g. "```" or "~~~~"
    for i, line in enumerate(_lines(text)):
        f = _FENCE_RE.match(line)
        if fence is None:
            if f and not (f.group(1)[0] == "`" and "`" in f.group(2)):
                fence = f.group(1)
                continue
        else:
            # Only the same character, at least as long, with nothing after it, closes.
            if f and f.group(1)[0] == fence[0] and len(f.group(1)) >= len(fence) and not f.group(2).strip():
                fence = None
            continue
        m = SECTION_RE.match(line)
        if m:
            out.append(SlideSection(int(m.group(1)), i))
    return out


def heading_line(text: str, slide: int) -> Optional[int]:
    """0-based line of the first ``## Slide N`` heading, or None."""
    return next((s.line for s in slide_sections(text) if s.slide == slide), None)


def section_at_line(text: str, line: int) -> Optional[int]:
    """The slide whose section contains ``line`` (0-based), or None above the first heading."""
    current: Optional[int] = None
    for s in slide_sections(text):
        if s.line > line:
            break
        current = s.slide
    return current


def insert_section(text: str, slide: int) -> tuple[str, int]:
    """Add ``## Slide N`` in slide order (or return the existing one). Returns (text, line)."""
    existing = heading_line(text, slide)
    if existing is not None:
        return text, existing
    lines = _lines(text)
    after = [s for s in slide_sections(text) if s.slide > slide]
    heading = f"## Slide {slide}"
    if after:
        at = after[0].line
        new_lines = lines[:at] + [heading, "", ""] + lines[at:]
        return "\n".join(new_lines) + ("\n" if text.endswith("\n") else ""), at
    body = text.rstrip("\n")
    prefix = f"{body}\n\n" if body else ""
    return f"{prefix}{heading}\n\n", prefix.count("\n")
