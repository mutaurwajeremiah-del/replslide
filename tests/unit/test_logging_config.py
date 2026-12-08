from __future__ import annotations

import logging
from pathlib import Path
from typing import Iterator

import pytest

from core import logging_config


@pytest.fixture(autouse=True)
def _restore_root_logger() -> Iterator[None]:
    """Restore root logger handlers and level after each test."""
    root = logging.getLogger()
    original_level = root.level
    original_handlers = list(root.handlers)
    try:
        yield
    finally:
        for handler in list(root.handlers):
            if handler not in original_handlers:
                root.removeHandler(handler)
                handler.close()
        root.setLevel(original_level)


def test_configure_logging_is_idempotent(tmp_path: Path) -> None:
    """Calling configure_logging twice replaces the managed handler instead of duplicating it."""
    first = logging_config.configure_logging(tmp_path, level="INFO")
    second = logging_config.configure_logging(tmp_path, level="debug")

    assert first == second == tmp_path / "app.log"
    managed = [h for h in logging.getLogger().handlers if getattr(h, "_pw_managed", False)]
    assert len(managed) == 1
    assert logging.getLogger().level == logging.DEBUG


def test_context_ids_appear_in_log_line(tmp_path: Path) -> None:
    """op_id and project_id from ContextVars are formatted into each log line."""
    log_path = logging_config.configure_logging(tmp_path, level="info")
    op_token = logging_config.operation_id_var.set("op-42")
    proj_token = logging_config.project_id_var.set("proj-7")
    try:
        logging.getLogger("test.sample").info("hello world")
    finally:
        logging_config.operation_id_var.reset(op_token)
        logging_config.project_id_var.reset(proj_token)

    lines = logging_config.tail_log(log_path, n=10)
    assert len(lines) == 1
    assert "op=op-42 project=proj-7 hello world" in lines[0]


def test_redact_paths_and_secrets() -> None:
    """redact replaces user profile paths with both slash styles and masks secrets."""
    raw = (
        "Opened C:\\Users\\Alice\\deck.pptx and c:/users/alice/notes.md "
        "with token=abc123 api_key: xyz-999 password=hunter2 secret=top"
    )
    redacted = logging_config.redact(raw, user_profile="C:\\Users\\Alice")

    assert "Alice" not in redacted
    assert "alice" not in redacted
    assert "%USERPROFILE%\\deck.pptx" in redacted
    assert "%USERPROFILE%/notes.md" in redacted
    assert "token=<redacted>" in redacted
    assert "api_key=<redacted>" in redacted
    assert "password=<redacted>" in redacted
    assert "secret=<redacted>" in redacted
    assert "abc123" not in redacted
    assert "xyz-999" not in redacted
    assert "hunter2" not in redacted


def test_tail_log_fewer_lines_and_missing(tmp_path: Path) -> None:
    """tail_log returns all lines when fewer than n exist and [] when missing."""
    missing = tmp_path / "nope.log"
    assert logging_config.tail_log(missing, n=50) == []

    log_file = tmp_path / "app.log"
    log_file.write_text("line1\nline2\nline3\n", encoding="utf-8")
    assert logging_config.tail_log(log_file, n=50) == ["line1", "line2", "line3"]
    assert logging_config.tail_log(log_file, n=2) == ["line2", "line3"]


def test_startup_logging_falls_back_when_user_log_folder_is_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read-only user data folder should not prevent the application from starting."""
    import bootstrap
    from application.workspace_controller import WorkspacePaths

    paths = WorkspacePaths(
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        log_dir=tmp_path / "blocked" / "logs",
    )
    fallback = tmp_path / "temp" / "ReplSlide" / "logs"
    calls: list[Path] = []

    def configure(log_dir: Path, *, level: str) -> Path:
        calls.append(log_dir)
        if log_dir == paths.log_dir:
            raise PermissionError("protected user data folder")
        log_dir.mkdir(parents=True, exist_ok=True)
        return log_dir / "app.log"

    monkeypatch.setattr(bootstrap, "configure_logging", configure)
    monkeypatch.setattr(bootstrap.tempfile, "gettempdir", lambda: str(tmp_path / "temp"))

    resolved, notice = bootstrap._configure_startup_logging(paths)

    assert resolved.log_dir == fallback
    assert calls == [paths.log_dir, fallback]
    assert notice == "Using temporary logs for this session because the normal log folder is unavailable."


def test_startup_logging_continues_when_all_log_folders_are_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If both folders fail, the app reports the limit and can still open its UI."""
    import bootstrap
    from application.workspace_controller import WorkspacePaths

    paths = WorkspacePaths(
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        log_dir=tmp_path / "blocked" / "logs",
    )

    def blocked(*_args: object, **_kwargs: object) -> Path:
        raise PermissionError("protected log folder")

    monkeypatch.setattr(bootstrap, "configure_logging", blocked)
    monkeypatch.setattr(bootstrap.tempfile, "gettempdir", lambda: str(tmp_path / "temp"))

    resolved, notice = bootstrap._configure_startup_logging(paths)

    assert resolved == paths
    assert notice == "Log files are unavailable for this session."
