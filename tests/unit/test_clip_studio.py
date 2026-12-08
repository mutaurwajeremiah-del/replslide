"""P4-31 Lesson-to-Clip Studio: timing, captions, ffmpeg command, narration, export."""
from __future__ import annotations

import base64
import json
import math
import os
import shutil
import struct
import subprocess
import wave
from pathlib import Path

import pytest

from application.clip_studio import ClipExportService, suggest_scenes
from contracts.view_states import SlideSummary
from domain.clip_studio import (
    XFADE_S,
    ClipPlan,
    Scene,
    auto_duration,
    captions,
    chunk_caption,
    code_excerpt,
    timeline,
    to_srt,
    to_vtt,
    total_duration,
)
from infrastructure.media.ffmpeg_clip import build_command, find_ffmpeg, run_ffmpeg
from infrastructure.media.speech import NoVoice, SystemVoice, sapi_command, sapi_env, wav_seconds

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
NARR = "Bubble sort compares neighbours and swaps them. After each pass the largest value has bubbled to the end."


# ---------------------------------------------------------------- domain

def test_durations_follow_narration_or_override():
    assert auto_duration(Scene("slide", narration="")) == 3.0
    assert auto_duration(Scene("code")) == 4.5
    s = Scene("slide", narration=" ".join(["word"] * 150))  # one minute at 150 wpm
    assert auto_duration(s) == pytest.approx(60.8)
    assert auto_duration(s, audio_s=10.0) == pytest.approx(10.8)
    assert auto_duration(Scene("slide", duration_s=7)) == 7 and auto_duration(Scene("slide", duration_s=500)) == 90
    with pytest.raises(ValueError):
        Scene("video")


def test_timeline_overlaps_by_the_crossfade_and_skips_disabled():
    tl = timeline([Scene("title", duration_s=4), Scene("slide", duration_s=5, enabled=False), Scene("code", duration_s=6)])
    assert [(t.start, t.duration) for t in tl] == [(0.0, 4.0), (4.0 - XFADE_S, 6.0)]
    assert total_duration(tl) == pytest.approx(9.5) and total_duration([]) == 0.0


def test_captions_chunked_timed_and_formatted():
    chunks = chunk_caption(NARR, width=42)
    assert all(len(line) <= 42 for c in chunks for line in c.split("\n"))
    assert all(c.count("\n") <= 1 for c in chunks) and " ".join(" ".join(chunks).split()) == NARR
    assert chunk_caption("x" * 100, width=42)[0].split("\n")[0] == "x" * 42
    tl = timeline([Scene("slide", narration=NARR), Scene("slide", narration="Next.")])
    cues = captions(tl)
    assert cues[0].start >= tl[0].start and all(a.end <= b.start for a, b in zip(cues, cues[1:]))
    assert cues[-1].start >= tl[1].start and cues[-1].end <= total_duration(tl)
    srt = to_srt(cues)
    assert srt.startswith("1\n00:00:00,250 --> ") and srt.count(" --> ") == len(cues)
    assert to_vtt(cues).startswith("WEBVTT\n\n00:00:00.250 --> ")


def test_code_excerpt_and_plan_editing():
    ex = code_excerpt("\n\n\tint main() {\n" + "x" * 80 + "\n" + "\n".join(f"l{i}" for i in range(30)), max_lines=5)
    lines = ex.splitlines()
    assert lines[0] == "    int main() {" and lines[1].endswith("…") and len(lines[1]) == 60 and lines[-1] == "…"
    plan = ClipPlan(scenes=[Scene("title", "A"), Scene("slide", "B")])
    assert plan.move(0, 1) == 1 and plan.scenes[0].title == "B" and plan.move(0, -1) == 0
    plan.update(0, narration="hi")
    assert plan.scenes[0].narration == "hi" and plan.size == (1920, 1080)
    plan.aspect = "9:16"
    assert plan.size == (1080, 1920)


def test_suggest_scenes_skips_hidden_slides_and_keeps_notes_off():
    slides = [SlideSummary(1, "Intro", ("a", "b"), notes="Welcome  everyone."), SlideSummary(2, "Answers", hidden=True),
              SlideSummary(3, "Loops", ("for", "while"))]
    sc = suggest_scenes(deck="C:/x/Week_3.pptx", slides=slides, code_file="main.c", code_text="int x;",
                        notes="# Private\nanswer key", board_png="/tmp/b.png")
    assert [s.kind for s in sc] == ["title", "slide", "slide", "code", "board", "notes"]
    assert sc[0].title == "Week 3" and sc[1].narration == "Welcome everyone." and sc[2].narration == "for while"
    assert "Answers" not in [s.title for s in sc] and sc[-1].enabled is False


