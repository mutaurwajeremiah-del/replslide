from __future__ import annotations

import copy
import json
import pytest

from contracts.errors import FileCorruptionError, ValidationError
import domain.manifest_schema as ms
from domain.manifest_schema import (
    CURRENT_SCHEMA_VERSION,
    MAX_MANIFEST_BYTES,
    SchemaCompat,
    classify,
    dump_manifest,
    migrate,
    parse_manifest,
    validate,
)


def _valid_c22_dict() -> dict:
    """Return a valid Part C 22.2 example manifest dictionary."""
    return {
        "schema_version": 1,
        "project_id": "3f9a1b2c-4d5e-4f6a-8b9c-0d1e2f3a4b5c",
        "name": "Intro to Pointers",
        "created_utc": "2026-12-04T09:00:00Z",
        "last_opened_utc": "2026-12-04T10:00:00Z",
        "workspace_type": "code_and_presentation",
        "language": "c",
        "presentation": {
            "mode": "link",
            "path": "C:/Lectures/Week3_Pointers.pptx",
            "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "size_bytes": 1048576,
            "last_modified_utc": "2026-12-03T18:30:00Z",
        },
        "references": [
            {
                "path": "references/memory_model.c",
                "language": "c",
                "sha256": "abcd1234",
                "read_only": True,
            }
        ],
        "files": {
            "open": ["src/main.c", "src/utils.c"],
            "active": "src/main.c",
        },
        "toolchain": {
            "c_compiler": "gcc",
            "python": None,
        },
        "ui": {
            "left_mode": "code",
            "split_ratio": 0.5,
            "bottom_panel": {
                "open": True,
                "height": 240,
                "tab": "terminal",
            },
            "last_slide": 1,
        },
        "run": {
            "timeout_s": 30.0,
            "args": ["--verbose"],
            "env": {"TERM": "xterm"},
        },
        "settings": {},
    }


def test_valid_example_from_c22_2() -> None:
    """Valid C22.2 example passes validation and round-trips through parse_manifest and dump_manifest."""
    raw = _valid_c22_dict()
    # The C22.2 example is a v1 file; lift it to the current schema (v2 adds ``cues``).
    raw["schema_version"] = CURRENT_SCHEMA_VERSION
    raw["cues"] = []
    assert validate(raw) == []
    text = json.dumps(raw)
    manifest, compat = parse_manifest(text)
    assert compat == SchemaCompat.CURRENT
    assert manifest.name == "Intro to Pointers"
    dumped = dump_manifest(manifest)
    assert dumped.endswith("\n")
    reparsed, compat2 = parse_manifest(dumped)
    assert compat2 == SchemaCompat.CURRENT
    assert reparsed == manifest


def test_classify_all_four(monkeypatch: pytest.MonkeyPatch) -> None:
    """classify returns CURRENT, OLDER, NEWER, and INVALID appropriately."""
    monkeypatch.setattr(ms, "CURRENT_SCHEMA_VERSION", 2)
    assert classify({"schema_version": 2}) == SchemaCompat.CURRENT
    assert classify({"schema_version": 1}) == SchemaCompat.OLDER
    assert classify({"schema_version": 3}) == SchemaCompat.NEWER
    assert classify({}) == SchemaCompat.INVALID
    assert classify({"schema_version": "2"}) == SchemaCompat.INVALID
    assert classify({"schema_version": True}) == SchemaCompat.INVALID
    assert classify({"schema_version": -1}) == SchemaCompat.INVALID


@pytest.mark.parametrize(
    ("mutator", "expected_prefix"),
    [
        (lambda d: d.update({"project_id": "not-a-uuid"}), "project_id:"),
        (lambda d: d.update({"name": "   "}), "name:"),
        (lambda d: d.update({"created_utc": "yesterday"}), "created_utc:"),
        (lambda d: d.update({"last_opened_utc": "2026-99-99T00:00:00Z"}), "last_opened_utc:"),
        (lambda d: d["ui"].update({"split_ratio": 1.5}), "ui.split_ratio:"),
        (lambda d: d["ui"].update({"split_ratio": "0.5"}), "ui.split_ratio:"),
        (lambda d: d["files"].update({"open": "src/main.c"}), "files.open:"),
        (lambda d: d["files"].update({"open": [123]}), "files.open[0]:"),
        (lambda d: d["files"].update({"open": ["../secret.c"]}), "files.open[0]:"),
        (lambda d: d["files"].update({"open": ["C:/abs/file.c"]}), "files.open[0]:"),
        (lambda d: d["references"][0].update({"path": "a/../../b.c"}), "references[0].path:"),
        (lambda d: d["references"][0].update({"path": "/etc/passwd"}), "references[0].path:"),
        (
            lambda d: d["presentation"].update({"mode": "copy", "path": "C:/deck.pptx"}),
            "presentation.path:",
        ),
        (
            lambda d: d["presentation"].update({"mode": "copy", "path": "../deck.pptx"}),
            "presentation.path:",
        ),
        (lambda d: d["run"].update({"timeout_s": 0}), "run.timeout_s:"),
        (lambda d: d["run"].update({"timeout_s": -5.0}), "run.timeout_s:"),
        (lambda d: d["run"].update({"timeout_s": "30"}), "run.timeout_s:"),
    ],
)
def test_each_validation_failure_path(mutator, expected_prefix: str) -> None:
    """Each invalid field or unsafe project-relative path is reported with its field path."""
    raw = _valid_c22_dict()
    mutator(raw)
    problems = validate(raw)
    assert any(p.startswith(expected_prefix) for p in problems), f"Got problems: {problems}"

    with pytest.raises(ValidationError) as exc_info:
        parse_manifest(json.dumps(raw))
    assert exc_info.value.info.code == "MANIFEST_INVALID"
    assert expected_prefix in (exc_info.value.info.detail or "")


