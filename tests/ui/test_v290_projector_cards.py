"""2.9.0: polls, Pause & Predict, the board and the join slide on the projector."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QFontMetricsF, QImage
from PySide6.QtWidgets import QApplication, QLabel

from application.classroom_page import render_page
from application.classroom_share import ShareViewState
from contracts.enums import WorkbenchMode
from ui.pause_predict import PredictCardWindow
from ui.share_join_slide import JoinSlideWindow

PROJECTOR = QRect(1366, 0, 1920, 1080)


def _pump(n: int = 6) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _bottom_of_text(card) -> float:
    """How far down the page the words and bars go, 0 to 1."""
    img: QImage = card.grab().toImage()
    bg = img.pixelColor(2, 2)
    for y in range(img.height() - 1, 0, -6):
        if any(img.pixelColor(x, y) != bg for x in range(0, img.width(), 7)):
            return y / img.height()
    return 0.0


@pytest.fixture
def class_win(shared_win):
    w = shared_win
    w.stage_mode_window.enter_on_geometry(PROJECTOR)
    w.stage_mode_window.showNormal()
    w.stage_mode_window.setGeometry(PROJECTOR)
    w.controller.share.start("127.0.0.1", port=0)
    _pump()
    try:
        yield w
    finally:
        w.controller.predict.end(save=False)
        w.controller.polls.end()
        w.controller.share.stop()
        w.stage_mode_window.close()
        _pump()


def _start_poll(w, options=("3", "6", "9"), question="What does this program print?"):
    w.controller.polls.start(question, "predict", list(options))
    _pump()
    return w.controller.polls.poll


# -- 3: polls --------------------------------------------------------------------

def test_a_poll_shows_its_question_and_options_on_the_projector(class_win) -> None:
    _start_poll(class_win)
    card = class_win.polls_ui.card
    assert card.isVisible() and card.geometry() == class_win.stage_mode_window.geometry()
    assert card.lbl_question.text() == "What does this program print?"
    for text in ("<b>A</b>", "3", "<b>C</b>", "9"):
        assert text in card.lbl_options.text()
    assert not card.bars.isVisible(), "no counts before Show results"


def test_show_results_puts_the_bars_on_the_projector_and_ending_takes_them_off(class_win) -> None:
    poll = _start_poll(class_win)
    poll.vote("a", 1)
    poll.vote("b", 1)
    class_win.controller.polls.reveal()
    _pump()
    card = class_win.polls_ui.card
    assert card.bars.isVisible() and [n for _l, n in card.bars.results.counts] == [0, 2, 0]
    assert not card.lbl_options.isVisible()
    class_win.controller.polls.reveal(False)
    _pump()
    assert not card.bars.isVisible() and card.lbl_options.isVisible()
    class_win.controller.polls.end()
    _pump()
    assert not card.isVisible()


def test_a_poll_with_typed_answers_tells_students_to_type(class_win) -> None:
    _start_poll(class_win, options=())
    card = class_win.polls_ui.card
    assert "type" in card.lbl_hint.text().lower() and not card.lbl_options.isVisible()


def test_pause_and_predict_does_not_also_show_the_poll_card(class_win) -> None:
    class_win.controller.predict.start("What prints?", ("1", "2"))
    _pump()
    assert class_win.predict_ui.card.isVisible() and not class_win.polls_ui.card.isVisible()


def test_no_card_covers_the_laptop_when_there_is_no_projector(shared_win) -> None:
    w = shared_win
    w.stage_mode_window.close()
    w.controller.share.start("127.0.0.1", port=0)
    try:
        _start_poll(w)
        assert not w.polls_ui.card.isVisible()
    finally:
        w.controller.polls.end()
        w.controller.share.stop()


def test_the_card_leaves_when_the_projector_is_unplugged_and_comes_back_with_it(class_win) -> None:
    w = class_win
    _start_poll(w)
    assert w.polls_ui.card.isVisible()
    w.stage_mode_window.close()  # what an unplugged cable ends in; one screen is left
    _pump()
    assert not w.polls_ui.card.isVisible(), "never full screen over the laptop"
    w.stage_mode_window.enter_on_geometry(PROJECTOR)
    _pump()
    assert w.polls_ui.card.isVisible()


def test_a_finished_question_never_comes_back_when_the_projector_view_reopens(class_win) -> None:
    w = class_win
    w.controller.predict.start("What prints?", ["1", "2"])
    _pump()
    card = w.predict_ui.card
    assert card.isVisible()
    w.controller.predict.end(save=False)
    _pump()
    assert not card.isVisible()
    w.stage_mode_window.close()
    w.stage_mode_window.enter_on_geometry(PROJECTOR)
    _pump()
    assert not card.isVisible() and not w.polls_ui.card.isVisible()


def test_a_card_shown_before_the_projector_view_stays_in_front_of_it(shared_win, monkeypatch) -> None:
    w = shared_win
    w.stage_mode_window.close()
    monkeypatch.setattr(w.display_manager, "select_stage_geometry", lambda **_k: QRect(PROJECTOR))
    w.controller.share.start("127.0.0.1", port=0)
    try:
        _start_poll(w)
        card = w.polls_ui.card
        assert card.isVisible() and card._follow is None
        raised = []
        monkeypatch.setattr(card, "raise_", lambda: raised.append(w.stage_mode_window.isVisible()))
        w.stage_mode_window.enter_on_geometry(PROJECTOR)
        _pump()
        assert card.isVisible() and card._follow is w.stage_mode_window
        assert raised and raised[-1], "brought in front after the projector view opened"
    finally:
        w.controller.polls.end()
        w.controller.share.stop()
        w.stage_mode_window.close()
        _pump()


# -- 4: Pause & Predict ----------------------------------------------------------

@pytest.mark.parametrize("size", [(1920, 1080), (1280, 720), (1024, 768)])
def test_the_question_card_fills_the_projector_with_nothing_cut(class_win, size) -> None:
    w = class_win
    w.stage_mode_window.setGeometry(1366, 0, *size)
    w.controller.predict.start("What does the program print first?", ("8 17 42", "42 17 8", "17 8 42"))
    _pump()
    card: PredictCardWindow = w.predict_ui.card
    h = card.height()
    assert h == size[1]
    assert QFontMetricsF(card.lbl_question.font()).height() > h * 0.07, "the question is large"
    assert QFontMetricsF(card.lbl_options.font()).height() > h * 0.06, "the options are large"
    assert _bottom_of_text(card) > 0.7
    for lab in card.findChildren(QLabel):
        if lab.isVisible():
            assert lab.height() >= lab.heightForWidth(lab.width()) - 1, lab.text()


def test_a_long_question_shrinks_until_all_of_it_fits(class_win) -> None:
    w = class_win
    q = "Read the loop again and think about what happens to the largest value in the array " * 3
    w.controller.predict.start(q, tuple(f"Option number {i} with quite a lot of words in it, enough to wrap" for i in range(6)))
    _pump()
    card = w.predict_ui.card
    for lab in card.findChildren(QLabel):
        if lab.isVisible():
            assert lab.height() >= lab.heightForWidth(lab.width()) - 1
            assert lab.geometry().bottom() <= card.height()


def test_result_numbers_are_whole(class_win) -> None:
    w = class_win
    w.controller.predict.start("What prints?", ("8 17 42", "42 17 8"))
    w.controller.predict.set_hands((100, 0))
    w.controller.predict.reveal()
    _pump()
    bars = w.predict_ui.card.bars
    font, places = bars.layout_rows()
    assert QFontMetricsF(font).height() > w.predict_ui.card.height() * 0.05
    for place in places:
        fm = QFontMetricsF(font)
        assert fm.horizontalAdvance(place.count_text) <= place.count_rect.width()
        assert place.count_rect.right() <= bars.width() and place.bar_rect.bottom() <= bars.height()
    assert "100 (100%)" in [p.count_text for p in places]


# -- 5: the board ----------------------------------------------------------------

def test_the_board_scene_opens_the_whiteboard_and_shows_the_drawing_at_once(class_win) -> None:
    w = class_win
    w.workbench.set_mode(WorkbenchMode.CODE)
    _pump()
    w.presenter.apply_scene("board")
    _pump()
    assert w.workbench.mode is WorkbenchMode.BOARD
    host = w.workbench.wb_host
    assert host.width() > w.workbench.stack.width() * 0.8 and host.height() > w.workbench.stack.height() * 0.6


def test_a_board_that_is_not_open_on_the_laptop_is_shown_at_its_real_size(class_win) -> None:
    w = class_win
    w.workbench.set_mode(WorkbenchMode.CODE)
    _pump()
    w._set_projector_source("whiteboard")
    _pump()
    assert w.workbench.mode is WorkbenchMode.CODE, "Students see never switches the laptop"
    (widget, _share), = w._projector_surfaces("whiteboard")
    shot = widget.grab()
    stack = w.workbench.stack
    assert shot.width() / shot.devicePixelRatio() > stack.width() * 0.8
    assert shot.height() / shot.devicePixelRatio() > stack.height() * 0.6


# -- 6: joining ------------------------------------------------------------------

def _join_window() -> JoinSlideWindow:
    st = ShareViewState(True, "192.168.137.101", 8750, "178687", "http://192.168.137.101:8750/")
    win = JoinSlideWindow()
    win.set_state(st, [[True, False] * 15] * 29)
    win.apply_colors({"surface": "white", "text": "black"})
    win.show_on(PROJECTOR)
    _pump()
    return win


def test_the_join_slide_has_a_large_address_and_pin(app) -> None:
    win = _join_window()
    try:
        assert QFontMetricsF(win.lbl_url.font()).height() > 80
        assert QFontMetricsF(win.lbl_pin.font()).height() > 130
        for lab in (win.lbl_url, win.lbl_pin, win.lbl_title):
            assert QFontMetricsF(lab.font()).horizontalAdvance(lab.text()) <= lab.width(), lab.text()
        assert min(win.qr.width(), win.qr.height()) > 500, "still easy to scan from the back"
    finally:
        win.close()


def test_the_qr_code_carries_the_pin_after_the_hash_and_nothing_else_does(class_win) -> None:
    c = class_win.controller
    st = c.share.view_state()
    seen = []
    real = c.share_qr
    c.share_qr = lambda text: (seen.append(text), real(text))[1]
    try:
        class_win.share_ui.show_join_slide()
    finally:
        c.share_qr = real
        class_win.share_ui.hide_join_slide()
    assert seen == [f"{st.url}#p={st.pin}"]
    assert st.pin not in st.url and st.pin not in class_win.share_ui.join.lbl_url.text()


def test_the_phone_page_reads_the_pin_from_the_hash_then_clears_it() -> None:
    page = render_page()
    start = page.index("location.hash")
    part = page[start - 60:start + 260]
    assert "replaceState" in part and "join(" in part
    assert "location.search" not in page, "a PIN in the query would reach the server's address line"


def test_the_board_has_paper_not_black_bars_beside_it(class_win) -> None:
    w = class_win
    w.presenter.apply_scene("board")
    _pump()
    mirror = w.stage_mode_window.mirror
    mirror.refresh()
    img = mirror.grab().toImage()
    middle = img.pixelColor(img.width() // 2 + 3, img.height() // 2 + 3)
    assert img.pixelColor(2, img.height() // 2) == middle == img.pixelColor(img.width() - 3, img.height() // 2)