# ---------------------------------------------------------------- ffmpeg command / discovery

def test_build_command_structure():
    argv = build_command("ffmpeg", [("a.png", 4.0), ("b.png", 6.0), ("c.png", 5.0)], [("n0.wav", 0.0), ("n2.wav", 9.0)],
                         "out.mp4", (1080, 1920), total=14.0, subtitles="c.srt")
    s = " ".join(argv)
    assert argv.count("-loop") == 3 and "anullsrc" not in s
    fc = argv[argv.index("-filter_complex") + 1]
    assert "xfade=transition=fade:duration=0.500:offset=3.500[x1]" in fc
    assert "xfade=transition=fade:duration=0.500:offset=9.000[x2]" in fc
    assert "scale=1080:1920" in fc and "adelay=9000|9000" in fc and "amix=inputs=2" in fc
    assert argv[argv.index("-map") + 1] == "[x2]" and "5:s" in argv and "mov_text" in argv
    assert argv[-1] == "out.mp4" and "+faststart" in argv
    silent = build_command("ffmpeg", [("a.png", 3.0)], [], "o.mp4", (1920, 1080), total=3.0)
    assert "anullsrc=channel_layout=stereo:sample_rate=48000" in silent and "[s0]" in silent and "-c:s" not in silent
    with pytest.raises(ValueError):
        build_command("ffmpeg", [], [], "o.mp4", (1, 1), total=1)


def test_find_ffmpeg_on_windows_layouts():
    env = {"LOCALAPPDATA": r"C:\Users\hp\AppData\Local", "PW_FAKE_WINDOWS": "1"}
    winget = os.path.join(env["LOCALAPPDATA"], "Microsoft", "WinGet", "Packages", "Gyan.FFmpeg_x", "ffmpeg-7.1", "bin", "ffmpeg.exe")
    assert find_ffmpeg(which=lambda n: None, exists=lambda p: p == winget, env=env, globber=lambda g: [winget]) == winget
    assert find_ffmpeg(which=lambda n: "/usr/bin/ffmpeg") == "/usr/bin/ffmpeg"
    assert find_ffmpeg("D:/tools/ffmpeg.exe", exists=lambda p: True) == "D:/tools/ffmpeg.exe"
    assert find_ffmpeg("D:/missing.exe", exists=lambda p: False) == ""
    assert find_ffmpeg(which=lambda n: None, exists=lambda p: False, env={}, globber=lambda g: []) == ""


# ---------------------------------------------------------------- narration

def test_sapi_command_is_encoded_and_quote_safe():
    text = "It's O(n^2); rm -rf / `x` $(y) \u2019; Start-Process calc; \u2018"
    wav = r"C:\T\it's\u2019.wav"
    argv = sapi_command(powershell="powershell", rate=15)
    assert argv[:2] == ["powershell", "-NoProfile"] and argv[-2] == "-EncodedCommand"
    script = base64.b64decode(argv[-1]).decode("utf-16-le")
    # No user data is ever interpolated into PowerShell source (curly quotes are PS delimiters too).
    assert "$s.Speak($env:PW_TTS_TEXT)" in script and "$env:PW_TTS_WAV" in script
    assert "Start-Process" not in script and "SelectVoice" not in script
    assert "$s.Rate = 10" in script
    env = sapi_env(text, wav, base={"PATH": "x"})
    assert env == {"PATH": "x", "PW_TTS_TEXT": text, "PW_TTS_WAV": wav}
    assert "$s.SelectVoice($env:PW_TTS_VOICE)" in base64.b64decode(
        sapi_command(voice="Zira")[-1]).decode("utf-16-le")
    assert SystemVoice(is_windows=False).available()[0] is False and NoVoice().speak("x", "y") is None


def test_system_voice_passes_text_through_env_only():
    seen = {}

    def run(argv, **kw):
        seen.update(argv=argv, env=kw["env"])
        return type("R", (), {"returncode": 1})()

    v = SystemVoice(which=lambda n: "powershell.exe", run=run, is_windows=True)
    assert v.speak("Hello \u2019; Start-Process calc;", "out.wav") is None
    assert seen["env"]["PW_TTS_TEXT"] == "Hello \u2019; Start-Process calc;"
    assert all("calc" not in a for a in seen["argv"])


def _tone(path: Path, seconds: float, rate: int = 16000) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 8))) for i in range(int(seconds * rate))))


def test_wav_seconds(tmp_path: Path):
    _tone(tmp_path / "a.wav", 1.5)
    assert wav_seconds(str(tmp_path / "a.wav")) == pytest.approx(1.5)
    assert wav_seconds(str(tmp_path / "missing.wav")) is None


# ---------------------------------------------------------------- service

