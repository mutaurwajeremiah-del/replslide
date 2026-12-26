"""Presenter Remote host UI: the laptop side of pairing the lecturer's phone.

"Connect your phone" shows a one-time QR (with the pairing key) and a short code, then
asks the lecturer to Approve or Reject the phone that used it. Once connected it shows the
device and a Disconnect button. This QR is presenter control: never put it on the projector.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLabel, QStackedWidget, QVBoxLayout, QWidget

from application.presenter_remote import RemoteViewState
from ui.classroom_share import QrWidget
from ui.widgets.dialog_shell import DialogShell
from ui.widgets.info_line import InfoLine


def _line(text: str, page: QWidget, name: str = "softText", *, copy: bool = False) -> QLabel:
    lbl = QLabel(text, page)
    lbl.setObjectName(name)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setWordWrap(True)
    if copy:
        lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    page.layout().addWidget(lbl)
    return lbl


class ConnectPhoneDialog(DialogShell):
    """Pairing card. It stays beside the main window, so the lecturer can keep working while the phone connects."""

    def __init__(self, ui: "MainWindowRemote", parent: Optional[QWidget] = None) -> None:
        super().__init__("Connect your phone", "Use your phone as the slide remote.", parent=parent)
        self.ui = ui
        self.setModal(False)
        self.resize(400, 520)
        self._qr_url = ""
        self.body.addWidget(InfoLine("Keep this off the projector. Anyone who scans it can ask to control your slides.",
                                     "warning", "alert-triangle", self))
        self.pages = QStackedWidget(self)
        self.pages.setObjectName("plainPage")
        self.body.addWidget(self.pages, 1)

        waiting = self._page()
        self.qr = QrWidget(None, waiting)
        self.qr.setFixedSize(200, 200)
        self.qr.setAccessibleName("QR code for connecting your phone")
        waiting.layout().addWidget(self.qr, 0, Qt.AlignmentFlag.AlignHCenter)
        self.lbl_code = _line("", waiting, "bigCode", copy=True)
        self.lbl_wait = _line("Waiting for your phone\u2026", waiting)
        self.lbl_url = _line("", waiting, "rowLine", copy=True)
        waiting.layout().addStretch(1)

        asking = self._page()
        asking.layout().addStretch(1)
        _line("This phone wants to control your slides:", asking)
        self.lbl_device = _line("", asking, "bigCode")
        _line("Allow it only if it is yours and you just scanned the code.", asking)
        asking.layout().addStretch(2)

        connected = self._page()
        connected.layout().addStretch(1)
        self.lbl_connected = _line("", connected, "pageTitle")
        _line("Next and Back on the phone do the same as the buttons here. Stop sharing disconnects the phone too.", connected)
        connected.layout().addStretch(2)

        self.btn_new = self.add_button("New code", "ghostButton")
        self.btn_new.clicked.connect(self.ui.begin)
        self.btn_reject = self.add_button("Turn it away", "ghostButton")
        self.btn_reject.clicked.connect(self.ui.reject)
        self.btn_revoke = self.add_button("Disconnect phone", "dangerButton")
        self.btn_revoke.clicked.connect(self.ui.revoke)
        self.buttons.addStretch(1)
        self.btn_done = self.add_button("Close")
        self.btn_done.clicked.connect(self.close)
        self.btn_approve = self.add_button("Allow", "primaryButton")
        self.btn_approve.clicked.connect(self.ui.approve)
        self._show_page(0)

    def _page(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(10)
        self.pages.addWidget(page)
        return page

    def _show_page(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        for button, page in ((self.btn_new, 0), (self.btn_reject, 1), (self.btn_approve, 1), (self.btn_revoke, 2)):
            button.setVisible(page == index)
        self.btn_done.setVisible(index != 1)

    def apply(self, st: RemoteViewState) -> None:
        if st.pending_device:
            self._show_page(1)
            self.lbl_device.setText(st.pending_device)
            return
        if st.connected_device and not st.waiting_for_phone:
            self._show_page(2)
            self.lbl_connected.setText(f"{st.connected_device} is connected")
            return
        self._show_page(0)
        self.qr.setVisible(st.waiting_for_phone)
        self.lbl_code.setVisible(st.waiting_for_phone)
        self.lbl_url.setVisible(st.waiting_for_phone)
        if st.waiting_for_phone:
            if st.url and st.url != self._qr_url:
                self._qr_url = st.url
                self.qr.matrix = self.ui.c.share_qr(st.url)
                self.qr.update()
            self.lbl_code.setText(f"{st.code[:3]} {st.code[3:]}")
            self.lbl_url.setText(f"Or open {st.plain_url.removeprefix('http://')} on the phone and type the code.")
            m, s = divmod(max(0, st.seconds_left), 60)
            self.lbl_wait.setText(f"Waiting for your phone\u2026 this code lasts {m}:{s:02d}")
        else:
            self._qr_url = ""
            self.qr.matrix = None
            self.lbl_wait.setText("That code was used or is too old. Press New code.")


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
            self.w.toast.show_toast("That took too long. Scan the new code and try again.")
            self.remote.begin_pairing()

    def reject(self) -> None:
        self.remote.reject()
        self.w.toast.show_toast("The phone was turned away. That code no longer works.")

    def revoke(self) -> None:
        self.remote.revoke()
        self.w.toast.show_toast("Your phone is disconnected.")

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
            self.w.toast.show_toast(f"{st.connected_device} is connected.")
        elif not st.connected_device and self._was_connected and not st.pending_device:
            if self.dialog is None or not self.dialog.isVisible():
                self.w.toast.show_toast("Your phone is disconnected.")
        self._was_connected = st.connected_device
