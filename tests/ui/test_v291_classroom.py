"""v2.9.1 stage 5: what students see: the spotlight, joining, polls and Pause & Predict."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage
from PySide6.QtWidgets import QApplication, QLabel

from application.classroom_share import ShareViewState
from application.pause_predict import PredictViewState
from contracts.settings_schema import SETTINGS_TABLE
from domain.annotations import SpotlightConfig
from domain.polls import PollResults
from theme.palette import register_bundled_fonts
from theme.tokens import ThemeTokens
from ui import chrome

PROJECTOR = QRect(0, 0, 1920, 1080)
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _colours_and_fonts(app, monkeypatch):
    """The app's own, whichever test ran before."""
    register_bundled_fonts()
    monkeypatch.setitem(chrome._LAST, "colors", ThemeTokens.load(ROOT / "design" / "design_tokens.json").colors("dark"))
    before = app.font()
    app.setFont(QFont("Google Sans Flex"))
    yield
    app.setFont(before)


def _pump(n: int = 5) -> None:
    for _ in range(n):
        QApplication.processEvents()


# -- spotlight ---------------------------------------------------------------------

def test_the_spotlight_has_no_ring_and_a_wide_edge_unless_asked_otherwise() -> None:
    cfg = SpotlightConfig()
    specs = {s.key: s for s in SETTINGS_TABLE}
    feather = specs["annotation.spotlight_feather_px"]
    assert not cfg.ring and specs["annotation.spotlight_ring"].default is False
    assert cfg.feather_px == feather.default >= 100 and feather.maximum >= 200


def test_the_fade_has_no_step_in_it() -> None:
    from domain.annotations import spotlight_fade

    inner, outer, stops = spotlight_fade(150.0, 110)
    assert inner == pytest.approx(95) and outer == pytest.approx(205)
    places, darks = zip(*stops)
    assert places[0] == 0.0 and places[-1] == 1.0 and darks[0] == 0.0 and darks[-1] == 1.0
    assert list(darks) == sorted(darks) and darks[1] < 0.2 and darks[-2] > 0.8, "it starts and ends gently"
    inner, outer, _stops = spotlight_fade(40.0, 110)
    assert 0 < inner < 40 < outer, "a small light keeps a clear middle"
    assert spotlight_fade(150.0, 0)[:2] == (150.0, 150.0)
    soft = SpotlightConfig().feather_px
    shares = {round(spotlight_fade(r, soft)[0] / r, 2) for r in (60.0, 150.0, 260.0)}
    assert len(shares) == 1 and 0.5 < shares.pop() < 0.7, "small and large lights look equally soft"


def test_the_painted_edge_goes_from_clear_to_dark_without_a_line(shared_win) -> None:
    ov = shared_win.stage.stage_overlay
    sprite, half = ov._ensure_spotlight_sprite(150.0, 110.0)
    assert isinstance(sprite, QImage)
    dpr = sprite.devicePixelRatio()
    mid = sprite.height() // 2
    row = [sprite.pixelColor(int((half + r) * dpr), mid).alpha() for r in range(0, 208, 6)]
    assert row[0] == 0 and row[-1] >= 254
    steps = [b - a for a, b in zip(row, row[1:])]
    assert min(steps) >= 0 and max(steps) <= 24, steps


def test_a_saved_old_soft_edge_becomes_the_new_one(shared_win) -> None:
    s = shared_win.controller.settings
    old = s.get("annotation.spotlight_feather_px")
    try:
        for saved, wanted in ((28, SpotlightConfig().feather_px), (0, 0), (60, 60)):
            s.set("annotation.spotlight_feather_px", saved)
            shared_win._apply_all_settings_and_theme()
            assert shared_win.stage.stage_overlay.spotlight_machine.config.feather_px == wanted
    finally:
        s.set("annotation.spotlight_feather_px", old)
        shared_win._apply_all_settings_and_theme()


# -- question cards ----------------------------------------------------------------

@pytest.fixture
def predict_card(app):
    from ui.pause_predict import PredictCardWindow

    card = PredictCardWindow()
    card.apply(PredictViewState(active=True, question="What does this program print?", options=("[12, 8, 42]", "[8, 12, 42]", "It crashes"),
                                letters=("A", "B", "C"), total=19, students=31, phones=True))
    card.apply_colors(chrome.current_colors())
    card.show_on(PROJECTOR)
    _pump()
    yield card
    card.close()


