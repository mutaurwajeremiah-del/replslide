"""Presenter Rehearsal & AV Preflight dialog (P1-4). Logic: application/preflight_service.py."""
from __future__ import annotations

from typing import Callable, Iterator, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from application.preflight_service import CheckResult, Severity, overall

_CHIP = {Severity.GREEN: ("chipSuccess", "Ready"), Severity.AMBER: ("chipWarning", "Check"), Severity.RED: ("chipError", "Fix")}
_OVERALL = {
    Severity.GREEN: "All clear. You're ready to teach.",
    Severity.AMBER: "Ready, with a few things worth a look.",
    Severity.RED: "Fix the red items before class.",
}


def _chip(parent: QWidget, sev: Severity) -> QLabel:
    from ui import chrome

    kind, text = _CHIP[sev]
    return chrome.chip(parent, text, kind)


class _CheckCard(QFrame):
    """Green / amber / red card with a fix-it line and an optional Fix button."""

    def __init__(self, result: CheckResult, run_command: Optional[Callable[[str], object]], parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("cardSurface")
        self.result = result
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(4)
        top = QHBoxLayout()
        self.chip = _chip(self, result.severity)
        top.addWidget(self.chip)
        title = QLabel(result.title, self)
        title.setObjectName("sectionTitle")
        top.addWidget(title, 1)
        self.btn_fix: Optional[QPushButton] = None
        if result.fix_command and result.severity is not Severity.GREEN and run_command is not None:
            self.btn_fix = QPushButton("Fix…", self)
            self.btn_fix.setObjectName("ghostButton")
            self.btn_fix.clicked.connect(lambda: run_command(result.fix_command))
            top.addWidget(self.btn_fix)
        lay.addLayout(top)
        detail = QLabel(result.detail, self)
        detail.setWordWrap(True)
        lay.addWidget(detail)
        if result.fix and result.severity is not Severity.GREEN:
            fix = QLabel(result.fix, self)
            fix.setObjectName("captionLabel")
            fix.setWordWrap(True)
            lay.addWidget(fix)


class PreflightDialog(QDialog):
    def __init__(
        self,
        parent: QWidget,
        run_checks: Callable[[], Iterator[CheckResult]],
        *,
        run_command: Optional[Callable[[str], object]] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Rehearsal and Preflight")
        self.resize(680, 620)
        self._run_checks = run_checks
        self._run_command = run_command
        self.results: list[CheckResult] = []
        self._closed = False  # closed while checks were still running

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)

        banner = QFrame(self)
        banner.setObjectName("bannerInfo")
        hl = QVBoxLayout(banner)
        hl.setContentsMargins(12, 8, 12, 8)
        self.lbl_summary = QLabel("A two-minute check of your deck, displays, timer and toolchain.", banner)
        self.lbl_summary.setWordWrap(True)
        hl.addWidget(self.lbl_summary)
        lay.addWidget(banner)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.body = QWidget(self.scroll)
        self.cards = QVBoxLayout(self.body)
        self.cards.setContentsMargins(0, 0, 0, 0)
        self.cards.setSpacing(8)
        self.cards.addStretch(1)
        self.scroll.setWidget(self.body)
        lay.addWidget(self.scroll, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.btn_run = QPushButton("Run Checks", self)
        self.btn_run.setObjectName("primaryButton")
        self.btn_run.clicked.connect(self.run)
        footer.addWidget(self.btn_run)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.reject)
        footer.addWidget(btns)
        lay.addLayout(footer)

    def _clear(self) -> None:
        while self.cards.count() > 1:
            item = self.cards.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def run(self) -> list[CheckResult]:
        self._clear()
        self.results = []
        self._closed = False
        self.btn_run.setEnabled(False)
        self.lbl_summary.setText("Checking…")
        checks = self._run_checks()
        try:
            for result in checks:
                self.results.append(result)
                self.cards.insertWidget(self.cards.count() - 1, _CheckCard(result, self._run_command, self.body))
                QApplication.processEvents()
                if self._closed:
                    break  # the lecturer closed the dialog: stop checking
        finally:
            close = getattr(checks, "close", None)
            if callable(close):
                close()  # end a half-run generator now (restores the slide it was stepping)
            self.btn_run.setEnabled(True)
            self.btn_run.setText("Run Again")
        if self._closed:
            return self.results
        sev = overall(self.results)
        counts = {s: sum(r.severity is s for r in self.results) for s in Severity}
        self.lbl_summary.setText(
            f"{_OVERALL[sev]}  ({counts[Severity.GREEN]} ready · {counts[Severity.AMBER]} to check · {counts[Severity.RED]} to fix)"
        )
        return self.results

    def done(self, r: int) -> None:  # noqa: D401 - QDialog API
        self._closed = True
        super().done(r)

    def card_widgets(self) -> list[_CheckCard]:
        return [self.cards.itemAt(i).widget() for i in range(self.cards.count() - 1)]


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
