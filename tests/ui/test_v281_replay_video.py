"""R3-5: a recorded session becomes an MP4 from the Session Replay window."""
from __future__ import annotations

import shutil
import subprocess
import threading
import time
import wave
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QPushButton

from application.replay_video import ReplayVideoOptions, render_session_to_video
from domain.session_timeline import Delta, Marker, Session, Snap

needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg not installed")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _session() -> Session:
    return Session("s1", "2026-12-22T09:00:00", [
        Snap(0.0, "main.py", "x = 1\n"), Snap(0.0, "util.py", "y = 2\n"),
        Marker(0.0, "slide", "Slide 1: Intro"),
        Delta(1.0, "main.py", 6, 0, "print(x)\n"),
        Marker(1.5, "run", "python main.py"),
        Marker(2.0, "slide", "Slide 2: Loops"),
        Delta(2.5, "util.py", 6, 0, "z = 3\n"),
        Marker(3.0, "chapter", "Questions"),
    ])


def _frames(**kw):
    from ui.replay_frames import ReplayFrames

    return ReplayFrames(_session(), kw.pop("files", ["main.py", "util.py"]), **kw)


def _probe(path: Path, *args: str) -> str:
    return subprocess.run(["ffprobe", "-v", "error", *args, "-of", "csv=p=0", str(path)],
                          capture_output=True, text=True, check=True).stdout


def _silence(path: Path, seconds: float) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * int(8000 * seconds))
    return path


# ---------------------------------------------------------------- frames

def test_a_frame_shows_the_code_and_slide_of_that_moment(qapp) -> None:
    fr = _frames()
    assert fr.scene_at(0.5).file == "main.py" and fr.scene_at(0.5).text == "x = 1\n"
    assert fr.scene_at(1.2).text == "x = 1\nprint(x)\n" and fr.scene_at(1.2).line == 1
    assert fr.scene_at(1.2).slide == "Slide 1: Intro"
    assert fr.scene_at(1.6).note == "Ran: python main.py"
    late = fr.scene_at(2.6)
    assert (late.file, late.slide) == ("util.py", "Slide 2: Loops") and "z = 3" in late.text


def test_files_left_out_never_appear(qapp) -> None:
    fr = _frames(files=["main.py"])
    assert all(fr.scene_at(t / 10).file == "main.py" for t in range(31))


def test_an_unchanged_moment_is_drawn_once(qapp) -> None:
    fr = _frames()
    a, b, c = fr(0.1, 320, 180, True), fr(0.2, 320, 180, True), fr(1.1, 320, 180, True)
    assert a is b and a != c and len(a) == 320 * 180 * 4


def test_the_slide_picture_is_shown_when_there_is_one(qapp, tmp_path) -> None:
    pic = QImage(160, 90, QImage.Format.Format_RGB32)
    pic.fill(QColor("red"))
    pic.save(str(tmp_path / "1.png"))
    fr = _frames(slide_picture=lambda label: str(tmp_path / "1.png") if label.startswith("Slide 1") else "")
    img = QImage(fr(0.0, 640, 360, True), 640, 360, QImage.Format.Format_RGB32)
    reds = sum(QColor(img.pixel(x, y)).red() > 240 and QColor(img.pixel(x, y)).green() < 20
               for x in range(0, 640, 8) for y in range(0, 360, 8))
    assert reds > 50


# ---------------------------------------------------------------- the file

@needs_ffmpeg
def test_the_video_has_the_full_length_chapters_and_sound(qapp, tmp_path) -> None:
    out = tmp_path / "v.mp4"
    ok, err = render_session_to_video(_session(), out, _frames(), ReplayVideoOptions(
        width=640, height=360, fps=15, audio_path=str(_silence(tmp_path / "a.wav", 1.0))))
    assert ok, err
    # The sound is shorter than the session: the picture must still run to the end.
    assert abs(float(_probe(out, "-select_streams", "v", "-show_entries", "stream=duration")) - 3.0) <= 0.1
    assert "aac" in _probe(out, "-show_entries", "stream=codec_name")
    assert "Slide 2: Loops" in _probe(out, "-show_chapters", "-show_entries", "chapter_tags=title")


