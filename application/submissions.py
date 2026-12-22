"""Student code submission & multi-question quiz services (R3-7).

Qt-free. Submissions are written strictly inside ``submissions/<session>/<student>/``,
rate-limited per client IP, capped at 32 KB, restricted to text/code extensions,
and NEVER executed automatically on arrival.
"""
from __future__ import annotations

import difflib
import hmac
import math
import secrets
import threading
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from contracts.errors import PersistenceError
from core.atomicio import atomic_write_text
from domain.classroom_share import RateLimiter
from domain.submissions import (
    ALLOWED_SUBMISSION_EXTENSIONS,
    MAX_SUBMISSION_BYTES,
    CodeSubmission,
    QuizSession,
    QuizSpec,
    clean_display_name,
    sanitize_student_id,
    sanitize_submission_filename,
    student_folder,
)

SUBMIT_ROUTE = "/submit/code"
QUIZ_VOTE_ROUTE = "/quiz/vote"
# The code travels as JSON, where every quote, backslash and new line takes two characters.
SUBMIT_MAX_BODY = 2 * MAX_SUBMISSION_BYTES + 8 * 1024
SHOWN_FOLDER = "shown"  # submissions/shown/: the anonymous copies used in class


@dataclass(frozen=True)
class StudentWorkViewState:
    accepting: bool = False
    received: int = 0


