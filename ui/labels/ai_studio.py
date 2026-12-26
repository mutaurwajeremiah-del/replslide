"""Canonical AI Studio & Skill Studio labels for ReplSlide v2.x (Build File sections 3.0 & 3.3).

Pure Python with zero Qt or infrastructure imports so both application logic
and UI widgets share one source of truth, and unit tests can assert that no
label collides with other navigation systems.
"""

from __future__ import annotations

from ui.labels import shell as shell_labels

# Mode names (internal code -> display label)
MODE_CREATE_LESSON: str = "Create a lesson"
MODE_FIND_TOOLS: str = "Find ReplSlide tools"
MODE_WEB_AI_ACCOUNT: str = "Use a web AI account"

MODE_SPECS: tuple[tuple[str, str], ...] = (
    ("build", MODE_CREATE_LESSON),
    ("ask", MODE_FIND_TOOLS),
    ("bridge", MODE_WEB_AI_ACCOUNT),
)
MODE_LABELS: tuple[str, ...] = tuple(label for _key, label in MODE_SPECS)

MODE_DESCRIPTIONS: dict[str, str] = {
    "build": "Makes slides, code, diagrams, notes and a poll you can edit.",
    "ask": "Finds the right part of ReplSlide for what you want to teach.",
    "bridge": "Use your own ChatGPT, Claude or Gemini page. ReplSlide sends nothing.",
}

PROMPT_PLACEHOLDER: str = "Describe the lesson you want to make"
ASK_PLACEHOLDER: str = "Ask what ReplSlide can do for your lesson"
PRIVACY_NOTE: str = "Everything stays on this computer until you choose an online AI and agree to what is sent."

# Making a lesson, and its results
LESSON_READY: str = "Your lesson is ready. Check the facts before you teach it."
LESSON_STOPPED_NOTE: str = "Your plan and sources are saved, so nothing has to start over."
RESULTS_TITLE: str = "Results"
RESULTS_EMPTY: str = "Nothing here yet. Slides, code, notes and the poll appear here when a lesson is made."

# Left sidebar ("Lessons", not "Chats")
LESSONS_HEADING: str = "Lessons"
NEW_LESSON_LABEL: str = "New lesson"
SEARCH_LESSONS_PLACEHOLDER: str = "Search lessons"
PIN_LESSON_LABEL: str = "Pin / Unpin lesson"
TOGGLE_SIDEBAR_TIP: str = "Show or hide the lessons"

# Fixed 3-line provider status block
PROVIDER_LINE_SELECTED: str = "Selected provider"
PROVIDER_LINE_WILL_RUN: str = "Will run on"
PROVIDER_LINE_NETWORK: str = "Network permission"

# Bridge card (R2-3)
BRIDGE_TITLE: str = "Use a web AI account"
BRIDGE_DESCRIBE_FIRST: str = "Describe the lesson first. Then you can copy the request."
BRIDGE_STEP_1: str = "1. Copy prompt"
BRIDGE_STEP_2: str = "2. Open provider"
BRIDGE_STEP_3: str = "3. Paste reply"
BRIDGE_BUILD_LABEL: str = "Build lesson from pasted reply"
BRIDGE_SHOW_TECH: str = "Show technical details"
BRIDGE_HIDE_TECH: str = "Hide technical details"
BRIDGE_EXPAND_LABEL: str = "Expand"
BRIDGE_PRIVACY_TEXT: str = (
    "ReplSlide sends nothing. When you paste this prompt into ChatGPT/Claude/Gemini, "
    "that website receives it, including excerpts from your attached files."
)

WEB_STEP_DESCRIBE: str = "Describe the lesson in the box above"
WEB_STEP_DESCRIBED: str = "Lesson described"
WEB_REQUEST_HOLDS: str = "The request holds your words, the class, the level, the time, your other options and parts of files you added."
WEB_STEP_COPY: str = "Copy the request"
WEB_STEP_OPEN: str = "Open the website and paste it there"
WEB_STEP_PASTE: str = "Copy the answer and paste it here"

