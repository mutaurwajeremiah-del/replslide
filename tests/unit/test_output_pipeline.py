from __future__ import annotations

import pytest

from contracts.enums import StreamTag
from contracts.testing import FakeClock
from infrastructure.execution.output_pipeline import (
    BatchThrottle,
    IdleHint,
    IncrementalDecoder,
    OutputRingBuffer,
    strip_ansi,
)

def test_strip_ansi_colours_and_cursor_codes() -> None:
    """ANSI colour and cursor controls are removed."""
    text = "\x1b[31mERROR\x1b[0m\x1b[2Jdone"
    assert strip_ansi(text) == "ERRORdone"

def test_strip_ansi_osc_sequences() -> None:
    """OSC terminal sequences are removed."""
    text = "\x1b]0;Terminal title\x07visible"
    assert strip_ansi(text) == "visible"

    text = "\x1b]0;Terminal title\x1b\\visible"
    assert strip_ansi(text) == "visible"


def test_strip_ansi_unterminated_osc_is_linear_and_idempotent() -> None:
    """Pathological repeated unterminated OSC sequences complete quickly without quadratic backtracking."""
    import time

    chunk_4k = "\x1b]" * 2048
    big_40k = "\x1b]" * 20_000
    t0 = time.perf_counter()
    res_4k = strip_ansi(chunk_4k)
    res_40k = strip_ansi(big_40k)
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.25
    assert strip_ansi(res_4k) == res_4k
    assert strip_ansi(res_40k) == res_40k

def test_strip_ansi_carriage_returns() -> None:
    """Carriage returns are normalized to newlines."""
    assert strip_ansi("one\r\ntwo\rthree") == (
        "one\ntwo\nthree"
    )

def test_incremental_decoder_multibyte_boundary() -> None:
    """UTF-8 characters survive chunks split inside a multibyte sequence."""
    decoder = IncrementalDecoder()

    character = "€".encode("utf-8")

    assert decoder.decode(character[:1]) == ""
    assert decoder.decode(character[1:2]) == ""
    assert decoder.decode(character[2:]) == "€"

def test_incremental_decoder_final_incomplete_sequence() -> None:
    """Incomplete final sequences use replacement characters."""
    decoder = IncrementalDecoder()

    assert decoder.decode(b"\xe2", final=True) == "�"

def test_ring_buffer_newline_across_chunks() -> None:
    """A newline split across chunks completes the preceding line."""
    ring = OutputRingBuffer()

    first = ring.append(StreamTag.STDOUT, "hello")
    assert first == []
    assert ring.pending_text(StreamTag.STDOUT) == "hello"

    second = ring.append(StreamTag.STDOUT, "\nworld\n")

    assert [line.text for line in second] == [
        "hello",
        "world",
    ]
    assert [line.seq for line in second] == [1, 2]

def test_ring_buffer_keeps_stream_tails_separate() -> None:
    """STDOUT and STDERR maintain independent unfinished text."""
    ring = OutputRingBuffer()

    ring.append(StreamTag.STDOUT, "out")
    ring.append(StreamTag.STDERR, "err")

    assert ring.pending_text(StreamTag.STDOUT) == "out"
    assert ring.pending_text(StreamTag.STDERR) == "err"

def test_ring_buffer_flush_partial() -> None:
    """Flushing creates a completed line from an unfinished tail."""
    ring = OutputRingBuffer()

    ring.append(StreamTag.STDOUT, "prompt>")

    lines = ring.flush_partial(StreamTag.STDOUT)

    assert len(lines) == 1
    assert lines[0].text == "prompt>"
    assert ring.pending_text(StreamTag.STDOUT) == ""

def test_ring_buffer_caps_by_lines() -> None:
    """Oldest lines are discarded when the line limit is reached."""
    ring = OutputRingBuffer(max_lines=2, max_bytes=1000)

    ring.append(StreamTag.STDOUT, "one\ntwo\nthree\n")

    lines = ring.lines_since(0)

    assert [line.text for line in lines] == ["two", "three"]
    assert ring.truncated is True
    assert ring.dropped_lines == 1

