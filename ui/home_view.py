"""Home (v2.9.1): the last lesson large, the others as picture cards, and a side menu.

The template gallery and the PC check open inside the page with a back arrow, never as dialogs.
The menu bar, status bar and ribbon are hidden here (the main window hides them), and the window's
own background shows through, so the soft light by the large slide runs behind everything.
"""
from __future__ import annotations

from typing import Callable, Mapping, Optional, Sequence

from PySide6.QtCore import QEvent, QPoint, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from application import readiness as rd
from application.lesson_preview import LessonPreview, shown_name
from contracts.view_states import EnvironmentViewState, MathToolsViewState
from core.recents import RecentEntry
from theme.icons import IconProvider
from theme.tokens import ThemeTokens
from ui import chrome, motion
from ui.widgets.controls import SearchField
from ui.widgets.home_menu import HomeMenu
from ui.widgets.lesson_cards import Headline, HeroCover, LessonCards, Shelf, TemplateCard, cover_colour, cover_places
from ui.widgets.readiness import ReadinessDetailsPage, ReadinessPanel
from ui.widgets.shared_chrome import StudioPopover, ThumbnailCard, install_press_feedback

# The three templates named on Home; the others are in the gallery.
HOME_TEMPLATES = (
    ("live_coding", "code", "Live coding"),
    ("algorithm_race", "bar-chart", "Algorithm race"),
    ("maths_chalk_talk", "sigma", "Maths chalk talk"),
)
_NOTHING = LessonPreview()


