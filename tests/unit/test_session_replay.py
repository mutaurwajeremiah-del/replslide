"""P3-22 Live Coding Time-Travel & Session Replay: model, recorder, store and export."""
from __future__ import annotations

import json
import random
import time
from pathlib import Path

import pytest

from application.replay_export import plan_export, render_html
from application.session_recorder import RecorderState, SessionRecorder
from contracts.testing import FakeClock, FakeScheduler
from domain.session_timeline import (
    Delta,
    Marker,
    Snap,
    apply_delta,
    compute_delta,
    encode,
    parse_text,
    unified_diff,
    without_session,
)
from infrastructure.persistence.timeline_store import JsonlTimelineStore

ALPHABET = "ab \n{}();=+\txé中"


def random_edit(rng: random.Random, text: str) -> str:
    op = rng.random()
    pos = rng.randint(0, len(text))
    if op < 0.5 or not text:  # insert
        return text[:pos] + "".join(rng.choice(ALPHABET) for _ in range(rng.randint(1, 6))) + text[pos:]
    end = min(len(text), pos + rng.randint(1, 8))
    if op < 0.8:  # delete
        return text[:pos] + text[end:]
    return text[:pos] + "".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, 5))) + text[end:]  # replace


# ---------------------------------------------------------------- deltas (property test)

@pytest.mark.parametrize("seed", range(40))
def test_property_replaying_deltas_reproduces_the_exact_buffer(seed):
    rng = random.Random(seed)
    text = "".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, 40)))
    start = text
    deltas = []
    for _ in range(rng.randint(1, 120)):
        new = random_edit(rng, text)
        d = compute_delta(text, new)
        if d is not None:
            deltas.append(d)
            assert apply_delta(text, *d) == new
        text = new
    out = start
    for d in deltas:
        out = apply_delta(out, *d)
    assert out == text


def test_compute_delta_is_minimal_for_typing():
    assert compute_delta("int x;", "int xy;") == (5, 0, "y")
    assert compute_delta("aaaa", "aaa") == (3, 1, "")
    assert compute_delta("same", "same") is None
    with pytest.raises(ValueError):
        apply_delta("ab", 5, 0, "x")


# ---------------------------------------------------------------- timeline parsing

def _lines(*events, sid="s1"):
    return [json.dumps({"k": "session", "id": sid, "started": "2026-12-07T10:00:00"})] + [encode(e) for e in events]


def test_text_at_time_chapters_and_search():
    lines = _lines(Snap(0, "main.c", "int x;"), Delta(5, "main.c", 5, 0, "y"), Marker(6, "slide", "Slide 2: Loops"),
                   Delta(9, "main.c", 0, 0, "// hi\n"), Marker(10, "chapter", "Bubble sort"), Marker(11, "pause", "p"))
    (s,), bad = parse_text("\n".join(lines))
    assert bad == 0 and s.files() == ["main.c"] and s.duration == 11
    assert s.text_at("main.c", 4.9) == "int x;"
    assert s.text_at("main.c", 5) == "int xy;"
    assert s.final_text("main.c") == "// hi\nint xy;"
    assert s.text_at("other.c", 9) is None
    assert [c.label for c in s.chapters()] == ["Slide 2: Loops", "Bubble sort"]  # pause is not a chapter
    assert [c.label for c in s.search_chapters("bubble")] == ["Bubble sort"]
    assert s.chapter_before(9.5).label == "Slide 2: Loops"
    assert "+// hi" in unified_diff(s.text_at("main.c", 5), s.final_text("main.c"))


def test_corrupt_and_truncated_last_line_are_tolerated():
    lines = _lines(Snap(0, "a.py", "x = 1\n"), Delta(1, "a.py", 5, 0, "0"))
    text = "\n".join(lines) + "\nNOT JSON\n" + encode(Delta(2, "a.py", 0, 0, "#"))[:-7]  # torn tail
    (s,), bad = parse_text(text)
    assert bad == 2 and s.final_text("a.py") == "x = 10\n"


def test_damaged_delta_stops_at_last_good_state():
    (s,), _ = parse_text("\n".join(_lines(Snap(0, "a", "ab"), Delta(1, "a", 9, 3, "x"), Delta(2, "a", 0, 0, "z"))))
    assert s.final_text("a") == "ab"


def test_multiple_sessions_and_delete_one():
    lines = _lines(Snap(0, "a", "1"), sid="first") + _lines(Snap(0, "a", "2"), sid="second")
    sessions, _ = parse_text("\n".join(lines))
    assert [s.id for s in sessions] == ["first", "second"]
    kept = without_session(lines, "first")
    sessions2, _ = parse_text("\n".join(kept))
    assert [s.id for s in sessions2] == ["second"]


# ---------------------------------------------------------------- store

def test_store_appends_atomically_and_repairs_a_torn_tail(tmp_path: Path):
    store = JsonlTimelineStore(tmp_path / ".pw" / "session_timeline.jsonl")
    assert store.read_text() == ""
    store.append_lines(['{"k":"m","t":0,"kind":"chapter","label":"a"}'])
    with open(store.path, "ab") as fh:  # simulate a crash mid-line
        fh.write(b'{"k":"m","t":1,"ki')
    store.append_lines(['{"k":"m","t":2,"kind":"chapter","label":"b"}'])
    (s,), bad = parse_text(store.read_text())
    assert bad == 1 and [m.label for m in s.markers()] == ["a", "b"]
    store.rewrite([])
    assert not store.path.exists()


