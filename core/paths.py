from __future__ import annotations

# Qt-free on purpose (instead of QStandardPaths) so every layer can use it.

import os
from pathlib import Path

from contracts.errors import PermissionDeniedError, PersistenceError

APP_NAME: str = "ReplSlide"
# Folder names used before the app was named ReplSlide (newest first); migrated once on start-up.
LEGACY_APP_NAMES: tuple[str, ...] = ("Deixis", "PresentationWorkspace")
LEGACY_APP_NAME: str = LEGACY_APP_NAMES[-1]


def user_profile_dir() -> Path:
    """Return the current user's home directory as an absolute Path."""
    return Path.home().absolute()


def app_config_dir() -> Path:
    """Return the application configuration directory without creating it."""
    override = os.environ.get("PW_CONFIG_DIR")
    if override:
        return Path(override).expanduser().absolute()
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata).expanduser().absolute() / APP_NAME
    return user_profile_dir() / ".config" / APP_NAME


def app_data_dir() -> Path:
    """Return the application local data directory without creating it."""
    override = os.environ.get("PW_DATA_DIR")
    if override:
        return Path(override).expanduser().absolute()
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        return Path(local_appdata).expanduser().absolute() / APP_NAME
    return user_profile_dir() / ".local" / "share" / APP_NAME


def log_dir() -> Path:
    """Return the application log directory without creating it."""
    return app_data_dir() / "logs"


def cache_dir() -> Path:
    """Return the application cache directory without creating it."""
    return app_data_dir() / "cache"


def crash_dir() -> Path:
    """Return the application crash-report directory without creating it."""
    return app_data_dir() / "crash"


def ensure_dir(path: Path) -> Path:
    """Create the directory and any missing parents, then return the path."""
    try:
        path.mkdir(parents=True, exist_ok=True)
    except PermissionError as exc:
        raise PermissionDeniedError(
            "DIR_CREATE_DENIED",
            f"Permission was denied while creating the folder '{path.name}'.",
            "choose_another_folder",
            detail=str(path),
            cause=exc,
        ) from exc
    except OSError as exc:
        raise PersistenceError(
            "DIR_CREATE_FAILED",
            f"Could not create the folder '{path.name}'.",
            "retry",
            detail=str(exc),
            cause=exc,
        ) from exc
    return path


def _migrate_one(new: Path) -> bool:
    if new.exists():
        return False
    old = next((new.with_name(n) for n in LEGACY_APP_NAMES if new.with_name(n).is_dir()), None)
    if old is None:
        return False
    try:
        old.rename(new)
    except OSError:
        return False
    recent = new / "recent_projects.json"
    if recent.is_file():
        # Recent entries (e.g. the bundled samples) pointed into the old folder.
        try:
            text = recent.read_text(encoding="utf-8")
            old_json = str(old).replace("\\", "\\\\")
            new_json = str(new).replace("\\", "\\\\")
            if old_json in text:
                from core.atomicio import atomic_write_text

                atomic_write_text(recent, text.replace(old_json, new_json))
        except (OSError, UnicodeError):
            pass
    return True


def migrate_legacy_dirs() -> list[Path]:
    """Move pre-rename folders (``Deixis`` / ``PresentationWorkspace``) to ``ReplSlide`` once.

    Skipped for folders set by ``PW_CONFIG_DIR`` / ``PW_DATA_DIR``. If a move fails (a file is
    in use) the old folder is left alone and the app starts with fresh settings there.
    """
    moved: list[Path] = []
    if not os.environ.get("PW_CONFIG_DIR") and _migrate_one(app_config_dir()):
        moved.append(app_config_dir())
    if not os.environ.get("PW_DATA_DIR") and _migrate_one(app_data_dir()):
        moved.append(app_data_dir())
    return moved
