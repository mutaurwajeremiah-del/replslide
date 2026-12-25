"""Where every command lives in the v2.x workspace chrome (Build File §3.0 / §3.2.1).

Qt-free on purpose: the ribbon, the File / Run / Help dropdowns and the contextual groups are all
built from these tables, and a unit test checks that every COMMAND_TABLE id is reachable from at
least one surface without duplicating commands across fixed ribbon tabs. A control never carries
its own handler; it names a command id and the window routes it through ``MainWindow.execute_command``.
"""

from __future__ import annotations

from dataclasses import dataclass

from ui.labels import shell as shell_labels

# Items that are not commands but window actions with an existing single handler.
SPECIAL_TRASH_FILE = "special.trash_active_file"  # the existing "Move Active File to Recycle Bin"
SPECIAL_THEME = "special.theme_toggle"  # mirrors the status-bar theme button (same handler)
SPECIAL_RECENTS = "special.recent_projects"  # the five most recent projects under Open ▸


@dataclass(frozen=True)
class RibbonItem:
    """One control. ``size`` is "large" (icon over label), "small" (icon + label) or "icon"."""

    command_id: str
    label: str = ""
    icon: str = ""
    size: str = "small"
    children: tuple["RibbonItem", ...] = ()  # a dropdown (Custom ▾, Students see ▾)
    checkable: bool = False


@dataclass(frozen=True)
class RibbonGroup:
    id: str
    caption: str
    items: tuple[RibbonItem, ...]
    contextual: str = ""  # mode key ("annotation", "spotlight", "code", ...); empty = always shown
    priority: int = 2  # higher priority stays expanded longer when the ribbon shrinks


@dataclass(frozen=True)
class RibbonTab:
    id: str
    label: str
    groups: tuple[RibbonGroup, ...]


@dataclass(frozen=True)
class MenuEntry:
    """A dropdown row: a command, a submenu (children) or a separator (command_id == "-")."""

    command_id: str
    label: str = ""
    icon: str = ""
    children: tuple["MenuEntry", ...] = ()
    danger: bool = False
    section: str = ""  # optional small caption above the row
    description: str = ""  # optional one-line explanation shown below the label


SEP = MenuEntry("-")


def _i(cid: str, label: str = "", icon: str = "", size: str = "small", **kw) -> RibbonItem:
    return RibbonItem(cid, label, icon, size, **kw)


LAYOUT_VIEWS = (
    _i("view.restore_split", "Split", "columns", "large", checkable=True),
    _i("view.max_workbench", "Lab only", "panel-left", "large", checkable=True),
    _i("view.max_stage", "Stage only", "panel-right", "large", checkable=True),
)

LAYOUT_PRESETS = (
    _i("view.layout_presentation_focus", "Presentation focus"),
    _i("view.layout_balanced", "Balanced"),
    _i("view.layout_slide_heavy", "Slide heavy"),
    _i("view.layout_live_coding", "Live coding"),
    _i("view.layout_chalk_talk", "Chalk talk"),
)

PROJECTOR_SHOWS = (
    _i("projector.show_follow", "Follow me"),
    _i("projector.show_slides", "Slides"),
    _i("projector.show_code", "Code"),
    _i("projector.show_code_output", "Code + Output"),
    _i("projector.show_output", "Output"),
    _i("projector.show_whiteboard", "Whiteboard"),
    _i("projector.show_image", "Image"),
    _i("projector.show_slides_code", "Slides + Code"),
    _i("projector.show_slides_whiteboard", "Slides + Whiteboard"),
)

# -- Tabs (Build File §3.0: Home · Code · Insert · Slide Show · Classroom · Tools) -------

