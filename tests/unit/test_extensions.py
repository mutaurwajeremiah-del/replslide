from __future__ import annotations

import json
from pathlib import Path

import pytest

from application.extension_service import ExtensionService
from contracts.errors import ValidationError
from domain.extensions import (
    clean_textmate_snippet,
    parse_pwext_manifest,
    parse_vscode_snippets,
    validate_extension_file_path,
)


def test_vsix_explicitly_rejected_with_clear_code(tmp_path: Path) -> None:
    vsix = tmp_path / "ms-python.python-2026.1.0.vsix"
    vsix.write_bytes(b"PK\x03\x04fake")
    with pytest.raises(ValidationError) as exc_info:
        validate_extension_file_path(vsix)
    assert exc_info.value.info.code == "VSIX_UNSUPPORTED"
    assert ".pwext.json" in exc_info.value.info.safe_message


def test_clean_textmate_snippet_strips_placeholders_and_preserves_escaped_dollar() -> None:
    raw = [
        "for (int ${1:i} = 0; ${1:i} < ${2:n}; ${1:i}++) {",
        '    printf("\\$cost = %d\\n", ${3|arr[i],total|});$0',
        "}",
    ]
    cleaned = clean_textmate_snippet(raw)
    assert "${" not in cleaned
    assert "$0" not in cleaned
    assert "for (int i = 0; i < n; i++) {" in cleaned
    assert "$cost = %d" in cleaned
    assert "arr[i]" in cleaned


def test_parse_vscode_code_snippets_jsonc_with_comments_and_trailing_commas() -> None:
    jsonc = """
    // VS Code style JSONC snippet file
    {
        /* Block comment */
        "Lecture Loop": {
            "prefix": ["forn", "loopn"],
            "scope": "c, c++",
            "body": [
                "for (int ${1:i} = 0; ${1:i} < ${2:n}; ++${1:i}) {",
                "    $0",
                "}",
            ],
            "description": "Counted loop",
        },
    }
    """
    snippets = parse_vscode_snippets(jsonc, extension_id="user.snippets.lecture")
    assert len(snippets) == 2
    assert {s.prefix for s in snippets} == {"forn", "loopn"}
    assert snippets[0].matches_language("c")
    assert snippets[0].matches_language("cpp")
    assert not snippets[0].matches_language("python")
    assert "for (int i = 0; i < n; ++i)" in snippets[0].body


def test_builtin_extensions_provide_cpp_snippets_and_hints_and_toggle_cleanly() -> None:
    persisted: list[tuple[str, ...]] = []
    svc = ExtensionService(on_disabled_changed=persisted.append)

    # C++17 profile active by default via pw.cpp-classroom
    cpp_profile = svc.language_for_path("demo.cpp")
    assert cpp_profile is not None
    assert cpp_profile.id == "cpp"
    assert svc.runner_for_path("demo.cpp") is not None

    # Disable C++ pack -> .cpp falls back to None while C & Python remain intact
    svc.set_enabled("pw.cpp-classroom", False)
    assert persisted[-1] == ("pw.cpp-classroom",)
    assert svc.language_for_path("demo.cpp") is None
    assert svc.language_for_path("main.c") is not None
    assert svc.language_for_path("script.py") is not None

    # Classroom hints detect unbounded scanf("%s") and Python mutable defaults
    c_diags = svc.evaluate_diagnostics('scanf("%s", buf);\n', "c", file="main.c")
    assert len(c_diags) == 1
    assert "scanf" in c_diags[0].message

    py_diags = svc.evaluate_diagnostics("def add_item(x, bucket=[]):\n    pass\n", "python", file="a.py")
    assert len(py_diags) == 1
    assert "mutable default" in py_diags[0].message


def test_import_and_remove_user_snippets_and_fault_isolation(tmp_path: Path) -> None:
    ext_dir = tmp_path / "extensions"
    ext_dir.mkdir()
    # Corrupt user file on disk must not crash startup discovery
    (ext_dir / "broken.pwext.json").write_text("{not valid json", encoding="utf-8")

    svc = ExtensionService(extensions_dir=ext_dir)
    assert len(svc.load_faults()) == 1

    # Import a valid .code-snippets file from outside ext_dir
    src_snip = tmp_path / "python.code-snippets"
    src_snip.write_text(
        json.dumps(
            {
                "Main Guard": {
                    "prefix": "ifmain",
                    "body": ['if __name__ == "__main__":', "    ${1:main()}"],
                    "description": "Entry guard",
                }
            }
        ),
        encoding="utf-8",
    )
    manifest = svc.import_file(src_snip)
    assert (ext_dir / "python.code-snippets").is_file()
    py_snips = svc.snippets_for("python")
    assert any(s.prefix == "ifmain" and "main()" in s.body for s in py_snips)

    # Fault isolation during diagnostic rule evaluation (DeckCraft guard pattern)
    def exploding_matcher(rule, text):
        raise RuntimeError("simulated rule failure")

    items = svc.evaluate_diagnostics("x = 1\n", "python", file="x.py", custom_matcher=exploding_matcher)
    assert items == []
    faulted = [row for row in svc.items() if row.id == "pw.classroom-hints"][0]
    assert "simulated rule failure" in faulted.fault

    # Built-in cannot be deleted; user extension can
    with pytest.raises(ValidationError) as exc_info:
        svc.remove_user_extension("pw.cpp-classroom")
    assert exc_info.value.info.code == "CANNOT_REMOVE_BUILTIN"

    assert svc.remove_user_extension(manifest.id) is True
    assert not (ext_dir / "python.code-snippets").exists()


def test_parse_pwext_manifest_rejects_bad_regex() -> None:
    bad = {
        "id": "user.bad-regex",
        "name": "Bad Regex Pack",
        "contributes": {
            "diagnostic_rules": [
                {
                    "id": "r1",
                    "pattern": "[unclosed",
                    "message": "broken",
                }
            ]
        },
    }
    with pytest.raises(ValidationError) as exc_info:
        parse_pwext_manifest(bad)
    assert exc_info.value.info.code == "INVALID_DIAGNOSTIC_REGEX"
