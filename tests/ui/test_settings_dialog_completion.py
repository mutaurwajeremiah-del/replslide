"""P2-18: per-setting / per-category reset, confirmed Reset All, key capture, Replace/Cancel."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from application.keyboard_router import effective_bindings
from contracts.settings_schema import SETTINGS_TABLE
from core.settings import SettingsStore
from ui.dialogs.settings_dialog import KeyCaptureDialog, SettingsDialog
from ui.labels.settings import PAGE_NAMES


def _dialog(tmp_path: Path):
    store = SettingsStore(tmp_path / "settings.json")
    changed: list[str] = []
    dlg = SettingsDialog(store, on_changed=changed.append)
    return dlg, store, changed


def _first(kind: str):
    return next(s for s in SETTINGS_TABLE if s.kind == kind and s.scope.value == "app" and s.category != "Keyboard")


def test_per_setting_reset_restores_default_and_control(app, tmp_path: Path) -> None:
    dlg, store, changed = _dialog(tmp_path)
    spec = _first("bool")
    _, ctrl = dlg._controls[spec.key]
    assert not dlg._reset_buttons[spec.key].isEnabled()
    ctrl.setChecked(not spec.default)
    assert store.get(spec.key) == (not spec.default)
    assert dlg._reset_buttons[spec.key].isEnabled()
    dlg._reset_buttons[spec.key].click()
    assert store.get(spec.key) == spec.default and ctrl.isChecked() == bool(spec.default)
    assert not dlg._reset_buttons[spec.key].isEnabled()
    assert changed[-1] == spec.key


def test_category_reset_and_reset_all_require_confirmation(app, tmp_path: Path) -> None:
    dlg, store, _ = _dialog(tmp_path)
    spec = _first("bool")
    store.set(spec.key, not spec.default)
    answers = [False, True]
    asked: list[str] = []
    dlg.confirm = lambda title, _text: (asked.append(title), answers.pop(0))[1]
    assert dlg.reset_category(spec.category) is False  # Cancel
    assert store.get(spec.key) == (not spec.default)
    assert dlg.reset_category(spec.category) is True
    assert store.get(spec.key) == spec.default
    assert asked == [f"Reset {PAGE_NAMES.get(spec.category, spec.category)} settings?"] * 2
    assert dlg.reset_category(spec.category) is False  # nothing to reset: no prompt
    store.set(spec.key, not spec.default)
    dlg.confirm = lambda *_a: False
    assert dlg.reset_all() is False and store.get(spec.key) == (not spec.default)
    dlg.confirm = lambda *_a: True
    assert dlg.reset_all() is True and store.get(spec.key) == spec.default


def test_key_capture_dialog(app) -> None:
    dlg = KeyCaptureDialog("Run", "F5")
    dlg.show()
    QTest.keyClick(dlg, Qt.Key.Key_Control)  # lone modifier ignored
    assert dlg.chord == "F5"
    QTest.keyClick(dlg, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert dlg.chord == "Ctrl+Shift+K" and dlg.lbl_chord.text() == "Ctrl+Shift+K"
    QTest.keyClick(dlg, Qt.Key.Key_Backspace)
    assert dlg.chord == ""
    dlg.close()


def test_conflict_offers_replace_or_cancel(app, tmp_path: Path) -> None:
    dlg, store, _ = _dialog(tmp_path)
    bindings = effective_bindings({})
    taken = "F5" if "F5" in bindings else next(iter(bindings))
    victim = bindings[taken]
    target = next(c.id for c in __import__("contracts.commands", fromlist=["COMMAND_TABLE"]).COMMAND_TABLE if c.id != victim)
    dlg.capture_chord = lambda _label, _cur: taken
    dlg.ask_replace = lambda *_a: False
    dlg._prompt_shortcut(target)
    assert effective_bindings(dict(store.get("keyboard.overrides") or {}))[taken] == victim  # cancelled
    dlg.ask_replace = lambda *_a: True
    dlg._prompt_shortcut(target)
    eff = effective_bindings(dict(store.get("keyboard.overrides") or {}))
    assert eff[taken] == target
    assert victim not in eff.values() or all(k != taken for k, v in eff.items() if v == victim)
    dlg.capture_chord = lambda *_a: None  # Esc in the capture dialog changes nothing
    before = dict(store.get("keyboard.overrides") or {})
    dlg._prompt_shortcut(target)
    assert dict(store.get("keyboard.overrides") or {}) == before