def test_the_answers_are_rows_and_as_large_as_before(predict_card) -> None:
    rows = predict_card.options.rows()
    assert [(r.letter, r.text) for r in rows] == [("A", "[12, 8, 42]"), ("B", "[8, 12, 42]"), ("C", "It crashes")]
    assert all(a.rect.bottom() < b.rect.top() for a, b in zip(rows, rows[1:]))
    assert all(r.rect.width() == predict_card.options.width() for r in rows)
    h = predict_card.height()
    assert QFontMetricsF(predict_card.lbl_question.font()).height() >= h * 0.095, "2.9.0 had 9.5 % of the height"
    assert QFontMetricsF(predict_card.options.font_now()).height() >= h * 0.085
    assert "A: [12, 8, 42]" in predict_card.options.accessibleDescription()


def test_the_card_says_how_many_have_answered(predict_card) -> None:
    assert "19 of 31 answered" in predict_card.lbl_hint.text()


RESULTS = PollResults("p", "predict", "Worst case of bubble sort?", ("O(n\u00b2)", "O(n log n)", "O(n)"),
                      (("O(n\u00b2)", 18), ("O(n log n)", 6), ("O(n)", 4)), 28, True, True)


def test_a_bar_is_as_long_as_its_share_of_the_votes(app) -> None:
    from ui.polls import PollCardWindow

    card = PollCardWindow()
    try:
        card.apply_colors(chrome.current_colors())
        card.apply(RESULTS, joined=31)
        card.show_on(PROJECTOR)
        _pump()
        _font, rows = card.bars.layout_rows()
        for row, votes in zip(rows, (18, 6, 4)):
            assert row.bar_rect.width() == pytest.approx(row.track.width() * votes / 28, abs=1)
        assert card.lbl_count.isVisible() and card.lbl_count.text() == "28 of 31 answered"
    finally:
        card.close()


def test_the_right_answer_is_green_and_says_so(app) -> None:
    from ui.pause_predict import PredictCardWindow

    card = PredictCardWindow()
    try:
        card.apply_colors(chrome.current_colors())
        st = PredictViewState(active=True, question="Q", options=("1", "2"), letters=("A", "B"), revealed=True, counts=(3, 5),
                              shown=(3, 5), total=8, matched=1, match_text="2")
        card.apply(st)
        card.show_on(PROJECTOR)
        _pump()
        assert card.bars.right == 1
        img = card.bars.grab().toImage()
        k = img.devicePixelRatio()
        _font, rows = card.bars.layout_rows()
        (blue, green) = (img.pixelColor(int((r.bar_rect.right() - r.bar_rect.height()) * k), int(r.bar_rect.center().y() * k)) for r in rows)
        assert blue.blue() > blue.green() and green.green() > green.blue()
        card.apply(replace(st, matched=None))
        assert card.bars.right is None
    finally:
        card.close()


# -- joining -------------------------------------------------------------------------

def test_the_join_page_has_three_steps_and_nothing_smaller_than_before(app) -> None:
    from ui.share_join_slide import JoinSlideWindow

    win = JoinSlideWindow()
    try:
        win.set_state(ShareViewState(True, "192.168.1.20", 8080, "482193", "http://192.168.1.20:8080/"), [[True, False] * 15] * 29)
        win.apply_colors(chrome.current_colors())
        win.show_on(PROJECTOR)
        _pump()
        text = "\n".join(lbl.text() for lbl in win.findChildren(QLabel) if lbl.isVisible())
        for line in ("Join this class", "Join the classroom Wi-Fi", "Scan the code with your phone camera",
                     "Or open the address and type the PIN", "PIN", "482 193", "192.168.1.20:8080"):
            assert line in text, line
        assert "http" not in win.lbl_url.text() and win.lbl_url.accessibleName().startswith("http://")
        assert win.lbl_url.font().pixelSize() >= 113 and win.lbl_pin.font().pixelSize() >= 180
        assert min(win.qr.width(), win.qr.height()) >= 700
        for lbl in win.findChildren(QLabel):
            if lbl.isVisible():
                assert QFontMetricsF(lbl.font()).horizontalAdvance(lbl.text()) <= lbl.width() + 1, lbl.text()
                assert win.rect().contains(QRect(lbl.mapTo(win, lbl.rect().topLeft()), lbl.size())), lbl.text()
        assert QColor(chrome.current_colors()["bg"]) == win.grab().toImage().pixelColor(4, 4)
    finally:
        win.close()
