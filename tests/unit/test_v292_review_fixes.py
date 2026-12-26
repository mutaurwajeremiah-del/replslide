"""v2.9.2: what a review of the change-by-asking work found, each shown failing first."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from application.ai_studio import follow_up
from application.ai_studio.consent import ConsentToken
from application.ai_studio.service import AIStudioService
from contracts.errors import AppError, PersistenceError
from domain.ai_studio.models import StudioRequest, StudioSettings
from infrastructure.ai_studio.secrets_store import MemorySecretStore
from test_v292_follow_up import ASK, _calls, _change, _deck, _lesson, _notes, _says, _wire_up, _yes


def _retitle(title: str, number: int = 3):
    return _calls(("update_slide", {"number": number, "title": title})), _says("Done.")


def _built(svc) -> dict:
    return {name: Path(p).read_bytes() for name, p in svc.state.built_files.items() if Path(p).is_file()}


#: what a deck held open looks like: the app's own error, or Windows' from a plain delete
HELD_OPEN = [
    PersistenceError("ATOMIC_REPLACE_FAILED", "Couldn't save ai_studio_deck.pptx: another program has it open."),
    PermissionError(13, "The process cannot access the file"),
]


def _locked(monkeypatch, error):
    """The deck is open in another program: Windows refuses to write it."""
    def refuse(*_a, **_k):
        raise error

    monkeypatch.setattr(follow_up, "build_pptx_from_deck_spec", refuse)


def _cut_off(text=""):
    return {"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "length"}]}


# -- a change is all or nothing -------------------------------------------------------


@pytest.mark.parametrize("error", HELD_OPEN, ids=["app", "windows"])
def test_a_locked_deck_leaves_the_whole_lesson_as_it_was(tmp_path, monkeypatch, error):
    svc = _lesson(tmp_path)
    doc, deck, files = svc.lesson_document(), _deck(svc), _built(svc)
    _wire_up(svc, _calls(("add_slide", {"title": "Exit ticket", "bullets": ["One thing"]})), _says("Added."))
    _locked(monkeypatch, error)
    with pytest.raises(AppError) as failed:
        _change(svc, "Add an exit ticket")
    assert failed.value.info.code == "AI_FILE_LOCKED" and "PowerPoint" in str(failed.value)
    assert svc.lesson_document() == doc and _deck(svc) == deck and _built(svc) == files
    assert svc.undo_label() == ""

    monkeypatch.undo()
    _wire_up(svc, _calls(("add_slide", {"title": "Exit ticket", "bullets": ["One thing"]})), _says("Added."))
    _change(svc, "Add an exit ticket")
    assert [s["title"] for s in _deck(svc).values()].count("Exit ticket") == 1


def test_an_undo_that_cannot_write_keeps_the_version_to_try_again(tmp_path, monkeypatch):
    svc = _lesson(tmp_path)
    first = _built(svc)
    _wire_up(svc, *_retitle("A guessing game"))
    _change(svc)
    changed, mark = _built(svc), svc.undo_mark()
    real = follow_up.atomic_write_bytes

    def refuse_the_deck(path, data):
        if str(path).endswith(".pptx"):
            raise PermissionError(13, "The process cannot access the file")
        real(path, data)

    monkeypatch.setattr(follow_up, "atomic_write_bytes", refuse_the_deck)
    with pytest.raises(AppError) as failed:
        svc.undo_change()
    assert failed.value.info.code == "AI_FILE_LOCKED"
    assert svc.undo_mark() == mark and _built(svc) == changed
    assert _deck(svc)["s_ai_1"]["title"] == "A guessing game"

    monkeypatch.undo()
    svc.undo_change()
    assert _built(svc) == first


def test_a_reply_that_arrives_after_another_project_was_opened_is_dropped(tmp_path):
    svc, other = _lesson(tmp_path / "a"), _lesson(tmp_path / "b")
    theirs, their_files = other.lesson_document(), _built(other)
    _wire_up(svc, *_retitle("A guessing game"))
    provider = svc.get_provider(None)
    token, real = _yes(svc, ASK), provider.chat

    def switch_then_answer(**kw):
        svc.bind_project(tmp_path / "b")
        return real(**kw)

    provider.chat = switch_then_answer
    with pytest.raises(AppError) as failed:
        svc.change_lesson(ASK, consent_token=token)
    assert failed.value.info.code == "AI_LESSON_MOVED"
    assert svc.lesson_document() == theirs and _built(other) == their_files


# -- the teacher's own work ------------------------------------------------------------


def test_undo_leaves_a_code_file_the_teacher_edited_between_two_changes(tmp_path):
    svc = _lesson(tmp_path)
    code = next(Path(p) for name, p in svc.state.built_files.items() if name.startswith("code_"))
    _wire_up(svc, *_retitle("First change"))
    _change(svc)
    code.write_text("print('mine')\n", encoding="utf-8")
    _wire_up(svc, *_retitle("Second change"))
    _change(svc, "Retitle it again")
    svc.undo_change()
    svc.undo_change()
    assert code.read_text(encoding="utf-8") == "print('mine')\n"


def test_retitling_a_slide_keeps_every_line_and_its_two_columns(tmp_path):
    svc = _lesson(tmp_path)
    slide = next(s for s in svc.state.deck_spec_dict["slides"] if s["slide_id"] == "s_ai_1")
    slide.update(layout="two_column", bullets=[f"Left {i}" for i in range(4)], right_bullets=[f"Right {i} " + "x" * 200 for i in range(4)])
    svc.save()
    _wire_up(svc, *_retitle("Side by side"))
    _change(svc)
    after = _deck(svc)["s_ai_1"]
    assert after["title"] == "Side by side" and after["layout"] == "two_column"
    assert len(after["bullets"]) == 4 and len(after["right_bullets"]) == 4 and after["right_bullets"][0].endswith("x" * 200)


def test_a_whole_lesson_answer_keeps_the_slides_it_did_not_change(tmp_path):
    svc = _lesson(tmp_path)
    slides = svc.state.deck_spec_dict["slides"]
    at = next(i for i, s in enumerate(slides) if s["slide_id"] == "s_ai_1")
    extra = [dict(slides[at], slide_id=f"s_more_{i}", title=f"More {i}", bullets=[f"Line {n}" for n in range(8)]) for i in range(12)]
    extra.append(dict(slides[at], slide_id="s_bare", title="Questions?", bullets=[], speaker_notes="", citations=[]))
    slides[at + 1:at + 1] = extra
    svc.save()
    doc = svc.lesson_document()
    before = _deck(svc)
    answer = json.loads(json.dumps(doc))
    answer["slides"][0]["title"] = "A guessing game"
    result = svc.apply_pasted_change(json.dumps(answer), "Retitle the first slide")
    after = _deck(svc)
    assert after["s_ai_1"]["title"] == "A guessing game"
    assert {k: v for k, v in after.items() if k != "s_ai_1"} == {k: v for k, v in before.items() if k != "s_ai_1"}
    assert not any("ignored" in c for c in result.changes)


# -- stopping and half answers ---------------------------------------------------------


def test_stop_during_the_last_answer_changes_nothing(tmp_path):
    svc = _lesson(tmp_path)
    deck, stop = _deck(svc), []
    edit, done = _retitle("A guessing game")

    def closing():
        stop.append(True)
        return done

    _wire_up(svc, edit, closing)
    result = _change(svc, cancelled=lambda: bool(stop))
    assert result.stopped == "cancelled" and result.changes == [] and _deck(svc) == deck


@pytest.mark.parametrize("ending, stopped", [(_says(""), ""), (_cut_off("Half a sen"), "cut_off")])
def test_edits_survive_an_empty_or_cut_off_closing_answer(tmp_path, ending, stopped):
    svc = _lesson(tmp_path)
    _wire_up(svc, _retitle("A guessing game")[0], ending)
    result = _change(svc)
    assert _deck(svc)["s_ai_1"]["title"] == "A guessing game"
    assert result.stopped == stopped and result.changes


def test_an_empty_answer_with_nothing_done_is_still_an_error(tmp_path):
    svc = _lesson(tmp_path)
    _wire_up(svc, _calls(("read_lesson", {})), _says(""))
    with pytest.raises(AppError) as failed:
        _change(svc)
    assert failed.value.info.code == "PROVIDER_EMPTY_REPLY"


# -- an assistant and the app on the same lesson ----------------------------------------


def _assistant_adds_a_slide(tmp_path: Path) -> None:
    assistant = AIStudioService(secrets=MemorySecretStore({}))
    assistant.bind_project(tmp_path)
    doc = assistant.lesson_document()
    doc["slides"].append({"title": "From the assistant", "bullets": ["Added outside the app"], "notes": "", "cite": ""})
    assistant.apply_pasted_change(json.dumps(doc), "Add a slide")


def _titles(tmp_path: Path) -> list:
    fresh = AIStudioService(secrets=MemorySecretStore({}))
    fresh.bind_project(tmp_path)
    return [s["title"] for s in fresh.state.deck_spec_dict["slides"]]


@pytest.mark.parametrize("act", [
    lambda svc: svc.approve_content(),
    lambda svc: svc.revise_deck_slide_title("s_ai_1", "Renamed in the app"),
    lambda svc: svc.clear_images(),
    lambda svc: svc.verify_source("none"),
    lambda svc: svc.apply_pasted_change(  # a reply that leaves the slides out keeps the ones there now
        json.dumps({"objectives": ["Trace a binary search by hand"], "takeaway": "Halve, then look."}), "New takeaway"),
], ids=["approve", "retitle", "pictures", "source", "paste"])
def test_an_app_action_keeps_what_an_assistant_changed(tmp_path, act):
    svc = _lesson(tmp_path)
    _assistant_adds_a_slide(tmp_path)
    act(svc)
    assert "From the assistant" in _titles(tmp_path)


def test_what_the_teacher_agrees_to_send_includes_the_assistants_change(tmp_path):
    svc = _lesson(tmp_path)
    _assistant_adds_a_slide(tmp_path)
    _wire_up(svc, *_retitle("A guessing game"))
    _change(svc)
    assert "A guessing game" in _titles(tmp_path) and "From the assistant" in _titles(tmp_path)


# -- small ones -------------------------------------------------------------------------


def test_planning_without_an_open_project_does_not_trip_over_missing_history():
    svc = AIStudioService(secrets=MemorySecretStore({}))
    svc.state.built_files = {"lesson_notes": "nowhere.md"}
    svc.create_plan(StudioRequest("Teach stacks and queues for 20 minutes", settings=StudioSettings()))
    assert svc.state.plan is not None


def test_a_file_the_teacher_took_away_is_not_offered_again(tmp_path):
    marks = tmp_path / "marks.txt"
    marks.write_text("Binary search halves a sorted list.", encoding="utf-8")
    svc = _lesson(tmp_path, files=[str(marks)])
    settings = svc.state.request.settings
    assert svc.change_request(settings).attached_files == [str(marks)]
    assert svc.change_request(settings, removed=[str(marks)]).attached_files == []


# -- found by a model playing the API ----------------------------------------------------


def test_a_question_set_with_tools_keeps_what_each_wrong_answer_reveals(tmp_path):
    svc = _lesson(tmp_path)
    tags = [{"option": "Skip the middle", "reveals": "thinks order does not matter"}]
    _wire_up(svc, _calls(("set_poll", {
        "question": "What do you check first?", "options": ["The middle", "Skip the middle"],
        "correct_option": "The middle", "distractor_tags": tags,
    })), _says("Added."))
    _change(svc, "Add a question")
    assert svc.state.lesson_plan.polls[-1].distractor_tags["Skip the middle"] == "thinks order does not matter"


def test_a_change_says_what_the_lesson_was_first_asked_for(tmp_path):
    svc = _lesson(tmp_path)
    shown = svc.change_manifest("Make it shorter").preview
    assert "Make a 30 minute lecture on binary search" in shown  # so the length is known


def test_a_slide_that_cannot_go_where_asked_says_where_it_went(tmp_path):
    svc = _lesson(tmp_path)
    wire = _wire_up(svc, _calls(("add_slide", {"title": "Exit ticket", "bullets": ["One thing"], "position": 99})), _says("Added."))
    _change(svc, "Add an exit ticket at the very end")
    [told] = [m["content"] for m in wire.body(1)["messages"] if m["role"] == "tool"]
    assert "not slide 99" in told
