"""What the sample lessons carry besides slides, code and notes: a recorded session, class questions,
example answers, pause points, equation history and a course (v2.9.1).

Every file here is one the app writes itself, in the same place and format.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Sequence

from application.course_service import COURSE_FILE_NAME, CourseService
from core.atomicio import atomic_write_text
from domain.course import CourseLessonRef, CourseSpec
from domain.equation_history import EquationRecord
from domain.session_timeline import Delta, Event, Marker, SessionStart, Snap, apply_delta, compute_delta, encode

# ------------------------------------------------------------------ Sorting Showdown

JAVA_SORT = '''// The same bubble sort in Java. Press Ctrl+F5 to run it.
public class SortDemo {
    static void sortArray(int[] a) {
        for (int i = 0; i < a.length - 1; i++) {
            for (int j = 0; j < a.length - 1 - i; j++) {
                if (a[j] > a[j + 1]) {
                    int tmp = a[j];
                    a[j] = a[j + 1];
                    a[j + 1] = tmp;
                    System.out.println("@viz array swap=" + j + "," + (j + 1));
                }
            }
        }
    }

    public static void main(String[] args) {
        int[] data = {42, 17, 8, 99, 23, 4, 15, 16};
        System.out.println("@viz array [42,17,8,99,23,4,15,16]");
        sortArray(data);
        StringBuilder line = new StringBuilder();
        for (int value : data) {
            line.append(value).append(' ');
        }
        System.out.println(line.toString().trim());
    }
}
'''

JS_SORT = '''// The same bubble sort in JavaScript. Press Ctrl+F5 to run it.
function sortArray(a) {
  for (let i = 0; i < a.length - 1; i++) {
    for (let j = 0; j < a.length - 1 - i; j++) {
      if (a[j] > a[j + 1]) {
        [a[j], a[j + 1]] = [a[j + 1], a[j]];
        console.log(`@viz array swap=${j},${j + 1}`);
      }
    }
  }
  return a;
}

const data = [42, 17, 8, 99, 23, 4, 15, 16];
console.log(`@viz array [${data}]`);
console.log(sortArray(data).join(" "));
'''


def _typed(text: str, t: float, file: str, old: str, new: str, events: list[Event], pace: float = 0.5) -> tuple[str, float]:
    """Turn ``old`` into ``new`` the way a person types it: only what is added, word by word."""
    found = compute_delta(text, text.replace(old, new, 1))
    if found is None:
        raise ValueError(f"nothing to type: {old!r}")
    at, removed, added = found
    for word in re.findall(r"\s*\S+|\s+$", added):
        t += pace
        events.append(Delta(t, file, at, removed, word))
        text = apply_delta(text, at, removed, word)
        at, removed = at + len(word), 0
    return text, t


def recorded_session(file: str, code: str) -> str:
    """A short lesson, ready for Session replay: the early exit is typed into the bubble sort."""
    events: list[Event] = [SessionStart("5a3b1e000001", "Example lesson"), Snap(0.0, file, code),
                           Marker(1.0, "slide", "Slide 2: Bubble sort, one pass at a time")]
    events.append(Marker(12.0, "run", "Run main.c"))
    text, t = _typed(code, 24.0, file, "#include <stdio.h>\n", "#include <stdbool.h>\n#include <stdio.h>\n", events)
    events.append(Marker(t + 4, "chapter", "Remember whether anything moved"))
    text, t = _typed(text, t + 8, file, "    for (int i = 0; i < n - 1; ++i) {\n",
                     "    for (int i = 0; i < n - 1; ++i) {\n        bool swapped = false;\n", events)
    text, t = _typed(text, t + 6, file, "                show_swap(j);\n",
                     "                show_swap(j);\n                swapped = true;\n", events)
    events.append(Marker(t + 5, "chapter", "Stop as soon as nothing moves"))
    text, t = _typed(text, t + 10, file, "            }\n        }\n    }\n",
                     "            }\n        }\n        if (!swapped) {\n            break;\n        }\n    }\n", events)
    events.append(Marker(t + 6, "run", "Run main.c"))
    events.append(Marker(t + 20, "slide", "Slide 4: What to remember"))
    return "".join(encode(e) + "\n" for e in events)


# ------------------------------------------------------------------ Monte Carlo

MEAN_LATEX = r"\hat{\pi}_N = \frac{4}{N} \sum_{i=1}^{N} \mathbf{1}\{X_i^2 + Y_i^2 \le 1\}"
ERROR_LATEX = r"\mathrm{SE}(\hat{\pi}_N) = 4 \sqrt{\frac{p(1-p)}{N}} = \mathcal{O}(N^{-1/2})"
EQUATIONS = (
    EquationRecord("5a3b1e01", "2026-01-12T09:05:00", "editor", MEAN_LATEX, display=True),
    EquationRecord("5a3b1e02", "2026-01-12T09:12:00", "typed", ERROR_LATEX, display=True),
)


def equation_history() -> str:
    return "".join(r.to_json() + "\n" for r in EQUATIONS)


# ------------------------------------------------------------------ Binary Search

BINARY_SEARCH_PICTURE = '''"""Binary search as a picture: run it, then open Visualizer to watch the range shrink."""


def binary_search(arr: list[int], target: int) -> int:
    lo, hi = 0, len(arr) - 1
    print(f"@viz array {arr}")
    while lo <= hi:
        mid = (lo + hi) // 2
        print(f"@viz pointer lo={lo} mid={mid} hi={hi}")
        if arr[mid] == target:
            print(f"@viz array mark={mid}")
            return mid
        if arr[mid] < target:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1


if __name__ == "__main__":
    print("Found at", binary_search([2, 5, 11, 17, 23, 31, 47, 59, 71, 89], 47))
'''

QUESTIONS = [
    {
        "id": "predict_output", "kind": "predict", "question": "What does binary_search.py print?",
        "options": ["Found 47 at index 5", "Found 47 at index 6", "Found 47 at index 7", "Found 47 at index -1"],
        "correct_option": "Found 47 at index 6",
        "explanation": "Counting starts at 0, so the seventh number has index 6.",
    },
    {
        "id": "how_many_steps", "kind": "predict", "question": "The list has 1,000 sorted numbers. At most how many does it look at?",
        "options": ["10", "100", "500", "1,000"], "correct_option": "10",
        "explanation": "Each look halves what is left, and 1,000 can be halved about 10 times.",
    },
    {
        "id": "needs_order", "kind": "concept", "question": "What must be true before binary search works?",
        "options": ["The list is sorted", "The list has no repeats", "The list has an even length"],
        "correct_option": "The list is sorted",
        "explanation": "Without order, a number that is too small says nothing about which half to keep.",
    },
]

#: Two answers as students would send them. The first is right, the second forgets to move past ``mid``.
ANSWERS = {
    "Example-1/binary_search.py": '''def binary_search(arr, target):
    lo, hi = 0, len(arr) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if arr[mid] == target:
            return mid
        if arr[mid] < target:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1
''',
    "Example-2/binary_search.py": '''def binary_search(arr, target):
    lo, hi = 0, len(arr) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if arr[mid] == target:
            return mid
        if arr[mid] < target:
            lo = mid
        else:
            hi = mid
    return -1
''',
}


def write_class_files(root: Path, lessons: Sequence[tuple[str, str, str]], pause_file: str, pause_line: int) -> None:
    """Questions, example answers, a pause point, and a course naming the sample folders beside this one."""
    files = {
        "polls/conceptest_poll.json": json.dumps(QUESTIONS, indent=2, ensure_ascii=False) + "\n",
        ".pw/breakpoints.json": json.dumps({pause_file: [pause_line]}, indent=2) + "\n",
        **{f"submissions/example-class/{name}": code for name, code in ANSWERS.items()},
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(root / rel, text)
    (root / "course").mkdir(exist_ok=True)
    refs = tuple(CourseLessonRef(lesson_id, title, str(root.parent / folder), week=week)
                 for week, (lesson_id, title, folder) in enumerate(lessons, start=1))
    CourseService().save_course(root / "course" / COURSE_FILE_NAME, CourseSpec("Introduction to algorithms", lessons=refs))
