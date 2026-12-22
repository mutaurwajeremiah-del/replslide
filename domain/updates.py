"""In-app update domain models & security checks (Build File §3.4.1, R3-8).

Qt-free. Integrity relies on HTTPS + SHA-256 verification (no code-signing cert yet).
Never recommends applying an update while a show is running or files are unsaved.
"""
from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

DEFAULT_UPDATE_FEED_URL = (
    "https://api.github.com/repos/mutaurwajeremiah-del/replslide/releases/latest"
)


RELEASES_PAGE = "https://github.com/mutaurwajeremiah-del/replslide/releases"


def release_page(url: str) -> str:
    """The release's own page; anything outside this project's releases becomes the latest page."""
    return url if url.startswith(RELEASES_PAGE + "/") and url.isprintable() else RELEASES_PAGE + "/latest"


def validate_https_url(url: str) -> str:
    """Refuse any non-HTTPS or malformed URL."""
    s = (url or "").strip()
    parsed = urlparse(s)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ValueError(f"Update URL must use HTTPS: {url!r}")
    return s


def parse_version_tuple(version: str) -> tuple[int, ...]:
    clean = (version or "").strip().lstrip("vV")
    nums = re.findall(r"\d+", clean.split("-", 1)[0])
    return tuple(int(n) for n in nums) if nums else (0,)


def is_newer_version(candidate: str, current: str) -> bool:
    c = parse_version_tuple(candidate)
    cur = parse_version_tuple(current)
    max_len = max(len(c), len(cur))
    c_pad = c + (0,) * (max_len - len(c))
    cur_pad = cur + (0,) * (max_len - len(cur))
    return c_pad > cur_pad


def verify_sha256(path: Path, expected_hex: str) -> bool:
    """Verify file SHA-256 digest in constant time."""
    clean_expected = (expected_hex or "").strip().lower()
    if clean_expected.startswith("sha256:"):
        clean_expected = clean_expected[7:].strip()
    if not re.fullmatch(r"[0-9a-f]{64}", clean_expected):
        return False
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return hmac.compare_digest(h.hexdigest().lower(), clean_expected)


@dataclass(frozen=True)
class UpdateSettings:
    auto_check: bool = True
    offline_mode: bool = False
    feed_url: str = DEFAULT_UPDATE_FEED_URL


@dataclass(frozen=True)
class UpdateRelease:
    version: str
    tag_name: str
    notes: str
    asset_name: str
    download_url: str
    sha256: str
    page_url: str = RELEASES_PAGE + "/latest"


@dataclass(frozen=True)
class UpdateCheckResult:
    status: str  # "up_to_date" | "update_available" | "disabled" | "offline" | "error"
    message: str = ""
    release: Optional[UpdateRelease] = None


@dataclass(frozen=True)
class ApplyDecision:
    can_apply_now: bool
    recommended_action: str
    reason: str = ""


def can_apply_update_now(*, show_running: bool, has_unsaved_files: bool) -> ApplyDecision:
    """Never apply-and-restart during a live presentation or with unsaved work."""
    if show_running:
        return ApplyDecision(
            can_apply_now=False,
            recommended_action="Install when I close ReplSlide",
            reason="A live show is running.",
        )
    if has_unsaved_files:
        return ApplyDecision(
            can_apply_now=False,
            recommended_action="Install when I close ReplSlide",
            reason="There are unsaved files open.",
        )
    return ApplyDecision(
        can_apply_now=True,
        recommended_action="Install and restart now",
        reason="",
    )
