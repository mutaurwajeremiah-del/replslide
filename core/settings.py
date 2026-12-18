from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Protocol, Sequence

from contracts.enums import SettingScope
from contracts.errors import AppError, PersistenceError
from contracts.ports import StatePublisher
from contracts.settings_schema import SETTINGS_TABLE, SettingSpec
from contracts.view_states import SettingEntry, SettingsViewState
from core.atomicio import atomic_write_text
from core.events import Subscription

_logger = logging.getLogger(__name__)
_SCHEMA_VERSION: int = 1


class ProjectSettingsPort(Protocol):
    """Port implemented by ProjectService for project-scoped settings."""

    def read(self) -> Mapping[str, Any]: ...
    def write(self, key: str, value: Any) -> None: ...
    def clear(self, key: str) -> None: ...


class _Subscriber:
    def __init__(self, prefix: str, cb: Callable[[str, Any], None]) -> None:
        self.prefix = prefix
        self.cb = cb
        self.active = True


class SettingsStore:
    """Validated settings store supporting app JSON persistence and project-scope overrides."""

    def __init__(
        self,
        path: Path,
        *,
        specs: Sequence[SettingSpec] = SETTINGS_TABLE,
        project: Optional[ProjectSettingsPort] = None,
        publisher: Optional[StatePublisher] = None,
    ) -> None:
        """Initialize the store with a JSON file path, schema specs, and optional ports."""
        self._path = path
        self._spec_list: tuple[SettingSpec, ...] = tuple(specs)
        self._specs: dict[str, SettingSpec] = {spec.key: spec for spec in self._spec_list}
        self._project = project
        self._publisher = publisher
        self._app_values: dict[str, Any] = {}
        self._unknown_values: dict[str, Any] = {}
        self._project_memory: dict[str, Any] = {}
        self._subscribers: list[_Subscriber] = []
        self._save_error_handler: Optional[Callable[[str], None]] = None

    def set_save_error_handler(self, handler: Optional[Callable[[str], None]]) -> None:
        """Tell the UI when a change could not be saved (file locked or read-only)."""
        self._save_error_handler = handler

    def _save_failed(self, exc: AppError) -> str:
        """Report a failed save in plain words and return the message."""
        msg = f"{exc.info.safe_message} The setting was not changed."
        _logger.warning("Settings save failed: %s (%s)", exc.info.code, exc.info.detail)
        if self._save_error_handler is not None:
            try:
                self._save_error_handler(msg)
            except Exception:
                _logger.exception("Settings save-error handler failed")
        return msg

    def _commit_app_values(self, previous: dict[str, Any]) -> Optional[str]:
        """Write app values to disk; on failure restore ``previous`` so the screen never shows
        a value that is not on disk, remove the abandoned temp file, and return the message."""
        try:
            self._save_app_file()
            return None
        except PersistenceError as exc:
            self._app_values = previous
            self._discard_temp_file(exc.info.detail)
            return self._save_failed(exc)

    def _discard_temp_file(self, detail: Optional[str]) -> None:
        if not detail:
            return
        tmp = Path(detail)
        if (tmp.parent == self._path.parent and tmp.name.startswith(f".{self._path.name}.")
                and tmp.name.endswith(".tmp")):
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def load(self) -> list[str]:
        """Load app-scope settings from disk, recovering gracefully from invalid or corrupt data."""
        warnings: list[str] = []
        self._app_values = {}
        self._unknown_values = {}

        if not self._path.exists():
            self._publish()
            return warnings

        try:
            raw_text = self._path.read_text(encoding="utf-8")
            parsed = json.loads(raw_text)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
            backup = self._quarantine_corrupt_file()
            warnings.append(
                f"Settings file '{self._path.name}' was unreadable and was moved to '{backup.name}'."
            )
            _logger.warning("Corrupt settings file moved to %s: %s", backup, exc)
            self._publish()
            return warnings

        if not isinstance(parsed, dict) or not isinstance(parsed.get("values", {}), dict):
            backup = self._quarantine_corrupt_file()
            warnings.append(
                f"Settings file '{self._path.name}' had an invalid structure and was moved to '{backup.name}'."
            )
            self._publish()
            return warnings

        raw_values: Mapping[str, Any] = parsed.get("values", {})
        for key, value in raw_values.items():
            spec = self._specs.get(key)
            if spec is None:
                # Preserve unknown keys for forward compatibility across app versions.
                self._unknown_values[key] = value
                continue
            normalized, err = self._validate(spec, value)
            if err is not None:
                warnings.append(
                    f"Setting '{key}' had an invalid value and was reset to its default: {err}"
                )
                continue
            self._app_values[key] = normalized

        self._publish()
        return warnings

    def get(self, key: str) -> Any:
        """Return the effective value for key, raising KeyError for unknown keys."""
        spec = self._require_spec(key)
        if spec.scope == SettingScope.PROJECT:
            if self._project is not None:
                proj_values = self._project.read()
                if key in proj_values:
                    return proj_values[key]
            elif key in self._project_memory:
                return self._project_memory[key]
        if key in self._app_values:
            return self._app_values[key]
        return spec.default

    def set(self, key: str, value: Any) -> Optional[str]:
        """Validate and apply a setting value, returning None on success or a validation message."""
        spec = self._require_spec(key)
        normalized, err = self._validate(spec, value)
        if err is not None:
            return err

        if spec.scope == SettingScope.PROJECT:
            if self._project is not None:
                try:
                    self._project.write(key, normalized)
                except AppError as exc:
                    return self._save_failed(exc)
            else:
                self._project_memory[key] = normalized
        else:
            previous = dict(self._app_values)
            self._app_values[key] = normalized
            failed = self._commit_app_values(previous)
            if failed is not None:
                return failed

        self._notify(key, normalized)
        self._publish()
        return None

    def reset(self, key: str) -> Optional[str]:
        """Reset a single setting to its default; returns a message if it could not be saved."""
        spec = self._require_spec(key)
        if spec.scope == SettingScope.PROJECT:
            if self._project is not None:
                try:
                    self._project.clear(key)
                except AppError as exc:
                    return self._save_failed(exc)
            else:
                self._project_memory.pop(key, None)
        else:
            previous = dict(self._app_values)
            self._app_values.pop(key, None)
            failed = self._commit_app_values(previous)
            if failed is not None:
                return failed

        self._notify(key, self.get(key))
        self._publish()
        return None

    def reset_all(self) -> Optional[str]:
        """Reset all app-scope settings to their defaults without touching project settings."""
        reset_keys = [
            key
            for key in list(self._app_values.keys())
            if self._specs.get(key) is not None and self._specs[key].scope == SettingScope.APP
        ]
        previous = dict(self._app_values)
        for key in reset_keys:
            self._app_values.pop(key, None)
        failed = self._commit_app_values(previous)
        if failed is not None:
            return failed

        for key in reset_keys:
            self._notify(key, self.get(key))
        self._publish()
        return None

    def subscribe(self, key_prefix: str, cb: Callable[[str, Any], None]) -> Subscription:
        """Subscribe to change notifications for keys starting with key_prefix."""
        sub = _Subscriber(key_prefix, cb)
        self._subscribers.append(sub)

        def _remove() -> None:
            sub.active = False
            try:
                self._subscribers.remove(sub)
            except ValueError:
                pass

        return Subscription(_remove)

    def view_state(self) -> SettingsViewState:
        """Build an immutable SettingsViewState snapshot for all known specs."""
        entries = tuple(
            SettingEntry(
                key=spec.key,
                category=spec.category,
                label=spec.label,
                value=self.get(spec.key),
                default=spec.default,
                scope=spec.scope,
                validation_message=None,
            )
            for spec in self._spec_list
        )
        return SettingsViewState(entries=entries)

    def attach_project(self, port: Optional[ProjectSettingsPort]) -> None:
        """Attach or detach the project-scope settings port and publish updated state."""
        self._project = port
        self._publish()

    def _require_spec(self, key: str) -> SettingSpec:
        spec = self._specs.get(key)
        if spec is None:
            raise KeyError(key)
        return spec

    def _validate(self, spec: SettingSpec, value: Any) -> tuple[Any, Optional[str]]:
        kind = spec.kind
        if kind == "action":
            return None, "This is an action, not a value."

        if kind == "bool":
            if not isinstance(value, bool):
                return None, f"'{spec.label}' must be true or false."
            return value, None

        if kind == "int":
            if value is None and spec.default is None:
                return None, None
            if isinstance(value, bool) or not isinstance(value, int):
                return None, f"'{spec.label}' must be a whole number."
            if spec.minimum is not None and value < spec.minimum:
                return None, f"'{spec.label}' must be at least {spec.minimum:g}."
            if spec.maximum is not None and value > spec.maximum:
                return None, f"'{spec.label}' must be at most {spec.maximum:g}."
            return value, None

        if kind == "float":
            if value is None and spec.default is None:
                return None, None
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                return None, f"'{spec.label}' must be a finite number."
            num = float(value)
            if spec.minimum is not None and num < spec.minimum:
                return None, f"'{spec.label}' must be at least {spec.minimum:g}."
            if spec.maximum is not None and num > spec.maximum:
                return None, f"'{spec.label}' must be at most {spec.maximum:g}."
            return num, None

        if kind == "enum":
            if spec.choices is None or value not in spec.choices:
                return None, f"'{spec.label}' must be one of the allowed choices."
            return value, None

        if kind == "str":
            if not isinstance(value, str):
                return None, f"'{spec.label}' must be text."
            return value, None

        if kind == "str_list":
            if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) for item in value):
                return None, f"'{spec.label}' must be a list of text items."
            return list(value), None

        if kind == "dict":
            if not isinstance(value, dict) or not all(isinstance(k, str) for k in value.keys()):
                return None, f"'{spec.label}' must be a mapping with text keys."
            return dict(value), None

        return None, f"Unsupported setting kind '{kind}'."

    def _save_app_file(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        merged: dict[str, Any] = {**self._unknown_values, **self._app_values}
        payload = json.dumps({"version": _SCHEMA_VERSION, "values": merged}, indent=2, sort_keys=True) + "\n"
        atomic_write_text(self._path, payload)

    def _quarantine_corrupt_file(self) -> Path:
        index = 1
        while True:
            candidate = self._path.with_name(f"{self._path.name}.corrupt-{index}")
            if not candidate.exists():
                self._path.rename(candidate)
                return candidate
            index += 1

    def _notify(self, key: str, value: Any) -> None:
        for sub in list(self._subscribers):
            if not sub.active or not key.startswith(sub.prefix):
                continue
            try:
                sub.cb(key, value)
            except Exception:
                _logger.exception("Settings subscriber failed for key %s", key)

    def _publish(self) -> None:
        if self._publisher is not None:
            self._publisher.publish(self.view_state())