@needs_ffmpeg
def test_a_change_appears_within_a_tenth_of_a_second(qapp, tmp_path) -> None:
    out = tmp_path / "v.mp4"
    red, blue = bytes([0, 0, 255, 255]) * (64 * 36), bytes([255, 0, 0, 255]) * (64 * 36)
    render_session_to_video(_session(), out, lambda t, w, h, i: red if t < 2.0 else blue,
                            ReplayVideoOptions(width=64, height=36, fps=15))

    def blue_at(t: float) -> bool:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(out), "-frames:v", "1", "-f", "rawvideo",
                              "-pix_fmt", "bgra", "-"], capture_output=True).stdout
        return raw[0] > 128

    assert not blue_at(1.9) and blue_at(2.1)


@needs_ffmpeg
@pytest.mark.parametrize("how", ["cancel", "fail"])
def test_a_stopped_export_keeps_the_video_that_was_there(tmp_path, how) -> None:
    out = tmp_path / "v.mp4"
    out.write_bytes(b"earlier video")
    stop = threading.Event()

    def frame(t, w, h, ink):
        if t > 0.5:
            if how == "fail":
                raise RuntimeError("drawing failed")
            stop.set()
        return bytes(w * h * 4)

    ok, _err = render_session_to_video(_session(), out, frame, ReplayVideoOptions(width=64, height=36, fps=15), stop=stop)
    assert not ok and out.read_bytes() == b"earlier video"
    assert [p.name for p in tmp_path.iterdir()] == ["v.mp4"]


# ---------------------------------------------------------------- the window

@pytest.fixture
def video_dialog(teacher_win):
    w = teacher_win
    w.replay.exec_dialogs = False
    dlg = w.replay.export_video(_session())
    yield w, dlg
    dlg.close()
    dlg.deleteLater()


def _wait(check, seconds: float = 40.0) -> None:
    end = time.monotonic() + seconds
    while not check() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)
    assert check()


def test_the_replay_window_offers_a_video(teacher_win) -> None:
    from ui.session_replay import ReplayDialog

    dlg = ReplayDialog([_session()], lambda _f: "", teacher_win)
    asked: list = []
    dlg.video_requested.connect(asked.append)
    next(b for b in dlg.findChildren(QPushButton) if "video" in b.text().lower()).click()
    assert [s.id for s in asked] == ["s1"]
    dlg.close()
    dlg.deleteLater()


@needs_ffmpeg
def test_exporting_from_the_window(video_dialog, tmp_path) -> None:
    w, dlg = video_dialog
    dlg.pick_path = lambda: str(tmp_path / "lecture")
    dlg.btn_export.click()
    assert dlg.btn_cancel.isVisibleTo(dlg) and not dlg.btn_export.isEnabled()
    _wait(lambda: not w.controller.replay_video.busy and dlg.btn_export.isEnabled())
    assert (tmp_path / "lecture.mp4").stat().st_size > 1000
    assert "lecture.mp4" in dlg.lbl_state.text()


@needs_ffmpeg
def test_cancelling_from_the_window(video_dialog, tmp_path) -> None:
    w, dlg = video_dialog
    long = _session()
    long.events.append(Marker(3000.0, "chapter", "End"))
    dlg.set_session(long)
    dlg.pick_path = lambda: str(tmp_path / "x.mp4")
    dlg.btn_export.click()
    dlg.btn_cancel.click()
    _wait(lambda: not w.controller.replay_video.busy and dlg.btn_export.isEnabled())
    assert "Cancelled" in dlg.lbl_state.text() and not list(tmp_path.glob("*.mp4"))


def test_without_ffmpeg_the_window_says_how_to_get_it(video_dialog) -> None:
    w, dlg = video_dialog
    w.controller.replay_video._find = lambda: ""
    dlg.refresh()
    assert not dlg.btn_export.isEnabled() and "ffmpeg" in dlg.lbl_state.text()


def test_no_files_no_export(video_dialog) -> None:
    _w, dlg = video_dialog
    for cb in dlg.file_checks:
        cb.setChecked(False)
    assert not dlg.btn_export.isEnabled()


@needs_ffmpeg
def test_closing_the_app_stops_the_export_and_leaves_no_half_file(teacher_win, tmp_path) -> None:
    c = teacher_win.controller
    c.replay_video.start(_session(), tmp_path / "x.mp4", lambda t, w, h, i: time.sleep(0.01) or bytes(w * h * 4),
                         ReplayVideoOptions(width=64, height=36, fps=15, duration_s=600))
    c.shutdown()
    assert not c.replay_video.busy and not list(tmp_path.glob("*.mp4"))