class HomeView(QWidget):
    """Home / Templates / PC check, beside the side menu."""

    new_project_requested = Signal()
    open_project_requested = Signal()
    import_archive_requested = Signal()
    new_course_requested = Signal()
    open_course_requested = Signal()
    sample_project_requested = Signal()
    template_requested = Signal(str)
    present_requested = Signal(str)
    recent_opened = Signal(str)
    recent_removed = Signal(str)
    reveal_requested = Signal(str)
    pin_toggled = Signal(str, bool)
    menu_collapsed_changed = Signal(bool)
    cover_changed = Signal()
    reprobe_requested = Signal()
    env_details_requested = Signal()
    preflight_requested = Signal()
    copy_report_requested = Signal()
    settings_requested = Signal()
    extensions_requested = Signal()
    shortcuts_requested = Signal()
    help_requested = Signal()
    about_requested = Signal()

    PAGE_HOME, PAGE_TEMPLATES, PAGE_DETAILS = 0, 1, 2
    # The drawing: 1086 px of content in a 1366 px window, 32 px from the menu and 48 px from the edge.
    CONTENT, LEFT, RIGHT = 1086, 32, 48
    COVER_W = 560

    def __init__(
        self,
        tokens: ThemeTokens,
        icons: Optional[IconProvider] = None,
        parent: Optional[QWidget] = None,
        *,
        templates: Optional[Sequence[object]] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("homeView")
        self.setAccessibleName("Home screen")
        self._tokens = tokens
        self._icons = icons
        self._colors: dict[str, str] = {}
        self._entries: list[RecentEntry] = []
        self._previews: dict[str, LessonPreview] = {}
        self._pinned: set[str] = set()
        self._samples: set[str] = set()
        self._sample_lessons: list[RecentEntry] = []
        self._filter = "recent"
        self._last_list_sig: object = None
        self._last_stagger_delays: list[int] = []
        self._welcome_stagger_done = False
        self._env: Optional[EnvironmentViewState] = None
        self._math: Optional[MathToolsViewState] = None
        self._rows: list[rd.ReadinessRow] = rd.evaluate(None, None)
        if templates is None:
            from application.samples_and_templates import TEMPLATES

            templates = TEMPLATES
        self._templates = list(templates)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.rail = HomeMenu(self, collapsed_w=tokens.size("rail_collapsed"), expanded_w=tokens.size("rail_expanded"))
        self.rail.set_icons(icons)
        self.rail.set_selected("home")
        self.rail.item_clicked.connect(self._on_rail_clicked)
        self.rail.expanded_changed.connect(lambda on: self.menu_collapsed_changed.emit(not on))
        self.rail.settled.connect(self._fit)
        root.addWidget(self.rail, 0)

        self.pages = QStackedWidget(self)
        self.pages.setObjectName("homePages")
        root.addWidget(self.pages, 1)
        self.pages.addWidget(self._build_home_page())
        self.pages.addWidget(self._build_templates_page())
        self.details_page = ReadinessDetailsPage(self.pages)
        self.details_page.back_requested.connect(self.show_home_page)
        self.details_page.recheck_requested.connect(self.reprobe_requested.emit)
        self.details_page.copy_report_requested.connect(self.copy_report_requested.emit)
        self.details_page.preflight_requested.connect(self.preflight_requested.emit)
        self.pages.addWidget(self.details_page)

        self.readiness_panel = ReadinessPanel()
        self.readiness_popover = StudioPopover(
            self,
            anchor=self.rail.items["help"],
            close_on_double_outside_click=True,
            min_width=360,
            max_width=420,
        )
        self.readiness_popover.add_custom_widget(self.readiness_panel)
        self.readiness_panel.recheck_requested.connect(self.reprobe_requested.emit)
        self.readiness_panel.preflight_requested.connect(self.preflight_requested.emit)
        self.readiness_panel.details_requested.connect(self._open_details_from_popover)
        self.readiness_popover.hide()

        # Names used across the app and its tests.
        self._env_rows = self.readiness_panel.rows
        self.btn_preflight = self.readiness_panel.btn_preflight
        self.btn_reprobe = self.readiness_panel.btn_reprobe
        self.btn_env_details = self.readiness_panel.btn_details
        self.btn_new = self.rail.items["new"]

        self._apply_rows()
        self._show_lessons()

    # ------------------------------------------------------------------ build: home page
    def _build_home_page(self) -> QWidget:
        page = QScrollArea(self)
        page.setObjectName("welcomeScroll")
        page.setWidgetResizable(True)
        page.setFrameShape(QFrame.Shape.NoFrame)
        page.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page.viewport().setObjectName("welcomeViewport")
        body = QWidget(page)
        body.setObjectName("welcomeBody")
        body.installEventFilter(self)
        sides = QHBoxLayout(body)
        sides.setContentsMargins(self.LEFT, 32, self.RIGHT, 24)
        sides.setSpacing(0)
        self._column = QWidget(body)
        self._column.setObjectName("homeColumn")
        sides.addStretch(1)
        sides.addWidget(self._column)
        sides.addStretch(1)
        lay = QVBoxLayout(self._column)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._build_hero())
        lay.addWidget(self._build_empty_state())
        lay.addSpacing(45)
        lay.addWidget(self._build_lessons_header())
        lay.addSpacing(22)

        self.recents_list = LessonCards(self._column)
        # itemActivated covers double-click and Enter (itemDoubleClicked too would open it twice).
        self.recents_list.itemActivated.connect(self._open_recent_item)
        self.recents_list.installEventFilter(self)
        known = {getattr(t, "id", "") for t in self._templates}
        self.template_card = TemplateCard([c for c in HOME_TEMPLATES if c[0] in known], self._column)
        self.template_card.template_chosen.connect(self.template_requested.emit)
        self.template_buttons = self.template_card.buttons
        self.btn_more_templates = self.template_card.btn_all
        self.btn_more_templates.clicked.connect(self.show_templates_page)
        self.btn_blank_lesson = self.template_card.btn_blank
        self.btn_blank_lesson.clicked.connect(self.new_project_requested.emit)
        self.lbl_no_match = QLabel("", self._column)
        self.lbl_no_match.setObjectName("mutedLabel")
        self.lbl_no_match.setWordWrap(True)
        self.lbl_no_match.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.shelf = Shelf(self.recents_list, self.template_card, self.lbl_no_match, self._column)
        lay.addWidget(self.shelf)
        lay.addStretch(1)

        page.setWidget(body)
        self._home_body = body
        return page

    def _build_hero(self) -> QWidget:
        self.hero = QWidget(self._column)
        self.hero.setObjectName("homeHero")
        self.hero.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.hero.customContextMenuRequested.connect(self._show_hero_menu)
        row = QHBoxLayout(self.hero)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(24)
        words = QVBoxLayout()
        words.setContentsMargins(0, 32, 0, 0)
        words.setSpacing(0)
        self.lbl_lesson = Headline(self.hero)
        words.addWidget(self.lbl_lesson)
        words.addSpacing(10)
        self.lbl_stopped = QLabel("", self.hero)
        self.lbl_stopped.setObjectName("homeLine")
        words.addWidget(self.lbl_stopped)
        words.addSpacing(18)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.btn_present = QPushButton("Present", self.hero)
        self.btn_present.setObjectName("primaryButton")
        self.btn_present.setToolTip("Open this lesson and start presenting")
        chrome.decorate(self.btn_present, "presentation", role="on-accent")
        self.btn_present.clicked.connect(lambda: self._with_hero(self.present_requested.emit))
        self.btn_keep_editing = QPushButton("Keep editing", self.hero)
        install_press_feedback(self.btn_keep_editing)
        self.btn_keep_editing.clicked.connect(lambda: self._with_hero(self.recent_opened.emit))
        for b in (self.btn_present, self.btn_keep_editing):
            b.setProperty("tall", True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            buttons.addWidget(b)
        buttons.addStretch(1)
        words.addLayout(buttons)
        words.addStretch(1)
        row.addLayout(words, 1)
        self.hero_cover = HeroCover(self.hero)
        row.addWidget(self.hero_cover, 0, Qt.AlignmentFlag.AlignTop)
        return self.hero

    def _build_empty_state(self) -> QWidget:
        self.empty_state = QWidget(self._column)
        es = QVBoxLayout(self.empty_state)
        es.setContentsMargins(0, 32, 0, 0)
        es.setSpacing(0)
        self.lbl_first = Headline(self.empty_state)
        self.lbl_first.setText("Make your first lesson")
        es.addWidget(self.lbl_first)
        es.addSpacing(10)
        self.empty_recents_lbl = QLabel("Start with an empty one, pick a template below, or look around the sample first.", self.empty_state)
        self.empty_recents_lbl.setObjectName("homeLine")
        self.empty_recents_lbl.setWordWrap(True)
        es.addWidget(self.empty_recents_lbl)
        es.addSpacing(18)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.btn_first_project = QPushButton("New lesson", self.empty_state)
        self.btn_first_project.setObjectName("primaryButton")
        chrome.decorate(self.btn_first_project, "file-plus", role="on-accent")
        self.btn_first_project.clicked.connect(self.new_project_requested.emit)
        self.btn_sample = QPushButton("Open the sample lesson", self.empty_state)
        self.btn_sample.setAccessibleName("Try Sample Project")
        self.btn_sample.clicked.connect(self.sample_project_requested.emit)
        for b in (self.btn_first_project, self.btn_sample):
            b.setProperty("tall", True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            btns.addWidget(b)
        btns.addStretch(1)
        es.addLayout(btns)
        return self.empty_state

    def _build_lessons_header(self) -> QWidget:
        self.lessons_header = QWidget(self._column)
        flt = QHBoxLayout(self.lessons_header)
        flt.setContentsMargins(0, 0, 0, 0)
        flt.setSpacing(4)
        title = QLabel("Your lessons", self.lessons_header)
        title.setObjectName("shellTitle")
        flt.addWidget(title)
        flt.addSpacing(16)
        self._chip_group = QButtonGroup(self.lessons_header)
        self._chip_group.setExclusive(True)
        self.chips: dict[str, QPushButton] = {}
        for key, label in (("recent", "Recent"), ("pinned", "Pinned"), ("samples", "Samples")):
            b = QPushButton(label, self.lessons_header)
            b.setObjectName("filterChip")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            install_press_feedback(b)
            b.clicked.connect(lambda _c=False, k=key: self.set_filter(k))
            self._chip_group.addButton(b)
            self.chips[key] = b
            flt.addWidget(b)
        self.chips["recent"].setChecked(True)
        flt.addStretch(1)
        self.search_edit = SearchField(self.lessons_header)
        self.search_edit.setObjectName("homeSearch")
        self.search_edit.setPlaceholderText("Search lessons")
        self.search_edit.setAccessibleName("Search lessons")
        self.search_edit.setProperty("tall", True)
        self.search_edit.setFixedWidth(220)
        self.search_edit.textChanged.connect(lambda _t: self._show_lessons())
        flt.addWidget(self.search_edit)
        return self.lessons_header

    # ------------------------------------------------------------------ build: templates page
    def _build_templates_page(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 20, 28, 20)
        lay.setSpacing(12)
        top = QHBoxLayout()
        self.btn_templates_back = chrome.tool_button(page, icon="arrow-left", tip="Back (Esc)")
        self.btn_templates_back.clicked.connect(self.show_home_page)
        top.addWidget(self.btn_templates_back)
        title = QLabel("Templates", page)
        title.setObjectName("shellTitle")
        top.addWidget(title, 1)
        lay.addLayout(top)
        sub = QLabel("Each template makes a real lesson you can change. Pick one to name it and choose where it goes.", page)
        sub.setObjectName("shellPurpose")
        sub.setWordWrap(True)
        lay.addWidget(sub)
        scroll = QScrollArea(page)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setObjectName("welcomeScroll")
        scroll.viewport().setObjectName("welcomeViewport")
        grid_host = QWidget(scroll)
        grid_host.setObjectName("templateGrid")
        self._template_grid = QGridLayout(grid_host)
        self._template_grid.setHorizontalSpacing(14)
        self._template_grid.setVerticalSpacing(14)
        self.template_cards: list[ThumbnailCard] = []
        for i, t in enumerate(self._templates):
            card = ThumbnailCard(t.title, t.subtitle, motif=t.motif, badge=t.badge, card_width=200, parent=grid_host)  # type: ignore[attr-defined]
            tid = t.id  # type: ignore[attr-defined]
            if tid == "blank":
                card.clicked.connect(self.new_project_requested.emit)
            else:
                card.clicked.connect(lambda _c=False, x=tid: self.template_requested.emit(x))
            card.setProperty("templateId", tid)
            self.template_cards.append(card)
            self._template_grid.addWidget(card, i // 4, i % 4)
        self._template_grid.setRowStretch(len(self._templates) // 4 + 1, 1)
        self._template_grid.setColumnStretch(4, 1)
        scroll.setWidget(grid_host)
        lay.addWidget(scroll, 1)
        return page

    # ------------------------------------------------------------------ navigation
    def show_home_page(self) -> None:
        motion.animate_stack_slide(self.pages, self.PAGE_HOME, direction=-1)
        self.rail.set_selected("home")
        self.btn_new.setFocus()

    def show_templates_page(self) -> None:
        motion.animate_stack_slide(self.pages, self.PAGE_TEMPLATES, direction=1)
        self.rail.set_selected("new")
        if self.template_cards:
            self.template_cards[0].setFocus()

    def show_details_page(self) -> None:
        self.details_page.apply(self._rows, self._checked_at())
        motion.animate_stack_slide(self.pages, self.PAGE_DETAILS, direction=1)
        self.rail.set_selected("")
        self.details_page.btn_back.setFocus()

    def _on_rail_clicked(self, key: str) -> None:
        if key == "home":
            self.show_home_page()
        elif key == "new":
            self.new_project_requested.emit()
        elif key == "readiness":
            self.toggle_readiness_popover()
        elif key in ("settings", "extensions", "shortcuts"):
            getattr(self, f"{key}_requested").emit()
        else:
            item = self.rail.items[key]
            menu = self.rail_menu(key)
            menu.exec(item.mapToGlobal(QPoint(item.width() + 6, min(0, item.height() - menu.sizeHint().height()) if key == "help" else 0)))
            menu.deleteLater()

    def rail_menu(self, key: str) -> QMenu:
        """What "Open or import", "Courses" and "Help" offer."""
        choices: dict[str, tuple[tuple[str, str, Callable[[], None]], ...]] = {
            "open": (
                ("Open a lesson…", "folder-open", self.open_project_requested.emit),
                ("Import a lesson (.zip)…", "download", self.import_archive_requested.emit),
            ),
            "courses": (
                ("New course…", "file-plus", self.new_course_requested.emit),
                ("Open a course…", "book-open", self.open_course_requested.emit),
            ),
            "help": (
                ("Help", "help-circle", self.help_requested.emit),
                ("Check this PC", "shield-check", self.toggle_readiness_popover),
                ("About and licences", "info", self.about_requested.emit),
            ),
        }
        menu = QMenu(self)
        for words, icon, act in choices[key]:
            menu.addAction(chrome.icon(icon), words).triggered.connect(lambda _c=False, a=act: a())
        return menu

    def toggle_readiness_popover(self) -> None:
        if self.readiness_popover.isVisible():
            self.readiness_popover.close_popover(restore_focus=True)
            return
        self.readiness_panel.set_icons(self._icons, self._colors)
        self.readiness_panel.apply(self._rows, self._checked_at())
        warning = self.rail.items["readiness"]
        self.readiness_popover.popup_beside(warning if warning.isVisible() else self.rail.items["help"], side="right")
        self.readiness_panel.btn_reprobe.setFocus()

    def _open_details_from_popover(self) -> None:
        self.readiness_popover.close_popover(restore_focus=False)
        self.env_details_requested.emit()

    # ------------------------------------------------------------------ data
    def set_colors(self, colors: dict[str, str]) -> None:
        self._colors = dict(colors)
        self.readiness_panel.set_icons(self._icons, self._colors)
        self.update()

    def set_menu_collapsed(self, collapsed: bool) -> None:
        self.rail.set_expanded(not collapsed, animate=False)

    def set_pinned(self, paths: Sequence[str]) -> None:
        self._pinned = {str(p) for p in paths}
        self._show_lessons()

    def set_sample_lessons(self, entries: Sequence[RecentEntry]) -> None:
        """The samples that came with the app. They fill Home when no lesson of the teacher's is there."""
        self._sample_lessons = list(entries)
        self._show_lessons()

    def set_sample_paths(self, paths: Sequence[str]) -> None:
        self._samples = {str(p) for p in paths}
        self._show_lessons()

    def set_previews(self, previews: Mapping[str, LessonPreview]) -> None:
        self._previews = dict(previews)
        self._show_lessons()

    def set_recents(self, entries: Sequence[RecentEntry]) -> None:
        self._entries = list(entries)
        self._show_lessons()

    def set_filter(self, key: str) -> None:
        self._filter = key if key in self.chips else "recent"
        self.chips[self._filter].setChecked(True)
        self._show_lessons()

    def visible_project_paths(self) -> list[str]:
        lst = self.recents_list
        return [str(lst.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(lst.count())]

    @property
    def last_lesson(self) -> Optional[RecentEntry]:
        """The lesson shown large: the newest one that is still there."""
        return next((e for e in self._listed() if not e.missing), None)

    def _listed(self) -> list[RecentEntry]:
        """What was opened, or the samples when none of that is left."""
        if any(not e.missing for e in self._entries):
            return list(self._entries)
        have = {e.path for e in self._entries}
        return [e for e in self._sample_lessons if e.path not in have] + self._entries

    def cover_light(self) -> tuple[str, Optional[QColor]]:
        """The picture the soft light takes its colour from, or the colour itself."""
        last = self.last_lesson
        if last is None:
            return "", None
        picture = self._previews.get(last.path, _NOTHING).picture
        return picture, None if picture else cover_colour(self._places().get(shown_name(last.name), 0))

    def _places(self) -> dict[str, int]:
        return cover_places(shown_name(e.name) for e in (*self._entries, *self._sample_lessons))

    @property
    def _sample_paths(self) -> set[str]:
        return self._samples | {e.path for e in self._sample_lessons}

    def _with_hero(self, act: Callable[[str], None]) -> None:
        if self.last_lesson is not None:
            act(self.last_lesson.path)

    def _show_lessons(self) -> None:
        query = self.search_edit.text().strip().casefold()
        entries, last = self._listed(), self.last_lesson
        if self._filter == "pinned":
            entries = [e for e in entries if e.path in self._pinned]
        elif self._filter == "samples":
            have = {e.path for e in entries}
            entries += [e for e in self._sample_lessons if e.path not in have]
            entries = [e for e in entries if e.path in self._sample_paths]
        else:
            entries.sort(key=lambda e: 0 if e.path in self._pinned else 1)  # pinned ones first
            if not query:
                entries = [e for e in entries if e is not last]  # that one is shown large
        if query:
            entries = [e for e in entries if query in shown_name(e.name).casefold() or query in e.name.casefold() or query in e.path.casefold()]
        sig = (self._filter, query, last, tuple(entries), tuple(self._previews.items()), frozenset(self._pinned), frozenset(self._sample_paths))
        if sig == self._last_list_sig:
            return
        self._last_list_sig = sig
        self._show_hero(last)
        self.recents_list.set_facts(self._previews, self._pinned, self._sample_paths, self._places())
        self.recents_list.set_entries(entries)
        self._last_stagger_delays = []
        if entries and not self._welcome_stagger_done:
            step, cap = motion.token_ms("stagger-step"), motion.token_ms("stagger-cap")
            self._last_stagger_delays = [min(cap, i * step) for i in range(len(entries))]
            self.recents_list.stagger(self._last_stagger_delays)
            self._welcome_stagger_done = True
        self.lessons_header.setVisible(last is not None or bool(entries))
        words = ""
        if query:
            words = f"No lessons match “{self.search_edit.text().strip()}”."
        elif self._filter == "pinned":
            words = "Nothing pinned yet. Right-click a lesson and choose Pin."
        elif self._filter == "samples":
            words = "No sample lessons. Help, then Restore sample projects, brings them back."
        self.lbl_no_match.setText(words)
        self.lbl_no_match.setVisible(bool(words) and not entries and not self.lessons_header.isHidden())
        self._fit()

    def _show_hero(self, last: Optional[RecentEntry]) -> None:
        self.hero.setVisible(last is not None)
        self.empty_state.setVisible(last is None)
        if last is not None:
            name, preview = shown_name(last.name), self._previews.get(last.path, _NOTHING)
            self.lbl_lesson.setText(name)
            self.lbl_lesson.setToolTip(name)
            self.lbl_stopped.setText(f"You stopped at slide {preview.slide}." if preview.slide else "")
            self.lbl_stopped.setVisible(bool(preview.slide))
            self.btn_present.setVisible(preview.has_deck)
            chrome.set_object_name(self.btn_keep_editing, "" if preview.has_deck else "primaryButton")
            self.hero_cover.set_lesson(preview, name, self._places().get(name, 0))
        self.cover_changed.emit()

    # ------------------------------------------------------------------ size
    def _fit(self) -> None:
        """Give the column its width, then every part its share of it."""
        if self.rail.moving:
            return  # once, at the end of the move
        room = self._home_body.width() - self.LEFT - self.RIGHT
        if room < 100:
            return
        width = min(room, max(self.CONTENT, round(room * 0.8)))
        self._column.setFixedWidth(width)
        cover = min(self.COVER_W, round(width * self.COVER_W / self.CONTENT)) if width <= self.CONTENT else min(720, round(width * 0.5))
        self.hero_cover.setFixedSize(cover, cover * 9 // 16)
        self.lbl_lesson.fit(min(width - cover - 24, 440 if width <= self.CONTENT else 560))
        self.lbl_first.fit(min(width, 700))
        self.shelf.fit(width)

    # ------------------------------------------------------------------ readiness
    def set_environment(self, env: EnvironmentViewState) -> None:
        self._env = env
        self._apply_rows()

    def set_math_tools(self, state: MathToolsViewState) -> None:
        """P3-31: R, LaTeX and the Python maths stack (probed in the background)."""
        self._math = state
        self.readiness_panel.set_probing(bool(state.probing))
        self._apply_rows()

    def _checked_at(self) -> str:
        return self._math.checked_at if self._math is not None else ""

    def _apply_rows(self) -> None:
        self._rows = rd.evaluate(self._env, self._math)
        self.readiness_panel.apply(self._rows, self._checked_at())
        attention = rd.needs_attention(self._rows)
        item = self.rail.items["readiness"]
        item.set_attention(attention, "Check this PC: needs attention" if attention else "")
        item.setVisible(attention)
        if self.pages.currentIndex() == self.PAGE_DETAILS:
            self.details_page.apply(self._rows, self._checked_at())

    @property
    def readiness_rows(self) -> list[rd.ReadinessRow]:
        return list(self._rows)

    @property
    def needs_attention(self) -> bool:
        return rd.needs_attention(self._rows)

    def last_stagger_delays_ms(self) -> list[int]:
        return list(self._last_stagger_delays)

    # ------------------------------------------------------------------ lesson actions
    def _open_recent_item(self, item: Optional[QListWidgetItem]) -> None:
        # The list is rebuilt once a project opens, so a late signal can carry no item.
        if item is None:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(path, str) and path:
            self.recent_opened.emit(path)

    def _remove_selected_recent(self) -> None:
        item = self.recents_list.currentItem()
        path = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if isinstance(path, str) and path:
            self.recent_removed.emit(path)

    def project_menu_actions(self, path: str) -> list[tuple[str, Callable[[], None]]]:
        pinned = path in self._pinned
        actions: list[tuple[str, Callable[[], None]]] = [
            ("Open", lambda: self.recent_opened.emit(path)),
            ("Reveal in Explorer", lambda: self.reveal_requested.emit(path)),
            ("Copy path", lambda: QApplication.clipboard().setText(path)),
            ("Unpin" if pinned else "Pin", lambda: self.pin_toggled.emit(path, not pinned)),
        ]
        if any(e.path == path for e in self._entries):
            actions.append(("Remove from list", lambda: self.recent_removed.emit(path)))
        return actions

    def project_menu(self, path: str) -> QMenu:
        menu = QMenu(self)
        for i, (label, fn) in enumerate(self.project_menu_actions(path)):
            if i in (3, 4):
                menu.addSeparator()
            menu.addAction(label).triggered.connect(lambda _c=False, f=fn: f())
        return menu

    def _show_hero_menu(self, pos: QPoint) -> None:
        if self.last_lesson is not None:
            menu = self.project_menu(self.last_lesson.path)
            menu.exec(self.hero.mapToGlobal(pos))
            menu.deleteLater()

    # ------------------------------------------------------------------ keys
    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Resize and watched is getattr(self, "_home_body", None):
            self._fit()
        elif event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent) and watched is self.recents_list:
            if event.key() == Qt.Key.Key_Delete:
                self._remove_selected_recent()
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, e: QKeyEvent) -> None:  # noqa: N802
        if e.key() == Qt.Key.Key_Escape and self.pages.currentIndex() != self.PAGE_HOME:
            self.show_home_page()
            return
        super().keyPressEvent(e)
