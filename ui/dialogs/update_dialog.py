"""Check for Updates (R3-8): says whether a newer ReplSlide exists and opens its page.

ReplSlide does not install updates itself. The check runs when the lecturer asks for it, or at
start if they switched that on."""
from __future__ import annotations

import threading
from typing import Callable, Optional

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from domain.updates import UpdateCheckResult

SETTING = "general.check_updates"


class UpdateDialog(QDialog):
    def __init__(self, settings, version: str, open_url: Callable[[str], object], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.checking = True
        self._page = ""
        self.setWindowTitle("Check for Updates")
        self.resize(520, 380)
        lay = QVBoxLayout(self)
        self.lbl_result = QLabel(f"You have ReplSlide {version}. Checking for a newer version…", self)
        self.lbl_result.setObjectName("sectionTitle")
        self.lbl_result.setWordWrap(True)
        lay.addWidget(self.lbl_result)
        self.notes = QPlainTextEdit(self)
        self.notes.setReadOnly(True)
        self.notes.setAccessibleName("What is new")
        self.notes.setVisible(False)
        lay.addWidget(self.notes, 1)
        self.lbl_how = QLabel("Download the new version, close ReplSlide, then start the new one. "
                              "Your projects and settings stay where they are.", self)
        self.lbl_how.setWordWrap(True)
        self.lbl_how.setVisible(False)
        lay.addWidget(self.lbl_how)
        lay.addStretch(0)
        self.chk_auto = QCheckBox("Check when ReplSlide starts", self)
        self.chk_auto.setChecked(bool(settings.get(SETTING)))
        self.chk_auto.toggled.connect(lambda on: settings.set(SETTING, bool(on)))
        lay.addWidget(self.chk_auto)
        note = QLabel("The check asks GitHub for the newest version number. It sends nothing about you or your work.", self)
        note.setObjectName("captionLabel")
        note.setWordWrap(True)
        lay.addWidget(note)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_page = QPushButton("Open download page", self)
        self.btn_page.setObjectName("primaryButton")
        self.btn_page.setVisible(False)
        self.btn_page.clicked.connect(lambda: open_url(self._page))
        row.addWidget(self.btn_page)
        close = QPushButton("Close", self)
        close.clicked.connect(self.reject)
        row.addWidget(close)
        lay.addLayout(row)

    def show_result(self, res: UpdateCheckResult) -> None:
        self.checking = False
        self.lbl_result.setText(res.message)
        newer = res.release is not None
        if res.release is not None:
            self._page = res.release.page_url
            self.notes.setPlainText(res.release.notes)
        for w in (self.notes, self.lbl_how, self.btn_page):
            w.setVisible(newer)


class MainWindowUpdates:
    """Thin glue: the menu command and the optional check at start."""

    def __init__(self, window) -> None:
        self.w = window
        self.c = window.controller
        self.dialog: Optional[UpdateDialog] = None
        self.exec_dialogs = True
        self.open_url: Callable[[str], object] = lambda url: QDesktopServices.openUrl(QUrl(url))

    def _check(self, done: Callable[[UpdateCheckResult], None]) -> None:
        def work() -> None:
            res = self.c.updates.check_for_updates()
            self.c._gui_dispatch(lambda: done(res))

        threading.Thread(target=work, name="pw-update-check", daemon=True).start()

    def show(self) -> None:
        self.close()
        dlg = self.dialog = UpdateDialog(self.c.settings, self.c.updates.current_version, lambda u: self.open_url(u), self.w)
        # A slow answer may arrive after the window was closed.
        self._check(lambda res: dlg.show_result(res) if dlg is self.dialog else None)
        if self.exec_dialogs:
            dlg.exec()
            self.close()

    def close(self) -> None:
        if self.dialog is not None:
            self.dialog.close()
            self.dialog.deleteLater()
            self.dialog = None

    def check_at_start(self) -> None:
        if not self.c.settings.get(SETTING):
            return

        def tell(res: UpdateCheckResult) -> None:
            if res.release is not None and not getattr(self.w, "_show_was_running", False):
                self.w.toast.show_toast(f"{res.message} See Help → Check for updates.")

        self._check(tell)
