"""C5: the Present chip reports five readiness checks without blocking the show."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from application.preflight_service import Display, PreflightFacts, Severity
from contracts.enums import BackendMode
from contracts.view_states import CompilerEnv, EnvironmentViewState, PresentationViewState, PythonEnv
from ui.labels.workflow import (
    READY_PROJECT_FILES_ROW,
    READY_MANY_UNSAVED_FILES,
    READY_PROJECTOR_FOUND_FORMAT,
    READY_PROJECTOR_ROW,
    READY_ROW_READY,
    READY_SLIDES_ROW,
    READY_TO_PRESENT_LABEL,
    READY_TO_PRESENT_MANY_CHECKS,
    READY_TO_PRESENT_ONE_CHECK,
    READY_UNSAVED_FILES_ROW,
)
from ui.widgets.ready_to_present import (
    ReadyToPresentChip,
    ready_to_present_checks,
)


LAPTOP = Display("Laptop", 1920, 1080, 1.5, True)
PROJECTOR = Display("Projector", 1280, 720, 1.0, False)


def _facts(**changes) -> PreflightFacts:
    values = {
        "presentation": PresentationViewState(
            deck_name="lesson.pptx",
            backend_mode=BackendMode.COM_LIVE,
            slide_count=12,
        ),
        "environment": EnvironmentViewState(
            c_compiler=CompilerEnv(found=True, name="gcc", version="13.2"),
            python=PythonEnv(found=True, version="3.12.1"),
        ),
        "displays": (LAPTOP, PROJECTOR),
        "project_languages": frozenset({"c", "python"}),
        "stage_on_external": True,
    }
    values.update(changes)
    return PreflightFacts(**values)


def _checks(facts: PreflightFacts, **changes):
    values = {
        "project_open": True,
        "project_folder_exists": True,
        "project_files_present": True,
        "unsaved_files": 0,
    }
    values.update(changes)
    return {check.id: check for check in ready_to_present_checks(facts, **values)}


def test_each_readiness_row_reports_green_amber_and_red_states() -> None:
    green = _checks(_facts())
    assert len(green) == 5
    assert all(check.severity is Severity.GREEN for check in green.values())
    assert green["projector"].title == READY_PROJECTOR_ROW
    assert READY_PROJECTOR_FOUND_FORMAT.format(
        name=PROJECTOR.name, width=PROJECTOR.width, height=PROJECTOR.height
    ) == green["projector"].detail
    assert green["slides"].title == READY_SLIDES_ROW
    assert green["project_files"].title == READY_PROJECT_FILES_ROW
    assert green["unsaved_files"].title == READY_UNSAVED_FILES_ROW

    assert _checks(_facts(displays=(LAPTOP,)))["projector"].severity is Severity.AMBER
    assert _checks(_facts(displays=()))["projector"].severity is Severity.RED
    assert _checks(_facts(stage_on_external=False))["projector"].severity is Severity.AMBER

    no_deck = _facts(presentation=PresentationViewState())
    assert _checks(no_deck)["slides"].severity is Severity.AMBER
    no_backend = _facts(
        presentation=PresentationViewState(
            deck_name="lesson.pptx", backend_mode=BackendMode.NONE
        )
    )
    assert _checks(no_backend)["slides"].severity is Severity.RED

    no_compiler = _facts(
        environment=EnvironmentViewState(python=PythonEnv(found=True, version="3.12.1"))
    )
    assert _checks(no_compiler)["compiler"].severity is Severity.RED
    assert _checks(_facts(project_languages=frozenset()))["compiler"].severity is Severity.GREEN

    assert _checks(_facts(), project_open=False)["project_files"].severity is Severity.RED
    assert _checks(_facts(), project_folder_exists=False)["project_files"].severity is Severity.RED
    assert _checks(_facts(), project_files_present=False)["project_files"].severity is Severity.AMBER
    assert _checks(_facts(), unsaved_files=1)["unsaved_files"].severity is Severity.AMBER
    assert READY_MANY_UNSAVED_FILES.format(count=2) == _checks(
        _facts(), unsaved_files=2
    )["unsaved_files"].detail


def test_chip_text_counts_non_green_rows(app) -> None:
    checks = list(ready_to_present_checks(
        _facts(),
        project_open=True,
        project_folder_exists=True,
        project_files_present=True,
        unsaved_files=0,
    ))
    host = QWidget()
    chip = ReadyToPresentChip(host, lambda: checks)
    assert chip.text() == READY_TO_PRESENT_LABEL

    checks[0] = replace(checks[0], severity=Severity.AMBER)
    chip.refresh()
    assert chip.text() == READY_TO_PRESENT_ONE_CHECK

    checks[1] = replace(checks[1], severity=Severity.RED)
    chip.refresh()
    assert chip.text() == READY_TO_PRESENT_MANY_CHECKS.format(count=2)
    host.close()


def test_click_shows_a_modeless_checklist_and_leaves_present_enabled(app) -> None:
    checks = ready_to_present_checks(
        _facts(),
        project_open=True,
        project_folder_exists=True,
        project_files_present=True,
        unsaved_files=0,
    )
    host = QWidget()
    present = QPushButton("Present", host)
    chip = ReadyToPresentChip(host, lambda: checks)
    host.show()
    present.setEnabled(True)

    chip.click()
    QApplication.processEvents()

    assert chip._dialog is not None
    assert not chip._dialog.isModal()
    assert len(chip._dialog.rows) == 5
    assert present.isEnabled()
    status = next(
        label
        for label in chip._dialog.rows["projector"].findChildren(QLabel)
        if label.objectName() == "chipSuccess"
    )
    assert status.text() == READY_ROW_READY
    host.close()


def test_main_window_places_the_chip_beside_present(teacher_win) -> None:
    window = teacher_win
    layout = window.command_row.layout()

    chip_index = layout.indexOf(window.ready_to_present_chip)
    present_index = layout.indexOf(window.btn_present)
    assert chip_index + 1 == present_index
    assert len(window.ready_to_present_chip.results) == 5
    assert window.btn_present.isEnabled() == window.stage.btn_start_end.isEnabled()
