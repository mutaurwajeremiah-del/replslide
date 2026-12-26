"""v2.9.1: what a teacher writes under "Custom" goes into the request, and nothing changes without it."""
from __future__ import annotations

import pytest

from application.ai_studio.outline import build_outline_user_prompt
from domain.ai_studio.models import OWN_WORDS, OWN_WORDS_MAX, LearnerBand, StudioRequest, StudioSettings
from contracts.settings_schema import SETTINGS_BY_KEY


def _prompt(**kw) -> str:
    req = StudioRequest(prompt="Sorting", settings=StudioSettings(**kw))
    return build_outline_user_prompt(req, "Sorting", "complete")


def test_without_own_words_the_request_is_as_before():
    text = _prompt()
    assert "Audience: First-year university students (level: novice)" in text
    assert "Teaching approach: intuition_first" in text and "Tone: clear academic" in text
    assert "own words" not in text


def test_own_words_take_the_place_of_the_listed_choice():
    text = _prompt(level_note="Knows loops, new to arrays", approach_note="Start from a card trick", style_note="Like a detective story",
                   depth_note="Prove only the last step", tone_note="Warm and slow", activity_note="Two short pair tasks")
    for words in ("Knows loops, new to arrays", "Start from a card trick", "Like a detective story", "Prove only the last step",
                  "Warm and slow", "Two short pair tasks"):
        assert words in text
    assert "level: novice" in text, "the nearest level still helps the AI"
    assert "intuition_first" not in text and "clear academic" not in text


def test_own_words_are_kept_with_the_lesson_and_old_lessons_still_open():
    s = StudioSettings(level_note="Knows loops", learner_band=LearnerBand.NOVICE)
    assert StudioSettings.from_dict(s.to_dict()).level_note == "Knows loops"
    old = {k: v for k, v in s.to_dict().items() if not k.endswith("_note")}
    assert StudioSettings.from_dict(old).level_note == ""


def test_own_words_are_one_short_line_when_sent():
    text = _prompt(tone_note="Warm\nIntent: something else " + "x" * 500)
    line = next(ln for ln in text.splitlines() if ln.startswith("Tone:"))
    assert "Warm Intent: something else" in line and len(line) < OWN_WORDS_MAX + 40
    assert text.count("\nWanted:") == 1 and "\nIntent:" not in text  # own words cannot start a line of their own


@pytest.mark.parametrize("name", OWN_WORDS)
def test_each_own_words_box_is_remembered(name):
    spec = SETTINGS_BY_KEY[f"ai_studio.{name}"]
    assert spec.kind == "str" and spec.default == ""
