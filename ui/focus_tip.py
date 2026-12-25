"""Focus Assist lecture tip banner (P4-33). Shown once, the first time a show or Stage Mode starts."""
from __future__ import annotations

import platform
import sys
from typing import Callable, Optional

from PySide6.QtCore import QEvent, QObject, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from application.focus_tip import SETTING, settings_uri, should_show, tip_text


class FocusTipBanner(QFrame):
    def __init__(self, parent: QWidget, *, plat: str = sys.platform, version: str = "",
                 open_url: Callable[[str], bool] = lambda u: QDesktopServices.openUrl(QUrl(u))) -> None:
        super().__init__(parent)
        self.setObjectName("bannerInfo")
        self.setAutoFillBackground(True)
        self._open_url = open_url
        self.uri = settings_uri(plat, version or (platform.version() if plat.startswith("win") else ""))
        lay = QHBoxLayout(self)
        self.lbl = QLabel(tip_text(plat), self)
        self.lbl.setWordWrap(True)
        lay.addWidget(self.lbl, 1)
        self.btn_open = QPushButton("Open Notification Settings", self)
        self.btn_open.setObjectName("primaryButton")
        self.btn_open.setVisible(self.uri is not None)
        self.btn_open.clicked.connect(self._open)
        lay.addWidget(self.btn_open)
        self.btn_ok = QPushButton("Got It", self)
        self.btn_ok.clicked.connect(self.hide)
        lay.addWidget(self.btn_ok)
        self.setAccessibleName("Tip: silence notifications before presenting")
        self.hide()

    def _open(self) -> None:
        if self.uri:
            self._open_url(self.uri)
        self.hide()

    def show_tip(self) -> None:
        """Show centred near the top of the window this banner belongs to."""
        p = self.parentWidget()
        if p is None:
            return
        if not getattr(self, "_watching", False):
            p.installEventFilter(self)  # follow the window when it is resized
            self._watching = True
        self._place()
        self.show()
        self.raise_()

    def _place(self) -> None:
        p = self.parentWidget()
        if p is None:
            return
        w = min(760, p.width() - 40)
        self.setFixedWidth(max(320, min(w, max(1, p.width()))))
        self.adjustSize()
        self.move(max(0, (p.width() - self.width()) // 2), 48)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if obj is self.parentWidget() and event.type() == QEvent.Type.Resize and self.isVisible():
            self._place()
        return super().eventFilter(obj, event)


class MainWindowFocusTip:
    def __init__(self, window, *, safe_mode: bool = False) -> None:
        self.w = window
        self.safe_mode = safe_mode
        self.banner = FocusTipBanner(window)
        self._hosted: dict[int, FocusTipBanner] = {}

    def _banner_for(self, host: Optional[QWidget]) -> FocusTipBanner:
        """One banner per window, created as that window's child. Never attaches to StageModeWindow."""
        smw = getattr(self.w, "stage_mode_window", None)
        if host is smw and smw is not None:
            pres = getattr(getattr(self.w, "presenter", None), "view", None)
            host = pres if (pres is not None and pres.isVisible()) else self.w
        if host is None or host is self.w:
            return self.banner
        b = self._hosted.get(id(host))
        if b is None:
            b = FocusTipBanner(host)
            b._open_url = self.banner._open_url
            self._hosted[id(host)] = b
            host.destroyed.connect(lambda *_a, k=id(host): self._hosted.pop(k, None))
        return b

    def _covered(self, banner: FocusTipBanner) -> bool:
        """The projector is full screen on the banner's own screen (one screen, F11)."""
        smw = getattr(self.w, "stage_mode_window", None)
        window = banner.window()
        return smw is not None and smw.isVisible() and smw.screen() is window.screen()

    def maybe_show(self, host: Optional[QWidget] = None) -> bool:
        """Show once. Never places the tip on StageModeWindow (spec 2.18): when that covers the
        only screen, the tip waits for the next show instead of being used up unseen."""
        s = self.w.controller.settings
        if not should_show(s.get, safe_mode=self.safe_mode):
            return False
        banner = self._banner_for(host)
        if self._covered(banner):
            return False
        s.set(SETTING, True)  # one-time: never again unless reset in Settings
        banner.show_tip()
        return True

    def show_now(self) -> None:
        self.banner.show_tip()
