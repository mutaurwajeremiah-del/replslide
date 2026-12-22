"""Stage 4 (v2.7.0) Batch C unit & live-ffmpeg tests: R3-5 Video export & R3-6 Breakpoints."""
from __future__ import annotations

import math
import shutil
import struct
import wave
from pathlib import Path

import pytest


def _make_wav(path: Path, duration_s: float = 2.0, sample_rate: int = 48000) -> Path:
    n = int(round(duration_s * sample_rate))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n):
            val = int(12000 * math.sin(2.0 * math.pi * 440.0 * i / sample_rate))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    return path


def test_ffmetadata_raw_video_cmd_and_missing_ffmpeg(tmp_path: Path) -> None:
    from application.replay_video import (
        ReplayVideoOptions,
        build_ffmetadata,
        build_raw_video_ffmpeg_command,
        render_session_to_video,
    )
    from domain.session_timeline import Marker, Session

    sess = Session(id="s1", started="2026-12-22T00:00:00")
    sess.events.append(Marker(t=0.0, kind="slide", label="Title Slide"))
    sess.events.append(Marker(t=1.0, kind="slide", label="Live Demo"))
    sess.events.append(Marker(t=2.0, kind="run", label="Run complete"))

    meta = build_ffmetadata(sess, duration_s=2.5)
    assert ";FFMETADATA1" in meta
    assert "[CHAPTER]" in meta
    assert "Title Slide" in meta
    assert "Live Demo" in meta

    argv = build_raw_video_ffmpeg_command(
        "ffmpeg",
        str(tmp_path / "out.mp4"),
        width=1280,
        height=720,
        fps=30,
        audio_path=str(tmp_path / "a.wav"),
        metadata_path=str(tmp_path / "m.txt"),
    )
    joined = " ".join(argv)
    assert "-f rawvideo" in joined
    assert "-pix_fmt bgra" in joined
    assert "-preset veryfast" in joined
    assert "-crf 23" in joined
    assert "+faststart" in joined

    ok, err = render_session_to_video(
        sess,
        tmp_path / "nope.mp4",
        lambda _t, _w, _h, _ink: bytes(_w * _h * 4),
        ReplayVideoOptions(duration_s=1.0),
        ffmpeg_path="nonexistent_ffmpeg_binary_xyz.exe",
    )
    assert ok is False
    assert "ffmpeg" in err.lower()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_live_render_session_to_video_with_audio_and_chapters(tmp_path: Path) -> None:
    import subprocess
    from application.replay_video import ReplayVideoOptions, render_session_to_video
    from domain.session_timeline import Marker, Session

    sess = Session(id="s2", started="2026-12-22T00:00:00")
    sess.events.append(Marker(t=0.0, kind="slide", label="Intro"))
    sess.events.append(Marker(t=1.0, kind="slide", label="Example"))

    wav = _make_wav(tmp_path / "narration.wav", duration_s=2.0)
    out = tmp_path / "session.mp4"

    # Solid BGRA frame renderer (fast)
    w, h = 640, 360
    frame_a = bytes([24, 30, 42, 255]) * (w * h)
    frame_b = bytes([40, 80, 120, 255]) * (w * h)

    def render_fn(t: float, rw: int, rh: int, include_ink: bool) -> bytes:
        assert (rw, rh) == (w, h)
        assert include_ink is True
        return frame_a if t < 1.0 else frame_b

    ok, err = render_session_to_video(
        sess,
        out,
        render_fn,
        ReplayVideoOptions(width=w, height=h, fps=15, duration_s=2.0, include_ink=True, include_chapters=True, audio_path=str(wav)),
    )
    assert ok is True, err
    assert out.is_file() and out.stat().st_size > 1000

    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        res = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(out)],
            capture_output=True, text=True, check=True,
        )
        dur = float(res.stdout.strip())
        assert abs(dur - 2.0) <= 0.1


def test_trace_cursor_and_lens_service_breakpoints_python(tmp_path: Path) -> None:
    import sys
    from application.execution_lens import ExecutionLensService
    from domain.trace_model import Trace, TraceCursor, TraceStep, TraceVar
    from infrastructure.execution.python_tracer import PythonTraceAdapter

    # Unit check on synthetic loop trace
    steps = [
        TraceStep(0, "loop.py", 1, "<module>", 0, locals=(TraceVar("total", "0", 0),)),
        TraceStep(1, "loop.py", 2, "<module>", 0, locals=(TraceVar("i", "0", 0), TraceVar("total", "0", 0))),
        TraceStep(2, "loop.py", 3, "<module>", 0, locals=(TraceVar("i", "0", 0), TraceVar("total", "0", 0))),
        TraceStep(3, "loop.py", 2, "<module>", 0, locals=(TraceVar("i", "1", 1), TraceVar("total", "1", 1))),
        TraceStep(4, "loop.py", 3, "<module>", 0, locals=(TraceVar("i", "1", 1), TraceVar("total", "1", 1))),
        TraceStep(5, "loop.py", 4, "<module>", 0, locals=(TraceVar("i", "1", 1), TraceVar("total", "3", 3))),
    ]
    cur = TraceCursor(Trace(steps=steps, language="python"))
    hit, count = cur.continue_to_breakpoint({3})
    assert hit is True and cur.step.line == 3 and count == 1
    hit2, count2 = cur.continue_to_breakpoint({3})
    assert hit2 is True and cur.step.line == 3 and count2 == 2
    assert cur.hit_count(3) == 2
    hit3, _ = cur.continue_to_breakpoint({3})
    assert hit3 is False

    # Real PythonTraceAdapter + ExecutionLensService persistence
    script = tmp_path / "sum_loop.py"
    script.write_text("total = 0\nfor i in range(4):\n    total += i\nprint(total)\n", encoding="utf-8")

    states = []
    svc = ExecutionLensService(
        adapter_for=lambda _k: PythonTraceAdapter(sys.executable),
        publish=states.append,
        gui_dispatch=lambda fn: fn(),
    )
    assert svc.toggle_breakpoint(str(script), 3) is True
    assert svc.breakpoints_for(str(script)) == {3}
    svc.save_breakpoints(tmp_path)

    svc2 = ExecutionLensService(
        adapter_for=lambda _k: PythonTraceAdapter(sys.executable),
        publish=lambda _s: None,
        gui_dispatch=lambda fn: fn(),
    )
    svc2.load_breakpoints(tmp_path)
    assert svc2.breakpoints_for(str(script)) == {3}

    assert svc.trace_async(str(script), str(script), str(tmp_path)) is True
    svc.join(15.0)
    assert svc.view_state().count >= 5
    hit_bp = svc.continue_to_breakpoint()
    assert hit_bp is True
    assert svc.view_state().step.line == 3
    assert svc.view_state().hit_count == 1
    assert svc.continue_to_breakpoint() is True
    assert svc.view_state().hit_count == 2
