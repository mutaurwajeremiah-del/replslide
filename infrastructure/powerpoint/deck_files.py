from __future__ import annotations

# NOTE: fingerprint() uses core.atomicio.sha256_file when compute_hash=True so tests can spy on hash computation calls.
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import os
from pathlib import Path
import re
import sys
import zipfile
from typing import Callable, Optional

from contracts.enums import ErrorClass
from contracts.errors import ErrorInfo
from core.atomicio import sha256_file

ACCEPTED_EXTENSIONS: frozenset[str] = frozenset({".pptx", ".ppsx", ".pptm"})
_OLE2_MAGIC: bytes = bytes.fromhex("D0CF11E0A1B11AE1")
_ZONE_ID_RE = re.compile(r"ZoneId\s*=\s*(\d+)")


@dataclass(frozen=True)
class DeckFingerprint:
    """Fast file metadata plus optional content hash for change detection."""

    size_bytes: int
    mtime_ns: int
    sha256: str  # "" until computed


@dataclass(frozen=True)
class DeckReport:
    """Pre-flight inspection report for a PowerPoint file."""

    path: str
    extension: str
    size_bytes: int
    mtime_utc: str
    fingerprint: DeckFingerprint
    is_encrypted: bool
    is_from_internet: bool
    is_locked: bool
    is_very_large: bool
    macro_enabled_format: bool
    error: Optional[ErrorInfo]


def read_zone_id(path: Path) -> Optional[int]:
    """Read the Mark-of-the-Web ZoneId from '<path>:Zone.Identifier' on Windows; return None elsewhere."""
    if sys.platform != "win32":
        return None
    ads_path = f"{path}:Zone.Identifier"
    try:
        with open(ads_path, "r", encoding="utf-8", errors="ignore") as fh:
            content = fh.read(4096)
        m = _ZONE_ID_RE.search(content)
        return int(m.group(1)) if m else None
    except OSError:
        return None


def is_encrypted_office(path: Path) -> bool:
    """Return True if an OOXML extension file begins with the OLE2 compound document magic header."""
    p = Path(path)
    if p.suffix.lower() not in ACCEPTED_EXTENSIONS:
        return False
    try:
        with open(p, "rb") as fh:
            header = fh.read(8)
        return header == _OLE2_MAGIC
    except OSError:
        return False


def is_locked(path: Path) -> bool:
    """Probe whether the deck file is exclusively locked or has an active Office owner lock file (~$...)."""
    p = Path(path)
    if not p.is_file():
        return False
    owner_lock = p.with_name(f"~${p.name}")
    if owner_lock.is_file():
        return True
    try:
        with open(p, "rb") as fh:
            fh.read(1)
        return False
    except PermissionError:
        return True
    except OSError:
        return True


def fingerprint(path: Path, *, compute_hash: bool = True) -> DeckFingerprint:
    """Compute a DeckFingerprint from stat (size_bytes, mtime_ns) and optional chunked SHA-256."""
    p = Path(path)
    st = p.stat()
    digest = sha256_file(p) if compute_hash else ""
    return DeckFingerprint(
        size_bytes=st.st_size,
        mtime_ns=st.st_mtime_ns,
        sha256=digest,
    )


