"""Decides what the picture on a lesson's card shows (v2.9.1). It draws nothing itself.

In order: the lesson's own slide; a picture of its topic; its real code; its real headings; plain
shapes. The topic comes from words in the name, then the notes, then the code, so a lesson called
"Lecture 04" about hash tables still gets a picture of a hash table.
"""
from __future__ import annotations

import re
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, Sequence

if TYPE_CHECKING:
    from application.lesson_preview import LessonPreview

# Each word is matched whole, with or without an "s"; "a b" matches the two words in a row.
# When two topics score the same, the one written first wins: the more particular ones come first.
TOPICS: dict[str, tuple[str, ...]] = {
    "hashing": ("hash", "hashing", "hash table", "hashmap", "hash map", "collision", "bucket"),
    "neurons": ("neural", "neural network", "deep learning", "machine learning", "perceptron", "backpropagation"),
    "network": ("computer network", "networking", "network", "tcp", "http", "protocol", "client server", "router", "internet"),
    "grid": ("dynamic programming", "memoization", "memoisation", "knapsack", "tabulation", "game of life"),
    "tree": ("tree", "bst", "heap", "trie", "binary tree"),
    "graph": ("graph", "bfs", "dfs", "dijkstra", "traversal", "shortest path", "spanning"),
    "linked": ("linked list", "linked", "pointer", "malloc", "dynamic memory"),
    "stack": ("stack", "queue", "deque", "lifo", "fifo"),
    "sorting": ("sort", "sorting", "bubble sort", "quicksort", "mergesort", "insertion sort", "selection sort", "merge sort", "quick sort"),
    "searching": ("search", "searching", "binary search", "linear search", "linear scan"),
    "recursion": ("recursion", "recursive", "factorial", "fibonacci", "hanoi", "backtracking"),
    "growth": ("big o", "complexity", "asymptotic", "growth rate", "running time", "efficiency"),
    "random": ("monte carlo", "random", "simulation", "randomness", "random number"),
    "bell": ("normal distribution", "statistic", "probability", "distribution", "variance", "standard deviation", "regression", "hypothesis"),
    "area": ("integral", "integration", "riemann", "area under", "antiderivative"),
    "curve": ("limit", "derivative", "calculus", "differentiation", "continuity", "function graph", "parabola", "quadratic", "polynomial", "tangent", "optimisation", "optimization"),
    "matrix": ("matrix", "matrices", "linear algebra", "eigenvalue", "eigenvector", "determinant", "vector"),
    "wave": ("trigonometry", "sine", "cosine", "wave", "fourier", "signal", "oscillation", "sound"),
    "geometry": ("geometry", "triangle", "circle", "pythagoras", "angle", "polygon"),
    "sets": ("set", "logic", "venn", "boolean", "truth table", "discrete", "union", "proposition"),
    "bits": ("binary", "binary number", "hexadecimal", "bit", "bitwise", "number system", "encoding", "cryptography", "encryption"),
    "database": ("database", "sql", "join", "relational", "normalisation", "normalization", "query"),
    "classes": ("object oriented", "oop", "inheritance", "polymorphism", "class", "classes", "object", "uml"),
    "lanes": ("thread", "process", "processes", "concurrency", "parallel", "scheduling", "operating system", "multithreading"),
    "loop": ("loop", "while loop", "for loop", "iteration", "control flow", "flowchart"),
    "letters": ("string", "text processing", "character", "palindrome", "regex", "regular expression", "caesar"),
    "array": ("array", "list", "slicing", "two pointer", "vectorisation"),
    "machine": ("function", "parameter", "method", "input output", "module"),
    "orbit": ("physics", "motion", "projectile", "mechanics", "gravity", "velocity", "acceleration"),
    "molecule": ("chemistry", "molecule", "atom", "chemical", "organic", "biology", "cell", "dna"),
}
# Words every lesson's notes or code may hold without being about them.
_WEAK_IN_CODE = {"set", "list", "class", "classes", "object", "string", "function", "method", "query", "process", "limit",
                 "module", "loop", "array", "random", "text processing", "character", "parameter", "union", "vector", "join", "bit", "cell"}
_DULL_TITLES = {"notes", "lecture notes", "lesson notes", "introduction", "overview", "agenda", "welcome", "untitled", "title",
                "speaker notes", "today", "plan", "outline", "contents", "summary", "objectives", "learning objectives"}
_GREEK = {"pi": "π", "theta": "θ", "lambda": "λ", "sigma": "σ", "alpha": "α", "beta": "β"}
_HEAD_BYTES = 6000
_CODE_FILES = (".py", ".c", ".cpp", ".java", ".js", ".r", ".h")
_ONLINE_ONLY = 0x00400000  # FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS: reading it would wait for OneDrive


@dataclass(frozen=True)
class LessonWords:
    """The start of a lesson's notes and code."""

    headings: tuple[str, ...] = ()
    code: tuple[str, ...] = ()


