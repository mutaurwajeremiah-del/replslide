from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtTest import QSignalSpy

from contracts.enums import DiagnosticCategory, Severity
from contracts.view_states import ProblemItem, ProblemsViewState
from ui.models.problems_model import ITEM_ROLE, STYLE_ROLE, ProblemsFilterProxy, ProblemsModel


def item(
    item_id: str,
    file: str,
    category: DiagnosticCategory,
    *,
    message: str = "A problem",
    dismissed: bool = False,
    intentional: bool = False,
    severity: Severity = Severity.ERROR,
) -> ProblemItem:
    return ProblemItem(
        id=item_id,
        category=category,
        message=message,
        why="A short reason.",
        file=file,
        line=7,
        severity=severity,
        dismissed=dismissed,
        intentional=intentional,
    )


def test_groups_items_under_file_rows_and_shows_counts(app) -> None:
    model = ProblemsModel()
    model.update_state(
        ProblemsViewState(
            items=(
                item("e1", "src/main.c", DiagnosticCategory.COMPILER_ERROR),
                item("w1", "src/main.c", DiagnosticCategory.WARNING, severity=Severity.WARNING),
                item("d1", "notes.md", DiagnosticCategory.DIFFERS_FROM_REFERENCE),
            )
        )
    )
    assert model.rowCount() == 2
    first_file = model.index(0, 0)
    assert model.data(first_file, Qt.ItemDataRole.DisplayRole) == "main.c (2)"
    assert model.rowCount(first_file) == 2
    child = model.index(0, 0, first_file)
    assert model.data(child, Qt.ItemDataRole.DisplayRole) == "Error"
    assert model.data(child, ITEM_ROLE).id == "e1"


def test_style_roles_keep_differences_neutral_and_muted_items_muted(app) -> None:
    model = ProblemsModel()
    model.update_state(
        ProblemsViewState(
            items=(
                item("e", "a.c", DiagnosticCategory.COMPILER_ERROR),
                item("w", "b.c", DiagnosticCategory.INCOMPLETE, severity=Severity.INFO),
                item("d", "c.c", DiagnosticCategory.DIFFERS_FROM_REFERENCE, severity=Severity.ERROR),
                item("p", "d.c", DiagnosticCategory.POSSIBLY_OMITTED),
                item("m", "e.c", DiagnosticCategory.WARNING, dismissed=True),
            )
        )
    )
    assert model.data(model.index(0, 0, model.index(0, 0)), STYLE_ROLE) == "error"
    assert model.data(model.index(0, 0, model.index(1, 0)), STYLE_ROLE) == "warning"
    assert model.data(model.index(0, 0, model.index(2, 0)), STYLE_ROLE) == "neutral"
    assert model.data(model.index(0, 0, model.index(3, 0)), STYLE_ROLE) == "neutral"
    assert model.data(model.index(0, 0, model.index(4, 0)), STYLE_ROLE) == "muted"


def test_same_ids_and_tree_emit_data_changed_without_model_reset(app) -> None:
    model = ProblemsModel()
    original = item("one", "src/a.c", DiagnosticCategory.WARNING, message="first")
    model.update_state(ProblemsViewState(items=(original,)))
    reset_spy = QSignalSpy(model.modelReset)
    data_spy = QSignalSpy(model.dataChanged)
    changed = item("one", "src/a.c", DiagnosticCategory.WARNING, message="updated")
    model.update_state(ProblemsViewState(items=(changed,), counts_by_category={DiagnosticCategory.WARNING: 4}))
    assert reset_spy.count() == 0
    assert data_spy.count() >= 1
    child = model.index(0, 0, model.index(0, 0))
    assert model.data(model.index(0, 1, model.index(0, 0))) == "updated"
    assert model.item_at(child).id == "one"


def test_category_and_dismissed_filters_hide_empty_file_groups(app) -> None:
    model = ProblemsModel()
    model.update_state(
        ProblemsViewState(
            items=(
                item("error", "a.c", DiagnosticCategory.COMPILER_ERROR),
                item("warning", "b.py", DiagnosticCategory.WARNING, severity=Severity.WARNING),
                item("dismissed", "c.py", DiagnosticCategory.WARNING, dismissed=True),
            )
        )
    )
    proxy = ProblemsFilterProxy()
    proxy.setSourceModel(model)
    proxy.set_categories({DiagnosticCategory.COMPILER_ERROR})
    assert proxy.rowCount() == 1
    file_index = proxy.index(0, 0)
    assert proxy.data(file_index) == "a.c (1)"
    proxy.set_categories({DiagnosticCategory.WARNING})
    assert proxy.rowCount() == 1
    assert proxy.data(proxy.index(0, 0)) == "b.py (1)"
    proxy.set_show_dismissed(True)
    assert proxy.rowCount() == 2

