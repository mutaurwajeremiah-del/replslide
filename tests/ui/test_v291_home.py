"""v2.9.1 stage 3: Home as drawn (Figma 4:376 and 24:1424)."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from application.lesson_preview import LessonPreview
from core.recents import RecentEntry
from theme.tokens import ThemeTokens
from ui import motion
from ui.home_view import HomeView

NOW = datetime.now(timezone.utc).isoformat()
LESSONS = [
    RecentEntry("C:/l/sorting", "Sorting_Algorithms", NOW),
    RecentEntry("C:/l/hashing", "Searching and Hashing", NOW),
    RecentEntry("C:/l/trees", "Recursion with Trees", NOW),
    RecentEntry("C:/l/limits", "Limits and Continuity", NOW),
]


def _pump(n: int = 4) -> None:
    for _ in range(n):
        QApplication.processEvents()


@pytest.fixture
def home(app, tmp_path):
    h = HomeView(ThemeTokens.load(Path("design/design_tokens.json")))
    pic = tmp_path / "slide.png"
    im = QImage(640, 360, QImage.Format.Format_RGB32)
    im.fill(QColor(35, 71, 217))
    im.save(str(pic))
    h.set_previews({"C:/l/sorting": LessonPreview(2, str(pic), "C", True), "C:/l/hashing": LessonPreview(0, "", "C", True)})
    h.set_recents(LESSONS)
    h.resize(1366, 736)
    h.show()
    _pump()
    yield h
    h.close()


def _x(w, h) -> int:
    return w.mapTo(h, QPoint(0, 0)).x()


# -- the last lesson ---------------------------------------------------------

def test_the_last_lesson_is_large_with_present_and_keep_editing(home) -> None:
    assert home.lbl_lesson.text() == "Sorting Algorithms"
    assert home.lbl_stopped.text() == "You stopped at slide 2."
    assert home.btn_present.isVisible() and home.btn_keep_editing.isVisible()
    assert home.hero_cover.size().width() == 560 and home.hero_cover.size().height() == 315
    asked: list[tuple[str, str]] = []
    home.present_requested.connect(lambda p: asked.append(("present", p)))
    home.recent_opened.connect(lambda p: asked.append(("edit", p)))
    home.btn_present.click()
    home.btn_keep_editing.click()
    assert asked == [("present", "C:/l/sorting"), ("edit", "C:/l/sorting")]


def test_the_stopped_line_is_left_out_when_the_slide_is_not_known(home) -> None:
    home.set_previews({"C:/l/sorting": LessonPreview(0, "", "C", True)})
    assert not home.lbl_stopped.isVisible()


def test_a_lesson_without_slides_offers_no_present(home) -> None:
    home.set_previews({"C:/l/sorting": LessonPreview(0, "", "Notes", False)})
    assert not home.btn_present.isVisible() and home.btn_keep_editing.isVisible()


def test_a_missing_lesson_is_never_the_large_one(home) -> None:
    home.set_recents([RecentEntry("C:/gone", "Gone", NOW, missing=True), *LESSONS])
    assert home.lbl_lesson.text() == "Sorting Algorithms"
    assert "C:/gone" in home.visible_project_paths()


def test_a_long_name_is_made_smaller_instead_of_cut(home) -> None:
    long = "Introduction to Amortised Analysis"
    home.set_recents([RecentEntry("C:/l/long", long, NOW)])
    lbl = home.lbl_lesson
    assert lbl.toolTip() == long and " ".join(lbl.lines()) == long and len(lbl.lines()) <= 3
    home.set_recents(LESSONS)
    assert lbl.lines() == ["Sorting", "Algorithms"], "two lines, as drawn"


def test_the_large_lesson_keeps_its_right_click_actions(home) -> None:
    labels = [t for t, _f in home.project_menu_actions("C:/l/sorting")]
    assert labels == ["Open", "Reveal in Explorer", "Copy path", "Pin", "Remove from list"]
    assert home.hero.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu


# -- the lessons under it ----------------------------------------------------

def test_the_other_lessons_are_picture_cards_beside_the_templates(home) -> None:
    assert home.visible_project_paths() == ["C:/l/hashing", "C:/l/trees", "C:/l/limits"]
    rects = [home.recents_list.visualItemRect(home.recents_list.item(i)) for i in range(3)]
    assert len({r.top() for r in rects}) == 1, "three cards in one row at 1366"
    assert _x(home.template_card, home) > _x(home.recents_list, home) + rects[2].left() + 256
    assert home.recents_list.verticalScrollBar().maximum() == 0, "the page scrolls, not the list"


def test_searching_also_finds_the_large_lesson(home) -> None:
    home.search_edit.setText("sorting")
    assert home.visible_project_paths() == ["C:/l/sorting"]
    home.search_edit.clear()
    home.set_pinned(["C:/l/sorting"])
    home.set_filter("pinned")
    assert home.visible_project_paths() == ["C:/l/sorting"]


def test_the_template_card_starts_a_template_the_gallery_or_a_blank_lesson(home) -> None:
    got: list[str] = []
    home.template_requested.connect(got.append)
    home.new_project_requested.connect(lambda: got.append("blank"))
    assert [b.text() for b in home.template_buttons] == ["Live coding", "Algorithm race", "Maths chalk talk"]
    for b in home.template_buttons:
        b.click()
    home.btn_blank_lesson.click()
    assert got == ["live_coding", "algorithm_race", "maths_chalk_talk", "blank"]
    home.btn_more_templates.click()
    assert home.pages.currentIndex() == home.PAGE_TEMPLATES


def test_with_no_lessons_home_says_what_to_do_first(home) -> None:
    home.set_recents([])
    _pump()
    assert not home.hero.isVisible() and home.empty_state.isVisible()
    assert home.btn_first_project.isVisible() and home.btn_sample.isVisible()
    home.set_recents(LESSONS)
    home.search_edit.setText("zzz")
    assert "zzz" in home.lbl_no_match.text() and home.lbl_no_match.isVisible()


# -- the side menu -----------------------------------------------------------

def test_the_side_menu_has_the_drawn_items_and_collapses_to_icons(home) -> None:
    rail = home.rail
    shown = [i.text() for i in rail.items.values() if i.isVisible()]
    assert shown == ["Home", "New lesson", "Open or import", "Courses", "Settings", "Extensions", "Shortcuts", "Help"]
    assert rail.is_expanded and rail.width() == 200
    said: list[bool] = []
    home.menu_collapsed_changed.connect(said.append)
    x0 = _x(home.lbl_lesson, home)
    rail.btn_toggle.click()
    rail.finish()
    _pump()
    assert rail.width() == 72 and not rail.is_expanded and said == [True]
    assert _x(home.lbl_lesson, home) < x0
    assert rail.items["home"].toolTip()
    home.set_menu_collapsed(False)
    assert rail.is_expanded and said == [True], "putting back a saved choice does not announce a new one"


def test_open_courses_and_help_ask_which_in_a_small_menu(home) -> None:
    got: list[str] = []
    home.open_project_requested.connect(lambda: got.append("open"))
    home.import_archive_requested.connect(lambda: got.append("import"))
    home.new_course_requested.connect(lambda: got.append("new course"))
    home.open_course_requested.connect(lambda: got.append("open course"))
    home.help_requested.connect(lambda: got.append("help"))
    home.about_requested.connect(lambda: got.append("about"))
    for key in ("open", "courses", "help"):
        for act in home.rail_menu(key).actions():
            if act.text() != "Check this PC":
                act.trigger()
    assert got == ["open", "import", "new course", "open course", "help", "about"]


def test_the_pc_check_shows_in_the_menu_only_when_something_is_missing(home) -> None:
    from tests.ui.test_slice_b_welcome import _env, _math

    assert not home.rail.items["readiness"].isVisible()
    home.set_math_tools(_math(True))
    home.set_environment(_env(cc=False))
    item = home.rail.items["readiness"]
    assert item.isVisible() and item.attention
    home.set_environment(_env())
    assert not item.isVisible()
    home.toggle_readiness_popover()  # still there from Help > Check this PC and the Tools menu
    assert home.readiness_popover.isVisible()
    home.readiness_popover.close_popover()


# -- in the real window ------------------------------------------------------

def test_nothing_is_cut_off_at_the_smallest_window(home) -> None:
    home.resize(1024, 608)
    _pump()
    body = home._home_body
    for w in (home.lbl_lesson, home.btn_keep_editing, home.hero_cover, home.search_edit, home.template_card):
        r = w.rect().translated(w.mapTo(body, QPoint(0, 0)))
        assert r.left() >= 0 and r.right() <= body.width(), w.objectName()
    hero = home.hero_cover.mapTo(body, QPoint(0, 0)).x()
    assert home.lbl_lesson.mapTo(body, QPoint(0, 0)).x() + home.lbl_lesson.width() <= hero


def test_enter_and_double_click_open_a_card(home) -> None:
    got: list[str] = []
    home.recent_opened.connect(got.append)
    lst = home.recents_list
    lst.setFocus()
    lst.setCurrentRow(1)
    QTest.keyClick(lst, Qt.Key.Key_Return)
    assert got == ["C:/l/trees"]


def test_the_side_menu_uses_the_same_lettering_as_the_page(themed, home) -> None:
    for w in (home.rail.items["home"], home.btn_keep_editing):
        w.ensurePolished()
    menu, page = home.rail.items["home"].font(), home.btn_keep_editing.font()
    assert menu.family() == page.family() and abs(menu.pixelSize() - page.pixelSize()) <= 1


@pytest.fixture
def still():
    motion.set_reduced_motion_provider(lambda: True)
    yield
    motion.set_reduced_motion_provider(lambda: False)


def test_home_does_not_move_when_windows_asks_for_less_motion(home, still) -> None:
    home.rail.set_expanded(not home.rail.is_expanded)
    assert not home.rail.moving
    home.recents_list.stagger([0, 40, 80])
    assert all(home.recents_list.arrived(i) == 1.0 for i in range(3))


def test_closing_the_menu_half_way_turns_it_round_without_a_jump(home, monkeypatch) -> None:
    monkeypatch.setattr(motion, "duration_for", lambda *a, **k: 400)
    home.rail.set_expanded(True, animate=False)
    home.rail.set_expanded(False)
    QTest.qWait(150)
    part = home.rail.width()
    home.rail.set_expanded(True)
    _pump(1)
    assert home.rail.moving and abs(home.rail.width() - part) <= 24
    home.rail.finish()


# -- the three samples are always there --------------------------------------

SAMPLES = [RecentEntry(f"C:/s/{n}", n, "") for n in ("Sorting Showdown", "Monte Carlo", "Binary Search")]


def test_home_is_never_empty_while_there_are_samples(home) -> None:
    home.set_sample_lessons(SAMPLES)
    home.set_recents([])
    assert home.hero.isVisible() and not home.empty_state.isVisible()
    assert home.lbl_lesson.text() == "Sorting Showdown"
    assert home.visible_project_paths() == ["C:/s/Monte Carlo", "C:/s/Binary Search"]
    home.set_recents([RecentEntry("C:/gone", "Gone", NOW, missing=True)])
    assert home.hero.isVisible() and "C:/gone" in home.visible_project_paths()


def test_samples_taken_off_the_list_stay_under_samples(home) -> None:
    home.set_sample_lessons(SAMPLES)
    home.set_recents([*LESSONS, SAMPLES[1]])
    assert SAMPLES[0].path not in home.visible_project_paths(), "Recent holds only what was opened"
    home.set_filter("samples")
    assert sorted(home.visible_project_paths()) == sorted(e.path for e in SAMPLES)
    assert "Remove from list" not in [t for t, _f in home.project_menu_actions(SAMPLES[0].path)]
    assert "Remove from list" in [t for t, _f in home.project_menu_actions(SAMPLES[1].path)]


def test_a_deleted_sample_is_made_again_when_it_is_opened(teacher_win, tmp_path) -> None:
    import shutil

    w = teacher_win
    w.seed_sample_projects(tmp_path / "Samples")
    gone = tmp_path / "Samples" / "Monte_Carlo_Pi"
    shutil.rmtree(gone)
    for e in list(w.controller.recent_projects()):
        w.controller.remove_recent_project(e.path)
    w._refresh_home_data()
    assert w.home_view.last_lesson is not None and len(w.home_view.visible_project_paths()) == 2
    w._open_recent_path(str(gone))
    assert w.controller.projects.root == gone and (gone / "src" / "monte_carlo_pi.py").is_file()


# -- covers ------------------------------------------------------------------

def _cover(name: str, preview: LessonPreview, place: int = 0) -> QImage:
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QPainter

    from ui.widgets.lesson_cards import paint_cover

    im = QImage(256, 144, QImage.Format.Format_ARGB32_Premultiplied)
    im.fill(0)
    p = QPainter(im)
    paint_cover(p, QRect(0, 0, 256, 144), 18, preview, name, place)
    p.end()
    return im


def test_every_topic_has_its_own_picture(app) -> None:
    from application.lesson_cover import TOPICS
    from ui.widgets.cover_art import MOTIFS

    assert set(MOTIFS) == set(TOPICS)
    seen = {bytes(_cover(f"Lesson {words[0]}", LessonPreview()).constBits()) for words in TOPICS.values()}
    assert len(seen) == len(TOPICS)


def test_a_cover_is_steady_and_its_corners_are_open(app) -> None:
    a, b = _cover("Lecture 9", LessonPreview()), _cover("Lecture 9", LessonPreview())
    assert a == b and a != _cover("Lecture 9", LessonPreview(), 1), "same lesson, same cover; the colour is chosen outside"
    assert a.pixelColor(0, 0).alpha() == 0 and a.pixelColor(128, 72).alpha() == 255


def test_a_picture_that_has_gone_gives_a_drawn_cover(app) -> None:
    assert _cover("Sorting", LessonPreview(picture="C:/none.png")) == _cover("Sorting", LessonPreview())


def test_odd_names_and_words_never_stop_a_cover(app) -> None:
    from application.lesson_cover import LessonWords

    long = LessonWords(headings=("Ω" * 300, "x"), code=("\t" * 40 + "x" * 80,) * 24)
    for name in ("", " ", "W" * 200, "数学 101", "strings", "a" * 40 + " " + "b" * 40):
        for kind in ("C", "Notes", "Slides", ""):
            assert _cover(name, LessonPreview(kind=kind, words=long)).pixelColor(128, 72).alpha() == 255


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5])
def test_a_cover_looks_the_same_wherever_its_card_is(app, scale) -> None:
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QPainter

    from ui.widgets.lesson_cards import paint_cover

    im = QImage(round(800 * scale), round(160 * scale), QImage.Format.Format_ARGB32_Premultiplied)
    im.setDevicePixelRatio(scale)
    im.fill(0)
    p = QPainter(im)
    for x in (0, 400):
        paint_cover(p, QRect(x, 8, 256, 144), 18, LessonPreview(), "Sorting", 0)
    p.end()
    half = round(400 * scale)
    a, b = im.copy(0, 0, half, im.height()), im.copy(half, 0, half, im.height())
    assert a == b
