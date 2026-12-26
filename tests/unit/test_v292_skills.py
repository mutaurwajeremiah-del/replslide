"""v2.9.2: the teaching skills follow the lesson everywhere it goes, not only into the first build."""
from __future__ import annotations

import json
from pathlib import Path

from application.ai_studio.consent import shown_before_sending
from application.ai_studio.mcp_server import McpServer
from application.ai_studio.service import AIStudioService
from application.ai_studio.skills import SkillLibrary
from test_v292_follow_up import _calls, _change, _lesson, _says, _wire_up

MASTER = "Teaching rules: write 2-4 objectives"  # Master Teacher's brief
SOURCES = "Source rules:"  # Research & Media Curator's brief: the one skill this lesson does not use
MINE = "Always spell colour the British way and use Zimbabwean place names."


def _own_skill(library_dir: Path, folder: str = "house-style", words: str = MINE) -> SkillLibrary:
    skill = library_dir / folder
    skill.mkdir(parents=True)
    manifest = {
        "schema_version": 1, "id": f"user.{folder}", "name": "House style", "version": "1.0.0",
        "description": "Mine.", "stage": "research", "activation_triggers": ["always"],
        "license": "Your own", "source": "user skill", "inputs": ["StudioRequest"], "outputs": ["provider brief"],
    }
    (skill / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (skill / "SKILL.md").write_text(
        f"---\nname: {folder}\ndescription: Mine.\n---\n\n# House style\n\n## Brief for the AI\n\n{words}\n",
        encoding="utf-8",
    )
    return SkillLibrary(user_dir=library_dir)


def test_the_rules_that_go_with_a_request_are_shown_before_it_is_sent(tmp_path):
    svc = _lesson(tmp_path)
    for manifest in (svc.prepare_transmission_manifest(svc.state.request), svc.change_manifest("Shorten slide 3")):
        shown = shown_before_sending(manifest)
        assert shown.startswith(manifest.preview) and MASTER in shown


def test_a_change_is_asked_with_the_rules_the_lesson_was_built_with(tmp_path):
    svc = _lesson(tmp_path)
    assert MASTER in svc.change_manifest("Shorten slide 3").rules
    assert MASTER in svc.change_prompt("Shorten slide 3")  # the copy for a chatbot says the same
    wire = _wire_up(svc, _says("Nothing to do."))
    _change(svc, "Shorten slide 3")
    assert MASTER in json.dumps(wire.body(0)["messages"][0])


def test_asking_for_something_new_brings_in_the_skill_for_it(tmp_path):
    svc = _lesson(tmp_path)
    assert SOURCES not in svc.change_manifest("Shorten slide 3").rules
    ask = "Add two sources students can read"
    assert SOURCES in svc.change_manifest(ask).rules
    _wire_up(svc, _calls(("update_slide", {"number": 3, "title": "Read further"})), _says("Added."))
    _change(svc, ask)
    active = [a["skill_id"] for a in svc.state.extra["skills"]["active"]]
    assert "replslide.research-media-curator" in active and "replslide.master-teacher" in active


def test_a_skill_turned_off_since_the_build_is_not_sent_with_a_change(tmp_path):
    svc = _lesson(tmp_path)
    svc.skills.set_enabled("replslide.master-teacher", False)
    assert MASTER not in svc.change_manifest("Shorten slide 3").rules


def test_the_teachers_own_rules_come_last_and_are_marked_as_theirs(tmp_path):
    svc = _lesson(tmp_path / "lesson")
    svc.skills = _own_skill(tmp_path / "skills")
    system, _user = svc.outbound_prompts(svc.state.request)
    assert MINE in system and MASTER in system
    assert system.index(MINE) > system.index(MASTER) and "teacher's own rules" in system


def test_a_model_on_this_computer_gets_a_short_brief_that_keeps_the_teachers_rules(tmp_path):
    svc = _lesson(tmp_path / "lesson")
    svc.skills = _own_skill(tmp_path / "skills")
    online = svc.state.request
    local = svc.change_request(
        type(online.settings)(provider_id="ollama_local", allow_external_transmission=True)
    )
    long_system, _ = svc.outbound_prompts(online)
    short_system, _ = svc.outbound_prompts(local)
    assert MINE in short_system and MASTER in short_system
    assert len(short_system) < len(long_system) and len(short_system) < 4500


def test_a_teachers_own_assistant_is_told_their_rules(tmp_path):
    server = McpServer(tmp_path / "lesson", AIStudioService(skills=_own_skill(tmp_path / "skills")))
    said = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["instructions"]
    assert "create_lesson" in said and MINE in said and MASTER in said