# ---------------------------------------------------------------- recorder

def _recorder(tmp_path: Path, **kw):
    clock = FakeClock()
    sched = FakeScheduler(clock)
    store = JsonlTimelineStore(tmp_path / "t.jsonl")
    published = []
    rec = SessionRecorder(store, clock, sched, published.append, now_iso=lambda: "2026-12-07T10:00:00", **kw)
    return rec, clock, sched, store, published


def test_recorder_off_by_default_and_records_only_when_started(tmp_path: Path):
    rec, clock, sched, store, pub = _recorder(tmp_path)
    assert rec.state is RecorderState.OFF
    rec.on_buffer_change("main.c", "a", "ab")
    rec.mark("chapter", "x")
    assert store.read_text() == ""
    rec.start({"main.c": "int main(){}"})
    assert pub[-1].state is RecorderState.RECORDING
    (s,), _ = parse_text(store.read_text())
    assert s.final_text("main.c") == "int main(){}"


def test_recorder_batches_writes_and_replays_exactly(tmp_path: Path):
    rec, clock, sched, store, _ = _recorder(tmp_path, flush_interval_s=1.0)
    rec.start({})
    size0 = store.size()
    text = ""
    rng = random.Random(7)
    for _ in range(50):
        new = random_edit(rng, text)
        rec.on_buffer_change("sort.py", text, new)  # first change snapshots "" then deltas
        text = new
    assert store.size() == size0  # nothing written while typing
    sched.advance(1.0)
    assert store.size() > size0
    rec.on_slide(3, "Bubble sort")
    rec.on_slide(3, "Bubble sort")  # same slide: one marker
    rec.on_run("r1", "python sort.py")
    rec.stop()
    (s,), bad = parse_text(store.read_text())
    assert bad == 0 and s.final_text("sort.py") == text
    assert [m.kind for m in s.markers()] == ["slide", "run", "stop"]


def test_pause_skips_edits_and_resume_resnapshots(tmp_path: Path):
    rec, clock, sched, store, pub = _recorder(tmp_path)
    rec.start({"a.py": "v1"})
    rec.on_buffer_change("a.py", "v1", "v2")
    rec.pause()
    assert pub[-1].state is RecorderState.PAUSED
    rec.on_buffer_change("a.py", "v2", "v3 typed while paused")
    rec.resume()
    sched.advance(2.0)
    rec.on_buffer_change("a.py", "v3 typed while paused", "v4")
    rec.stop()
    (s,), _ = parse_text(store.read_text())
    assert s.final_text("a.py") == "v4"
    assert [m.kind for m in s.markers()][:2] == ["pause", "resume"]


def test_delete_this_sessions_recording_keeps_earlier_sessions(tmp_path: Path):
    rec, clock, sched, store, _ = _recorder(tmp_path)
    rec.start({"a": "old"})
    rec.stop()
    first = rec.session_id
    rec.start({"a": "new"})
    rec.on_buffer_change("a", "new", "newer")
    assert rec.delete_session() is True
    assert rec.state is RecorderState.OFF
    sessions, _ = parse_text(store.read_text())
    assert [s.id for s in sessions] == [first]


def test_capture_adds_no_visible_lag_when_typing(tmp_path: Path):
    """Measure: one keystroke on a 30 KB buffer must stay far below a frame (16 ms)."""
    rec, *_ = _recorder(tmp_path, max_batch=10_000)
    rec.start({})
    text = ("for (int i = 0; i < n; i++) { a[i] = i * i; }\n" * 700)[:30_000]
    n = 2000
    t0 = time.perf_counter()
    for i in range(n):
        pos = (i * 37) % len(text)
        new = text[:pos] + "x" + text[pos:]
        rec.on_buffer_change("big.c", text, new)
        text = new
    per_key_ms = (time.perf_counter() - t0) * 1000 / n
    assert per_key_ms < 1.0, f"{per_key_ms:.3f} ms per keystroke"


def test_chapter_marker_and_whiteboard_throttle(tmp_path: Path):
    rec, clock, sched, store, _ = _recorder(tmp_path)
    rec.start({})
    assert rec.mark("chapter", "Recursion") is True
    rec.on_whiteboard()
    rec.on_whiteboard()  # within 30 s: one marker only
    rec.stop()
    (s,), _ = parse_text(store.read_text())
    assert [m.kind for m in s.markers()] == ["chapter", "whiteboard", "stop"]


# ---------------------------------------------------------------- export

def test_export_is_self_contained_offline_and_previewable():
    lines = _lines(Snap(0, "main.c", "int x;</script><b>"), Delta(5, "main.c", 5, 0, "y"),
                   Snap(0, "secret.c", "do not ship"), Marker(6, "chapter", "Intro"))
    (s,), _ = parse_text("\n".join(lines))
    plan = plan_export(s, title="Week 3", exclude=["secret.c"])
    assert [f for f, _e, _c in plan.files] == ["main.c"] and "secret.c" in plan.excluded
    assert any("never recorded" in l for l in plan.summary())
    page = render_html(s, plan)
    assert page.startswith("<!DOCTYPE html>") and "Week 3" in page
    assert "http://" not in page and "https://" not in page and "<script src" not in page
    assert "do not ship" not in page
    assert page.count("</script>") == 2  # the code's "</script>" is escaped inside the JSON
    data = page.split('type="application/json">', 1)[1].split("</script>", 1)[0]
    payload = json.loads(data)
    assert payload["files"] == ["main.c"] and payload["events"][-1][3] == "Intro"
