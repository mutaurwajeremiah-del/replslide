"""v2.9.1: what the picture on a lesson's card shows is decided from what is in the lesson."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from application.lesson_cover import TOPICS, LessonWords, colour_places, plan_cover, read_words, topic_of
from application.lesson_preview import LessonPreview, read_preview


@pytest.mark.parametrize("name, topic", [
    ("Sorting Algorithms", "sorting"), ("Bubble_Sort", "sorting"), ("Searching and Hashing", "hashing"),
    ("Binary Search, Traced", "searching"), ("Recursion with Trees", "tree"), ("Recursion", "recursion"),
    ("Limits and Continuity", "curve"), ("Integration by Parts", "area"), ("Matrices 101", "matrix"),
    ("Monte Carlo Pi", "random"), ("Normal Distribution", "bell"), ("Graph Traversal BFS", "graph"),
    ("Linked Lists in C", "linked"), ("Stacks and Queues", "stack"), ("Big-O Notation", "growth"),
    ("SQL Joins", "database"), ("Binary Numbers", "bits"), ("Sets and Logic", "sets"),
    ("Trigonometry", "wave"), ("Neural Networks", "neurons"), ("Computer Networks", "network"),
    ("Object Oriented Programming", "classes"), ("While Loops", "loop"), ("Pointers", "linked"),
    ("Dynamic Programming", "grid"), ("Strings", "letters"), ("Threads and Processes", "lanes"),
    ("Arrays", "array"), ("Functions in Python", "machine"), ("Pythagoras", "geometry"),
])
def test_the_name_tells_the_topic(name, topic) -> None:
    assert topic_of(name, LessonWords()) == topic


@pytest.mark.parametrize("name", ["Lecture 01", "Week 3", "My lesson", "Sample", "Street maps", "Important dates", ""])
def test_names_that_say_nothing_give_no_topic(name) -> None:
    assert topic_of(name, LessonWords()) == ""


def test_notes_and_code_tell_the_topic_when_the_name_does_not() -> None:
    assert topic_of("Lecture 04", LessonWords(headings=("Hash tables", "Collisions"))) == "hashing"
    assert topic_of("Lecture 04", LessonWords(code=("def binary_search(arr, target):", "    low = 0"))) == "searching"
    assert topic_of("Sorting", LessonWords(headings=("A tree",), code=("tree = 1",))) == "sorting", "the name counts most"
    assert topic_of("Lecture 04", LessonWords(code=("int sort = 0;",))) == "", "one word in the code is not a topic"


def test_the_best_picture_the_lesson_can_give_is_chosen() -> None:
    code = LessonWords(code=("int main(void) {", '    printf("Hello");', "    return 0;", "}"))
    notes = LessonWords(headings=("Welcome", "What we need", "Homework"))
    assert plan_cover("Sorting", LessonPreview(picture="x.png")).style == "slide"
    assert plan_cover("Sorting", LessonPreview(kind="C", words=code)).style == "topic"
    assert plan_cover("Lecture 01", LessonPreview(kind="C", words=code)).style == "code"
    assert plan_cover("Lecture 01", LessonPreview(kind="Notes", words=notes)).style == "notes"
    assert plan_cover("Lecture 01", LessonPreview(kind="Slides")).style == "slides"
    assert plan_cover("Lecture 01", LessonPreview()).style == "shapes"


def test_the_title_on_the_cover_is_the_notes_own_title_when_it_says_more() -> None:
    words = LessonWords(headings=("Hashing: find it without searching for it", "Buckets"))
    assert plan_cover("Week 5", LessonPreview(words=words)).title == "Hashing: find it without searching for it"
    assert plan_cover("Week 5", LessonPreview(words=LessonWords(headings=("Notes", "Buckets")))).title == "Week 5"
    assert plan_cover("Week 5", LessonPreview(words=LessonWords(headings=("x" * 90,)))).title == "Week 5"


def test_the_same_lesson_always_gets_the_same_cover() -> None:
    a, b = plan_cover("Sorting", LessonPreview()), plan_cover("Sorting", LessonPreview())
    assert a == b and a.seed != plan_cover("Sorting 2", LessonPreview()).seed


def test_colours_differ_between_lessons_and_do_not_follow_the_order() -> None:
    names = ["Searching and Hashing", "Recursion with Trees", "Limits and Continuity", "Sorting", "Sets", "Graphs"]
    places = colour_places(names, 8)
    assert len(set(places.values())) == 6
    assert colour_places(list(reversed(names)), 8) == places
    many = colour_places([f"Lecture {i}" for i in range(20)], 8)
    assert set(many.values()) == set(range(8)), "more lessons than colours: they are shared out"


def _lesson(root: Path, **files: str) -> Path:
    root.mkdir()
    for name, text in files.items():
        p = root / name.replace("__", "/").replace("_dot_", ".")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return root


def test_the_words_are_read_from_the_notes_and_the_open_file(tmp_path) -> None:
    root = _lesson(tmp_path / "L", notes__notes_dot_md="# Hash tables\n\ntext\n```\n# not a heading\n```\n## Collisions **here**\n",
                   src__a_dot_py="import os\n\n\ndef add(a, b):\n    return a + b\n", src__b_dot_py="x = 1\n")
    w = read_words(root, "src/a.py")
    assert w.headings == ("Hash tables", "Collisions here")
    assert w.code[:2] == ("import os", "def add(a, b):")
    assert read_words(root, "../../outside.py").code[0] in ("import os", "x = 1"), "never outside the lesson"
    assert read_words(tmp_path / "none", "") == LessonWords()


def test_a_preview_brings_the_words_only_when_there_is_no_picture(tmp_path) -> None:
    root = _lesson(tmp_path / "L", notes__notes_dot_md="# Limits\n",
                   project_dot_pw_dot_json=json.dumps({"workspace_type": "notes_only", "ui": {}}))
    assert read_preview(root).words.headings == ("Limits",)


def test_huge_or_damaged_files_do_not_slow_or_stop_home(tmp_path) -> None:
    root = _lesson(tmp_path / "L", notes__notes_dot_md="# Title\n" + "x" * 5_000_000)
    (root / "src").mkdir()
    (root / "src" / "main.c").write_bytes(b"\xff\xfe\x00\x01" * 100)
    w = read_words(root, "src/main.c")
    assert w.headings == ("Title",) and w.code == (), "a file that is not text gives no lines"


def test_every_topic_has_words_to_find_it() -> None:
    assert len(TOPICS) >= 28 and all(TOPICS.values())


def test_headings_every_notes_file_has_are_left_out(tmp_path) -> None:
    root = _lesson(tmp_path / "L", notes__notes_dot_md="## Slide 1\n# Monte Carlo Estimation of $\\pi$\n## Slide 2\n### $$\\frac{a}{b}$$\n")
    assert read_words(root, "").headings == ("Monte Carlo Estimation of π",)
