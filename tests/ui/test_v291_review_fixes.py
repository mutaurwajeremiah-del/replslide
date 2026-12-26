"""v2.9.1: what the review of the whole branch found, one test for each."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import Qt as QtText
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox, QWidget

from contracts.view_states import PresentationViewState
from contracts.enums import SessionState

ODD = '<img src="//10.0.0.5/a/x.png"><b>x</b>'


def _pump(n: int = 5) -> None:
    for _ in range(n):
        QApplication.processEvents()


# -- names written by other people are never read as a page -------------------------------------

def test_names_are_shown_letter_by_letter(app) -> None:
    from ui.ai_studio_parts import label
    from ui.widgets.card_rows import CardRow, TickRow
    from ui.widgets.dialog_shell import DialogShell
    from ui.widgets.info_line import InfoLine

    host = QWidget()
    dlg = DialogShell(ODD, ODD)
    for w in (CardRow("film", ODD, ODD, host), TickRow(ODD, ODD, host), InfoLine(ODD, "warning", parent=host), dlg, label(ODD, host)):
        for lbl in [w] if isinstance(w, QLabel) else w.findChildren(QLabel):
            assert not lbl.text() or lbl.textFormat() is Qt.TextFormat.PlainText, type(w).__name__
            assert not QtText.mightBeRichText(lbl.toolTip()) or "&lt;img" in lbl.toolTip()
    row = CardRow("film", "Plain", "", host)
    row.say(ODD)
    assert "<img" not in row.lbl_line.toolTip()
    row.say("Anna, 13:42")
    assert row.lbl_line.toolTip() == "Anna, 13:42"
    dlg.deleteLater()
    host.deleteLater()


# -- Present on Home ----------------------------------------------------------------------------

@pytest.fixture
def waiting(shared_win, monkeypatch):
    """A lesson opened with Present, whose slides are not there yet."""
    win, started = shared_win, []
    state = {"now": PresentationViewState(session_state=SessionState.OPENING)}
    monkeypatch.setattr(win.controller.presentation, "view_state", lambda: state["now"])
    monkeypatch.setattr(win, "execute_command", lambda cmd, *a, **k: started.append(cmd))
    win._wait_to_present(win.controller.projects.root)

    def _said(**kw) -> list[str]:
        state["now"] = PresentationViewState(deck_name="d.pptx", **kw)
        win._present_if_ready()
        QTest.qWait(5)
        return started

    yield win, _said
    win._present_when_ready = None


def test_present_starts_once_the_slides_are_there(waiting) -> None:
    _win, said = waiting
    assert said(session_state=SessionState.OPENING) == []
    assert said(session_state=SessionState.READY, slide_count=3) == ["present.start_current"]


def test_slides_that_did_not_open_never_start_the_show_later(waiting) -> None:
    _win, said = waiting
    assert said(session_state=SessionState.ERROR) == []
    assert said(session_state=SessionState.READY, slide_count=3) == [], "Retry opens the slides; it does not present"


def test_present_is_forgotten_after_a_minute(waiting, monkeypatch) -> None:
    import ui.main_window as mw

    _win, said = waiting
    late = mw.time.monotonic() + 61
    monkeypatch.setattr(mw.time, "monotonic", lambda: late)
    assert said(session_state=SessionState.READY, slide_count=3) == []


# -- menus with own words -----------------------------------------------------------------------

def test_the_arrow_keys_drop_the_own_words(app) -> None:
    from ui.widgets.choice_box import Choice, ChoiceBox

    box = ChoiceBox([Choice("Novice", "n"), Choice("Advanced", "a")], name="Level", own_name="Custom", own_hint="In your words")
    heard = []
    box.own_words_changed.connect(heard.append)
    box.show()
    box.set_own_words("Knows loops")
    QTest.keyClick(box, Qt.Key.Key_Up)
    assert box.currentText() == "Advanced" and box.currentData() == "a"
    assert box.own_words() == "" and heard == ["Knows loops", ""] and box.count() == 2 and box.toolTip() == ""
    box.deleteLater()


# -- the Image button ---------------------------------------------------------------------------

def test_the_image_button_comes_with_the_pictures(shared_win, tmp_path) -> None:
    from PySide6.QtGui import QImage

    wb = shared_win.workbench
    before = list(wb._image_paths)
    pic = tmp_path / "a.png"
    im = QImage(20, 20, QImage.Format.Format_RGB32)
    im.fill(0)
    im.save(str(pic))
    try:
        wb.set_images([])
        assert wb.btn_mode_image.isHidden()
        wb.set_images([pic])
        assert not wb.btn_mode_image.isHidden()
    finally:
        wb.set_images(before)


# -- keyboard shortcuts -------------------------------------------------------------------------

@pytest.fixture
def keys(app, tmp_path, monkeypatch):
    import ui.dialogs.shortcut_editor_dialog as sed
    from core.settings import SettingsStore

    dlg = sed.ShortcutEditorDialog(SettingsStore(tmp_path / "settings.json"))
    told = []

    def _use(command: str, chord: str) -> str:
        class Press(sed.KeyCaptureDialog):
            def exec(self):  # noqa: A003
                self._show_keys(chord)
                told.append(self.lbl_state.text())
                return QDialog.DialogCode.Accepted

        with monkeypatch.context() as m:
            m.setattr(sed, "KeyCaptureDialog", Press)
            dlg._change(command)
        return told[-1]

    yield dlg, _use
    dlg.deleteLater()


def _shared(dlg) -> tuple[str, list[str]]:
    now: dict[str, list[str]] = {}
    for cid, chord in dlg._effective_map().items():
        if chord:
            now.setdefault(chord, []).append(cid)
    return max(now.items(), key=lambda kv: len(kv[1]))


def test_confirming_the_same_keys_changes_nothing(keys) -> None:
    dlg, use = keys
    chord, commands = _shared(dlg)
    assert len(commands) > 1
    before = dlg._effective_map()
    use(commands[0], chord)
    assert dlg._effective_map() == before


def test_every_command_that_loses_its_keys_is_named(keys) -> None:
    from contracts.commands import COMMAND_BY_ID
    from ui.dialogs.shortcut_editor_dialog import name_of

    dlg, use = keys
    chord, commands = _shared(dlg)
    said = use("file.export_project", chord)
    assert all(name_of(COMMAND_BY_ID[c].label) in said for c in commands), said
    assert "They will have none" in said


# -- what leaves the computer -------------------------------------------------------------------

@pytest.mark.parametrize("host, here", (
    ("localhost:11434", True), ("127.0.0.1:11434", True), ("[::1]:11434", True), ("::1", True), ("LOCALHOST", True),
    ("[2001:db8::1]:11434", False), ("2001:db8::1", False), ("192.168.1.9:11434", False), ("localhost.example.com", False),
    ("", False),
))
def test_only_this_computer_counts_as_this_computer(host, here) -> None:
    from ui.ai_studio_parts import on_this_computer

    assert on_this_computer(host) is here


# -- Recover unsaved work -----------------------------------------------------------------------

def test_discard_says_all_and_asks_first(app, monkeypatch) -> None:
    from ui.dialogs import RecoveryDialog

    asked = []
    answer = {"say": QMessageBox.StandardButton.No}
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: (asked.append(a[2]), answer["say"])[1])
    dlg = RecoveryDialog(["src/a.c", "notes.txt"])
    assert dlg.btn_discard.text() == "Discard all"
    dlg.rows[0].tick.setChecked(False)
    dlg.btn_discard.click()
    assert len(asked) == 1 and "2 saved copies" in asked[0] and dlg._choice == "cancel" and dlg.result() == 0
    answer["say"] = QMessageBox.StandardButton.Yes
    dlg.btn_discard.click()
    assert dlg._choice == "discard"
    dlg.deleteLater()


# -- the strip of slides ------------------------------------------------------------------------

def test_the_strip_stays_where_the_teacher_scrolled_it(app) -> None:
    from contracts.view_states import SlideSummary
    from ui.widgets.mini_filmstrip import MiniFilmstrip

    slides = [SlideSummary(i, f"Slide {i}") for i in range(1, 31)]
    strip = MiniFilmstrip(large=True)
    strip.resize(500, strip.height())
    strip.show()
    strip.set_slides(slides, 1)
    _pump()
    bar = strip.horizontalScrollBar()
    bar.setValue(bar.maximum())
    strip.set_slides(list(slides), 1)  # a build step or a blank: same slides, same place
    assert bar.value() == bar.maximum()
    strip.set_slides(slides, 2)
    assert bar.value() < bar.maximum()
    strip.deleteLater()


# -- long names in a row ------------------------------------------------------------------------

def test_a_long_name_ends_in_dots_not_in_half_a_letter(themed) -> None:
    from ui.widgets.card_rows import CardRow

    long = "A very long name that a student typed into the box on the phone"
    row = CardRow("film", long, "Short")
    row.resize(240, 52)
    row.show()
    _pump()
    assert row.lbl_title.text() == long and row.lbl_title.toolTip() == long, "nothing else changes"
    shown = row.lbl_title.shown_text()
    assert shown.endswith("…") and row.lbl_title.fontMetrics().horizontalAdvance(shown) <= row.lbl_title.width()
    assert row.lbl_line.shown_text() == "Short"
    ink = row.lbl_title.grab().toImage()
    edge = [ink.pixelColor(ink.width() - 1, y) for y in range(ink.height())]
    assert len({c.name() for c in edge}) == 1, "no letter runs into the edge"
    row.close()


# -- with the keyboard only ---------------------------------------------------------------------

def test_new_keys_can_be_confirmed_without_the_mouse(app) -> None:
    from ui.dialogs.settings_dialog import KeyCaptureDialog

    dlg = KeyCaptureDialog("Run", "F5")
    dlg.show()
    QTest.keyClick(dlg, Qt.Key.Key_F7)
    assert dlg.chord == "F7" and dlg.isVisible()
    QTest.keyClick(dlg, Qt.Key.Key_Return)
    assert dlg.result() == QDialog.DialogCode.Accepted and dlg.chord == "F7"
    assert "Enter" in dlg.btn_use.toolTip()
    dlg.deleteLater()


def test_every_text_box_has_a_name_for_a_screen_reader(app, tmp_path) -> None:
    from PySide6.QtGui import QAccessible
    from PySide6.QtWidgets import QLineEdit

    from application.equation_history import EquationHistoryService
    from ui.equation_history import EquationHistoryDialog

    svc = EquationHistoryService(lambda: tmp_path)
    svc.record("typed", "x^{2}", display=False)
    dlg = EquationHistoryDialog(svc, lambda: "", lambda _id: True)
    for box in dlg.findChildren(QLineEdit):
        said = QAccessible.queryAccessibleInterface(box).text(QAccessible.Text.Name)
        assert said, box.text()
    dlg.deleteLater()
