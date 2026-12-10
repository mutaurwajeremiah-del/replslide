"""What kind of topic a lesson is, so every offline template agrees on it.

The offline (no-AI) templates only have real content for a few topic families. Every
builder asks :func:`topic_family` first, so a sorting lecture never gets binary-search
slides, and a topic with no built-in content gets plain placeholders rather than
somebody else's examples, code or Big-O chart.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

EIGEN, SEARCH, SORTING, GENERAL = "eigen", "search", "sorting", "general"

_SEARCH_RE = re.compile(r"\b(?:binary[\s-]+search\w*|bisect\w*|bisection|search\w*)\b")
# sort, sorts, sorting, quicksort, bubble-sort, mergesort ... but not "sorted" or "assorted"
_SORT_RE = re.compile(r"(?:\b|[a-z])sort(?:s|ing)?\b")


def topic_family(topic: str) -> str:
    """``eigen``, ``search``, ``sorting`` or ``general`` for a topic or request text."""
    low = " ".join(str(topic or "").lower().split())
    if "eigen" in low:
        return EIGEN
    if _SEARCH_RE.search(low):
        return SEARCH
    if _SORT_RE.search(low):
        return SORTING
    return GENERAL


def scaling_profile(topic: str) -> Optional[Dict[str, object]]:
    """The cost comparison a topic's chart, table and equation show, or None when the
    topic has no built-in one (then no Big-O chart is made up for it)."""
    fam = topic_family(topic)
    if fam == SEARCH:
        return {
            "series": [("Linear scan O(n)", [16, 64, 256, 1024]), ("Binary search O(log n)", [4, 6, 8, 10])],
            "headers": ["Approach", "Time", "Space"],
            "rows": [["Linear scan", "O(n)", "O(1)"], ["Binary search (sorted input)", "O(log n)", "O(1)"]],
            "equation": "T(n) = T(n/2) + O(1)",
            "curves": ["O(log n)", "O(n)"],  # slower growth first, faster second
            "y_label": "Comparisons",
        }
    if fam == SORTING:
        return {
            "series": [
                ("Bubble Sort O(n²)", [256, 4096, 65536, 1048576]),
                ("Merge / Quick Sort O(n log n)", [64, 384, 2048, 10240]),
            ],
            "headers": ["Algorithm", "Time", "Extra space"],
            "rows": [
                ["Bubble Sort", "O(n²)", "O(1)"],
                ["Merge Sort", "O(n log n)", "O(n)"],
                ["Quick Sort", "O(n log n) average, O(n²) worst", "O(log n)"],
            ],
            "equation": "T(n) = 2T(n/2) + O(n)",
            "curves": ["O(n log n)", "O(n²)"],
            "y_label": "Comparisons",
        }
    if fam == EIGEN:
        return {
            "series": [
                ("Dense matrix-vector O(n²)", [256, 4096, 65536, 1048576]),
                ("Matrix-free stencil O(n)", [16, 64, 256, 1024]),
            ],
            "headers": ["One power-iteration step", "Time", "Memory"],
            "rows": [["Dense matrix-vector product", "O(n²)", "O(n²)"], ["Matrix-free stencil", "O(n)", "O(n)"]],
            "equation": "A v = \\lambda v",
            "curves": ["O(n)", "O(n²)"],
            "y_label": "Operations per step",
        }
    return None


def equations_for(topic: str) -> List[str]:
    prof = scaling_profile(topic)
    return [str(prof["equation"])] if prof else []


def structure_example(topic: str) -> Tuple[List[str], Dict[str, str]]:
    """Cells, caption and pointer for a 'structure diagram' of this topic."""
    fam = topic_family(topic)
    if fam == SORTING:
        return ["5", "2", "9", "1", "7"], {"caption": "Index 0 to 4, unsorted: compare neighbours", "pointer": "compare"}
    if fam == SEARCH:
        return ["3", "7", "9", "12", "15", "21"], {"caption": "Index 0 to 5, sorted", "pointer": "mid"}
    return ["A", "B", "C", "D", "E"], {"caption": "Each part of the structure, in order", "pointer": "focus"}
