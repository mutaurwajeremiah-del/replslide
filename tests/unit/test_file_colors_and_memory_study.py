"""Per-file colours stay put; the Complexity study fits peak memory as well as time."""
from __future__ import annotations

from application.complexity_service import StudySpec, run_study
from ui.file_colors import PALETTE, color_index


def test_a_file_keeps_its_colour_whatever_order_a_chart_lists_it() -> None:
    files = ["src/merge_sort.py", "src/bubble_sort.c", "src/brute.py"]
    a = color_index("src/brute.py", files)
    assert a == color_index("src/brute.py", list(reversed(files)))
    assert len({color_index(f, files) for f in files}) == 3
    assert color_index("SRC\\Brute.py", files) == a  # Windows paths and case
    assert color_index("brute.py", files) == a  # bare file name
    assert 0 <= color_index("elsewhere/other.c", files) < len(PALETTE)


def test_study_collects_and_fits_memory() -> None:
    spec = StudySpec(("a.py", "b.py"), (1000, 2000, 4000, 8000, 16000))

    def round_(n, _data):
        return {"a.py": (n * 10, 8_000_000), "b.py": (n * 20, 8_000_000 + 400 * n)}

    res = run_study(spec, round_)
    assert res.memory["b.py"][-1] == 8_000_000 + 400 * 16000
    assert "a.py" in res.memory_flat and "a.py" not in res.memory_fits
    assert res.memory_fits["b.py"].label == "O(n)"
    # Plain medians (no memory) still work.
    plain = run_study(spec, lambda n, _d: {"a.py": n, "b.py": None})
    assert plain.series["a.py"] == [1000.0, 2000.0, 4000.0, 8000.0, 16000.0]
    assert plain.memory["a.py"] == [None] * 5 and not plain.memory_fits


def test_both_themes_define_eight_distinct_file_colours() -> None:
    from pathlib import Path

    from theme.tokens import ThemeTokens
    from ui.file_colors import palette_hex

    tokens = ThemeTokens.load(Path("design/design_tokens.json"))
    for mode in ("light", "dark"):
        colors = tokens.colors(mode)
        hexes = [palette_hex(i, colors) for i in range(len(PALETTE))]
        assert all(colors.get(k) for k in PALETTE) and len(set(hexes)) == len(PALETTE)
        assert palette_hex(len(PALETTE), colors) == hexes[0]  # wraps for bigger projects


def test_file_colors_assigns_unique_persistent_colors_as_files_are_added() -> None:
    from ui.file_colors import FileColors

    files = ["src/bubble.c", "src/quick.c"]
    fc = FileColors(lambda: list(files))
    c_bubble = fc.hex("src/bubble.c")
    c_quick = fc.hex("src/quick.c")
    assert c_bubble != c_quick
    assert fc.hex("bubble.c") == c_bubble

    # Adding 12 more files (even an alphabetically earlier one) never reshuffles existing colors,
    # and every file receives a distinct valid colour.
    files.insert(0, "src/aaa_early.c")
    for idx in range(11):
        files.append(f"src/impl_{idx}.py")
    assert fc.hex("src/bubble.c") == c_bubble
    assert fc.hex("src/quick.c") == c_quick
    assigned = [fc.hex(f) for f in files]
    assert len(set(assigned)) == len(files)
