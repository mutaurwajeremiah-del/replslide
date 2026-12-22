"""Lane B (B4) tests: Classroom tab, Pause & Predict mount slot, zero cross-tab duplicates."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication, QToolButton

from application import ribbon_map as rm
from contracts.commands import COMMAND_BY_ID
from ui.labels import shell as shell_labels


def test_zero_duplicate_commands_across_fixed_tabs() -> None:
    assert rm.fixed_tab_duplicate_commands() == {}
    assert set(COMMAND_BY_ID) <= rm.reachable_command_ids()


def test_classroom_tab_groups_and_pause_predict_slot(teacher_win) -> None:
    w = teacher_win
    rc = w.ribbon_chrome
    rc.select_tab("classroom", reveal=False)
    QApplication.processEvents()

    page = rc.pages["classroom"]
    assert list(page.groups.keys()) == ["share", "interactive", "remote"]
    assert [b.command_id for b in page.groups["share"].buttons] == [
        "share.start",
        "share.stop",
        "share.join_slide",
    ]
    assert [b.command_id for b in page.groups["interactive"].buttons] == ["share.poll", "share.predict", "share.quiz", "share.submissions"]  # A11
    assert [b.command_id for b in page.groups["remote"].buttons] == [
        "share.remote",
        "share.remote_revoke",
    ]

    slot = rc.classroom_pause_predict_slot
    assert slot in page.groups["interactive"].hosted
    assert shell_labels.PAUSE_AND_PREDICT_LABEL in rc._pause_predict_placeholder.text().replace("&&", "&")
    assert not rc._pause_predict_placeholder.isEnabled()

    live_btn = QToolButton()
    live_btn.setText("Pause & Predict Live")
    live_btn.setAccessibleName("Pause and Predict")
    rc.mount_pause_predict(live_btn)
    QApplication.processEvents()
    assert live_btn.parentWidget() is slot
    assert live_btn.isVisibleTo(page)
