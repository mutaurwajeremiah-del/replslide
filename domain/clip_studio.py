"""Lesson-to-Clip Studio (P4-31): scenes, timing and captions for short explainer videos. Qt-free.

A clip is an ordered list of scene cards (slide, code, notes, whiteboard, title) with optional
narration text. Durations follow the narration (about 150 words a minute) unless set by hand;
scenes cross-fade briefly (restrained transitions). Captions are cut into short chunks timed
across each scene and exported as SRT/WebVTT and as a soft subtitle track.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import List, Optional, Sequence, Tuple

ASPECTS = {"16:9": (1920, 1080), "9:16": (1080, 1920)}
KINDS = ("title", "slide", "code", "notes", "board")
XFADE_S = 0.5
WPM = 150.0
MIN_SCENE_S = 3.0
MAX_SCENE_S = 90.0
CAPTION_CHARS = 42  # per line; two lines per caption at most
MAX_SCENES = 60


@dataclass(frozen=True)
class Scene:
    kind: str
    title: str = ""
    body: str = ""  # code / notes / bullet text drawn on the card
    image: str = ""  # path to a slide still, thumbnail or board PNG
    narration: str = ""
    duration_s: Optional[float] = None  # None = from the narration
    enabled: bool = True

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown scene kind {self.kind!r}")


def words(text: str) -> int:
    return len(re.findall(r"\S+", text or ""))


def auto_duration(scene: Scene, audio_s: Optional[float] = None) -> float:
    """Narration length (spoken audio when known) plus a breath, within sensible limits."""
    if scene.duration_s is not None:
        return max(1.0, min(MAX_SCENE_S, float(scene.duration_s)))
    if audio_s is not None:
        base = audio_s + 0.8
    elif scene.narration.strip():
        base = words(scene.narration) / WPM * 60.0 + 0.8
    else:
        base = MIN_SCENE_S + (1.5 if scene.kind == "code" else 0.0)
    return round(max(MIN_SCENE_S, min(MAX_SCENE_S, base)), 2)


@dataclass(frozen=True)
class TimedScene:
    scene: Scene
    start: float
    duration: float


def timeline(scenes: Sequence[Scene], audio: Sequence[Optional[float]] = (), xfade: float = XFADE_S) -> List[TimedScene]:
    """Start times with cross-fades: each scene overlaps the previous one by ``xfade`` seconds."""
    out: List[TimedScene] = []
    t = 0.0
    active = [s for s in scenes if s.enabled][:MAX_SCENES]
    for i, s in enumerate(active):
        d = auto_duration(s, audio[i] if i < len(audio) else None)
        out.append(TimedScene(s, round(t, 3), d))
        t += d - (xfade if i < len(active) - 1 else 0.0)
    return out


def total_duration(tl: Sequence[TimedScene]) -> float:
    return round(tl[-1].start + tl[-1].duration, 3) if tl else 0.0


def chunk_caption(text: str, width: int = CAPTION_CHARS) -> List[str]:
    """Sentence-aware chunks of at most two lines of ``width`` characters."""
    sentences = re.split(r"(?<=[.!?;:])\s+", " ".join((text or "").split()))
    chunks: List[str] = []
    for sent in sentences:
        lines: List[str] = []
        line = ""
        for w in sent.split(" "):
            if not w:
                continue
            while len(w) > width:  # very long token (URL, code)
                if line:
                    lines.append(line)
                    line = ""
                lines.append(w[:width])
                w = w[width:]
            cand = f"{line} {w}".strip()
            if len(cand) <= width:
                line = cand
            else:
                lines.append(line)
                line = w
        if line:
            lines.append(line)
        for i in range(0, len(lines), 2):
            chunks.append("\n".join(lines[i:i + 2]))
    return [c for c in chunks if c.strip()]


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


def captions(tl: Sequence[TimedScene]) -> List[Cue]:
    """Cues spread over each scene in proportion to their length (never overlapping)."""
    cues: List[Cue] = []
    for ts in tl:
        parts = chunk_caption(ts.scene.narration)
        if not parts:
            continue
        lead = 0.25
        span = max(0.5, ts.duration - lead - 0.4)
        total = sum(len(p) for p in parts) or 1
        t = ts.start + lead
        for p in parts:
            d = span * len(p) / total
            start = round(t, 3)
            gap = min(0.05, d * 0.25)  # short chunks keep a proportional gap, never end < start
            end = min(round(t + d, 3), max(start + 0.001, round(t + d - gap, 3)))
            cues.append(Cue(start, end, p))
            t += d
    return cues


def _ts(t: float, sep: str) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def _cue_text(text: str) -> str:
    """Narration as caption text. A "-->" inside it would be read as a second timing line and
    a blank line would end the cue early, shifting every caption after it (HP-017); the
    arrow is written as →, which reads the same."""
    lines = [ln.rstrip() for ln in text.replace("-->", "→").splitlines()]
    return "\n".join(ln for ln in lines if ln.strip()) or " "


def to_srt(cues: Sequence[Cue]) -> str:
    return "".join(
        f"{i}\n{_ts(c.start, ',')} --> {_ts(c.end, ',')}\n{_cue_text(c.text)}\n\n" for i, c in enumerate(cues, 1)
    )


def to_vtt(cues: Sequence[Cue]) -> str:
    # WebVTT reads '<' and '&' as markup, so "a < b" in a C lesson must be escaped there.
    def vtt(text: str) -> str:
        return _cue_text(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    return "WEBVTT\n\n" + "".join(f"{_ts(c.start, '.')} --> {_ts(c.end, '.')}\n{vtt(c.text)}\n\n" for c in cues)


def code_excerpt(text: str, max_lines: int = 18, max_cols: int = 60) -> str:
    """The part of a code file that fits a card: first non-blank lines, long lines cut."""
    lines = (text or "").replace("\t", "    ").splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    out = [ln if len(ln) <= max_cols else ln[: max_cols - 1] + "…" for ln in lines[:max_lines]]
    if len(lines) > max_lines:
        out.append("…")
    return "\n".join(out)


@dataclass
class ClipPlan:
    title: str = "Lesson clip"
    aspect: str = "16:9"
    scenes: List[Scene] = field(default_factory=list)

    @property
    def size(self) -> Tuple[int, int]:
        return ASPECTS[self.aspect]

    def move(self, i: int, delta: int) -> int:
        j = i + delta
        if 0 <= i < len(self.scenes) and 0 <= j < len(self.scenes):
            self.scenes[i], self.scenes[j] = self.scenes[j], self.scenes[i]
            return j
        return i

    def update(self, i: int, **changes) -> None:
        self.scenes[i] = replace(self.scenes[i], **changes)
