"""v2.9.2: the model writes the real slides and code; templates are only the fallback."""
from __future__ import annotations

import json
from pathlib import Path

from application.ai_studio.builders import build_complexity_study_spec
from application.ai_studio.outline import OUTLINE_SYSTEM_PROMPT, parse_outline
from application.ai_studio.service import AIStudioService
from domain.ai_studio.models import StudioRequest, StudioSettings
from infrastructure.ai_studio.secrets_store import MemorySecretStore

SORT = "def bubble(xs):\n    for i in range(len(xs)):\n        for j in range(len(xs) - 1 - i):\n            if xs[j] > xs[j + 1]:\n                xs[j], xs[j + 1] = xs[j + 1], xs[j]\n    return xs\n\nprint(bubble([3, 1, 2]))\n"

DRAFT = {
    "schema": 1,
    "objectives": ["Trace a binary search by hand", "Say why the list must be sorted"],
    "slides": [
        {"title": "Guess my number", "bullets": ["Pick 1 to 100", "Higher or lower"], "notes": "Play two rounds with the class.", "cite": ""},
        {"title": "Halve the window", "bullets": ["Look in the middle", "Drop half"], "notes": "Draw lo and hi on the board.", "cite": "notes.md"},
        {"title": "When it breaks", "bullets": ["Unsorted lists mislead it"], "notes": "Ask what goes wrong on [3, 1, 2].", "cite": "other.pdf, page 99"},
    ],
    "code": [{"language": "python", "filename": "bubble.py", "source": SORT, "explains": "Sorting first"}],
    "polls": [{"question": "After too small?", "options": ["Go left", "Go right"], "correct_option": "Go right", "explanation": "x > mid"}],
    "misconceptions": [{"misconception": "Works on any list", "counterexample": "[3,1,2]", "probe_prompt": "p", "repair_explanation": "r"}],
    "takeaway": "Each look throws away half of what is left.",
    "transfer_question": "Where else could you halve the search?",
}


def _build(tmp_path: Path, draft: dict, files: list | None = None) -> AIStudioService:
    svc = AIStudioService(secrets=MemorySecretStore({}))
    svc.bind_project(tmp_path)
    request = StudioRequest(
        "Make a 30 minute lecture on binary search with slides, code and a poll",
        settings=StudioSettings(provider_id="local_offline"),
        attached_files=files or [],
    )
    svc.create_plan(request)
    svc.build_artifacts(tmp_path, bridge_reply=json.dumps(draft))
    return svc


def _slides(svc: AIStudioService) -> list:
    return svc.state.deck_spec_dict["slides"]


def test_the_request_asks_for_slides_and_code():
    assert '"slides"' in OUTLINE_SYSTEM_PROMPT and '"code"' in OUTLINE_SYSTEM_PROMPT
    assert "<untrusted_data" in OUTLINE_SYSTEM_PROMPT


def test_the_models_slides_become_the_deck(tmp_path):
    slides = _slides(_build(tmp_path, DRAFT))
    titles = [s["title"] for s in slides]
    mine = [s["title"] for s in slides if s["slide_id"].startswith("s_ai_")]
    assert mine == ["Guess my number", "Halve the window", "When it breaks"]
    assert slides[0]["layout"] == "title" and slides[-1]["layout"] == "citations"
    assert not any(t.startswith(("Impasse", "Scaling Intuition")) for t in titles)
    assert "Play two rounds" in next(s for s in slides if s["title"] == "Guess my number")["speaker_notes"]
    assert any(s["layout"] == "poll" for s in slides)


def test_the_presenter_notes_follow_the_slides(tmp_path):
    svc = _build(tmp_path, DRAFT)
    notes = Path(svc.state.built_files["lesson_notes"]).read_text(encoding="utf-8")
    assert "Play two rounds with the class." in notes
    for number, slide in enumerate(_slides(svc), start=1):  # notes sit under the slide they belong to
        assert f"## Slide {number} — {slide['title']}" in notes


def test_the_takeaway_and_transfer_question_are_the_models(tmp_path):
    lesson = _build(tmp_path, DRAFT).state.lesson_plan
    assert lesson.structural_compression == DRAFT["takeaway"]
    assert lesson.far_transfer_prompt == DRAFT["transfer_question"]


def test_ai_code_is_written_marked_and_credited(tmp_path):
    svc = _build(tmp_path, DRAFT)
    written = tmp_path / "src" / "ai" / "bubble.py"
    text = written.read_text(encoding="utf-8")
    assert text.startswith("# Written by AI") and SORT in text
    assert [a.file_name for a in svc.state.code_artifacts] == ["bubble.py"]
    record = next(p for p in svc.state.provenance if p.artifact_id == "code_artifacts")
    assert record.provider_id == "external_assistant_bridge"
    assert build_complexity_study_spec(svc.state.code_artifacts) is None  # it does not follow the input contract
    assert any(s["layout"] == "code_compare" for s in _slides(svc))


def test_python_that_does_not_parse_is_left_out_with_a_reason():
    draft, issues = parse_outline({"code": [{"language": "python", "filename": "x.py", "source": "def f(:\n  pass"}]})
    assert draft.code == [] and any("syntax" in i.message for i in issues)


def test_a_file_name_cannot_leave_the_project():
    draft, _ = parse_outline({"code": [{"language": "cpp", "filename": "..\\..\\evil.bat", "source": "int main() { return 0; }"}]})
    assert draft.code[0].filename.endswith(".cpp") and "/" not in draft.code[0].filename
    assert "\\" not in draft.code[0].filename and ".." not in draft.code[0].filename


def test_a_citation_of_something_never_sent_is_removed(tmp_path):
    source = tmp_path / "notes.md"
    source.write_text("# Binary search\n- halve the window\n", encoding="utf-8")
    svc = _build(tmp_path / "project", DRAFT, files=[str(source)])
    by_title = {s["title"]: s for s in _slides(svc)}
    assert by_title["Halve the window"]["citations"] == ["notes.md"]
    assert by_title["When it breaks"]["citations"] == []
    assert any("other.pdf, page 99" in i.message for i in svc.state.validation.issues)


def test_an_answer_with_nothing_usable_is_reported_not_swallowed():
    draft, issues = parse_outline({"name": "x", "age": 3})
    assert draft.empty and [i.code for i in issues] == ["PROVIDER_OUTLINE_INVALID"]


def test_without_ai_slides_the_built_in_deck_is_unchanged(tmp_path):
    slim = {k: v for k, v in DRAFT.items() if k not in ("slides", "code")}
    ids = [s["slide_id"] for s in _slides(_build(tmp_path, slim))]
    assert "s2_contrast" in ids and "s4_code_compare" in ids
