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

    def show_tip(self, host: Optional[QWidget] = None) -> None:
        """Show over ``host`` (default: the current parent), e.g. the Stage Mode window."""
        old = self.parentWidget()
        if host is not None and host is not old:
            if old is not None:
                old.removeEventFilter(self)
            self.setParent(host)
            self._watching = False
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

    def maybe_show(self, host: Optional[QWidget] = None) -> bool:
        """Show once. ``host`` is the window the lecturer is looking at (Stage Mode covers
        the main window, so the tip must go on it or it is used up unseen)."""
        s = self.w.controller.settings
        if not should_show(s.get, safe_mode=self.safe_mode):
            return False
        s.set(SETTING, True)  # one-time: never again unless reset in Settings
        self.banner.show_tip(host or self.w)
        return True

    def show_now(self) -> None:
        self.banner.show_tip(self.w)
