"""Find the part of the teacher's files that a request is about (BM25, all on this computer).

Files are cut into short passages that know where they came from (page, slide, section or
lines), so what is sent can be named and a citation can be checked against it.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import List, Sequence, Tuple

PASSAGE_CHARS = 700
_WORD = re.compile(r"[a-z0-9][a-z0-9+#]*")
_STOP = frozenset(
    "a an and are as at be but by can do for from how i in into is it its of on or so that the their them then there "
    "these this to was we what when which with you your teach lesson class minute minutes slide slides about explain "
    "make create please".split()
)


@dataclass(frozen=True)
class Passage:
    file: str
    where: str  # "page 3" | "slide 7" | "lines 10-24"
    text: str
    order: int  # position across all files, so what is sent reads in order

    @property
    def label(self) -> str:
        return f"{self.file}, {self.where}"


def words(text: str) -> List[str]:
    out = []
    for w in _WORD.findall(text.lower()):
        if w in _STOP:
            continue
        out.append(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def _chunks(lines: Sequence[str], first_line: int = 1) -> List[Tuple[int, int, str]]:
    """(first line, last line, text) pieces of about PASSAGE_CHARS, breaking before a heading."""
    out: List[Tuple[int, int, str]] = []
    held: List[str] = []
    size, start = 0, first_line
    for n, line in enumerate(lines, start=first_line):
        for piece in [line[i : i + PASSAGE_CHARS] for i in range(0, len(line), PASSAGE_CHARS)] or [""]:
            if held and (size + len(piece) > PASSAGE_CHARS or piece.startswith("#")):
                out.append((start, n, "\n".join(held)))
                held, size, start = [], 0, n
            held.append(piece)
            size += len(piece) + 1
    if held:
        out.append((start, first_line + len(lines) - 1, "\n".join(held)))
    return [(a, b, t.strip()) for a, b, t in out if t.strip()]


def passages(items: Sequence) -> List[Passage]:
    """Every readable file as passages. Pages are separated by form feeds; slides by their headings."""
    out: List[Passage] = []
    for item in items:
        if not item.ok:
            continue
        if item.kind == "pdf":
            for number, page in enumerate(item.text.split("\f"), start=1):
                for _a, _b, text in _chunks(page.split("\n")):
                    out.append(Passage(item.name, f"page {number}", text, len(out)))
            continue
        slide = ""
        for first, last, text in _chunks(item.text.split("\n")):
            heading = re.match(r"# Slide (\d+):", text)
            if item.kind == "pptx":
                slide = f"slide {heading.group(1)}" if heading else slide
            where = slide or (f"lines {first}-{last}" if last > first else f"line {first}")
            out.append(Passage(item.name, where, text, len(out)))
    return out


def search(found: Sequence[Passage], query: str, limit: int = 8) -> List[Passage]:
    """The passages that best match the query, best first (BM25); [] when no word matches."""
    wanted = set(words(query))
    if not wanted or not found:
        return []
    counts = [Counter(words(p.text)) for p in found]
    mean = sum(sum(c.values()) for c in counts) / len(counts) or 1.0
    seen = {w: sum(1 for c in counts if w in c) for w in wanted}
    scored = []
    for passage, c in zip(found, counts):
        length = sum(c.values())
        score = sum(
            math.log(1 + (len(found) - seen[w] + 0.5) / (seen[w] + 0.5)) * (c[w] * 2.2) / (c[w] + 1.2 * (0.25 + 0.75 * length / mean))
            for w in wanted
            if c[w]
        )
        if score > 0:
            scored.append((-score, passage.order, passage))
    return [p for _s, _o, p in sorted(scored)][:limit]


def pick(items: Sequence, query: str, budget: int) -> List[Passage]:
    """Passages to send within ``budget`` characters: the opening of each file, then the best matches."""
    found = passages(items)
    firsts = {}
    for p in found:
        firsts.setdefault(p.file, p)
    share = max(200, budget // (2 * max(1, len(firsts))))
    chosen = {p.order: Passage(p.file, p.where, p.text[:share], p.order) for p in firsts.values()}
    left = budget - sum(len(p.text) for p in chosen.values())
    ranked = search(found, query, limit=len(found)) or found
    for p in ranked:
        have = len(chosen[p.order].text) if p.order in chosen else 0
        cost = len(p.text) - have
        if cost <= left:
            chosen[p.order] = p
            left -= cost
        if left < 120:
            break
    return [chosen[k] for k in sorted(chosen)]
