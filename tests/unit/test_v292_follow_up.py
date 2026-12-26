"""v2.9.2: change a built lesson by asking, undo it, and never lose the teacher's own edits."""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from application.ai_studio.consent import ConsentToken
from application.ai_studio.service import AIStudioService
from contracts.errors import AppError, PermissionDeniedError
from domain.ai_studio.models import StudioRequest, StudioSettings
from infrastructure.ai_studio.secrets_store import MemorySecretStore
from test_v292_ai_slides import DRAFT
from test_v292_provider_reliability import _Wire, _http, _make

ASK = "Make the first slide about guessing games"


def _calls(*calls):
    made = [{"id": f"c{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(calls)]
    return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": made}, "finish_reason": "tool_calls"}]}


def _says(text):
    return {"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}]}


def _lesson(tmp_path: Path, draft=None, files=None) -> AIStudioService:
    svc = AIStudioService(secrets=MemorySecretStore({}))
    svc.bind_project(tmp_path)
    request = StudioRequest(
        "Make a 30 minute lecture on binary search with slides, code and a poll",
        settings=StudioSettings(provider_id="openai_compatible", allow_external_transmission=True),
        attached_files=files or [],
    )
    svc.create_plan(request)
    svc.build_artifacts(tmp_path, bridge_reply=json.dumps(draft or DRAFT))
    return svc


def _wire_up(svc: AIStudioService, *replies) -> _Wire:
    wire = _Wire(*replies)
    provider = _make("openai", wire)
    svc.get_provider = lambda _request: provider
    return wire


def _yes(svc: AIStudioService, instruction: str) -> ConsentToken:
    manifest = svc.change_manifest(instruction)
    return ConsentToken(manifest.digest, manifest.provider_id, True)


def _change(svc: AIStudioService, instruction: str = ASK, **kw):
    return svc.change_lesson(instruction, consent_token=_yes(svc, instruction), **kw)


def _deck(svc):
    return {s["slide_id"]: s for s in svc.state.deck_spec_dict["slides"]}


def _notes(svc) -> str:
    return Path(svc.state.built_files["lesson_notes"]).read_text(encoding="utf-8")


def test_a_change_touches_only_the_slide_asked_about(tmp_path):
    svc = _lesson(tmp_path)
    before = _deck(svc)
    pptx = Path(svc.state.built_files["pptx"]).read_bytes()
    _wire_up(svc, _calls(("update_slide", {"number": 3, "title": "A guessing game"})), _says("Retitled it."))
    lines = []
    result = _change(svc, on_step=lines.append)
    after = _deck(svc)
    assert after["s_ai_1"]["title"] == "A guessing game"
    assert {k: v for k, v in after.items() if k != "s_ai_1"} == {k: v for k, v in before.items() if k != "s_ai_1"}
    assert Path(svc.state.built_files["pptx"]).read_bytes() != pptx
    assert "A guessing game" in _notes(svc)
    assert result.answer == "Retitled it." and result.requests == 2 and lines == ["Changed slide 3 “A guessing game”"]
    assert any("A guessing game" in c for c in result.changes)


def test_a_slide_added_to_a_built_in_deck_leaves_the_others_as_they_were(tmp_path):
    slim = {k: v for k, v in DRAFT.items() if k not in ("slides", "code")}
    svc = _lesson(tmp_path, slim)
    before = _deck(svc)
    _wire_up(svc, _calls(("add_slide", {"title": "Exit ticket", "bullets": ["One thing you learned"]})), _says("Added."))
    _change(svc, "Add an exit ticket")
    after = _deck(svc)
    assert "Exit ticket" in [s["title"] for s in after.values()]
    for slide_id, slide in before.items():
        assert after[slide_id] == slide, slide_id
    assert list(after)[-1] == "s9_citations"


def test_nothing_is_sent_without_consent_and_the_manifest_says_what_could_be(tmp_path):
    note = tmp_path / "notes.md"
    note.write_text("# Binary search\n- halve the window\n", encoding="utf-8")
    svc = _lesson(tmp_path / "p", files=[str(note)])
    wire = _wire_up(svc, _says("x"))
    manifest = svc.change_manifest(ASK)
    said = " ".join(manifest.data_categories)
    assert ASK in manifest.preview and "attached files" in said and "tool" in said and manifest.file_names == ["notes.md"]
    with pytest.raises(PermissionDeniedError):
        svc.change_lesson(ASK)
    token = ConsentToken(manifest.digest, manifest.provider_id, True)
    note.write_text("# Binary search\n- something else entirely\n", encoding="utf-8")
    with pytest.raises(PermissionDeniedError):
        svc.change_lesson(ASK, consent_token=token)  # the file changed after they agreed
    assert wire.sent == []


def test_undo_puts_back_the_slides_notes_and_code_exactly(tmp_path):
    svc = _lesson(tmp_path)
    deck, notes, code = _deck(svc), _notes(svc), (tmp_path / "src" / "ai" / "bubble.py").read_bytes()
    _wire_up(
        svc,
        _calls(("remove_slide", {"number": 4}), ("write_code", {"language": "python", "filename": "bubble.py", "source": "print(1)"}),
               ("write_code", {"language": "python", "filename": "extra.py", "source": "print(2)"})),
        _says("Done."),
    )
    _change(svc, "cut slide 2 and change the code")
    assert "print(1)" in (tmp_path / "src" / "ai" / "bubble.py").read_text(encoding="utf-8")
    assert (tmp_path / "src" / "ai" / "extra.py").is_file() and len(_deck(svc)) == len(deck) - 1
    assert svc.undo_label() == "cut slide 2 and change the code"
    svc.undo_change()
    assert _deck(svc) == deck and _notes(svc) == notes
    assert (tmp_path / "src" / "ai" / "bubble.py").read_bytes() == code
    assert not (tmp_path / "src" / "ai" / "extra.py").exists()


def test_undo_still_works_after_the_app_is_restarted(tmp_path):
    svc = _lesson(tmp_path)
    deck = _deck(svc)
    _wire_up(svc, _calls(("remove_slide", {"number": 3})), _says("ok"))
    _change(svc)
    again = AIStudioService(secrets=MemorySecretStore({}))
    again.bind_project(tmp_path)
    again.undo_change()
    assert _deck(again) == deck


def test_edits_made_by_hand_are_kept_beside_the_new_version(tmp_path):
    svc = _lesson(tmp_path)
    notes = Path(svc.state.built_files["lesson_notes"])
    notes.write_text("my own words", encoding="utf-8")
    _wire_up(svc, _calls(("update_slide", {"number": 3, "title": "New"})), _says("ok"))
    result = _change(svc)
    kept = notes.with_name("ai_studio_lesson (your edits).md")
    assert kept.read_text(encoding="utf-8") == "my own words"
    assert any("your edits" in c for c in result.changes)


def test_a_code_file_the_teacher_edited_is_not_overwritten(tmp_path):
    svc = _lesson(tmp_path)
    mine = tmp_path / "src" / "ai" / "bubble.py"
    mine.write_text("# mine\n", encoding="utf-8")
    _wire_up(svc, _calls(("write_code", {"language": "python", "filename": "bubble.py", "source": "print(9)"})), _says("ok"))
    result = _change(svc)
    assert mine.read_text(encoding="utf-8") == "# mine\n"
    assert any("Kept your" in c for c in result.changes)


def test_a_question_is_answered_and_nothing_changes(tmp_path):
    svc = _lesson(tmp_path)
    deck = _deck(svc)
    _wire_up(svc, _says("Slide 2 is the one that explains it."))
    result = _change(svc, "which slide explains halving?")
    assert result.changes == [] and "Slide 2" in result.answer
    assert _deck(svc) == deck and svc.undo_label() == ""


def test_cancelling_changes_nothing(tmp_path):
    svc = _lesson(tmp_path)
    deck = _deck(svc)
    wire = _wire_up(svc, _calls(("remove_slide", {"number": 3})), _says("ok"))
    result = _change(svc, cancelled=lambda: len(wire.sent) >= 1)
    assert result.stopped == "cancelled" and result.changes == [] and _deck(svc) == deck


def test_a_model_that_cannot_use_tools_is_asked_for_the_whole_lesson_once(tmp_path):
    svc = _lesson(tmp_path)
    changed = svc.lesson_document()
    changed["slides"][0]["title"] = "Rewritten"
    wire = _wire_up(svc, _http(400, {"error": {"message": "this model does not support tools"}}), _says(json.dumps(changed)))
    result = _change(svc)
    assert _deck(svc)["s_ai_1"]["title"] == "Rewritten" and len(wire.sent) == 2
    assert b'"tools"' not in wire.sent[1][2] and any("Rewritten" in c for c in result.changes)


def test_offline_mode_says_it_needs_a_model(tmp_path):
    svc = _lesson(tmp_path)
    svc.state.request.settings.provider_id = "local_offline"
    with pytest.raises(AppError) as err:
        svc.change_lesson(ASK)
    assert err.value.info.code == "AI_NEEDS_A_MODEL"


def test_a_chatbot_can_make_the_change_by_copy_and_paste(tmp_path):
    svc = _lesson(tmp_path)
    prompt = svc.change_prompt("Drop the poll")
    assert "Drop the poll" in prompt and "Halve the window" in prompt and "JSON" in prompt
    reply = svc.lesson_document()
    reply["polls"] = []
    result = svc.apply_pasted_change("Sure!\n```json\n" + json.dumps(reply) + "\n```", "Drop the poll")
    assert not [s for s in _deck(svc).values() if s["layout"] == "poll"]
    assert svc.state.lesson_plan.polls == [] and any("poll" in c for c in result.changes)
    with pytest.raises(ValueError, match="nothing"):
        svc.apply_pasted_change('{"name": "x"}', "again")


def test_building_again_can_be_undone(tmp_path):
    svc = _lesson(tmp_path)
    deck = _deck(svc)
    other = dict(DRAFT, slides=[{"title": "Another take", "bullets": ["x"], "notes": "y"}])
    svc.build_artifacts(tmp_path, bridge_reply=json.dumps(other))
    svc.undo_change()
    assert _deck(svc) == deck


def test_a_retitled_slide_stays_the_same_slide_when_the_model_drops_the_ids(tmp_path):
    svc = _lesson(tmp_path)
    reply = svc.lesson_document()
    for slide in reply["slides"]:
        slide.pop("id")
    reply["slides"][1]["title"] = "Cut it in half"
    svc.apply_pasted_change(json.dumps(reply), "rename slide 2")
    deck = _deck(svc)
    assert deck["s_ai_2"]["title"] == "Cut it in half" and "s_new_1" not in deck


def test_a_change_is_recorded_with_its_size(tmp_path):
    svc = _lesson(tmp_path)
    reply = _says("Nothing to change.")
    reply["usage"] = {"prompt_tokens": 900, "completion_tokens": 12}
    _wire_up(svc, reply)
    _change(svc)
    entry = svc.call_log()[-1]
    assert entry["kind"] == "change" and entry["input_tokens"] == 900 and entry["output_tokens"] == 12


def test_a_change_uses_the_settings_and_files_chosen_now(tmp_path):
    svc = _lesson(tmp_path / "p")
    wire = _wire_up(svc, _says("Nothing to change."))
    extra = tmp_path / "week4.md"
    extra.write_text("# Recursion\n- a smaller window each call\n", encoding="utf-8")
    now = StudioSettings(provider_id="openai_compatible", allow_external_transmission=True, audience="Night class nurses")
    request = svc.change_request(now, [str(extra)])
    assert request.prompt == svc.state.request.prompt
    manifest = svc.change_manifest(ASK, request)
    assert manifest.file_names == ["week4.md"] and "Night class nurses" in manifest.preview
    token = ConsentToken(manifest.digest, manifest.provider_id, True)
    svc.change_lesson(ASK, consent_token=token, request=request)
    assert "Night class nurses" in json.dumps(wire.body(0))


def test_stopping_while_the_model_is_answering_is_a_stop_not_an_error(tmp_path):
    svc = _lesson(tmp_path)
    before = _deck(svc)
    stop = []

    def mid_request():
        stop.append(True)
        return _http(500)()

    _wire_up(svc, mid_request)
    result = _change(svc, cancelled=lambda: bool(stop))
    assert result.stopped == "cancelled" and result.changes == [] and _deck(svc) == before


def test_each_saved_version_has_its_own_mark(tmp_path):
    for svc in (_lesson(tmp_path), AIStudioService(secrets=MemorySecretStore({}))):
        if svc.state.lesson_plan is None:  # one with no project folder keeps its versions in memory
            assert svc.undo_mark() == ""
            continue
        first = svc.lesson_document()
        svc.apply_pasted_change(json.dumps(dict(first, takeaway="One")), "one")
        one = svc.undo_mark()
        svc.apply_pasted_change(json.dumps(dict(first, takeaway="Two")), "two")
        two = svc.undo_mark()
        assert one and two and one != two
        svc.undo_change()
        assert svc.undo_mark() == one
        svc.apply_pasted_change(json.dumps(dict(first, takeaway="Three")), "three")
        assert svc.undo_mark() not in (one, two)


def test_a_pasted_answer_is_checked_before_anything_is_built(tmp_path):
    svc = AIStudioService(secrets=MemorySecretStore({}))
    found, why, fix = svc.check_pasted(json.dumps(DRAFT))
    assert "3 slides" in found and why == "" and fix == ""
    found, why, fix = svc.check_pasted('{"name": "x"}')
    assert found == "" and "nothing was built" in why and "send the same answer again" in fix
    found, why, fix = svc.check_pasted("Sure! Here is your lesson.")
    assert found == "" and "no JSON" in why and "there was no JSON object" in fix


def test_undoing_a_rebuild_brings_back_the_request_it_was_built_from(tmp_path):
    svc = _lesson(tmp_path)
    asked, planned, sources = svc.state.request.prompt, svc.state.plan.title, len(svc.state.sources)
    again = StudioRequest("A 20 minute lecture on stacks with slides", settings=svc.state.request.settings)
    svc.create_plan(again)
    svc.create_plan(again)  # planning twice before building must not lose the built version
    svc.gather_research(again)
    svc.build_artifacts(tmp_path, bridge_reply=json.dumps(DRAFT))
    svc.undo_change()
    assert (svc.state.request.prompt, svc.state.plan.title, len(svc.state.sources)) == (asked, planned, sources)


# -- the teacher's own words (v2.9.1's "Custom" choices) --------------------------


def test_a_change_request_carries_the_teachers_own_words(tmp_path):
    svc = _lesson(tmp_path)
    settings = dataclasses.replace(
        svc.state.request.settings, level_note="Knows loops, new to arrays", approach_note="Start from a card trick"
    )
    sent = svc.change_manifest("Make it shorter", svc.change_request(settings, [])).preview
    assert "Knows loops, new to arrays" in sent
    assert "Teaching approach: Start from a card trick" in sent