# Composer & skills (R2-4, R2-5)
TEACHING_CONTEXT_LABEL: str = "Teaching context"
ADVANCED_SETTINGS_LABEL: str = "More options"
WHY_SKILLS_LABEL: str = "Why these skills?"
SKILL_VIEW_SIMPLE: str = "Simple"
SKILL_VIEW_ADVANCED: str = "Advanced"
SKILL_LINES: dict[str, tuple[str, str]] = {  # the built-in skills in plain words: name, what it does
    "replslide.research-media-curator": ("Research and media", "Finds sources and records where they came from"),
    "replslide.lesson-planner": ("Lesson planner", "Timed plans with goals, practice and a recap"),
    "replslide.master-teacher": ("Master teacher", "Checks understanding and common mistakes"),
    "replslide.presentation-storytelling": ("Presentation storytelling", "Gives a lecture a clear thread"),
    "replslide.assessment-designer": ("Assessment designer", "Questions, answer keys and marking guides"),
    "replslide.concept-explainer": ("Concept explainer", "An idea first, then the definition and worked examples"),
    "replslide.active-learning-designer": ("Active learning", "Predictions, polls and short tasks for the class"),
    "replslide.technical-lesson-designer": ("Technical lessons", "Joins slides, live code, the board and exercises"),
    "replslide.visual-explainer": ("Visual explainer", "Picks the diagram, graph or timeline that fits"),
    "replslide.presentation-design": ("Presentation design", "One point on each slide, easy to read"),
    "replslide.pptx-builder": ("Slide builder", "Makes PowerPoint slides you can edit"),
    "replslide.pptx-visual-qa": ("Slide checker", "Looks for slides that are too full or broken"),
}

# Artifact Inspector & Two Validation Badges (R2-6, R2-7)
ARTIFACT_INSPECTOR_TITLE: str = "Artifact Inspector"
HANDOFF_ATTACH_DECK: str = "Use these slides"
HANDOFF_EXPORT_DIAGRAM: str = "Export diagram"
HANDOFF_START_POLL: str = "Start the poll"
HANDOFF_COMPLEXITY: str = "Open the race"
HANDOFF_PACKAGER: str = "Make lesson pack"

BADGE_STRUCTURE_NOT_CHECKED: str = "Structure not checked yet"
BADGE_STRUCTURE_CHECKED: str = "Structure checked"
BADGE_STRUCTURE_ISSUES: str = "Structure needs fixes"
BADGE_CONTENT_NEEDS_REVIEW: str = "Content needs your review"
BADGE_CONTENT_APPROVED: str = "Content approved by you"
APPROVE_CONTENT_LABEL: str = "Approve"
REVOKE_APPROVAL_LABEL: str = "Take back"

# Build progress stages (R2-9)
STAGE_SPECS: tuple[tuple[str, str], ...] = (
    ("plan", "Plan"),
    ("research", "Research"),
    ("build", "Build"),
    ("validate", "Check"),
)


def ai_studio_label_collisions() -> list[tuple[str, str, str]]:
    """Return any AI Studio mode/nav label reused inside shell navigation systems."""
    disjoint_shell_systems: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("ribbon_tabs", shell_labels.RIBBON_TABS),
        ("workbench", shell_labels.WORKBENCH_MODES),
        ("layout", shell_labels.LAYOUT_OPTIONS),
        ("workspace_picker", shell_labels.WORKSPACE_PROFILES),
        ("students_see", shell_labels.STUDENTS_SEE_OPTIONS),
    )
    ai_nav = set(MODE_LABELS) | {LESSONS_HEADING, NEW_LESSON_LABEL}
    collisions: list[tuple[str, str, str]] = []
    for sys_name, labels in disjoint_shell_systems:
        for label in sorted(ai_nav & set(labels)):
            collisions.append(("ai_studio", sys_name, label))
    return collisions
