"""Where every command lives in the v2.0 workspace chrome (spec Part 3).

Qt-free on purpose: the ribbon, the File / Run / Help dropdowns and the contextual groups are all
built from these tables, and a unit test checks that every COMMAND_TABLE id is reachable from at
least one surface. A control never carries its own handler; it names a command id and the window
routes it through ``MainWindow.execute_command``.
"""

from __future__ import annotations

from dataclasses import dataclass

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
    children: tuple["RibbonItem", ...] = ()  # a dropdown (Presets ▾, Shows ▾)
    checkable: bool = False


@dataclass(frozen=True)
class RibbonGroup:
    id: str
    caption: str
    items: tuple[RibbonItem, ...]
    contextual: str = ""  # mode key ("annotation", "spotlight", "code", ...); empty = always shown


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


SEP = MenuEntry("-")


def _i(cid: str, label: str = "", icon: str = "", size: str = "small", **kw) -> RibbonItem:
    return RibbonItem(cid, label, icon, size, **kw)


LAYOUT_PRESETS = (
    _i("view.layout_presentation_focus", "Presentation focus"),
    _i("view.layout_balanced", "Balanced"),
    _i("view.layout_slide_heavy", "Slide heavy"),
    _i("view.layout_live_coding", "Live coding"),
    _i("view.layout_chalk_talk", "Chalk talk"),
)

PROJECTOR_SHOWS = (
    _i("projector.show_follow", "Follow the presenter"),
    _i("projector.show_slides", "Slides"),
    _i("projector.show_code", "Code"),
    _i("projector.show_code_output", "Code + output"),
    _i("projector.show_output", "Output"),
    _i("projector.show_whiteboard", "Whiteboard"),
    _i("projector.show_image", "Image"),
    _i("projector.show_slides_code", "Slides + code"),
    _i("projector.show_slides_whiteboard", "Slides + whiteboard"),
)

# -- Tabs ------------------------------------------------------------------------------

HOME_TAB = RibbonTab(
    "home",
    "Home",
    (
        RibbonGroup("history", "History", (
            _i("edit.undo", "Undo", "undo", "large"),
            _i("edit.redo", "Redo", "redo", "large"),
        )),
        RibbonGroup("workbench", "Workbench", (
            _i("bench.mode_code", "Code", "code", "large", checkable=True),
            _i("bench.mode_notes", "Notes", "notebook", "large", checkable=True),
            _i("bench.mode_board", "Whiteboard", "pen-tool", "large", checkable=True),
            _i("bench.mode_image", "Image", "image", "large", checkable=True),
        )),
        RibbonGroup("ink", "Ink", (
            _i("annot.toggle", "Annotate", "highlighter", "large", checkable=True),
            _i("annot.spotlight_toggle", "Spotlight", "spotlight", "large", checkable=True),
        )),
        RibbonGroup("layout", "Layout", (
            _i("view.restore_split", "Split", "columns", "large", checkable=True),
            _i("view.max_workbench", "Lab", "panel-left", "large", checkable=True),
            _i("view.max_stage", "Stage", "panel-right", "large", checkable=True),
            RibbonItem("", "Presets", "layout-grid", "large", children=LAYOUT_PRESETS),
        )),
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
        ), contextual="annotation"),
        RibbonGroup("ctx_spotlight", "Spotlight", (
            _i("annot.spotlight_pin", "Pin", "pin"),
            _i("annot.spotlight_larger", "Larger", "zoom-in"),
            _i("annot.spotlight_smaller", "Smaller", "zoom-out"),
        ), contextual="spotlight"),
        RibbonGroup("ctx_code", "Code", (
            _i("edit.toggle_comment", "Toggle comment", "code"),
            _i("edit.pace_along", "Pace-Along", "timer"),
            _i("edit.goto_line", "Go to line", "corner-down-right"),
            _i("file.attach_reference", "Attach reference", "paperclip"),
        ), contextual="code"),
        RibbonGroup("ctx_notes", "Notes", (
            _i("edit.insert_equation", "Equation", "type"),
            _i("edit.math_ink", "Math ink", "pen-tool"),
            _i("edit.formula_from_image", "From image", "scan"),
            _i("notes.add_slide_section", "Notes section", "heading"),
        ), contextual="notes"),
        # The whiteboard's own tools (select, pens, shapes, text, colours, undo, zoom, clear,
        # export) are hosted here by the window; they have no command ids of their own.
        RibbonGroup("ctx_whiteboard", "Whiteboard", (), contextual="whiteboard"),
        RibbonGroup("ctx_image", "Image", (), contextual="image"),
    ),
)

