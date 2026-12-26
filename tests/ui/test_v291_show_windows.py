"""v2.9.1 stage 4.3: the small windows around a show, as drawn."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QToolButton, QWidget

from application.preflight_service import CheckResult, Severity
from contracts.view_states import PresentationViewState, SlideSummary, TimerState
from domain.cues import Cue, CueKind
from ui.widgets.dialog_shell import DialogShell


def _pump(n: int = 5) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _words(w) -> str:
    return "\n".join(lbl.text() for lbl in w.findChildren(QLabel) if lbl.isVisibleTo(w))


def _nothing_cut(w: QWidget) -> None:
    for b in [*w.findChildren(QPushButton), *w.findChildren(QLabel)]:
        if b.isVisibleTo(w) and b.text() and not getattr(b, "wordWrap", bool)():
            assert b.width() >= b.minimumSizeHint().width(), b.text()


# -- Rehearsal check -------------------------------------------------------------

RESULTS = (
    CheckResult("displays", "Projector", Severity.AMBER, "No second screen found.", "Connect it, then check again."),
    CheckResult("deck", "Slides", Severity.GREEN, "4 slides"),
    CheckResult("timer", "Lecture timer", Severity.AMBER, "No length set.", "Set one in Settings.", "file.settings"),
    CheckResult("toolchain", "C compiler", Severity.RED, "Not found.", "Choose one.", "run.select_toolchain"),
)


@pytest.fixture
def rehearsal(shared_win):
    from ui.dialogs.preflight_dialog import PreflightDialog

    ran = []
    d = PreflightDialog(shared_win, lambda: iter(RESULTS), run_command=ran.append)
    d.ran = ran
    d.show()
    d.run()
    _pump()
    yield d
    d.close()


def test_rehearsal_says_what_is_ready_and_what_is_not(rehearsal) -> None:
    assert isinstance(rehearsal, DialogShell) and rehearsal.windowTitle() == "Rehearsal check"
    assert rehearsal.lbl_summary.text() == "1 thing is ready. 2 need a look. 1 must be fixed."
    assert [c.chip.text() for c in rehearsal.card_widgets()] == ["Check", "Ready", "Check", "Fix"]
    text = _words(rehearsal)
    assert "No second screen found. Connect it, then check again." in text
    assert rehearsal.btn_run.text() == "Check again"
    _nothing_cut(rehearsal)


def test_a_check_that_can_be_fixed_here_has_a_button_that_says_where(rehearsal) -> None:
    buttons = {c.result.id: c.btn_fix for c in rehearsal.card_widgets()}
    assert buttons["displays"] is None and buttons["deck"] is None
    assert buttons["timer"].text() == "Settings" and buttons["toolchain"].text() == "Choose compiler"
    buttons["toolchain"].click()
    assert rehearsal.ran == ["run.select_toolchain"]


# -- Ready to present --------------------------------------------------------------

def test_ready_to_present_can_start_the_show(shared_win) -> None:
    from ui.widgets.ready_to_present import ReadyToPresentDialog

    d = ReadyToPresentDialog(shared_win, RESULTS)
    d.show()
    _pump()
    started = []
    d.present_requested.connect(lambda: started.append(1))
    assert isinstance(d, DialogShell) and "You can still present with things left to check." in _words(d)
    assert d.btn_present.text() == "Present now"
    _nothing_cut(d)
    d.btn_present.click()
    assert started == [1] and not d.isVisible()


def test_a_long_line_wraps_instead_of_being_cut(shared_win) -> None:
    from ui.widgets.ready_to_present import ReadyToPresentDialog

    long = "No second screen was found, so students will see this one. " * 3
    d = ReadyToPresentDialog(shared_win, [CheckResult("projector", "Projector", Severity.AMBER, long), *RESULTS[1:]])
    d.show()
    _pump()
    try:
        for row in d.rows.values():
            line = row.lbl_line
            assert line.height() >= line.heightForWidth(line.width()), line.text()
        assert d.btn_present.geometry().bottom() < d.height()
    finally:
        d.close()


# -- Lecture cues --------------------------------------------------------------------

@pytest.fixture
def cues(shared_win):
    from ui.cue_ui import CueListDialog

    svc = shared_win.controller.cues
    old = svc.cues
    for c in old:
        svc.remove(c.id)
    svc.add(Cue(id="a", slide=2, build_step=2, kind=CueKind.RUN_FILE, file="src/main.c"))
    svc.add(Cue(id="b", slide=2, build_step=2, kind=CueKind.WORKBENCH_MODE, mode="board"))
    svc.add(Cue(id="c", slide=4, kind=CueKind.OPEN_FILE, file="src/gone.c"))
    d = CueListDialog(shared_win, shared_win.cue_ui)
    d.show()
    _pump()
    yield d, svc
    d.close()
    for c in svc.cues:
        svc.remove(c.id)
    for c in old:
        svc.add(c)


def test_lecture_cues_are_rows_that_say_what_happens_and_when(cues) -> None:
    d, svc = cues
    assert isinstance(d, DialogShell) and d.list.count() == len(svc.rows()) == 3
    text = _words(d)
    assert "A cue is a reminder tied to a slide: it opens the file, line or view you planned for it." in text
    assert "Slide 2, step 2" in text and "Slide 4" in text
    first = d.list.itemWidget(d.list.item(0))
    assert first.lbl_title.text() == "Run main.c" and "Show the whiteboard" in text
    broken = d.list.itemWidget(d.list.item(2))
    assert broken.chip.text() == "Broken" and "Slide 4" in broken.lbl_line.text() and len(broken.lbl_line.text()) > 10
    assert "Slide 2" in d.list.item(0).data(Qt.ItemDataRole.AccessibleTextRole)


def test_every_action_on_a_cue_is_in_its_menu_and_works_without_a_mouse(cues) -> None:
    d, svc = cues
    row = d.list.itemWidget(d.list.item(1))
    assert row.btn_more.accessibleName().startswith("More for")
    menu = d.menu_for("b")
    assert [a.text() for a in menu.actions() if not a.isSeparator()] == ["Edit", "Move up", "Move down", "Delete"]
    d.list.setCurrentRow(0)
    d.list.setFocus()
    QTest.keyClick(d.list, Qt.Key.Key_Delete)
    assert [r.cue.id for r in svc.rows()] == ["b", "c"] and d.list.count() == 2


def test_moving_a_cue_keeps_it_selected(cues) -> None:
    d, svc = cues
    d._select("b")
    d._move(-1)
    assert [r.cue.id for r in svc.rows()][:2] == ["b", "a"] and d.selected_id() == "b"


# -- Edit cue ----------------------------------------------------------------------------

def _edit(win, cue):
    from ui.cue_ui import CueEditDialog

    d = CueEditDialog(win, cue, slide_count=4, files=["src/main.c"], checkpoints=[])
    d.show()
    _pump()
    return d


def test_edit_cue_shows_only_the_fields_its_action_needs(shared_win) -> None:
    d = _edit(shared_win, Cue(id="x", slide=3, build_step=2, kind=CueKind.RUN_FILE, file="src/main.c", label="Run it"))
    try:
        assert isinstance(d, DialogShell) and d.windowTitle() == "Edit cue"
        text = _words(d)
        for word in ("Slide", "After step", "What should happen", "File", "Button text"):
            assert word in text, word
        assert "Lines" not in text and "Checkpoint" not in text and not d.spin_x.isVisible()
        d.combo_kind.setCurrentIndex(d.combo_kind.findData(CueKind.SPOTLIGHT))
        _pump()
        assert d.spin_x.isVisible() and not d.combo_file.isVisible()
        _nothing_cut(d)
    finally:
        d.close()


def test_delete_is_only_for_a_cue_that_exists(shared_win) -> None:
    d = _edit(shared_win, Cue(id="", slide=1, kind=CueKind.RUN_FILE, file="src/main.c"))
    assert d.windowTitle() == "Add a cue" and not d.btn_delete.isVisible()
    d.close()
    d = _edit(shared_win, Cue(id="x", slide=1, kind=CueKind.RUN_FILE, file="src/main.c"))
    assert d.btn_delete.isVisible()
    d.btn_delete.click()
    assert d.result() == d.DELETED != QDialog.DialogCode.Accepted
    d.close()


# -- Go to slide ---------------------------------------------------------------------------

def test_go_to_slide_lists_every_slide_with_its_number(shared_win) -> None:
    from ui.slide_badges import GoToSlideDialog

    slides = [SlideSummary(i, t) for i, t in enumerate(("Sorting", "Bubble Sort: the invariant", "Quick Sort", "Timing"), 1)]
    d = GoToSlideDialog(slides, 2, shared_win)
    try:
        d.show()
        _pump()
        assert isinstance(d, DialogShell) and d.filter.placeholderText() == "Slide number or title"
        assert d.selected_slide() == 2 and all(not d.list.item(i).icon().isNull() for i in range(4))
        assert d.btn_go.text() == "Go"
        QTest.keyClicks(d.filter, "quick")
        QTest.keyClick(d.filter, Qt.Key.Key_Return)
        assert d.result() == QDialog.DialogCode.Accepted and d.selected_slide() == 3
    finally:
        d.close()


# -- Stage Mode's controls -------------------------------------------------------------------

def test_a_key_on_the_projector_never_presses_a_pill_button(shared_win) -> None:
    from PySide6.QtCore import QRect

    smw = shared_win.stage_mode_window
    smw.enter_on_geometry(QRect(0, 0, 640, 480))
    _pump()
    try:
        assert smw.focusWidget() in (None, smw)
        assert not smw.btn_prev.focusPolicy() & Qt.FocusPolicy.ClickFocus
    finally:
        smw.close()


def test_the_stage_pill_is_quiet_and_complete(shared_win) -> None:
    smw = shared_win.stage_mode_window
    smw.apply_state(PresentationViewState(deck_name="d", slide_index=2, slide_count=4, timer=TimerState(elapsed_s=760)))
    assert smw.lbl_slide.text() == "2 of 4" and smw.pill.height() == 48
    names = [b.accessibleName() for b in (smw.btn_prev, smw.btn_next, smw.btn_source, smw.btn_annot, smw.btn_spot,
                                         smw.btn_goto, smw.btn_exit)]
    assert all(names) and len(set(names)) == 7
    for b in (smw.btn_source, smw.btn_annot, smw.btn_spot, smw.btn_goto, smw.btn_exit):
        assert isinstance(b, QToolButton) and b.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
        assert not b.icon().isNull() and b.toolTip()
    xs = [w.mapTo(smw.pill, QPoint(0, 0)).x() for w in (smw.btn_prev, smw.lbl_slide, smw.btn_next, smw.btn_source,
                                                      smw.btn_annot, smw.btn_spot, smw.btn_goto, smw.lbl_timer, smw.btn_exit)]
    assert xs == sorted(xs)
    asked = []
    smw.goto_requested.connect(lambda: asked.append(1))
    real, shared_win._prompt_goto_slide = shared_win._prompt_goto_slide, lambda: None
    try:
        smw.btn_goto.click()
    finally:
        shared_win._prompt_goto_slide = real
    assert asked == [1]
