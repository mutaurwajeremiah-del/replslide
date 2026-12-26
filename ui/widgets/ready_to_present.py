"""Compact, non-blocking readiness summary next to the Present button."""
from __future__ import annotations

import logging
from typing import Callable, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QToolButton, QWidget

from application.preflight_service import (
    CheckResult,
    PreflightFacts,
    Severity,
    check_deck,
    check_toolchain,
)
from contracts.view_states import (
    EditorViewState,
    EnvironmentViewState,
    PresentationViewState,
    ProjectViewState,
)
from ui.dialogs.preflight_dialog import CheckRow, qt_displays
from ui.labels.workflow import (
    READY_COMPILER_ROW,
    READY_MANY_UNSAVED_FILES,
    READY_NO_COMPILER_NEEDED,
    READY_NO_UNSAVED_FILES,
    READY_ONE_UNSAVED_FILE,
    READY_PROJECT_FILES_PRESENT,
    READY_PROJECT_FOLDER_EMPTY,
    READY_PROJECT_FOLDER_MISSING,
    READY_PROJECT_NO_FOLDER,
    READY_PROJECT_FILES_ROW,
    READY_PROJECTOR_FOUND_FORMAT,
    READY_PROJECTOR_NONE,
    READY_PROJECTOR_NOT_FOUND_FORMAT,
    READY_PROJECTOR_NOT_SELECTED_FORMAT,
    READY_PROJECTOR_ROW,
    READY_PRESENT_NOW,
    READY_SLIDES_ROW,
    READY_TO_PRESENT_ACCESSIBLE_NAME,
    READY_TO_PRESENT_ALL_READY,
    READY_TO_PRESENT_DIALOG_HINT,
    READY_TO_PRESENT_DIALOG_TITLE,
    READY_TO_PRESENT_LABEL,
    READY_TO_PRESENT_MANY_CHECKS,
    READY_TO_PRESENT_ONE_CHECK,
    READY_TO_PRESENT_TOOLTIP,
    READY_UNSAVED_FILES_ROW,
    READY_CLOSE,
)
from ui.widgets.card_rows import RowCard
from ui.widgets.dialog_shell import DialogShell

logger = logging.getLogger(__name__)


def ready_to_present_checks(
    facts: PreflightFacts,
    *,
    project_open: bool,
    project_folder_exists: bool,
    project_files_present: bool,
    unsaved_files: int,
) -> tuple[CheckResult, ...]:
    """Summarise five quick readiness checks without stepping through the presentation."""
    if not facts.displays:
        projector = CheckResult(
            "projector", READY_PROJECTOR_ROW, Severity.RED, READY_PROJECTOR_NONE
        )
    else:
        external = next((display for display in facts.displays if not display.is_primary), None)
        if external is None:
            primary = next(
                (display for display in facts.displays if display.is_primary), facts.displays[0]
            )
            projector = CheckResult(
                "projector",
                READY_PROJECTOR_ROW,
                Severity.AMBER,
                READY_PROJECTOR_NOT_FOUND_FORMAT.format(
                    name=primary.name, width=primary.width, height=primary.height
                ),
            )
        elif facts.stage_on_external:
            projector = CheckResult(
                "projector",
                READY_PROJECTOR_ROW,
                Severity.GREEN,
                READY_PROJECTOR_FOUND_FORMAT.format(
                    name=external.name, width=external.width, height=external.height
                ),
            )
        else:
            projector = CheckResult(
                "projector",
                READY_PROJECTOR_ROW,
                Severity.AMBER,
                READY_PROJECTOR_NOT_SELECTED_FORMAT.format(
                    name=external.name, width=external.width, height=external.height
                ),
            )

    deck_result = check_deck(facts)
    slides = CheckResult(
        "slides",
        READY_SLIDES_ROW,
        deck_result.severity,
        deck_result.detail,
        deck_result.fix,
        deck_result.fix_command,
    )
    toolchain_result = check_toolchain(facts)
    toolchain_detail = (
        READY_NO_COMPILER_NEEDED
        if not facts.project_languages
        else toolchain_result.detail
    )
    compiler = CheckResult(
        "compiler",
        READY_COMPILER_ROW,
        toolchain_result.severity,
        toolchain_detail,
        toolchain_result.fix,
        toolchain_result.fix_command,
    )

    if not project_open:
        project_files = CheckResult(
            "project_files", READY_PROJECT_FILES_ROW, Severity.RED, READY_PROJECT_NO_FOLDER
        )
    elif not project_folder_exists:
        project_files = CheckResult(
            "project_files", READY_PROJECT_FILES_ROW, Severity.RED, READY_PROJECT_FOLDER_MISSING
        )
    elif project_files_present:
        project_files = CheckResult(
            "project_files", READY_PROJECT_FILES_ROW, Severity.GREEN, READY_PROJECT_FILES_PRESENT
        )
    else:
        project_files = CheckResult(
            "project_files", READY_PROJECT_FILES_ROW, Severity.AMBER, READY_PROJECT_FOLDER_EMPTY
        )

    dirty_count = max(0, int(unsaved_files))
    if dirty_count == 0:
        unsaved = CheckResult(
            "unsaved_files", READY_UNSAVED_FILES_ROW, Severity.GREEN, READY_NO_UNSAVED_FILES
        )
    else:
        detail = (
            READY_ONE_UNSAVED_FILE
            if dirty_count == 1
            else READY_MANY_UNSAVED_FILES.format(count=dirty_count)
        )
        unsaved = CheckResult(
            "unsaved_files", READY_UNSAVED_FILES_ROW, Severity.AMBER, detail
        )

    return projector, slides, compiler, project_files, unsaved


