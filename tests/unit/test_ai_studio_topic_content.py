"""Offline AI Studio content matches the topic asked for.

Found in the live ChatGPT round-trip (2026-12-10): a lecture comparing Bubble Sort and
Quick Sort was built with binary-search slides, binary_search.py/.cpp and an
O(n) vs O(log n) chart, because every "sort" or "algorithm" topic used the search template.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from application.ai_studio.builders import build_code_artifacts, write_code_artifacts
from application.ai_studio.service import AIStudioService
from application.ai_studio.topics import GENERAL, SEARCH, SORTING, topic_family
from domain.ai_studio.models import StudioRequest

SORT_REQUEST = (
    "Prepare a 20-minute lecture comparing Bubble Sort and Quick Sort for first-year students: "
    "the intuition, a step-by-step trace on [5, 2, 9, 1, 7], time complexity, a short Python demo, "
    "one poll question and speaker notes."
)


def _build(tmp_path: Path, prompt: str):
    svc = AIStudioService()
    req = StudioRequest(prompt=prompt)
    svc.create_plan(req)
    svc.gather_research(req)
    st = svc.build_artifacts(tmp_path / "out")
    deck = json.dumps(st.deck_spec_dict, ensure_ascii=False).lower()
    return st, deck


@pytest.mark.parametrize(
    "text,family",
    [
        ("Bubble Sort and Quick Sort", SORTING),
        ("Sorting algorithms", SORTING),
        ("quicksort", SORTING),
        ("Merge-sort in C", SORTING),
        ("Binary search", SEARCH),
        ("Searching a sorted array", SEARCH),
        ("Binary search trees", SEARCH),
        ("Eigenvalues", "eigen"),
        ("Assorted research methods", GENERAL),
        ("Recursion in Python", GENERAL),
        ("Photosynthesis", GENERAL),
        ("", GENERAL),
    ],
)
def test_topic_family(text: str, family: str) -> None:
    assert topic_family(text) == family


def test_a_sorting_lecture_gets_sorting_slides_and_code(tmp_path: Path) -> None:
    st, deck = _build(tmp_path, SORT_REQUEST)
    assert st.deck_spec_dict["slides"][0]["title"] == "Bubble Sort and Quick Sort"
    assert "binary" not in deck and "linear scan" not in deck and "monotonic" not in deck
    assert "bubble sort" in deck and "o(n²)" in deck
    files = {Path(p).name for p in st.built_files.values()}
    assert {"sort_compare.py", "sort_compare.cpp", "test_sort_compare.py"} <= files
    assert not any("binary" in f for f in files)


def test_a_search_lecture_still_gets_binary_search(tmp_path: Path) -> None:
    st, deck = _build(tmp_path, "Prepare a 30-minute lecture on binary search for first-year students with a Python code demo.")
    assert "binary search" in deck
    assert "binary_search.py" in {Path(p).name for p in st.built_files.values()}


def test_a_topic_with_no_built_in_content_gets_no_borrowed_code_or_chart(tmp_path: Path) -> None:
    st, deck = _build(tmp_path, "Prepare a 30-minute lecture on recursion in Python with a code demo.")
    assert "binary" not in deck and "o(log n)" not in deck and "sort" not in deck
    assert not any(s["slide_id"] == "s5_chart_table" for s in st.deck_spec_dict["slides"])
    assert st.code_artifacts == []


def test_the_sorting_demo_runs_and_its_tests_pass(tmp_path: Path) -> None:
    arts = build_code_artifacts("Bubble Sort and Quick Sort")
    write_code_artifacts(tmp_path, arts)
    out = subprocess.run(
        [sys.executable, str(tmp_path / "src" / "sort_compare.py")],
        input="5 5 2 9 1 7", capture_output=True, text=True, timeout=30,
    )
    assert out.stdout.split("\n")[:3] == ["1 2 5 7 9", "bubble comparisons: 10", "quick comparisons: 7"]
    res = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(tmp_path / "tests" / "test_sort_compare.py")],
        cwd=tmp_path / "src", capture_output=True, text=True, timeout=120,
        env={**__import__("os").environ, "PYTHONPATH": str(tmp_path / "src")},
    )
    assert res.returncode == 0, res.stdout + res.stderr


def test_a_build_never_overwrites_a_code_file_the_teacher_already_has(tmp_path: Path) -> None:
    out = tmp_path / "out"
    mine = out / "src" / "sort_compare.py"
    mine.parent.mkdir(parents=True)
    mine.write_text("# my own version, edited in class\n", encoding="utf-8")
    svc = AIStudioService()
    req = StudioRequest(prompt=SORT_REQUEST)
    svc.create_plan(req)
    svc.gather_research(req)
    st = svc.build_artifacts(out)
    assert mine.read_text(encoding="utf-8") == "# my own version, edited in class\n"
    assert (out / "src" / "sort_compare.cpp").is_file()  # the files that were not there are still written
    report = svc.validate_all()
    kept = [i for i in report.issues if i.code == "CODE_FILE_KEPT"]
    assert kept and "src/sort_compare.py" in kept[0].message
    assert str(mine) not in st.built_files.values()
    # building again with nothing changed is fine: identical files are simply rewritten
    st2 = svc.build_artifacts(out)
    assert mine.read_text(encoding="utf-8") == "# my own version, edited in class\n"
    assert any(Path(p).name == "sort_compare.cpp" for p in st2.built_files.values())


# --- Found when the sorting deck was rendered through real PowerPoint (2026-12-10, night) ---


def test_the_sketch_graph_never_draws_the_faster_curve_below_the_slower_one() -> None:
    from application.ai_studio.diagram_layouts import shapes_for_labels

    shapes = shapes_for_labels("graph", ["O(n log n)", "O(n²)"], {"axes": ("input size n", "time")})
    curves = [s for s in shapes if s.kind == "line" and s.role == "connector"]
    assert len(curves) % 2 == 0 and curves
    half = len(curves) // 2
    slow, fast = curves[:half], curves[half:]
    for a, b in zip(slow, fast):
        assert b.x_pct == pytest.approx(a.x_pct)
        # y grows downwards: the faster curve's segment ends at least as high as the slower one's.
        assert b.y_pct <= a.y_pct + 1e-9
    labels = {s.text: s for s in shapes if s.role == "label"}
    assert labels["O(n²)"].y_pct < labels["O(n log n)"].y_pct


def test_every_topic_lists_the_slower_growing_curve_first() -> None:
    from application.ai_studio.topics import scaling_profile

    assert scaling_profile("binary search")["curves"] == ["O(log n)", "O(n)"]
    assert scaling_profile("bubble sort vs quick sort")["curves"] == ["O(n log n)", "O(n²)"]
    assert scaling_profile("eigenvalues")["curves"] == ["O(n)", "O(n²)"]


def test_line_charts_draw_straight_segments_so_steep_data_never_dips_below_zero() -> None:
    from domain.ai_studio.deck_spec import ChartSeries, ChartSpec, DeckThemeTokens
    from infrastructure.powerpoint.pptx_builder import _chart_xml

    chart = ChartSpec(
        title="Steps", kind="line", categories=["16", "64", "256", "1024"],
        series=[ChartSeries("n²", [256, 4096, 65536, 1048576]), ChartSeries("n log n", [64, 384, 2048, 10240])],
    )
    xml = _chart_xml(chart, DeckThemeTokens())
    assert xml.count('<c:smooth val="0"/>') == 2
    bar = _chart_xml(ChartSpec(title="B", kind="bar", categories=["a"], series=[ChartSeries("s", [1])]), DeckThemeTokens())
    assert "<c:smooth" not in bar


@pytest.mark.parametrize("n_chars", [20, 48, 60, 80, 103, 110])
def test_a_question_long_title_slide_steps_down_so_it_stays_above_the_subtitle(n_chars: int) -> None:
    from infrastructure.powerpoint.pptx_builder import CONTENT_W, _title_slide_size

    size = _title_slide_size("x" * n_chars, 30)
    # Bold heading glyphs average about 0.55 em; the title box holds two lines.
    chars_per_line = (CONTENT_W / 12_700) / (0.55 * size)
    assert n_chars <= 2 * chars_per_line
    assert _title_slide_size("Bubble Sort and Quick Sort", 30) == 38


def test_the_poll_slide_shows_its_question_above_the_answers(tmp_path: Path) -> None:
    import re
    import zipfile

    _build(tmp_path, SORT_REQUEST)
    pptx = next((tmp_path / "out").rglob("*.pptx"))
    z = zipfile.ZipFile(pptx)
    for name in z.namelist():
        if not re.fullmatch(r"ppt/slides/slide\d+\.xml", name):
            continue
        xml = z.read(name).decode("utf-8")
        if "Misconception Check" in xml:
            texts = re.findall(r"<a:t>([^<]*)</a:t>", xml)
            q = next(i for i, t in enumerate(texts) if t.startswith("After one full pass of Bubble Sort"))
            first_answer = next(i for i, t in enumerate(texts) if "9, the largest value" in t)
            assert q < first_answer
            break
    else:
        pytest.fail("no poll slide in the deck")
