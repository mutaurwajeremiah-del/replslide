"""Lesson-to-Clip Studio service (P4-31): suggest scenes from the lesson, then export an MP4
plus captions in the background (narration → timing → captions → ffmpeg). Qt-free; the UI
renders the scene cards to PNG first and passes their paths in."""
from __future__ import annotations

import logging
import os
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from core.atomicio import atomic_write_text
from domain.clip_studio import MAX_SCENES, ClipPlan, Scene, captions, code_excerpt, timeline, to_srt, total_duration

_log = logging.getLogger(__name__)


def suggest_scenes(*, deck: str = "", slides: Sequence = (), code_file: str = "", code_text: str = "",
                   notes: str = "", board_png: str = "", max_slides: int = 12) -> List[Scene]:
    """A first draft the lecturer edits: title card, visible slides (narration from the slide
    notes), the active code, the whiteboard. Notes are offered but OFF (they may be private)."""
    out: List[Scene] = []
    title = Path(deck).stem.replace("_", " ") if deck else "Lesson"
    out.append(Scene("title", title, "", "", f"{title}." if deck else ""))
    for s in [s for s in slides if not getattr(s, "hidden", False)][:max_slides]:
        bullets = "\n".join(f"• {b}" for b in getattr(s, "bullets", ())[:6])
        narr = " ".join((getattr(s, "notes", "") or "").split())[:600] or " ".join(getattr(s, "bullets", ())[:3])
        out.append(Scene("slide", s.title or f"Slide {s.index}", bullets, getattr(s, "thumbnail_path", "") or "", narr))
    if code_text.strip():
        out.append(Scene("code", code_file or "Code", code_excerpt(code_text), "", ""))
    if board_png:
        out.append(Scene("board", "On the whiteboard", "", board_png, ""))
    if notes.strip():
        lines = [ln.strip("# ").strip() for ln in notes.splitlines() if ln.strip() and not ln.strip().startswith("<!--")][:8]
        out.append(Scene("notes", "Key points", "\n".join(lines), "", "", enabled=False))
    return out


@dataclass(frozen=True)
class ClipExportState:
    running: bool = False
    progress: float = 0.0
    message: str = ""
    video: str = ""
    captions: str = ""
    error: str = ""


