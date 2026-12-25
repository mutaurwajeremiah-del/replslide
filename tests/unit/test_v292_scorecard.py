"""v2.9.2: scoring what a model wrote, so a change of model or prompt can be judged."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from application.ai_studio.scorecard import score_lesson, score_reply

ROOT = Path(__file__).resolve().parents[2]
NOTE = "Ask the class to predict the next step before you show it, then compare two answers aloud and name the difference."


def _good() -> dict:
    return {
        "objectives": ["Trace binary search on eight items", "Explain why the list must be sorted"],
        "slides": [
            {"title": t, "bullets": ["Halve the range each step", "Stop when it is empty"], "notes": NOTE}
            for t in ("A guessing game", "Halving the range", "When it breaks", "Counting the steps")
        ],
        "polls": [{"question": "How many steps for 16 items?", "options": ["4", "8", "16"], "correct_option": "A", "explanation": "Halving."}],
        "code": [{"language": "python", "filename": "s.py", "source": "def f(x):\n    return x\n", "explains": "x"}],
        "takeaway": "Every comparison halves what is left.",
    }


def test_a_lesson_worth_teaching_scores_full_marks():
    score = score_reply(json.dumps(_good()))
    assert score.failed == [] and score.value == 1.0


@pytest.mark.parametrize(
    "spoil,check",
    [
        (lambda d: d.update(slides=d["slides"][:2]), "slides"),
        (lambda d: d["slides"][0].update(notes="Talk."), "notes"),
        (lambda d: d["slides"][0].update(bullets=["word " * 30]), "bullets"),
        (lambda d: d.update(polls=[]), "poll"),
        (lambda d: d.update(objectives=["Understand searching", "Know sorting"]), "objectives"),
        (lambda d: d["code"][0].update(source="def f(:\n"), "code"),
        (lambda d: d["slides"][0].update(bullets=["see https://nowhere.invalid/x"]), "links"),
        (lambda d: d["slides"][1].update(title="A guessing game"), "titles"),
        (lambda d: d.pop("takeaway"), "takeaway"),
    ],
)
def test_each_weakness_is_named(spoil, check):
    lesson = _good()
    spoil(lesson)
    score = score_lesson(lesson)
    assert [name for name, _why in score.failed] == [check], score.failed
    assert score.value < 1.0


def test_a_reply_that_is_not_a_lesson_scores_nothing():
    assert score_reply("Sorry, I can't help with that.").value == 0.0


def test_the_tool_sends_nothing_until_told_to(tmp_path):
    run = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "eval_ai_studio.py"), "--provider", "anthropic"],
        capture_output=True, timeout=90, cwd=str(tmp_path), encoding="utf-8", errors="replace",
    )
    assert run.returncode == 2 and "--send" in run.stdout and "Nothing was sent" in run.stdout


def test_the_tool_scores_a_saved_reply(tmp_path):
    reply = tmp_path / "reply.json"
    reply.write_text(json.dumps(_good()), encoding="utf-8")
    run = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "eval_ai_studio.py"), "--reply", str(reply)],
        capture_output=True, timeout=90, cwd=str(tmp_path), encoding="utf-8", errors="replace",
    )
    assert run.returncode == 0 and "100%" in run.stdout, run.stdout + run.stderr