def inspect_deck(
    path: Path,
    *,
    compute_hash: bool = True,
    very_large_bytes: int = 200 * 1024 * 1024,
    zone_reader: Callable[[Path], Optional[int]] = read_zone_id,
    lock_probe: Callable[[Path], bool] = is_locked,
) -> DeckReport:
    """Inspect a PowerPoint file without launching PowerPoint, returning flags and any blocking ErrorInfo."""
    p = Path(path)
    ext = p.suffix.lower()
    macro_enabled = ext == ".pptm"

    if not p.is_file():
        empty_fp = DeckFingerprint(size_bytes=0, mtime_ns=0, sha256="")
        return DeckReport(
            path=str(p),
            extension=ext,
            size_bytes=0,
            mtime_utc="",
            fingerprint=empty_fp,
            is_encrypted=False,
            is_from_internet=False,
            is_locked=False,
            is_very_large=False,
            macro_enabled_format=macro_enabled,
            error=ErrorInfo(
                error_class=ErrorClass.VALIDATION,
                code="DECK_MISSING",
                safe_message=f"Couldn't open {p.name}: the file was not found.",
                recovery_action="choose_another_file",
            ),
        )

    st = p.stat()
    mtime_utc = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    zone_id = zone_reader(p)
    from_internet = zone_id is not None and zone_id >= 3
    very_large = st.st_size > very_large_bytes

    if ext == ".ppt":
        fp = DeckFingerprint(size_bytes=st.st_size, mtime_ns=st.st_mtime_ns, sha256="")
        return DeckReport(
            path=str(p),
            extension=ext,
            size_bytes=st.st_size,
            mtime_utc=mtime_utc,
            fingerprint=fp,
            is_encrypted=False,
            is_from_internet=from_internet,
            is_locked=False,
            is_very_large=very_large,
            macro_enabled_format=False,
            error=ErrorInfo(
                error_class=ErrorClass.VALIDATION,
                code="DECK_LEGACY_FORMAT",
                safe_message=f"Couldn't open {p.name}: legacy .ppt files are not supported. Save the file as .pptx in PowerPoint or choose another file.",
                recovery_action="choose_another_file",
            ),
        )

    if ext not in ACCEPTED_EXTENSIONS:
        fp = DeckFingerprint(size_bytes=st.st_size, mtime_ns=st.st_mtime_ns, sha256="")
        return DeckReport(
            path=str(p),
            extension=ext,
            size_bytes=st.st_size,
            mtime_utc=mtime_utc,
            fingerprint=fp,
            is_encrypted=False,
            is_from_internet=from_internet,
            is_locked=False,
            is_very_large=very_large,
            macro_enabled_format=False,
            error=ErrorInfo(
                error_class=ErrorClass.VALIDATION,
                code="DECK_UNSUPPORTED",
                safe_message=f"Couldn't open {p.name}: '{ext or 'no extension'}' is not a supported PowerPoint format.",
                recovery_action="choose_another_file",
            ),
        )

    locked = lock_probe(p)
    if locked:
        fp = DeckFingerprint(size_bytes=st.st_size, mtime_ns=st.st_mtime_ns, sha256="")
        return DeckReport(
            path=str(p),
            extension=ext,
            size_bytes=st.st_size,
            mtime_utc=mtime_utc,
            fingerprint=fp,
            is_encrypted=False,
            is_from_internet=from_internet,
            is_locked=True,
            is_very_large=very_large,
            macro_enabled_format=macro_enabled,
            error=ErrorInfo(
                error_class=ErrorClass.PERMISSION,
                code="DECK_LOCKED",
                safe_message=f"Couldn't open {p.name}: it is currently locked by another program. Close the other program or copy the deck into the project.",
                recovery_action="close_other_program",
            ),
        )

    encrypted = is_encrypted_office(p)
    if encrypted:
        fp = DeckFingerprint(size_bytes=st.st_size, mtime_ns=st.st_mtime_ns, sha256="")
        return DeckReport(
            path=str(p),
            extension=ext,
            size_bytes=st.st_size,
            mtime_utc=mtime_utc,
            fingerprint=fp,
            is_encrypted=True,
            is_from_internet=from_internet,
            is_locked=False,
            is_very_large=very_large,
            macro_enabled_format=macro_enabled,
            error=ErrorInfo(
                error_class=ErrorClass.VALIDATION,
                code="DECK_ENCRYPTED",
                safe_message=f"Couldn't open {p.name}: it's password-protected. Remove the password or choose another file.",
                recovery_action="choose_another_file",
            ),
        )

    if not _looks_like_pptx(p):
        fp = DeckFingerprint(size_bytes=st.st_size, mtime_ns=st.st_mtime_ns, sha256="")
        return DeckReport(
            path=str(p),
            extension=ext,
            size_bytes=st.st_size,
            mtime_utc=mtime_utc,
            fingerprint=fp,
            is_encrypted=False,
            is_from_internet=from_internet,
            is_locked=False,
            is_very_large=very_large,
            macro_enabled_format=macro_enabled,
            error=ErrorInfo(
                error_class=ErrorClass.VALIDATION,
                code="DECK_NOT_POWERPOINT",
                safe_message=(
                    f"Couldn't open {p.name}: it isn't a PowerPoint file ReplSlide can read. It may "
                    "be empty, damaged, or another kind of file renamed to .pptx. Open it in "
                    "PowerPoint and save it again, or choose another file."
                ),
                recovery_action="choose_another_file",
            ),
        )

    fp = fingerprint(p, compute_hash=compute_hash)
    return DeckReport(
        path=str(p),
        extension=ext,
        size_bytes=st.st_size,
        mtime_utc=mtime_utc,
        fingerprint=fp,
        is_encrypted=False,
        is_from_internet=from_internet,
        is_locked=False,
        is_very_large=very_large,
        macro_enabled_format=macro_enabled,
        error=None,
    )