@dataclass(frozen=True)
class CoverPlan:
    style: str  # slide | topic | code | notes | slides | shapes
    title: str
    topic: str = ""
    lines: tuple[str, ...] = ()
    seed: int = 0


def plan_cover(name: str, preview: "LessonPreview") -> CoverPlan:
    seed, words = zlib.crc32(name.encode("utf-8")), preview.words
    title = _title(name, words)
    if preview.picture:
        return CoverPlan("slide", title, seed=seed)
    topic = topic_of(name, words)
    if topic:
        return CoverPlan("topic", title, topic, seed=seed)
    if len(words.code) >= 3 and preview.kind not in ("Notes", "Slides"):
        return CoverPlan("code", title, lines=words.code, seed=seed)
    points = tuple(h for h in words.headings if h != title)
    if points:
        return CoverPlan("notes", title, lines=points, seed=seed)
    return CoverPlan("slides" if preview.kind == "Slides" else "shapes", title, seed=seed)


def _title(name: str, words: LessonWords) -> str:
    """The first heading of the notes when it says something, or else the lesson's name."""
    first = words.headings[0] if words.headings else ""
    good = 6 <= len(first) <= 60 and first.casefold().strip(" .:") not in _DULL_TITLES
    return first if good else name


# -- the topic ---------------------------------------------------------------

def _plain(text: str) -> str:
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)  # mergeSort -> merge Sort
    return f" {' '.join(re.findall(r'[a-z]+', text.casefold()))} "


def _pattern(word: str) -> re.Pattern[str]:
    return re.compile(rf" {word}(?:e?s)?(?= )")


_PATTERNS = {t: tuple((w, _pattern(w)) for w in ws) for t, ws in TOPICS.items()}


def topic_of(name: str, words: LessonWords) -> str:
    """The topic with the most telling words, or "" when nothing is clear."""
    in_name, in_notes, in_code = _plain(name), _plain(" . ".join(words.headings)), _plain(" ".join(words.code))
    best, best_score = "", 0
    for topic, patterns in _PATTERNS.items():
        score = 0
        for word, pattern in patterns:
            size = 1 + word.count(" ")  # "binary search" says more than "binary"
            if pattern.search(in_name):
                score += 100 * size
            if pattern.search(in_notes):
                score += 10 * size
            if word not in _WEAK_IN_CODE:
                score += min(3, len(pattern.findall(in_code))) * size
        if score > best_score:
            best, best_score = topic, score
    return best if best_score >= 2 else ""


# -- the colour --------------------------------------------------------------

def colour_places(names: Iterable[str], count: int) -> dict[str, int]:
    """A colour number for each lesson. Lessons shown together differ as long as there are colours
    left, and opening one, which only changes the order, changes no colour."""
    places: dict[str, int] = {}
    free = set(range(count))
    for name in sorted(set(names)):
        place = zlib.crc32(name.encode("utf-8")) % count
        while place not in free:
            place = (place + 1) % count
        places[name] = place
        free.discard(place)
        free = free or set(range(count))
    return places


# -- reading -----------------------------------------------------------------

def read_words(root: Path, active_file: str) -> LessonWords:
    """The headings of the notes and the first lines of the file last worked on."""
    notes = _head(root / "notes" / "notes.md")
    return LessonWords(_headings(notes), _code_lines(_head(_code_file(root, active_file))))


def _head(path: Path | None) -> str:
    if path is None:
        return ""
    try:
        if getattr(path.stat(), "st_file_attributes", 0) & _ONLINE_ONLY:
            return ""
        with path.open("rb") as f:
            raw = f.read(_HEAD_BYTES)
    except OSError:
        return ""
    if b"\x00" in raw:
        return ""
    return raw.decode("utf-8", errors="ignore").lstrip("\ufeff")


def _code_file(root: Path, active: str) -> Path | None:
    try:
        src = (root / "src").resolve()
        if active:
            chosen = (root / active).resolve()
            if chosen.suffix.lower() in _CODE_FILES and chosen.is_relative_to(root.resolve()) and chosen.is_file():
                return chosen
        return next((p for p in sorted(src.iterdir()) if p.suffix.lower() in _CODE_FILES and p.is_file()), None)
    except (OSError, ValueError):
        return None


def _headings(text: str) -> tuple[str, ...]:
    found: list[str] = []
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        m = None if fenced else re.match(r"#{1,4}\s+(.+?)\s*#*$", line)
        if m:
            words = re.sub(r"\\(pi|theta|lambda|sigma|alpha|beta)\b", lambda g: _GREEK[g.group(1)], m.group(1))
            words = " ".join(re.sub(r"[*_`$]+", "", words).split())
            if words and "\\" not in words and not re.fullmatch(r"slides? \d+\W*", words, re.IGNORECASE):
                found.append(words)
        if len(found) == 8:
            break
    return tuple(found)


def _code_lines(text: str) -> tuple[str, ...]:
    lines: Sequence[str] = [ln.expandtabs(4).rstrip()[:80] for ln in text.splitlines()]
    return tuple(ln for ln in lines if ln.strip())[:24]
