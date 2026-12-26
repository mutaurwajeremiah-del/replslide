"""Presenter Rehearsal & AV Preflight dialog (P1-4). Logic: application/preflight_service.py."""
from __future__ import annotations

from typing import Callable, Iterator, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFrame, QPushButton, QScrollArea, QWidget

from application.preflight_service import CheckResult, Severity
from ui import chrome
from ui.widgets.card_rows import CardRow, RowCard
from ui.widgets.dialog_shell import DialogShell

_CHIP = {Severity.GREEN: ("chipSuccess", "Ready"), Severity.AMBER: ("chipWarning", "Check"), Severity.RED: ("chipError", "Fix")}
_ICONS = {
    "powerpoint": "presentation", "deck": "layers", "slides": "layers", "displays": "monitor", "projector": "monitor",
    "scaling": "maximize", "steps": "skip-forward", "timer": "timer", "escape": "keyboard", "toolchain": "cpu",
    "compiler": "cpu", "unplug": "external-link", "project_files": "folder-open", "unsaved_files": "save",
}
_FIXES = {
    "file.attach_presentation": "Attach slides", "tools.machine_readiness": "Check this PC",
    "view.projector_preset": "Larger text", "present.start": "Start show", "file.settings": "Settings",
    "run.select_toolchain": "Choose compiler",
}


def _summary(results: list[CheckResult]) -> str:
    ready, check, fix = (sum(r.severity is s for r in results) for s in Severity)
    if not check and not fix:
        return "Everything is ready."
    parts = [f"{ready} thing{' is' if ready == 1 else 's are'} ready."] if ready else []
    if check:
        parts.append(f"{check} need{'s' if check == 1 else ''} a look.")
    if fix:
        parts.append(f"{fix} must be fixed.")
    return " ".join(parts)


class CheckRow(CardRow):
    """One check: what was looked at, what was found and what to do about it."""

    def __init__(self, result: CheckResult, parent: QWidget,
                 run_command: Optional[Callable[[str], object]] = None) -> None:
        kind, text = _CHIP[result.severity]
        tone = {"chipSuccess": "success", "chipWarning": "warning", "chipError": "error"}[kind]
        fine = result.severity is Severity.GREEN
        line = result.detail if fine or not result.fix else f"{result.detail} {result.fix}"
        super().__init__(_ICONS.get(result.id, "info"), result.title, line, parent, tone=tone, wrap=True)
        self.result = result
        self.btn_fix: Optional[QPushButton] = None
        if result.fix_command and not fine and run_command is not None:
            self.btn_fix = QPushButton(_FIXES.get(result.fix_command, "Fix"), self)
            self.btn_fix.setAutoDefault(False)
            self.btn_fix.setAccessibleName(f"{self.btn_fix.text()}: {result.title}")
            self.btn_fix.clicked.connect(lambda: run_command(result.fix_command))
            self.row.addWidget(self.btn_fix)
        self.chip = chrome.chip(self, text, kind)
        self.chip.setAccessibleName(f"{result.title}: {text}")
        self.row.addWidget(self.chip)


class PreflightDialog(DialogShell):
    def __init__(
        self,
        parent: QWidget,
        run_checks: Callable[[], Iterator[CheckResult]],
        *,
        run_command: Optional[Callable[[str], object]] = None,
    ) -> None:
        super().__init__("Rehearsal check", "A look at your slides, screens, timer and compiler before class.", parent=parent)
        self.setMinimumWidth(520)
        self.resize(600, 444)
        self._run_checks = run_checks
        self._run_command = run_command
        self.results: list[CheckResult] = []
        self._closed = False  # closed while checks were still running
        self.lbl_summary = self.lbl_purpose
        self._cards: list[CheckRow] = []

        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("bareScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.scroll.setAccessibleName("What was checked")
        self.card = RowCard(self.scroll)
        self.scroll.setWidget(self.card)
        self.card.setAutoFillBackground(False)  # setWidget turns it on, which squares the corners
        self.card.setVisible(False)
        self.body.addWidget(self.scroll, 1)

        self.buttons.addStretch(1)
        self.add_button("Close", "ghostButton").clicked.connect(self.reject)
        self.btn_run = self.add_button("Check", "primaryButton")
        self.btn_run.clicked.connect(self.run)

    def _clear(self) -> None:
        for card in self._cards:
            card.hide()
            card.setParent(None)
            card.deleteLater()
        self._cards = []

    def _fit(self) -> None:
        """As tall as the list needs, if the screen has room; the rest scrolls."""
        self.card.layout().activate()
        wanted = self.card.layout().totalHeightForWidth(self.scroll.viewport().width())
        room = self.screen().availableGeometry().height() - 190  # the rest of the window, and some air
        self.scroll.setMinimumHeight(min(max(200, room), wanted))
        self.fit_height()

    def run(self) -> list[CheckResult]:
        self._clear()
        self.results = []
        self._closed = False
        self.btn_run.setEnabled(False)
        self.lbl_summary.setText("Checking…")
        self.card.setVisible(True)
        checks = self._run_checks()
        try:
            for result in checks:
                self.results.append(result)
                row = CheckRow(result, self.card, self._run_command)
                self._cards.append(row)
                self.card.add_row(row)
                self._fit()
                QApplication.processEvents()
                if self._closed:
                    break  # the lecturer closed the dialog: stop checking
        finally:
            close = getattr(checks, "close", None)
            if callable(close):
                close()  # end a half-run generator now (restores the slide it was stepping)
            self.btn_run.setEnabled(True)
            self.btn_run.setText("Check again")
        if self._closed:
            return self.results
        self.lbl_summary.setText(_summary(self.results))
        return self.results

    def done(self, r: int) -> None:  # noqa: D401 - QDialog API
        self._closed = True
        super().done(r)

    def card_widgets(self) -> list[CheckRow]:
        return list(self._cards)


def qt_displays():
    from PySide6.QtGui import QGuiApplication

    from application.preflight_service import Display
    from application.projector_names import output_name
    from ui.display_outputs import screen_output_names

    names = screen_output_names()
    primary = QGuiApplication.primaryScreen()
    out = []
    for scr in QGuiApplication.screens():
        g = scr.geometry()
        dpr = float(scr.devicePixelRatio())
        out.append(Display(output_name(names, scr.name()), int(g.width() * dpr), int(g.height() * dpr), dpr, scr is primary))
    return out


def open_preflight(window, *, displays: Optional[Callable[[], list]] = None, exec_dialog: bool = True) -> PreflightDialog:
    """Build the dialog for MainWindow (thin wiring kept out of main_window.py)."""
    from application.preflight_service import run_preflight, step_through_presentation

    ctrl = window.controller

    def _checks():
        diag = getattr(ctrl, "diagnose_powerpoint", None)  # P1-7, when merged
        pp_check = None
        if callable(diag):
            try:
                from application.preflight_service import CheckResult, Severity

                d = diag()
                title = str(getattr(d, "title", "") or "PowerPoint")
                pp_check = CheckResult("powerpoint", title, Severity(d.severity.value), d.detail, d.fix)
            except Exception:
                pp_check = None
        facts = ctrl.preflight_facts((displays or qt_displays)(), powerpoint_check=pp_check)
        return run_preflight(facts, step_through=lambda: step_through_presentation(ctrl.presentation))

    dlg = PreflightDialog(window, _checks, run_command=window.execute_command)
    if exec_dialog:
        dlg.show()
        dlg.run()
        if dlg.isVisible():  # not closed while the checks ran
            dlg.exec()
    return dlg
