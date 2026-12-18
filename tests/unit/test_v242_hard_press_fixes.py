"""v2.4.2 hard-press fixes (hunter B, HPB2-001..005; the UI halves are in tests/ui).

HPB2-001: a blocked project trash gives a plain TrashError, never a raw OSError.
HPB2-002: a project whose .pw is a file gives PersistenceError ("Cannot Open Project"), not a crash.
HPB2-003: a Pause & Predict round that could not be saved is written only to its own project.
HPB2-004: lone surrogates in a Pause & Predict round never break saving.
HPB2-005: deeply nested JSON is bad input in the loaders HP2-004 did not cover.
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from application.recycle_bin import RecycleBin, TrashError

DEEP_ARR = "[" * 5000 + "]" * 5000
DEEP_OBJ = '{"a":' * 5000 + "1" + "}" * 5000


# -- HPB2-001 --------------------------------------------------------------------------

@pytest.mark.parametrize("block", ["trash_is_file", "pw_is_file"])
def test_a_blocked_project_trash_is_a_plain_trash_error(tmp_path: Path, block: str) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "main.py").write_text("print(1)\n", encoding="utf-8")
    if block == "trash_is_file":
        (root / ".pw").mkdir()
        (root / ".pw" / "trash").write_text("not a dir", encoding="utf-8")
    else:
        (root / ".pw").write_text("not a dir", encoding="utf-8")
    with pytest.raises(TrashError) as err:
        RecycleBin(lambda _p: None).move(root, "main.py")  # Windows refuses too
    assert "main.py" in str(err.value)
    assert (root / "main.py").read_text(encoding="utf-8") == "print(1)\n", "the file is never lost"


# -- HPB2-002 --------------------------------------------------------------------------

def test_a_project_whose_pw_is_a_file_cannot_be_locked_in_plain_words(tmp_path: Path) -> None:
    from contracts.errors import PersistenceError
    from contracts.testing import FakeClock
    from infrastructure.persistence.project_lock import ProjectLock

    (tmp_path / ".pw").write_text("not a directory", encoding="utf-8")
    with pytest.raises(PersistenceError) as err:
        ProjectLock(tmp_path, "pid-1", FakeClock(), pid=1001, pid_alive=lambda _: True).acquire()
    assert ".pw" in err.value.info.safe_message


# -- HPB2-003 / HPB2-004 ---------------------------------------------------------------

class _Polls:
    poll = None

    def end(self):
        pass


class _Share:
    active = False

    def view_state(self):
        from application.classroom_share import ShareViewState
        return ShareViewState()


def _service(current: list[Path]):
    from application.pause_predict import PredictService

    return PredictService(_Polls(), _Share(), lambda _e: None, lambda: current[0] / ".pw" / "predict_results.jsonl",
                          now_iso=lambda: "2026-12-18T12:00+02:00")


def _round(svc, question: str, hands=(2, 1), options=("1", "2"), why="") -> None:
    svc.start(question, options, explanation=why)
    svc.set_hands(list(hands))


def test_an_unsaved_round_is_never_written_into_another_project(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    (a / ".pw").mkdir(parents=True)
    (b / ".pw").mkdir(parents=True)
    held = a / ".pw" / "predict_results.jsonl"
    held.mkdir()  # project A's results file can't be written
    current = [a]
    svc = _service(current)
    _round(svc, "Project A question")
    assert svc.end() is None and svc.last_save_error

    current[0] = b
    _round(svc, "Project B question")
    assert svc.end() == b / ".pw" / "predict_results.jsonl"
    b_text = (b / ".pw" / "predict_results.jsonl").read_text(encoding="utf-8")
    assert "Project B question" in b_text and "Project A question" not in b_text

    held.rmdir()  # back in project A, the file can be written again
    current[0] = a
    _round(svc, "Project A second question")
    assert svc.end() == held
    lines = held.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and "Project A question" in lines[0] and "second" in lines[1]


def test_lone_surrogates_never_break_saving(tmp_path: Path) -> None:
    current = [tmp_path]
    (tmp_path / ".pw").mkdir()
    svc = _service(current)
    _round(svc, "Broken \ud800 question?", options=("Opt \udfff", "Normal"), why="Exp \ud800")
    path = svc.end()  # raised UnicodeEncodeError before v2.4.2
    assert path is not None and svc.last_save_error == ""
    rec = json.loads(path.read_text(encoding="utf-8"))
    assert rec["vote1"] == [2, 1]

    _round(svc, "Next question")  # nothing is stuck waiting
    assert svc.end() == path
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2


# -- HPB2-005 --------------------------------------------------------------------------

def test_deep_json_in_an_ai_reply_is_no_outline() -> None:
    from application.ai_studio.outline import payload_from_text, repair_copied_json

    assert payload_from_text(DEEP_ARR) == {}
    assert payload_from_text("{" + DEEP_OBJ[1:]) == {}
    assert isinstance(repair_copied_json(DEEP_ARR), str)


def test_deep_json_equation_record_is_none() -> None:
    from domain.equation_history import EquationRecord

    assert EquationRecord.from_json(DEEP_OBJ) is None


def test_deep_json_skill_manifest_is_a_value_error() -> None:
    from domain.ai_studio.skill_manifest import parse_skill_manifest

    with pytest.raises(ValueError):
        parse_skill_manifest(DEEP_OBJ)


def test_deep_json_benchmark_is_bad_benchmark_data() -> None:
    from contracts.errors import ValidationError
    from domain.benchmark import records_from_json

    with pytest.raises(ValidationError):
        records_from_json(DEEP_ARR)


def test_deep_json_session_timeline_line_is_one_bad_line() -> None:
    from domain.session_timeline import parse_text, without_session

    sessions, bad = parse_text(DEEP_OBJ)
    assert sessions == [] and bad == 1
    assert without_session([DEEP_OBJ], "s1") == [DEEP_OBJ]


def test_deep_json_trace_line_is_skipped() -> None:
    from domain.trace_model import parse_trace_lines

    assert parse_trace_lines([DEEP_OBJ]).steps == []
