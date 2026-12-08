from __future__ import annotations

from datetime import datetime, timezone

from contracts.testing import FakeClock
from domain.project import (
    BottomPanelState,
    FilesState,
    Manifest,
    PresentationRef,
    ReferenceRef,
    RunConfig,
    SCHEMA_VERSION,
    Toolchain,
    UiState,
    new_manifest,
)


def test_round_trip_equality() -> None:
    """Full manifest round-trips through to_dict and from_dict with dataclass equality."""
    clock = FakeClock(start_utc=datetime(2026, 12, 5, 10, 30, 0, tzinfo=timezone.utc))
    m = new_manifest(
        "DemoProject",
        language="python",
        workspace_type="code_and_presentation",
        clock=clock,
        uuid_factory=lambda: "12345678-1234-4234-8234-1234567890ab",
    )
    m.presentation = PresentationRef(
        mode="copy",
        path="presentation/slides.pptx",
        sha256="abc1234",
        size_bytes=4096,
        last_modified_utc="2026-12-05T10:00:00Z",
    )
    m.references = [
        ReferenceRef(
            path="references/helper.py",
            language="python",
            sha256="def5678",
            read_only=True,
            link=False,
        )
    ]
    m.files = FilesState(open=["src/main.py"], active="src/main.py")
    m.toolchain = Toolchain(c_compiler=None, python="/usr/bin/python3")
    m.ui = UiState(
        left_mode="code",
        split_ratio=0.45,
        bottom_panel=BottomPanelState(open=False, height=180, tab="problems"),
        last_slide=3,
    )
    m.run = RunConfig(timeout_s=15.0, args=["--fast"], env={"DEBUG": "1"})
    m.settings = {"editor.font_size": 14}

    raw = m.to_dict()
    restored = Manifest.from_dict(raw)
    assert restored == m
    assert restored.to_dict() == raw


def test_unknown_top_level_and_nested_keys_preserved() -> None:
    """Unknown keys at top-level and inside every nested dataclass survive round-trip, and known keys win."""
    raw = {
        "schema_version": 1,
        "project_id": "11111111-2222-3333-4444-555555555555",
        "name": "FutureProj",
        "created_utc": "2026-12-04T09:00:00Z",
        "last_opened_utc": "2026-12-04T09:00:00Z",
        "future_top_feature": {"enabled": True},
        "presentation": {
            "mode": "link",
            "path": "C:/decks/lecture.pptx",
            "sha256": "00",
            "size_bytes": 10,
            "last_modified_utc": "2026-12-04T09:00:00Z",
            "future_pres_key": "slide_ transitions",
        },
        "references": [
            {
                "path": "references/ref.c",
                "language": "c",
                "sha256": "11",
                "read_only": True,
                "future_ref_tag": "important",
            }
        ],
        "files": {
            "open": ["src/main.c"],
            "active": "src/main.c",
            "pinned_tabs": ["src/main.c"],
        },
        "toolchain": {
            "c_compiler": "gcc",
            "python": None,
            "debugger": "gdb",
        },
        "ui": {
            "left_mode": "notes",
            "split_ratio": 0.6,
            "theme_override": "high_contrast",
            "bottom_panel": {
                "open": True,
                "height": 300,
                "tab": "terminal",
                "dock_side": "bottom",
            },
        },
        "run": {
            "timeout_s": 20.0,
            "args": [],
            "env": {},
            "working_dir_mode": "project_root",
        },
    }

    m = Manifest.from_dict(raw)
    assert m.extra == {"future_top_feature": {"enabled": True}}
    assert m.presentation is not None
    assert m.presentation.extra == {"future_pres_key": "slide_ transitions"}
    assert m.references[0].extra == {"future_ref_tag": "important"}
    assert m.files.extra == {"pinned_tabs": ["src/main.c"]}
    assert m.toolchain.extra == {"debugger": "gdb"}
    assert m.ui.extra == {"theme_override": "high_contrast"}
    assert m.ui.bottom_panel.extra == {"dock_side": "bottom"}
    assert m.run.extra == {"working_dir_mode": "project_root"}

    # Verify known keys win if someone injects a known key name into extra
    m.extra["name"] = "InjectedWrongName"
    m.ui.extra["left_mode"] = "wrong_mode"
    out = m.to_dict()
    assert out["name"] == "FutureProj"
    assert out["ui"]["left_mode"] == "notes"
    assert out["future_top_feature"] == {"enabled": True}
    assert out["presentation"]["future_pres_key"] == "slide_ transitions"
    assert out["references"][0]["future_ref_tag"] == "important"
    assert out["files"]["pinned_tabs"] == ["src/main.c"]
    assert out["toolchain"]["debugger"] == "gdb"
    assert out["ui"]["theme_override"] == "high_contrast"
    assert out["ui"]["bottom_panel"]["dock_side"] == "bottom"
    assert out["run"]["working_dir_mode"] == "project_root"


def test_defaults_for_minimal_dict() -> None:
    """Missing optional keys fall back to clean defaults."""
    minimal = {
        "schema_version": 1,
        "project_id": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
        "name": "Min",
        "created_utc": "2026-12-04T09:00:00Z",
        "last_opened_utc": "2026-12-04T09:00:00Z",
    }
    m = Manifest.from_dict(minimal)
    assert m.workspace_type == "code_and_presentation"
    assert m.language == "c"
    assert m.presentation is None
    assert m.references == []
    assert m.files == FilesState(open=[], active=None)
    assert m.toolchain == Toolchain(c_compiler=None, python=None)
    assert m.ui == UiState(
        left_mode="code",
        split_ratio=0.5,
        bottom_panel=BottomPanelState(open=True, height=240, tab="terminal"),
        last_slide=None,
    )
    assert m.run == RunConfig(timeout_s=30.0, args=[], env={})
    assert m.settings == {}


def test_new_manifest_fields() -> None:
    """new_manifest populates schema_version, uuid, and ISO-8601 UTC timestamps from clock."""
    clock = FakeClock(start_utc=datetime(2026, 12, 4, 9, 15, 42, tzinfo=timezone.utc))
    m = new_manifest(
        "My Course",
        language="c",
        workspace_type="code_and_presentation",
        clock=clock,
        uuid_factory=lambda: "99999999-8888-4777-8666-555555555555",
    )
    assert m.schema_version == SCHEMA_VERSION
    assert m.project_id == "99999999-8888-4777-8666-555555555555"
    assert m.name == "My Course"
    assert m.language == "c"
    assert m.workspace_type == "code_and_presentation"
    assert m.created_utc == "2026-12-04T09:15:42Z"
    assert m.last_opened_utc == "2026-12-04T09:15:42Z"
