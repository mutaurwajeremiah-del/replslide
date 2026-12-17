from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import json
from types import MappingProxyType
from typing import Mapping, Optional

from contracts.commands import ALL_COMMAND_IDS, COMMAND_TABLE
from contracts.enums import FocusZone
from contracts.errors import ValidationError

_MODIFIER_ORDER = ("Ctrl", "Shift", "Alt", "Meta")
_MODIFIER_ALIASES = MappingProxyType(
    {
        "ctrl": "Ctrl",
        "control": "Ctrl",
        "shift": "Shift",
        "alt": "Alt",
        "meta": "Meta",
        "win": "Meta",
        "windows": "Meta",
    }
)
_KEY_ALIASES = MappingProxyType(
    {
        "esc": "Esc",
        "escape": "Esc",
        "return": "Enter",
        "enter": "Enter",
        "del": "Delete",
        "delete": "Delete",
        "pgdn": "PageDown",
        "pagedown": "PageDown",
        "pgup": "PageUp",
        "pageup": "PageUp",
        "space": "Space",
        "spacebar": "Space",
        "backspace": "Backspace",
        "left": "Left",
        "right": "Right",
        "up": "Up",
        "down": "Down",
        "home": "Home",
        "end": "End",
        "tab": "Tab",
        "insert": "Insert",
    }
)
_PUNCTUATION_KEYS = frozenset({".", ",", "/", "-", "=", "[", "]", ";", "'", chr(92)})
_COMMAND_SCOPES = MappingProxyType({item.id: item.scope for item in COMMAND_TABLE})
_SHOW_ONLY_COMMANDS = frozenset(
    {
        "present.next",
        "present.prev",
        "present.first",
        "present.last",
        "present.goto",
        "present.blank_black",
        "present.blank_white",
        "present.exit",
        "present.clicker_mode",
    }
)
_STAGE_KEYS = MappingProxyType(
    {
        "Right": "present.next",
        "Down": "present.next",
        "PageDown": "present.next",
        "Space": "present.next",
        "Enter": "present.next",
        "N": "present.next",
        "Left": "present.prev",
        "Up": "present.prev",
        "PageUp": "present.prev",
        "Backspace": "present.prev",
        "P": "present.prev",
        "Home": "present.first",
        "End": "present.last",
        "B": "present.blank_black",
        "W": "present.blank_white",
    }
)
_ANNOTATION_COMMANDS = MappingProxyType(
    {
        "1": "annot.tool_red",
        "2": "annot.tool_green",
        "3": "annot.tool_highlight",
        "4": "annot.tool_spotlight",
        "5": "annot.tool_box",
        "6": "annot.tool_arrow",
    }
)
_POWERPOINT_SHOW_KEYS = frozenset(
    {"B", "W", "N", "P", "Space", "Enter", "PageDown", "PageUp", "Home", "End"}
)
_EDITOR_SCOPES = frozenset(
    {"Editor", "Active editor", "Editor, Notes", "Focused text view", "Notes", "Console"}
)
_STAGE_SCOPES = frozenset({"Stage", "Overlay"})
_GLOBAL_SCOPES = frozenset({"Window", "App", "Global", "Project", "Run", "Workbench"})
CANONICAL_SCOPES: tuple[str, ...] = ("global", "presenter", "editor")


def canonical_scope(raw: str) -> str:
    """Normalise a command's catalogue scope into 'global', 'presenter', or 'editor'."""
    val = str(raw or "").strip()
    low = val.casefold()
    if low in CANONICAL_SCOPES:
        return low
    if val in _STAGE_SCOPES or low == "presenter":
        return "presenter"
    if val in _EDITOR_SCOPES or low == "editor":
        return "editor"
    return "global"


def effective_scope(command_id: str, scope_overrides: Optional[Mapping[str, str]] = None) -> str:
    """Return the active canonical scope ('global' | 'presenter' | 'editor') for a command."""
    if scope_overrides and command_id in scope_overrides:
        override = str(scope_overrides[command_id] or "").strip().casefold()
        if override in CANONICAL_SCOPES:
            return override
    return canonical_scope(_COMMAND_SCOPES.get(command_id, "App"))


