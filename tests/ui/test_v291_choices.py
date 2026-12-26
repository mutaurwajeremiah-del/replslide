"""v2.9.1 AI Studio menus: every menu can take the teacher's own words, and the lesson length scrolls."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from ui.widgets.choice_box import OWN_WORDS_MAX, Choice, ChoiceBox
from ui.widgets.length_picker import LengthBox, length_words

LEVELS = (
    Choice("Novice", "novice", "New to the topic"),
    Choice("Intermediate", "intermediate", "Knows the basics"),
    Choice("Advanced", "advanced", "Ready for proofs and edge cases"),
)


@pytest.fixture()
def host():
    QApplication.instance() or QApplication([])
    w = QWidget()
    QVBoxLayout(w)
    w.resize(600, 300)
    w.show()
    yield w
    w.close()
    w.deleteLater()
    QApplication.processEvents()


@pytest.fixture()
def level(host):
    box = ChoiceBox(LEVELS, name="Level", own_name="Custom level", own_hint="Say what they already know", parent=host)
    host.layout().addWidget(box)
    QApplication.processEvents()
    return box


def _soon(what, ms: int = 1500) -> bool:
    """A panel fades in and out, and gets the keyboard once its window is active."""
    for _ in range(ms // 10):
        if what():
            return True
        QTest.qWait(10)
    return bool(what())


def _write(panel, words: str) -> None:
    panel.btn_custom.click()
    panel.ed_own.setText(words)
    panel.btn_use.click()


# -- a menu with the teacher's own words ------------------------------------------------


def test_the_menu_shows_each_choice_with_its_explanation_and_custom_last(level):
    level.showPopup()
    panel = level.panel
    assert panel.isVisible()
    assert [r.lbl_title.text() for r in panel.rows] == ["Novice", "Intermediate", "Advanced"]
    assert panel.rows[0].lbl_line.text() == "New to the topic"
    assert panel.rows[0].isChecked() and not panel.rows[1].isChecked()
    assert panel.btn_custom.accessibleName() == "Custom"
    panel.rows[2].click()
    assert level.currentData() == "advanced" and level.currentText() == "Advanced" and _soon(lambda: not panel.isVisible())


def test_own_words_are_shown_as_custom_and_keep_the_nearest_choice(level):
    heard: list[str] = []
    level.own_words_changed.connect(heard.append)
    level.showPopup()
    _write(level.panel, "  Knows loops,   new to arrays ")
    assert level.own_words() == "Knows loops, new to arrays" and heard == ["Knows loops, new to arrays"]
    assert level.currentText() == "Custom level" and level.currentData() == "novice"
    assert "Knows loops, new to arrays" in level.toolTip()


def test_choosing_a_listed_level_again_drops_the_own_words(level):
    level.set_own_words("Knows loops")
    heard: list[str] = []
    level.own_words_changed.connect(heard.append)
    level.showPopup()
    level.panel.rows[0].click()
    assert level.own_words() == "" and heard == [""]
    assert level.currentText() == "Novice" and level.count() == 3


def test_a_saved_choice_coming_back_does_not_undo_the_own_words(level):
    """Saving the level tells the page the level again; that must not read as a new pick."""
    level.set_own_words("Knows loops")
    level.choose("advanced")
    assert level.currentText() == "Custom level" and level.currentData() == "advanced"
    level.set_own_words("")
    assert level.currentText() == "Advanced"


def test_empty_own_words_are_not_accepted_and_long_ones_are_cut(level):
    level.showPopup()
    panel = level.panel
    panel.btn_custom.click()
    assert not panel.btn_use.isEnabled()
    panel.ed_own.setText("   ")
    assert not panel.btn_use.isEnabled()
    assert panel.ed_own.maxLength() == OWN_WORDS_MAX
    level.set_own_words("x" * 900)
    assert len(level.own_words()) == OWN_WORDS_MAX


def test_the_menu_works_with_the_keyboard_alone(level):
    level.setFocus()
    level.showPopup()
    panel = level.panel
    assert _soon(panel.rows[0].hasFocus)
    QTest.keyClick(panel, Qt.Key.Key_Down)
    assert _soon(panel.rows[1].hasFocus)
    QTest.keyClick(panel.rows[1], Qt.Key.Key_Space)
    assert level.currentData() == "intermediate"
    level.showPopup()
    panel = level.panel
    assert _soon(panel.rows[1].hasFocus), "it opens on what is chosen now"
    for _ in range(2):
        QTest.keyClick(panel, Qt.Key.Key_Down)
    assert _soon(panel.btn_custom.hasFocus)
    QTest.keyClick(panel.btn_custom, Qt.Key.Key_Space)
    assert _soon(panel.ed_own.hasFocus)
    QTest.keyClicks(panel.ed_own, "Evening class")
    QTest.keyClick(panel.ed_own, Qt.Key.Key_Return)
    assert level.own_words() == "Evening class" and _soon(lambda: not panel.isVisible())


def test_a_menu_without_own_words_offers_none(host):
    box = ChoiceBox((Choice("Studio light", "studio_light"), Choice("Chalk dark", "chalk_dark")), name="Slide design", parent=host)
    box.showPopup()
    assert box.panel.btn_custom is None
    box.panel.close_popover(animate=False)


def test_the_mouse_wheel_does_not_change_a_menu_by_accident(level):
    pos = QPointF(level.rect().center())
    level.wheelEvent(QWheelEvent(pos, level.mapToGlobal(pos), QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
                                 Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
    assert level.currentData() == "novice"


# -- how long the lesson is ---------------------------------------------------------------


@pytest.fixture()
def length(host):
    box = LengthBox(50, parent=host)
    host.layout().addWidget(box)
    QApplication.processEvents()
    return box


def _wheel(col, clicks: int) -> None:
    pos = QPointF(col.rect().center())
    col.wheelEvent(QWheelEvent(pos, col.mapToGlobal(pos), QPoint(), QPoint(0, 120 * clicks), Qt.MouseButton.NoButton,
                               Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))


def test_lengths_are_said_in_hours_and_minutes():
    assert [length_words(n) for n in (5, 50, 60, 90, 240)] == ["5 min", "50 min", "1 h", "1 h 30 min", "4 h"]


def test_the_length_opens_on_what_is_set_and_says_when_it_changes(length):
    heard: list[int] = []
    length.valueChanged.connect(heard.append)
    assert length.value() == 50 and length.currentText() == "50 min"
    length.showPopup()
    panel = length.panel
    assert (panel.hours.value(), panel.minutes.value()) == (0, 50)
    _wheel(panel.minutes, -1)  # rolling towards you goes to the number below
    assert length.value() == 55 and heard == [55] and length.currentText() == "55 min"
    _wheel(panel.hours, -1)
    assert length.value() == 115 and length.currentText() == "1 h 55 min"
    panel.btn_done.click()
    assert _soon(lambda: not panel.isVisible()) and length.value() == 115


def test_the_length_stays_between_5_minutes_and_4_hours(length):
    length.showPopup()
    panel = length.panel
    panel.set_total(240)
    _wheel(panel.minutes, -1)
    assert length.value() == 240
    panel.set_total(5)
    _wheel(panel.minutes, 1)
    assert length.value() == 5
    length.setValue(999)
    assert length.value() == 240
    length.setValue(0)
    assert length.value() == 5


def test_quick_picks_set_the_length(length):
    length.showPopup()
    panel = length.panel
    assert [b.text() for b in panel.quick] == ["30 min", "50 min", "1 h", "2 h"]
    assert [b.isChecked() for b in panel.quick] == [False, True, False, False]
    panel.quick[3].click()
    assert length.value() == 120 and (panel.hours.value(), panel.minutes.value()) == (2, 0)
    assert [b.isChecked() for b in panel.quick] == [False, False, False, True]


def test_the_length_can_be_typed(length):
    length.showPopup()
    panel = length.panel
    panel.minutes.setFocus()
    QTest.keyClicks(panel.minutes, "47")
    assert length.value() == 47  # typed numbers are kept as they are
    _wheel(panel.minutes, -1)
    assert length.value() == 50  # and scrolling goes on in fives
    panel.minutes.forget_typed()
    QTest.keyClicks(panel.minutes, "90")
    assert length.value() == 90 and (panel.hours.value(), panel.minutes.value()) == (1, 30)


def test_arrow_keys_and_dragging_move_the_numbers(length):
    length.showPopup()
    panel = length.panel
    assert _soon(panel.minutes.hasFocus)
    QTest.keyClick(panel.minutes, Qt.Key.Key_Down)
    assert length.value() == 55
    QTest.keyClick(panel.minutes, Qt.Key.Key_Up)
    QTest.keyClick(panel.minutes, Qt.Key.Key_Up)
    assert length.value() == 45
    QTest.keyClick(panel.minutes, Qt.Key.Key_Left)
    assert _soon(panel.hours.hasFocus)
    col = panel.minutes
    mid = col.rect().center()
    QTest.mousePress(col, Qt.MouseButton.LeftButton, pos=mid)
    QTest.mouseMove(col, mid - QPoint(0, 2 * col.ROW))
    QTest.mouseRelease(col, Qt.MouseButton.LeftButton, pos=mid - QPoint(0, 2 * col.ROW))
    assert length.value() == 55  # pulled up by two rows
    QTest.mouseClick(col, Qt.MouseButton.LeftButton, pos=mid - QPoint(0, col.ROW))
    assert length.value() == 50  # a press on a number chooses it


def test_a_screen_reader_can_read_the_two_columns(length):
    length.showPopup()
    panel = length.panel
    assert panel.hours.accessibleName() == "Hours" and panel.minutes.accessibleName() == "Minutes"
    assert panel.minutes.minimum() == 0 and panel.minutes.maximum() == 59 and panel.hours.maximum() == 4
    assert length.accessibleName() == "Lesson length"
