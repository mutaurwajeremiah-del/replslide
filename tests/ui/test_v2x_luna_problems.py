"""C2: Problems are grouped into the three workflow sections and remain navigable."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from contracts.enums import DiagnosticCategory, Severity
from contracts.view_states import ProblemItem, ProblemsViewState
from ui.labels.workflow import (
    PROBLEM_SECTION_COUNT_FORMAT,
    PROBLEM_SECTION_ERRORS_WARNINGS,
    PROBLEM_SECTION_REFERENCE_DIFFERENCES,
    PROBLEM_SECTION_RUN_RESULTS,
)


def _state() -> ProblemsViewState:
    items = (
        ProblemItem(
            id="build:1",
            category=DiagnosticCategory.COMPILER_ERROR,
            message="Missing semicolon",
            file="src/main.c",
            line=12,
            col=7,
            severity=Severity.ERROR,
        ),
        ProblemItem(
            id="build:2",
            category=DiagnosticCategory.WARNING,
            message="Unused variable",
            file="src/main.c",
            line=18,
            col=4,
            severity=Severity.WARNING,
        ),
        ProblemItem(
            id="ref:3",
            category=DiagnosticCategory.DIFFERS_FROM_REFERENCE,
            message="Loop differs from reference",
            file="src/main.c",
            line=22,
            col=1,
            severity=Severity.WARNING,
        ),
        ProblemItem(
            id="ref:4",
            category=DiagnosticCategory.POSSIBLY_OMITTED,
            message="A helper may be missing",
            file="src/helpers.c",
            line=1,
            col=1,
            severity=Severity.INFO,
        ),
        ProblemItem(
            id="run:5",
            category=DiagnosticCategory.COMPILER_ERROR,
            message="IndexError: list index out of range",
            file="src/main.py",
            line=31,
            col=1,
            severity=Severity.ERROR,
        ),
    )
    counts = {category: 0 for category in DiagnosticCategory}
    for item in items:
        counts[item.category] += 1
    return ProblemsViewState(items=items, counts_by_category=counts)


def test_sections_and_counts_match_compiler_reference_and_run_sources(teacher_win) -> None:
    panel = teacher_win.bottom_panel
    panel.apply_problems_state(_state())

    labels = (
        PROBLEM_SECTION_ERRORS_WARNINGS,
        PROBLEM_SECTION_REFERENCE_DIFFERENCES,
        PROBLEM_SECTION_RUN_RESULTS,
    )
    assert panel.problems_model.rowCount() == 3
    assert [panel.problems_model.item(row, 0).text() for row in range(3)] == [
        PROBLEM_SECTION_COUNT_FORMAT.format(label=labels[0], count=2),
        PROBLEM_SECTION_COUNT_FORMAT.format(label=labels[1], count=2),
        PROBLEM_SECTION_COUNT_FORMAT.format(label=labels[2], count=1),
    ]
    assert [panel._section_buttons[label].text().replace("&&", "&") for label in labels] == [
        PROBLEM_SECTION_COUNT_FORMAT.format(label=labels[0], count=2),
        PROBLEM_SECTION_COUNT_FORMAT.format(label=labels[1], count=2),
        PROBLEM_SECTION_COUNT_FORMAT.format(label=labels[2], count=1),
    ]


def test_three_section_chips_filter_the_tree(teacher_win) -> None:
    panel = teacher_win.bottom_panel
    panel.apply_problems_state(_state())
    proxy = panel.problems_proxy

    panel._section_buttons[PROBLEM_SECTION_ERRORS_WARNINGS].setChecked(False)
    assert proxy.rowCount() == 2
    visible = [proxy.data(proxy.index(row, 0)) for row in range(proxy.rowCount())]
    assert visible == [
        PROBLEM_SECTION_COUNT_FORMAT.format(label=PROBLEM_SECTION_REFERENCE_DIFFERENCES, count=2),
        PROBLEM_SECTION_COUNT_FORMAT.format(label=PROBLEM_SECTION_RUN_RESULTS, count=1),
    ]

    panel._section_buttons[PROBLEM_SECTION_REFERENCE_DIFFERENCES].setChecked(False)
    panel._section_buttons[PROBLEM_SECTION_RUN_RESULTS].setChecked(False)
    assert proxy.rowCount() == 0

    panel._section_buttons[PROBLEM_SECTION_RUN_RESULTS].setChecked(True)
    assert proxy.rowCount() == 1
    assert proxy.data(proxy.index(0, 0)) == PROBLEM_SECTION_COUNT_FORMAT.format(
        label=PROBLEM_SECTION_RUN_RESULTS, count=1
    )


def test_activated_problem_opens_its_file_and_line(teacher_win) -> None:
    panel = teacher_win.bottom_panel
    panel.apply_problems_state(_state())
    panel.select_tab("problems")

    section = panel.problems_proxy.index(0, 0)
    file_group = panel.problems_proxy.index(0, 0, section)
    problem = panel.problems_proxy.index(0, 0, file_group)
    assert problem.isValid()
    source_problem = panel.problems_proxy.mapToSource(problem)
    assert source_problem.isValid()
    source_item = panel.problems_model.item_at(source_problem)
    assert source_item is not None
    assert source_item.line == 12

    opened: list[tuple[str, int]] = []
    panel.location_activated.connect(lambda path, line: opened.append((path, line)))
    panel.problems_tree.activated.emit(problem)

    assert opened == [("src/main.c", 12)]