def _bad_shortcut() -> ValidationError:
    return ValidationError("BAD_SHORTCUT", "The shortcut is not valid.")


def _normalise_key(value: str) -> str:
    token = value.strip()
    if not token:
        raise _bad_shortcut()
    alias = _KEY_ALIASES.get(token.casefold())
    if alias is not None:
        return alias
    upper = token.upper()
    if upper.startswith("F") and upper[1:].isdigit():
        number = int(upper[1:])
        if 1 <= number <= 24:
            return f"F{number}"
    if len(token) == 1:
        if token.isalpha():
            return token.upper()
        if token.isdigit() or token in _PUNCTUATION_KEYS:
            return token
    raise _bad_shortcut()


@dataclass(frozen=True)
class KeyChord:
    """One normalised key and its modifier set."""

    key: str
    modifiers: frozenset[str]

    def __post_init__(self) -> None:
        key = _normalise_key(self.key)
        modifiers: set[str] = set()
        for raw_modifier in self.modifiers:
            modifier = _MODIFIER_ALIASES.get(str(raw_modifier).casefold())
            if modifier is None:
                raise _bad_shortcut()
            modifiers.add(modifier)
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "modifiers", frozenset(modifiers))

    def __str__(self) -> str:
        """Format modifiers in the canonical Ctrl, Shift, Alt, Meta order."""
        parts = [modifier for modifier in _MODIFIER_ORDER if modifier in self.modifiers]
        return "+".join((*parts, self.key))


def parse_chord(text: str) -> KeyChord:
    """Parse a case-insensitive shortcut and return its canonical key chord."""
    if not isinstance(text, str) or not text.strip():
        raise _bad_shortcut()
    parts = [part.strip() for part in text.split("+")]
    if any(not part for part in parts):
        raise _bad_shortcut()
    modifiers: set[str] = set()
    key: Optional[str] = None
    for part in parts:
        modifier = _MODIFIER_ALIASES.get(part.casefold())
        if modifier is not None:
            if modifier in modifiers:
                raise _bad_shortcut()
            modifiers.add(modifier)
            continue
        if key is not None:
            raise _bad_shortcut()
        key = _normalise_key(part)
    if key is None:
        raise _bad_shortcut()
    return KeyChord(key, frozenset(modifiers))


_DEFAULT_BINDINGS_CACHE: Optional[dict[str, str]] = None


def default_bindings() -> dict[str, str]:
    """Build canonical chord-to-command defaults, keeping the first duplicate."""
    global _DEFAULT_BINDINGS_CACHE
    if _DEFAULT_BINDINGS_CACHE is None:
        bindings: dict[str, str] = {}
        for command in COMMAND_TABLE:
            if command.shortcut is None:
                continue
            chord = str(parse_chord(command.shortcut))
            bindings.setdefault(chord, command.id)
        _DEFAULT_BINDINGS_CACHE = bindings
    return dict(_DEFAULT_BINDINGS_CACHE)


def effective_bindings(overrides: Mapping[str, str]) -> dict[str, str]:
    """Apply command-to-chord overrides to the shipped chord-to-command map."""
    if not overrides:
        return default_bindings()
    bindings = default_bindings()
    for command_id, shortcut in overrides.items():
        if command_id not in ALL_COMMAND_IDS:
            raise ValidationError(
                "UNKNOWN_COMMAND", "The command is not in the command catalogue."
            )
        for chord, existing_id in tuple(bindings.items()):
            if existing_id == command_id:
                del bindings[chord]
        if shortcut == "":
            continue
        chord = str(parse_chord(shortcut))
        bindings[chord] = command_id
    return bindings


