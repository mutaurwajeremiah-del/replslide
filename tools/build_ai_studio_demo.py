#!/usr/bin/env python3
"""Build and verify the reproducible end-to-end ReplSlide AI Studio demo project (Spec §12.2)."""
from __future__ import annotations

import json
import platform
import random
import shutil
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from application.ai_studio.builders import (  # noqa: E402
    build_lesson_package_options,
    export_diagram_to_whiteboard,
)
from application.ai_studio.service import AIStudioService  # noqa: E402
from application.benchmark_service import BenchmarkService, ImplementationSpec  # noqa: E402
from application.complexity_service import StudySpec, run_study  # noqa: E402
from application.lesson_packager import plan_package, write_package  # noqa: E402
from application.math_ink_stage5_service import MathInkStage5Pipeline  # noqa: E402
from application.polls import PollService  # noqa: E402
from contracts.commands import BenchmarkSpec  # noqa: E402
from contracts.testing import FakeClock, RecordingPublisher  # noqa: E402
from domain.ai_studio.deck_spec import DeckSpec  # noqa: E402
from domain.ai_studio.models import (  # noqa: E402
    IntentKind,
    LearnerBand,
    StudioRequest,
    StudioSettings,
    TeachingMode,
)
from domain.math_ink_corpus import build_evaluation_corpus  # noqa: E402
from domain.whiteboard import load_board  # noqa: E402
from infrastructure.execution.process_runner import ProcessImplementationRunner  # noqa: E402
from infrastructure.execution.toolchain import ToolchainDetector  # noqa: E402
from infrastructure.powerpoint.pptx_qa import inspect_pptx  # noqa: E402
from infrastructure.powerpoint.static_backend import StdlibOutlineBackend  # noqa: E402


class _InMemoryShareStub:
    active = True

    def __init__(self) -> None:
        self.extra_snapshot = lambda: {}
        self.post_hook = None
        self.extra_post_routes = frozenset()

    def refresh(self) -> None:
        return None