def checks_for_controller(controller, unsaved_files: int) -> tuple[CheckResult, ...]:
    """Build cheap current facts using the shared preflight checks, without stepping slides."""
    display_facts = tuple(qt_displays())
    languages = {
        {"C": "c", "C++": "c++", "Python": "python"}.get(
            spec.language, spec.language.lower()
        )
        for spec in controller.runnable_project_files()
    }
    facts = PreflightFacts(
        presentation=controller.presentation.view_state(),
        environment=controller.environment_view(),
        displays=display_facts,
        project_languages=frozenset(languages),
        stage_on_external=bool(controller.settings.get("display.stage_on_external")),
    )
    root = controller.projects.root
    project_open = root is not None
    project_folder_exists = bool(root and root.is_dir())
    try:
        project_files_present = bool(project_folder_exists and any(root.iterdir()))
    except OSError:
        project_files_present = False
    return ready_to_present_checks(
        facts,
        project_open=project_open,
        project_folder_exists=project_folder_exists,
        project_files_present=project_files_present,
        unsaved_files=unsaved_files,
    )


class ReadyToPresentDialog(DialogShell):
    """Small modeless list of the current presentation checks."""

    present_requested = Signal()

    def __init__(self, parent: QWidget, results: Sequence[CheckResult], *, can_present: bool = True) -> None:
        pending = any(result.severity is not Severity.GREEN for result in results)
        super().__init__(READY_TO_PRESENT_DIALOG_TITLE,
                         READY_TO_PRESENT_DIALOG_HINT if pending else READY_TO_PRESENT_ALL_READY, parent=parent)
        self.setModal(False)
        self.setMinimumWidth(420)
        self.resize(420, 300)
        self.rows: dict[str, CheckRow] = {}
        card = RowCard(self)
        for result in results:
            self.rows[result.id] = row = CheckRow(result, card)
            card.add_row(row)
        self.body.addWidget(card)
        self.body.addStretch(1)
        self.buttons.addStretch(1)
        self.add_button(READY_CLOSE, "ghostButton").clicked.connect(self.close)
        self.btn_present = self.add_button(READY_PRESENT_NOW, "primaryButton")
        self.btn_present.setEnabled(can_present)
        self.btn_present.clicked.connect(self._present)
        self.fit_height()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.fit_height()  # the lettering is known now

    def _present(self) -> None:
        self.close()
        self.present_requested.emit()


class ReadyToPresentChip(QToolButton):
    """Clickable status button that never changes the Present button's enablement."""

    present_requested = Signal()

    def __init__(
        self,
        parent: QWidget,
        results_provider: Callable[[], Sequence[CheckResult]] | None = None,
        *,
        controller=None,
    ) -> None:
        super().__init__(parent)
        if results_provider is None and controller is None:
            raise ValueError("a readiness results provider or controller is required")
        self.can_present: Callable[[], bool] = lambda: True
        self._unsaved_files = 0
        self._presentation_key: tuple[object, ...] | None = None
        self._results_provider = results_provider or (
            lambda: checks_for_controller(controller, self._unsaved_files)
        )
        self._dialog: ReadyToPresentDialog | None = None
        self.results: tuple[CheckResult, ...] = ()
        self.setObjectName("readyChip")
        self.setFixedHeight(22)
        self.setMaximumWidth(190)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(READY_TO_PRESENT_ACCESSIBLE_NAME)
        self.setToolTip(READY_TO_PRESENT_TOOLTIP)
        self.clicked.connect(self._show_checks)
        if controller is not None:
            controller.bus.subscribe(ProjectViewState, self._on_project_state)
            controller.bus.subscribe(EditorViewState, self._on_editor_state)
            controller.bus.subscribe(PresentationViewState, self._on_presentation_state)
            controller.bus.subscribe(EnvironmentViewState, self._on_environment_state)
        self.refresh()

    def _on_project_state(self, state: ProjectViewState) -> None:
        self._unsaved_files = state.dirty_count
        self.refresh()

    def _on_editor_state(self, state: EditorViewState) -> None:
        dirty_count = sum(1 for open_file in state.open_files if open_file.dirty)
        if dirty_count != self._unsaved_files:
            self._unsaved_files = dirty_count
            self.refresh()

    def _on_presentation_state(self, state: PresentationViewState) -> None:
        key = (state.deck_name, state.backend_mode, state.session_state, state.slide_count)
        if key != self._presentation_key:
            self._presentation_key = key
            self.refresh()

    def _on_environment_state(self, _state: EnvironmentViewState) -> None:
        self.refresh()

    def refresh(self) -> None:
        try:
            self.results = tuple(self._results_provider())
        except Exception:
            logger.exception("Could not refresh the ready-to-present checks")
            return
        pending = [result for result in self.results if result.severity is not Severity.GREEN]
        if not pending:
            self.setText(READY_TO_PRESENT_LABEL)
        elif len(pending) == 1:
            self.setText(READY_TO_PRESENT_ONE_CHECK)
        else:
            self.setText(READY_TO_PRESENT_MANY_CHECKS.format(count=len(pending)))

    def _show_checks(self) -> None:
        self.refresh()
        if self._dialog is not None and self._dialog.isVisible():
            self._dialog.close()
            self._dialog.deleteLater()
        dialog = ReadyToPresentDialog(self.window(), self.results, can_present=self.can_present())
        dialog.present_requested.connect(self.present_requested)
        self._dialog = dialog
        dialog.finished.connect(lambda _result: self._clear_dialog(dialog))
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dialog.show()

    def _clear_dialog(self, dialog: ReadyToPresentDialog) -> None:
        if self._dialog is dialog:
            self._dialog = None
