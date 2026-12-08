from __future__ import annotations

from pathlib import Path

import pytest

from core import paths


def test_env_overrides_win_over_windows_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """PW_CONFIG_DIR and PW_DATA_DIR take precedence over APPDATA and LOCALAPPDATA."""
    cfg_override = tmp_path / "custom_cfg"
    data_override = tmp_path / "custom_data"
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    monkeypatch.setenv("PW_CONFIG_DIR", str(cfg_override))
    monkeypatch.setenv("PW_DATA_DIR", str(data_override))

    assert paths.app_config_dir() == cfg_override.absolute()
    assert paths.app_data_dir() == data_override.absolute()
    assert paths.log_dir() == data_override.absolute() / "logs"
    assert paths.cache_dir() == data_override.absolute() / "cache"
    assert paths.crash_dir() == data_override.absolute() / "crash"
    assert not cfg_override.exists()
    assert not data_override.exists()


def test_windows_env_resolution(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """APPDATA and LOCALAPPDATA resolve under ReplSlide when overrides are unset."""
    appdata = tmp_path / "Roaming"
    local_appdata = tmp_path / "Local"
    monkeypatch.delenv("PW_CONFIG_DIR", raising=False)
    monkeypatch.delenv("PW_DATA_DIR", raising=False)
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setenv("LOCALAPPDATA", str(local_appdata))

    assert paths.app_config_dir() == appdata.absolute() / paths.APP_NAME
    assert paths.app_data_dir() == local_appdata.absolute() / paths.APP_NAME
    assert paths.log_dir() == local_appdata.absolute() / paths.APP_NAME / "logs"


def test_posix_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """POSIX XDG-style defaults are used when no overrides or Windows vars are set."""
    monkeypatch.delenv("PW_CONFIG_DIR", raising=False)
    monkeypatch.delenv("PW_DATA_DIR", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

    assert paths.user_profile_dir() == tmp_path.absolute()
    assert paths.app_config_dir() == tmp_path.absolute() / ".config" / paths.APP_NAME
    assert paths.app_data_dir() == tmp_path.absolute() / ".local" / "share" / paths.APP_NAME
    assert not paths.app_config_dir().exists()
    assert not paths.app_data_dir().exists()


def test_ensure_dir_idempotent(tmp_path: Path) -> None:
    """ensure_dir creates nested folders and succeeds repeatedly when called again."""
    target = tmp_path / "nested" / "folder"
    assert not target.exists()

    first = paths.ensure_dir(target)
    second = paths.ensure_dir(target)

    assert first == target
    assert second == target
    assert target.is_dir()


def test_pre_rename_folders_move_to_replslide_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Settings and recents saved as PresentationWorkspace survive the rename to ReplSlide."""
    appdata = tmp_path / "Roaming"
    local_appdata = tmp_path / "Local"
    monkeypatch.delenv("PW_CONFIG_DIR", raising=False)
    monkeypatch.delenv("PW_DATA_DIR", raising=False)
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setenv("LOCALAPPDATA", str(local_appdata))
    old_cfg = appdata / paths.LEGACY_APP_NAME
    old_data = local_appdata / paths.LEGACY_APP_NAME
    old_cfg.mkdir(parents=True)
    old_data.mkdir(parents=True)
    (old_cfg / "settings.json").write_text('{"values": {}}', encoding="utf-8")
    sample = str(old_data / "samples" / "Lesson").replace("\\", "\\\\")
    (old_data / "recent_projects.json").write_text('{"items": [{"path": "%s"}]}' % sample, encoding="utf-8")

    moved = paths.migrate_legacy_dirs()

    assert set(moved) == {paths.app_config_dir(), paths.app_data_dir()}
    assert (paths.app_config_dir() / "settings.json").is_file()
    assert not old_cfg.exists() and not old_data.exists()
    import json

    recent = json.loads((paths.app_data_dir() / "recent_projects.json").read_text(encoding="utf-8"))
    assert recent["items"][0]["path"] == str(paths.app_data_dir() / "samples" / "Lesson")
    assert paths.migrate_legacy_dirs() == []  # idempotent


def test_interim_deixis_folder_also_migrates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("PW_CONFIG_DIR", raising=False)
    monkeypatch.delenv("PW_DATA_DIR", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    old = tmp_path / "Roaming" / "Deixis"
    old.mkdir(parents=True)
    (old / "settings.json").write_text("{}", encoding="utf-8")
    assert paths.app_config_dir() in paths.migrate_legacy_dirs()
    assert (paths.app_config_dir() / "settings.json").is_file() and not old.exists()
