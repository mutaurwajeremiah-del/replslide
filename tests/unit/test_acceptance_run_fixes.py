"""Regression tests for defects found in the 2026-12-09 live acceptance run (test-evidence/DEFECTS.md)."""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

import pytest

from domain.complexity import fit_models, overhead_dominated

# Medians (ms) measured in the run: process start-up dominates insertion/merge sort.
NS = [100, 193, 373, 720, 1389, 2683, 5179, 10000]
INSERTION = [181, 281, 174, 217, 207, 180, 191, 227]
MERGE = [174, 226, 197, 216, 218, 182, 177, 182]
BUBBLE = [171, 264, 145, 207, 186, 208, 259, 535]


def test_overhead_dominated_flags_flat_startup_cost_curves() -> None:
    assert overhead_dominated(NS, INSERTION)
    assert overhead_dominated(NS, MERGE)
    assert not overhead_dominated(NS, BUBBLE)


def test_overhead_check_needs_a_wide_n_range() -> None:
    assert not overhead_dominated([100, 200, 400], [10.0, 11.0, 12.0])


def test_flat_curve_r2_is_not_reported_as_goodness_of_fit() -> None:
    fit = fit_models([100, 1000, 10000], [5.0, 5.1, 4.9])
    assert fit.best.model == "1"
    assert fit.best.r2 == 0.0  # used to be 1 - CV (about 0.98), shown under "R²"


def test_study_adds_overhead_note_and_drops_noise_crossovers() -> None:
    from application.complexity_service import StudySpec, run_study

    series = {"a.c": dict(zip(NS, INSERTION)), "b.c": dict(zip(NS, MERGE))}
    spec = StudySpec(implementations=("a.c", "b.c"), sizes=tuple(NS))
    result = run_study(spec, lambda n, _data: {p: series[p][n] for p in series})
    assert any("start-up" in note for note in result.notes)
    assert result.crossovers == []


def test_lens_workdir_survives_a_locked_file(monkeypatch: pytest.MonkeyPatch) -> None:
    from infrastructure.execution import python_tracer

    calls = {"n": 0}
    real_rmtree = python_tracer.shutil.rmtree

    def flaky_rmtree(path, ignore_errors=False):
        calls["n"] += 1
        if calls["n"] < 3:
            return  # as if the .exe were still locked: nothing removed, no exception
        real_rmtree(path, ignore_errors=ignore_errors)

    monkeypatch.setattr(python_tracer.shutil, "rmtree", flaky_rmtree)
    monkeypatch.setattr(python_tracer.time, "sleep", lambda _s: None)
    with python_tracer.lens_workdir() as tmp:
        Path(tmp, "lens_prog.exe").write_bytes(b"x")
        result = "trace"
    assert result == "trace"
    assert not os.path.exists(tmp)
    assert calls["n"] == 3


class _BusyError(Exception):
    def __init__(self) -> None:
        super().__init__(-2147418111, "Call was rejected by callee.", None, None)


class _GoneError(Exception):
    def __init__(self) -> None:
        super().__init__(-2147188720, "Object does not exist.", None, None)


def _backend_with_view(raise_exc: Exception):
    from infrastructure.powerpoint.com_backend import ComPresentationBackend

    backend = ComPresentationBackend.__new__(ComPresentationBackend)
    backend._mode = None
    backend._ssw = object()
    backend._hwnd = 1234
    backend._slide_count = 22
    backend._stills_slide = 1
    backend._at_end_or_last_slide = False
    backend._last_pos = 9
    backend._positioning = None
    backend._pending_start = None
    backend._frame_hwnd = None

    class _Worker:
        def call(self, fn, timeout_s=0.0, op=""):
            return fn()

    backend._worker = _Worker()
    backend._pythoncom = None
    backend._win32_client = None
    return backend


def test_read_state_busy_is_not_reported_as_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    from contracts.errors import ComBackendError
    from infrastructure.powerpoint import com_backend

    def boom(*_a, **_k):
        raise _BusyError()

    monkeypatch.setattr(com_backend, "_cget", boom)
    backend = _backend_with_view(_BusyError())
    with pytest.raises(ComBackendError) as exc:
        backend.read_state()
    assert exc.value.info.code == "COM_BUSY"
    assert backend._ssw is not None and backend._hwnd == 1234  # the show is kept


def test_read_state_show_gone_reports_stopped_at_last_slide(monkeypatch: pytest.MonkeyPatch) -> None:
    from infrastructure.powerpoint import com_backend

    def boom(*_a, **_k):
        raise _GoneError()

    monkeypatch.setattr(com_backend, "_cget", boom)
    backend = _backend_with_view(_GoneError())
    snap = backend.read_state()
    assert snap.running is False
    assert snap.slide == 9  # not a jump to 22/22
    assert backend._ssw is None


