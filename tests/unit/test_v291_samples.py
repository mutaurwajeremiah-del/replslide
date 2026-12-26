"""v2.9.1: the three sample lessons show what the app can do now, and everything in them works."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from application.course_service import CourseService
from application.samples_and_templates import SAMPLE_PROJECTS, _populate_sample
from application.submissions import SubmissionService
from contracts.commands import FORMER_NAMES
from contracts.testing import FakeClock
from domain.cues import Cue, CueKind
from domain.equation_history import linked_ids, parse_history
from domain.predict import load_questions
from domain.session_timeline import parse_text
from domain.submissions import QuizSpec
from domain.viz import VizTimeline, is_viz_line
from infrastructure.persistence.project_repository import JsonProjectRepository


@pytest.fixture(scope="module")
def samples(tmp_path_factory) -> dict[str, Path]:
    where = tmp_path_factory.mktemp("Samples")
    return {i.id: _populate_sample(i.id, where, JsonProjectRepository(FakeClock())) for i in SAMPLE_PROJECTS}


def _cues(root: Path) -> list[Cue]:
    return [Cue.from_dict(c) for c in json.loads((root / "project.pw.json").read_text(encoding="utf-8")).get("cues", [])]


def test_every_cue_points_at_something_real(samples) -> None:
    kinds = set()
    for root in samples.values():
        assert _cues(root), root.name
        for cue in _cues(root):
            kinds.add(cue.kind)
            if cue.file:
                lines = (root / cue.file).read_text(encoding="utf-8").splitlines()
                assert cue.line_end <= len(lines) and (not cue.line_start or lines[cue.line_start - 1].strip()), cue
    assert kinds >= {CueKind.OPEN_FILE, CueKind.RUN_FILE, CueKind.WORKBENCH_MODE, CueKind.BOTTOM_TAB, CueKind.SPOTLIGHT}


def test_a_recorded_session_is_ready_to_replay(samples) -> None:
    root = samples["sorting_showdown"]
    sessions, damaged = parse_text((root / ".pw" / "session_timeline.jsonl").read_text(encoding="utf-8"))
    assert len(sessions) == 1 and not damaged
    s = sessions[0]
    assert s.files() == ["src/main.c"] and len(s.chapters()) >= 3 and 60 <= s.duration <= 600
    assert s.text_at("src/main.c", 0.0) == (root / "src" / "main.c").read_text(encoding="utf-8")
    assert "swapped" in s.final_text("src/main.c")


def test_questions_for_pause_and_predict_and_the_quiz(samples) -> None:
    f = samples["binary_search_traced"] / "polls" / "conceptest_poll.json"
    predict = load_questions(f)
    assert predict and all(q.explanation for q in predict)
    quiz = QuizSpec.from_conceptest_poll_json(f)
    assert len(quiz.questions) >= 3 and all(q.correct_option in q.options for q in quiz.questions)


def test_the_first_prediction_matches_what_the_program_prints(samples) -> None:
    root = samples["binary_search_traced"]
    q = load_questions(root / "polls" / "conceptest_poll.json")[0]
    said = subprocess.run([sys.executable, str(root / "src" / "binary_search.py")], capture_output=True, text=True, timeout=30)
    assert said.stdout.strip() == q.correct_option


def test_example_student_work_opens_and_names_nobody(samples) -> None:
    root = samples["binary_search_traced"]
    work = SubmissionService(lambda: root, clock=lambda: 0.0)
    (session,) = work.sessions()
    pieces = work.list_session(session)
    assert len(pieces) == 2 and all(p.display_name.startswith("Example") for p in pieces)
    assert all("def binary_search" in work.read_submission(p.sub_id) for p in pieces)


def test_the_lens_has_a_place_to_pause(samples) -> None:
    root = samples["binary_search_traced"]
    stored = json.loads((root / ".pw" / "breakpoints.json").read_text(encoding="utf-8"))
    ((file, lines),) = stored.items()
    assert "guess" in (root / file).read_text(encoding="utf-8").splitlines()[lines[0] - 1]


def test_the_sample_course_finds_all_three_lessons(samples) -> None:
    svc, f = CourseService(), samples["binary_search_traced"] / "course" / "course.json"
    course = svc.load_course(f)
    assert [svc.lesson_status(f.parent, r).exists for r in course.lessons] == [True] * 3


def test_equations_have_a_history_that_leads_back_to_the_notes(samples) -> None:
    root = samples["monte_carlo_pi"]
    records, damaged = parse_history((root / ".pw" / "equations" / "history.jsonl").read_text(encoding="utf-8").splitlines())
    assert len(records) == 2 and not damaged
    notes = (root / "notes" / "notes.md").read_text(encoding="utf-8")
    assert linked_ids(notes) == [r.id for r in records]
    assert all(r.final_latex in notes for r in records)


def _run(command: list[str], cwd: Path) -> str:
    done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=60, stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stderr
    return done.stdout


def _frames(printed: str) -> int:
    timeline = VizTimeline()
    for line in printed.splitlines():
        if is_viz_line(line):
            timeline.feed(line)
    return len(timeline.frames)


def test_the_visualizer_has_something_to_play(samples) -> None:
    assert _frames(_run([sys.executable, "src/binary_search_picture.py"], samples["binary_search_traced"])) >= 4


def test_the_same_sort_in_java_and_javascript(samples) -> None:
    root, ran = samples["sorting_showdown"], 0
    for tool, command in (("java", ["java", "src/SortDemo.java"]), ("node", ["node", "src/sort_demo.js"])):
        assert (root / command[1]).is_file()
        if shutil.which(tool):
            printed = _run(command, root)
            assert "4 8 15 16 17 23 42 99" in printed and _frames(printed) >= 2
            ran += 1
    if not ran:
        pytest.skip("neither Java nor Node.js is installed")


def test_the_c_sort_shows_every_swap(samples) -> None:
    gcc = shutil.which("gcc")
    if not gcc:
        pytest.skip("no C compiler")
    root = samples["sorting_showdown"]
    _run([gcc, "-std=c17", "-Wall", "-Werror", "src/main.c", "-o", "main_check.exe"], root)
    printed = _run([str(root / "main_check.exe")], root)
    assert "4 8 15 16 17 23 42 99" in printed and _frames(printed) >= 10


def test_notes_say_what_to_try_with_the_names_the_app_uses(samples) -> None:
    said = {}
    for sample_id, root in samples.items():
        said[sample_id] = (root / "notes" / "notes.md").read_text(encoding="utf-8")
        assert "Try these" in said[sample_id]
    everything = "\n".join(said.values())
    for feature in ("Session replay", "Clip Studio", "Complexity Studio", "Benchmark", "Visualizer", "Execution Lens",
                    "Pause and predict", "poll", "Class quiz", "Student work", "lesson pack", "Math Ink", "Equation",
                    "Whiteboard", "Spotlight", "Rehearsal", "course", "phone"):
        assert feature.casefold() in everything.casefold(), feature
    for old in ("Pace-Along", "Empirical", "Classroom Share", "Trace with", "Lesson-to-Clip"):
        assert old in " ".join(FORMER_NAMES.values()) and old not in everything
