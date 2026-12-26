"""v2.9.2: the tools a model is given, and the loop that runs them."""
from __future__ import annotations

import json

import pytest

from application.ai_studio.agent import ChatReply, ToolCall, run_agent
from application.ai_studio.attachments import AttachmentText
from application.ai_studio.file_search import passages
from application.ai_studio.tools import FILE_CHAR_CAP, TOOL_SPECS, LessonWorkspace, describe_changes


def _doc() -> dict:
    return {
        "objectives": ["Trace a binary search by hand"],
        "slides": [
            {"title": "Guess my number", "bullets": ["Pick 1 to 100"], "notes": "Play.", "cite": ""},
            {"title": "Halve the window", "bullets": ["Drop half"], "notes": "Draw.", "cite": ""},
        ],
        "polls": [{"question": "Next?", "options": ["Left", "Right"], "correct_option": "Right", "explanation": "x > mid"}],
        "misconceptions": [],
        "code": [],
        "takeaway": "Halve it.",
        "transfer_question": "Where else?",
    }


def _space(files=()) -> LessonWorkspace:
    return LessonWorkspace(_doc(), passages(files))


def test_every_tool_is_declared_with_a_schema_a_provider_accepts():
    names = [t["name"] for t in TOOL_SPECS]
    assert len(names) == len(set(names)) and {"search_files", "read_lesson", "update_slide", "suggest_feature"} <= set(names)
    for tool in TOOL_SPECS:
        assert tool["description"] and tool["parameters"]["type"] == "object"
        assert tool["parameters"]["additionalProperties"] is False
        ws = _space()
        with_nothing = None
        try:
            with_nothing = ws.run(tool["name"], {})
        except ValueError as exc:
            assert str(exc)  # a plain reason the model can act on
        else:
            assert with_nothing[0]


def test_only_the_named_slide_changes():
    ws = _space()
    told, step = ws.run("update_slide", {"number": "2", "bullets": ["Look in the middle", "Drop half"]})
    assert ws.doc["slides"][1]["bullets"] == ["Look in the middle", "Drop half"]
    assert ws.doc["slides"][1]["title"] == "Halve the window" and ws.doc["slides"][0] == _doc()["slides"][0]
    assert "slide 2" in step.lower() and told


def test_slides_are_added_moved_and_removed():
    ws = _space()
    ws.run("add_slide", {"title": "Why sorted?", "bullets": ["Order is the rule"], "position": 2})
    assert [s["title"] for s in ws.doc["slides"]] == ["Guess my number", "Why sorted?", "Halve the window"]
    ws.run("move_slide", {"number": 3, "to": 1})
    ws.run("remove_slide", {"number": 2})
    assert [s["title"] for s in ws.doc["slides"]] == ["Halve the window", "Why sorted?"]


@pytest.mark.parametrize(
    "name,args,why",
    [
        ("update_slide", {"number": 9, "title": "x"}, "there are 2"),
        ("add_slide", {"title": ""}, "title"),
        ("set_poll", {"question": "q", "options": ["only"], "correct_option": "only"}, "2-6 options"),
        ("write_code", {"language": "python", "filename": "a.py", "source": "def (:"}, "syntax"),
        ("suggest_feature", {"id": "delete_everything", "why": "x"}, "list_app_features"),
        ("format_disk", {}, "no tool"),
    ],
)
def test_a_tool_used_wrongly_says_why_and_changes_nothing(name, args, why):
    ws = _space()
    with pytest.raises(ValueError, match=why):
        ws.run(name, args)
    assert ws.doc == _doc() and ws.suggestions == []


def test_a_feature_is_suggested_never_opened():
    ws = _space()
    told, step = ws.run("suggest_feature", {"id": "poll", "why": "Surface the misconception"})
    assert ws.suggestions == [("poll", "Surface the misconception")] and "teacher" in told


def test_file_passages_are_labelled_and_capped():
    big = AttachmentText(path="n.txt", name="n.txt", kind="text", text="binary search halves the window\n" * 2000)
    ws = _space([big])
    seen = 0
    for _ in range(12):
        try:
            told, _step = ws.run("search_files", {"query": "binary search"})
        except ValueError as exc:
            assert "limit" in str(exc)
            break
        assert "[n.txt, lines " in told
        seen += len(told)
    else:
        pytest.fail("the file limit was never reached")
    assert seen <= FILE_CHAR_CAP * 1.2


def test_a_citation_must_be_something_the_model_was_shown():
    note = AttachmentText(path="n.md", name="n.md", kind="text", text="# Search\nbinary search halves the window")
    ws = _space([note])
    with pytest.raises(ValueError, match="cite"):
        ws.run("update_slide", {"number": 1, "cite": "n.md"})  # not searched yet
    ws.run("search_files", {"query": "binary search"})
    ws.run("update_slide", {"number": 1, "cite": "n.md"})
    assert ws.doc["slides"][0]["cite"] == "n.md"


def test_what_changed_is_put_in_words():
    ws = _space()
    ws.run("update_slide", {"number": 2, "notes": "Draw it twice."})
    ws.run("add_slide", {"title": "Exit ticket", "bullets": ["One line"]})
    said = describe_changes(_doc(), ws.doc)
    assert any("Halve the window" in line for line in said) and any("Exit ticket" in line for line in said)
    assert not any("Guess my number" in line for line in said)
    assert describe_changes(_doc(), _doc()) == []


def _scripted(*replies):
    queue, seen = list(replies), []

    def ask(turns):
        seen.append(json.loads(json.dumps(turns, default=lambda o: o.__dict__)))
        return queue.pop(0) if len(queue) > 1 else queue[0]

    return ask, seen


def test_the_loop_runs_tools_until_the_model_is_done():
    ws = _space()
    ask, seen = _scripted(
        ChatReply("", [ToolCall("1", "update_slide", {"number": 1, "title": "Play first"}), ToolCall("2", "nope", {})], raw={}, input_tokens=5, output_tokens=2),
        ChatReply("Retitled the first slide.", raw={}, input_tokens=9, output_tokens=3),
    )
    lines = []
    result = run_agent(ask, "retitle slide 1", ws.run, on_step=lines.append)
    assert ws.doc["slides"][0]["title"] == "Play first"
    assert (result.text, result.requests, result.input_tokens, result.stopped) == ("Retitled the first slide.", 2, 14, "")
    assert lines == result.steps and len(lines) == 1
    outcomes = seen[1][-1]["results"]
    assert [o["error"] for o in outcomes] == [False, True] and "no tool" in outcomes[1]["content"]


def test_a_model_that_never_finishes_is_stopped():
    ws = _space()
    ask, _seen = _scripted(ChatReply("", [ToolCall("1", "read_lesson", {})], raw={}))
    assert run_agent(ask, "x", ws.run, max_steps=3).stopped == "step_limit"


def test_cancel_stops_before_the_next_request():
    ws = _space()
    ask, seen = _scripted(ChatReply("", [ToolCall("1", "read_lesson", {})], raw={}))
    result = run_agent(ask, "x", ws.run, cancelled=lambda: len(seen) >= 1)
    assert result.stopped == "cancelled" and len(seen) == 1


def test_an_edited_slide_is_still_the_same_slide():
    doc = _doc()
    doc["slides"][0]["id"] = "s_ai_1"
    ws = LessonWorkspace(doc)
    ws.run("update_slide", {"number": 1, "title": "New title"})
    ws.run("move_slide", {"number": 1, "to": 2})
    assert ws.doc["slides"][1]["id"] == "s_ai_1"