@dataclass(frozen=True)
class RoutingContext:
    """Focus and modal state needed to route a key without importing Qt."""

    zone: FocusZone
    stage_mode: bool = False
    clicker_mode: bool = False
    text_input_focused: bool = False
    ime_composing: bool = False
    dialog_open: bool = False
    popup_open: bool = False
    annotation_armed: bool = False
    spotlight_active: bool = False
    spotlight_pinned: bool = False
    suggestion_shown: bool = False
    show_running: bool = False
    # A slide show is actually running (not just a static deck open for browsing).
    show_live: bool = False
    drag_in_progress: bool = False
    cue_pending: bool = False  # P1-1: a Prompt-mode cue pill is showing
    program_input_focused: bool = False


class EscapeAction(str, Enum):
    """The next action for Escape, ordered from most to least specific."""

    CLOSE_POPUP = "close_popup"
    DISMISS_SUGGESTION = "dismiss_suggestion"
    DISMISS_CUE = "dismiss_cue"
    RELEASE_SPOTLIGHT_PIN = "release_spotlight_pin"
    EXIT_ANNOTATION = "exit_annotation"
    CANCEL_DRAG = "cancel_drag"
    EXIT_STAGE_MODE = "exit_stage_mode"
    END_SHOW = "end_show"
    NONE = "none"


def escape_action(ctx: RoutingContext) -> EscapeAction:
    """Choose the first applicable Escape action in the product priority ladder."""
    if ctx.popup_open:
        return EscapeAction.CLOSE_POPUP
    if ctx.suggestion_shown:
        return EscapeAction.DISMISS_SUGGESTION
    if ctx.cue_pending:
        return EscapeAction.DISMISS_CUE
    if ctx.spotlight_pinned:
        return EscapeAction.RELEASE_SPOTLIGHT_PIN
    if ctx.annotation_armed or ctx.spotlight_active:
        return EscapeAction.EXIT_ANNOTATION
    if ctx.drag_in_progress:
        return EscapeAction.CANCEL_DRAG
    if ctx.stage_mode:
        return EscapeAction.EXIT_STAGE_MODE
    if ctx.zone == FocusZone.STAGE and ctx.show_running:
        return EscapeAction.END_SHOW
    return EscapeAction.NONE


@dataclass(frozen=True)
class Conflict:
    """One shortcut conflict or platform warning."""

    shortcut: str
    commands: tuple[str, ...]
    kind: str
    message: str


def _show_gated(command_id: Optional[str], ctx: RoutingContext) -> Optional[str]:
    if command_id in _SHOW_ONLY_COMMANDS and not ctx.show_running:
        return None
    return command_id


def _apply_scope_gate(
    command_id: Optional[str],
    chord: KeyChord,
    ctx: RoutingContext,
    scope_overrides: Optional[Mapping[str, str]] = None,
) -> Optional[str]:
    if command_id is None:
        return None
    has_ctrl_alt = {"Ctrl", "Alt"}.issubset(chord.modifiers)
    if ctx.program_input_focused and not has_ctrl_alt:
        return None
    if command_id == "cue.apply" and ctx.cue_pending and not ctx.program_input_focused:
        return _show_gated(command_id, ctx)
    if ctx.text_input_focused:
        scope = effective_scope(command_id, scope_overrides)
        if scope in ("global", "presenter") and not has_ctrl_alt:
            return None
    return _show_gated(command_id, ctx)