EDIT_VIEW_TAB = RibbonTab(
    "edit_view",
    "Edit & View",
    (
        RibbonGroup("find", "Find", (
            _i("edit.find", "Find", "search", "large"),
            _i("edit.find_in_project", "In project", "search"),
            _i("edit.replace", "Replace", "edit"),
            _i("edit.goto_line", "Go to line", "corner-down-right"),
            _i("file.quick_open", "Quick Open", "folder-open"),
            _i("view.command_palette", "Commands…", "terminal"),
        )),
        RibbonGroup("assist", "Code assist", (
            _i("edit.suggest", "Suggest", "sparkles"),
            _i("edit.dismiss", "Dismiss", "x"),
            _i("edit.lsp_complete", "Complete", "list"),
            _i("edit.tab_moves_focus", "Tab moves focus", "keyboard", checkable=True),
            _i("edit.toggle_comment", "Comment", "code"),
            _i("edit.pace_along", "Pace-Along", "timer"),
        )),
        RibbonGroup("insert", "Insert", (
            _i("edit.insert_equation", "Equation", "type", "large"),
            _i("edit.math_ink", "Math ink", "pen-tool"),
            _i("edit.formula_from_image", "From image", "scan"),
            _i("notes.equation_history", "History", "history"),
            _i("notes.add_slide_section", "Slide section", "heading"),
            _i("file.import_image", "Image", "image"),
        )),
        RibbonGroup("panels", "Panels", (
            _i("view.toggle_explorer", "Explorer", "folder-open", checkable=True),
            _i("view.search_view", "Search view", "search"),
            _i("view.toggle_bottom_panel", "Bottom panel", "panel-bottom", checkable=True),
            _i("view.speaker_notes", "Speaker notes", "sticky-note", checkable=True),
            _i("view.slide_sorter", "Slide sorter", "layout-grid"),
            _i("view.code_focus", "Code focus", "maximize", checkable=True),
        )),
        RibbonGroup("view_layout", "Layout", (
            _i("view.restore_split", "Split", "columns", checkable=True),
            _i("view.max_workbench", "Lab", "panel-left", checkable=True),
            _i("view.max_stage", "Stage", "panel-right", checkable=True),
            RibbonItem("", "Presets", "layout-grid", "small", children=LAYOUT_PRESETS),
        )),
        RibbonGroup("zoom", "Zoom", (
            _i("view.zoom_in", "Zoom in", "zoom-in"),
            _i("view.zoom_out", "Zoom out", "zoom-out"),
            _i("view.zoom_reset", "Reset", "rotate-ccw"),
            _i("view.word_wrap", "Word wrap", "type", checkable=True),
            _i("editor.next_problem", "Next problem", "alert-triangle"),
            _i("editor.prev_problem", "Prev problem", "chevron-up"),
        )),
        RibbonGroup("tabs", "Tabs and focus", (
            _i("tabs.next", "Next tab", "chevron-right"),
            _i("tabs.prev", "Previous tab", "chevron-left"),
            _i("tabs.close", "Close tab", "x"),
            _i("focus.next_zone", "Next zone", "chevrons-right"),
            _i("focus.prev_zone", "Previous zone", "arrow-left"),
        )),
        RibbonGroup("theme", "Theme", (
            _i(SPECIAL_THEME, "Theme", "moon", "large"),
        )),
    ),
)

