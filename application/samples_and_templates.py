"""Built-in Sample Projects (Section 2.1.1) and Classroom Project Templates (Section 2.1.2).

Qt-free application-layer module that seeds the three official sample projects once on first
run (never overwriting or automatically re-creating deleted user folders), restores missing
samples on explicit request, and materializes all nine project templates.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional, Sequence

from application import sample_extras as extras
from contracts.commands import ProjectSpec
from core.atomicio import atomic_write_text
from core.recents import RecentEntry
from domain.cues import Cue, CueKind
from domain.equation_history import link_marker
from domain.whiteboard import ShapeItem, Stroke, TextItem, WhiteboardDoc, save_board
from infrastructure.persistence.atomic_file_store import AtomicFileStore
from infrastructure.persistence.project_repository import JsonProjectRepository

if TYPE_CHECKING:
    from application.workspace_controller import WorkspaceController


@dataclass(frozen=True)
class SampleProjectInfo:
    """Metadata for one of the 3 official ReplSlide sample projects."""

    id: str
    folder_name: str
    display_name: str
    subtitle: str
    workspace_type: str
    language: str
    primary_file: str


@dataclass(frozen=True)
class TemplateInfo:
    """Metadata for one of the 9 Welcome / New Project templates."""

    id: str
    title: str
    subtitle: str
    motif: str
    badge: str
    workspace_type: str
    language: str
    suggested_name: str
    featured_on_welcome: bool = True


SAMPLE_PROJECTS: tuple[SampleProjectInfo, ...] = (
    SampleProjectInfo(
        id="sorting_showdown",
        folder_name="Sorting_Showdown",
        display_name="Sorting Showdown",
        subtitle="One sort in C, Python, Java and JavaScript: watch it, time it, replay the lesson.",
        workspace_type="code_and_presentation",
        language="c",
        primary_file="src/main.c",
    ),
    SampleProjectInfo(
        id="monte_carlo_pi",
        folder_name="Monte_Carlo_Pi",
        display_name="Monte Carlo π",
        subtitle="Maths on the slides, in the notes and on the whiteboard, with a program that finds π.",
        workspace_type="code_and_presentation",
        language="python",
        primary_file="src/monte_carlo_pi.py",
    ),
    SampleProjectInfo(
        id="binary_search_traced",
        folder_name="Binary_Search_Traced",
        display_name="Binary Search, Traced",
        subtitle="Step through a search, then ask the class: questions, a quiz and example student work.",
        workspace_type="code_and_presentation",
        language="python",
        primary_file="src/binary_search.py",
    ),
)

SAMPLE_BY_ID: dict[str, SampleProjectInfo] = {s.id: s for s in SAMPLE_PROJECTS}


TEMPLATES: tuple[TemplateInfo, ...] = (
    TemplateInfo(
        id="blank",
        title="Blank Project",
        subtitle="Empty studio folder with your choice of workspace and language.",
        motif="blank",
        badge="Any",
        workspace_type="code_and_presentation",
        language="c",
        suggested_name="Lecture_01",
        featured_on_welcome=True,
    ),
    TemplateInfo(
        id="live_coding",
        title="Live Coding Lecture",
        subtitle="C17 starter, 6-slide deck, slide notes, and cues.",
        motif="live_coding",
        badge="C17",
        workspace_type="code_and_presentation",
        language="c",
        suggested_name="Live_Coding_Lecture",
        featured_on_welcome=True,
    ),
    TemplateInfo(
        id="python_first",
        title="Python First Lesson",
        subtitle="Guided Python exercises, with the finished code to type from.",
        motif="python_lesson",
        badge="Py",
        workspace_type="code_and_presentation",
        language="python",
        suggested_name="Python_First_Lesson",
        featured_on_welcome=True,
    ),
    TemplateInfo(
        id="algorithm_race",
        title="Algorithm Race",
        subtitle="C vs Python timing setup for Benchmark & Complexity.",
        motif="algorithm_race",
        badge="C · Py",
        workspace_type="code_and_presentation",
        language="c",
        suggested_name="Algorithm_Race",
        featured_on_welcome=True,
    ),
    TemplateInfo(
        id="visualise_algo",
        title="Visualise an Algorithm",
        subtitle="@viz animated sorting bars and Execution Lens hints.",
        motif="visualise",
        badge="Py",
        workspace_type="code_and_presentation",
        language="python",
        suggested_name="Visualise_Algorithm",
        featured_on_welcome=True,
    ),
    TemplateInfo(
        id="maths_chalk_talk",
        title="Maths Chalk Talk",
        subtitle="Equations in the notes and a sketch on the whiteboard.",
        motif="chalk_talk",
        badge="Math",
        workspace_type="notes_only",
        language="",
        suggested_name="Maths_Chalk_Talk",
        featured_on_welcome=True,
    ),
    TemplateInfo(
        id="lab_practical",
        title="Lab Practical",
        subtitle="A starter with gaps, the expected output, and the finished code.",
        motif="lab_practical",
        badge="Lab",
        workspace_type="code_and_presentation",
        language="python",
        suggested_name="Lab_Practical",
        featured_on_welcome=False,
    ),
    TemplateInfo(
        id="interactive_class",
        title="Interactive Class",
        subtitle="Poll slides, and notes on how students join with the QR code.",
        motif="interactive_class",
        badge="Slides",
        workspace_type="presentation_only",
        language="",
        suggested_name="Interactive_Class",
        featured_on_welcome=False,
    ),
    TemplateInfo(
        id="debugging_walkthrough",
        title="Debugging Walkthrough",
        subtitle="Buggy C program, checkpoints, and fixed reference.",
        motif="debugging",
        badge="C17",
        workspace_type="code_and_presentation",
        language="c",
        suggested_name="Debugging_Walkthrough",
        featured_on_welcome=False,
    ),
)

TEMPLATE_BY_ID: dict[str, TemplateInfo] = {t.id: t for t in TEMPLATES}


def is_sample_project_path(path: str | Path) -> bool:
    """Return True when ``path`` points to a ReplSlide project marked ``is_sample``."""
    p = Path(path)
    manifest_path = p / JsonProjectRepository.MANIFEST_NAME
    if manifest_path.is_file():
        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and bool(raw.get("is_sample")):
                return True
        except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
            pass
    return False


def _mark_manifest_extra(root: Path, updates: dict[str, Any], cues: Optional[Sequence[Cue]] = None) -> None:
    manifest_path = root / JsonProjectRepository.MANIFEST_NAME
    if not manifest_path.is_file():
        return
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
        return
    if not isinstance(raw, dict):
        return
    raw.update(updates)
    if cues is not None:
        raw["cues"] = [c.to_dict() for c in cues]
    atomic_write_text(manifest_path, json.dumps(raw, indent=2) + "\n")


def _line_of(code: str, words: str) -> int:
    """The line, counted from 1, where ``words`` first appears."""
    return next(n for n, line in enumerate(code.splitlines(), start=1) if words in line)


def _quarter_circle_whiteboard() -> WhiteboardDoc:
    doc = WhiteboardDoc()
    doc.items.append(ShapeItem(id="sq1", kind="rect", p1=(80.0, 50.0), p2=(300.0, 270.0), color="accent", width=2.5))
    arc_pts = [
        (
            80.0 + 220.0 * math.cos(theta),
            270.0 - 220.0 * math.sin(theta),
        )
        for theta in (i * (math.pi / 2.0) / 24.0 for i in range(25))
    ]
    doc.items.append(Stroke(id="arc1", points=arc_pts, color="live", width=3.0))
    doc.items.append(TextItem(id="txt1", text="Quarter circle: area = π / 4", pos=(84.0, 22.0), size=16.0, color="text"))
    doc.items.append(TextItem(id="txt2", text="x² + y² ≤ 1  →  π ≈ 4 · (inside / N)", pos=(320.0, 140.0), size=15.0, color="accent"))
    return doc


def _chalk_talk_whiteboard() -> WhiteboardDoc:
    doc = WhiteboardDoc()
    doc.items.append(ShapeItem(id="ax_x", kind="arrow", p1=(60.0, 260.0), p2=(520.0, 260.0), color="text-muted", width=2.0))
    doc.items.append(ShapeItem(id="ax_y", kind="arrow", p1=(60.0, 260.0), p2=(60.0, 40.0), color="text-muted", width=2.0))
    curve = [(60.0 + i * 18.0, 255.0 - (i * i) * 0.42) for i in range(24)]
    doc.items.append(Stroke(id="parab", points=curve, color="accent", width=3.0))
    doc.items.append(TextItem(id="lbl_f", text="f(n) = c · n²  vs  g(n) = n log₂ n", pos=(120.0, 48.0), size=17.0, color="text"))
    return doc


def _write_deck(dest: Path, deck_title: str, slides: Sequence[tuple[str, Sequence[str], str]], *, builds: bool = True) -> Path:
    from application.workspace_controller import write_minimal_pptx

    return write_minimal_pptx(dest, slides=slides, deck_title=deck_title, bullet_builds=builds)


def _create_standalone_folder(
    parent_dir: Path,
    folder_name: str,
    *,
    repo: JsonProjectRepository,
    display_name: str,
    workspace_type: str,
    language: str,
    primary_file: str = "",
    deck_slides: Optional[Sequence[tuple[str, Sequence[str], str]]] = None,
    deck_filename: str = "Lecture_Slides.pptx",
    bullet_builds: bool = True,
) -> Path:
    """Create a valid ReplSlide project folder on disk with the app's own repository.

    It never opens the project, so it cannot disturb a project that is already open, and the
    repository's staging-folder + atomic-rename path means a failure leaves nothing half-made.
    """
    parent_dir.mkdir(parents=True, exist_ok=True)
    deck_src: Optional[Path] = None
    staging: Optional[Path] = None
    if deck_slides:
        import tempfile

        staging = Path(tempfile.mkdtemp(prefix="replslide_sample_"))
        deck_src = _write_deck(staging / deck_filename, display_name, deck_slides, builds=bullet_builds)
    try:
        loaded = repo.create(
            ProjectSpec(
                name=folder_name,
                location=str(parent_dir),
                presentation_path=str(deck_src) if deck_src is not None else None,
                presentation_mode="copy",
                workspace_type=workspace_type,
                language=language,
            )
        )
    finally:
        if staging is not None:
            import shutil

            shutil.rmtree(staging, ignore_errors=True)
    root = Path(getattr(loaded, "root", parent_dir / folder_name))
    updates: dict[str, Any] = {}
    if display_name != folder_name:
        updates["name"] = display_name
    if primary_file:
        manifest_path = root / JsonProjectRepository.MANIFEST_NAME
        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
            files = raw.get("files")
            if isinstance(files, dict):
                files["active"] = primary_file
                files["open"] = [primary_file]
                updates["files"] = files
        except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
            pass
    if updates:
        _mark_manifest_extra(root, updates)
    return root


def _attach_ref_direct(root: Path, filename: str, content: str) -> None:
    ref_dir = root / "references"
    ref_dir.mkdir(parents=True, exist_ok=True)
    dest = ref_dir / filename
    atomic_write_text(dest, content)
    manifest_path = root / JsonProjectRepository.MANIFEST_NAME
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    refs = list(raw.get("references") or [])
    rel = f"references/{filename}"
    if not any(isinstance(r, dict) and r.get("path") == rel for r in refs):
        refs.append({"path": rel, "label": filename})
    raw["references"] = refs
    atomic_write_text(manifest_path, json.dumps(raw, indent=2) + "\n")


def _populate_sample(sample_id: str, parent_dir: Path, repo: JsonProjectRepository) -> Path:
    info = SAMPLE_BY_ID[sample_id]
    target = parent_dir / info.folder_name
    if (target / JsonProjectRepository.MANIFEST_NAME).is_file():
        return target

    if sample_id == "sorting_showdown":
        slides = [
            (
                "Sorting Showdown",
                (
                    "The same eight numbers, sorted in four languages",
                    "Watch each swap in Visualizer",
                    "Which one is faster, and when does it matter?",
                ),
                "Run src/main.c and open Visualizer. Spotlight (Ctrl+Shift+L) keeps eyes on one place.",
            ),
            (
                "Bubble sort, one pass at a time",
                (
                    "Each pass moves the largest number left to the end",
                    "Without an early exit, a sorted list costs just as much",
                    "The finished code stops as soon as nothing moves",
                ),
                "Open src/main.c at sort_array. Problems shows what the finished code does differently.",
            ),
            (
                "How long does it take?",
                (
                    "Twice as many numbers, four times the work: O(n²)",
                    "Python's own sort grows far more slowly: O(n log n)",
                    "Both programs read the count first, then the numbers",
                ),
                "Compare src/bubble_bench.c and src/sort_demo.py in Benchmark, then in Complexity Studio.",
            ),
            (
                "What to remember",
                (
                    "For a few numbers, compiled C wins",
                    "For many numbers, the better method wins in any language",
                    "Measuring shows the trend; a proof explains it",
                ),
                "Finish on the point where the two curves cross.",
            ),
        ]
        root = _create_standalone_folder(
            parent_dir,
            info.folder_name,
            repo=repo,
            primary_file=info.primary_file,
            display_name=info.display_name,
            workspace_type=info.workspace_type,
            language=info.language,
            deck_slides=slides,
            deck_filename="Sorting_Showdown.pptx",
            bullet_builds=True,
        )
        store = AtomicFileStore(root, backup_dir=".pw/backups")
        c_code = (
            "/* Sorting Showdown (C17)\n"
            " * Press Ctrl+F5 to run it, then open Visualizer to watch every swap.\n"
            " * bubble_bench.c is the same sort without the pictures, for timing.\n"
            " */\n"
            "#include <stdio.h>\n\n"
            "static void swap_int(int *a, int *b) {\n"
            "    int tmp = *a;\n"
            "    *a = *b;\n"
            "    *b = tmp;\n"
            "}\n\n"
            "static void show_swap(int j) {\n"
            '    printf("@viz array swap=%d,%d\\n", j, j + 1);\n'
            "}\n\n"
            "void sort_array(int *arr, int n) {\n"
            "    for (int i = 0; i < n - 1; ++i) {\n"
            "        for (int j = 0; j < n - 1 - i; ++j) {\n"
            "            if (arr[j] > arr[j + 1]) {\n"
            "                swap_int(&arr[j], &arr[j + 1]);\n"
            "                show_swap(j);\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n\n"
            "static void show_numbers(const int *arr, int n) {\n"
            '    printf("@viz array [");\n'
            "    for (int i = 0; i < n; ++i) {\n"
            '        printf("%d%s", arr[i], (i + 1 == n) ? "]\\n" : ",");\n'
            "    }\n"
            "}\n\n"
            "int main(void) {\n"
            "    int demo[] = {42, 17, 8, 99, 23, 4, 15, 16};\n"
            "    int n = (int)(sizeof(demo) / sizeof(demo[0]));\n"
            "    show_numbers(demo, n);\n"
            "    sort_array(demo, n);\n"
            "    for (int i = 0; i < n; ++i) {\n"
            '        printf("%d%s", demo[i], (i + 1 == n) ? "\\n" : " ");\n'
            "    }\n"
            "    return 0;\n"
            "}\n"
        )
        c_bench = (
            "/* The same bubble sort for Benchmark and Complexity Studio: reads how many numbers, then the numbers. */\n"
            "#include <stdio.h>\n"
            "#include <stdlib.h>\n\n"
            "void bubble_stdin(int *a, int n) {\n"
            "    for (int i = 0; i < n - 1; ++i) {\n"
            "        for (int j = 0; j < n - 1 - i; ++j) {\n"
            "            if (a[j] > a[j + 1]) {\n"
            "                int t = a[j]; a[j] = a[j + 1]; a[j + 1] = t;\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n\n"
            "int main(void) {\n"
            "    int n = 0;\n"
            '    if (scanf("%d", &n) != 1 || n <= 0) return 0;\n'
            "    int *a = (int *)malloc((size_t)n * sizeof(int));\n"
            "    if (!a) return 1;\n"
            "    for (int i = 0; i < n; ++i) {\n"
            '        if (scanf("%d", &a[i]) != 1) a[i] = 0;\n'
            "    }\n"
            "    bubble_stdin(a, n);\n"
            '    printf("%d\\n", a[0]);\n'
            "    free(a);\n"
            "    return 0;\n"
            "}\n"
        )
        py_sort = (
            '"""The sort that comes with Python. Run it to see the result, or time it in Benchmark and Complexity Studio."""\n'
            "import sys\n\n\n"
            "def sort_array(values: list[int]) -> list[int]:\n"
            "    return sorted(values)\n\n\n"
            "def main() -> None:\n"
            "    if not sys.stdin.isatty():\n"
            "        tokens = sys.stdin.read().split()\n"
            "        if tokens:\n"
            "            n = int(tokens[0])\n"
            "            vals = [int(x) for x in tokens[1 : 1 + n]] or [0]\n"
            "            ordered = sort_array(vals)\n"
            "            print(ordered[0])\n"
            "            return\n"
            "    data = [42, 17, 8, 99, 23, 4, 15, 16]\n"
            '    print(f"@viz array {data}")\n'
            "    ordered = sort_array(data)\n"
            '    print(f"@viz array {ordered}")\n'
            '    print(" ".join(str(x) for x in ordered))\n\n\n'
            'if __name__ == "__main__":\n'
            "    main()\n"
        )
        ref_c = (
            "#include <stdbool.h>\n"
            "#include <stdio.h>\n\n"
            "static void swap_int(int *a, int *b) {\n"
            "    int tmp = *a;\n"
            "    *a = *b;\n"
            "    *b = tmp;\n"
            "}\n\n"
            "static void show_swap(int j) {\n"
            '    printf("@viz array swap=%d,%d\\n", j, j + 1);\n'
            "}\n\n"
            "void sort_array(int *arr, int n) {\n"
            "    for (int i = 0; i < n - 1; ++i) {\n"
            "        bool swapped = false;\n"
            "        for (int j = 0; j < n - 1 - i; ++j) {\n"
            "            if (arr[j] > arr[j + 1]) {\n"
            "                swap_int(&arr[j], &arr[j + 1]);\n"
            "                show_swap(j);\n"
            "                swapped = true;\n"
            "            }\n"
            "        }\n"
            "        if (!swapped) {\n"
            "            break;\n"
            "        }\n"
            "    }\n"
            "}\n"
        )
        notes = (
            "## Slide 1\n"
            "# Sorting Showdown\n\n"
            "Press `Ctrl+F5` to run `src/main.c`, then open **Visualizer** to watch every swap.\n\n"
            "### Try these\n\n"
            "Find any of them with **Search** (`Alt+Q`).\n\n"
            "- **Benchmark**: time `src/bubble_bench.c` against `src/sort_demo.py`.\n"
            "- **Complexity Studio**: draw both curves and see where they cross.\n"
            "- **Session replay**: a short lesson is already recorded. Play it, or make a video of it.\n"
            "- **Clip Studio**: turn this lesson into a short video for your class.\n"
            "- **Other languages**: run `src/SortDemo.java` or `src/sort_demo.js`.\n"
            "- **Make a lesson pack**: one zip for students, without the answers.\n\n"
            "## Slide 2\n"
            "Open **Problems** (`Ctrl+J`): the finished code has a `swapped` flag that `src/main.c` does not have yet.\n\n"
            "- **Draw on the slide** (`Ctrl+Shift+M`): circle the numbers that just moved.\n"
            "- **Spotlight** (`Ctrl+Shift+L`): keep every eye on one line.\n\n"
            "## Slide 3\n"
            "Bubble sort grows as $O(n^2)$, Python's own sort as $O(n \\log n)$.\n\n"
            "Both programs read how many numbers there are, then the numbers.\n\n"
            "## Slide 4\n"
            "For a few numbers C wins. For many numbers the better method wins, in any language.\n"
        )
        store.write_text("src/main.c", c_code)
        store.write_text("src/bubble_bench.c", c_bench)
        store.write_text("src/sort_demo.py", py_sort)
        store.write_text("src/SortDemo.java", extras.JAVA_SORT)
        store.write_text("src/sort_demo.js", extras.JS_SORT)
        store.write_text("notes/notes.md", notes)
        store.write_text(".pw/session_timeline.jsonl", extras.recorded_session("src/main.c", c_code))
        _attach_ref_direct(root, "sort_ref.c", ref_c)
        at = _line_of(c_code, "void sort_array")
        cues = [
            Cue(id="cue_s1", slide=1, kind=CueKind.RUN_FILE, file="src/main.c", label="Run the sort"),
            Cue(id="cue_s2", slide=2, kind=CueKind.OPEN_FILE, file="src/main.c", line_start=at, line_end=at + 9, label="Show the sort"),
            Cue(id="cue_s3", slide=3, kind=CueKind.BOTTOM_TAB, tab="problems", label="Compare with the finished code"),
            Cue(id="cue_s4", slide=4, kind=CueKind.SPOTLIGHT, pane="stage", x=0.5, y=0.45, label="Point at the main idea"),
        ]
        _mark_manifest_extra(root, {"is_sample": True, "sample_id": sample_id}, cues=cues)
        return root

    if sample_id == "monte_carlo_pi":
        slides = [
            (
                "Finding π with random points",
                (
                    "Drop N points into a square",
                    "Count the M points that land inside the quarter circle",
                    "π is about 4 × M ÷ N",
                ),
                "Open the whiteboard and draw a few points before running the program.",
            ),
            (
                "How good is the answer?",
                (
                    "One more correct digit needs 100 times as many points",
                    "The error shrinks like 1 ÷ √N",
                    "Python and C agree; C gets there sooner",
                ),
                "Run src/monte_carlo_pi.py, then src/monte_carlo_pi.c.",
            ),
        ]
        root = _create_standalone_folder(
            parent_dir,
            info.folder_name,
            repo=repo,
            primary_file=info.primary_file,
            display_name=info.display_name,
            workspace_type=info.workspace_type,
            language=info.language,
            deck_slides=slides,
            deck_filename="Monte_Carlo_Pi.pptx",
            bullet_builds=True,
        )
        store = AtomicFileStore(root, backup_dir=".pw/backups")
        py_mc = (
            '"""Finds π with random points. Uses NumPy when it is installed, plain Python when it is not."""\n'
            "import math\n"
            "import random\n"
            "import sys\n\n"
            "try:\n"
            "    import numpy as np  # type: ignore\n"
            "    HAS_NUMPY = True\n"
            "except ImportError:\n"
            "    np = None\n"
            "    HAS_NUMPY = False\n\n\n"
            "def estimate_pi(n: int, seed: int = 42) -> float:\n"
            "    if HAS_NUMPY and np is not None:\n"
            "        rng = np.random.default_rng(seed)\n"
            "        pts = rng.random((n, 2))\n"
            "        inside = int(np.count_nonzero(pts[:, 0] ** 2 + pts[:, 1] ** 2 <= 1.0))\n"
            "        return 4.0 * inside / max(1, n)\n"
            "    rng = random.Random(seed)\n"
            "    inside = 0\n"
            "    for _ in range(n):\n"
            "        x, y = rng.random(), rng.random()\n"
            "        if x * x + y * y <= 1.0:\n"
            "            inside += 1\n"
            "    return 4.0 * inside / max(1, n)\n\n\n"
            "def main() -> None:\n"
            "    n = 25_000\n"
            "    if not sys.stdin.isatty():\n"
            "        tokens = sys.stdin.read().split()\n"
            "        if tokens:\n"
            "            n = max(10, int(tokens[0]))\n"
            "    est = estimate_pi(n)\n"
            '    engine = "NumPy vectorised" if HAS_NUMPY else "Python stdlib (install numpy for vectorised speed)"\n'
            '    print(f"N={n}  pi≈{est:.6f}  |error|={abs(est - math.pi):.6f}  [{engine}]")\n\n\n'
            'if __name__ == "__main__":\n'
            "    main()\n"
        )
        c_mc = (
            "/* Finds pi with 25,000 random points. Change n to try more. */\n"
            "#include <math.h>\n"
            "#include <stdint.h>\n"
            "#include <stdio.h>\n\n"
            "static double next_u01(uint64_t *state) {\n"
            "    *state = (*state * 6364136223846793005ULL) + 1442695040888963407ULL;\n"
            "    return ((*state >> 11) * (1.0 / 9007199254740992.0));\n"
            "}\n\n"
            "int main(void) {\n"
            "    int n = 25000;\n"
            "    uint64_t rng = 42ULL;\n"
            "    int inside = 0;\n"
            "    for (int i = 0; i < n; ++i) {\n"
            "        double x = next_u01(&rng);\n"
            "        double y = next_u01(&rng);\n"
            "        if (x * x + y * y <= 1.0) ++inside;\n"
            "    }\n"
            "    double est = 4.0 * (double)inside / (double)n;\n"
            '    printf("N=%d  pi~=%.6f  |error|=%.6f  [C17 LCG]\\n", n, est, fabs(est - 3.141592653589793));\n'
            "    return 0;\n"
            "}\n"
        )
        mean, error = extras.EQUATIONS
        notes = (
            "## Slide 1\n"
            "# Finding $\\pi$ with random points\n\n"
            "A point $(X_i, Y_i)$ lands inside the quarter circle with probability $p = \\frac{\\pi}{4}$, so:\n\n"
            f"$${mean.final_latex}$${link_marker(mean.id)}\n\n"
            "### Try these\n\n"
            "Find any of them with **Search** (`Alt+Q`).\n\n"
            "- **Whiteboard** (`Alt+3`): the quarter circle is drawn. Add points to it.\n"
            "- **Math Ink**: write an equation by hand and have it typed for you.\n"
            "- **Equation**: build one with buttons, or use **Formula from a picture**.\n"
            "- **Equation history**: find both equations on this page again.\n"
            "- **Rehearsal and check**: go through the lesson once and see what needs fixing.\n"
            "- **Layout: Board and slides**: more room for writing.\n\n"
            "## Slide 2\n"
            "### How the error shrinks\n\n"
            f"$${error.final_latex}$${link_marker(error.id)}\n\n"
            "Ten times more accurate means a hundred times more points.\n"
        )
        store.write_text("src/monte_carlo_pi.py", py_mc)
        store.write_text("src/monte_carlo_pi.c", c_mc)
        store.write_text("notes/notes.md", notes)
        store.write_text(".pw/equations/history.jsonl", extras.equation_history())
        save_board(root / ".pw" / "whiteboard.json", _quarter_circle_whiteboard())
        cues = [
            Cue(id="cue_mc1", slide=1, kind=CueKind.WORKBENCH_MODE, mode="board", label="Draw the quarter circle"),
            Cue(id="cue_mc2", slide=2, kind=CueKind.RUN_FILE, file="src/monte_carlo_pi.py", label="Find π"),
        ]
        _mark_manifest_extra(root, {"is_sample": True, "sample_id": sample_id}, cues=cues)
        return root

    # binary_search_traced
    slides = [
        (
            "Binary search: throw away half",
            (
                "The list is sorted, so look in the middle first",
                "Too small? Keep the right half. Too big? Keep the left half",
                "Watch lo, mid and hi move in Execution Lens",
            ),
            "Run src/binary_search.py line by line. It pauses where the guess is made.",
        ),
        (
            "What will it print?",
            (
                "Read the program and choose an answer",
                "Talk to the person next to you, then choose again",
                "Run it and see",
            ),
            "Use Pause and predict. The question is ready to pick from this lesson.",
        ),
        (
            "Why bother?",
            (
                "Among 1,000,000 numbers, checking each one can take 1,000,000 looks",
                "Binary search needs 20 at most",
                "In C++, lo + (hi - lo) / 2 also avoids numbers that are too big",
            ),
            "Compare src/linear_scan.py, then start the class quiz.",
        ),
    ]
    root = _create_standalone_folder(
        parent_dir,
        info.folder_name,
        repo=repo,
        primary_file=info.primary_file,
        display_name=info.display_name,
        workspace_type=info.workspace_type,
        language=info.language,
        deck_slides=slides,
        deck_filename="Binary_Search_Traced.pptx",
        bullet_builds=True,
    )
    store = AtomicFileStore(root, backup_dir=".pw/backups")
    py_bs = (
        '"""Binary search. Run it line by line to watch lo, mid and hi move."""\n\n\n'
        "def binary_search(arr: list[int], target: int) -> int:\n"
        "    lo = 0\n"
        "    hi = len(arr) - 1\n"
        "    while lo <= hi:\n"
        "        mid = (lo + hi) // 2\n"
        "        guess = arr[mid]\n"
        "        if guess == target:\n"
        "            return mid\n"
        "        if guess < target:\n"
        "            lo = mid + 1\n"
        "        else:\n"
        "            hi = mid - 1\n"
        "    return -1\n\n\n"
        "def main() -> None:\n"
        "    primes = [2, 5, 11, 17, 23, 31, 47, 59, 71, 89]\n"
        "    idx = binary_search(primes, 47)\n"
        '    print(f"Found 47 at index {idx}")\n\n\n'
        'if __name__ == "__main__":\n'
        "    main()\n"
    )
    py_linear = (
        '"""Checks every number in turn. The status bar shows how its time grows."""\n\n\n'
        "def linear_search(arr: list[int], target: int) -> int:\n"
        "    for idx, value in enumerate(arr):\n"
        "        if value == target:\n"
        "            return idx\n"
        "    return -1\n\n\n"
        'if __name__ == "__main__":\n'
        "    print(linear_search([2, 5, 11, 17, 23, 31, 47], 47))\n"
    )
    cpp_bs = (
        "// The same search in C++\n"
        "#include <iostream>\n"
        "#include <vector>\n\n"
        "int binary_search_vec(const std::vector<int>& arr, int target) {\n"
        "    int lo = 0;\n"
        "    int hi = static_cast<int>(arr.size()) - 1;\n"
        "    while (lo <= hi) {\n"
        "        int mid = lo + (hi - lo) / 2;\n"
        "        if (arr[mid] == target) return mid;\n"
        "        if (arr[mid] < target) lo = mid + 1;\n"
        "        else hi = mid - 1;\n"
        "    }\n"
        "    return -1;\n"
        "}\n\n"
        "int main() {\n"
        "    std::vector<int> primes = {2, 5, 11, 17, 23, 31, 47, 59, 71, 89};\n"
        '    std::cout << "Found 47 at index " << binary_search_vec(primes, 47) << "\\n";\n'
        "    return 0;\n"
        "}\n"
    )
    ref_py = (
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
        "    return -1\n"
    )
    notes = (
        "## Slide 1\n"
        "# Binary search\n\n"
        "Choose **Run line by line**. **Execution Lens** shows `lo`, `mid` and `hi` as they change.\n\n"
        "### Try these\n\n"
        "Find any of them with **Search** (`Alt+Q`).\n\n"
        "- **Visualizer**: run `src/binary_search_picture.py` and watch the range shrink.\n"
        "- **Type the next line for me** (`Ctrl+Shift+Space`): the finished code types itself as you talk.\n"
        "- **Share with the class**: students join on their phones. Nothing goes on the internet.\n"
        "- **Start a poll** or **Class quiz**: three questions are ready in this lesson.\n"
        "- **Student work**: two example answers are waiting. One has a mistake in it.\n"
        "- **Use a phone as remote**: change slides while you walk around.\n"
        "- **Open course**: `course/course.json` puts the three samples in order.\n\n"
        "## Slide 2\n"
        "Choose **Pause and predict** and pick the first question. Let students answer, talk, and answer again before you run it.\n\n"
        "## Slide 3\n"
        "For 1,024 sorted numbers, binary search looks at 11 at most.\n"
    )
    store.write_text("src/binary_search.py", py_bs)
    store.write_text("src/linear_scan.py", py_linear)
    store.write_text("src/binary_search.cpp", cpp_bs)
    store.write_text("src/binary_search_picture.py", extras.BINARY_SEARCH_PICTURE)
    store.write_text("notes/notes.md", notes)
    _attach_ref_direct(root, "binary_search_ref.py", ref_py)
    extras.write_class_files(
        root, [(i.id, i.display_name, i.folder_name) for i in SAMPLE_PROJECTS],
        "src/binary_search.py", _line_of(py_bs, "if guess == target"),
    )
    at = _line_of(py_bs, "def binary_search")
    cues = [
        Cue(id="cue_bs1", slide=1, kind=CueKind.OPEN_FILE, file="src/binary_search.py", line_start=at, line_end=at + 12, label="Show the search"),
        Cue(id="cue_bs2", slide=2, kind=CueKind.RUN_FILE, file="src/binary_search.py", label="Run it and see"),
        Cue(id="cue_bs3", slide=3, kind=CueKind.OPEN_FILE, file="src/linear_scan.py", line_start=4, line_end=8, label="Show the slow way"),
    ]
    _mark_manifest_extra(root, {"is_sample": True, "sample_id": sample_id}, cues=cues)
    return root


def seed_samples_once(controller: "WorkspaceController", samples_dir: Path) -> list[Path]:
    """Seed the 3 official samples on first run. Never overwrites or re-creates deleted folders."""
    if bool(controller.settings.get("general.samples_seeded")):
        return []
    created: list[Path] = []
    samples_dir.mkdir(parents=True, exist_ok=True)
    # Seed in reverse so Sorting Showdown lands at the top of Recent Projects.
    for info in reversed(SAMPLE_PROJECTS):
        dest = samples_dir / info.folder_name
        if not dest.exists():
            root = _populate_sample(info.id, samples_dir, controller.projects._repo)
            created.append(root)
        else:
            root = dest
        if (root / JsonProjectRepository.MANIFEST_NAME).is_file():
            controller.recents.add(str(root), info.display_name)
    controller.settings.set("general.samples_seeded", True)
    return list(reversed(created))


def sample_entries(samples_dir: Path) -> list[RecentEntry]:
    """The three samples as Home lists them, also when their folders were deleted."""
    return [RecentEntry(str(samples_dir / info.folder_name), info.display_name, "") for info in SAMPLE_PROJECTS]


def restore_sample(controller: "WorkspaceController", path: Path) -> bool:
    """Make one deleted sample again. Nothing that exists is touched."""
    info = next((i for i in SAMPLE_PROJECTS if i.folder_name == path.name), None)
    if info is None or path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    _populate_sample(info.id, path.parent, controller.projects._repo)
    return True


def restore_missing_samples(controller: "WorkspaceController", samples_dir: Path) -> list[Path]:
    """Explicit 'Restore sample projects' action: restores ONLY missing samples without overwriting."""
    restored: list[Path] = []
    samples_dir.mkdir(parents=True, exist_ok=True)
    for info in reversed(SAMPLE_PROJECTS):
        dest = samples_dir / info.folder_name
        if not (dest / JsonProjectRepository.MANIFEST_NAME).is_file():
            if not dest.exists():
                root = _populate_sample(info.id, samples_dir, controller.projects._repo)
                restored.append(root)
                controller.recents.add(str(root), info.display_name)
        else:
            controller.recents.add(str(dest), info.display_name)
    controller.settings.set("general.samples_seeded", True)
    return list(reversed(restored))


def materialize_template(controller: "WorkspaceController", template_id: str) -> None:
    """Populate the currently active newly-created project with the chosen template's assets."""
    if template_id in ("", "blank") or controller.projects.root is None:
        return
    root = controller.projects.root
    store = AtomicFileStore(root, backup_dir=".pw/backups")

    if template_id == "live_coding":
        slides = [
            ("Welcome & Problem Statement", ("Goal of today's program", "Input / output contract"), "Set the stage."),
            ("Core Data Representation", ("Structs, arrays, and invariants", "Edge cases to watch"), "Sketch memory layout."),
            ("Step 1 — Skeleton & Input", ("Write main() and parse input", "Compile early with Ctrl+Shift+B"), "Live code main.c."),
            ("Step 2 — Core Algorithm", ("Implement the loop invariant", "Run and test on small cases"), "Run with Ctrl+F5."),
            ("Verification & Complexity", ("Check corner cases", "Analyse time & extra space"), "Inspect Big-O in status bar."),
            ("Recap & Next Lab", ("Key takeaway", "Practice exercise for this week"), "Summary."),
        ]
        deck = _write_deck(root / ".pw" / "_tpl_live.pptx", "Live Coding Lecture", slides, builds=True)
        controller.attach_presentation_file(deck, mode="copy")
        deck.unlink(missing_ok=True)
        main_c = (
            "#include <stdio.h>\n\n"
            "int solve_demo(const int *xs, int n) {\n"
            "    int total = 0;\n"
            "    for (int i = 0; i < n; ++i) {\n"
            "        total += xs[i];\n"
            "    }\n"
            "    return total;\n"
            "}\n\n"
            "int main(void) {\n"
            "    int sample[] = {3, 7, 2, 9, 5};\n"
            '    printf("Sum = %d\\n", solve_demo(sample, 5));\n'
            "    return 0;\n"
            "}\n"
        )
        store.write_text("src/main.c", main_c)
        notes = "\n\n".join(f"## Slide {i}\n- Teaching prompt for slide {i}: {slides[i - 1][0]}" for i in range(1, 7)) + "\n"
        store.write_text("notes/notes.md", notes)
        cues = [
            Cue(id="tpl_lc1", slide=3, kind=CueKind.OPEN_FILE, file="src/main.c", line_start=1, line_end=15, label="Open starter main.c"),
            Cue(id="tpl_lc2", slide=4, kind=CueKind.RUN_FILE, file="src/main.c", label="Run live demo"),
        ]
        if controller.projects.manifest is not None:
            controller.projects.manifest.cues = [c.to_dict() for c in cues]
            controller.projects._save_current_manifest()
        controller.open_file("src/main.c")

    elif template_id == "python_first":
        slides = [
            ("Python First Lesson", ("Functions, lists, and clean loops", "Type along, or let the app type the next line"), "Warm welcome."),
            ("Guided Exercise", ("Complete summarize_scores()", "Test with Ctrl+F5"), "Step through exercise."),
        ]
        deck = _write_deck(root / ".pw" / "_tpl_py.pptx", "Python First Lesson", slides, builds=True)
        controller.attach_presentation_file(deck, mode="copy")
        deck.unlink(missing_ok=True)
        starter = (
            '"""Python First Lesson — guided starter."""\n\n\n'
            "def summarize_scores(scores: list[int]) -> tuple[int, float]:\n"
            "    count = len(scores)\n"
            "    average = sum(scores) / max(1, count)\n"
            "    return count, average\n\n\n"
            'if __name__ == "__main__":\n'
            '    print(summarize_scores([78, 85, 92, 88]))\n'
        )
        ref = (
            "def summarize_scores(scores: list[int]) -> tuple[int, float]:\n"
            "    if not scores:\n"
            "        return 0, 0.0\n"
            "    total = sum(scores)\n"
            "    return len(scores), round(total / len(scores), 2)\n\n\n"
            'if __name__ == "__main__":\n'
            '    print(summarize_scores([78, 85, 92, 88]))\n'
        )
        store.write_text("src/main.py", starter)
        store.write_text("notes/notes.md", "## Slide 1\n- **Type the next line for me** (`Ctrl+Shift+Space`) types from `lesson_solution.py`.\n")
        ref_tmp = root / ".pw" / "lesson_solution.py"
        atomic_write_text(ref_tmp, ref)
        controller.attach_reference_file(ref_tmp, copy=True)
        ref_tmp.unlink(missing_ok=True)
        controller.open_file("src/main.py")

    elif template_id == "algorithm_race":
        slides = [
            ("Algorithm Race", ("Two implementations, identical stdin contract", "Measure medians & fit Big-O curves"), "Explain race rules."),
            ("How does the time grow?", ("Open Tools > Complexity", "Compare O(n²) vs O(n log n)"), "Run live study."),
        ]
        deck = _write_deck(root / ".pw" / "_tpl_race.pptx", "Algorithm Race", slides, builds=True)
        controller.attach_presentation_file(deck, mode="copy")
        deck.unlink(missing_ok=True)
        c_quad = (
            "#include <stdio.h>\n#include <stdlib.h>\n\n"
            "int main(void) {\n"
            "    int n = 8, fallback[] = {9, 4, 7, 2, 8, 1, 6, 3};\n"
            "    int *a = fallback;\n"
            "    int allocated = 0;\n"
            '    if (scanf("%d", &n) == 1 && n > 0) {\n'
            "        a = (int *)malloc((size_t)n * sizeof(int));\n"
            "        allocated = 1;\n"
            '        for (int i = 0; i < n; ++i) if (scanf("%d", &a[i]) != 1) a[i] = i;\n'
            "    }\n"
            "    for (int i = 0; i < n - 1; ++i)\n"
            "        for (int j = 0; j < n - 1 - i; ++j)\n"
            "            if (a[j] > a[j + 1]) { int t = a[j]; a[j] = a[j + 1]; a[j + 1] = t; }\n"
            '    printf("%d\\n", a[0]);\n'
            "    if (allocated) free(a);\n"
            "    return 0;\n"
            "}\n"
        )
        py_fast = (
            "import sys\n\n"
            "def main() -> None:\n"
            "    data = [9, 4, 7, 2, 8, 1, 6, 3]\n"
            "    if not sys.stdin.isatty():\n"
            "        toks = sys.stdin.read().split()\n"
            "        if toks:\n"
            "            n = int(toks[0])\n"
            "            data = [int(x) for x in toks[1 : 1 + n]] or [0]\n"
            "    data.sort()\n"
            "    print(data[0])\n\n"
            'if __name__ == "__main__":\n'
            "    main()\n"
        )
        readme = (
            "# Algorithm Race — Stdin Contract\n\n"
            "Both `src/main.c` ($O(n^2)$) and `src/fast_sort.py` ($O(n \\log n)$) accept:\n"
            "- Line 1: `N`\n- Line 2: `N` integers\n"
        )
        store.write_text("src/main.c", c_quad)
        store.write_text("src/fast_sort.py", py_fast)
        store.write_text("notes/notes.md", "## Slide 1\n\n" + readme)
        controller.open_file("src/main.c")
        controller.open_file("src/fast_sort.py", activate=False)

    elif template_id == "visualise_algo":
        slides = [
            ("Visualising Insertion Sort", ("Emit @viz array [...] lines to animate state", "Scrub frames in Visualizer"), "Demo @viz."),
        ]
        deck = _write_deck(root / ".pw" / "_tpl_viz.pptx", "Visualise an Algorithm", slides, builds=True)
        controller.attach_presentation_file(deck, mode="copy")
        deck.unlink(missing_ok=True)
        viz_py = (
            '"""Insertion sort instrumented with @viz lines for the ReplSlide Visualizer."""\n\n\n'
            "def insertion_sort(a: list[int]) -> list[int]:\n"
            '    print(f"@viz array {a}")\n'
            "    for i in range(1, len(a)):\n"
            "        key = a[i]\n"
            "        j = i - 1\n"
            "        while j >= 0 and a[j] > key:\n"
            "            a[j + 1] = a[j]\n"
            "            j -= 1\n"
            "        a[j + 1] = key\n"
            '        print(f"@viz array {a} mark={i}")\n'
            "    return a\n\n\n"
            'if __name__ == "__main__":\n'
            "    print(insertion_sort([29, 10, 14, 37, 13, 8]))\n"
        )
        store.write_text("src/main.py", viz_py)
        store.write_text(
            "notes/notes.md",
            "## Slide 1\n- Open **Tools > Visualizer** or **Execution Lens** and press `Ctrl+F5`.\n",
        )
        controller.open_file("src/main.py")

    elif template_id == "maths_chalk_talk":
        notes = (
            "# Maths Chalk Talk — Asymptotics & Summations\n\n"
            "### Gauss's Closed Form\n\n"
            "$$\\sum_{k=1}^{n} k = \\frac{n(n+1)}{2} = \\Theta(n^2)$$\n\n"
            "### Master Theorem Sketch\n\n"
            "For $T(n) = a\\,T(n/b) + f(n)$ with $a \\ge 1, b > 1$, compare $f(n)$ with $n^{\\log_b a}$.\n"
        )
        store.write_text("notes/notes.md", notes)
        save_board(root / ".pw" / "whiteboard.json", _chalk_talk_whiteboard())
        controller.settings.set("view.layout_preset", "chalk_talk")

    elif template_id == "lab_practical":
        slides = [
            ("Lab Practical — Instructions", ("Complete the TODOs in src/main.py", "Check output against expected_output.txt"), "Brief students."),
        ]
        deck = _write_deck(root / ".pw" / "_tpl_lab.pptx", "Lab Practical", slides, builds=True)
        controller.attach_presentation_file(deck, mode="copy")
        deck.unlink(missing_ok=True)
        todo_py = (
            '"""Lab Practical — Student Starter."""\n\n\n'
            "def count_vowels(text: str) -> int:\n"
            "    # TODO: count a, e, i, o, u (case-insensitive)\n"
            "    return sum(1 for ch in text.lower() if ch in 'aeiou')\n\n\n"
            'if __name__ == "__main__":\n'
            '    print(count_vowels("ReplSlide Classroom"))\n'
        )
        sol_py = (
            "def count_vowels(text: str) -> int:\n"
            "    vowels = frozenset('aeiou')\n"
            "    return sum(1 for ch in text.lower() if ch in vowels)\n\n\n"
            'if __name__ == "__main__":\n'
            '    print(count_vowels("ReplSlide Classroom"))\n'
        )
        store.write_text("src/main.py", todo_py)
        store.write_text("expected_output.txt", "6\n")
        store.write_text("notes/notes.md", "## Slide 1\n- Ready for **File > Export > Lesson pack**.\n")
        ref_tmp = root / ".pw" / "practical_solution.py"
        atomic_write_text(ref_tmp, sol_py)
        controller.attach_reference_file(ref_tmp, copy=True)
        ref_tmp.unlink(missing_ok=True)
        controller.open_file("src/main.py")

    elif template_id == "interactive_class":
        slides = [
            ("Join Live Session", ("Scan the QR code on the screen", "Follow notes and answer quick polls"), "Show Class Join Slide (Ctrl+Alt+J)."),
            ("Concept Check Poll #1", ("Which data structure gives O(1) average lookup?", "A) Sorted array  B) Hash table  C) Linked list"), "Start the poll from Classroom > Poll."),
            ("Discussion & Wrap-up", ("Review live class distribution", "Connect back to today's invariant"), "Discuss poll results."),
        ]
        deck = _write_deck(root / ".pw" / "_tpl_ic.pptx", "Interactive Class", slides, builds=True)
        controller.attach_presentation_file(deck, mode="copy")
        deck.unlink(missing_ok=True)
        notes = (
            "## Slide 1\n- Choose **Classroom > Share** and press `Ctrl+Alt+J`.\n\n"
            "## Slide 2\n- Choose **Classroom > Poll** and give the answers A, B and C.\n"
        )
        store.write_text("notes/notes.md", notes)

    elif template_id == "debugging_walkthrough":
        slides = [
            ("Debugging Walkthrough", ("Reproduce the off-by-one bug on boundary input", "Compare against fixed reference"), "Reproduce bug first."),
            ("Checkpoint & Fix", ("Restore 'Buggy baseline' checkpoint anytime", "Verify fix on first and last index"), "Fix loop bound."),
        ]
        deck = _write_deck(root / ".pw" / "_tpl_dbg.pptx", "Debugging Walkthrough", slides, builds=True)
        controller.attach_presentation_file(deck, mode="copy")
        deck.unlink(missing_ok=True)
        buggy_c = (
            "/* Off-by-one bug walkthrough: skips the last element (i < n - 1 instead of i < n). */\n"
            "#include <stdio.h>\n\n"
            "int find_max(const int *a, int n) {\n"
            "    int best = a[0];\n"
            "    for (int i = 1; i < n - 1; ++i) { /* BUG: misses a[n - 1] */\n"
            "        if (a[i] > best) best = a[i];\n"
            "    }\n"
            "    return best;\n"
            "}\n\n"
            "int main(void) {\n"
            "    int data[] = {12, 7, 19, 4, 25};\n"
            '    printf("Max = %d (expected 25)\\n", find_max(data, 5));\n'
            "    return 0;\n"
            "}\n"
        )
        fixed_c = buggy_c.replace("i < n - 1; ++i) { /* BUG: misses a[n - 1] */", "i < n; ++i) {")
        store.write_text("src/main.c", buggy_c)
        store.write_text("notes/notes.md", "## Slide 1\n- Run `Ctrl+F5` to see `Max = 19 (expected 25)`.\n- Compare with `fixed_search.c`.\n")
        ref_tmp = root / ".pw" / "fixed_search.c"
        atomic_write_text(ref_tmp, fixed_c)
        controller.attach_reference_file(ref_tmp, copy=True)
        ref_tmp.unlink(missing_ok=True)
        controller.open_file("src/main.c")
        controller.create_checkpoint("Buggy baseline (misses last element)")

    controller.invalidate_runnable_files()