def build_demo(target_dir: Path) -> dict:
    demo_root = Path(target_dir)
    if demo_root.exists():
        shutil.rmtree(demo_root)
    demo_root.mkdir(parents=True, exist_ok=True)

    service = AIStudioService()
    service.bind_project(demo_root)

    request = StudioRequest(
        prompt=(
            "Prepare a 50-minute introductory lecture on eigenvalues for first-year applied "
            "mathematics students. Include intuition, formal definitions, worked matrix examples, "
            "a short live Python and C++ demonstration, a misconception check, a poll, speaker notes, "
            "and an editable PowerPoint deck. Show this clip in class: "
            "https://www.youtube.com/watch?v=PFDu9oVAE-g&t=60"
        ),
        intent=IntentKind.COMPLETE_TEACHING_BUNDLE,
        settings=StudioSettings(
            audience="First-year applied mathematics students",
            subject="Linear Algebra",
            learner_band=LearnerBand.NOVICE,
            duration_min=50,
            teaching_mode=TeachingMode.INTUITION_FIRST,
            design_theme="studio_light",
            provider_id="local_offline",
            allow_external_transmission=False,
        ),
    )

    service.create_plan(request)
    service.gather_research(request)
    state = service.build_artifacts(output_dir=demo_root)

    # 1. Verify PPTX with QA and StdlibOutlineBackend
    pptx_path = Path(state.built_files["pptx"])
    deck_spec = DeckSpec.from_dict(state.deck_spec_dict)
    qa_report = inspect_pptx(pptx_path, spec=deck_spec)
    outline = StdlibOutlineBackend()
    deck_info = outline.open_deck(pptx_path)
    summaries = outline.summaries()
    qa_json = {
        "ok": qa_report.ok,
        "slide_count": qa_report.slide_count,
        "hidden_slides": list(qa_report.hidden_slides),
        "media_slides": list(qa_report.media_slides),
        "animated_slides": list(qa_report.animated_slides),
        "native_text_shapes": qa_report.native_text_shapes,
        "native_tables": qa_report.native_tables,
        "native_charts": qa_report.native_charts,
        "notes_present_count": qa_report.notes_present_count,
        "shareable_notes_count": qa_report.shareable_notes_count,
        "visual_render_status": qa_report.visual_render_status,
        "outline_title": deck_info.title,
        "outline_summaries_count": len(summaries),
        "issues": [i.to_dict() for i in qa_report.issues],
    }
    (demo_root / "presentation" / "qa_report.json").write_text(json.dumps(qa_json, indent=2), encoding="utf-8")

    # 2. Whiteboard diagram export + reload verification
    board_path = demo_root / "whiteboards" / "ai_studio_diagram.board.json"
    export_diagram_to_whiteboard(state.diagrams[0], board_path, overwrite_confirmed=True)
    loaded_board = load_board(board_path)

    # 3. PollService integration check
    share_stub = _InMemoryShareStub()
    polls = PollService(
        share_stub,
        publish=lambda _s: None,
        gui_dispatch=lambda fn: fn(),
        results_path=lambda: demo_root / ".pw" / "poll_results.jsonl",
    )
    p_spec = state.lesson_plan.polls[0]
    active_poll = polls.start(p_spec.question, kind=p_spec.kind, options=p_spec.options)
    active_poll.vote("dev_1", 0)
    active_poll.vote("dev_2", 1)
    active_poll.vote("dev_3", 0)
    polls.close()
    polls.reveal(True)
    poll_saved = polls.save_results()
    poll_results = active_poll.results()

    # 4. Complexity Studio two-language benchmark (Python + C++)
    detector = ToolchainDetector()
    py_info = detector.pick_python(detector.detect_python(configured=sys.executable), preferred=sys.executable)
    c_comp = detector.pick_compiler(detector.detect_c_compilers())
    comp_info = detector.verify_cpp_compiler(c_comp) if c_comp is not None else None

    bench_dir = demo_root / "benchmarks"
    bench_dir.mkdir(parents=True, exist_ok=True)
    bench_report: dict = {
        "python_interpreter": py_info.path if py_info else sys.executable,
        "python_version": py_info.version if py_info else platform.python_version(),
        "cpp_compiler": comp_info.path if comp_info else "unavailable",
        "cpp_version": comp_info.version if comp_info else "",
        "machine": platform.machine(),
        "os": platform.platform(),
        "status": "skipped",
    }

    if py_info is not None and comp_info is not None and comp_info.available:
        runner = ProcessImplementationRunner(
            project_root=lambda: demo_root,
            interpreter=lambda: py_info,
            compiler=lambda: c_comp,
            cpp_compiler=lambda _c: comp_info,
        )
        bench_svc = BenchmarkService(
            runner,
            rng=random.Random(42),
            clock=FakeClock(),
            publisher=RecordingPublisher(),
        )
        impls = [
            ImplementationSpec(id="power_iteration.py", path="src/power_iteration.py", language="Python"),
            ImplementationSpec(id="power_iteration.cpp", path="src/power_iteration.cpp", language="C++"),
        ]

        def _round(n: int, data: bytes) -> dict:
            bspec = BenchmarkSpec(
                implementations=tuple(i.path for i in impls),
                input_size=n,
                repetitions=3,
                warmups=1,
                timeout_s=15.0,
            )
            recs = bench_svc.run(bspec, impls, data)
            by_id = {i.id: i.path for i in impls}
            return {by_id[r.implementation_id]: (r.median_ns, r.peak_memory_bytes, r.raw_ns) for r in recs}

        study = run_study(StudySpec(implementations=("src/power_iteration.py", "src/power_iteration.cpp"), sizes=(200, 800, 2000), repetitions=3), _round)
        (bench_dir / "results.csv").write_text(study.csv(), encoding="utf-8")
        bench_report.update(
            {
                "status": "passed",
                "sizes": study.sizes,
                "series_ns": study.series,
                "memory_bytes": study.memory,
                "fits": {k: {"verdict": v.verdict, "decisive": v.decisive} for k, v in study.fits.items()},
                "notes": study.notes,
            }
        )
    (bench_dir / "complexity_report.json").write_text(json.dumps(bench_report, indent=2), encoding="utf-8")

    # 5. Math Ink Stage 5 sample evaluation
    math_dir = demo_root / "math_ink"
    math_dir.mkdir(parents=True, exist_ok=True)
    pipeline = MathInkStage5Pipeline()
    corpus = build_evaluation_corpus()
    sample_records = []
    for s in corpus[:12]:
        res = pipeline.process(s.ink, measure_memory=True)
        top = res.recognition.candidates[0] if res.recognition.candidates else None
        sample_records.append(
            {
                "id": s.id,
                "category": s.category,
                "expected": s.expected_latex,
                "predicted": top.latex if top else "",
                "confidence": top.confidence if top else 0.0,
                "abstained": res.detail.abstained,
                "raw_strokes_kept": len(res.geometry.raw_ink.strokes) == len(s.ink.strokes),
                "geometry_applied": res.geometry.applied,
                "max_deviation": res.geometry.max_deviation,
                "latency_ms": res.latency_ms,
                "peak_memory_kb": res.peak_memory_kb,
            }
        )
    (math_dir / "stage5_demo_results.json").write_text(json.dumps(sample_records, indent=2), encoding="utf-8")

    # 6. Student Lesson Pack export
    pkg_opts = build_lesson_package_options(
        lesson=state.lesson_plan,
        deck_spec=deck_spec,
        deck_path=pptx_path,
        code_artifacts=state.code_artifacts,
        notes_markdown=(demo_root / "notes" / "ai_studio_lesson.md").read_text(encoding="utf-8"),
    )
    pkg_plan = plan_package(demo_root, pkg_opts)
    zip_dest = write_package(pkg_plan, demo_root / "exports" / "eigenvalues_student_pack.zip")

    summary = {
        "demo_root": str(demo_root),
        "pptx_qa_ok": qa_report.ok,
        "slide_count": qa_report.slide_count,
        "hidden_slides": list(qa_report.hidden_slides),
        "media_slides": list(qa_report.media_slides),
        "whiteboard_items": len(loaded_board.items),
        "poll_total_votes": poll_results.total,
        "poll_saved_to": str(poll_saved),
        "benchmark_status": bench_report["status"],
        "math_ink_samples_checked": len(sample_records),
        "lesson_pack_zip": str(zip_dest),
        "lesson_pack_entries": pkg_plan.names(),
    }
    (demo_root / "demo_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    out = build_demo(_ROOT / "docs" / "ai-studio" / "demo_project")
    print(json.dumps(out, indent=2))
