"""A13 (Build File 3.1.10): when PowerPoint can't open the deck, the fall back keeps the plain
reason for the lecturer (DeckOpenProblem), the log names the full path and HRESULT, and the
lecturer can Unblock (Mark of the Web) or try PowerPoint again with one click."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest

from application.deck_open_problem import DeckOpenProblem
from contracts.enums import BackendMode, SessionState
from contracts.errors import ComBackendError
from infrastructure.powerpoint.fake_backend import FakePresentationBackend
from tests.unit.test_powerpoint_fallback import _controller


def _failing(code: str, action: str):
    class _Fails(FakePresentationBackend):
        def open_deck(self, path: Path):  # type: ignore[override]
            raise ComBackendError(code, "Plain words for the lecturer.", action,
                                  f'open_deck "{path}": HRESULT 0x80070570')
    return _Fails()


@pytest.fixture()
def ctrl(tmp_path: Path):
    c = _controller(tmp_path)
    c.create_or_open_sample_project(tmp_path / "samples")
    seen: list[DeckOpenProblem] = []
    c.bus.subscribe(DeckOpenProblem, seen.append)
    c._seen = seen  # type: ignore[attr-defined]
    yield c
    c.shutdown()


def _attach_with(ctrl, first, built):
    def _build(*, forced_mode=None):
        b = first if not built else FakePresentationBackend(mode=forced_mode or BackendMode.COM_LIVE)
        built.append((forced_mode, b))
        return b, None

    ctrl.build_presentation_backend = _build  # type: ignore[method-assign]
    ctrl._load_attached_presentation()


def test_fallback_keeps_the_plain_reason_and_logs_the_full_path(ctrl, caplog) -> None:
    built: list = []
    with caplog.at_level(logging.WARNING, logger="application.workspace_controller"):
        _attach_with(ctrl, _failing("DECK_UNREADABLE", "retry"), built)
    st = ctrl.presentation.view_state()
    assert st.backend_mode is BackendMode.OUTLINE_ONLY and st.session_state is SessionState.READY
    problem = ctrl._seen[-1]
    assert problem.info.code == "DECK_UNREADABLE" and problem.info.safe_message == "Plain words for the lecturer."
    assert problem.fell_back_to is BackendMode.OUTLINE_ONLY and Path(problem.path).is_absolute()
    assert ctrl.deck_open_problem is problem
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert problem.path in logged and "0x80070570" in logged


def test_try_powerpoint_again_clears_the_problem(ctrl) -> None:
    built: list = []
    _attach_with(ctrl, _failing("DECK_UNREADABLE", "retry"), built)
    ctrl.retry_powerpoint()
    assert built[-1][0] is BackendMode.COM_LIVE
    assert ctrl.deck_open_problem is None and ctrl._seen[-1].info is None
    assert ctrl.presentation.view_state().backend_mode is BackendMode.COM_LIVE


@pytest.mark.skipif(sys.platform != "win32", reason="NTFS alternate data streams")
def test_unblock_removes_the_mark_and_tries_again(ctrl) -> None:
    built: list = []
    _attach_with(ctrl, _failing("DECK_BLOCKED", "unblock"), built)
    deck = Path(ctrl.deck_open_problem.path)
    with open(str(deck) + ":Zone.Identifier", "w", encoding="utf-8") as fh:
        fh.write("[ZoneTransfer]\nZoneId=3\n")
    assert ctrl.unblock_deck() is True
    from infrastructure.powerpoint.open_diagnosis import file_facts

    assert not file_facts(deck).blocked
    assert built[-1][0] is BackendMode.COM_LIVE and ctrl.deck_open_problem is None


def test_no_problem_no_unblock(ctrl) -> None:
    assert ctrl.deck_open_problem is None
    assert ctrl.unblock_deck() is False