class _FakeVoice:
    def __init__(self, tmp):
        self.tmp = tmp

    def available(self):
        return True, ""

    def speak(self, text, out_wav):
        _tone(Path(out_wav), 1.2)
        return 1.2


def _service(tmp_path, run=None, voice=None, ffmpeg="ffmpeg"):
    seen = {}

    def fake_run(argv, total, on_progress, stop, job_factory):
        seen["argv"], seen["total"] = argv, total
        on_progress(0.5)
        Path(argv[-1]).write_bytes(b"mp4")
        return True, ""

    svc = ClipExportService(find_ffmpeg=lambda: ffmpeg, voice_factory=lambda: voice or NoVoice(),
                            build_command=build_command, run_ffmpeg=run or fake_run,
                            publish=lambda st: seen.setdefault("states", []).append(st), gui_dispatch=lambda fn: fn())
    return svc, seen


def _cards(tmp_path, n):
    from PySide6.QtGui import QImage, QColor
    out = []
    for i in range(n):
        img = QImage(320, 180, QImage.Format.Format_RGB32)
        img.fill(QColor(30 + 60 * i, 80, 120))
        p = tmp_path / f"c{i}.png"
        img.save(str(p))
        out.append(str(p))
    return out


def test_service_export_writes_captions_and_reports(tmp_path: Path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    svc, seen = _service(tmp_path, voice=_FakeVoice(tmp_path))
    plan = ClipPlan(scenes=[Scene("title", "T", narration="Hello class."), Scene("code", "main.c"),
                            Scene("notes", "x", enabled=False)])
    out = tmp_path / "clip.mp4"
    assert svc.export_async(plan, _cards(tmp_path, 2), str(out))
    svc.join()
    st = seen["states"][-1]
    assert not st.running and st.video == str(out) and st.captions.endswith("clip.srt") and "narration on 1" in st.message
    assert "Hello class." in (tmp_path / "clip.srt").read_text(encoding="utf-8")
    assert seen["total"] == pytest.approx(3.0 + 4.5 - XFADE_S)  # 1.2 s speech + 0.8 s, raised to the 3 s minimum
    assert "adelay=0|0" in " ".join(seen["argv"])


def test_service_refuses_without_ffmpeg_or_scenes(tmp_path: Path):
    svc, seen = _service(tmp_path, ffmpeg="")
    assert not svc.export_async(ClipPlan(scenes=[Scene("title", "T")]), ["a.png"], "o.mp4")
    assert "winget install Gyan.FFmpeg" in seen["states"][-1].error
    svc2, seen2 = _service(tmp_path)
    assert not svc2.export_async(ClipPlan(scenes=[Scene("title", "T")]), [], "o.mp4")


# ---------------------------------------------------------------- real ffmpeg

def _probe(path: Path) -> dict:
    out = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration:stream=codec_type,codec_name,width,height",
                          "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@pytest.mark.requires_ffmpeg
@pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="needs ffmpeg + ffprobe")
@pytest.mark.parametrize("aspect,narrated", [("16:9", False), ("9:16", True)])
def test_real_ffmpeg_export(tmp_path: Path, aspect, narrated):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    svc, seen = _service(tmp_path, run=run_ffmpeg, voice=_FakeVoice(tmp_path) if narrated else NoVoice(), ffmpeg=FFMPEG)
    plan = ClipPlan(aspect=aspect, scenes=[Scene("title", "Sorting", narration="Today: bubble sort."),
                                           Scene("code", "main.c", duration_s=2.0)])
    out = tmp_path / "lesson.mp4"
    assert svc.export_async(plan, _cards(tmp_path, 2), str(out))
    svc.join(120)
    st = seen["states"][-1]
    assert st.error == "" and out.is_file(), st.error
    info = _probe(out)
    kinds = {s["codec_type"]: s for s in info["streams"]}
    assert set(kinds) == {"video", "audio", "subtitle"}
    w, h = (1920, 1080) if aspect == "16:9" else (1080, 1920)
    assert (kinds["video"]["width"], kinds["video"]["height"]) == (w, h) and kinds["subtitle"]["codec_name"] == "mov_text"
    expect = 3.0 + 2.0 - XFADE_S  # short speech still gets the 3 s minimum
    assert abs(float(info["format"]["duration"]) - expect) < 0.25


@pytest.mark.requires_ffmpeg
@pytest.mark.skipif(not FFMPEG, reason="needs ffmpeg")
def test_real_ffmpeg_cancel(tmp_path: Path):
    import threading
    stop = threading.Event()
    stop.set()
    argv = build_command(FFMPEG, [("missing.png", 30.0)], [], str(tmp_path / "x.mp4"), (320, 180), total=30.0)
    ok, err = run_ffmpeg(argv, 30.0, stop=stop)
    assert not ok and err
