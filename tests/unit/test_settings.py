from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

import pytest

from contracts.enums import SettingScope
from contracts.settings_schema import SettingSpec
from contracts.testing import RecordingPublisher
from contracts.view_states import SettingsViewState
from core.settings import SettingsStore

_TEST_SPECS: tuple[SettingSpec, ...] = (
    SettingSpec("general.autosave", "General", "Autosave", True, SettingScope.APP, "bool"),
    SettingSpec("editor.font_size", "Editor", "Font Size", 14, SettingScope.APP, "int", minimum=8, maximum=36),
    SettingSpec("editor.line_height", "Editor", "Line Height", 1.4, SettingScope.APP, "float", minimum=1.0, maximum=2.5),
    SettingSpec("annotation.duration", "Annotation", "Duration", None, SettingScope.APP, "float", minimum=0.5, maximum=30.0),
    SettingSpec("appearance.theme", "Appearance", "Theme", "light", SettingScope.APP, "enum", choices=("light", "dark")),
    SettingSpec("general.author", "General", "Author", "", SettingScope.APP, "str"),
    SettingSpec("run.flags", "Run & Build", "Flags", ["-Wall"], SettingScope.APP, "str_list"),
    SettingSpec("keyboard.bindings", "Keyboard", "Bindings", {"next": "Right"}, SettingScope.APP, "dict"),
    SettingSpec("advanced.reset_action", "Advanced & Privacy", "Reset", None, SettingScope.APP, "action"),
    SettingSpec("presentation.window_mode", "Presentation", "Window Mode", "separate", SettingScope.PROJECT, "enum", choices=("aligned", "separate")),
)


class _FakeProjectPort:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}

    def read(self) -> Mapping[str, Any]:
        return dict(self.data)

    def write(self, key: str, value: Any) -> None:
        self.data[key] = value

    def clear(self, key: str) -> None:
        self.data.pop(key, None)


def test_defaults_and_unknown_key(tmp_path: Path) -> None:
    """Defaults are returned before any writes and unknown keys raise KeyError."""
    store = SettingsStore(tmp_path / "settings.json", specs=_TEST_SPECS)
    assert store.load() == []
    assert store.get("general.autosave") is True
    assert store.get("editor.font_size") == 14
    assert store.get("annotation.duration") is None

    with pytest.raises(KeyError):
        store.get("unknown.key")


def test_validation_for_every_kind(tmp_path: Path) -> None:
    """Every SettingSpec kind accepts valid values and rejects invalid ones cleanly."""
    store = SettingsStore(tmp_path / "settings.json", specs=_TEST_SPECS)

    assert store.set("general.autosave", False) is None
    assert store.set("general.autosave", "yes") is not None

    assert store.set("editor.font_size", 18) is None
    assert store.set("editor.font_size", True) is not None
    assert store.set("editor.font_size", 4) is not None
    assert store.set("editor.font_size", 50) is not None

    assert store.set("editor.line_height", 1.8) is None
    assert store.set("editor.line_height", False) is not None
    assert store.set("editor.line_height", 3.0) is not None

    assert store.set("annotation.duration", 2.5) is None
    assert store.set("annotation.duration", None) is None
    assert store.set("annotation.duration", 0.1) is not None

    assert store.set("appearance.theme", "dark") is None
    assert store.set("appearance.theme", "neon") is not None

    assert store.set("general.author", "Teacher") is None
    assert store.set("general.author", 123) is not None

    assert store.set("run.flags", ["-O2", "-Wall"]) is None
    assert store.set("run.flags", ["-O2", 5]) is not None

    assert store.set("keyboard.bindings", {"next": "Space"}) is None
    assert store.set("keyboard.bindings", {1: "Space"}) is not None

    assert store.set("advanced.reset_action", True) == "This is an action, not a value."


def test_persistence_round_trip_and_unknown_keys_preserved(tmp_path: Path) -> None:
    """App settings persist across store instances while preserving unknown keys."""
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(
        json.dumps({"version": 1, "values": {"future.feature": 99, "editor.font_size": 20}}),
        encoding="utf-8",
    )

    store1 = SettingsStore(settings_path, specs=_TEST_SPECS)
    assert store1.load() == []
    assert store1.get("editor.font_size") == 20
    assert store1.set("appearance.theme", "dark") is None

    saved = json.loads(settings_path.read_text(encoding="utf-8"))
    assert saved["values"]["future.feature"] == 99

    store2 = SettingsStore(settings_path, specs=_TEST_SPECS)
    assert store2.load() == []
    assert store2.get("editor.font_size") == 20
    assert store2.get("appearance.theme") == "dark"


def test_corrupt_file_recovery(tmp_path: Path) -> None:
    """Corrupt JSON is renamed to settings.json.corrupt-1 and defaults are used."""
    settings_path = tmp_path / "settings.json"
    settings_path.write_text("{not valid json", encoding="utf-8")

    store = SettingsStore(settings_path, specs=_TEST_SPECS)
    warnings = store.load()

    assert len(warnings) == 1
    assert not settings_path.exists()
    assert (tmp_path / "settings.json.corrupt-1").exists()
    assert store.get("editor.font_size") == 14


def test_project_scope_with_fake_port_and_reset_all(tmp_path: Path) -> None:
    """Project-scope settings route through the port and are untouched by reset_all."""
    pub = RecordingPublisher()
    port = _FakeProjectPort()
    store = SettingsStore(tmp_path / "settings.json", specs=_TEST_SPECS, publisher=pub)

    # Without a project attached, project-scope values stay in memory.
    assert store.set("presentation.window_mode", "aligned") is None
    assert store.get("presentation.window_mode") == "aligned"

    store.attach_project(port)
    assert store.get("presentation.window_mode") == "separate"
    assert store.set("presentation.window_mode", "aligned") is None
    assert port.data["presentation.window_mode"] == "aligned"
    assert store.get("presentation.window_mode") == "aligned"

    assert store.set("editor.font_size", 22) is None
    store.reset_all()
    assert store.get("editor.font_size") == 14
    assert store.get("presentation.window_mode") == "aligned"

    store.reset("presentation.window_mode")
    assert "presentation.window_mode" not in port.data
    assert store.get("presentation.window_mode") == "separate"
    assert isinstance(pub.last(SettingsViewState), SettingsViewState)


def test_subscribe_prefix_notifications(tmp_path: Path) -> None:
    """Prefix subscribers receive updates only for matching keys until unsubscribed."""
    store = SettingsStore(tmp_path / "settings.json", specs=_TEST_SPECS)
    seen: list[tuple[str, Any]] = []

    sub = store.subscribe("editor.", lambda k, v: seen.append((k, v)))
    store.set("general.autosave", False)
    store.set("editor.font_size", 16)
    store.reset("editor.font_size")
    sub.unsubscribe()
    store.set("editor.font_size", 18)

    assert seen == [("editor.font_size", 16), ("editor.font_size", 14)]