class SubmissionService:
    """Stores student code submissions safely without ever auto-executing them.

    Names are typed by students, so they prove nothing: work is never overwritten. Every
    submission gets its own file, and one that reuses another device's name is flagged."""

    MAX_PER_DEVICE = 40
    MAX_PER_SESSION = 600

    def __init__(
        self,
        project_root_fn: Callable[[], Optional[Path]],
        *,
        clock: Callable[[], float],
        max_per_window: int = 5,
        window_s: float = 10.0,
        suggest_filename: Callable[[], str] = lambda: "answer.txt",
        on_change: Callable[[], None] = lambda: None,
    ) -> None:
        self._suggest = suggest_filename
        self._changed = on_change
        self._root_fn = project_root_fn
        self._clock = clock
        self._limiter = RateLimiter(max_per_window, window_s, clock)
        self._lock = threading.Lock()
        self._session_id: str = ""
        self._session_code: str = ""
        self._open: bool = False
        self._items: Dict[str, CodeSubmission] = {}
        self._earlier: Dict[str, CodeSubmission] = {}
        self._write_lock = threading.Lock()
        self._name_owner: Dict[str, str] = {}  # student id (lower case) -> token
        self._per_device: Dict[str, int] = {}

    @property
    def active(self) -> bool:
        return self._open

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def session_code(self) -> str:
        return self._session_code

    def start_session(self, session_id: str = "") -> str:
        with self._lock:
            self._session_id = sanitize_student_id(session_id or datetime.now().strftime("session-%Y%m%d-%H%M%S"))
            self._session_code = f"{secrets.randbelow(1_000_000):06d}"
            self._open = True
            self._items.clear()
            self._name_owner.clear()
            self._per_device.clear()
            self._limiter.clear()
            code = self._session_code
        self._changed()
        return code

    def public_state(self) -> Optional[dict[str, Any]]:
        """What a phone that joined with the PIN is told; nothing while closed."""
        with self._lock:
            return {"session": self._session_code, "suggest": self._suggest()} if self._open else None

    def view_state(self) -> StudentWorkViewState:
        with self._lock:
            return StudentWorkViewState(self._open, len(self._items))

    def close_session(self) -> None:
        with self._lock:
            was_open = self._open
            self._open = False
            self._session_code = ""
            self._limiter.clear()
        if was_open:
            self._changed()

    def handle_submit(self, client_ip: str, body: dict[str, Any], token: str) -> Tuple[int, dict[str, Any]]:
        """Validate and store a code submission (NEVER runs the code)."""
        if not token:
            return 401, {"error": "Join with the PIN first."}
        if not self._limiter.allow(client_ip or "unknown"):
            return 429, {"error": "Too many submissions. Please wait a moment."}
        with self._lock:
            if not self._open or not self._session_code:
                return 409, {"error": "Code submissions are closed for this session."}
            expected_code = self._session_code
            session_id = self._session_id

        provided = str(body.get("session_code", "")).strip()
        if not provided or not hmac.compare_digest(
            provided.encode("utf-8", "replace"), expected_code.encode("ascii")
        ):
            return 403, {"error": "Wrong session code."}

        try:
            typed = str(body.get("student_id", "anon"))
            student_id = student_folder(typed)
            filename = sanitize_submission_filename(str(body.get("filename", "")))
        except ValueError as exc:
            return 400, {"error": str(exc)}

        code_val = body.get("code")
        if not isinstance(code_val, str) or not code_val.strip():
            return 400, {"error": "Submission code must be non-empty text."}
        if "\x00" in code_val:
            return 400, {"error": "Binary content is not allowed."}
        try:
            raw_bytes = code_val.encode("utf-8")
        except UnicodeEncodeError:
            return 400, {"error": "The code contains characters that cannot be saved."}
        if len(raw_bytes) > MAX_SUBMISSION_BYTES:
            return 413, {"error": f"Submission exceeds {MAX_SUBMISSION_BYTES // 1024} KB limit."}

        root = self._root_fn()
        if root is None:
            return 409, {"error": "No project folder is open."}
        # One writer at a time: picking a free name and creating the file must not interleave.
        with self._write_lock:
            with self._lock:
                if session_id != self._session_id or not self._open:
                    return 409, {"error": "Code submissions are closed for this session."}
                if self._per_device.get(client_ip, 0) >= self.MAX_PER_DEVICE:
                    return 429, {"error": "This device has reached its limit for this session."}
                if len(self._items) >= self.MAX_PER_SESSION:
                    return 429, {"error": "This session has reached its submission limit."}
            try:
                # Create first, then resolve: Windows can spell a path differently (short names)
                # before the folder exists, and the containment check would refuse honest work.
                dest_dir = Path(root) / "submissions" / session_id / student_id
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest_dir = dest_dir.resolve()
                if not dest_dir.is_relative_to((Path(root) / "submissions" / session_id).resolve()):
                    return 400, {"error": "Invalid destination path."}
                dest_path = dest_dir / filename
                attempt = 1
                while dest_path.exists():
                    attempt += 1
                    dest_path = dest_dir / f"{Path(filename).stem}-{attempt}{Path(filename).suffix}"
                atomic_write_text(dest_path, code_val)
            except (OSError, PersistenceError):
                return 507, {"error": "The lecturer's computer could not save the file. Tell your lecturer."}
            got = self._record(root, session_id, student_id, dest_path, len(raw_bytes), client_ip, token, typed)
        self._changed()
        return got

    def _record(
        self, root: Path, session_id: str, student_id: str, dest_path: Path, size: int, client_ip: str, token: str,
        typed_name: str,
    ) -> Tuple[int, dict[str, Any]]:
        sub_id = secrets.token_hex(6)
        rel = str(dest_path.relative_to(Path(root).resolve())).replace("\\", "/")
        item = CodeSubmission(
            sub_id=sub_id,
            session_id=session_id,
            student_id=student_id,
            filename=dest_path.name,
            rel_path=rel,
            size_bytes=size,
            received_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            display_name=clean_display_name(typed_name) or student_id,
        )
        with self._lock:
            owner = self._name_owner.setdefault(student_id.lower(), token)
            item = replace(item, name_shared=owner != token)
            self._items[sub_id] = item
            self._per_device[client_ip] = self._per_device.get(client_ip, 0) + 1
        return 200, {"ok": True, "sub_id": sub_id, "filename": item.filename, "size_bytes": size}

    def list_submissions(self) -> List[CodeSubmission]:
        with self._lock:
            return list(self._items.values())

    def sessions(self) -> List[str]:
        """Sessions with saved work in this project, newest first."""
        root = self._root_fn()
        base = Path(root) / "submissions" if root is not None else None
        if base is None or not base.is_dir():
            return []
        return sorted((p.name for p in base.iterdir() if p.is_dir() and p.name != SHOWN_FOLDER), reverse=True)

    def list_session(self, session_id: str) -> List[CodeSubmission]:
        """This session's work, or an earlier session's read back from the project folder."""
        root = self._root_fn()
        if session_id == self._session_id or root is None:
            return self.list_submissions()
        root = Path(root).resolve()
        found = []
        for p in (root / "submissions" / session_id).glob("*/*"):
            if p.suffix.lower() not in ALLOWED_SUBMISSION_EXTENSIONS or not p.is_file():
                continue
            st = p.stat()
            rel = p.relative_to(root).as_posix()
            when = datetime.fromtimestamp(st.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            found.append(CodeSubmission(rel, session_id, p.parent.name, p.name, rel, st.st_size, when,
                                        display_name=p.parent.name))
        found.sort(key=lambda s: (s.received_utc, s.rel_path))
        with self._lock:
            self._earlier = {s.sub_id: s for s in found}
        return found

    def copy_for_class(self, sub_id: str) -> str:
        """Copy one submission to a file that does not name the student; returns its project path."""
        source = self._resolve_item(sub_id)
        root = Path(self._root_fn() or "").resolve()
        n = 1
        while (folder := root / "submissions" / SHOWN_FOLDER / f"answer-{n}").exists():
            n += 1
        folder.mkdir(parents=True)
        # Java needs its file to be named after the class; anything else gets a neutral name.
        name = source.name if source.suffix.lower() == ".java" else f"answer-{n}{source.suffix.lower()}"
        atomic_write_text(folder / name, source.read_text(encoding="utf-8", errors="replace"))
        return (folder / name).relative_to(root).as_posix()

    def _resolve_item(self, sub_id: str) -> Path:
        root = self._root_fn()
        if root is None:
            raise FileNotFoundError("No project open.")
        with self._lock:
            item = self._items.get(sub_id) or self._earlier.get(sub_id)
        if item is None:
            raise KeyError(sub_id)
        p = (Path(root).resolve() / item.rel_path).resolve()
        p.relative_to((Path(root) / "submissions").resolve())
        return p

    def read_submission(self, sub_id: str) -> str:
        return self._resolve_item(sub_id).read_text(encoding="utf-8", errors="replace")

    def diff_against_reference(self, sub_id: str, reference_code: str) -> str:
        student_code = self.read_submission(sub_id)
        diff = difflib.unified_diff(
            reference_code.splitlines(keepends=True),
            student_code.splitlines(keepends=True),
            fromfile="reference",
            tofile="submission",
        )
        return "".join(diff)


class QuizService:
    """Runs a multi-question quiz (loaded from ``conceptest_poll.json``) over Classroom Share."""

    def __init__(self, *, clock: Callable[[], float] = lambda: 0.0,
                 on_change: Callable[[], None] = lambda: None) -> None:
        self.session: Optional[QuizSession] = None
        self._clock = clock
        self._changed = on_change
        self._quiz_id = ""  # a phone still showing an older quiz cannot vote in this one
        self.started = False
        self._revealed: set[int] = set()
        self._shown_at: Dict[int, float] = {}
        self._lock = threading.RLock()

    def load_spec(self, spec: QuizSpec) -> QuizSession:
        with self._lock:
            self.session = QuizSession(spec=spec, current_index=0, open=True)
            self._quiz_id, self.started = secrets.token_hex(4), False
            self._revealed.clear()
            self._shown_at.clear()
        self._changed()
        return self.session

    # -- running it in class
    def start(self) -> None:
        """Put the first question on the phones."""
        with self._lock:
            if self.session is None:
                raise ValueError("Open a quiz first.")
            self.started, self.session.open, self.session.current_index = True, True, 0
            self._shown_at = {0: self._clock()}
        self._changed()

    @property
    def revealed(self) -> bool:
        return self.session is not None and self.session.current_index in self._revealed

    def reveal(self) -> None:
        """Show the answer and the totals; the question then takes no more votes."""
        with self._lock:
            if self.session is not None and self.started:
                self._revealed.add(self.session.current_index)
        self._changed()

    def remaining_s(self) -> Optional[int]:
        """Seconds left for the question on the screen; None when it has no time limit."""
        s = self.session
        limit = s.spec.questions[s.current_index].timer_s if s is not None and self.started else 0
        if not limit:
            return None
        return max(0, math.ceil(limit - (self._clock() - self._shown_at.get(s.current_index, self._clock()))))

    def public_state(self) -> Optional[Dict[str, Any]]:
        """The question a phone may see. The right answer and totals go out only once revealed."""
        with self._lock:
            s = self.session
            if s is None or not self.started or not s.open:
                return None
            i, q, left = s.current_index, s.spec.questions[s.current_index], self.remaining_s()
            out: Dict[str, Any] = {"id": self._quiz_id, "index": i, "total": len(s.spec.questions),
                                   "question": q.question, "options": list(q.options), "remaining": left,
                                   "revealed": self.revealed, "open": not self.revealed and left != 0}
            if self.revealed:
                out.update(counts=s.summary()["questions"][i]["counts"], correct=q.correct_index,
                           explanation=q.explanation)
            return out

    def post_vote(self, body: dict[str, Any], token: str, _address: str = "") -> Tuple[int, dict[str, Any]]:
        """A vote from a phone (server thread)."""
        with self._lock:
            state = self.public_state()
            if state is None or body.get("quiz") != self._quiz_id:
                return 409, {"error": "This quiz has ended."}
            if not state["open"]:
                return 409, {"error": "This question has closed."}
            got = self.handle_vote(body, token)
        self._changed()
        return got

    def load_from_poll_json(self, path: Path, *, title: str = "Classroom Quiz") -> QuizSession:
        return self.load_spec(QuizSpec.from_conceptest_poll_json(Path(path), title=title))

    def handle_vote(self, body: dict[str, Any], token: str) -> Tuple[int, dict[str, Any]]:
        if self.session is None:
            return 409, {"error": "No quiz is currently active."}
        q_idx = body.get("question_idx", self.session.current_index)
        ans = body.get("answer")
        code, msg = self.session.vote(q_idx, token, ans)
        return (code, {"ok": True, "message": msg}) if code == 200 else (code, {"error": msg})

    def advance(self, delta: int = 1) -> int:
        if self.session is None:
            return 0
        with self._lock:
            n = len(self.session.spec.questions)
            self.session.current_index = max(0, min(n - 1, self.session.current_index + delta))
            self._shown_at.setdefault(self.session.current_index, self._clock())
        self._changed()
        return self.session.current_index

    def close(self) -> None:
        """End the quiz; its results stay for export."""
        if self.session is not None and (self.session.open or self.started):
            self.session.open = False
            self.started = False
            self._changed()

    def summary(self) -> Dict[str, Any]:
        if self.session is None:
            return {"title": "", "open": False, "current_index": 0, "questions": []}
        return self.session.summary()

    def export_csv(self, dest: Path) -> Path:
        if self.session is None:
            raise ValueError("No quiz loaded.")
        out = Path(dest)
        out.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(out, self.session.export_csv_text())
        return out