HOME_TAB = RibbonTab(
    "home",
    shell_labels.RIBBON_TAB_SPECS[0][1],
    (
        RibbonGroup("history", "History", (
            _i("edit.undo", "Undo", "undo", "large"),
            _i("edit.redo", "Redo", "redo", "large"),
        ), priority=1),
        RibbonGroup("workbench", "Workbench", (
            _i("bench.mode_code", "Code", "code", "large", checkable=True),
            _i("bench.mode_notes", "Notes", "notebook", "large", checkable=True),
            _i("bench.mode_board", "Whiteboard", "pen-tool", "large", checkable=True),
            _i("bench.mode_image", "Image", "image", "large", checkable=True),
        ), priority=3),
        RibbonGroup("layout", "Layout", (
            *LAYOUT_VIEWS,
            RibbonItem("", "Custom", "layout-grid", "large", children=LAYOUT_PRESETS),
        ), priority=2),
        RibbonGroup("students_see", shell_labels.STUDENTS_SEE_LABEL, (
            RibbonItem("", shell_labels.STUDENTS_SEE_LABEL, "monitor", "large", children=PROJECTOR_SHOWS),
        ), priority=2),
        RibbonGroup("ink", "Ink", (
            _i("annot.toggle", "Annotate", "highlighter", "large", checkable=True),
            _i("annot.spotlight_toggle", "Spotlight", "spotlight", "large", checkable=True),
        ), priority=1),
        # Contextual groups (shown at the right end of Home while their mode is on).
        RibbonGroup("ctx_annotation", "Annotation", (
            _i("annot.tool_red", "Red", "pen-tool"),
            _i("annot.tool_green", "Green", "pen-tool"),
            _i("annot.tool_highlight", "Highlight", "highlighter"),
            _i("annot.tool_spotlight", "Spotlight", "spotlight"),
            _i("annot.tool_box", "Box", "rectangle"),
            _i("annot.tool_arrow", "Arrow", "arrow-up-right"),
            _i("annot.pin_last", "Pin last", "pin"),
            _i("annot.clear", "Clear", "trash"),
        ), contextual="annotation", priority=5),
        RibbonGroup("ctx_spotlight", "Spotlight", (
            _i("annot.spotlight_pin", "Pin", "pin"),
            _i("annot.spotlight_larger", "Larger", "zoom-in"),
            _i("annot.spotlight_smaller", "Smaller", "zoom-out"),
        # v2.4 merge: outranks Annotation, so a tight ribbon folds the pens, not the Spotlight
        # settings the lecturer just opened.
        ), contextual="spotlight", priority=6),
        # Hosted contextual tool strips live in these groups without duplicating fixed-tab commands.
        RibbonGroup("ctx_code", "Code", (), contextual="code", priority=5),
        RibbonGroup("ctx_notes", "Notes", (), contextual="notes", priority=5),
        RibbonGroup("ctx_whiteboard", shell_labels.WB_GROUP_DRAWING, (), contextual="whiteboard", priority=5),
        RibbonGroup("ctx_whiteboard_canvas", shell_labels.WB_GROUP_CANVAS, (), contextual="whiteboard", priority=4),
        RibbonGroup("ctx_image", "Image", (), contextual="image", priority=5),
    ),
)

CODE_TAB = RibbonTab(
    "code",
    shell_labels.RIBBON_TAB_SPECS[1][1],
    (
        RibbonGroup("find", "Find", (
            _i("edit.find", "Find", "search", "large"),
            _i("edit.find_in_project", "In project", "search"),
            _i("edit.replace", "Replace", "edit"),
            _i("edit.goto_line", "Go to line", "corner-down-right"),
            _i("file.quick_open", "Quick Open", "folder-open"),
        ), priority=3),
        RibbonGroup("assist", "Code assist", (
            _i("edit.suggest", "Suggest", "sparkles"),
            _i("edit.dismiss", "Dismiss", "x"),
            _i("edit.lsp_complete", "Complete", "list"),
            _i("edit.tab_moves_focus", "Tab moves focus", "keyboard", checkable=True),
            _i("edit.toggle_comment", "Comment", "message-square"),
            _i("edit.pace_along", "Pace-Along", "timer"),
        ), priority=3),
        RibbonGroup("panels", "Panels", (
            _i("view.toggle_explorer", "Explorer", "folder-open", checkable=True),
            _i("view.search_view", "Search view", "search"),
            _i("view.toggle_bottom_panel", "Bottom panel", "panel-bottom", checkable=True),
            _i("view.code_focus", "Code focus", "maximize", checkable=True),
        ), priority=2),
        RibbonGroup("zoom", "Zoom", (
            _i("view.zoom_in", "Zoom in", "zoom-in"),
            _i("view.zoom_out", "Zoom out", "zoom-out"),
            _i("view.zoom_reset", "Reset", "rotate-ccw"),
            _i("view.word_wrap", "Word wrap", "text-wrap", checkable=True),
            _i("editor.next_problem", "Next problem", "alert-triangle"),
            _i("editor.prev_problem", "Prev problem", "chevron-up"),
        ), priority=2),
        RibbonGroup("tabs", "Tabs and focus", (
            _i("tabs.next", "Next tab", "chevron-right"),
            _i("tabs.prev", "Previous tab", "chevron-left"),
            _i("tabs.close", "Close tab", "x"),
            _i("focus.next_zone", "Next zone", "chevrons-right"),
            _i("focus.prev_zone", "Previous zone", "arrow-left"),
        ), priority=1),
        RibbonGroup("theme", "Theme", (
            _i(SPECIAL_THEME, "Theme", "moon", "large"),
        ), priority=1),
    ),
)

