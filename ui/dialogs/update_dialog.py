"""Updates (R3-8): says whether a newer ReplSlide exists and opens its page.

ReplSlide does not install updates itself. The check runs when the lecturer asks for it, or at
start if they switched that on."""
from __future__ import annotations

import threading
from typing import Callable, Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QVBoxLayout, QWidget

from domain.updates import UpdateCheckResult
from ui import chrome
from ui.widgets.card_rows import CardRow, IconTile, RowCard
from ui.widgets.controls import Switch
from ui.widgets.dialog_shell import DialogShell

SETTING = "general.check_updates"
ALL_RELEASES = "https://github.com/mutaurwajeremiah-del/replslide/releases"


class UpdateDialog(DialogShell):
    def __init__(self, settings, version: str, open_url: Callable[[str], object], parent: Optional[QWidget] = None) -> None:
        super().__init__("Updates", parent=parent)
        self.checking = True
        self._version = version
        self._page = ""
        self.resize(460, 285)

        top = QHBoxLayout()
        top.setSpacing(14)
        self.tile = IconTile("refresh", self)
        self.tile.setObjectName("stateTile")
        top.addWidget(self.tile, 0, Qt.AlignmentFlag.AlignTop)
        said = QVBoxLayout()
        said.setSpacing(2)
        self.lbl_result = QLabel("Looking for a newer version", self)
        self.lbl_result.setObjectName("pageTitle")
        self.lbl_line = QLabel(f"You have ReplSlide {version}", self)
        self.lbl_line.setObjectName("softText")
        for lbl in (self.lbl_result, self.lbl_line):
            lbl.setWordWrap(True)
            said.addWidget(lbl)
        said.addStretch(1)
        top.addLayout(said, 1)
        self.body.addLayout(top)

        self.notes = QPlainTextEdit(self)
        self.notes.setReadOnly(True)
        self.notes.setAccessibleName("What's new")
        self.notes.setMinimumHeight(130)
        self.body.addWidget(self.notes, 1)
        self.lbl_how = QLabel("Download the new version, close ReplSlide, then start the new one. "
                              "Your projects and settings stay where they are.", self)
        self.lbl_how.setObjectName("softText")
        self.lbl_how.setWordWrap(True)
        self.body.addWidget(self.lbl_how)

        card = RowCard(self)
        row = CardRow("", "Check each time ReplSlide starts",
                      "Asks GitHub for the version number. Sends nothing about you.", card, wrap=True)
        self.chk_auto = Switch(row)
        self.chk_auto.setAccessibleName("Check each time ReplSlide starts")
        self.chk_auto.setChecked(bool(settings.get(SETTING)))
        self.chk_auto.toggled.connect(lambda on: settings.set(SETTING, bool(on)))
        row.row.addWidget(self.chk_auto)
        card.add_row(row)
        self.body.addWidget(card)

        self.btn_news = self.add_button("What's new", "ghostButton")
        self.btn_news.setToolTip("Opens the list of versions in your browser")
        self.btn_news.clicked.connect(lambda: open_url(ALL_RELEASES))
        self.buttons.addStretch(1)
        self.btn_done = self.add_button("Close")
        self.btn_done.clicked.connect(self.reject)
        self.btn_page = self.add_button("Open download page", "primaryButton")
        self.btn_page.clicked.connect(lambda: open_url(self._page))
        self._offer(False)

    def _offer(self, newer: bool) -> None:
        for w in (self.notes, self.lbl_how, self.btn_page):
            w.setVisible(newer)
        self.btn_news.setVisible(not newer)  # the notes are already here
        self.btn_done.setObjectName("ghostButton" if newer else "")
        chrome.repolish((self.btn_done,))

    def show_result(self, res: UpdateCheckResult) -> None:
        self.checking = False
        newer = res.release is not None
        if res.release is not None:
            self._page = res.release.page_url
            self.notes.setPlainText(res.release.notes)
            said, line, icon, tone = f"ReplSlide {res.release.version} is ready", f"You have {self._version}", "download", ""
        elif res.status == "up_to_date":
            said, line, icon, tone = "You have the newest version", f"ReplSlide {self._version}, checked just now", "check", "success"
        else:
            said, line, icon, tone = "Couldn't check just now", res.message, "info", "warning"
        self.lbl_result.setText(said)
        self.lbl_line.setText(line)
        self.tile.setProperty("tone", tone)
        chrome.bind_icon(self.tile, icon, role=tone or "accent", size=18)
        chrome.repolish((self.tile,))
        self._offer(newer)
        self.fit_height()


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