def test_transient_done_state_while_closing_does_not_move_the_last_slide(monkeypatch: pytest.MonkeyPatch) -> None:
    from infrastructure.powerpoint import com_backend

    reads = iter([object(), com_backend._PP_STATE_DONE])  # View, then State == Done

    def first_done_then_gone(*_a, **_k):
        try:
            return next(reads)
        except StopIteration:
            raise _GoneError() from None

    monkeypatch.setattr(com_backend, "_cget", first_done_then_gone)
    backend = _backend_with_view(_GoneError())
    assert backend.read_state().end_of_show is True
    snap = backend.read_state()  # the window is gone now
    assert snap.running is False and snap.slide == 9


def test_start_show_waits_for_the_show_window_handle_while_powerpoint_is_busy(monkeypatch: pytest.MonkeyPatch) -> None:
    from infrastructure.powerpoint import com_backend

    backend = _backend_with_view(_BusyError())
    backend._mode = com_backend.BackendMode.COM_LIVE
    backend._ssw = None
    backend._honour_timings = False
    backend._show_presenter_view = False
    backend._deck_path = None

    class _Settings:
        def Run(self):
            return object()

    class _Pres:
        class Slides:
            Count = 22

        SlideShowSettings = _Settings()

    class _Waiter:
        def wait(self, _s):
            pass

    class _Pump:
        def PumpWaitingMessages(self):
            pass

    backend._ensure_pres_sta = lambda: _Pres()
    backend._waiter = _Waiter()
    backend._pythoncom = _Pump()
    answers = iter([_BusyError(), _BusyError(), 777])

    def hwnd_after_two_busy(*_a, **_k):
        value = next(answers)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(com_backend, "_cget", hwnd_after_two_busy)
    monkeypatch.setattr(com_backend, "snapshot_visible_hwnds", lambda: set())
    monkeypatch.setattr(com_backend, "find_slideshow_hwnd", lambda *_a, **_k: None)
    info = backend.start_show(from_slide=None, windowed=True)
    assert info.window_handle == 777  # embedded, not treated as a separate window


def test_next_show_reuses_the_parked_frame_when_powerpoint_reports_no_handle(monkeypatch: pytest.MonkeyPatch) -> None:
    from infrastructure.powerpoint import com_backend

    class _MemberNotFound(Exception):
        def __init__(self) -> None:
            super().__init__(-2147352573, "Member not found.", None, None)

    backend = _backend_with_view(_MemberNotFound())
    backend._mode = com_backend.BackendMode.COM_LIVE
    backend._ssw = None
    backend._honour_timings = False
    backend._show_presenter_view = False
    backend._deck_path = None
    backend._frame_hwnd = 4242  # the first show's frame, left in our host by an outside exit

    class _Settings:
        def Run(self):
            return object()

    class _Pres:
        class Slides:
            Count = 22

        SlideShowSettings = _Settings()

    class _Waiter:
        def wait(self, _s):
            pass

    class _Pump:
        def PumpWaitingMessages(self):
            pass

    backend._ensure_pres_sta = lambda: _Pres()
    backend._waiter = _Waiter()
    backend._pythoncom = _Pump()

    def no_handle(*_a, **_k):
        raise _MemberNotFound()

    monkeypatch.setattr(com_backend, "_cget", no_handle)
    monkeypatch.setattr(com_backend, "snapshot_visible_hwnds", lambda: set())
    monkeypatch.setattr(com_backend, "find_slideshow_hwnd", lambda *_a, **_k: None)
    monkeypatch.setattr(com_backend, "is_hwnd_valid", lambda h: h == 4242)
    info = backend.start_show(from_slide=None, windowed=True)
    assert info.window_handle == 4242
    assert backend.parked_window_handle() == 4242


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 child-window check")
def test_child_window_matches_rejects_bad_handles() -> None:
    from infrastructure.powerpoint.aligned_window import child_window_matches

    assert child_window_matches(0, 0, 0, 0, 10, 10) is False


def test_starting_the_show_marks_the_read_only_copy_saved_so_esc_in_powerpoint_never_asks_to_save(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Esc in PowerPoint closed the windowless deck and PowerPoint asked "Save your changes?"
    mid-lecture, because the show settings had marked it changed."""
    from infrastructure.powerpoint import com_backend

    backend = _backend_with_view(_BusyError())
    backend._mode = com_backend.BackendMode.COM_LIVE
    backend._ssw = None
    backend._honour_timings = False
    backend._show_presenter_view = False
    backend._deck_path = None
    seen_at_run: list[object] = []

    class _Pres:
        class Slides:
            Count = 3

        Saved = 0

    pres = _Pres()

    class _Settings:
        def Run(self):
            seen_at_run.append(pres.Saved)
            return object()

    pres.SlideShowSettings = _Settings()

    class _Waiter:
        def wait(self, _s):
            pass

    class _Pump:
        def PumpWaitingMessages(self):
            pass

    backend._ensure_pres_sta = lambda: pres
    backend._waiter = _Waiter()
    backend._pythoncom = _Pump()
    monkeypatch.setattr(com_backend, "_cget", lambda *_a, **_k: 777)
    monkeypatch.setattr(com_backend, "snapshot_visible_hwnds", lambda: set())
    monkeypatch.setattr(com_backend, "find_slideshow_hwnd", lambda *_a, **_k: None)
    backend.start_show(from_slide=None, windowed=True)
    assert seen_at_run == [com_backend._MSO_TRUE]