def route_key(
    chord: KeyChord,
    ctx: RoutingContext,
    bindings: Mapping[str, str],
    *,
    scope_overrides: Optional[Mapping[str, str]] = None,
) -> Optional[str]:
    """Route a key with modal, IME, global, stage, and editor rules in order."""
    if ctx.dialog_open or ctx.ime_composing:
        return None
    key = chord.key
    canonical = str(chord)
    if key == "Esc" and not chord.modifiers:
        exit_annot_cmd = (
            "annot.spotlight_toggle"
            if (ctx.spotlight_active and not ctx.annotation_armed)
            else "annot.toggle"
        )
        action_to_command = {
            EscapeAction.CLOSE_POPUP: None,
            EscapeAction.DISMISS_SUGGESTION: "edit.dismiss",
            EscapeAction.DISMISS_CUE: "cue.dismiss",
            EscapeAction.RELEASE_SPOTLIGHT_PIN: "annot.spotlight_pin",
            EscapeAction.EXIT_ANNOTATION: exit_annot_cmd,
            EscapeAction.CANCEL_DRAG: None,
            EscapeAction.EXIT_STAGE_MODE: "view.stage_mode",
            EscapeAction.END_SHOW: "present.exit",
            EscapeAction.NONE: None,
        }
        return action_to_command[escape_action(ctx)]

    if chord.modifiers:
        return _apply_scope_gate(bindings.get(canonical), chord, ctx, scope_overrides)

    if ctx.spotlight_active and not ctx.text_input_focused and key == "F":
        return bindings.get("F", "annot.spotlight_pin")

    if ctx.clicker_mode:
        if key in {"PageDown", "."}:
            return "present.next"
        if key == "PageUp":
            return "present.prev"

    # While a show runs, PageDown/PageUp (what presentation clickers send) drive the show from
    # anywhere, even the code editor or Notes. Arrow keys stay with the focused pane so the
    # lecturer can still move the caret while live-coding.
    if ctx.show_live:
        if key == "PageDown":
            return "present.next"
        if key == "PageUp":
            return "present.prev"

    if (ctx.zone == FocusZone.STAGE or ctx.stage_mode) and not ctx.text_input_focused:
        if ctx.cue_pending and key == "Enter":
            return "cue.apply"  # P1-1: Enter applies the offered cue instead of advancing
        command_id = _STAGE_KEYS.get(key)
        if command_id is not None:
            return _show_gated(command_id, ctx)

    if ctx.annotation_armed and not ctx.text_input_focused:
        annotation_command = _ANNOTATION_COMMANDS.get(key)
        if annotation_command is not None:
            return annotation_command

    if key == "Tab" and ctx.text_input_focused and not ctx.program_input_focused:
        return _show_gated(bindings.get(canonical, "edit.suggest"), ctx)

    if key.startswith("F") and key[1:].isdigit():
        return _apply_scope_gate(bindings.get(canonical), chord, ctx, scope_overrides)
    return _apply_scope_gate(bindings.get(canonical), chord, ctx, scope_overrides) if not ctx.text_input_focused and key in _PUNCTUATION_KEYS else None


def _scopes_overlap(first: str, second: str) -> bool:
    c1 = canonical_scope(first)
    c2 = canonical_scope(second)
    if c1 == c2:
        return True
    if c1 == "global" or c2 == "global":
        return True
    return False


def _binding_pairs(bindings: Mapping[str, str]) -> list[tuple[str, str]]:
    """Accept command-to-chord audit inputs and the router's chord-to-command map."""
    pairs: list[tuple[str, str]] = []
    command_keyed = any(key in ALL_COMMAND_IDS for key in bindings)
    for key, value in bindings.items():
        if command_keyed or key in ALL_COMMAND_IDS:
            command_id, shortcut = key, value
        else:
            command_id, shortcut = value, key
        if not shortcut:
            continue
        pairs.append((command_id, str(parse_chord(shortcut))))
    return pairs


