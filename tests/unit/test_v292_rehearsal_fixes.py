"""v2.9.2: what the stand-in model found when it played the API (rehearsal, stage 10)."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from application.ai_studio.outline import OUTLINE_SYSTEM_PROMPT, build_outline_user_prompt
from application.ai_studio.skill_orchestrator import provider_brief, selection_for
from application.ai_studio.tools import LessonWorkspace
from domain.ai_studio.models import StudioRequest, StudioSettings
from test_v292_ai_slides import DRAFT
from test_v292_follow_up import _calls, _change, _deck, _lesson, _says, _wire_up, _yes


def _order(svc):
    return [s["slide_id"] for s in svc.state.deck_spec_dict["slides"]]


def _space(svc) -> LessonWorkspace:
    return LessonWorkspace(svc.lesson_document(), order=svc.deck_order())


def _issues(svc, code: str):
    return [i for i in svc.validate_all().issues if i.code == code]


# -- one numbering: the deck's own, which is how a teacher counts --------------


def _first(svc) -> int:
    """The deck number of the model's first slide (after the title and the opening question)."""
    return _order(svc).index("s_ai_1") + 1


def test_slide_numbers_are_the_decks_own(tmp_path):
    svc = _lesson(tmp_path)
    number = _first(svc)
    assert number == 3
    _wire_up(svc, _calls(("update_slide", {"number": number, "title": "A guessing game"})), _says("Retitled it."))
    lines = []
    _change(svc, "Retitle slide 3", on_step=lines.append)
    assert _deck(svc)["s_ai_1"]["title"] == "A guessing game"
    assert lines == ["Changed slide 3 “A guessing game”"]


def test_the_model_is_shown_each_slides_deck_number_and_what_the_others_are(tmp_path):
    svc = _lesson(tmp_path)
    view = json.loads(_space(svc).run("read_lesson", {})[0])
    assert [s["number"] for s in view["slides"]] == [_order(svc).index(f"s_ai_{i}") + 1 for i in (1, 2, 3)]
    assert view["other_slides"][:2] == [{"number": 1, "what": "title slide"},
                                        {"number": 2, "what": "opening question slide (it follows the first poll)"}]
    assert len(view["slides"]) + len(view["other_slides"]) == len(_order(svc))
    assert '"number": 3' in svc.change_manifest("Retitle slide 3").preview


def test_a_slide_a_tool_cannot_edit_says_what_it_is(tmp_path):
    svc = _lesson(tmp_path)
    with pytest.raises(ValueError, match="title slide"):
        _space(svc).run("update_slide", {"number": 1, "title": "x"})


def test_a_slide_can_be_added_at_and_moved_to_a_deck_number(tmp_path):
    svc = _lesson(tmp_path)
    space = _space(svc)
    told, _ = space.run("add_slide", {"title": "Warm up", "bullets": ["Hands up"], "position": 3})
    assert told == "Added as slide 3." and space.doc["slides"][0]["title"] == "Warm up"
    told, _ = space.run("move_slide", {"number": 3, "to": 5})
    assert told == "Now slide 5." and space.doc["slides"][2]["title"] == "Warm up"


# -- what a change says it did ---------------------------------------------------


def test_a_retitled_slide_is_reported_as_changed_not_as_a_new_one(tmp_path):
    svc = _lesson(tmp_path)
    _wire_up(svc, _calls(("update_slide", {"number": 3, "title": "A guessing game"})), _says("Done."))
    result = _change(svc)
    assert "Changed slide “Guess my number”, now “A guessing game”" in result.changes
    assert not any(c.startswith(("Added slide", "Removed slide")) for c in result.changes)


def test_an_added_question_gets_its_own_slide_before_the_ending(tmp_path):
    svc = _lesson(tmp_path)
    where = _order(svc).index("s6_poll")
    more = [("set_poll", {"question": f"Exit question {n}?", "options": ["Yes", "No", "Maybe"], "correct_option": "Yes"}) for n in (1, 2)]
    _wire_up(svc, _calls(*more), _says("Added."))
    _change(svc, "Add two exit questions")
    order = _order(svc)
    assert order.index("s6_poll") == where
    end = order.index("s7_hidden_backup")  # where the slides for the end of the lesson begin
    assert order[end - 2 : end] == ["s6_poll_2", "s6_poll_3"]
    assert _deck(svc)["s6_poll_3"]["subtitle"] == "Exit question 2?"


