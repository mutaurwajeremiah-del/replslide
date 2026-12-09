"""Tests for AI Studio intent routing, DeckSpec schema/migration, and StudioProjectState contracts."""
from __future__ import annotations

import pytest

from application.ai_studio.router import classify_intent, identify_missing_info, plan_from_request
from domain.ai_studio.deck_spec import (
    DECK_SPEC_SCHEMA_VERSION,
    DECK_THEME_PRESETS,
    DeckSpec,
    DeckThemeTokens,
    ImageSpec,
    SlideSpec,
    contrast_ratio,
    validate_deck_spec,
)
from domain.ai_studio.models import (
    AI_STUDIO_SCHEMA_VERSION,
    IntentKind,
    StudioProjectState,
    StudioRequest,
    StudioSettings,
    WorkspaceStage,
)


@pytest.mark.parametrize(
    "prompt,expected",
    [
        ("Explain eigenvalues intuitively", IntentKind.CONCEPT_EXPLANATION),
        ("Create a presentation deck on binary search", IntentKind.PRESENTATION),
        ("Write a lesson plan with speaker notes and worked example", IntentKind.LESSON_PLAN),
        ("Show a Python and C++ code demo for quicksort", IntentKind.CODE_EXAMPLE),
        ("Draw a whiteboard diagram of a call stack", IntentKind.DIAGRAM),
        ("Generate a ConcepTest poll on pointers", IntentKind.POLL),
        ("Create a Parsons quiz and rubric for recursion", IntentKind.ASSESSMENT),
        ("Gather research sources and citations on active learning", IntentKind.RESEARCH),
        ("Find a YouTube video timestamp on linear transformations", IntentKind.VIDEO_REFERENCE),
        ("Design an interactive lesson on hash tables", IntentKind.INTERACTIVE_LESSON),
        ("Revise slide 2 title to clarify the impasse", IntentKind.REVISE_EXISTING_ARTIFACT),
        ("Prepare a 50-minute lecture on eigenvalues with Python demo, poll, and editable PowerPoint deck", IntentKind.COMPLETE_TEACHING_BUNDLE),
    ],
)
def test_intent_routing_covers_all_12_intents(prompt: str, expected: IntentKind) -> None:
    assert classify_intent(prompt) == expected


def test_minimal_module_selection_does_not_bloat_simple_requests() -> None:
    plan_explain = plan_from_request(StudioRequest("Explain what a derivative is"))
    assert "deck" not in plan_explain.selected_modules
    assert "video_reference" not in plan_explain.selected_modules

    plan_deck = plan_from_request(StudioRequest("Create a presentation on binary search"))
    assert "deck" in plan_deck.selected_modules
    assert "video_reference" not in plan_deck.selected_modules


def test_missing_info_questions_only_ask_for_genuinely_missing_fields() -> None:
    qs = identify_missing_info(StudioRequest("Hi"))
    assert any(q.key == "topic" and q.required for q in qs)

    qs_ok = identify_missing_info(StudioRequest("Prepare a 50-minute lecture on eigenvalues"))
    assert qs_ok == []


def test_deck_spec_migration_and_unknown_field_preservation() -> None:
    raw = {
        "schema_version": 0,
        "deck_id": "d1",
        "title": "Test Deck",
        "custom_vendor_tag": "preserve_me",
        "slides": [
            {
                "slide_id": "s1",
                "layout": "title",
                "title": "Intro",
                "future_slide_flag": 42,
            }
        ],
    }
    spec = DeckSpec.from_dict(raw)
    assert spec.schema_version == DECK_SPEC_SCHEMA_VERSION
    assert spec.extra["custom_vendor_tag"] == "preserve_me"
    assert spec.slides[0].extra["future_slide_flag"] == 42
    rt = spec.to_dict()
    assert rt["custom_vendor_tag"] == "preserve_me"
    assert rt["slides"][0]["future_slide_flag"] == 42


def test_deck_spec_validation_checks_contrast_font_alt_and_density() -> None:
    bad_theme = DeckThemeTokens(bg_hex="FFFFFF", text_hex="EEEEEE", body_size_pt=10)
    spec = DeckSpec(
        deck_id="bad",
        title="Low Contrast",
        theme=bad_theme,
        slides=[
            SlideSpec(
                slide_id="s1",
                layout="bullets",
                title="Dense",
                bullets=["word " * 70],
                image=ImageSpec(path_or_url="a.png", alt_text="", provenance=""),
            )
        ],
    )
    issues = validate_deck_spec(spec)
    codes = {i.code for i in issues}
    assert {"DECK_FONT_TOO_SMALL", "DECK_LOW_CONTRAST", "SLIDE_DENSITY_HIGH", "SLIDE_MISSING_ALT", "SLIDE_MISSING_PROVENANCE"} <= codes
    assert all(contrast_ratio(p.text_hex, p.bg_hex) >= 4.5 for p in DECK_THEME_PRESETS.values())


def test_studio_project_state_roundtrip_preserves_unknown_fields() -> None:
    st = StudioProjectState(
        stage=WorkspaceStage.PLAN,
        request=StudioRequest("Explain CRCs", settings=StudioSettings(duration_min=30)),
        extra={"custom_key": "keep"},
    )
    restored = StudioProjectState.from_dict(st.to_dict())
    assert restored.schema_version == AI_STUDIO_SCHEMA_VERSION
    assert restored.stage == WorkspaceStage.PLAN
    assert restored.extra["custom_key"] == "keep"
    assert restored.request is not None and restored.request.settings.duration_min == 30
