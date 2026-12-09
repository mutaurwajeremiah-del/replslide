"""Presenter Remote host UI: the laptop side of pairing the lecturer's phone.

"Connect Presenter Phone" shows a one-time QR (with the pairing key) and a short code, then
asks the lecturer to Approve or Reject the phone that used it. Once connected it shows the
device and a Disconnect button. This QR is presenter control: never put it on the projector.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from application.presenter_remote import RemoteViewState
from ui.classroom_share import QrWidget


def _big(label: QLabel, scale: float, bold: bool = False) -> None:
    f = QFont(label.font())
    f.setPointSizeF(f.pointSizeF() * scale)
    f.setBold(bold)
    label.setFont(f)


class ConnectPhoneDialog(QDialog):
    """Pairing card. Non-modal, so the lecturer can keep working while the phone connects."""

    def __init__(self, ui: "MainWindowRemote", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.ui = ui
        self.setWindowTitle("Connect Presenter Phone")
        self.setModal(False)
        self.resize(440, 560)
        self._qr_url = ""
        lay = QVBoxLayout(self)
        warn = QLabel("<b>Presenter control — do not share with audience.</b><br>"
                      "Keep this window off the projector: anyone who scans this code can change your slides "
                      "once you approve them.", self)
        warn.setObjectName("bannerWarning")
        warn.setWordWrap(True)
        lay.addWidget(warn)

        self.pages = QStackedWidget(self)
        lay.addWidget(self.pages, 1)

        # -- page 0: waiting for a phone -------------------------------------------------
        p0 = QWidget(self)
        l0 = QVBoxLayout(p0)
        l0.setContentsMargins(0, 0, 0, 0)
        self.qr = QrWidget(None, p0)
        self.qr.setAccessibleName("QR code for pairing the presenter phone")
        l0.addWidget(self.qr, 1, Qt.AlignmentFlag.AlignHCenter)
        self.lbl_code = QLabel("", p0)
        self.lbl_code.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        _big(self.lbl_code, 2.2, True)
        l0.addWidget(self.lbl_code)
        self.lbl_url = QLabel("", p0)
        self.lbl_url.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_url.setWordWrap(True)
        self.lbl_url.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        l0.addWidget(self.lbl_url)
        self.lbl_wait = QLabel("Waiting for phone…", p0)
        self.lbl_wait.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_wait.setObjectName("captionLabel")
        l0.addWidget(self.lbl_wait)
        self.btn_new = QPushButton("New code", p0)
        self.btn_new.clicked.connect(self.ui.begin)
        l0.addWidget(self.btn_new, 0, Qt.AlignmentFlag.AlignHCenter)
        self.pages.addWidget(p0)

        # -- page 1: a phone asks to connect -----------------------------------------------
        p1 = QWidget(self)
        l1 = QVBoxLayout(p1)
        l1.addStretch(1)
        ask = QLabel("A phone wants to control this presentation:", p1)
        ask.setWordWrap(True)
        ask.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l1.addWidget(ask)
        self.lbl_device = QLabel("", p1)
        self.lbl_device.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _big(self.lbl_device, 1.6, True)
        l1.addWidget(self.lbl_device)
        hint = QLabel("Approve only if this is your phone and you just scanned the code.", p1)
        hint.setObjectName("captionLabel")
        hint.setWordWrap(True)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l1.addWidget(hint)
        row = QHBoxLayout()
        self.btn_reject = QPushButton("Reject", p1)
        self.btn_approve = QPushButton("Approve", p1)
        self.btn_approve.setObjectName("primaryButton")
        self.btn_reject.clicked.connect(self.ui.reject)
        self.btn_approve.clicked.connect(self.ui.approve)
        row.addStretch(1)
        row.addWidget(self.btn_reject)
        row.addWidget(self.btn_approve)
        row.addStretch(1)
        l1.addLayout(row)
        l1.addStretch(2)
        self.pages.addWidget(p1)

        # -- page 2: connected ---------------------------------------------------------------
        p2 = QWidget(self)
        l2 = QVBoxLayout(p2)
        l2.addStretch(1)
        self.lbl_connected = QLabel("", p2)
        self.lbl_connected.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_connected.setWordWrap(True)
        _big(self.lbl_connected, 1.4, True)
        l2.addWidget(self.lbl_connected)
        note = QLabel("Next / Previous on the phone step through builds exactly like the laptop's own buttons. "
                      "Stop Sharing disconnects the phone too.", p2)
        note.setObjectName("captionLabel")
        note.setWordWrap(True)
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l2.addWidget(note)
        self.btn_revoke = QPushButton("Disconnect phone", p2)
        self.btn_revoke.clicked.connect(self.ui.revoke)
        l2.addWidget(self.btn_revoke, 0, Qt.AlignmentFlag.AlignHCenter)
        l2.addStretch(2)
        self.pages.addWidget(p2)

        close = QPushButton("Close", self)
        close.clicked.connect(self.close)
        lay.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)

    def apply(self, st: RemoteViewState) -> None:
        if st.pending_device:
            self.pages.setCurrentIndex(1)
            self.lbl_device.setText(st.pending_device)
            return
        if st.connected_device and not st.waiting_for_phone:
            self.pages.setCurrentIndex(2)
            self.lbl_connected.setText(f"Connected: {st.connected_device}")
            return
        self.pages.setCurrentIndex(0)
        if st.waiting_for_phone:
            if st.url and st.url != self._qr_url:
                self._qr_url = st.url
                self.qr.matrix = self.ui.c.share_qr(st.url)
                self.qr.update()
            self.lbl_code.setText(f"{st.code[:3]} {st.code[3:]}")
            self.lbl_url.setText(f"Or open {st.plain_url} on the phone and type the code.")
            m, s = divmod(max(0, st.seconds_left), 60)
            self.lbl_wait.setText(f"Waiting for phone… code expires in {m}:{s:02d}")
            self.btn_new.setText("New code")
        else:
            self._qr_url = ""
            self.qr.matrix = None
            self.qr.update()
            self.lbl_code.setText("— — —")
            self.lbl_url.setText("")
            self.lbl_wait.setText("This code has expired or was used.")
            self.btn_new.setText("Get a new code")


class MainWindowRemote:
    def __init__(self, window) -> None:
        self.w = window
        self.c = window.controller
        self.dialog: Optional[ConnectPhoneDialog] = None
        self._was_connected = ""
        self._tick = QTimer(window)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._refresh)
        self.c.bus.subscribe(RemoteViewState, self._apply)

    @property
    def remote(self):
        return self.c.remote

    def open(self) -> Optional[ConnectPhoneDialog]:
        if not self.c.share.active:
            # The remote rides on the Classroom Share server: start it first (its own confirmation).
            if not self.w.share_ui.start(show_info=False):
                return None
        st = self.remote.view_state()
        if not st.connected_device and not st.pending_device:
            self.remote.begin_pairing()
        self._show()
        return self.dialog

    def _show(self) -> None:
        if self.dialog is None:
            self.dialog = ConnectPhoneDialog(self, self.w)
            self.dialog.finished.connect(lambda _r: self._tick.stop())
        self.dialog.apply(self.remote.view_state())
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
        self._tick.start()

    def begin(self) -> None:
        if not self.c.share.active:
            return
        self.remote.begin_pairing()

    def approve(self) -> None:
        if not self.remote.approve():
            self.w.toast.show_toast("That pairing request expired. Get a new code and try again.")
            self.remote.begin_pairing()

    def reject(self) -> None:
        self.remote.reject()
        self.w.toast.show_toast("Phone rejected. The code no longer works.")

    def revoke(self) -> None:
        self.remote.revoke()
        self.w.toast.show_toast("Presenter phone disconnected.")

    def _refresh(self) -> None:
        if self.dialog is None or not self.dialog.isVisible():
            self._tick.stop()
            return
        self.dialog.apply(self.remote.view_state())

    def _apply(self, st: RemoteViewState) -> None:
        if st.pending_device:
            self._show()  # approval needs the lecturer: bring the card back
        elif self.dialog is not None and self.dialog.isVisible():
            self.dialog.apply(st)
        if st.connected_device and st.connected_device != self._was_connected:
            self.w.toast.show_toast(f"Presenter phone connected: {st.connected_device}")
        elif not st.connected_device and self._was_connected and not st.pending_device:
            if self.dialog is None or not self.dialog.isVisible():
                self.w.toast.show_toast("Presenter phone disconnected.")
        self._was_connected = st.connected_device