def _looks_like_pptx(path: Path) -> bool:
    """A .pptx/.pptm is a zip holding ppt/presentation.xml. A zero-byte or random file used to
    attach without complaint and then showed no slides (hardening sweep 2026-12-10)."""
    try:
        with zipfile.ZipFile(path) as zf:
            return "ppt/presentation.xml" in zf.namelist()
    except (zipfile.BadZipFile, OSError, ValueError):
        return False


class ChangeKind(str, Enum):
    """Classification of on-disk changes to a watched presentation file."""

    MODIFIED = "modified"
    MISSING = "missing"
    RESTORED = "restored"


@dataclass(frozen=True)
class DeckChange:
    """Notification returned by DeckWatcher.poll() when the deck state changes."""

    kind: ChangeKind
    fingerprint: Optional[DeckFingerprint]


class DeckWatcher:
    """Two-stage (size+mtime, then SHA-256) polling watcher for an attached presentation file."""

    def __init__(self, path: Path, baseline: DeckFingerprint) -> None:
        """Initialize watcher for path starting from baseline fingerprint."""
        self._path = Path(path)
        if not baseline.sha256 and self._path.is_file():
            self._baseline = fingerprint(self._path, compute_hash=True)
        else:
            self._baseline = baseline
        self._is_missing = False
        self._last_reported: Optional[ tuple[ChangeKind, Optional[str]] ] = None

    def poll(self) -> Optional[DeckChange]:
        """Check for changes; compute SHA-256 only when size or mtime_ns differs from baseline."""
        if not self._path.is_file():
            if not self._is_missing:
                self._is_missing = True
                self._last_reported = (ChangeKind.MISSING, None)
                return DeckChange(kind=ChangeKind.MISSING, fingerprint=None)
            return None

        try:
            st = self._path.stat()
        except OSError:
            if not self._is_missing:
                self._is_missing = True
                self._last_reported = (ChangeKind.MISSING, None)
                return DeckChange(kind=ChangeKind.MISSING, fingerprint=None)
            return None

        if self._is_missing:
            self._is_missing = False
            digest = sha256_file(self._path)
            current_fp = DeckFingerprint(
                size_bytes=st.st_size,
                mtime_ns=st.st_mtime_ns,
                sha256=digest,
            )
            self._baseline = current_fp
            self._last_reported = (ChangeKind.RESTORED, digest)
            return DeckChange(kind=ChangeKind.RESTORED, fingerprint=current_fp)

        if st.st_size == self._baseline.size_bytes and st.st_mtime_ns == self._baseline.mtime_ns:
            return None

        # Size or mtime changed: compute sha256
        digest = sha256_file(self._path)
        current_fp = DeckFingerprint(
            size_bytes=st.st_size,
            mtime_ns=st.st_mtime_ns,
            sha256=digest,
        )

        if digest == self._baseline.sha256:
            # Touched without content change: silently update baseline mtime_ns
            self._baseline = current_fp
            return None

        state_token = (ChangeKind.MODIFIED, digest)
        if self._last_reported == state_token:
            self._baseline = current_fp
            return None

        self._baseline = current_fp
        self._last_reported = state_token
        return DeckChange(kind=ChangeKind.MODIFIED, fingerprint=current_fp)

    def accept(self) -> None:
        """Re-baseline the watcher to the current on-disk file state."""
        if not self._path.is_file():
            self._is_missing = True
            return
        self._is_missing = False
        self._baseline = fingerprint(self._path, compute_hash=True)
        self._last_reported = None