INSERT_TAB = RibbonTab(
    "insert",
    shell_labels.RIBBON_TAB_SPECS[2][1],
    (
        RibbonGroup("equations", "Equations", (
            _i("edit.insert_equation", "Equation", "sigma", "large"),
            _i("edit.math_ink", "Math ink", "pen-tool", "large"),
            _i("edit.formula_from_image", "From image", "scan"),
            _i("notes.equation_history", "History", "history"),
        ), priority=3),
        RibbonGroup("content", "Content", (
            _i("notes.add_slide_section", "Slide section", "file-plus", "large"),
            _i("file.import_image", "Image", "image", "large"),
            _i("file.attach_reference", "Reference code", "paperclip"),
        ), priority=2),
    ),
)

SLIDE_SHOW_TAB = RibbonTab(
    "slide_show",
    shell_labels.RIBBON_TAB_SPECS[3][1],
    (
        RibbonGroup("start", "Start", (
            _i("present.start", "From start", "presentation", "large"),
            _i("present.start_current", "From current", "play", "large"),
        ), priority=3),
        RibbonGroup("navigate", "Navigate", (
            _i("present.prev", "Previous", "chevron-left"),
            _i("present.next", "Next", "chevron-right"),
            _i("present.first", "First", "chevron-up"),
            _i("present.last", "Last", "chevron-down"),
            _i("present.goto", "Go to slide", "corner-down-right"),
        ), priority=3),
        RibbonGroup("screen", "Screen", (
            _i("present.blank_black", "Black", "square-filled"),
            _i("present.blank_white", "White", "square"),
            _i("present.timer_toggle", "Timer", "timer"),
            _i("present.clicker_mode", "Clicker", "mouse-pointer", checkable=True),
            _i("present.exit", "End show", "x-circle"),
        ), priority=2),
        RibbonGroup("cues", "Cues", (
            _i("cue.add_for_slide", "For slide", "flag"),
            _i("cue.add_here", "Here", "bookmark"),
            _i("cue.apply", "Apply", "check"),
            _i("cue.dismiss", "Dismiss", "x"),
            _i("cue.undo", "Undo", "undo"),
            _i("cue.list", "List", "list"),
        ), priority=2),
        RibbonGroup("projector", "Projector", (
            _i("view.stage_mode", "Stage mode", "monitor", "large"),
            _i("view.projector_preset", "Classroom sizing", "presentation", checkable=True),
            _i("view.presenter_view", "Presenter view", "layers"),
            _i("projector.next_source", "Next view", "refresh"),
            _i("projector.code_larger", "Larger code", "zoom-in"),
            _i("projector.code_smaller", "Smaller code", "zoom-out"),
            _i("view.speaker_notes", "Speaker notes", "sticky-note", checkable=True),
            _i("view.slide_sorter", "Slide sorter", "layout-grid"),
        ), priority=2),
        RibbonGroup("session", "Session", (
            _i("session.record", "Record", "circle"),
            _i("session.add_chapter", "Chapter", "bookmark"),
            _i("session.replay", "Replay", "history"),
        ), priority=1),
    ),
)

