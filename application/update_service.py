"""Safe in-app update service with HTTPS + SHA-256 verification & backup/rollback (R3-8).

Qt-free. Respects offline/don't-check settings (zero telemetry). Integrates with
Velopack when installed (without requiring ``velopack`` or ``vpk`` to be installed).
"""
from __future__ import annotations

import importlib.util
import json
import logging
import shutil
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional, Tuple

from domain.updates import (
    UpdateCheckResult,
    UpdateRelease,
    UpdateSettings,
    can_apply_update_now,
    is_newer_version,
    release_page,
    validate_https_url,
    verify_sha256,
)


_log = logging.getLogger(__name__)


def is_velopack_available() -> bool:
    """Return True only if the optional ``velopack`` Python SDK is installed."""
    return importlib.util.find_spec("velopack") is not None


class HttpsOnlyRedirects(urllib.request.HTTPRedirectHandler):
    """An encrypted request must never be sent on to a plain one."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, validate_https_url(newurl))


def _default_fetch(url: str) -> bytes:
    safe = validate_https_url(url)
    req = urllib.request.Request(
        safe,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "ReplSlide"},
    )
    with urllib.request.build_opener(HttpsOnlyRedirects).open(req, timeout=15) as resp:
        return resp.read(2 * 1024 * 1024)


def _default_download(url: str, dest: Path) -> None:
    safe = validate_https_url(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.build_opener(HttpsOnlyRedirects).open(safe, timeout=60) as resp, dest.open("wb") as fh:
        shutil.copyfileobj(resp, fh)


class UpdateService:
    """Checks, verifies, stages, and safely backs up before updating ReplSlide."""

    def __init__(
        self,
        *,
        current_version: str,
        settings: Optional[UpdateSettings] = None,
        fetcher: Callable[[str], bytes] = _default_fetch,
    ) -> None:
        self.current_version = current_version
        self.settings = settings or UpdateSettings()
        self._fetcher = fetcher
        self.pending_on_close: Optional[Path] = None

    def check_for_updates(self) -> UpdateCheckResult:
        if not self.settings.auto_check:
            return UpdateCheckResult(status="disabled", message="Update checks are turned off.")
        if self.settings.offline_mode:
            return UpdateCheckResult(status="offline", message="Offline mode: update check skipped.")
        try:
            url = validate_https_url(self.settings.feed_url)
            raw = self._fetcher(url)
            data = json.loads(raw.decode("utf-8"))
        except OSError as exc:  # no network, a time-out, or GitHub refusing (it limits checks per hour)
            _log.info("update check failed: %s", exc)
            return UpdateCheckResult(status="error", message="GitHub could not be reached. Check the internet "
                                                             "connection, or try again later.")
        except (ValueError, UnicodeDecodeError, RecursionError) as exc:
            _log.info("update check gave a bad answer: %s", exc)
            return UpdateCheckResult(status="error", message="GitHub gave an answer ReplSlide could not read. Try again later.")

        if not isinstance(data, dict):
            return UpdateCheckResult(status="error", message="Update feed returned an unexpected format.")
        tag = str(data.get("tag_name", "")).strip()
        version = tag.lstrip("vV")
        if not version:
            return UpdateCheckResult(status="error", message="Update feed is missing tag_name.")
        if not is_newer_version(version, self.current_version):
            return UpdateCheckResult(status="up_to_date", message=f"ReplSlide {self.current_version} is up to date.")

        assets = data.get("assets", [])
        if not isinstance(assets, list):
            assets = []
        picked = next(
            (a for a in assets if isinstance(a, dict) and str(a.get("name", "")).endswith(".zip")),
            None,
        )
        picked = picked or {}  # the version counts even while its download is being added
        try:
            dl_url = validate_https_url(str(picked["browser_download_url"])) if picked else ""
        except (KeyError, ValueError) as exc:
            return UpdateCheckResult(status="error", message=str(exc))

        digest = str(picked.get("digest", "")).strip()
        if digest.lower().startswith("sha256:"):
            digest = digest[7:].strip()
        release = UpdateRelease(
            version=version,
            tag_name=tag,
            notes=str(data.get("body", "")),
            asset_name=str(picked.get("name", "")),
            download_url=dl_url,
            sha256=digest,
            page_url=release_page(str(data.get("html_url", ""))),
        )
        return UpdateCheckResult(
            status="update_available",
            message=f"ReplSlide {version} is available.",
            release=release,
        )

    def download_and_verify(
        self,
        release: UpdateRelease,
        dest_path: Path,
        *,
        downloader: Callable[[str, Path], None] = _default_download,
    ) -> Tuple[bool, str]:
        """Download over HTTPS and verify SHA-256; delete tampered files immediately."""
        dest = Path(dest_path)
        try:
            url = validate_https_url(release.download_url)
            downloader(url, dest)
        except Exception as exc:
            dest.unlink(missing_ok=True)
            return False, f"Download failed: {exc}"
        if not release.sha256 or not verify_sha256(dest, release.sha256):
            dest.unlink(missing_ok=True)
            return False, "Update package failed SHA-256 integrity verification and was deleted."
        return True, "Verified."

    def schedule_or_apply(self, package_path: Path, *, show_running: bool, has_unsaved_files: bool) -> str:
        """Never restart during a live show or with unsaved work."""
        decision = can_apply_update_now(show_running=show_running, has_unsaved_files=has_unsaved_files)
        if not decision.can_apply_now:
            self.pending_on_close = Path(package_path)
            return decision.recommended_action
        return decision.recommended_action

    def backup_before_migration(self, config_dir: Path, backups_root: Path) -> Path:
        """Copy user settings into a timestamped backup folder before migrating."""
        src = Path(config_dir)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        dest = Path(backups_root) / f"backup-{self.current_version}-{stamp}"
        dest.mkdir(parents=True, exist_ok=True)
        for item in src.iterdir():
            if item.is_file():
                shutil.copy2(item, dest / item.name)
        return dest

    def rollback_backup(self, backup_dir: Path, config_dir: Path) -> None:
        """Restore backed-up settings files into ``config_dir``."""
        src = Path(backup_dir)
        dst = Path(config_dir)
        dst.mkdir(parents=True, exist_ok=True)
        for item in src.iterdir():
            if item.is_file():
                shutil.copy2(item, dst / item.name)
