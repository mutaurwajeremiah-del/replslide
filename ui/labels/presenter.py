"""Presenter View, projector and Stage names (v2.x Build File section 3.0).

Rules from 3.0: one word, one meaning; familiar PowerPoint words; say where the effect lands
(projector vs my laptop) and show state in words. Never "Primary" for the projector.
"""
from __future__ import annotations

# -- what the projector shows ("Students see") and what the laptop shows ("My screen")
STUDENTS_SEE = "Students see"
MY_SCREEN = "My screen"

# Keys are application.projector_layout.PROJECTOR_SOURCES, in menu order.
STUDENTS_SEE_CHOICES = {
    "follow": "Follow me",
    "slides": "Slides",
    "code": "Code",
    "code_output": "Code + Output",
    "output": "Output",
    "whiteboard": "Whiteboard",
    "image": "Image",
    "slides_code": "Slides + Code",
    "slides_whiteboard": "Slides + Whiteboard",
}

# Keys are ui.presenter_window SLIDES / APP / CODE.
MY_SCREEN_CHOICES = {
    "slides": "Presenter View",
    "app": "Whole app",
    "code": "Code only",
}
MY_SCREEN_HINTS = {
    "slides": "Notes, timer and slide controls",
    "app": "Code, Run, polls and the rest of ReplSlide",
    "code": "Full-screen code, nothing else",
}


def students_see(choice: str) -> str:
    return f"{STUDENTS_SEE}: {choice}"


def my_screen(choice: str) -> str:
    return f"{MY_SCREEN}: {choice}"


# -- projector state badge
FOLLOWING_YOU = "Following you"
FIXED = "Fixed"
FOLLOWING_YOU_TIP = "The projector shows whatever you are working in. Pick a view to fix it."
FIXED_TIP = "The projector keeps this view until you choose another."

# -- live preview of the projector
PROJECTOR = "Projector"
STUDENTS_SEE_NOW = "Students see now"


def projector_name(output: str) -> str:
    """"Projector (HDMI-1)"; never "Primary"."""
    return f"{PROJECTOR} ({output})" if output else PROJECTOR


def preview_heading(output: str) -> str:
    return f"{STUDENTS_SEE_NOW} - {projector_name(output)}"


PREVIEW_NO_PROJECTOR = "No projector window is open"
PREVIEW_SLIDE_PICTURE = "Slide picture (PowerPoint window not captured)"

# -- projector status chip and disconnect banner
PROJECTOR_DISCONNECTED = "Projector disconnected. Your screen is still working."
SHOW_ON_LAPTOP = "Show on laptop"
NO_PROJECTOR = "No projector"
# What "Students see" says while something covers the projector's own view.
JOIN_SLIDE_SHOWN = "Join slide"
BLANK_SHOWN = "Blank screen"
CODE_LARGER = "Larger code on the projector (Ctrl+Alt+=)"
CODE_SMALLER = "Smaller code on the projector (Ctrl+Alt+-)"


LIVE = "Live"
MORE_VIEWS = "More"


def projector_chip(output: str) -> str:
    return f"Projector: {output}, connected"


# -- buttons
BACK_TO_SLIDES = "Back to slides"
BACK_TO_SLIDES_TIP = "Put the slides back on the projector, whatever it shows now (Ctrl+Alt+S)"
RUN_CUE = "Run cue"
NO_CUE = "No cue on this slide"
END_SHOW = "End show"
KEEP_PRESENTING = "Keep presenting"
END_SHOW_QUESTION = "End the show? The projector closes and the slides stop."
PREV = "Back"
NEXT = "Next"
BLANK = "Blank"
SPOTLIGHT = "Spotlight"
ANNOTATE = "Draw"
UNDO_INK = "Undo ink"
CLEAR_INK = "Clear ink"
SHOW_JOIN_SLIDE = "Join slide"
SLIDES_DRAWER = "Slides"
GO_TO_SLIDE_HINT = "Type a slide number and press Enter"


def run_cue(what: str) -> str:
    return f"{RUN_CUE}: {what}"


# -- bottom bar groups
GROUP_NAVIGATE = "Navigate"
GROUP_TEACHING_TOOLS = "Teaching tools"

# -- timer (shown once, in the header; never in the audience preview)
ELAPSED = "Elapsed"
REMAINING = "Remaining"
OVER_BY = "Over by"
TARGET = "Target"
SET_TARGET = "Set length"
PAUSE = "Pause"
RESUME = "Resume"
RESET = "Reset"
NOTES = "Notes"
NEXT_UP = "Next"
CUE_LINE = "The cue on this slide"
END_OF_SHOW = "End of the slides"
NO_SLIDE = "No slide"

