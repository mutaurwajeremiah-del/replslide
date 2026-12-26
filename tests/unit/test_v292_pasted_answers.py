"""v2.9.2 (was v2.9.1 6.5b): chatbot answers that were copied badly.

Rule: repair the format only, never guess content, and never build a lesson from nothing.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from application.ai_studio.outline import parse_outline
from application.ai_studio.reply_repair import describe_found, fix_request, read_pasted
from application.ai_studio.service import AIStudioService
from domain.ai_studio.models import StudioRequest, StudioSettings
from infrastructure.ai_studio.secrets_store import MemorySecretStore

GOOD = {
    "schema": 1,
    "objectives": ["Explain why the window halves at each step", "Trace one search by hand"],
    "misconceptions": [{"misconception": "Works on unsorted data", "probe_prompt": "Try [3,1,2]", "counterexample": "[3,1,2]", "repair_explanation": "Order is the rule"}],
    "polls": [{"question": "What happens after the middle is too small?", "options": ["Search left", "Search right", "Stop"], "correct_option": "Search right", "explanation": "x > mid"}],
    "sources": [],
}
TEXT = json.dumps(GOOD, indent=2)


def _objectives(text: str) -> list:
    payload, problem = read_pasted(text)
    assert problem == "", problem
    return payload["objectives"]


@pytest.mark.parametrize(
    "damage",
    [
        lambda t: t,
        lambda t: f"```json\n{t}\n```",
        lambda t: f"Here is your lesson:\n{t}\nHope it helps!",
        lambda t: f"{t}\nLet me know if you want {{more}} polls.",
        lambda t: f"I will use {{curly}} braces.\n{t}",
        lambda t: f"{t}\n{t}",
        lambda t: "\n".join("> " + line for line in t.splitlines()),
        lambda t: t.replace('"objectives"', "“objectives”").replace('"Trace one search by hand"', "“Trace one search by hand”"),
        lambda t: t.replace('"Trace one search by hand"\n  ]', '"Trace one search by hand",\n  ]'),
        lambda t: t[: t.rfind("}")],
        lambda t: t.replace("Trace one search by hand", "Trace one search\nby hand"),
        lambda t: t.replace("Trace one search by hand", "Trace one search\tby hand"),
        lambda t: t.replace('"schema": 1,', '"schema": 1, // the version'),
        lambda t: json.dumps({"lesson": GOOD}),
        lambda t: t.replace('"objectives"', '"Objectives"').replace('"polls"', '"Polls"'),
    ],
    ids=[
        "untouched", "fenced", "chat-around", "braces-after", "braces-before", "twice", "quoted", "curly-quotes",
        "trailing-comma", "missing-last-bracket", "line-break-in-text", "tab-in-text", "comment", "wrapper", "capitals",
    ],
)
def test_a_damaged_answer_is_repaired(damage):
    objectives = _objectives(damage(TEXT))
    assert objectives[0] == GOOD["objectives"][0]
    assert " ".join(objectives[1].split()) == "Trace one search by hand"


def test_text_that_is_already_valid_is_not_touched():
    odd = dict(GOOD, objectives=["Keep “curly” quotes, // slashes and a trailing comma, ] here"])
    payload, problem = read_pasted(json.dumps(odd))
    assert problem == "" and payload["objectives"] == odd["objectives"]


@pytest.mark.parametrize(
    "cut",
    [
        lambda t: t[: t.index("Trace one") + 5],                         # inside a string
        lambda t: t[: t.index('"misconceptions"')],                       # after a comma
        lambda t: t[: t.index('"explanation"')],                          # inside a poll
        lambda t: t[: t.index("[3,1,2]") - 40],                           # inside a list item
    ],
    ids=["mid-string", "after-comma", "mid-poll", "mid-item"],
)
def test_an_answer_cut_off_part_way_is_refused(cut):
    payload, problem = read_pasted(cut(TEXT))
    assert payload == {} and problem == "cut_off"


def test_no_json_at_all_is_named():
    assert read_pasted("Sorry, I cannot do that.") == ({}, "no_json")


@pytest.mark.parametrize("given", ["B", "b)", "B. Search right", "search RIGHT", "(B)"])
def test_a_poll_answer_given_as_a_letter_or_other_capitals_is_matched(given):
    poll = dict(GOOD["polls"][0], correct_option=given)
    draft, issues = parse_outline(dict(GOOD, polls=[poll]))
    assert [p.correct_option for p in draft.polls] == ["Search right"], issues


def test_an_answer_that_fits_more_than_one_option_drops_the_poll_with_a_note():
    poll = {"question": "Which?", "options": ["Yes", "yes"], "correct_option": "YES"}
    draft, issues = parse_outline(dict(GOOD, polls=[poll]))
    assert draft.polls == [] and any("correct_option" in i.message for i in issues)


def test_what_was_found_is_said_before_building():
    poll_bad = {"question": "Q", "options": ["a"], "correct_option": "a"}
    draft, issues = parse_outline(dict(GOOD, polls=[GOOD["polls"][0], poll_bad]))
    said = describe_found(draft, issues)
    assert "2 objectives" in said and "1 poll" in said and "1 skipped" in said
    assert "needs a question and 2-6 options" in said


def test_the_fix_request_names_the_problem_and_carries_no_files():
    said = fix_request("cut_off")
    assert "cut off" in said and "JSON" in said
    assert "untrusted_data" not in said


def _bridge_service(tmp_path: Path):
    svc = AIStudioService(secrets=MemorySecretStore({}))
    svc.bind_project(tmp_path)
    request = StudioRequest("Explain binary search", settings=StudioSettings(provider_id="local_offline"))
    svc.create_plan(request)
    return svc


@pytest.mark.parametrize("reply", ['{"name": "x", "age": 3}', '{"objectives": [], "polls": []}', '{"lesson": {"note": "hi"}}'])
def test_a_lesson_is_never_built_from_nothing(tmp_path, reply):
    svc = _bridge_service(tmp_path)
    with pytest.raises(ValueError, match="no objectives"):
        svc.build_artifacts(tmp_path, bridge_reply=reply)
    assert not (tmp_path / "presentation").exists() and not (tmp_path / "notes").exists()


def test_a_damaged_answer_builds_the_teachers_lesson(tmp_path):
    svc = _bridge_service(tmp_path)
    svc.build_artifacts(tmp_path, bridge_reply="Sure!\n" + TEXT[: TEXT.rfind("}")])
    assert [o.statement for o in svc.state.lesson_plan.objectives] == GOOD["objectives"]


def test_a_part_of_the_answer_is_never_taken_for_the_whole_of_it():
    broken = '{"objectives": ["a" "b"], "extra": {"sources": [{"title": "x"}]}}'  # a comma is missing
    assert read_pasted(broken) == ({}, "unreadable")
