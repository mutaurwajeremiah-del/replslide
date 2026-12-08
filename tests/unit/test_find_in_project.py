from __future__ import annotations

from pathlib import Path

import pytest

from application.find_in_project import search_project
from contracts.errors import ValidationError


def test_plain_case_whole_word_and_regex_modes(tmp_path: Path) -> None:
    """search_project supports case sensitivity, whole-word boundaries, and regular expressions."""
    sub = tmp_path / "src"
    sub.mkdir()
    (sub / "algo.c").write_text(
        "int partition(int arr[]) {\n"
        "    int part_index = 0;\n"
        "    return PARTITION_DONE;\n"
        "}\n",
        encoding="utf-8",
    )

    plain_hits = search_project(tmp_path, "partition", case_sensitive=False)
    assert len(plain_hits) == 2
    assert plain_hits[0].file == "src/algo.c"
    assert plain_hits[0].line == 1
    assert plain_hits[0].col == 5

    case_hits = search_project(tmp_path, "partition", case_sensitive=True)
    assert len(case_hits) == 1
    assert case_hits[0].line == 1

    word_hits = search_project(
        tmp_path, "part", case_sensitive=False, whole_word=True
    )
    assert word_hits == []

    regex_hits = search_project(
        tmp_path, r"part_[a-z]+", case_sensitive=True, regex=True
    )
    assert len(regex_hits) == 1
    assert regex_hits[0].line == 2


def test_limits_cancellation_and_truncation(tmp_path: Path) -> None:
    """search_project enforces max_hits, max_files, line truncation, and cancellation callbacks."""
    long_suffix = "x" * 400
    for idx in range(5):
        (tmp_path / f"f{idx}.py").write_text(
            f"target_token = {idx} # {long_suffix}\n" * 3,
            encoding="utf-8",
        )

    hit_limited = search_project(tmp_path, "target_token", max_hits=4)
    assert len(hit_limited) == 4
    assert len(hit_limited[0].text) == 300

    file_limited = search_project(tmp_path, "target_token", max_files=2)
    assert len({h.file for h in file_limited}) == 2

    calls = 0

    def cancel_after_first() -> bool:
        nonlocal calls
        calls += 1
        return calls > 2

    cancelled_hits = search_project(
        tmp_path, "target_token", is_cancelled=cancel_after_first
    )
    assert len(cancelled_hits) < 15


def test_excluded_dirs_globs_binary_skip_and_bad_regex(tmp_path: Path) -> None:
    """search_project prunes excluded directories, filters globs, skips binary files, and rejects invalid regexes."""
    venv_dir = tmp_path / ".venv"
    venv_dir.mkdir()
    (venv_dir / "ignored.py").write_text("needle = 1\n", encoding="utf-8")

    (tmp_path / "ignored.json").write_text('{"needle": 1}\n', encoding="utf-8")
    (tmp_path / "binary.c").write_bytes(b"int needle = 1;\x00binary\n")
    (tmp_path / "valid.py").write_text("needle = 42\n", encoding="utf-8")

    hits = search_project(tmp_path, "needle")
    assert [h.file for h in hits] == ["valid.py"]

    with pytest.raises(ValidationError) as exc_info:
        search_project(tmp_path, "[unclosed_group", regex=True)
    assert exc_info.value.info.code == "BAD_PATTERN"