def audit_shortcuts(
    bindings: Mapping[str, str],
    *,
    scope_overrides: Optional[Mapping[str, str]] = None,
) -> list[Conflict]:
    """Report overlapping duplicate bindings and known platform shortcut risks."""
    pairs = _binding_pairs(bindings)
    by_chord: dict[str, list[str]] = {}
    conflicts: list[Conflict] = []
    for command_id, shortcut in pairs:
        by_chord.setdefault(shortcut, []).append(command_id)
        chord = parse_chord(shortcut)
        modifiers = chord.modifiers
        key = chord.key
        if {"Ctrl", "Alt"}.issubset(modifiers) and len(key) == 1 and key.isalpha():
            conflicts.append(
                Conflict(
                    shortcut,
                    (command_id,),
                    "altgr_risk",
                    "Ctrl+Alt with a letter may be interpreted as an AltGr character.",
                )
            )
        reserved = (
            (key == "F4" and modifiers == frozenset({"Alt"}))
            or (key == "Tab" and modifiers == frozenset({"Alt"}))
            or (
                key == "Delete"
                and modifiers == frozenset({"Ctrl", "Alt"})
            )
            or (
                key == "Esc"
                and modifiers == frozenset({"Ctrl", "Shift"})
            )
            or "Meta" in modifiers
        )
        if reserved:
            conflicts.append(
                Conflict(
                    shortcut,
                    (command_id,),
                    "system_reserved",
                    "This shortcut is reserved by Windows.",
                )
            )
        scope = effective_scope(command_id, scope_overrides)
        if not modifiers and key in _POWERPOINT_SHOW_KEYS and scope != "presenter":
            conflicts.append(
                Conflict(
                    shortcut,
                    (command_id,),
                    "powerpoint_show_key",
                    "This key is used by PowerPoint during a slide show.",
                )
            )

    for shortcut, command_ids in by_chord.items():
        if len(command_ids) < 2:
            continue
        intentional_escape_pair = shortcut == "Esc" and set(command_ids) == {
            "edit.dismiss",
            "present.exit",
        }
        if intentional_escape_pair:
            continue
        overlaps = any(
            _scopes_overlap(
                effective_scope(command_ids[i], scope_overrides),
                effective_scope(command_ids[j], scope_overrides),
            )
            for i in range(len(command_ids))
            for j in range(i + 1, len(command_ids))
        )
        if overlaps:
            conflicts.append(
                Conflict(
                    shortcut,
                    tuple(command_ids),
                    "duplicate",
                    "This shortcut is assigned to commands that can be active together.",
                )
            )
    return conflicts


def export_bindings_json(
    overrides: Mapping[str, str],
    scopes: Mapping[str, str] = (),
) -> str:
    """Serialize shortcut and scope overrides as deterministic JSON."""
    payload = {
        "version": 1,
        "overrides": {str(k): str(v) for k, v in sorted(overrides.items()) if k in ALL_COMMAND_IDS},
        "scopes": {
            str(k): canonical_scope(str(v))
            for k, v in sorted(dict(scopes or {}).items())
            if k in ALL_COMMAND_IDS
        },
    }
    return json.dumps(payload, indent=2, sort_keys=True)


def import_bindings_json(raw: str) -> tuple[dict[str, str], dict[str, str]]:
    """Parse and validate shortcut overrides + scope overrides from JSON."""
    try:
        data = json.loads(raw)
    except Exception as exc:
        raise ValidationError("BAD_SHORTCUT_IMPORT", "The imported shortcut file is not valid JSON.") from exc
    if not isinstance(data, Mapping):
        raise ValidationError("BAD_SHORTCUT_IMPORT", "Shortcut JSON must be an object.")
    raw_overrides = data.get("overrides", {})
    raw_scopes = data.get("scopes", {})
    if not isinstance(raw_overrides, Mapping) or not isinstance(raw_scopes, Mapping):
        raise ValidationError("BAD_SHORTCUT_IMPORT", "Shortcut overrides and scopes must be objects.")
    overrides: dict[str, str] = {}
    for cmd_id, chord_txt in raw_overrides.items():
        if cmd_id not in ALL_COMMAND_IDS:
            raise ValidationError("UNKNOWN_COMMAND", f"Unknown command id in import: {cmd_id}")
        txt = str(chord_txt or "").strip()
        overrides[str(cmd_id)] = str(parse_chord(txt)) if txt else ""
    scopes: dict[str, str] = {}
    for cmd_id, scope_txt in raw_scopes.items():
        if cmd_id not in ALL_COMMAND_IDS:
            raise ValidationError("UNKNOWN_COMMAND", f"Unknown command id in import: {cmd_id}")
        low = str(scope_txt or "").strip().casefold()
        if low not in CANONICAL_SCOPES:
            raise ValidationError("BAD_SHORTCUT_IMPORT", f"Unsupported scope '{scope_txt}' for {cmd_id}.")
        scopes[str(cmd_id)] = low
    return overrides, scopes
