"""Offline session recording -> H.264 MP4 video export (Build File §3.4.4, R3-5).

Reuses ``infrastructure.media.ffmpeg_clip.find_ffmpeg`` (never bundles ffmpeg).
Steps through the replay timeline at ``fps``, calls a caller-supplied BGRA frame
renderer, pipes raw frames into ``ffmpeg`` with optional audio track and chapter
markers from slide titles, and supports cancellation via a ``threading.Event``
(and Windows Job Object when ``job_factory`` is provided).
"""
from __future__ import annotations

import logging
import os
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from domain.session_timeline import Session
from infrastructure.media.ffmpeg_clip import find_ffmpeg

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReplayVideoOptions:
    width: int = 1280
    height: int = 720
    fps: int = 15  # a change shows within 67 ms; twice the speed of 30 to export
    duration_s: float = 0.0
    include_ink: bool = True
    include_chapters: bool = True
    audio_path: str = ""


def _ff_escape(text: str) -> str:
    return (
        str(text or "")
        .replace("\\", "\\\\")
        .replace("=", "\\=")
        .replace(";", "\\;")
        .replace("#", "\\#")
        .replace("\n", " ")
        .strip()
    )


def build_ffmetadata(session: Session, duration_s: float) -> str:
    """Generate FFMETADATA1 chapter entries from the session's slide/chapter markers."""
    lines: List[str] = [";FFMETADATA1"]
    total_ms = max(1, int(round(max(duration_s, session.duration, 0.1) * 1000)))
    chapters = list(session.chapters())
    if not chapters:
        return "\n".join(lines) + "\n"
    for i, ch in enumerate(chapters):
        start_ms = max(0, min(total_ms - 1, int(round(ch.t * 1000))))
        if i + 1 < len(chapters):
            end_ms = max(start_ms + 1, min(total_ms, int(round(chapters[i + 1].t * 1000))))
        else:
            end_ms = max(start_ms + 1, total_ms)
        lines.extend(
            [
                "",
                "[CHAPTER]",
                "TIMEBASE=1/1000",
                f"START={start_ms}",
                f"END={end_ms}",
                f"title={_ff_escape(ch.label or ch.kind)}",
            ]
        )
    return "\n".join(lines) + "\n"


