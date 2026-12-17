"""C1: Problems in the status bar use plain words and open the Problems panel."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from contracts.enums import DiagnosticCategory, Severity
from contracts.view_states import ProblemItem, ProblemsViewState
from ui.labels.workflow import (
    STATUS_COUNT_FORMAT,
    STATUS_ERROR,
    STATUS_ERRORS,
    STATUS_GROUP_SEPARATOR,
    STATUS_NO_PROBLEMS,
    STATUS_PART_SEPARATOR,
    STATUS_REFERENCE_DIFFERENCES,
    STATUS_TOOLTIP_TEMPLATE,
    STATUS_WARNING,
    STATUS_WARNINGS,
)


def _state(*categories: DiagnosticCategory) -> ProblemsViewState:
    counts = {category: 0 for category in DiagnosticCategory}
    items = []
    for number, category in enumerate(categories, start=1):
        counts[category] += 1
        items.append(
            ProblemItem(
                id=f"status-{number}",
                category=category,
                message="Status summary test item",
                file="src/main.c",
                line=number,
                col=1,
                severity=(
                    Severity.ERROR
                    if category == DiagnosticCategory.COMPILER_ERROR
                    else Severity.WARNING
                ),
            )
        )
    return ProblemsViewState(items=tuple(items), counts_by_category=counts)


def _count(count: int, label: str) -> str:
    return STATUS_COUNT_FORMAT.format(count=count, label=label)


def test_plain_status_for_empty_warning_and_mixed_compiler_counts(teacher_win) -> None:
    w = teacher_win

    w._on_problems_state(_state())
    assert w.btn_problems.text() == STATUS_NO_PROBLEMS
    assert w.btn_problems.toolTip() == STATUS_TOOLTIP_TEMPLATE.format(
        errors=0, warnings=0, reference_differences=0, other=0
    )

    w._on_problems_state(_state(DiagnosticCategory.WARNING))
    assert w.btn_problems.text() == _count(1, STATUS_WARNING)

    w._on_problems_state(
        _state(
            DiagnosticCategory.COMPILER_ERROR,
            DiagnosticCategory.COMPILER_ERROR,
            DiagnosticCategory.WARNING,
        )
    )
    assert w.btn_problems.text() == STATUS_PART_SEPARATOR.join(
        (_count(2, STATUS_ERRORS), _count(1, STATUS_WARNING))
    )


def test_reference_differences_are_separated_and_tooltip_is_complete(teacher_win) -> None:
    w = teacher_win
    w._on_problems_state(
        _state(
            DiagnosticCategory.WARNING,
            DiagnosticCategory.DIFFERS_FROM_REFERENCE,
            DiagnosticCategory.POSSIBLY_OMITTED,
        )
    )

    assert w.btn_problems.text() == (
        STATUS_PART_SEPARATOR.join((_count(0, STATUS_ERRORS), _count(1, STATUS_WARNING)))
        + STATUS_GROUP_SEPARATOR
        + _count(2, STATUS_REFERENCE_DIFFERENCES)
    )
    assert w.btn_problems.toolTip() == STATUS_TOOLTIP_TEMPLATE.format(
        errors=0, warnings=1, reference_differences=2, other=0
    )


def test_plural_counts_are_clear_for_each_problem_group(teacher_win) -> None:
    w = teacher_win
    w._on_problems_state(
        _state(
            DiagnosticCategory.COMPILER_ERROR,
            DiagnosticCategory.COMPILER_ERROR,
            DiagnosticCategory.COMPILER_ERROR,
            DiagnosticCategory.WARNING,
            DiagnosticCategory.WARNING,
            DiagnosticCategory.DIFFERS_FROM_REFERENCE,
            DiagnosticCategory.DIFFERS_FROM_REFERENCE,
            DiagnosticCategory.DIFFERS_FROM_REFERENCE,
            DiagnosticCategory.POSSIBLY_OMITTED,
        )
    )

    compiler = STATUS_PART_SEPARATOR.join((_count(3, STATUS_ERRORS), _count(2, STATUS_WARNINGS)))
    assert w.btn_problems.text() == compiler + STATUS_GROUP_SEPARATOR + _count(
        4, STATUS_REFERENCE_DIFFERENCES
    )


def test_clicking_status_summary_opens_problems(teacher_win) -> None:
    w = teacher_win
    w._on_problems_state(_state())

    w.btn_problems.click()

    assert w.bottom_panel.tabs.currentIndex() == 2
