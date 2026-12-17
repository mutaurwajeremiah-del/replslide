"""A11 Pause & Predict (Build File 3.1.13), Qt-free: output matching, the two votes, the
show-of-hands fallback, questions from files, and what is saved (aggregates only)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from domain.predict import (
    PredictRound,
    letters,
    load_questions,
    match_output,
    normalise_output,
)


# -- output -> option matching: whitespace and list formatting never decide it

@pytest.mark.parametrize(
    "output,options,expected",
    [
        ("[12, 8, 42, 23, 4, 15, 50]\n", ("[12, 8, 42, 23, 4, 15, 50]", "[8, 12, 42]", "error"), 0),
        ("12 8 42 23 4 15 50", ("[42, 12]", "[12, 8, 42, 23, 4, 15, 50]"), 1),
        ("12,8,42,23,4,15,50\r\n", ("[12, 8, 42, 23, 4, 15, 50]", "nothing"), 0),
        ("  Sum:   6  \n", ("sum: 6", "Sum: 9"), 0),
        ("pass 1\n[12, 8, 42, 23, 50]\n", ("[12, 8, 42, 23, 50]", "[42, 12, 8, 23, 50]"), 0),  # last line
        ("7\n", ("6", "8"), None),
        ("", ("6", "8"), None),
        ("6\n6\n", ("6", "6 6"), 1),  # whole output wins over the last line
    ],
)
def test_match_output(output: str, options: tuple, expected) -> None:
    assert match_output(output, options) == expected


def test_normalise_output_ignores_brackets_commas_case_and_spacing() -> None:
    assert normalise_output("[1,  2,3]\n") == normalise_output("1 2 3") == "1 2 3"
    assert normalise_output("(a, b)") == "a b"
    assert normalise_output("Hello   World") == "hello world"


def test_letters() -> None:
    assert letters(3) == ["A", "B", "C"]


# -- the round

def _round() -> PredictRound:
    return PredictRound("What does this print?", ("[12, 8, 42]", "[8, 12, 42]", "error"))


def test_vote_discuss_vote_again_reveal_and_match() -> None:
    r = _round()
    assert r.phase == "vote1" and not r.revealed
    r.set_counts((10, 5, 1))
    assert r.vote1 == (10, 5, 1) and r.vote2 is None
    r.start_revote()
    assert r.phase == "vote2" and r.vote1 == (10, 5, 1)
    r.set_counts((14, 2, 0))
    assert r.vote2 == (14, 2, 0)
    r.reveal()
    assert r.revealed and r.phase == "revealed"
    assert r.shown_counts() == (14, 2, 0)  # the latest vote goes on the projector
    assert r.record_output("[12, 8, 42]\n") == 0
    assert r.matched == 0 and r.match_text() == "Output matches A"
    assert r.record_output("Segmentation fault") is None
    assert r.match_text() == "The output matches none of the options."


def test_show_of_hands_adds_to_phone_votes() -> None:
    r = _round()
    r.set_counts((3, 0, 0))
    r.set_hands((4, 7, 2))
    assert r.current_counts() == (7, 7, 2)
    assert r.total() == 16
    r.start_revote()
    assert r.vote1 == (7, 7, 2), "vote 1 keeps the hands counted before the discussion"
    assert r.current_counts() == (0, 0, 0), "a fresh count for vote 2"


def test_hands_must_fit_the_options() -> None:
    r = _round()
    with pytest.raises(ValueError):
        r.set_hands((1, 2))
    with pytest.raises(ValueError):
        r.set_hands((1, -2, 0))


def test_record_is_aggregate_only() -> None:
    r = _round()
    r.set_counts((10, 5, 1))
    r.start_revote()
    r.set_counts((14, 2, 0))
    r.reveal()
    r.record_output("[12, 8, 42]")
    rec = r.record("2026-12-17T14:00+02:00")
    assert rec == {
        "when": "2026-12-17T14:00+02:00", "kind": "pause_predict", "question": "What does this print?",
        "options": ["[12, 8, 42]", "[8, 12, 42]", "error"], "vote1": [10, 5, 1], "vote2": [14, 2, 0],
        "matched": "A",
    }


def test_a_round_needs_two_different_options() -> None:
    with pytest.raises(ValueError):
        PredictRound("Q?", ("only one",))
    with pytest.raises(ValueError):
        PredictRound("", ("a", "b"))


# -- questions: the AI Studio ConcepTest file format

def test_load_questions_from_conceptest_file(tmp_path: Path) -> None:
    p = tmp_path / "polls" / "conceptest_poll.json"
    p.parent.mkdir()
    p.write_text(json.dumps([
        {"id": "p1", "question": "After pass 1?", "kind": "predict", "options": ["A1", "B1"],
         "correct_option": "A1", "explanation": "The largest value bubbles to the end."},
        {"id": "bad", "question": "", "options": ["x", "y"]},
        {"id": "p2", "question": "Exit ticket", "kind": "exit_ticket", "options": []},
    ]), encoding="utf-8")
    qs = load_questions(p)
    assert [q.id for q in qs] == ["p1"], "multiple-choice predict questions only"
    assert qs[0].options == ("A1", "B1") and qs[0].explanation.startswith("The largest")
    assert load_questions(tmp_path / "missing.json") == ()
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    assert load_questions(tmp_path / "broken.json") == ()