def build_raw_video_ffmpeg_command(
    ffmpeg: str,
    out_path: str,
    *,
    width: int = 1280,
    height: int = 720,
    fps: int = 30,
    audio_path: str = "",
    metadata_path: str = "",
    duration_s: float = 0.0,
) -> List[str]:
    """Build ffmpeg argv for BGRA rawvideo -> fast-start H.264 MP4 (720p default)."""
    argv: List[str] = [
        ffmpeg,
        "-hide_banner",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgra",
        "-s",
        f"{int(width)}x{int(height)}",
        "-r",
        str(int(fps)),
        "-i",
        "-",
    ]
    next_idx = 1
    audio_idx: Optional[int] = None
    if audio_path:
        argv += ["-i", audio_path]
        audio_idx = next_idx
        next_idx += 1
    meta_idx: Optional[int] = None
    if metadata_path:
        argv += ["-i", metadata_path]
        meta_idx = next_idx
        next_idx += 1
    argv += ["-map", "0:v:0"]
    if audio_idx is not None:
        argv += ["-map", f"{audio_idx}:a:0", "-c:a", "aac", "-b:a", "160k"]
        if duration_s > 0:
            argv += ["-t", f"{duration_s:.3f}"]  # a longer recording stops with the picture
    if meta_idx is not None:
        argv += ["-map_metadata", str(meta_idx)]
    argv += [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    return argv


def render_session_to_video(
    session: Session,
    out_path: Path,
    frame_renderer: Callable[[float, int, int, bool], bytes],
    options: Optional[ReplayVideoOptions] = None,
    *,
    ffmpeg_path: str = "",
    on_progress: Callable[[float], None] = lambda _f: None,
    stop: Optional[threading.Event] = None,
    job_factory=None,
    popen=subprocess.Popen,
) -> Tuple[bool, str]:
    """Render a recorded ``Session`` to MP4 offline.

    ``frame_renderer(t_seconds, width, height, include_ink) -> bgra_bytes`` supplies
    exactly ``width * height * 4`` bytes per frame.
    """
    opts = options or ReplayVideoOptions()
    ff = find_ffmpeg(ffmpeg_path or "auto")
    if not ff:
        return False, "ffmpeg not found. Install ffmpeg or select its path in Settings to export video."
    duration_s = float(opts.duration_s if opts.duration_s > 0 else max(session.duration, 0.1))
    fps = max(1, int(opts.fps))
    w, h = int(opts.width), int(opts.height)
    expected_bytes = w * h * 4
    total_frames = max(1, int(round(duration_s * fps)))

    final = Path(out_path)
    final.parent.mkdir(parents=True, exist_ok=True)
    # Written beside the target and moved at the end: a stopped export never spoils an earlier video.
    out = final.with_name(f"{final.stem}.{os.getpid()}.part.mp4")
    meta_file: Optional[Path] = None
    if opts.include_chapters and session.chapters():
        fd, raw_meta = tempfile.mkstemp(prefix="pw-ffmeta-", suffix=".txt")
        os.close(fd)
        meta_file = Path(raw_meta)
        meta_file.write_text(build_ffmetadata(session, duration_s), encoding="utf-8")

    audio_arg = opts.audio_path if (opts.audio_path and Path(opts.audio_path).is_file()) else ""
    argv = build_raw_video_ffmpeg_command(
        ff,
        str(out),
        width=w,
        height=h,
        fps=fps,
        audio_path=audio_arg,
        metadata_path=str(meta_file) if meta_file is not None else "",
        duration_s=duration_s,
    )
    try:
        proc = popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
    except OSError as exc:
        if meta_file is not None:
            meta_file.unlink(missing_ok=True)
        return False, f"ffmpeg could not be started: {exc}"
    job = None
    if job_factory is not None:
        try:
            job = job_factory()
            job.assign_pid(proc.pid)
        except Exception:
            job = None
    err_chunks: list[bytes] = []
    t_err = threading.Thread(target=lambda: err_chunks.extend(iter(lambda: proc.stderr.read(4096), b"")), daemon=True)
    t_err.start()

    cancelled = False
    failure = ""
    try:
        assert proc.stdin is not None
        for idx in range(total_frames):
            if stop is not None and stop.is_set():
                cancelled = True
                break
            t = idx / float(fps)
            raw = frame_renderer(t, w, h, bool(opts.include_ink))
            if len(raw) != expected_bytes:
                raise ValueError(f"Frame renderer returned {len(raw)} bytes, expected {expected_bytes}.")
            proc.stdin.write(raw)
            if idx % max(1, fps // 2) == 0:
                on_progress(min(0.99, (idx + 1) / float(total_frames)))
        if cancelled:
            if job is not None:
                try:
                    job.terminate()
                except Exception:
                    proc.kill()
            else:
                proc.kill()
        try:
            proc.stdin.close()
        except OSError:
            if not cancelled:
                raise
        proc.wait(timeout=300)  # moving the index to the front rewrites a long video
    except Exception as exc:
        failure = str(exc) or type(exc).__name__
        proc.kill()
        proc.wait(timeout=30)
    finally:
        t_err.join(2)
        if job is not None:
            try:
                job.close()
            except Exception:
                _log.debug("video job close failed", exc_info=True)
        if meta_file is not None:
            try:
                meta_file.unlink(missing_ok=True)
            except OSError:
                pass

    said = b"".join(err_chunks).decode("utf-8", errors="replace").strip()[-1200:]
    if cancelled:
        failure = "Cancelled."
    elif failure:
        failure = said or failure  # ffmpeg's own reason beats "broken pipe"
    elif proc.returncode != 0:
        failure = said or f"ffmpeg exited with code {proc.returncode}"
    if not failure:
        try:
            os.replace(out, final)
        except OSError as exc:
            failure = f"The video could not be saved: {exc}"
    if failure:
        try:
            out.unlink(missing_ok=True)
        except OSError:
            _log.warning("could not remove %s", out)
        return False, failure
    on_progress(1.0)
    return True, ""


@dataclass(frozen=True)
class ReplayVideoState:
    running: bool = False
    progress: float = 0.0
    video: str = ""
    error: str = ""


class ReplayVideoService:
    """One export at a time, off the GUI thread; ReplayVideoState reports how it goes."""

    def __init__(self, *, find_ffmpeg: Callable[[], str], publish: Callable[[object], None],
                 gui_dispatch: Callable[[Callable[[], None]], None], job_factory=None) -> None:
        self._find = find_ffmpeg
        self._publish = publish
        self._dispatch = gui_dispatch
        self._jobs = job_factory
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def ffmpeg_path(self) -> str:
        return self._find()

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def cancel(self) -> None:
        self._stop.set()

    def join(self, timeout: float = 30.0) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def _say(self, state: ReplayVideoState) -> None:
        self._dispatch(lambda: self._publish(state))

    def start(self, session: Session, out: Path, frames: Callable[[float, int, int, bool], bytes],
              options: ReplayVideoOptions) -> bool:
        if self.busy:
            return False
        stop = self._stop = threading.Event()
        ffmpeg = self._find()
        self._publish(ReplayVideoState(running=True))

        def work() -> None:
            try:
                ok, error = render_session_to_video(
                    session, out, frames, options, ffmpeg_path=ffmpeg or "missing-ffmpeg", stop=stop, job_factory=self._jobs,
                    on_progress=lambda f: self._say(ReplayVideoState(running=True, progress=f)))
            except Exception as exc:  # never leave the window waiting
                _log.warning("replay video failed", exc_info=True)
                ok, error = False, str(exc)
            self._say(ReplayVideoState(video=str(out)) if ok else ReplayVideoState(error=error))

        self._thread = threading.Thread(target=work, name="pw-replay-video", daemon=True)
        self._thread.start()
        return True
