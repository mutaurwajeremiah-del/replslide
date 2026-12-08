"""ffmpeg for Lesson-to-Clip Studio (P4-31).

ffmpeg is found on PATH or in the usual Windows folders. It is **not bundled**: ffmpeg
builds are GPL/LGPL and lecturers install their own. ``build_command`` is pure (unit-tested);
``run_ffmpeg`` runs it as a child process (Job Object on Windows) with progress and Cancel.
"""
from __future__ import annotations

import glob
import logging
import os
import shutil
import subprocess
import threading
from typing import Callable, List, Optional, Sequence, Tuple

_log = logging.getLogger(__name__)


def find_ffmpeg(preferred: str = "auto", *, which=shutil.which, exists=os.path.isfile, env=None, globber=glob.glob) -> str:
    env = os.environ if env is None else env
    if preferred and preferred != "auto":
        return preferred if exists(preferred) else ""
    p = which("ffmpeg")
    if p:
        return p
    if os.name == "nt" or env.get("PW_FAKE_WINDOWS"):
        local = env.get("LOCALAPPDATA", "")
        cands = [r"C:\ffmpeg\bin\ffmpeg.exe", os.path.join(env.get("ProgramFiles", r"C:\Program Files"), "ffmpeg", "bin", "ffmpeg.exe")]
        if local:
            cands += sorted(globber(os.path.join(local, "Microsoft", "WinGet", "Packages", "Gyan.FFmpeg*", "*", "bin", "ffmpeg.exe")), reverse=True)
            cands.append(os.path.join(local, "Microsoft", "WinGet", "Links", "ffmpeg.exe"))
        cands.append(os.path.join(env.get("ProgramData", r"C:\ProgramData"), "chocolatey", "bin", "ffmpeg.exe"))
        for c in cands:
            if exists(c):
                return c
    return ""


def build_command(
    ffmpeg: str,
    frames: Sequence[Tuple[str, float]],  # (png path, seconds)
    audio: Sequence[Tuple[str, float]],  # (wav path, start seconds), may be empty
    out_path: str,
    size: Tuple[int, int],
    *,
    total: float,
    subtitles: Optional[str] = None,
    xfade: float = 0.5,
    fps: int = 30,
) -> List[str]:
    """One ffmpeg call: still cards with cross-fades, narration placed at each scene's start,
    a soft subtitle track (mov_text) and a fast-start H.264/AAC MP4."""
    if not frames:
        raise ValueError("no scenes")
    w, h = size
    argv = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-progress", "pipe:1"]
    for png, d in frames:
        argv += ["-loop", "1", "-framerate", str(fps), "-t", f"{d:.3f}", "-i", png]
    for wav, _start in audio:
        argv += ["-i", wav]
    n, a0 = len(frames), len(frames)
    if not audio:
        argv += ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
    sub_idx = a0 + (len(audio) if audio else 1)
    if subtitles:
        argv += ["-i", subtitles]
    fc: List[str] = []
    for i in range(n):
        fc.append(f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,"
                  f"setsar=1,fps={fps},format=yuv420p[s{i}]")
    last = "s0"
    offset = 0.0
    for i in range(1, n):
        offset += frames[i - 1][1] - xfade
        fc.append(f"[{last}][s{i}]xfade=transition=fade:duration={xfade:.3f}:offset={offset:.3f}[x{i}]")
        last = f"x{i}"
    if audio:
        labels = []
        for k, (_wav, start) in enumerate(audio):
            ms = int(round(start * 1000))
            fc.append(f"[{a0 + k}:a]aresample=48000,adelay={ms}|{ms}[a{k}]")
            labels.append(f"[a{k}]")
        fc.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0,apad[aout]")
        amap = "[aout]"
    else:
        amap = f"{a0}:a"
    argv += ["-filter_complex", ";".join(fc), "-map", f"[{last}]", "-map", amap]
    if subtitles:
        argv += ["-map", f"{sub_idx}:s", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng"]
    argv += ["-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_path]
    return argv


def run_ffmpeg(argv: Sequence[str], total: float, *, on_progress: Callable[[float], None] = lambda f: None,
               stop: Optional[threading.Event] = None, job_factory=None, popen=subprocess.Popen) -> Tuple[bool, str]:
    """(ok, error text). Progress 0..1 from ``-progress`` output; Stop kills the child."""
    proc = popen(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                 text=True, errors="replace", creationflags=0x08000000 if os.name == "nt" else 0)
    job = None
    if job_factory is not None:
        try:
            job = job_factory()
            job.assign_pid(proc.pid)
        except Exception:
            job = None
    err: List[str] = []
    t_err = threading.Thread(target=lambda: err.extend(proc.stderr), daemon=True)
    t_err.start()

    def watch_stop() -> None:
        if stop is None:
            return
        while proc.poll() is None:
            if stop.wait(0.1):
                try:
                    (job.terminate if job is not None else proc.kill)()
                except Exception:
                    proc.kill()
                return

    threading.Thread(target=watch_stop, daemon=True).start()
    for line in proc.stdout:
        if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            try:
                us = int(line.split("=", 1)[1])
                on_progress(min(1.0, us / 1e6 / max(total, 0.001)))
            except ValueError:
                continue
    proc.wait()
    t_err.join(2)
    if job is not None:
        try:
            job.close()
        except Exception:
            _log.debug("job close failed", exc_info=True)
    if stop is not None and stop.is_set():
        return False, "Cancelled."
    if proc.returncode != 0:
        return False, ("".join(err).strip()[-1500:] or f"ffmpeg exited with {proc.returncode}")
    on_progress(1.0)
    return True, ""