class ClipExportService:
    def __init__(self, *, find_ffmpeg: Callable[[], str], voice_factory: Callable[[], object],
                 build_command: Callable[..., list], run_ffmpeg: Callable[..., tuple],
                 publish: Callable[[object], None], gui_dispatch: Callable[[Callable[[], None]], None],
                 job_factory: Optional[Callable[[], object]] = None) -> None:
        self._find = find_ffmpeg
        self._voice_factory = voice_factory
        self._build = build_command
        self._run = run_ffmpeg
        self._publish = publish
        self._dispatch = gui_dispatch
        self._jobs = job_factory
        self._thread: Optional[threading.Thread] = None
        self._stop: Optional[threading.Event] = None
        self._lock = threading.Lock()
        self._latest = ClipExportState()  # newest state, written from any thread under _lock
        self.state = ClipExportState()  # what the GUI thread last published

    def ffmpeg_status(self) -> tuple:
        path = self._find()
        if path:
            return True, path
        return False, ("ffmpeg was not found. Install it (for example with  winget install Gyan.FFmpeg) "
                       "or set its path in Settings → Clip Studio. It is not bundled with the app.")

    def voice_status(self) -> tuple:
        return self._voice_factory().available()

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def cancel(self) -> None:
        if self._stop is not None:
            self._stop.set()

    def join(self, timeout: float = 120.0) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def _set(self, **kw) -> None:
        with self._lock:
            st = self._latest = ClipExportState(**{**self._latest.__dict__, **kw})

        def apply() -> None:
            self.state = st
            self._publish(st)

        self._dispatch(apply)

    def export_async(self, plan: ClipPlan, card_pngs: Sequence[str], out_path: str, *, narrate: bool = True) -> bool:
        """``card_pngs`` matches the plan's enabled scenes, in order."""
        if self.busy:
            return False
        scenes = [s for s in plan.scenes if s.enabled]
        if not scenes or len(card_pngs) != len(scenes):
            self._set(error="Choose at least one scene.", running=False)
            return False
        ok, ffmpeg = self.ffmpeg_status()
        if not ok:
            self._set(error=ffmpeg, running=False)
            return False
        # The timeline keeps at most MAX_SCENES; don't narrate or encode scenes it will drop.
        scenes = scenes[:MAX_SCENES]
        card_pngs = list(card_pngs)[:MAX_SCENES]
        stop = self._stop = threading.Event()
        with self._lock:
            self._latest = ClipExportState(running=True, message="Preparing narration…")
            self.state = self._latest
        self._publish(self.state)

        def work() -> None:
            try:
                _work()
            except Exception as exc:  # never leave the UI stuck in "running"
                _log.warning("clip export failed", exc_info=True)
                self._set(running=False, progress=0.0, message="", video="", captions="",
                          error=f"Export failed: {exc}")
            finally:
                with self._lock:
                    still_running = self._latest.running
                if still_running:
                    self._set(running=False, progress=0.0, message="", video="", captions="",
                              error="Cancelled." if stop.is_set() else "Export stopped unexpectedly.")

        def _work() -> None:
            with tempfile.TemporaryDirectory(prefix="pw-clip-") as tmp:
                voices: list = [None] * len(scenes)
                if narrate:
                    voice = self._voice_factory()
                    if voice.available()[0]:
                        for i, s in enumerate(scenes):
                            if stop.is_set():
                                break
                            self._set(message=f"Narrating scene {i + 1} of {len(scenes)}…", progress=0.3 * i / len(scenes))
                            if s.narration.strip():
                                try:
                                    p = os.path.join(tmp, f"scene_{i:03d}.wav")
                                    d = voice.speak(s.narration, p)
                                    voices[i] = (p, d) if d else None
                                except Exception:
                                    _log.info("narration failed for scene %d", i, exc_info=True)
                if stop.is_set():
                    self._set(running=False, progress=0.0, message="", video="", captions="", error="Cancelled.")
                    return
                tl = timeline(scenes, [v[1] if v else None for v in voices])
                total = total_duration(tl)
                srt = to_srt(captions(tl))
                srt_tmp = os.path.join(tmp, "captions.srt")
                atomic_write_text(Path(srt_tmp), srt)
                frames = [(card_pngs[i], ts.duration) for i, ts in enumerate(tl)]
                audio = [(voices[i][0], ts.start) for i, ts in enumerate(tl) if voices[i]]
                argv = self._build(ffmpeg, frames, audio, out_path, plan.size, total=total,
                                   subtitles=srt_tmp if srt.strip() else None)
                self._set(message="Encoding video…", progress=0.3)
                ok, err = self._run(argv, total, on_progress=lambda f: self._set(progress=0.3 + 0.7 * f),
                                    stop=stop, job_factory=self._jobs)
                if not ok:
                    self._set(running=False, progress=0.0, message="", video="", captions="",
                              error="Cancelled." if stop.is_set() else err)
                    return
                side = str(Path(out_path).with_suffix(".srt"))
                cap_path = ""
                if srt.strip():
                    try:
                        atomic_write_text(Path(side), srt)
                        cap_path = side
                    except OSError:
                        _log.warning("could not write caption file", exc_info=True)
                spoken = sum(1 for v in voices if v)
                self._set(running=False, progress=1.0, video=out_path, captions=cap_path, error="",
                          message=f"Exported {total:.0f} s clip" + (f" with narration on {spoken} scene(s)" if spoken else ", captions only"))

        self._thread = threading.Thread(target=work, name="pw-clip-export", daemon=True)
        self._thread.start()
        return True
