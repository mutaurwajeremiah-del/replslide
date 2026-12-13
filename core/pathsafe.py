from __future__ import annotations

import os
import stat
import zipfile
from pathlib import Path
from typing import Mapping, Optional, Union

from contracts.errors import ValidationError

PathLike = Union[str, Path]

RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)

ILLEGAL_CHARS: str = '<>:"/\\|?*' + "".join(chr(code) for code in range(32))

_ILLEGAL_CHAR_SET: frozenset[str] = frozenset(ILLEGAL_CHARS)
_ZIP_READ_CHUNK: int = 64 * 1024


def is_reserved_name(name: str) -> bool:
    """Return True if the name matches a Windows reserved device name."""
    # Windows treats reserved names as reserved even with extensions or trailing dots.
    cleaned = name.strip().rstrip(".")
    if not cleaned:
        return False
    stem = cleaned.split(".", 1)[0].upper()
    return stem in RESERVED_NAMES


def validate_name(name: str, *, what: str = "name", max_len: int = 100) -> str:
    """Validate and return a stripped cross-platform filename or item name."""
    cleaned = name.strip()
    if not cleaned:
        raise ValidationError(
            "NAME_INVALID",
            f"The {what} cannot be empty.",
        )
    if len(cleaned) > max_len:
        raise ValidationError(
            "NAME_INVALID",
            f"The {what} '{cleaned[:24]}...' is longer than the {max_len}-character limit.",
        )
    if any(ch in _ILLEGAL_CHAR_SET for ch in cleaned):
        raise ValidationError(
            "NAME_INVALID",
            f"The {what} '{cleaned}' contains characters that are not allowed in file names.",
        )
    if cleaned.endswith(".") or cleaned.endswith(" "):
        raise ValidationError(
            "NAME_INVALID",
            f"The {what} '{cleaned}' cannot end with a dot or space.",
        )
    if is_reserved_name(cleaned):
        raise ValidationError(
            "NAME_INVALID",
            f"The {what} '{cleaned}' is a reserved system name.",
        )
    return cleaned


def normalize_for_compare(p: PathLike) -> str:
    """Normalize a path string to forward slashes and casefold without touching disk."""
    # Convert backslashes first so Windows paths normalize consistently on POSIX hosts.
    raw = str(p).replace("\\", "/")
    normalized = os.path.normpath(raw).replace("\\", "/")
    return normalized.casefold()


def same_path(a: PathLike, b: PathLike) -> bool:
    """Return True if two paths refer to the same normalized location."""
    return normalize_for_compare(a) == normalize_for_compare(b)


def is_within(root: Path, candidate: Path) -> bool:
    """Return True if candidate resolves inside root, following existing symlinks."""
    resolved_root = root.resolve(strict=False)
    resolved_candidate = candidate.resolve(strict=False)
    return resolved_candidate.is_relative_to(resolved_root)


def _has_drive_prefix(raw: str) -> bool:
    return len(raw) >= 2 and raw[0].isalpha() and raw[1] == ":"


def resolve_inside(root: Path, rel: PathLike) -> Path:
    """Resolve a relative path inside root, rejecting escapes and reserved segments."""
    raw = str(rel)
    if "\x00" in raw or _has_drive_prefix(raw) or raw.startswith(("/", "\\")) or Path(raw).is_absolute():
        raise ValidationError(
            "PATH_ESCAPES_ROOT",
            f"The path '{raw}' must stay inside '{root.name}'.",
        )
    parts = [seg for seg in raw.replace("\\", "/").split("/") if seg not in ("", ".")]
    for seg in parts:
        # ':' inside a name addresses a hidden NTFS alternate data stream ("file.txt:x").
        if seg == ".." or ":" in seg or is_reserved_name(seg):
            raise ValidationError(
                "PATH_ESCAPES_ROOT",
                f"The path '{raw}' is not allowed inside '{root.name}'.",
            )
    resolved_root = root.resolve(strict=False)
    candidate = resolved_root.joinpath(*parts) if parts else resolved_root
    resolved_candidate = candidate.resolve(strict=False)
    if not is_within(resolved_root, resolved_candidate):
        raise ValidationError(
            "PATH_ESCAPES_ROOT",
            f"The path '{raw}' points outside '{root.name}'.",
        )
    return resolved_candidate


def to_project_relative(root: Path, path: Path) -> str:
    """Return a POSIX-style path relative to root, or raise if outside root."""
    resolved_root = root.resolve(strict=False)
    resolved_path = path.resolve(strict=False)
    if not resolved_path.is_relative_to(resolved_root):
        raise ValidationError(
            "PATH_ESCAPES_ROOT",
            f"The path '{path.name}' is outside '{root.name}'.",
        )
    return resolved_path.relative_to(resolved_root).as_posix()


def long_path(path: Path) -> str:
    """Add the Windows extended-length prefix for long absolute paths."""
    raw = str(path)
    if os.name == "nt" and path.is_absolute() and len(raw) >= 240:
        if raw.startswith("\\\\?\\"):
            return raw
        if raw.startswith("\\\\"):
            return "\\\\?\\UNC\\" + raw[2:]
        return "\\\\?\\" + raw
    return raw