def test_newer_opens_without_strict_validation() -> None:
    """A manifest with schema_version > CURRENT_SCHEMA_VERSION returns NEWER without strict validation failure."""
    raw = {
        "schema_version": CURRENT_SCHEMA_VERSION + 5,
        "project_id": "future-non-uuid-format",
        "name": "Future Deck",
        "created_utc": "2030-01-01T00:00:00Z",
        "last_opened_utc": "2030-01-01T00:00:00Z",
        "ui": {"split_ratio": 0.5, "new_v6_panel": {"active": True}},
    }
    manifest, compat = parse_manifest(json.dumps(raw))
    assert compat == SchemaCompat.NEWER
    assert manifest.schema_version == CURRENT_SCHEMA_VERSION + 5
    assert manifest.ui.extra == {"new_v6_panel": {"active": True}}


def test_migration_chain_applied_in_order_and_input_not_mutated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Migrations run in order (0 -> 1) without mutating the input dict."""
    steps_called: list[int] = []

    def mig_0_to_1(d: dict) -> dict:
        steps_called.append(0)
        d["schema_version"] = 1
        d["name"] = d["name"] + " (migrated)"
        return d

    monkeypatch.setitem(ms.MIGRATIONS, 0, mig_0_to_1)
    raw = _valid_c22_dict()
    raw["schema_version"] = 0
    snapshot = copy.deepcopy(raw)

    migrated = migrate(raw)
    assert raw == snapshot
    assert steps_called == [0]
    # 0 -> 1 (test step) then the shipped 1 -> 2 (cues) step.
    assert migrated["schema_version"] == CURRENT_SCHEMA_VERSION
    assert migrated["name"] == "Intro to Pointers (migrated)"
    assert migrated["cues"] == []

    manifest, compat = parse_manifest(json.dumps(raw))
    assert compat == SchemaCompat.OLDER
    assert manifest.schema_version == CURRENT_SCHEMA_VERSION
    assert manifest.name == "Intro to Pointers (migrated)"


def test_missing_migration() -> None:
    """Missing migration step raises ValidationError('MIGRATION_MISSING')."""
    raw = _valid_c22_dict()
    raw["schema_version"] = 0
    with pytest.raises(ValidationError) as exc_info:
        migrate(raw)
    assert exc_info.value.info.code == "MIGRATION_MISSING"


def test_oversize_and_corrupt_json() -> None:
    """Manifests exceeding MAX_MANIFEST_BYTES raise MANIFEST_TOO_LARGE; bad JSON raises MANIFEST_CORRUPT."""
    huge = " " * (MAX_MANIFEST_BYTES + 10)
    with pytest.raises(ValidationError) as exc_info:
        parse_manifest(huge)
    assert exc_info.value.info.code == "MANIFEST_TOO_LARGE"

    with pytest.raises(FileCorruptionError) as exc_info2:
        parse_manifest("{not valid json")
    assert exc_info2.value.info.code == "MANIFEST_CORRUPT"


def test_v1_project_migrates_to_v2_with_empty_cues() -> None:
    """P1-1: a schema v1 project still opens; migration adds an empty cues array."""
    raw = _valid_c22_dict()
    assert raw["schema_version"] == 1
    manifest, compat = parse_manifest(json.dumps(raw))
    assert compat == SchemaCompat.OLDER
    assert manifest.schema_version == 2 == CURRENT_SCHEMA_VERSION
    assert manifest.cues == []
    reparsed, compat2 = parse_manifest(dump_manifest(manifest))
    assert compat2 == SchemaCompat.CURRENT
    assert reparsed == manifest


def test_cues_container_must_be_a_list_but_bad_entries_do_not_block_opening() -> None:
    raw = _valid_c22_dict()
    raw["schema_version"] = 2
    raw["cues"] = "nope"
    assert "cues: expected list" in validate(raw)
    raw["cues"] = [{"slide": "x"}, {"id": "a", "slide": 2, "kind": "bottom_tab", "tab": "terminal"}]
    assert validate(raw) == []
    manifest, _ = parse_manifest(json.dumps(raw))
    assert len(manifest.cues) == 2  # kept verbatim, parsed leniently by domain/cues.py
