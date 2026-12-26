"""Canonical shell labels for ReplSlide v2.x (Build File section 3.0).

Pure Python with zero Qt or infrastructure imports so both application tables
and UI widgets can share one source of truth, and unit tests can assert that
no label collides across navigation systems.
"""

from __future__ import annotations

RIBBON_TAB_SPECS: tuple[tuple[str, str], ...] = (
    ("home", "Home"),
    ("code", "Code"),
    ("insert", "Insert"),
    ("slide_show", "Slide Show"),
    ("classroom", "Classroom"),
    ("tools", "Tools"),
)
RIBBON_TABS: tuple[str, ...] = tuple(label for _tid, label in RIBBON_TAB_SPECS)

WORKBENCH_MODES: tuple[str, ...] = ("Code", "Notes", "Whiteboard", "Image")

LAYOUT_OPTIONS: tuple[str, ...] = ("Split", "Code only", "Slides only", "Custom")

WORKSPACE_PICKER_LABEL: str = "Set up for:"
WORKSPACE_PROFILES: tuple[str, ...] = (
    "Writing code",
    "Preparing a lesson",
    "Board work",
    "Rehearsing",
    "Debugging",
)

STUDENTS_SEE_LABEL: str = "Students see"
STUDENTS_SEE_OPTIONS: tuple[str, ...] = (
    "Follow me",
    "Slides",
    "Code",
    "Code and output",
    "Output",
    "Whiteboard",
    "Picture",
    "Slides and code",
    "Slides and whiteboard",
)

RUN_LABEL: str = "Run"
RUN_PROGRAM_LABEL: str = "Run program"
PRESENT_LABEL: str = "Present"
PRESENT_LESSON_LABEL: str = "Present lesson"
FILE_SEARCH_PLACEHOLDER: str = "Type part of a file name…"
FILE_SEARCH_HINT: str = "Files in this lesson. Type > for commands, # for slides"
SEARCH_HINT: str = "Commands, files, slides and names in your code. Type > for commands only, # for slides, @ for names"
SEARCH_PLACEHOLDER: str = "Search files, commands, slides and tools… (Alt+Q)"
NO_COMPILER_LABEL: str = "No compiler found"
NO_JDK_LABEL: str = "No JDK found"
NO_NODE_LABEL: str = "No Node.js found"
CHECKING_JDK_LABEL: str = "Looking for Java…"
CHECKING_NODE_LABEL: str = "Looking for Node.js…"
PROJECTOR_LABEL: str = "Projector connected"
NO_PROJECTOR_LABEL: str = "Projector not connected"
PAUSE_AND_PREDICT_LABEL: str = "Pause and predict"
WB_GROUP_DRAWING: str = "Drawing tools"
WB_GROUP_CANVAS: str = "Canvas tools"


def navigation_label_collisions() -> list[tuple[str, str, str]]:
    """Return any label string reused across distinct navigation systems."""
    systems: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("ribbon_tabs", RIBBON_TABS),
        ("workbench", WORKBENCH_MODES),
        ("layout", LAYOUT_OPTIONS),
        ("workspace_picker", WORKSPACE_PROFILES),
        ("students_see", STUDENTS_SEE_OPTIONS),
    )
    collisions: list[tuple[str, str, str]] = []
    # Note: Workbench and Students see intentionally share "Code", "Whiteboard", "Image"
    # as media nouns (3.0 table); navigation systems that must never collide are
    # ribbon_tabs vs workspace_picker, ribbon_tabs vs layout, workspace_picker vs layout,
    # workspace_picker vs workbench, and layout vs workbench.
    disjoint_pairs = (
        ("ribbon_tabs", "workspace_picker"),
        ("ribbon_tabs", "layout"),
        ("workspace_picker", "layout"),
        ("workspace_picker", "workbench"),
        ("layout", "workbench"),
        ("workspace_picker", "students_see"),
        ("layout", "students_see"),
    )
    by_name = dict(systems)
    for left, right in disjoint_pairs:
        overlap = set(by_name[left]) & set(by_name[right])
        for label in sorted(overlap):
            collisions.append((left, right, label))
    return collisions


# What a tool does, in plain words: on its button and in Help.
_LENS = "runs your file line by line and shows every variable as it changes"
_CUE = "a cue is a reminder tied to a slide; it opens the file, line or view you planned for it"
COMMAND_HELP: dict[str, str] = {
    "tools.visualizer": "draws the data your program prints as moving bars (lines that start with @viz)",
    "tools.execution_lens": _LENS,
    "run.trace": _LENS,
    "edit.pace_along": "types the next line of your prepared answer for you while you talk",
    "cue.add_for_slide": _CUE,
    "cue.add_here": _CUE,
    "cue.apply": "do what this slide's reminder says",
    "cue.dismiss": "skip this slide's reminder",
    "cue.undo": "go back to how it was before the last reminder",
    "cue.list": "see and change every reminder of this lesson",
}
