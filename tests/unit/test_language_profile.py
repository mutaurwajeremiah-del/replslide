from __future__ import annotations

import pytest

from contracts.errors import ValidationError
from domain.language_profile import (
    C_PROFILE,
    PYTHON_PROFILE,
    default_registry,
    starter_template,
)


def test_registry_get_and_by_extension_case_insensitive_with_path() -> None:
    """Registry resolves language profiles by ID, bare extension, or full file path."""
    reg = default_registry()
    assert reg.ids() == ["c", "python"]
    assert reg.get("c") == C_PROFILE
    assert reg.get("PYTHON") == PYTHON_PROFILE

    assert reg.by_extension(".c") == C_PROFILE
    assert reg.by_extension("H") == C_PROFILE
    assert reg.by_extension("C:/project/src/SORT_REF.C") == C_PROFILE
    assert reg.by_extension("/tmp/demo/script.PY") == PYTHON_PROFILE
    assert reg.by_extension("README.md") is None
    assert reg.by_extension("") is None


def test_block_opener_handles_trailing_comments_and_strings() -> None:
    """block_opener ignores trailing comments and comment-only lines while respecting strings."""
    assert C_PROFILE.block_opener("int main(void) {") is True
    assert C_PROFILE.block_opener("if (x > 0) { // open branch") is True
    assert C_PROFILE.block_opener("if (x > 0) { /* inline comment */   ") is True
    assert C_PROFILE.block_opener("// if (x > 0) {") is False
    assert C_PROFILE.block_opener('printf("not a block: {");') is False

    assert PYTHON_PROFILE.block_opener("def partition(items, low, high):") is True
    assert PYTHON_PROFILE.block_opener("if items[i] <= pivot:  # compare") is True
    assert PYTHON_PROFILE.block_opener('print("colon: # inside string"): # opener') is True
    assert PYTHON_PROFILE.block_opener("# def commented_out():") is False
    assert PYTHON_PROFILE.block_opener("x = 1 + \\") is False
    assert PYTHON_PROFILE.block_opener("   ") is False


def test_starter_templates_setvbuf_only_in_c() -> None:
    """C starter template includes the setvbuf hint comment; Python starter does not."""
    c_file, c_src = starter_template("c")
    assert c_file == "main.c"
    assert "#include <stdio.h>" in c_src
    assert "/* If prompts do not appear when output is piped, uncomment: */" in c_src
    assert "/* setvbuf(stdout, NULL, _IONBF, 0); */" in c_src
    assert 'printf("Hello\\n");' in c_src

    py_file, py_src = starter_template("python")
    assert py_file == "main.py"
    assert "setvbuf" not in py_src
    assert (
        py_src
        == 'def main():\n    print("Hello")\n\n\nif __name__ == "__main__":\n    main()\n'
    )


def test_unknown_language_raises_validation_error() -> None:
    """Requesting an unregistered language raises ValidationError with UNKNOWN_LANGUAGE code."""
    reg = default_registry()
    with pytest.raises(ValidationError) as exc_info:
        reg.get("rust")
    assert exc_info.value.info.code == "UNKNOWN_LANGUAGE"

    with pytest.raises(ValidationError) as exc_info2:
        starter_template("cobol")
    assert exc_info2.value.info.code == "UNKNOWN_LANGUAGE"
