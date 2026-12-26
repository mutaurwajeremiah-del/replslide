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
    "build": "Plan, gather sources, and generate slides, code, diagrams, notes, and a poll.",
    "ask": "Recommend built-in ReplSlide tools and workflows for what you want to teach.",
    "bridge": "Copy a prompt into your own ChatGPT, Claude, or Gemini tab, then paste the reply back.",
}

# Left sidebar ("Lessons", not "Chats")
LESSONS_HEADING: str = "Lessons"
NEW_LESSON_LABEL: str = "New lesson"
SEARCH_LESSONS_PLACEHOLDER: str = "Search lessons…"
PIN_LESSON_LABEL: str = "Pin / Unpin lesson"
TOGGLE_SIDEBAR_TIP: str = "Toggle lessons sidebar"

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

# Changing a lesson that is already built (2.9.2)
CHANGE_BAR: str = "Changing"
CHANGE_START_NEW: str = "Start a new lesson"
CHANGE_PLACEHOLDER: str = "Ask for a change to this lesson"
CHANGE_DESCRIPTION: str = "Only what you ask for is changed, and Undo brings the lesson back."
CHANGE_RUNNING: str = "Changing your lesson"
CHANGE_DONE: str = "What changed"
CHANGE_NONE: str = "Nothing was changed"
CHANGE_FAILED: str = "The change did not finish"
CHANGE_REPLACED: str = "Lesson replaced"
CHANGE_REPLACED_LINE: str = "Your previous lesson was replaced by this one."
CHANGE_STOP: str = "Stop"
CHANGE_STOPPING: str = "Stopping…"
CHANGE_STOPPED: str = "Stopped. Nothing was changed."
CHANGE_STEP_LIMIT: str = "It stopped after many steps. Check the lesson, then ask again for anything left."
CHANGE_CUT_OFF: str = "The answer was cut off. Check the lesson, then ask again for anything left."
CHANGE_UNDO: str = "Undo"
CHANGE_UNDO_TIP: str = "Put the lesson and its files back as they were before this change"
CHANGE_UNDONE: str = "Undone. The lesson is as it was before."

# A model on this computer
LOCAL_MODEL_LABEL: str = "Model on this computer"
LOCAL_LOOKING: str = "Looking for models on this computer…"
LOCAL_NOT_RUNNING: str = "Start Ollama, then open this again."
LOCAL_NONE: str = "Ollama has no models yet. Download one with: ollama pull llama3.2:3b"
LOCAL_PICK: str = "Pick a model."
LOCAL_SLOW: str = "A model on this computer can take several minutes."

# Pasted answers
PASTE_FOUND: str = "What was in the answer"
PASTE_FIX: str = "Copy a fix request"
PASTE_FIX_COPIED: str = "Fix request copied. Paste it into the chatbot, then paste its new answer here."
PASTE_CHANGE_LABEL: str = "Change the lesson with this reply"

# The teacher's own assistant (MCP)
ASSISTANT_OPEN: str = "Use your own assistant (MCP)…"
ASSISTANT_TITLE: str = "Use your own assistant"
ASSISTANT_INTRO: str = (
    "An assistant that supports MCP, such as Claude Desktop or Claude Code, can edit this lesson with "
    "ReplSlide's tools. Add one of these to it."
)
ASSISTANT_PRIVACY: str = (
    "It sees this lesson, its attached files and your skill rules, so they go wherever your assistant "
    "sends them. It cannot run, present or share anything."
)
ASSISTANT_SETTINGS: str = "Assistant settings"
ASSISTANT_COMMAND: str = "Assistant command"
ASSISTANT_COPY_SETTINGS: str = "Copy settings"
ASSISTANT_COPY_COMMAND: str = "Copy command"
ASSISTANT_CLOSE: str = "Close"
ASSISTANT_COPIED: str = "Copied."
ASSISTANT_NO_FOLDER: str = "Open a lesson folder first: the assistant works on the files in it."

# What the model is told about the class
CLASS_NOTES_LABEL: str = "About this class"
CLASS_NOTES_HINT: str = "For example: they have never met recursion"

# Composer & skills (R2-4, R2-5)
TEACHING_CONTEXT_LABEL: str = "Teaching context"
ADVANCED_SETTINGS_LABEL: str = "Advanced settings"
WHY_SKILLS_LABEL: str = "Why these skills?"
SKILL_VIEW_SIMPLE: str = "Simple view"
SKILL_VIEW_ADVANCED: str = "Advanced view"

# Artifact Inspector & Two Validation Badges (R2-6, R2-7)
ARTIFACT_INSPECTOR_TITLE: str = "Artifact Inspector"
HANDOFF_ATTACH_DECK: str = "Attach deck"
HANDOFF_EXPORT_DIAGRAM: str = "Export diagram"
HANDOFF_START_POLL: str = "Start poll"
HANDOFF_COMPLEXITY: str = "Open Complexity Studio"
HANDOFF_PACKAGER: str = "Open Lesson Packager"

BADGE_STRUCTURE_NOT_CHECKED: str = "Structure: not checked yet"
BADGE_STRUCTURE_CHECKED: str = "Structure checked"
BADGE_STRUCTURE_ISSUES: str = "Structure: needs fixes"
BADGE_CONTENT_NEEDS_REVIEW: str = "Content: needs your review"
BADGE_CONTENT_APPROVED: str = "Content: approved by you"
APPROVE_CONTENT_LABEL: str = "Approve content"
REVOKE_APPROVAL_LABEL: str = "Revoke approval"

# Build progress stages (R2-9)
STAGE_SPECS: tuple[tuple[str, str], ...] = (
    ("plan", "Plan"),
    ("research", "Research"),
    ("build", "Build"),
    ("validate", "Validate"),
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
