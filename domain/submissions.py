"""Student code submissions & multi-question quizzes domain models (Build File §3.4.3, R3-7).

Qt-free. Pure validation, strict path/filename sanitization, formula-safe CSV export,
and direct loading from AI Studio's ``conceptest_poll.json`` format.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import threading
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

ALLOWED_SUBMISSION_EXTENSIONS: frozenset[str] = frozenset(
    {".py", ".c", ".cpp", ".h", ".hpp", ".java", ".js", ".txt"}
)
MAX_SUBMISSION_BYTES = 32 * 1024  # 32 KB hard cap per submission
MAX_QUIZ_BYTES = 1024 * 1024
MAX_QUIZ_QUESTIONS = 100
_WIN_RESERVED = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SAFE_STUDENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$")


def sanitize_submission_filename(name: str) -> str:
    """Strictly validate a submitted filename (no traversal, separators, reserved names, or bad ext)."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Filename is required.")
    if "\x00" in name or any(ord(ch) < 32 for ch in name):
        raise ValueError("Filename contains control characters.")
    if "/" in name or "\\" in name or ":" in name or ".." in name:
        raise ValueError("Filename cannot contain path separators or traversal.")
    clean = name.strip()
    if not _SAFE_NAME_RE.fullmatch(clean):
        raise ValueError("Filename contains unsupported characters.")
    p = Path(clean)
    if clean.split(".", 1)[0].lower() in _WIN_RESERVED:
        raise ValueError("Filename uses a reserved Windows device name.")
    if p.suffix.lower() not in ALLOWED_SUBMISSION_EXTENSIONS:
        raise ValueError(f"File extension '{p.suffix}' is not allowed.")
    return clean


def sanitize_student_id(student_id: str) -> str:
    """Strictly validate a student name or anonymous id used as a subfolder name."""
    if not isinstance(student_id, str) or not student_id.strip():
        raise ValueError("Student ID is required.")
    if "\x00" in student_id or any(ord(ch) < 32 for ch in student_id):
        raise ValueError("Student ID contains control characters.")
    if "/" in student_id or "\\" in student_id or ":" in student_id or ".." in student_id:
        raise ValueError("Student ID cannot contain path separators or traversal.")
    clean = student_id.strip()
    if not _SAFE_STUDENT_RE.fullmatch(clean):
        raise ValueError("Student ID contains unsupported characters.")
    if clean.endswith("."):  # Windows drops it, so "bob." would land in bob's folder
        raise ValueError("Student ID cannot end with a dot.")
    if clean.split(".", 1)[0].lower() in _WIN_RESERVED:
        raise ValueError("Student ID uses a reserved Windows device name.")
    return clean


def clean_display_name(name: str) -> str:
    """A name as typed, on one line and without invisible characters."""
    return "".join(ch for ch in " ".join(str(name).split()) if ch.isprintable())[:48].strip()


def student_folder(name: str) -> str:
    """A folder name for a real person's name: accents and spaces are fine, paths are refused."""
    try:
        return sanitize_student_id(name)
    except ValueError:
        if any(ch in name for ch in "/\\:") or ".." in name or any(ord(ch) < 32 for ch in name):
            raise
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    plain = re.sub(r"[^A-Za-z0-9._-]+", "-", plain).strip("-._")[:40].strip("-._")
    if not plain:  # a name in another script
        plain = "student-" + hashlib.sha256(name.encode("utf-8", "replace")).hexdigest()[:8]
    return sanitize_student_id(plain)


def csv_safe_cell(value: Any) -> str:
    """Neutralize spreadsheet formula injection (leading =, +, -, @, tab, CR)."""
    s = str(value if value is not None else "")
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


@dataclass(frozen=True)
class CodeSubmission:
    sub_id: str
    session_id: str
    student_id: str
    filename: str
    rel_path: str
    size_bytes: int
    received_utc: str
    name_shared: bool = False  # someone else already handed in under this name
    display_name: str = ""  # as the student typed it


@dataclass(frozen=True)
class QuizQuestion:
    id: str
    question: str
    options: Tuple[str, ...]
    correct_option: str = ""
    explanation: str = ""
    timer_s: int = 0

    @property
    def correct_index(self) -> int:
        if not self.correct_option:
            return -1
        for i, opt in enumerate(self.options):
            if opt == self.correct_option:
                return i
        return -1