# -- Teaching Scenes: one click sets both screens. Keys match resources/presenter/scenes.json.
SCENES_CAPTION = "Scenes"
SCENES = {
    "explain": "Explain",
    "show_code": "Show code",
    "run_it": "Run it",
    "board": "Board",
}

# -- Activities: a separate row, never mixed with scenes
ACTIVITIES_CAPTION = "Activities"
ACTIVITIES = {
    "poll": "Poll",
    "predict": "Pause & Predict",
}

START_SHARING = "Start sharing"
PHONE_REMOTE = "Phone remote"
NOW = "Now"
QUIZ = "Quiz"
STUDENT_CODE = "Student code"
RUN = "Run"
STOP = "Stop"


def sharing(phones: int) -> str:
    return f"{phones} phone{'s' if phones != 1 else ''} joined"


def answers(n: int, open_: bool) -> str:
    return f"{n} answer{'s' if n != 1 else ''} · voting {'open' if open_ else 'closed'}"


# -- Pause & Predict flow (section 3.1.13)
PREDICT_REVOTE = "Vote again"
PREDICT_REVOTE_TIP = "Discuss with your neighbour, then vote again"
PREDICT_REVEAL = "Show results"
PREDICT_HIDE = "Hide results"
PREDICT_HANDS = "Count hands"
PREDICT_NO_STUDENTS = "No students connected yet"
PREDICT_PRIVATE = "Only you see these counts until you press Show results."
PREDICT_NO_MATCH = "The output matches none of the options."
PREDICT_CLOSE = "Close"
VOTE_1 = "Vote 1"
VOTE_2 = "Vote 2"
PREDICT_CARD_TITLE = "Predict the output"
PREDICT_CARD_HINT = "Answer on your phone, or raise your hand when asked."
POLL_CARD_HINT = "Answer on your phone."
POLL_CARD_TYPE_HINT = "Type your answer on your phone."
POLL_CLOSED_HINT = "Voting has closed."
POLL_NO_ANSWERS = "No answers yet."
POLL_END = "End poll"
POLL_CLOSE = "Close voting"
POLL_SAVE = "Save totals"
PREDICT_SHOW_CARD = "Question on projector"
PREDICT_PHONES_OFF = "Classroom Share is off: count hands"
PREDICT_WHY = "Why"
PREDICT_START = "Start"
PREDICT_QUESTION = "Question"
PREDICT_OPTIONS = "Options (one per line)"
PREDICT_EXPLANATION = "Why the answer is right (only you see this)"
PREDICT_TYPE_NEW = "Type a new question"
PREDICT_SAVED = "Pause & Predict totals saved (no names or devices)."
PREDICT_NOT_SAVED = ("Pause & Predict totals not saved yet: another program has the results file open. "
                     "They will be saved with the next round.")
PREDICT_HANDS_TIP = "Type how many hands went up for each option; they add to the phone votes."


def slide_position(index: int, count: int) -> str:
    return f"Slide {index} of {count}"


def slide_position_short(index: int, count: int) -> str:
    return f"{index} of {count}"


def output_matches(letter: str) -> str:
    return f"Output matches {letter}"


def students_connected(n: int) -> str:
    return f"{n} student connected" if n == 1 else f"{n} students connected"


# -- Stage header honesty (section 3.2.14)
STAGE_PREVIEW = "Preview"
STAGE_PREVIEW_TIP = "Only you see this. The projector is not showing it."


def stage_live(output: str) -> str:
    return f"LIVE on {PROJECTOR} - {output}" if output else f"LIVE on {PROJECTOR}"


BACKEND_OUTLINE = "Outline preview"
BACKEND_OUTLINE_TIP = "An approximate drawing of the slide text; the real slide may look different."
BACKEND_POWERPOINT = "Live PowerPoint"
BACKEND_PICTURES = "Slide pictures"
BACKEND_PDF = "Slide pictures (PDF)"
BACKEND_POWERPOINT_TIP = "PowerPoint draws the slides, with its animations."
BACKEND_PICTURES_TIP = "Pictures of the slides exported from the deck; no animations."

# A13 (3.1.10): deck open problems
OPEN_UNBLOCK = "Unblock"
OPEN_UNBLOCK_TIP = "Remove the internet mark from this deck (Properties > Unblock) and open it in PowerPoint again."
OPEN_TRY_POWERPOINT = "Try PowerPoint again"
OPEN_UNBLOCK_FAILED = "Couldn't unblock the deck. Right-click it, choose Properties, tick Unblock."
