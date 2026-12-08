"""Shared enums. Values are stable strings (logged, persisted, compared in tests)."""
from __future__ import annotations

from enum import Enum


class _StrEnum(str, Enum):
    def __str__(self) -> str:
        return str(self.value)


class CapabilityStatus(_StrEnum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    UNKNOWN = "unknown"


class CapabilityName(_StrEnum):
    NATIVE_RENDERING = "native_rendering"
    ANIMATION_STEP_FORWARD = "animation_step_forward"
    ANIMATION_STEP_BACKWARD = "animation_step_backward"
    SLIDE_SELECTION = "slide_selection"
    EXTERNAL_WINDOW = "external_window"
    MULTI_MONITOR = "multi_monitor"
    STATIC_EXPORT = "static_export"
    # additive (Part C 20.1 / 23.4)
    STEP_COUNT = "step_count"
    BLANK_SCREEN = "blank_screen"
    SLIDE_THUMBNAILS = "slide_thumbnails"
    SPEAKER_NOTES = "speaker_notes"


class BackendMode(_StrEnum):
    COM_LIVE = "com_live"
    COM_STILLS = "com_stills"
    LIBREOFFICE_PDF = "libreoffice_pdf"
    OUTLINE_ONLY = "outline_only"
    NONE = "none"


class SessionState(_StrEnum):
    CLOSED = "closed"
    OPENING = "opening"
    READY = "ready"
    RUNNING = "running"
    CLOSING = "closing"
    ERROR = "error"


class WindowMode(_StrEnum):
    ALIGNED = "aligned"
    SEPARATE = "separate"
    EMBEDDED = "embedded"
    IN_PANE_STILLS = "in_pane_stills"


class BlankKind(_StrEnum):
    NONE = "none"
    BLACK = "black"
    WHITE = "white"


class SaveState(_StrEnum):
    UNSAVED = "unsaved"
    AUTOSAVED = "autosaved"
    SAVED = "saved"
    FAILED = "failed"


class RunState(_StrEnum):
    IDLE = "idle"
    COMPILING = "compiling"
    RUNNING = "running"
    STOPPING = "stopping"
    FINISHED = "finished"


class RunEnd(_StrEnum):
    EXIT_CODE = "exit_code"
    TIMED_OUT = "timed_out"
    STOPPED = "stopped"
    KILLED = "killed"
    BUILD_FAILED = "build_failed"  # additive: compile step failed, program never ran


class StreamTag(_StrEnum):
    STDOUT = "stdout"
    STDERR = "stderr"
    STDIN_ECHO = "stdin_echo"
    SYSTEM = "system"


class InputPolicy(_StrEnum):
    INTERACTIVE = "interactive"
    FILE = "file"
    NONE = "none"


class DiagnosticCategory(_StrEnum):
    COMPILER_ERROR = "compiler_error"
    WARNING = "warning"
    INCOMPLETE = "incomplete"
    DIFFERS_FROM_REFERENCE = "differs_from_reference"
    POSSIBLY_OMITTED = "possibly_omitted"


class Severity(_StrEnum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class OperationState(_StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    CANCELLING = "cancelling"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"


class InteractionState(_StrEnum):
    IDLE = "idle"
    HOVERED = "hovered"
    PRESSED = "pressed"
    FOCUSED = "focused"
    SELECTED = "selected"
    DISABLED = "disabled"


class DataState(_StrEnum):
    EMPTY = "empty"
    LOADING = "loading"
    CURRENT = "current"
    STALE = "stale"
    MISSING = "missing"
    CONFLICT = "conflict"


class ErrorClass(_StrEnum):
    VALIDATION = "validation"
    MISSING_DEPENDENCY = "missing_dependency"
    PERMISSION = "permission"
    FILE_CORRUPTION = "file_corruption"
    COM_BACKEND = "com_backend"
    PROCESS_EXECUTION = "process_execution"
    TIMEOUT_CANCEL = "timeout_cancel"
    PERSISTENCE = "persistence"
    INTERNAL = "internal"


class AnnotationTool(_StrEnum):
    # The circle tools were retired; these two values are kept only as stable ids for
    # the red and green freehand pens (saved settings and key bindings still use them).
    RED_CIRCLE = "red_circle"
    GREEN_CIRCLE = "green_circle"
    HIGHLIGHT = "highlight"
    SPOTLIGHT = "spotlight"
    # P2-14 shape tools (ephemeral like the pens; not circles).
    BOX = "box"
    ARROW = "arrow"


class SpotlightInputMode(_StrEnum):
    MOUSE_FOLLOW = "mouse_follow"
    TOUCH_PEN = "touch_pen"


class SpotlightClickMode(_StrEnum):
    PASS_THROUGH = "pass_through"
    CAPTURE_SPOTLIGHT = "capture_spotlight"


class SpotlightStateName(_StrEnum):
    OFF = "off"
    FOLLOWING = "following"
    HELD = "held"
    LINGERING = "lingering"
    PINNED = "pinned"
    AWAY = "away"


class TargetPane(_StrEnum):
    STAGE = "stage"
    CODE = "code"
    IMAGE = "image"
    WHITEBOARD = "whiteboard"


class SettingScope(_StrEnum):
    APP = "app"
    PROJECT = "project"


class TimerMode(_StrEnum):
    ELAPSED = "elapsed"
    COUNTDOWN = "countdown"


class FocusZone(_StrEnum):
    WORKBENCH = "workbench"
    STAGE = "stage"
    BOTTOM_PANEL = "bottom_panel"
    STATUS_BAR = "status_bar"


class WorkbenchMode(_StrEnum):
    CODE = "code"
    NOTES = "notes"
    BOARD = "board"
    IMAGE = "image"


class Correctness(_StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    NOT_CHECKED = "not_checked"