def detect_cloud_sync(path: Path, env: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """Detect whether a path resides in OneDrive, Dropbox, or Google Drive."""
    env_map = os.environ if env is None else env
    norm_path = normalize_for_compare(path).rstrip("/")

    for var_name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        root_val = env_map.get(var_name)
        if not root_val:
            continue
        norm_root = normalize_for_compare(root_val).rstrip("/")
        if norm_path == norm_root or norm_path.startswith(norm_root + "/"):
            return "OneDrive"

    for seg in norm_path.split("/"):
        if not seg:
            continue
        if seg.startswith("onedrive"):
            return "OneDrive"
        if seg == "dropbox":
            return "Dropbox"
        if seg in ("google drive", "googledrive"):
            return "Google Drive"
    return None


def check_archive_member(name: str) -> None:
    """Validate an archive member path against zip-slip and unsafe segments."""
    if not name or not name.strip() or "\x00" in name:
        raise ValidationError(
            "ARCHIVE_UNSAFE_PATH",
            "An archive entry has an empty or invalid path.",
        )
    if name.startswith(("/", "\\")) or _has_drive_prefix(name):
        raise ValidationError(
            "ARCHIVE_UNSAFE_PATH",
            f"Archive entry '{name}' uses an absolute path.",
        )
    segments = [seg for seg in name.replace("\\", "/").split("/") if seg not in ("", ".")]
    if not segments:
        raise ValidationError(
            "ARCHIVE_UNSAFE_PATH",
            f"Archive entry '{name}' does not name a valid file.",
        )
    for seg in segments:
        if seg == ".." or ":" in seg or is_reserved_name(seg):
            raise ValidationError(
                "ARCHIVE_UNSAFE_PATH",
                f"Archive entry '{name}' contains an unsafe path segment.",
            )


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    # Unix mode bits are stored in the upper 16 bits of external_attr.
    mode = info.external_attr >> 16
    return stat.S_ISLNK(mode)


def safe_extract_zip(
    zf: zipfile.ZipFile,
    dest: Path,
    *,
    max_entries: int = 5000,
    max_entry_bytes: int = 50 * 1024 * 1024,
    max_total_bytes: int = 500 * 1024 * 1024,
) -> list[Path]:
    """Safely extract a zip archive into dest while enforcing path and size limits."""
    infos = zf.infolist()
    if len(infos) > max_entries:
        raise ValidationError(
            "ARCHIVE_UNSAFE_PATH",
            f"The archive has {len(infos)} entries, exceeding the limit of {max_entries}.",
        )

    declared_total = 0
    seen: dict[str, str] = {}
    for info in infos:
        # zipfile cuts a name at its first NUL, so check what the archive really declares
        # (HP-019): "evil.txt\0.exe" must not be checked as "evil.txt".
        declared = getattr(info, "orig_filename", info.filename)
        if "\x00" in declared:
            raise ValidationError(
                "ARCHIVE_UNSAFE_PATH",
                f"Archive entry '{info.filename}' has an invalid name, so the archive was not opened.",
            )
        check_archive_member(info.filename)
        # Windows folders ignore capital letters: "Main.py" and "main.py" are one file, and
        # extracting both would silently overwrite one with the other (HPB-013).
        key = info.filename.replace("\\", "/").strip("/").casefold()
        other = seen.get(key)
        if other is not None and not (info.is_dir() and other.endswith("/")):
            raise ValidationError(
                "ARCHIVE_NAME_CLASH",
                f"The archive holds both '{other}' and '{info.filename}'. Windows treats these "
                "as the same file, so the archive was not opened (nothing was overwritten).",
                recovery_action="choose_another_file",
            )
        seen[key] = info.filename
        if _is_zip_symlink(info):
            raise ValidationError(
                "ARCHIVE_UNSAFE_PATH",
                f"Archive entry '{info.filename}' is a symbolic link and cannot be extracted.",
            )
        if info.file_size > max_entry_bytes:
            raise ValidationError(
                "ARCHIVE_UNSAFE_PATH",
                f"Archive entry '{info.filename}' exceeds the per-file size limit.",
            )
        declared_total += info.file_size
        if declared_total > max_total_bytes:
            raise ValidationError(
                "ARCHIVE_UNSAFE_PATH",
                "The archive exceeds the maximum allowed total uncompressed size.",
            )

    dest_resolved = dest.resolve(strict=False)
    dest_resolved.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    actual_total = 0

    for info in infos:
        target = resolve_inside(dest_resolved, info.filename)
        if info.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        entry_read = 0
        with zf.open(info, "r") as src, open(target, "wb") as dst:
            while True:
                chunk = src.read(_ZIP_READ_CHUNK)
                if not chunk:
                    break
                entry_read += len(chunk)
                actual_total += len(chunk)
                if entry_read > max_entry_bytes or actual_total > max_total_bytes:
                    dst.close()
                    target.unlink(missing_ok=True)
                    raise ValidationError(
                        "ARCHIVE_UNSAFE_PATH",
                        f"Archive entry '{info.filename}' exceeded the allowed uncompressed size.",
                    )
                dst.write(chunk)
        written.append(target)

    return written
