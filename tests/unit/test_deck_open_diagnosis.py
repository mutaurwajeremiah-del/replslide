"""A13 "Couldn't open deck" (Build File 3.1.10). The user's log (2026-12-17 14:01) had
com_live fail on Sorting_Algorithms_Slides.pptx with HRESULT -2147023504 (0x80070570) and
a silent fall back to Outline. The same file opens fine through COM afterwards, so the
cause was passing (OneDrive sync is the likely one). These tests pin the order of checks,
the plain message for each known HRESULT, one retry for passing errors, and Unblock."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from contracts.errors import AppError
from infrastructure.powerpoint.open_diagnosis import (
    FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS,
    FileFacts,
    diagnose_open_failure,
    file_facts,
    inner_hresult,
    open_with_retry,
    unblock,
)


class _ComError(Exception):
    """Shaped like pywintypes.com_error from Presentations.Open."""


USER_LOG_ERROR = _ComError(-2147352567, "Exception occurred.", (0, None, None, None, 0, -2147023504), None)


def _facts(path: str = r"C:\Users\hp\OneDrive\Documents\deck.pptx", **kw) -> FileFacts:
    base = dict(path=path, absolute=True, exists=True, blocked=False, online_only=False, in_use=False)
    base.update(kw)
    return FileFacts(**base)


def test_inner_hresult_reads_the_powerpoint_code_not_the_dispatch_wrapper() -> None:
    assert inner_hresult(USER_LOG_ERROR) == 0x80070570
    assert inner_hresult(_ComError(-2147024894)) == 0x80070002  # a bare HRESULT
    assert inner_hresult(ValueError("no code")) is None


@pytest.mark.parametrize(
    "hr,code,words",
    [
        (0x80070570, "DECK_UNREADABLE", "couldn't read"),
        (0x80070002, "DECK_NOT_FOUND", "not found"),
        (0x80070003, "DECK_NOT_FOUND", "not found"),
        (0x80070005, "DECK_ACCESS_DENIED", "permission"),
        (0x80070020, "DECK_IN_USE", "open in another"),
        (0x80070021, "DECK_IN_USE", "open in another"),
        (0x800700CE, "DECK_PATH_UNREADABLE", "too long"),
        (0x8007016A, "DECK_ONLINE_ONLY", "OneDrive"),
        (0x80070185, "DECK_ONLINE_ONLY", "OneDrive"),
        (0x8002801D, "POWERPOINT_NEEDS_REPAIR", "repair"),
        (0x80029C4A, "POWERPOINT_NEEDS_REPAIR", "repair"),
        (0x80004005, "DECK_OPEN_FAILED", "PowerPoint couldn't open"),
    ],
)
def test_each_known_hresult_gets_a_plain_message(hr: int, code: str, words: str) -> None:
    info = diagnose_open_failure(_facts(), hr)
    assert info.code == code
    assert words.lower() in info.safe_message.lower()
    assert "0x" not in info.safe_message, "codes stay out of the message"
    assert f"0x{hr:08X}" in info.detail and r"C:\Users\hp\OneDrive\Documents\deck.pptx" in info.detail


def test_user_log_case_says_what_to_do() -> None:
    info = diagnose_open_failure(_facts(), inner_hresult(USER_LOG_ERROR))
    assert info.code == "DECK_UNREADABLE" and info.recovery_action == "retry"
    assert "slide pictures" in info.safe_message or "outline" in info.safe_message.lower()


def test_checks_run_in_the_build_file_order() -> None:
    # 1. Mark of the Web wins over everything, whatever PowerPoint said
    assert diagnose_open_failure(_facts(blocked=True, online_only=True, in_use=True), 0x80070570).code == "DECK_BLOCKED"
    assert diagnose_open_failure(_facts(blocked=True), 0x80070570).recovery_action == "unblock"
    # 2. relative or missing path
    assert diagnose_open_failure(_facts(path="deck.pptx", absolute=False), 0x80070570).code == "DECK_PATH_RELATIVE"
    assert diagnose_open_failure(_facts(exists=False), 0x80070570).code == "DECK_NOT_FOUND"
    # 3. non-ASCII or longer than 260 characters
    long_path = "C:\\" + "a" * 255 + "\\deck.pptx"
    assert diagnose_open_failure(_facts(path=long_path), 0x80004005).code == "DECK_PATH_UNREADABLE"
    assert diagnose_open_failure(_facts(path="C:\\Lectures\\Algorithmes_é.pptx"), 0x80004005).code == "DECK_PATH_UNREADABLE"
    # 4. online-only in OneDrive, or open in another PowerPoint window
    assert diagnose_open_failure(_facts(online_only=True, in_use=True), 0x80070570).code == "DECK_ONLINE_ONLY"
    assert diagnose_open_failure(_facts(in_use=True), 0x80070570).code == "DECK_IN_USE"


def test_file_facts_on_disk(tmp_path: Path) -> None:
    deck = tmp_path / "deck.pptx"
    deck.write_bytes(b"PK\x03\x04")
    f = file_facts(deck)
    assert f.absolute and f.exists and not f.blocked and not f.online_only and not f.in_use
    (tmp_path / "~$deck.pptx").write_bytes(b"owner")
    assert file_facts(deck).in_use, "PowerPoint's owner file means another window has it open"
    f = file_facts(deck, attributes=lambda _p: FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS)
    assert f.online_only
    assert not file_facts(tmp_path / "missing.pptx").exists


@pytest.mark.skipif(sys.platform != "win32", reason="NTFS alternate data streams")
def test_mark_of_the_web_detected_and_unblocked_only_when_asked(tmp_path: Path) -> None:
    deck = tmp_path / "emailed.pptx"
    deck.write_bytes(b"PK\x03\x04")
    with open(str(deck) + ":Zone.Identifier", "w", encoding="utf-8") as fh:
        fh.write("[ZoneTransfer]\nZoneId=3\n")
    assert file_facts(deck).blocked
    assert file_facts(deck).blocked, "looking never unblocks"
    assert unblock(deck) is True
    assert not file_facts(deck).blocked and deck.read_bytes() == b"PK\x03\x04"
    assert unblock(deck) is False  # nothing to remove


def test_passing_errors_are_retried_once_then_diagnosed(tmp_path: Path) -> None:
    deck = tmp_path / "deck.pptx"
    deck.write_bytes(b"PK")
    calls, naps = [], []

    def flaky(p):
        calls.append(p)
        if len(calls) == 1:
            raise USER_LOG_ERROR
        return "opened"

    assert open_with_retry(flaky, deck, sleep=naps.append) == "opened"
    assert len(calls) == 2 and naps == [1.0]

    def broken(p):
        raise USER_LOG_ERROR

    with pytest.raises(AppError) as err:
        open_with_retry(broken, deck, sleep=lambda s: None)
    assert err.value.info.code == "DECK_UNREADABLE" and str(deck) in err.value.info.detail

    def gone(p):  # not a passing error: no retry
        calls.append(p)
        raise _ComError(-2147352567, "Exception occurred.", (0, None, None, None, 0, -2147024894), None)

    calls.clear()
    with pytest.raises(AppError) as err:
        open_with_retry(gone, deck, sleep=lambda s: pytest.fail("no retry for a missing file"))
    assert len(calls) == 1 and err.value.info.code == "DECK_NOT_FOUND"


def test_errors_without_a_com_code_pass_through(tmp_path: Path) -> None:
    def boom(p):
        raise RuntimeError("not COM")

    with pytest.raises(RuntimeError):
        open_with_retry(boom, tmp_path / "d.pptx", sleep=lambda s: None)