CLASSROOM_TAB = RibbonTab(
    "classroom",
    shell_labels.RIBBON_TAB_SPECS[4][1],
    (
        RibbonGroup("share", "Share", (
            _i("share.start", "Share", "upload", "large"),
            _i("share.stop", "Stop", "x-circle", "large"),
            _i("share.join_slide", "Join slide", "link", "large"),
        ), priority=3),
        RibbonGroup("interactive", "Interactive", (
            _i("share.poll", "Poll", "bar-chart", "large"),
            _i("share.predict", "Pause & Predict", "timer", "large"),  # v2x-claude: A11 (3.1.13)
            _i("share.quiz", "Quiz", "help-circle", "large"),
            _i("share.submissions", "Student code", "file-code", "large"),
        ), priority=3),
        RibbonGroup("remote", "Remote", (
            _i("share.remote", "Remote", "mouse-pointer"),
            _i("share.remote_revoke", "Revoke", "lock"),
        ), priority=1),
    ),
)

TOOLS_TAB = RibbonTab(
    "tools",
    shell_labels.RIBBON_TAB_SPECS[5][1],
    (
        RibbonGroup("analysis", "Analysis", (
            _i("tools.complexity_studio", "Complexity", "trending-up", "large"),
            _i("tools.benchmark", "Benchmark", "bar-chart", "large"),
            _i("tools.visualizer", "Visualizer", "activity", "large"),
            _i("tools.execution_lens", "Execution Lens", "eye", "large"),
        ), priority=3),
        RibbonGroup("ai", "AI", (
            _i("tools.ai_studio", "AI Studio", "sparkles", "large"),
            _i("tools.skill_studio", "Skills", "puzzle"),
            _i("tools.clip_studio", "Clips", "film"),
        ), priority=2),
        RibbonGroup("language", "Language", (
            _i("tools.language_services", "Language services", "server"),
        ), priority=2),
        RibbonGroup("readiness", "Readiness", (
            _i("tools.machine_readiness", "Machine Readiness", "shield-check", "large"),
            _i("tools.preflight", "Preflight", "list-checks"),
        ), priority=2),
        RibbonGroup("addins", "Add-ins", (
            _i("tools.extensions", "Extensions", "puzzle", "large"),
        ), priority=1),
    ),
)

TABS: tuple[RibbonTab, ...] = (
    HOME_TAB,
    CODE_TAB,
    INSERT_TAB,
    SLIDE_SHOW_TAB,
    CLASSROOM_TAB,
    TOOLS_TAB,
)

# -- Dropdowns -------------------------------------------------------------------------

FILE_MENU: tuple[MenuEntry, ...] = (
    MenuEntry("", "New", "file-plus", children=(
        MenuEntry("file.new_project", "Project…", "folder-open"),
        MenuEntry("file.new_file", "File…", "file-code"),
        MenuEntry("file.new_from_template", "From template…", "layout-grid"),
        MenuEntry("file.new_course", "Course…", "book-open"),
    )),
    MenuEntry("", "Open", "folder-open", children=(
        MenuEntry("file.open_project", "Project…", "folder-open"),
        MenuEntry("file.open_course", "Course…", "book-open"),
        MenuEntry(SPECIAL_RECENTS, "Recent projects"),
    )),
    MenuEntry("file.save", "Save", "save"),
    MenuEntry("file.save_all", "Save All", "save"),
    SEP,
    MenuEntry("", "Attach", "paperclip", children=(
        MenuEntry("file.attach_presentation", "Presentation…", "presentation"),
        MenuEntry("file.attach_reference", "Reference…", "book-open"),
    )),
    MenuEntry("file.import_image", "Import Image…", "image"),
    MenuEntry("", "Export", "download", children=(
        MenuEntry("file.export_project", "Project…", "download"),
        MenuEntry("file.export_lesson", "Student Lesson Pack…", "book-open"),
    )),
    MenuEntry("file.close_project", "Close Project", "x"),
    SEP,
    MenuEntry(SPECIAL_TRASH_FILE, "Move Active File to Recycle Bin", "trash", danger=True),
    SEP,
    MenuEntry("file.settings", "Settings…", "settings"),
    MenuEntry("file.quit", "Quit", "x-circle"),
)