@dataclass(frozen=True)
class QuizSpec:
    title: str
    questions: Tuple[QuizQuestion, ...]

    @classmethod
    def from_conceptest_poll_json(cls, source: Path | str | Sequence[Mapping[str, Any]], *, title: str = "Classroom Quiz") -> "QuizSpec":
        """Load directly from AI Studio's ``conceptest_poll.json`` format."""
        if isinstance(source, Path):
            if source.stat().st_size > MAX_QUIZ_BYTES:
                raise ValueError("The quiz file is too big.")
            raw = source.read_text(encoding="utf-8")
            try:
                data = json.loads(raw)
            except RecursionError as exc:
                raise ValueError("Quiz JSON is nested too deeply.") from exc
        elif isinstance(source, str):
            try:
                data = json.loads(source)
            except RecursionError as exc:
                raise ValueError("Quiz JSON is nested too deeply.") from exc
        else:
            data = source
        if not isinstance(data, list):
            raise ValueError("Quiz JSON must be a list of poll questions.")
        if len(data) > MAX_QUIZ_QUESTIONS:
            raise ValueError(f"A quiz can have at most {MAX_QUIZ_QUESTIONS} questions.")
        questions: list[QuizQuestion] = []
        for i, item in enumerate(data, start=1):
            if not isinstance(item, Mapping):
                raise ValueError(f"Question {i} must be an object.")
            q_text = str(item.get("question", "")).strip()
            opts_raw = item.get("options", [])
            if not q_text or not isinstance(opts_raw, list) or len(opts_raw) < 2:
                raise ValueError(f"Question {i} needs text and at least 2 options.")
            opts = tuple(str(o).strip() for o in opts_raw if str(o).strip())
            if len(opts) < 2:
                raise ValueError(f"Question {i} needs text and at least 2 options.")
            questions.append(
                QuizQuestion(
                    id=str(item.get("id", f"q{i}")),
                    question=q_text,
                    options=opts,
                    correct_option=str(item.get("correct_option", "")).strip(),
                    explanation=str(item.get("explanation", "")).strip(),
                    timer_s=max(0, int(item.get("timer_s", 0) or 0)),
                )
            )
        return cls(title=title, questions=tuple(questions))


@dataclass
class QuizSession:
    spec: QuizSpec
    current_index: int = 0
    open: bool = True
    _votes: Dict[int, Dict[str, int]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def vote(self, question_idx: int, token: str, answer_idx: Any) -> Tuple[int, str]:
        if not token:
            return 401, "Join with the PIN first."
        if not self.open:
            return 409, "This quiz has closed."
        if not isinstance(question_idx, int) or isinstance(question_idx, bool) or not 0 <= question_idx < len(self.spec.questions):
            return 400, "Invalid question index."
        if question_idx != self.current_index:
            return 409, "That question is not on the screen now."
        q = self.spec.questions[question_idx]
        if isinstance(answer_idx, bool) or not isinstance(answer_idx, int) or not 0 <= answer_idx < len(q.options):
            return 400, "Pick one of the options."
        with self._lock:
            qmap = self._votes.setdefault(question_idx, {})
            if token in qmap:
                return 409, "You already answered this question."
            qmap[token] = answer_idx
        return 200, "Answer recorded."

    def summary(self) -> Dict[str, Any]:
        with self._lock:
            snapshot = {k: dict(v) for k, v in self._votes.items()}
        out_q: list[Dict[str, Any]] = []
        for idx, q in enumerate(self.spec.questions):
            qmap = snapshot.get(idx, {})
            cnt = Counter(qmap.values())
            ci = q.correct_index
            correct_count = cnt.get(ci, 0) if ci >= 0 else 0
            out_q.append(
                {
                    "index": idx,
                    "id": q.id,
                    "question": q.question,
                    "options": list(q.options),
                    "counts": [cnt.get(i, 0) for i in range(len(q.options))],
                    "total": len(qmap),
                    "correct_option": q.correct_option,
                    "correct_count": correct_count,
                }
            )
        return {
            "title": self.spec.title,
            "open": self.open,
            "current_index": self.current_index,
            "questions": out_q,
        }

    def export_csv_text(self) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Index", "Question", "Total Votes", "Correct Option", "Correct Count", "Breakdown"])
        for q in self.summary()["questions"]:
            breakdown = "; ".join(
                f"{opt}: {cnt}" for opt, cnt in zip(q["options"], q["counts"])
            )
            writer.writerow(
                [
                    q["index"] + 1,
                    csv_safe_cell(q["question"]),
                    q["total"],
                    csv_safe_cell(q["correct_option"]),
                    q["correct_count"],
                    csv_safe_cell(breakdown),
                ]
            )
        return buf.getvalue()
