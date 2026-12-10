from __future__ import annotations

import os
from pathlib import Path
import pytest

import infrastructure.powerpoint.deck_files as df
from infrastructure.powerpoint.deck_files import (
    ChangeKind,
    DeckWatcher,
    fingerprint,
    inspect_deck,
)


def _minimal_pptx(tag: bytes = b"") -> bytes:
    """Smallest file inspect_deck accepts as PowerPoint: a zip with ppt/presentation.xml."""
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("ppt/presentation.xml", b"<p:presentation/>" + tag)
    return buf.getvalue()


@pytest.mark.parametrize(
    ("filename", "expected_code", "expected_macro"),
    [
        ("lecture.pptx", None, False),
        ("show.ppsx", None, False),
        ("macros.pptm", None, True),
        ("old_97.ppt", "DECK_LEGACY_FORMAT", False),
        ("notes.pdf", "DECK_UNSUPPORTED", False),
    ],
)
def test_each_extension(
    tmp_path: Path,
    filename: str,
    expected_code: str | None,
    expected_macro: bool,
) -> None:
    """inspect_deck accepts .pptx/.ppsx/.pptm, sets macro_enabled_format for .pptm, and rejects .ppt or other extensions."""
    p = tmp_path / filename
    p.write_bytes(_minimal_pptx())
    report = inspect_deck(p, zone_reader=lambda _: None, lock_probe=lambda _: False)

    assert report.macro_enabled_format is expected_macro
    if expected_code is None:
        assert report.error is None
        assert report.fingerprint.sha256 != ""
    else:
        assert report.error is not None
        assert report.error.code == expected_code
        assert filename in report.error.safe_message


def test_encrypted_header_file(tmp_path: Path) -> None:
    """A .pptx file starting with the OLE2 header D0CF11E0A1B11AE1 is flagged as encrypted with DECK_ENCRYPTED."""
    enc = tmp_path / "protected.pptx"
    enc.write_bytes(bytes.fromhex("D0CF11E0A1B11AE1") + b"\x00" * 64)

    report = inspect_deck(enc, zone_reader=lambda _: None, lock_probe=lambda _: False)
    assert report.is_encrypted is True
    assert report.error is not None
    assert report.error.code == "DECK_ENCRYPTED"
    assert "protected.pptx" in report.error.safe_message


def test_zone_reader_injected_sets_flag_without_error(tmp_path: Path) -> None:
    """ZoneId >= 3 sets is_from_internet=True but does not set an error."""
    deck = tmp_path / "downloaded.pptx"
    deck.write_bytes(_minimal_pptx())

    report_internet = inspect_deck(deck, zone_reader=lambda _: 3, lock_probe=lambda _: False)
    assert report_internet.is_from_internet is True
    assert report_internet.error is None

    report_local = inspect_deck(deck, zone_reader=lambda _: 1, lock_probe=lambda _: False)
    assert report_local.is_from_internet is False


def test_locked_via_lock_probe(tmp_path: Path) -> None:
    """When lock_probe returns True, inspect_deck reports is_locked=True and error DECK_LOCKED."""
    deck = tmp_path / "in_use.pptx"
    deck.write_bytes(b"PK\x03\x04deck")

    report = inspect_deck(deck, zone_reader=lambda _: None, lock_probe=lambda _: True)
    assert report.is_locked is True
    assert report.error is not None
    assert report.error.code == "DECK_LOCKED"


def test_watcher_touch_without_content_change_and_hash_spy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Polling when size+mtime are unchanged does not call sha256_file; touching mtime without content change computes hash once and returns None."""
    deck = tmp_path / "watched.pptx"
    deck.write_bytes(b"PK\x03\x04initial-content")
    base = fingerprint(deck, compute_hash=True)

    hash_calls: list[Path] = []
    real_sha256 = df.sha256_file

    def spy_sha256(p: Path, *, chunk: int = 1 << 20) -> str:
        hash_calls.append(p)
        return real_sha256(p, chunk=chunk)

    monkeypatch.setattr(df, "sha256_file", spy_sha256)

    watcher = DeckWatcher(deck, base)
    assert watcher.poll() is None
    assert len(hash_calls) == 0

    # Touch mtime without changing content
    st = deck.stat()
    os.utime(deck, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    assert watcher.poll() is None
    assert len(hash_calls) == 1

    # Next poll with that new mtime does not re-hash
    assert watcher.poll() is None
    assert len(hash_calls) == 1


def test_watcher_content_change_missing_and_restored(tmp_path: Path) -> None:
    """DeckWatcher reports MODIFIED once per content change, MISSING once when deleted, and RESTORED when recreated."""
    deck = tmp_path / "live.pptx"
    deck.write_bytes(b"PK\x03\x04slide-v1")
    base = fingerprint(deck, compute_hash=True)
    watcher = DeckWatcher(deck, base)

    # Modify content
    deck.write_bytes(b"PK\x03\x04slide-v2-longer")
    change1 = watcher.poll()
    assert change1 is not None
    assert change1.kind == ChangeKind.MODIFIED
    assert change1.fingerprint is not None

    # Second poll on same modified state returns None
    assert watcher.poll() is None

    # Delete file -> MISSING once
    deck.unlink()
    missing_change = watcher.poll()
    assert missing_change is not None
    assert missing_change.kind == ChangeKind.MISSING
    assert watcher.poll() is None

    # Restore file -> RESTORED once
    deck.write_bytes(b"PK\x03\x04slide-v2-longer")
    restored_change = watcher.poll()
    assert restored_change is not None
    assert restored_change.kind == ChangeKind.RESTORED
    assert watcher.poll() is None

    watcher.accept()
    assert watcher.poll() is None


@pytest.mark.parametrize("payload", [b"", b"PK\x03\x04not-really-a-zip", os.urandom(4096)])
def test_empty_or_fake_pptx_is_refused_in_plain_words(tmp_path: Path, payload: bytes) -> None:
    """Hardening sweep 2026-12-10: a zero-byte or random .pptx attached quietly, then showed no slides."""
    deck = tmp_path / "lesson.pptx"
    deck.write_bytes(payload)
    report = inspect_deck(deck, zone_reader=lambda _: None, lock_probe=lambda _: False)
    assert report.error is not None and report.error.code == "DECK_NOT_POWERPOINT"
    assert "isn't a PowerPoint file" in report.error.safe_message
