"""Stage 5 Hard Press (HP3-01): Motion helpers, interruption, reduced motion, theme switch."""
from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from ui import motion
from ui.dialogs.settings_dialog import _Fold
from ui.widgets.shared_chrome import PopoverItem, StudioPopover
from ui.dialogs.system_dialogs import ToastBanner


def _pump_ms(ms: int = 500) -> None:
    deadline = time.monotonic() + (ms / 1000.0)
    while time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)


def test_fold_interrupt_retarget_and_single_animation(app, errors) -> None:
    motion.set_reduced_motion_provider(lambda: False)
    host = QWidget()
    content = QLabel("Line 1\nLine 2\nLine 3\nLine 4", host)
    fold = _Fold("Section", host)
    fold.form.addRow(content)
    try:
        host.show()
        QApplication.processEvents()

        # Rapid open/close spam mid-animation
        for i in range(25):
            fold.set_open(i % 2 == 0, animate=True)
            QApplication.processEvents()

        fold.set_open(False, animate=True)
        anim = fold._height_anim
        anim.setCurrentTime(anim.duration())
        QApplication.processEvents()
        assert not fold.is_open()
        assert fold.body.maximumHeight() == 0

        fold.set_open(True, animate=True)
        anim2 = fold._height_anim
        assert anim2 is anim, "Fold must reuse one QPropertyAnimation instead of leaking new ones"
        anim2.setCurrentTime(anim2.duration())
        QApplication.processEvents()
        assert fold.is_open()
        assert fold.body.maximumHeight() > 0

        # Close host mid-animation and pump 500 ms for late-callback crashes
        fold.set_open(False, animate=True)
        host.close()
        host.deleteLater()
        _pump_ms(500)
        assert errors == []
    finally:
        if host.isVisible():
            host.close()
            host.deleteLater()
        QApplication.processEvents()


def test_reduced_motion_and_suppress_motion_return_zero_durations(app, errors) -> None:
    motion.set_reduced_motion_provider(lambda: True)
    try:
        assert motion.duration_for("dur-fast") == 0
        assert motion.duration_for("dur-base") == 0
        assert motion.duration_for("dur-slow") == 0
        assert motion.duration_for("dur-fast", exiting=True) == 0
        assert motion.duration_for("dur-fast", allow_reduced_opacity=True) <= 100
        assert motion.motion_duration(220) == 0
    finally:
        motion.set_reduced_motion_provider(lambda: False)

    with motion.suppress_motion():
        assert motion.is_motion_suppressed()
        assert motion.duration_for("dur-fast") == 0
        assert motion.duration_for("dur-base", allow_reduced_opacity=True) == 0
        assert motion.motion_duration(300) == 0
        # Nested suppression must not drop depth prematurely
        with motion.suppress_motion():
            assert motion.is_motion_suppressed()
        assert motion.is_motion_suppressed()
    assert not motion.is_motion_suppressed()
    assert errors == []


def test_toast_and_popover_interrupt_and_close_cleanly(app, errors) -> None:
    motion.set_reduced_motion_provider(lambda: False)
    host = QWidget()
    host.resize(800, 600)
    toast = ToastBanner(host)
    pop = StudioPopover(host)
    pop.set_items([PopoverItem("a", "Action A"), PopoverItem("b", "Action B")])
    try:
        host.show()
        QApplication.processEvents()

        # Spam toast show/hide
        for i in range(10):
            toast.show_toast(f"Message {i}", duration_ms=5000)
            QApplication.processEvents()
        toast.hide()

        # Rapid popover open/close retargeting
        for _ in range(10):
            pop.popup_at(QPoint(100, 100))
            pop.close_popover(restore_focus=False, animate=True)
            QApplication.processEvents()

        # Theme switch mid-animation
        with motion.suppress_motion():
            pop.popup_at(QPoint(120, 120))
            toast.show_toast("During theme switch")
            QApplication.processEvents()
            pop.close_popover(restore_focus=False, animate=True)

        pop.close()
        pop.deleteLater()
        host.close()
        host.deleteLater()
        _pump_ms(500)
        assert errors == []
    finally:
        pop.close()
        host.close()
        QApplication.processEvents()