RUN_MENU: tuple[MenuEntry, ...] = (
    MenuEntry(
        "run.run",
        "Run",
        "play",
        description="Compile (if needed) and execute the active program.",
    ),
    MenuEntry(
        "run.build",
        "Build",
        "hammer",
        description="Compile without running to check for errors.",
    ),
    MenuEntry(
        "run.stop",
        "Stop",
        "square-filled",
        description="Stop the running program and all of its child processes.",
    ),
    SEP,
    MenuEntry(
        "run.trace",
        "Trace with Execution Lens",
        "eye",
        description="Run step-by-step and record variable changes in Execution Lens.",
    ),
    MenuEntry(
        "run.toggle_breakpoint",
        "Toggle Breakpoint",
        "circle",
        description="Make Continue stop at this line.",
    ),
    MenuEntry(
        "run.clear_console",
        "Clear Console",
        "x",
        description="Clear visible Terminal output while keeping run history.",
    ),
    SEP,
    MenuEntry(
        "run.select_toolchain",
        "Select Compiler/Interpreter…",
        "cpu",
        description="Pick the C/C++ compiler or Python interpreter for this project.",
    ),
)

HELP_MENU: tuple[MenuEntry, ...] = (
    MenuEntry("help.help", "Help", "help-circle"),
    MenuEntry("view.keyboard_shortcuts", "Keyboard Shortcuts…", "keyboard"),
    MenuEntry("view.notifications", "Notifications", "info"),
    MenuEntry("help.focus_tip", "Focus tip", "info"),
    SEP,
    MenuEntry("help.restore_samples", "Restore sample projects", "refresh"),
    MenuEntry("tools.diagnostic_report", "Diagnostic report…", "info"),
    SEP,
    MenuEntry("help.check_updates", "Check for updates…", "refresh"),
    MenuEntry("help.about", "About ReplSlide", "info"),
)

# Commands reached from the command row itself (not a tab or dropdown).
COMMAND_ROW_IDS = ("present.start", "present.exit", "view.toggle_ribbon", "view.command_palette")


def _walk_items(items) -> list[str]:
    out: list[str] = []
    for it in items:
        if it.command_id:
            out.append(it.command_id)
        out.extend(_walk_items(it.children))
    return out


def ribbon_command_ids(include_contextual: bool = True) -> set[str]:
    ids: set[str] = set()
    for tab in TABS:
        for g in tab.groups:
            if g.contextual and not include_contextual:
                continue
            ids.update(_walk_items(g.items))
    return ids


def menu_command_ids(entries) -> set[str]:
    return set(_walk_items(entries))


def reachable_command_ids() -> set[str]:
    """Every id the v2.x chrome can invoke (ribbon, contextual groups, dropdowns, command row)."""
    ids = ribbon_command_ids()
    for menu in (FILE_MENU, RUN_MENU, HELP_MENU):
        ids |= menu_command_ids(menu)
    ids.update(COMMAND_ROW_IDS)
    return {i for i in ids if i and not i.startswith("special.") and i != "-"}


def fixed_tab_duplicate_commands() -> dict[str, list[str]]:
    """Return any command_id appearing more than once across fixed (non-contextual) tabs."""
    seen: dict[str, list[str]] = {}
    for tab in TABS:
        for g in tab.groups:
            if g.contextual:
                continue
            for cid in _walk_items(g.items):
                if cid and not cid.startswith("special."):
                    seen.setdefault(cid, []).append(f"{tab.id}.{g.id}")
    return {cid: locs for cid, locs in seen.items() if len(locs) > 1}


def tab_by_id(tab_id: str) -> RibbonTab:
    for t in TABS:
        if t.id == tab_id:
            return t
    raise KeyError(tab_id)


# Ribbon display options (spec 2.4). Persisted under these settings keys.
LAYOUT_CLASSIC = "classic"
LAYOUT_SINGLE = "single"
SHOW_ALWAYS = "always"
SHOW_TABS_ONLY = "tabs_only"
SHOW_AUTO = "auto"


def ribbon_pinned(show_mode: str, content_height: int, threshold: int = 860) -> bool:
    """Whether the ribbon card is pinned open (True) or collapsed to tabs (False)."""
    if show_mode == SHOW_ALWAYS:
        return True
    if show_mode == SHOW_TABS_ONLY:
        return False
    return content_height >= threshold


def toggled_show_mode(currently_pinned: bool) -> str:
    """Double-clicking a tab or Ctrl+F1 flips between pinned and tabs only, as in Office."""
    return SHOW_TABS_ONLY if currently_pinned else SHOW_ALWAYS