PRESENTATION_TAB = RibbonTab(
    "presentation",
    "Presentation",
    (
        RibbonGroup("start", "Start", (
            _i("present.start", "From start", "presentation", "large"),
            _i("present.start_current", "From current", "play", "large"),
        )),
        RibbonGroup("navigate", "Navigate", (
            _i("present.prev", "Previous", "chevron-left"),
            _i("present.next", "Next", "chevron-right"),
            _i("present.first", "First", "chevron-up"),
            _i("present.last", "Last", "chevron-down"),
            _i("present.goto", "Go to slide", "corner-down-right"),
        )),
        RibbonGroup("screen", "Screen", (
            _i("present.blank_black", "Black", "square-filled"),
            _i("present.blank_white", "White", "square"),
            _i("present.timer_toggle", "Timer", "timer"),
            _i("present.clicker_mode", "Clicker", "mouse-pointer", checkable=True),
            _i("present.exit", "End show", "x-circle"),
        )),
        RibbonGroup("cues", "Cues", (
            _i("cue.add_for_slide", "For slide", "flag"),
            _i("cue.add_here", "Here", "bookmark"),
            _i("cue.apply", "Apply", "check"),
            _i("cue.dismiss", "Dismiss", "x"),
            _i("cue.undo", "Undo", "undo"),
            _i("cue.list", "List", "list"),
        )),
        RibbonGroup("projector", "Projector", (
            _i("view.stage_mode", "Stage mode", "monitor", "large"),
            _i("view.projector_preset", "Projector", "presentation", checkable=True),
            _i("view.presenter_view", "Presenter view", "layers"),
            _i("projector.next_source", "Next source", "refresh"),
            RibbonItem("", "Shows", "layout-grid", "small", children=PROJECTOR_SHOWS),
        )),
        RibbonGroup("classroom", "Classroom", (
            _i("share.start", "Share", "upload"),
            _i("share.stop", "Stop", "x-circle"),
            _i("share.join_slide", "Join slide", "link"),
            _i("share.poll", "Poll", "bar-chart"),
            _i("share.predict", "Pause & Predict", "help-circle"),  # v2x-claude: A11 (3.1.13)
            _i("share.remote", "Remote", "mouse-pointer"),
            _i("share.remote_revoke", "Revoke", "lock"),
        )),
        RibbonGroup("session", "Session", (
            _i("session.record", "Record", "circle"),
            _i("session.add_chapter", "Chapter", "bookmark"),
            _i("session.replay", "Replay", "history"),
        )),
    ),
)

TOOLS_TAB = RibbonTab(
    "tools",
    "Tools",
    (
        RibbonGroup("analysis", "Analysis", (
            _i("tools.complexity_studio", "Complexity", "activity", "large"),
            _i("tools.benchmark", "Benchmark", "bar-chart", "large"),
            _i("tools.visualizer", "Visualizer", "activity", "large"),
            _i("tools.execution_lens", "Execution Lens", "eye", "large"),
            _i("run.trace", "Trace file", "scan"),
        )),
        RibbonGroup("ai", "AI", (
            _i("tools.ai_studio", "AI Studio", "sparkles", "large"),
            _i("tools.skill_studio", "Skills", "puzzle"),
            _i("tools.clip_studio", "Clips", "image"),
        )),
        RibbonGroup("language", "Language", (
            _i("tools.language_services", "Language services", "code"),
            _i("run.select_toolchain", "Compiler…", "cpu"),
        )),
        RibbonGroup("readiness", "Readiness", (
            _i("tools.machine_readiness", "Machine Readiness", "shield-check", "large"),
            _i("tools.environment", "Environment", "monitor"),
            _i("tools.preflight", "Preflight", "list-checks"),
            _i("tools.diagnostic_report", "Diagnostics", "info"),
        )),
        RibbonGroup("addins", "Add-ins", (
            _i("tools.extensions", "Extensions", "puzzle", "large"),
        )),
    ),
)

TABS: tuple[RibbonTab, ...] = (HOME_TAB, EDIT_VIEW_TAB, PRESENTATION_TAB, TOOLS_TAB)

# -- Dropdowns -------------------------------------------------------------------------

FILE_MENU: tuple[MenuEntry, ...] = (
    MenuEntry("", "New", "file-plus", children=(
        MenuEntry("file.new_project", "Project…", "folder-open"),
        MenuEntry("file.new_file", "File…", "file-code"),
        MenuEntry("file.new_from_template", "From template…", "layout-grid"),
    )),
    MenuEntry("", "Open", "folder-open", children=(
        MenuEntry("file.open_project", "Project…", "folder-open"),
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
    MenuEntry("run.run", "Run", "play"),
    MenuEntry("run.build", "Build", "hammer"),
    MenuEntry("run.stop", "Stop", "square-filled"),
    SEP,
    MenuEntry("run.trace", "Trace with Execution Lens", "eye"),
    MenuEntry("run.clear_console", "Clear Console", "x"),
    SEP,
    MenuEntry("run.select_toolchain", "Select Compiler/Interpreter…", "cpu"),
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
    """Every id the v2.0 chrome can invoke (ribbon, contextual groups, dropdowns, command row)."""
    ids = ribbon_command_ids()
    for menu in (FILE_MENU, RUN_MENU, HELP_MENU):
        ids |= menu_command_ids(menu)
    ids.update(COMMAND_ROW_IDS)
    return {i for i in ids if i and not i.startswith("special.") and i != "-"}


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
