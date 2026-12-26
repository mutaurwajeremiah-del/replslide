"""Lane B (B10) tests: unified Command Palette index, prefixes, fuzzy scoring, recents, and latency."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from contracts.view_states import SlideSummary
from ui.labels import shell as shell_labels
from ui.widgets.command_palette import CommandPaletteDialog, PaletteEntry, extract_symbols


def test_extract_symbols_python_and_c_cpp() -> None:
    py_src = "class Deck:\n    def render(self):\n        pass\nasync def fetch():\n    pass\n"
    assert extract_symbols("app/slides.py", py_src) == [
        ("Deck", 1, "class"),
        ("render", 2, "def"),
        ("fetch", 4, "def"),
    ]

    c_src = (
        "#include <stdio.h>\n"
        "struct Node {\n    int val;\n};\n"
        "int helper_sum(int a, int b) {\n    if (a > 0) return a + b;\n    return b;\n}\n"
    )
    assert extract_symbols("src/main.c", c_src) == [
        ("Node", 2, "type"),
        ("helper_sum", 5, "fn"),
    ]


def test_unified_palette_prefixes_recents_shortcuts_and_latency(app) -> None:
    files = [f"src/mod_{i:03d}.py" for i in range(400)] + ["src/main.c", "notes/lecture.md"]
    slides = [SlideSummary(i, f"Topic {i}" if i != 25 else "Sorting Analysis") for i in range(1, 51)]
    symbols = [
        ("bubble_sort", "src/main.c", 14, "fn"),
        ("render_deck", "src/mod_001.py", 8, "def"),
        *(("sym_" + str(i), f"src/mod_{i:03d}.py", 3, "def") for i in range(180)),
    ]

    pal = CommandPaletteDialog(
        files_provider=lambda: files,
        slides_provider=lambda: slides,
        symbols_provider=lambda: symbols,
        shortcuts_provider=lambda: {"file.save": "Ctrl+S", "view.word_wrap": "Alt+Z"},
    )
    try:
        assert pal.ed_query.placeholderText() == shell_labels.SEARCH_PLACEHOLDER

        # Opening latency <= 100 ms even with 400 files, 50 slides, 182 symbols
        t0 = time.perf_counter()
        pal.open_mode("")
        QApplication.processEvents()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert elapsed_ms <= 100.0, f"Palette open took {elapsed_ms:.1f} ms (> 100 ms)"

        # Prefix '>' -> commands only, shortcut displayed
        pal.open_mode(">save")
        items = [pal.list_results.item(i).data(Qt.ItemDataRole.UserRole) for i in range(pal.list_results.count())]
        assert items and all(e.kind == "command" for e in items)
        assert any("[Ctrl+S]" in pal.list_results.item(i).text() for i in range(pal.list_results.count()))

        # Prefix '#' -> slides only by title + number
        pal.open_mode("#Sorting")
        items = [pal.list_results.item(i).data(Qt.ItemDataRole.UserRole) for i in range(pal.list_results.count())]
        assert items and all(e.kind == "slide" for e in items)
        assert items[0].payload == 25

        # Prefix '@' -> symbols only
        pal.open_mode("@bubble_sort")
        items = [pal.list_results.item(i).data(Qt.ItemDataRole.UserRole) for i in range(pal.list_results.count())]
        assert items and all(e.kind == "symbol" for e in items)
        assert items[0].payload == ("src/main.c", 14)

        # Unified search without prefix finds files, symbols, slides, commands together
        pal.open_mode("main.c")
        kinds = {pal.list_results.item(i).data(Qt.ItemDataRole.UserRole).kind for i in range(pal.list_results.count())}
        assert "file" in kinds and "symbol" in kinds

        # Natural phrase "go to slide 25"
        chosen_slides: list[int] = []
        pal.slide_chosen.connect(chosen_slides.append)
        pal.open_mode("go to slide 25")
        assert pal.list_results.count() >= 1
        top_entry = pal.list_results.item(0).data(Qt.ItemDataRole.UserRole)
        assert top_entry.kind == "slide" and top_entry.payload == 25
        pal._activate_current()
        assert chosen_slides == [25]

        # Fuzzy match (subsequence)
        pal.open_mode(">wrdwrp")
        assert pal.list_results.count() >= 1
        assert "Wrap long lines" in pal.list_results.item(0).text()

        # Recent-first ranking
        pal.record_recent("cmd:view.word_wrap")
        pal.open_mode(">")
        assert pal.list_results.item(0).data(Qt.ItemDataRole.UserRole).payload == "view.word_wrap"
    finally:
        pal.close()


def test_hostile_numbers_in_the_palette_never_raise(app) -> None:
    """HP2-003: int() refuses digit runs over 4,300 long and digits like '²', so a garbled
    paste into the palette must give ordinary results, never an exception in a Qt slot."""
    pal = CommandPaletteDialog(files_provider=lambda: ["src/main.c"],
                               slides_provider=lambda: [SlideSummary(1, "Intro"), SlideSummary(2, "Loops")])
    for query in ("slide " + "1" * 5000, "go to slide " + "9" * 5000, "#" + "4" * 5000,
                  "src/main.c:" + "7" * 5000, "src/main.c:²", "main:¹²³"):
        pal._build_entries(query)  # raised ValueError before v2.4.1
    assert pal._build_entries("go to slide 2")[0].label.startswith("Go to slide 2")


def test_a_command_is_found_by_its_name_before_v291(app) -> None:
    pal = CommandPaletteDialog(files_provider=lambda: [], slides_provider=lambda: [])
    for old, command in (("maximise stage", "view.max_stage"), ("empirical", "tools.complexity_studio"), ("quick open", "file.quick_open")):
        assert command in [e.payload for e in pal._build_entries(old)][:3], old
