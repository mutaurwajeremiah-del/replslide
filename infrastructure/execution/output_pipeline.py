from __future__ import annotations

import codecs
import re
from collections import deque
from typing import Deque, Optional, Sequence

from contracts.enums import StreamTag
from contracts.ports import Clock
from contracts.view_states import WAITING_FOR_INPUT_HINT, OutputLine

_ANSI_PATTERN = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b(?:[@-_]|[ -/]+[@-~])"
)

# An escape sequence (or a CR) cut off at the very end of a chunk: the rest is in the next read.
_ANSI_PARTIAL = re.compile(
    r"(?:\x1b(?:\[[0-?]*[ -/]*|\][^\x07\x1b]*\x1b?|[ -/]*)?|\r)$"
)
_MAX_CARRY = 256  # a real escape sequence is short; anything longer is just text


def strip_ansi(text: str) -> str:
    """Remove terminal escape sequences without interpreting terminal controls.
    A stray ESC that starts no complete sequence is dropped too (HPB-009)."""
    cleaned = _ANSI_PATTERN.sub("", text).replace("\x1b", "")
    return cleaned.replace("\r\n", "\n").replace("\r", "\n")


class AnsiStripper:
    """strip_ansi for a stream that arrives in chunks: an escape sequence (or a CR before its
    LF) split across two reads is held back and joined to the next chunk, so its parameters
    never show up as text like ``31m`` in the output (HP-013)."""

    def __init__(self) -> None:
        self._carry = ""

    def feed(self, text: str, *, final: bool = False) -> str:
        text = self._carry + text
        self._carry = ""
        m = _ANSI_PARTIAL.search(text)
        if m is not None and len(text) - m.start() <= _MAX_CARRY:
            if final:
                if m.group(0) != "\r":
                    text = text[: m.start()]  # an unfinished sequence at the very end is junk
            else:
                self._carry = text[m.start():]
                text = text[: m.start()]
        return strip_ansi(text)

class IncrementalDecoder:
    """Decode byte chunks while preserving incomplete multibyte sequences."""

    def __init__(self, encoding: str = "utf-8") -> None:
        self._decoder = codecs.getincrementaldecoder(encoding)(
            errors="replace"
        )

    def decode(self, data: bytes, *, final: bool = False) -> str:
        """Decode the next byte chunk."""
        return self._decoder.decode(data, final=final)

class OutputRingBuffer:
    """Maintain bounded, sequenced output lines and per-stream partial text."""

    def __init__(
        self,
        *,
        max_bytes: int = 5 * 1024 * 1024,
        max_lines: int = 50_000,
    ) -> None:
        if max_bytes < 1 or max_lines < 1:
            raise ValueError("Output buffer limits must be positive.")

        self._max_bytes = max_bytes
        self._max_lines = max_lines
        self._lines: Deque[OutputLine] = deque()
        self._tails: dict[StreamTag, str] = {}
        self._byte_count = 0
        self._seq = 0
        self._dropped = 0
        self._truncated = False

    @staticmethod
    def _bound_line(text: str) -> str:
        """Limit a completed line to a manageable size."""
        if len(text) > 10_000:
            return text[:9_999] + "…"
        return text

    def _append_completed(
        self,
        stream: StreamTag,
        text: str,
    ) -> OutputLine:
        bounded = self._bound_line(text)
        encoded = bounded.encode("utf-8")
        if len(encoded) > self._max_bytes:
            # One line larger than the whole budget: keep its start rather than losing the
            # newest output entirely (HPB-008).
            keep = max(0, self._max_bytes - len("…".encode("utf-8")))
            bounded = encoded[:keep].decode("utf-8", errors="ignore") + ("…" if keep else "")
            if len(bounded.encode("utf-8")) > self._max_bytes:
                bounded = encoded[: self._max_bytes].decode("utf-8", errors="ignore")
            self._truncated = True
        self._seq += 1

        line = OutputLine(
            seq=self._seq,
            stream=stream,
            text=bounded,
        )
        self._lines.append(line)
        self._byte_count += len(bounded.encode("utf-8"))
        self._enforce_limits()
        return line

    def _enforce_limits(self) -> None:
        """Drop oldest completed lines until both limits are satisfied."""
        while len(self._lines) > 1 and (
            len(self._lines) > self._max_lines
            or self._byte_count > self._max_bytes
        ):
            removed = self._lines.popleft()
            self._byte_count -= len(removed.text.encode("utf-8"))
            self._dropped += 1
            self._truncated = True

    def append(
        self,
        stream: StreamTag,
        text: str,
    ) -> list[OutputLine]:
        """Append a chunk and return newly completed lines."""
        if not text:
            return []

        combined = self._tails.get(stream, "") + text
        segments = combined.split("\n")
        tail = segments.pop()
        # A program that prints without newlines (while(1) printf("x");) must not grow
        # the partial tail without bound: wrap it into completed lines instead.
        while len(tail) > _MAX_TAIL_CHARS:
            segments.append(tail[:_MAX_TAIL_CHARS])
            tail = tail[_MAX_TAIL_CHARS:]
        self._tails[stream] = tail

        return [
            self._append_completed(stream, segment)
            for segment in segments
        ]

    def pending_text(self, stream: StreamTag) -> str:
        """Return the incomplete text for a stream."""
        return self._tails.get(stream, "")

    def flush_partial(self, stream: StreamTag) -> list[OutputLine]:
        """Convert a stream's unfinished tail into a completed line."""
        tail = self._tails.pop(stream, "")
        if not tail:
            return []
        return [self._append_completed(stream, tail)]

    def lines_since(self, seq: int) -> list[OutputLine]:
        """Return retained lines whose sequence exceeds the supplied value."""
        return [
            line for line in self._lines
            if line.seq > seq
        ]

    @property
    def truncated(self) -> bool:
        """Whether older output has been discarded."""
        return self._truncated

    @property
    def dropped_lines(self) -> int:
        """Return the number of discarded completed lines."""
        return self._dropped

    @property
    def last_seq(self) -> int:
        """Return the latest assigned sequence number."""
        return self._seq

    def clear(self) -> None:
        """Reset all output, tails and sequence information."""
        self._lines.clear()
        self._tails.clear()
        self._byte_count = 0
        self._seq = 0
        self._dropped = 0
        self._truncated = False