def test_changing_one_question_keeps_what_the_wrong_answers_reveal(tmp_path):
    draft = copy.deepcopy(DRAFT)
    draft["polls"][0]["distractor_tags"] = {"Go left": "Thinks bigger values sit on the left"}
    svc = _lesson(tmp_path, draft)
    second = {"question": "Why sorted?", "options": ["To halve safely", "For speed"], "correct_option": "To halve safely"}
    _wire_up(svc, _calls(("set_poll", second)), _says("Added."))
    _change(svc, "Add a question")
    assert svc.state.lesson_plan.polls[0].distractor_tags["Go left"] == "Thinks bigger values sit on the left"
    reworded = dict(svc.lesson_document()["polls"][0], question="After a value that is too small?")
    reworded.pop("distractor_tags")
    space = _space(svc)
    space.run("set_poll", dict(reworded, number=1))
    assert space.doc["polls"][0]["distractor_tags"]["Go left"] == "Thinks bigger values sit on the left"


def test_the_opening_question_follows_the_first_poll(tmp_path):
    svc = _lesson(tmp_path)
    asked = {"question": "Why must the list be sorted?", "options": ["To halve safely", "For speed"], "correct_option": "To halve safely"}
    _wire_up(svc, _calls(("set_poll", dict(asked, number=1))), _says("Changed."))
    _change(svc, "Ask about sorting instead")
    assert _deck(svc)["s_question"]["title"] == "Why must the list be sorted?"


# -- warnings that were not true -------------------------------------------------


def test_a_citation_of_an_attached_file_is_not_called_unknown(tmp_path):
    note = tmp_path / "notes.md"
    note.write_text("# Binary search\n- halve the window\n", encoding="utf-8")
    draft = dict(DRAFT, sources=[{"title": "CLRS", "author_or_institution": "Cormen", "year": "2009", "url": ""}])
    svc = _lesson(tmp_path / "p", draft, [str(note)])
    assert any("notes.md" in s["citations"] for s in svc.state.deck_spec_dict["slides"])
    assert not [i for i in _issues(svc, "SKILL_QA_BROKEN_CITATION") if "notes.md" in i.message]


def test_the_code_slide_shows_the_code_without_replslides_header_line(tmp_path):
    svc = _lesson(tmp_path)
    [block] = _deck(svc)["s4_code_compare"]["code_blocks"]
    assert "Written by AI" not in block["code"]
    assert block["code"].splitlines() == DRAFT["code"][0]["source"].rstrip().splitlines()[:14]
    assert "Written by AI" in svc.state.code_artifacts[0].source_code  # the file keeps it


def test_every_objective_the_model_wrote_is_part_of_the_lesson(tmp_path):
    draft = dict(DRAFT, objectives=["Trace a search by hand", "Explain why order matters", "Predict the number of looks", "Implement it in Python"])
    svc = _lesson(tmp_path, draft)
    assert not [i for i in _issues(svc, "SKILL_TEACH_EXPOSURE_ONLY") if "not taught" in i.message]


def test_a_run_of_bullet_slides_is_mentioned_once(tmp_path):
    slides = [{"title": f"Idea {n}", "bullets": ["One point"], "notes": "Say it."} for n in range(1, 9)]
    svc = _lesson(tmp_path, dict(DRAFT, slides=slides))
    assert len(_issues(svc, "SLIDE_LAYOUT_MONOTONY")) == 1


# -- what the model is asked -----------------------------------------------------


def test_a_change_request_includes_what_the_teacher_said_about_the_class(tmp_path):
    svc = _lesson(tmp_path)
    svc.state.request.settings.class_notes = "They have never met recursion."
    assert "They have never met recursion." in svc.change_manifest("Make it easier").preview


def test_the_duration_the_teacher_typed_is_the_one_sent():
    request = StudioRequest("Make a 30 minute lecture on binary search", settings=StudioSettings(duration_min=50))
    assert "Duration: 30 minutes" in build_outline_user_prompt(request, "Binary search", "complete_teaching_bundle")


def test_the_request_does_not_contradict_itself(tmp_path):
    assert "at most 12 words" in OUTLINE_SYSTEM_PROMPT and "3-4 options" in OUTLINE_SYSTEM_PROMPT
    request = StudioRequest("A lecture on stacks with slides", settings=StudioSettings())
    sent = build_outline_user_prompt(request, "Stacks", "complete_teaching_bundle")
    assert "complete_teaching_bundle" not in sent
    svc = _lesson(tmp_path)
    brief = provider_brief(svc.skills, selection_for(svc.skills, "complete_teaching_bundle", ("deck", "poll"), request.prompt))
    assert "no field for" in brief