def test_ring_buffer_caps_by_bytes() -> None:
    """Oldest lines are discarded when the UTF-8 byte limit is reached."""
    ring = OutputRingBuffer(max_lines=100, max_bytes=5)

    ring.append(StreamTag.STDOUT, "abc\ndef\n")

    lines = ring.lines_since(0)

    assert [line.text for line in lines] == ["def"]
    assert ring.dropped_lines == 1
    assert ring.truncated is True

def test_ring_buffer_long_line_is_bounded() -> None:
    """Individual completed lines cannot exceed the configured character cap."""
    ring = OutputRingBuffer(max_bytes=20_000)

    ring.append(StreamTag.STDOUT, "x" * 1_000_001 + "\n")

    lines = ring.lines_since(0)

    assert len(lines) == 1
    assert len(lines[0].text) == 10_000
    assert lines[0].text.endswith("…")

def test_ring_buffer_large_output_stays_bounded() -> None:
    """Large streams remain bounded by both configured limits."""
    ring = OutputRingBuffer(max_lines=50, max_bytes=500)

    ring.append(
        StreamTag.STDOUT,
        "x\n" * 1_000_000,
    )

    assert len(ring.lines_since(0)) <= 50
    assert ring.dropped_lines > 0
    assert ring.truncated is True

def test_ring_buffer_lines_since() -> None:
    """Sequence queries return only retained lines after the requested ID."""
    ring = OutputRingBuffer()

    ring.append(StreamTag.STDOUT, "one\ntwo\nthree\n")

    assert [
        line.text for line in ring.lines_since(1)
    ] == ["two", "three"]

def test_ring_buffer_clear() -> None:
    """Clearing resets retained output and sequence counters."""
    ring = OutputRingBuffer()

    ring.append(StreamTag.STDOUT, "hello\n")
    ring.clear()

    assert ring.last_seq == 0
    assert ring.lines_since(0) == []
    assert ring.dropped_lines == 0
    assert ring.truncated is False

def test_batch_throttle() -> None:
    """Output is drained in bounded batches at the configured frequency."""
    clock = FakeClock()
    throttle = BatchThrottle(
        clock,
        hz=10,
        max_batch=2,
    )

    ring = OutputRingBuffer()
    lines = ring.append(
        StreamTag.STDOUT,
        "one\ntwo\nthree\n",
    )

    throttle.add(lines)

    assert throttle.due() is False

    clock.advance(0.1)

    assert throttle.due() is True
    assert [line.text for line in throttle.drain()] == [
        "one",
        "two",
    ]

    assert throttle.due() is False

    clock.advance(0.1)

    assert [
        line.text for line in throttle.drain_if_due()
    ] == ["three"]

def test_batch_throttle_preserves_remaining_lines() -> None:
    """A partial drain never loses queued lines."""
    clock = FakeClock()
    throttle = BatchThrottle(clock, hz=30, max_batch=1)

    ring = OutputRingBuffer()
    lines = ring.append(StreamTag.STDOUT, "a\nb\nc\n")

    throttle.add(lines)

    clock.advance(1 / 30)

    assert len(throttle.drain()) == 1
    assert len(throttle._queue) == 2

def test_idle_hint_timing() -> None:
    """Idle hints use the injected clock and reset after activity."""
    clock = FakeClock()
    idle = IdleHint(clock, threshold_s=2.0)

    assert idle.hint(True) is None

    idle.note_started()
    clock.advance(1.9)

    assert idle.hint(True) is None

    clock.advance(0.1)

    assert idle.hint(True) == (
        "The program may be waiting for input or buffering its output."
    )

    idle.note_output()
    assert idle.hint(True) is None

    clock.advance(2.1)

    assert idle.hint(True) is not None

    idle.note_input()
    assert idle.hint(True) is None

def test_idle_hint_requires_running_state() -> None:
    """A completed process never displays an inactivity hint."""
    clock = FakeClock()
    idle = IdleHint(clock)

    idle.note_started()
    clock.advance(10)

    assert idle.hint(False) is None