_MAX_TAIL_CHARS = 10_000


class BatchThrottle:
    """Coalesce output updates into bounded UI batches."""

    def __init__(
        self,
        clock: Clock,
        *,
        hz: float = 30.0,
        max_batch: int = 2000,
        max_queue: int = 50_000,
    ) -> None:
        if hz <= 0 or max_batch < 1 or max_queue < 1:
            raise ValueError("Throttle limits must be positive.")

        self._clock = clock
        self._interval = 1.0 / hz
        self._max_batch = max_batch
        # Bounded: under an output flood the oldest undisplayed lines are dropped
        # (the ring buffer already marks the run as truncated) instead of exhausting memory.
        self._queue: Deque[OutputLine] = deque(maxlen=max_queue)
        self._last_drain = clock.monotonic()

    def add(self, lines: Sequence[OutputLine]) -> None:
        """Queue new lines without dropping existing data."""
        self._queue.extend(lines)

    def due(self) -> bool:
        """Check whether queued output is ready for draining."""
        return bool(self._queue) and (
            self._clock.monotonic() - self._last_drain
            >= self._interval
        )

    def drain(self) -> list[OutputLine]:
        """Remove at most one configured batch from the queue."""
        count = min(self._max_batch, len(self._queue))
        result = [
            self._queue.popleft()
            for _ in range(count)
        ]
        self._last_drain = self._clock.monotonic()
        return result

    def drain_if_due(self) -> list[OutputLine]:
        """Drain only when the configured interval has elapsed."""
        return self.drain() if self.due() else []

class IdleHint:
    """Detect periods without program output or user input."""

    MESSAGE = (
        "The program may be waiting for input or buffering its output."
    )
    # v2.0 (spec 2.7): a program whose source reads stdin and has gone quiet is waiting for us.
    WAITING_MESSAGE = WAITING_FOR_INPUT_HINT

    def __init__(
        self,
        clock: Clock,
        *,
        threshold_s: float = 2.0,
    ) -> None:
        self._clock = clock
        self._threshold = threshold_s
        self._last_activity: Optional[float] = None
        self.reads_stdin = False

    def note_started(self) -> None:
        """Start measuring inactivity."""
        self._last_activity = self._clock.monotonic()

    def note_output(self) -> None:
        """Reset inactivity after program output."""
        self._last_activity = self._clock.monotonic()

    def note_input(self) -> None:
        """Reset inactivity after user input."""
        self._last_activity = self._clock.monotonic()

    def hint(self, running: bool) -> Optional[str]:
        """Return an advisory message after the inactivity threshold."""
        if not running or self._last_activity is None:
            return None

        elapsed = self._clock.monotonic() - self._last_activity
        if elapsed < self._threshold:
            return None
        return self.WAITING_MESSAGE if self.reads_stdin else self.MESSAGE

    def waiting_for_input(self, running: bool) -> bool:
        """True while a stdin-reading program has been quiet past the threshold."""
        return self.reads_stdin and self.hint(running) is not None

    @property
    def threshold_s(self) -> float:
        return self._threshold
