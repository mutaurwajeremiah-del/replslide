"""Classroom Share UI (P3-24): start confirmation, the always-visible status-bar indicator with
one-click Stop, and the PIN + QR card for the projector."""
from __future__ import annotations

from typing import Callable, List, Optional

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from application.classroom_share import ShareViewState
from domain.classroom_share import ShareOptions
from ui import chrome
from ui.classroom_frames import ClassroomFramePump
from ui.foreground import come_forward
from ui.share_join_slide import JoinSlideWindow

LOOPBACK = "127.0.0.1"
ALL = "0.0.0.0"


class QrWidget(QWidget):
    def __init__(self, matrix: Optional[List[List[bool]]], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.matrix = matrix
        self.setMinimumSize(220, 220)
        self.setAccessibleName("QR code with the share address")

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(260, 260)

    def paintEvent(self, _e) -> None:  # noqa: N802
        if not self.matrix:
            return
        p = QPainter(self)
        n = len(self.matrix) + 8  # quiet zone of 4 modules each side
        side = min(self.width(), self.height())
        k = side / n
        ox, oy = (self.width() - side) / 2, (self.height() - side) / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setBrush(QColor(255, 255, 255))  # QR needs light-on-dark contrast
        p.drawRoundedRect(QRectF(ox, oy, side, side), side * 0.045, side * 0.045)  # inside the quiet zone
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setBrush(QColor(0, 0, 0))
        for y, row in enumerate(self.matrix):
            for x, dark in enumerate(row):
                if dark:
                    p.drawRect(QRectF(ox + (x + 4) * k, oy + (y + 4) * k, k + 0.5, k + 0.5))
        p.end()


class StartShareDialog(QDialog):
    """Explains exactly what is shared before anything starts (confirmation)."""

    def __init__(self, addresses: List[str], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Start Classroom Share")
        self.resize(520, 420)
        lay = QVBoxLayout(self)
        intro = QLabel(
            "Students on the <b>same classroom network</b> can open a read-only page on their phone or laptop "
            "and follow along. They need the 6-digit PIN shown next. Nothing goes to the internet, nothing about "
            "students is stored unless you ask them to send in code, and sharing stops when you click Stop or "
            "close the project.", self)
        intro.setWordWrap(True)
        lay.addWidget(intro)
        lay.addWidget(QLabel("Share on this network:", self))
        self.net = QComboBox(self)
        self.net.setAccessibleName("Network to share on")
        for ip in addresses:
            self.net.addItem(f"{ip}  (classroom network)", ip)
        self.net.addItem("127.0.0.1  (this PC only, for a test)", LOOPBACK)
        self.net.addItem("All networks on this PC (not recommended)", ALL)
        lay.addWidget(self.net)
        lay.addWidget(QLabel("What students see:", self))
        self.chk_slide = QCheckBox("The slides as shown on the Stage (with your ink), number and title", self)
        self.chk_code = QCheckBox("The code in the active editor tab, while you show it", self)
        self.chk_board = QCheckBox("The whiteboard or image, while you show it", self)
        self.chk_bench = QCheckBox("Benchmark results", self)
        self.chk_notes = QCheckBox("Notes sections marked <!-- share --> … <!-- /share --> (and their equations)", self)
        for cb, on in ((self.chk_slide, True), (self.chk_code, True), (self.chk_board, True), (self.chk_bench, True),
                      (self.chk_notes, False)):
            cb.setChecked(on)
            lay.addWidget(cb)
        fw = QLabel("Windows may ask whether to allow ReplSlide on private networks. "
                    "Allow it for <b>private</b> networks only.", self)
        fw.setObjectName("captionLabel")
        fw.setWordWrap(True)
        lay.addWidget(fw)
        lay.addStretch(1)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        ok = btns.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText("Start Sharing")
        ok.setObjectName("primaryButton")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def host(self) -> str:
        return str(self.net.currentData())

    def options(self) -> ShareOptions:
        return ShareOptions(code=self.chk_code.isChecked(), slide=self.chk_slide.isChecked(),
                            notes=self.chk_notes.isChecked(), benchmarks=self.chk_bench.isChecked(),
                            board=self.chk_board.isChecked())


class ShareInfoDialog(QDialog):
    """Big PIN + address + QR, to show on the projector."""

    def __init__(self, st: ShareViewState, qr, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Classroom Share")
        lay = QVBoxLayout(self)
        self.qr = QrWidget(qr, self)
        lay.addWidget(self.qr, 1, Qt.AlignmentFlag.AlignHCenter)
        self.lbl_url = QLabel(st.url, self)
        self.lbl_url.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_url.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        f = QFont(self.lbl_url.font())
        f.setPointSizeF(f.pointSizeF() * 1.5)
        self.lbl_url.setFont(f)
        lay.addWidget(self.lbl_url)
        self.lbl_pin = QLabel(f"PIN  {st.pin[:3]} {st.pin[3:]}", self)
        self.lbl_pin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        f2 = QFont(f)
        f2.setPointSizeF(f.pointSizeF() * 2)
        f2.setBold(True)
        self.lbl_pin.setFont(f2)
        lay.addWidget(self.lbl_pin)
        if not qr:
            note = QLabel("QR code unavailable on this installation: type the address instead.", self)
            note.setObjectName("captionLabel")
            lay.addWidget(note)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)


class ShareIndicator(QWidget):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.chip = QToolButton(self)
        self.chip.setAutoRaise(True)
        self.chip.setObjectName("chipLive")
        self.chip.setAccessibleName("Classroom Share details")
        lay.addWidget(self.chip)
        self.btn_join = QPushButton("Hide Join Slide", self)
        self.btn_join.setAccessibleName("Show or hide the class join slide on the projector")
        self.btn_join.setToolTip("The QR code and PIN are projected for the students (Ctrl+Alt+J)")
        lay.addWidget(self.btn_join)
        self.btn_stop = QPushButton("Stop Sharing", self)
        self.btn_stop.setAccessibleName("Stop Classroom Share")
        lay.addWidget(self.btn_stop)
        self.hide()

    def apply(self, st: ShareViewState) -> None:
        self.setVisible(st.active)
        if st.active:
            dev = f" · {st.devices} device{'s' if st.devices != 1 else ''}" if st.devices else ""
            self.chip.setText(f"Sharing · PIN {st.pin}{dev}")
            self.chip.setToolTip(f"Students open {st.url} and enter the PIN. Click for the details on this screen.")


class MainWindowShare:
    def __init__(self, window) -> None:
        self.w = window
        self.c = window.controller
        self.indicator = ShareIndicator(window.statusBar())
        window.statusBar().addPermanentWidget(self.indicator)
        self.indicator.btn_stop.clicked.connect(self.stop)
        self.indicator.chip.clicked.connect(self.show_info)
        self.indicator.btn_join.clicked.connect(self.toggle_join_slide)
        self.join = JoinSlideWindow(window)
        self.join.dismissed.connect(self._sync_join_buttons)
        self.frames = ClassroomFramePump(window)  # live slide / whiteboard images for phones
        self.c.bus.subscribe(ShareViewState, self._apply)
        self.exec_dialogs = True
        self.choose: Callable[[StartShareDialog], bool] = lambda d: d.exec() == QDialog.DialogCode.Accepted

    def _apply(self, st: ShareViewState) -> None:
        self.indicator.apply(st)
        self.frames.set_active(st.active)
        if not st.active:
            self.hide_join_slide()
        self._sync_join_buttons()
        if not st.active and st.error:
            self.w.toast.show_toast(st.error)

    def start(self, show_info: bool = True) -> bool:
        if self.c.share.active:
            if show_info:
                self.show_info()
            return True
        dlg = StartShareDialog(self.c.share_addresses(), self.w)
        if not self.choose(dlg):
            return False
        st = self.c.share.start(dlg.host(), dlg.options())
        if not st.active:
            return False
        if show_info:
            self.show_join_slide()  # on the projector screen, not a big QR on the laptop
        return True

    def stop(self) -> None:
        self.c.share.stop()
        self.w.toast.show_toast("Classroom Share stopped. The PIN no longer works.")

    # -- the projected join slide ------------------------------------------------

    @property
    def join_visible(self) -> bool:
        return self.join.isVisible()

    def _join_target(self):
        """Where students look: the open projector, else the screen the projector would use."""
        stage = self.w.stage_mode_window
        if stage.isVisible():
            return stage.geometry(), stage
        s = self.c.settings
        geom = self.w.display_manager.select_stage_geometry(
            preferred_name=str(s.get("presentation.stage_display") or "primary"),
            stage_on_external=bool(s.get("display.stage_on_external")),
        )
        return geom, None

    def show_join_slide(self) -> bool:
        st = self.c.share.view_state()
        if not st.active:
            return False
        self.join.set_state(st, self.c.share_qr(st.join_url))
        self.join.apply_colors(chrome.current_colors())
        rect, follow = self._join_target()
        self.join.show_on(rect, follow)
        own = self.w.screen()
        if own is not None and not own.geometry().intersects(rect):
            come_forward(self.w)  # the projector is elsewhere: keep typing on the laptop
        self._sync_join_buttons()
        return True

    def hide_join_slide(self) -> bool:
        """Take the join slide off the projector. True if it was showing."""
        was = self.join.isVisible()
        if was:
            self.join.hide()
        self._sync_join_buttons()
        return was

    def toggle_join_slide(self) -> bool:
        if self.join.isVisible():
            self.hide_join_slide()
            return False
        if not self.c.share.active:
            self.w.toast.show_toast("Start Classroom Share first: the join slide shows its QR code.")
            return False
        return self.show_join_slide()

    def _sync_join_buttons(self) -> None:
        active = self.c.share.active
        text = "Hide Join Slide" if self.join.isVisible() else "Show Join Slide"
        self.indicator.btn_join.setText(text)
        view = getattr(getattr(self.w, "presenter", None), "view", None)
        if view is not None and hasattr(view, "btn_join"):
            view.btn_join.setChecked(self.join.isVisible())
            view.btn_join.setVisible(active)
            view.tools_bar.refit()

    def show_info(self) -> Optional[ShareInfoDialog]:
        st = self.c.share.view_state()
        if not st.active:
            return None
        dlg = ShareInfoDialog(st, self.c.share_qr(st.join_url), self.w)
        if self.exec_dialogs:
            dlg.exec()
        return dlg
