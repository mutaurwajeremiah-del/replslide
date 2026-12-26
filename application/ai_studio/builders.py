"""Deterministic artifact builders and bridges into existing ReplSlide subsystems."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Sequence

from application.ai_studio.diagram_layouts import diagram_for, shapes_for
from application.ai_studio.drafted import MAX_POLLS, without_header
from application.ai_studio.sorting_demo import SORT_CPP, SORT_PY, SORT_TEST_PY
from application.ai_studio.topics import SEARCH, SORTING, equations_for, scaling_profile, topic_family

from application.complexity_service import StudySpec
from application.lesson_packager import PackageOptions, SlideInfo
from core.atomicio import atomic_write_text
from domain.ai_studio.deck_spec import (
    DECK_THEME_PRESETS,
    ChartSeries,
    ChartSpec,
    CodeBlockSpec,
    DeckSpec,
    DeckThemeTokens,
    PresenterCueSpec,
    ShapeSpec,
    SlideSpec,
    TableSpec,
    VideoSlideSpec,
)
from domain.ai_studio.models import (
    CodeArtifactSpec,
    DiagramEdge,
    DiagramNode,
    DiagramSpec,
    LessonPlanSpec,
    PollSpec,
    ResearchSource,
    StudioSettings,
    VideoReference,
)
from domain.whiteboard import AddItem, ShapeItem, TextItem, WhiteboardDoc, save_board


def build_code_artifacts(topic: str) -> List[CodeArtifactSpec]:
    """Generate equivalent Python and C++ implementations + correctness tests for Complexity Studio & live coding."""
    low = topic.lower()
    if "eigen" in low:
        py_code = (
            '"""Power iteration demo for dominant eigenvalue of a symmetric matrix."""\n'
            "import math\n"
            "import sys\n\n"
            "def power_iteration(n: int, steps: int = 400) -> tuple[float, list[float]]:\n"
            "    # Tridiagonal symmetric stencil A: 2 on diag, -1 on off-diag.\n"
            "    # Its eigenvalues are 2 - 2cos(k*pi/(n+1)); the largest is 2 + 2cos(pi/(n+1)).\n"
            "    # Start from a NON-symmetric vector: the uniform vector is orthogonal to the\n"
            "    # dominant eigenvector (for even n) and would converge to the wrong eigenvalue.\n"
            "    v = [float(i + 1) for i in range(n)]\n"
            "    s = math.sqrt(sum(x * x for x in v))\n"
            "    v = [x / s for x in v]\n"
            "    lam = 0.0\n"
            "    for _ in range(steps):\n"
            "        w = [2.0 * v[i] - (v[i - 1] if i > 0 else 0.0) - (v[i + 1] if i + 1 < n else 0.0) for i in range(n)]\n"
            "        norm = math.sqrt(sum(x * x for x in w)) or 1.0\n"
            "        v = [x / norm for x in w]\n"
            "        lam = sum(v[i] * (2.0 * v[i] - (v[i - 1] if i > 0 else 0.0) - (v[i + 1] if i + 1 < n else 0.0)) for i in range(n))\n"
            "    return lam, v\n\n"
            'if __name__ == "__main__":\n'
            "    raw = sys.stdin.read().split()\n"
            "    n = int(raw[0]) if raw else 8\n"
            "    lam, _ = power_iteration(n)\n"
            '    print(f"{lam:.6f}")\n'
        )
        cpp_code = (
            "#include <cmath>\n"
            "#include <iomanip>\n"
            "#include <iostream>\n"
            "#include <vector>\n\n"
            "int main() {\n"
            "    int n = 8;\n"
            "    if (!(std::cin >> n) || n <= 0) n = 8;\n"
            "    // Non-symmetric start vector: the uniform one is orthogonal to the dominant eigenvector.\n"
            "    std::vector<double> v(n), w(n, 0.0);\n"
            "    double s = 0.0;\n"
            "    for (int i = 0; i < n; ++i) { v[i] = i + 1.0; s += v[i] * v[i]; }\n"
            "    s = std::sqrt(s);\n"
            "    for (int i = 0; i < n; ++i) v[i] /= s;\n"
            "    double lam = 0.0;\n"
            "    for (int step = 0; step < 400; ++step) {\n"
            "        double norm2 = 0.0;\n"
            "        for (int i = 0; i < n; ++i) {\n"
            "            w[i] = 2.0 * v[i] - (i > 0 ? v[i - 1] : 0.0) - (i + 1 < n ? v[i + 1] : 0.0);\n"
            "            norm2 += w[i] * w[i];\n"
            "        }\n"
            "        double norm = std::sqrt(norm2);\n"
            "        if (norm == 0.0) norm = 1.0;\n"
            "        for (int i = 0; i < n; ++i) v[i] = w[i] / norm;\n"
            "        lam = 0.0;\n"
            "        for (int i = 0; i < n; ++i) {\n"
            "            double av = 2.0 * v[i] - (i > 0 ? v[i - 1] : 0.0) - (i + 1 < n ? v[i + 1] : 0.0);\n"
            "            lam += v[i] * av;\n"
            "        }\n"
            "    }\n"
            "    std::cout << std::fixed << std::setprecision(6) << lam << '\\n';\n"
            "    return 0;\n"
            "}\n"
        )
        py_test = (
            "import math\n\n"
            "from power_iteration import power_iteration\n\n"
            "def test_power_iteration_matches_the_exact_dominant_eigenvalue():\n"
            "    lam, _ = power_iteration(8)\n"
            "    assert abs(lam - (2 + 2 * math.cos(math.pi / 9))) < 1e-6  # 3.879385...\n"
        )
        return [
            CodeArtifactSpec(
                id="code_py",
                language="python",
                runtime_assumptions="Python 3.10+ stdlib only (no external BLAS required).",
                file_name="power_iteration.py",
                project_rel_path="src/power_iteration.py",
                purpose="Compute dominant eigenvalue of an n x n tridiagonal symmetric matrix via power iteration.",
                learning_objective="Connect A*v = lambda*v iteration to runtime/memory scaling.",
                source_code=py_code,
                io_contract="Reads integer N on stdin (default 8); prints dominant eigenvalue to 6 decimals.",
                example_io="Input: 8 -> Output: 3.879385",
                validation_cases=[{"input": "8", "expected_output": "3.879385"}],
                design_explanation="Matrix-free stencil avoids O(n^2) dense matrix storage, using O(n) memory.",
                known_limitations="Fixed 400 iterations: exact to 6 decimals for N <= 16; for larger N the gap "
                "|lambda_2 / lambda_1| approaches 1 and the printed value is an under-estimate (N=32: off by ~5e-4).",
                test_file_rel_path="tests/test_power_iteration.py",
                test_source_code=py_test,
            ),
            CodeArtifactSpec(
                id="code_cpp",
                language="cpp",
                runtime_assumptions="C++17 compiler (g++ / clang++ / MSVC).",
                file_name="power_iteration.cpp",
                project_rel_path="src/power_iteration.cpp",
                purpose="Equivalent C++17 matrix-free power iteration for direct Complexity Studio runtime/memory comparison.",
                learning_objective="Compare interpreted Python loop overhead against compiled C++ vector arithmetic.",
                source_code=cpp_code,
                io_contract="Reads integer N on stdin (default 8); prints dominant eigenvalue to 6 decimals.",
                example_io="Input: 8 -> Output: 3.879385",
                validation_cases=[{"input": "8", "expected_output": "3.879385"}],
                design_explanation="Reuses two preallocated std::vector<double> buffers to avoid per-step heap allocations.",
                known_limitations="Fixed 400 iterations for a predictable benchmark workload; same accuracy limits as the Python version.",
            ),
        ]

    family = topic_family(topic)
    if family == SORTING:
        return [
            CodeArtifactSpec(
                id="code_py",
                language="python",
                runtime_assumptions="Python 3.10+ stdlib only.",
                file_name="sort_compare.py",
                project_rel_path="src/sort_compare.py",
                purpose=f"Python Bubble Sort and Quick Sort for {topic}, counting the comparisons each makes.",
                learning_objective="Compare O(n²) neighbour swaps with O(n log n) partitioning on the same input.",
                source_code=SORT_PY,
                io_contract="Reads N followed by N integers (Complexity Studio count_then_values); prints the sorted "
                "values and each algorithm's comparison count.",
                example_io="Input: 5 5 2 9 1 7 -> Output: 1 2 5 7 9 / bubble comparisons: 10 / quick comparisons: 7",
                validation_cases=[{"input": "5 5 2 9 1 7", "expected": "1 2 5 7 9"}],
                design_explanation="Quick Sort uses an explicit stack, so large inputs never hit Python's recursion limit.",
                known_limitations="Last-element pivot: already-sorted input is Quick Sort's O(n²) worst case (on purpose, for the lesson).",
                test_file_rel_path="tests/test_sort_compare.py",
                test_source_code=SORT_TEST_PY,
            ),
            CodeArtifactSpec(
                id="code_cpp",
                language="cpp",
                runtime_assumptions="C++17 compiler (g++ / clang++ / MSVC).",
                file_name="sort_compare.cpp",
                project_rel_path="src/sort_compare.cpp",
                purpose=f"Equivalent C++17 Bubble Sort and Quick Sort for {topic} runtime comparison.",
                learning_objective="Compare native compiled execution against Python on the same algorithms.",
                source_code=SORT_CPP,
                io_contract="Reads N followed by N integers; prints the sorted values and comparison counts.",
                example_io="Input: 5 5 2 9 1 7 -> Output: 1 2 5 7 9 / bubble comparisons: 10 / quick comparisons: 7",
                validation_cases=[{"input": "5 5 2 9 1 7", "expected": "1 2 5 7 9"}],
                design_explanation="Same algorithms and pivot rule as the Python file, so the counts match exactly.",
                known_limitations="Single run per process: start-up time is included in small-input timings.",
            ),
        ]
    if family != SEARCH:
        # No built-in demo fits this topic: write no code rather than another topic's.
        return []

    # Searching: Linear scan vs Binary search / O(n) vs O(log n) in Python + C++
    py_code = (
        '"""Binary search vs linear scan demonstration with count_then_values input format."""\n'
        "import sys\n\n"
        "def binary_search(arr: list[int], target: int) -> int:\n"
        "    lo, hi = 0, len(arr) - 1\n"
        "    while lo <= hi:\n"
        "        mid = lo + (hi - lo) // 2\n"
        "        if arr[mid] == target:\n"
        "            return mid\n"
        "        if arr[mid] < target:\n"
        "            lo = mid + 1\n"
        "        else:\n"
        "            hi = mid - 1\n"
        "    return -1\n\n"
        'if __name__ == "__main__":\n'
        "    nums = [int(x) for x in sys.stdin.read().split()]\n"
        "    n = nums[0] if nums else 0\n"
        "    arr = sorted(nums[1:1 + n])\n"
        "    target = arr[-1] if arr else 0\n"
        "    print(binary_search(arr, target))\n"
    )
    cpp_code = (
        "#include <algorithm>\n"
        "#include <iostream>\n"
        "#include <vector>\n\n"
        "int binary_search(const std::vector<int>& arr, int target) {\n"
        "    int lo = 0, hi = static_cast<int>(arr.size()) - 1;\n"
        "    while (lo <= hi) {\n"
        "        int mid = lo + (hi - lo) / 2;\n"
        "        if (arr[mid] == target) return mid;\n"
        "        if (arr[mid] < target) lo = mid + 1;\n"
        "        else hi = mid - 1;\n"
        "    }\n"
        "    return -1;\n"
        "}\n\n"
        "int main() {\n"
        "    int n = 0;\n"
        "    if (!(std::cin >> n) || n <= 0) { std::cout << -1 << '\\n'; return 0; }\n"
        "    std::vector<int> arr(n);\n"
        "    for (int i = 0; i < n; ++i) std::cin >> arr[i];\n"
        "    std::sort(arr.begin(), arr.end());\n"
        "    std::cout << binary_search(arr, arr.back()) << '\\n';\n"
        "    return 0;\n"
        "}\n"
    )
    py_test = (
        "from binary_search import binary_search\n\n"
        "def test_binary_search_boundaries():\n"
        "    assert binary_search([1, 3, 5, 7], 5) == 2\n"
        "    assert binary_search([1, 3, 5, 7], 4) == -1\n"
        "    assert binary_search([], 1) == -1\n"
    )
    return [
        CodeArtifactSpec(
            id="code_py",
            language="python",
            runtime_assumptions="Python 3.10+ stdlib only.",
            file_name="binary_search.py",
            project_rel_path="src/binary_search.py",
            purpose=f"Python demonstration for {topic} with overflow-safe midpoint calculation.",
            learning_objective="Trace invariant [lo, hi] and verify O(log n) search behavior.",
            source_code=py_code,
            io_contract="Reads N followed by N integers (Complexity Studio count_then_values); prints index.",
            example_io="Input: 4 7 1 5 3 -> Output: 3",
            validation_cases=[{"input": "4 7 1 5 3", "expected": "3"}],
            design_explanation="Uses lo + (hi - lo) // 2 and strict bounds updates.",
            known_limitations="Assumes sorted input before binary_search is called.",
            test_file_rel_path="tests/test_binary_search.py",
            test_source_code=py_test,
        ),
        CodeArtifactSpec(
            id="code_cpp",
            language="cpp",
            runtime_assumptions="C++17 compiler (g++ / clang++ / MSVC).",
            file_name="binary_search.cpp",
            project_rel_path="src/binary_search.cpp",
            purpose=f"Equivalent C++17 implementation for {topic} runtime & memory comparison.",
            learning_objective="Compare native compiled execution against Python.",
            source_code=cpp_code,
            io_contract="Reads N followed by N integers; prints index.",
            example_io="Input: 4 7 1 5 3 -> Output: 3",
            validation_cases=[{"input": "4 7 1 5 3", "expected": "3"}],
            design_explanation="Avoids signed 32-bit overflow in midpoint calculation.",
            known_limitations="Single query per process invocation includes startup I/O cost.",
        ),
    ]


def build_diagram_spec(
    topic: str,
    *,
    form: str = "",
    reason: str = "",
    steps: Sequence[str] = (),
    ideas: Sequence[str] = (),
    contrast: str = "",
) -> DiagramSpec:
    """The lesson's diagram, ready for slides and ReplSlide Whiteboard.

    With ``form`` (from the Visual Explainer) it is drawn in that visual form from the lesson's
    own steps and ideas; without it, the classic three-step notional-machine flow.
    """
    equations = equations_for(topic)
    if form:
        return diagram_for(topic, form, steps=steps, ideas=ideas, contrast=contrast, reason=reason, equations=equations)
    return DiagramSpec(
        id="diag_notional",
        title=f"Notional Machine: {topic}",
        caption="Anchored left-to-right flow linking concrete input, invariant check, and output.",
        nodes=[
            DiagramNode("n1", "1. Concrete Input", 60, 80, 170, 64, "rect", "accent"),
            DiagramNode("n2", "2. Invariant Check", 290, 80, 180, 64, "ellipse", "warning"),
            DiagramNode("n3", "3. Transformed Output", 530, 80, 180, 64, "rect", "success"),
        ],
        edges=[
            DiagramEdge("n1", "n2", "map"),
            DiagramEdge("n2", "n3", "verify"),
        ],
        equations=equations,
    )


def export_diagram_to_whiteboard(
    diagram: DiagramSpec,
    board_path: Path,
    *,
    overwrite_confirmed: bool = False,
) -> Path:
    """Materialize a DiagramSpec as an editable ReplSlide .board.json file."""
    target = Path(board_path)
    if target.exists() and not overwrite_confirmed:
        raise FileExistsError(f"Whiteboard '{target.name}' already exists; confirm overwrite first.")
    doc = WhiteboardDoc()
    by_id = {n.id: n for n in diagram.nodes}
    for n in diagram.nodes:
        sk = "ellipse" if n.kind == "ellipse" else "rect"
        AddItem(ShapeItem(id=f"sh_{n.id}", kind=sk, p1=(n.x, n.y), p2=(n.x + n.width, n.y + n.height), color="accent", width=3.0)).apply(doc)
        AddItem(TextItem(id=f"tx_{n.id}", text=n.label, pos=(n.x + 10.0, n.y + 18.0), size=16.0, color="text")).apply(doc)
    for idx, e in enumerate(diagram.edges):
        src = by_id.get(e.source_id)
        dst = by_id.get(e.target_id)
        if src and dst:
            p1 = (src.x + src.width, src.y + src.height / 2)
            p2 = (dst.x, dst.y + dst.height / 2)
            AddItem(ShapeItem(id=f"edge_{idx}", kind="arrow", p1=p1, p2=p2, color="text", width=2.5)).apply(doc)
            if e.label:
                AddItem(TextItem(id=f"elbl_{idx}", text=e.label, pos=((p1[0] + p2[0]) / 2 - 15, p1[1] - 24), size=14.0, color="muted")).apply(doc)
    for idx, eq in enumerate(diagram.equations):
        AddItem(TextItem(id=f"eq_{idx}", text=f"${eq}$", pos=(60.0, 210.0 + idx * 36.0), size=18.0, color="accent")).apply(doc)
    target.parent.mkdir(parents=True, exist_ok=True)
    save_board(target, doc)
    return target


def code_slide(code_artifacts: List[CodeArtifactSpec]) -> SlideSpec:
    ai_code = any(c.extra.get("ai_written") for c in code_artifacts)
    blocks = [
        CodeBlockSpec(language=c.language, code="\n".join(without_header(c.source_code).splitlines()[:14]), caption=f"{c.file_name} ({c.language})")
        for c in code_artifacts[:2]
    ]
    return SlideSpec(
        slide_id="s4_code_compare",
        layout="code_compare",
        title=("Code" if len(blocks) == 1 else "Compare the code") if ai_code else "Live Code Comparison (Python vs C++)",
        code_blocks=blocks,
        speaker_notes="Written by AI and not run: read it first, then ask for a prediction before running."
        if ai_code else "Pause for pre-execution prediction before running either implementation.",
        shareable_notes="" if ai_code else "Both implementations share the exact same input/output contract for Complexity Studio.",
        presenter_cues=[PresenterCueSpec("switch_to_code", code_artifacts[0].project_rel_path, "Run minimal input")],
    )


def poll_slide(p: PollSpec, number: int = 1) -> SlideSpec:
    return SlideSpec(
        slide_id="s6_poll" if number == 1 else f"s6_poll_{number}",
        layout="poll",
        title="Misconception Check (ConcepTest)",
        subtitle=p.question,
        bullets=list(p.options[:4]),
        builds=list(p.options[:4]),
        speaker_notes=f"Mazur rule: <30% reteach lower tier; 30-70% peer defense + re-poll; >70% debrief ({p.correct_option}).",
        shareable_notes=f"Question: {p.question}\nExplanation: {p.explanation}",
        presenter_cues=[PresenterCueSpec("start_poll", p.id, "Open Classroom Share poll")],
    )


def build_deck_spec(
    lesson: LessonPlanSpec,
    code_artifacts: List[CodeArtifactSpec],
    diagram: DiagramSpec,
    sources: List[ResearchSource],
    videos: List[VideoReference],
    settings: StudioSettings,
) -> DeckSpec:
    """Create a validated, editable DeckSpec obeying ReplSlide density and modality rules."""
    theme = DECK_THEME_PRESETS.get(settings.design_theme, DeckThemeTokens())
    slides: List[SlideSpec] = []

    slides.append(
        SlideSpec(
            slide_id="s1_title",
            layout="title",
            title=lesson.topic,
            subtitle=f"{lesson.audience} • {lesson.duration_min} min • {lesson.teaching_mode.value.replace('_', ' ').title()}",
            speaker_notes=f"Calibrate learner band ({lesson.learner_band.value}) before starting.",
            shareable_notes="Learning objectives:\n" + "\n".join(f"- {o.statement}" for o in lesson.objectives),
        )
    )

    drafted = [d for d in lesson.extra.get("slides", []) if isinstance(d, dict)]
    for i, d in enumerate(drafted, start=1):
        cite = str(d.get("cite", ""))
        slides.append(
            SlideSpec(
                slide_id=f"s_ai_{i}",
                layout="bullets",
                title=str(d.get("title", "")),
                bullets=[str(b) for b in d.get("bullets", [])],
                speaker_notes=str(d.get("notes", "")) + (f"\n\nSource: {cite}" if cite else ""),
                citations=[cite] if cite else [],
            )
        )

    if lesson.worked_examples and not drafted:
        we = lesson.worked_examples[0]
        left_case, _, right_case = we.contrasting_case.partition("|")
        slides.append(
            SlideSpec(
                slide_id="s2_contrast",
                layout="two_column",
                title="Impasse: When Existing Tools Break",
                bullets=[left_case.strip() or "Case A: Baseline fails to preserve invariant."],
                right_bullets=[right_case.strip() or "Case B: Core structure resolves the impasse."],
                builds=["Show Case A failure", "Reveal Case B contrast"],
                speaker_notes="Ask learners to predict why Case B behaves differently before advancing (Time for Telling).",
                shareable_notes="Compare Case A and Case B to spot which single structural invariant changed.",
            )
        )

    # With the model's own slides, the general diagram is filler unless a skill drew it from the lesson.
    notional = None if drafted and not diagram.extra.get("form") else True
    if notional: slides.append(
        SlideSpec(
            slide_id="s3_notional",
            layout="shapes_diagram",
            title=diagram.title,
            shapes=(
                shapes_for(diagram)
                if diagram.extra.get("form")
                else [
                    ShapeSpec("roundRect", "1. Concrete Input", "card", 0.08, 0.30, 0.24, 0.22),
                    ShapeSpec("rightArrow", "map", "arrow", 0.34, 0.36, 0.06, 0.10),
                    ShapeSpec("ellipse", "2. Invariant Check", "warning", 0.42, 0.30, 0.24, 0.22),
                    ShapeSpec("rightArrow", "verify", "arrow", 0.68, 0.36, 0.06, 0.10),
                    ShapeSpec("roundRect", "3. Output", "accent", 0.76, 0.30, 0.18, 0.22),
                ]
            ),
            equations=list(diagram.equations),
            speaker_notes="Walk left-to-right; switch to Whiteboard in Split View for live tracing.",
            shareable_notes=diagram.caption,
            presenter_cues=[PresenterCueSpec("switch_to_board", "whiteboards/concept_diagram.board.json", "Trace minimal example")],
        )
    )

    if code_artifacts:
        slides.append(code_slide(code_artifacts))

    scaling = None if drafted else scaling_profile(lesson.topic)
    if scaling:
        slides.append(
            SlideSpec(
                slide_id="s5_chart_table",
                layout="chart_table",
                title="Scaling Intuition & Trade-Offs",
                chart=ChartSpec(
                    title="Illustrative Step Count by Input Size",
                    kind="line",
                    categories=["N=16", "N=64", "N=256", "N=1024"],
                    series=[ChartSeries(name, list(vals)) for name, vals in scaling["series"]],
                    x_axis_label="Input Size N",
                    y_axis_label=str(scaling["y_label"]),
                ),
                table=TableSpec(headers=list(scaling["headers"]), rows=[list(r) for r in scaling["rows"]]),
                speaker_notes="Separate theoretical Big-O curves here from measured Complexity Studio benchmarks.",
                shareable_notes="Compare theoretical scaling before inspecting measured machine timings.",
            )
        )

    for number, p in enumerate(lesson.polls[: MAX_POLLS if drafted else 1], start=1):
        slides.append(poll_slide(p, number))

    # Hidden instructor backup slide (Spec §4.6)
    slides.append(
        SlideSpec(
            slide_id="s7_hidden_backup",
            layout="bullets",
            title="Instructor Answer Key & Remediation (Hidden)",
            bullets=[
                f"Misconception: {lesson.misconceptions[0].misconception}" if lesson.misconceptions else "Verify boundary assumptions.",
                f"Counterexample: {lesson.misconceptions[0].counterexample}" if lesson.misconceptions else "Test empty/singular input.",
                f"Compression: {lesson.structural_compression}",
            ],
            hidden=True,
            speaker_notes="Hidden slide: reach explicitly with Go to Slide if class hits <30% on the poll.",
        )
    )

    # Video reference slide (Spec §4.6 & §8.3)
    # Only a video the teacher linked is used. Offline, nothing can check a clip's
    # title or timestamps, so no video is suggested and no media slide is made up.
    for vid in videos[:1]:
        slides.append(
            SlideSpec(
                slide_id="s8_media",
                layout="media",
                title=f"Visual Reference: {vid.title}",
                bullets=[
                    f"Creator: {vid.creator or 'not checked offline'}",
                    f"Clip window: {vid.start_time}–{vid.end_time or 'end'}",
                    f"Pre-watch prompt: {vid.pedagogical_focus or 'Track what remains invariant.'}",
                ],
                media=VideoSlideSpec(
                    title=vid.title,
                    creator=vid.creator,
                    url=vid.url,
                    local_path=vid.local_asset_path,
                    start_time=vid.start_time,
                    end_time=vid.end_time,
                    is_external_link=vid.is_external_link,
                    requires_internet=vid.requires_internet,
                    playback_note="External link (not embedded video); requires internet access to stream.",
                    offline_fallback_summary="Offline fallback: use Whiteboard diagram on Slide 3.",
                ),
                speaker_notes="Frame a prediction question before playing the clip; keep passive viewing under about two minutes.",
                shareable_notes=f"Reference video ({vid.url}) [{vid.start_time}–{vid.end_time}].",
            )
        )

    # Short "[id] Authors (year)" lines; venue and title stay in the notes so the slide stays light.
    cite_bullets = [
        f"[{s.id}] {s.author_or_institution.split(' (')[0]} ({s.year_or_date})" for s in sources[:3]
    ]
    if len(sources) > 3:
        cite_bullets.append(f"+{len(sources) - 3} more in the notes")
    if any(not s.verified for s in sources):
        cite_bullets.append("Unverified: check before citing")
    if not cite_bullets:
        # Never invent citations: an empty source list is said plainly.
        cite_bullets = ["No sources were gathered for this deck."]
    slides.append(
        SlideSpec(
            slide_id="s9_citations",
            layout="citations",
            title="Sources & Far Transfer",
            bullets=cite_bullets,
            # The compression is said aloud from the notes (it is also on the hidden answer-key
            # slide and in the lesson notes); keeping it off this slide keeps it within the density target.
            right_bullets=[f"Transfer: {lesson.far_transfer_prompt}"],
            speaker_notes=f"Close with the one-sentence compression: {lesson.structural_compression}\n"
            "Then pose the far-transfer prompt.\n\nFull sources:\n" + "\n".join(f"- [{s.id}] {s.title} {s.url}" + ("" if s.verified else " (not independently verified)") for s in sources),
            shareable_notes="References and far-transfer prompt for post-class review.",
        )
    )

    return DeckSpec(
        deck_id=f"deck_{lesson.topic.lower().replace(' ', '_')[:24]}",
        title=lesson.title,
        audience=lesson.audience,
        theme=theme,
        slides=slides,
    )


def render_lesson_markdown(lesson: LessonPlanSpec, sources: List[ResearchSource], deck: Optional[DeckSpec] = None) -> str:
    """Render LessonPlanSpec into slide-sectioned Markdown compatible with notes_sections.py."""
    lines = [
        f"# {lesson.title}",
        "",
        f"- **Topic:** {lesson.topic}",
        f"- **Audience:** {lesson.audience} (`{lesson.learner_band.value}`)",
        f"- **Teaching Mode:** `{lesson.teaching_mode.value}`",
        f"- **Duration:** {lesson.duration_min} min",
        "",
        "## Learning Objectives",
        "",
    ]
    for obj in lesson.objectives:
        lines.append(f"- **{obj.id}**: {obj.statement} _(Evidence: {obj.evidence_tier})_")
    drafted = [d for d in lesson.extra.get("slides", []) if isinstance(d, dict)]
    if drafted and deck is not None:  # one section per slide, numbered as the deck is
        for idx, slide in enumerate(deck.slides, start=1):
            lines.extend(["", f"## Slide {idx} — {slide.title}", ""])
            lines.extend(f"- {b}" for b in slide.bullets)
            if slide.speaker_notes:
                lines.extend(["", slide.speaker_notes])
    else:
        for idx, d in enumerate(drafted, start=2):  # no deck in this plan: slide 1 would be the title
            lines.extend(["", f"## Slide {idx} — {d.get('title', '')}", ""])
            lines.extend(f"- {b}" for b in d.get("bullets", []))
            if d.get("notes"):
                lines.extend(["", str(d["notes"])])
            if d.get("cite"):
                lines.extend(["", f"_Source: {d['cite']}_"])
    if drafted and lesson.polls:
        lines.extend(["", "## Check for Understanding", ""])
        for p in lesson.polls:
            lines.extend([f"- {p.question}", f"  - Answer: {p.correct_option} {p.explanation}".rstrip()])
    if not drafted:
        lines.extend(["", "## Lesson Plan & Slide Cues", ""])
    else:
        lines.append("")
    for idx, seg in enumerate([] if drafted else lesson.segments, start=1):
        lines.append(f"## Slide {idx} — {seg.title} ({seg.duration_min} min)")
        lines.append(f"- View Mode: `{seg.view_mode}` | Modalities: {', '.join(seg.modalities)}")
        lines.append(f"- Exit Gate: {seg.exit_gate}")
        if seg.prediction_prompt:
            lines.append(f"- Prediction Pause: {seg.prediction_prompt}")
        if seg.scaffold_note:
            lines.append(f"- Scaffold: {seg.scaffold_note} (Removal: {seg.scaffold_removal})")
        lines.append("")
    if lesson.worked_examples and not drafted:
        we = lesson.worked_examples[0]
        lines.extend([f"## Worked Example: {we.title}", f"- Contrasting Cases: {we.contrasting_case}", ""])
        for st in we.steps:
            lines.append(f"1. {st}")
        lines.extend(["", f"- Self-Explanation Prompt: {we.self_explanation_prompt}", ""])
    if lesson.exercises and not drafted:
        lines.extend(["## Practice Exercises & Answer Key", ""])
        for ex in lesson.exercises:
            lines.append(f"### Rung {ex.rung}: {ex.kind}")
            lines.append(f"- Prompt: {ex.prompt}")
            lines.append(f"- Answer / Invariant: {ex.answer}")
            lines.append(f"- Rubric: {ex.rubric}")
            lines.append("")
    if sources:
        lines.extend(["## References & Attribution", ""])
        for s in sources:
            flag = "" if s.verified else " _(not independently verified: check before citing)_"
            lines.append(f"- [{s.id}] {s.title} ({s.author_or_institution}, {s.year_or_date}) {s.url} — {s.license_note}".strip() + flag)
    lines.extend(["", "## Closing Structural Compression", "", lesson.structural_compression, "", "## Far-Transfer Prompt", "", lesson.far_transfer_prompt, ""])
    return "\n".join(lines)


def write_code_artifacts(
    project_root: Path,
    artifacts: List[CodeArtifactSpec],
    kept: Optional[List[str]] = None,
    previous: Optional[Dict[str, str]] = None,
) -> Dict[str, Path]:
    """Write generated code and tests atomically inside the project (never auto-executed).

    A file already in the project with different contents is the teacher's work (or an
    edited earlier demo): it is never overwritten. Its project path is added to ``kept``.
    ``previous`` maps a path to what ReplSlide last wrote there, so its own untouched files
    can be replaced.
    """
    written: Dict[str, Path] = {}
    root = Path(project_root)

    def put(key: str, rel: str, text: str) -> None:
        dest = root / rel
        if dest.exists():
            try:
                same = dest.read_text(encoding="utf-8") == text
            except (OSError, UnicodeDecodeError):
                same = False
            ours = (previous or {}).get(rel)
            if not same and (ours is None or dest.read_text(encoding="utf-8", errors="replace") != ours):
                if kept is not None:
                    kept.append(rel)
                return
        dest.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(dest, text)
        written[key] = dest

    for art in artifacts:
        put(art.id, art.project_rel_path, art.source_code)
        if art.test_file_rel_path and art.test_source_code:
            put(f"{art.id}_test", art.test_file_rel_path, art.test_source_code)
    return written


def build_complexity_study_spec(artifacts: List[CodeArtifactSpec]) -> Optional[StudySpec]:
    """Build a Complexity Studio StudySpec from generated code implementations."""
    # AI-written examples do not promise the input contract Complexity Studio measures with
    paths = tuple(a.project_rel_path for a in artifacts if a.project_rel_path and not a.extra.get("ai_written"))
    if not paths:
        return None
    return StudySpec(
        implementations=paths,
        sizes=(100, 500, 2000, 5000),
        input_kind="count_then_values",
        seed=42,
        repetitions=5,
    )


def build_lesson_package_options(
    *,
    lesson: LessonPlanSpec,
    deck_spec: Optional[DeckSpec],
    deck_path: Optional[Path],
    code_artifacts: List[CodeArtifactSpec],
    notes_markdown: str,
    end_of_class: bool = False,
) -> PackageOptions:
    """Create PackageOptions for ReplSlide's existing LessonPackager without leaking private notes or secrets."""
    slides: List[SlideInfo] = []
    if deck_spec is not None:
        for idx, s in enumerate(deck_spec.slides, start=1):
            if not s.hidden:
                slides.append(SlideInfo(index=idx, title=s.title, bullets=tuple(s.bullets)))
    return PackageOptions(
        lesson_name=lesson.title or lesson.topic,
        slides=slides,
        include_deck=deck_path is not None and deck_path.is_file(),
        deck_path=deck_path,
        starter_files=[a.project_rel_path for a in code_artifacts],
        instructions=f"{lesson.structural_compression}\n\n{lesson.far_transfer_prompt}".strip(),
        languages=frozenset(a.language.lower() for a in code_artifacts),
        include_private_notes=False,
        notes_markdown=notes_markdown,
        end_of_class=end_of_class,
    )
