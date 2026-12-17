"""A14 crash recovery (Build File 3.2.6): before restoring, the lecturer sees what would
change - a diff between the file on disk and the recovered copy."""
from __future__ import annotations

from pathlib import Path

from application.recovery_diff import MAX_DIFF_LINES, recovery_diff
from tests.unit.test_powerpoint_fallback import _controller


def test_diff_shows_disk_versus_recovered_lines() -> None:
    d = recovery_diff("src/main.c", "int main(void) {\n  return 0;\n}\n",
                      "int main(void) {\n  puts(\"hi\");\n  return 0;\n}\n")
    assert d.startswith("--- src/main.c (on disk)\n+++ src/main.c (recovered)\n")
    assert '+  puts("hi");' in d and "-  return 0;" not in d


def test_diff_says_plainly_when_nothing_differs_or_the_file_is_gone() -> None:
    assert recovery_diff("a.py", "x = 1\n", "x = 1\n") == "The recovered copy is the same as the file on disk."
    d = recovery_diff("a.py", None, "x = 1\n")
    assert d.startswith("The file is no longer on disk. Restoring creates it with:") and "+x = 1" in d


def test_long_diffs_are_cut_with_a_note() -> None:
    new = "".join(f"line {i}\n" for i in range(MAX_DIFF_LINES * 2))
    d = recovery_diff("big.txt", "", new)
    assert len(d.splitlines()) <= MAX_DIFF_LINES + 1
    assert d.splitlines()[-1].startswith("… ") and "more lines" in d.splitlines()[-1]


def test_controller_diff_for_a_pending_snapshot(tmp_path: Path) -> None:
    ctrl = _controller(tmp_path)
    try:
        ctrl.create_or_open_sample_project(tmp_path / "samples")
        root = Path(ctrl.projects.root)
        rel = next(p.relative_to(root).as_posix() for p in sorted(root.rglob("*.c")))
        disk = (root / rel).read_text(encoding="utf-8")
        ctrl.projects.journal.snapshot(rel, disk + "/* typed before the crash */\n")
        d = ctrl.recovery_diff_for(rel)
        assert "+/* typed before the crash */" in d and "(on disk)" in d
        assert ctrl.recovery_diff_for("no/such/file.c") == "No recovered copy of this file."
    finally:
        ctrl.shutdown()
