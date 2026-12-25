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

from contracts.commands import ProjectSpec
from core.atomicio import atomic_write_text
from core.recents import RecentEntry
from domain.cues import Cue, CueKind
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
        subtitle="C + Python sorting implementations, slide builds, @viz output, cues, and benchmark setup.",
        workspace_type="code_and_presentation",
        language="c",
        primary_file="src/main.c",
    ),
    SampleProjectInfo(
        id="monte_carlo_pi",
        folder_name="Monte_Carlo_Pi",
        display_name="Monte Carlo π",
        subtitle="Python + C π estimator, LaTeX Markdown notes, unit-circle whiteboard, and N scaling benchmark.",
        workspace_type="code_and_presentation",
        language="python",
        primary_file="src/monte_carlo_pi.py",
    ),
    SampleProjectInfo(
        id="binary_search_traced",
        folder_name="Binary_Search_Traced",
        display_name="Binary Search, Traced",
        subtitle="Python + C++ binary search for Execution Lens, static Big-O examples, Pace-Along reference, and poll cues.",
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
        subtitle="Guided Python exercises with Pace-Along reference.",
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
        subtitle="LaTeX equations, whiteboard sketch, Chalk Talk split.",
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
        subtitle="Starter TODOs, expected output, and Lesson Pack reference.",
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
        subtitle="Poll slides, QR join notes, and Classroom Share cues.",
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
    doc.items.append(TextItem(id="txt1", text="Unit Quarter-Circle: Area = π / 4", pos=(84.0, 22.0), size=16.0, color="text"))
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
                "Sorting Showdown — O(n²) vs O(n log n)",
                (
                    "Compare C Bubble Sort against Python Timsort on identical inputs",
                    "Step through @viz bar animations and inspect live medians",
                    "Use Spotlight (Ctrl+Shift+L) to focus attention on loop bounds",
                ),
                "Introduce the two implementations and today's empirical benchmark.",
            ),
            (
                "Bubble Sort Loop Invariant",
                (
                    "Inner loop bubbles the largest remaining value to n - 1 - i",
                    "Without an early-exit flag, even sorted input costs n(n-1)/2 comparisons",
                    "Check Problems to compare src/main.c with references/sort_ref.c",
                ),
                "Open src/main.c and highlight lines 10-19.",
            ),
            (
                "Stdin Format for Benchmarks & Complexity Studio",
                (
                    "Line 1: N (count of integers); Line 2: N space-separated integers",
                    "When run interactively with no piped stdin, runs a built-in 8-item @viz demo",
                    "Open Tools -> Empirical Complexity Studio to plot runtime vs N",
                ),
                "Run Tools -> Benchmark or Complexity Studio straight away.",
            ),
            (
                "Takeaways: Constants vs Asymptotics",
                (
                    "Compiled C wins at tiny N due to lower interpreter overhead",
                    "O(n log n) overtakes O(n²) decisively once N crosses a few hundred",
                    "Empirical curves illustrate scaling — mathematical proof establishes Big-O",
                ),
                "Wrap up with the crossover point on the projector.",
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
            " * Stdin format (when piped by Benchmark / Complexity Studio):\n"
            " *   N on line 1, followed by N integers.\n"
            " * Interactive Run (Ctrl+F5): sorts built-in demo data and emits @viz frames.\n"
            " */\n"
            "#include <stdio.h>\n"
            "#include <stdlib.h>\n\n"
            "static void swap_int(int *a, int *b) {\n"
            "    int tmp = *a;\n"
            "    *a = *b;\n"
            "    *b = tmp;\n"
            "}\n\n"
            "void sort_array(int *arr, int n) {\n"
            "    for (int i = 0; i < n - 1; ++i) {\n"
            "        for (int j = 0; j < n - 1 - i; ++j) {\n"
            "            if (arr[j] > arr[j + 1]) {\n"
            "                swap_int(&arr[j], &arr[j + 1]);\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "}\n\n"
            "static void emit_viz(const int *arr, int n) {\n"
            '    printf("@viz array [");\n'
            "    for (int i = 0; i < n; ++i) {\n"
            '        printf("%d%s", arr[i], (i + 1 == n) ? "]\\n" : ",");\n'
            "    }\n"
            "}\n\n"
            "int main(void) {\n"
            "    int demo[] = {42, 17, 8, 99, 23, 4, 15, 16};\n"
            "    int n = (int)(sizeof(demo) / sizeof(demo[0]));\n"
            "    emit_viz(demo, n);\n"
            "    sort_array(demo, n);\n"
            "    emit_viz(demo, n);\n"
            "    for (int i = 0; i < n; ++i) {\n"
            '        printf("%d%s", demo[i], (i + 1 == n) ? "\\n" : " ");\n'
            "    }\n"
            "    return 0;\n"
            "}\n"
        )
        c_bench = (
            "/* Quadratic Bubble Sort reading 'N then N values' from stdin for Complexity Studio. */\n"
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
            '"""Sorting Showdown (Python): works interactively with @viz AND with piped N+values stdin."""\n'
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
            "void sort_array(int *arr, int n) {\n"
            "    for (int i = 0; i < n - 1; ++i) {\n"
            "        bool swapped = false;\n"
            "        for (int j = 0; j < n - 1 - i; ++j) {\n"
            "            if (arr[j] > arr[j + 1]) {\n"
            "                swap_int(&arr[j], &arr[j + 1]);\n"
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
            "- Press `Ctrl+F5` to run `src/main.c` and watch `@viz` bars animate.\n"
            "- Compare `src/bubble_bench.c` ($O(n^2)$) vs `src/sort_demo.py` ($O(n \\log n)$) in **Complexity Studio**.\n\n"
            "## Slide 2\n"
            "- Open **Problems** (`Ctrl+J`) to inspect the reference difference (`swapped` early-exit flag).\n\n"
            "## Slide 3\n"
            "- Stdin format: `N` on line 1, followed by `N` space-separated integers.\n\n"
            "## Slide 4\n"
            "- Discuss constant-factor advantage in C vs asymptotic $O(n \\log n)$ advantage in Python.\n"
        )
        store.write_text("src/main.c", c_code)
        store.write_text("src/bubble_bench.c", c_bench)
        store.write_text("src/sort_demo.py", py_sort)
        store.write_text("notes/notes.md", notes)
        _attach_ref_direct(root, "sort_ref.c", ref_c)
        cues = [
            Cue(id="cue_s2", slide=2, kind=CueKind.OPEN_FILE, file="src/main.c", line_start=15, line_end=24, label="Focus Bubble Sort loop"),
            Cue(id="cue_s3", slide=3, kind=CueKind.OPEN_FILE, file="src/sort_demo.py", line_start=5, line_end=18, label="Show stdin benchmark reader"),
        ]
        _mark_manifest_extra(root, {"is_sample": True, "sample_id": sample_id}, cues=cues)
        return root

    if sample_id == "monte_carlo_pi":
        slides = [
            (
                "Estimating π by Monte Carlo Sampling",
                (
                    "Sample N uniform points (x, y) in the unit square [0, 1] × [0, 1]",
                    "Count M points falling inside the unit quarter-circle x² + y² ≤ 1",
                    "Estimate π ≈ 4 · (M / N) with standard error shrinking as 1 / √N",
                ),
                "Switch to Notes or Whiteboard to sketch the quarter-circle ratio.",
            ),
            (
                "Convergence Rate & Runtime Scaling",
                (
                    "Each 10× extra digit of accuracy requires 100× more samples N",
                    "Compare vectorised NumPy / Python against compiled C17",
                    "Run Empirical Complexity Studio with 'Just N' input format",
                ),
                "Run src/monte_carlo_pi.py then compare with src/monte_carlo_pi.c.",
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
            '"""Monte Carlo π estimator — uses NumPy when installed, stdlib random otherwise."""\n'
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
            "/* Monte Carlo pi estimator in C17 (reads optional N from stdin, defaults to 25000). */\n"
            "#include <math.h>\n"
            "#include <stdint.h>\n"
            "#include <stdio.h>\n\n"
            "static double next_u01(uint64_t *state) {\n"
            "    *state = (*state * 6364136223846793005ULL) + 1442695040888963407ULL;\n"
            "    return ((*state >> 11) * (1.0 / 9007199254740992.0));\n"
            "}\n\n"
            "int main(void) {\n"
            "    int n = 25000;\n"
            "    /* When piped 'Just N', read N; otherwise run immediately with 25,000 samples. */\n"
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
        notes = (
            "## Slide 1\n"
            "# Monte Carlo Estimation of $\\pi$\n\n"
            "Draw $N$ independent points $(X_i, Y_i) \\sim \\mathrm{Uniform}([0,1]^2)$. "
            "The probability of landing in the quarter-disk is $p = \\frac{\\pi}{4}$, yielding:\n\n"
            "$$\\hat{\\pi}_N = \\frac{4}{N} \\sum_{i=1}^{N} \\mathbf{1}\\{X_i^2 + Y_i^2 \\le 1\\}$$\n\n"
            "## Slide 2\n"
            "### Standard Error Scaling\n\n"
            "$$\\mathrm{SE}(\\hat{\\pi}_N) = 4 \\sqrt{\\frac{p(1-p)}{N}} = \\mathcal{O}(N^{-1/2})$$\n\n"
            "- Switch to **Whiteboard** (`Alt+3`) to inspect and annotate the unit quarter-circle diagram.\n"
        )
        store.write_text("src/monte_carlo_pi.py", py_mc)
        store.write_text("src/monte_carlo_pi.c", c_mc)
        store.write_text("notes/notes.md", notes)
        save_board(root / ".pw" / "whiteboard.json", _quarter_circle_whiteboard())
        _mark_manifest_extra(root, {"is_sample": True, "sample_id": sample_id})
        return root

    # binary_search_traced
    slides = [
        (
            "Binary Search — Halving the Search Space",
            (
                "Maintain the invariant: if target exists, it lies in arr[lo .. hi]",
                "Each comparison discards half of the remaining candidates: O(log n)",
                "Trace lo, mid, and hi step-by-step in Execution Lens",
            ),
            "Trace src/binary_search.py with Execution Lens.",
        ),
        (
            "O(log n) vs O(n) Linear Scan & Live Class Poll",
            (
                "At N = 1,000,000, linear scan takes up to 1,000,000 steps; binary search takes ≤ 20",
                "Check the status bar static Big-O indicator on both Python files",
                "Open Classroom Share to run the mid-calculation overflow poll",
            ),
            "Ask students why lo + (hi - lo) // 2 avoids fixed-width integer overflow in C++.",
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
        '"""Binary Search, Traced — step through lo, mid, hi in Execution Lens."""\n\n\n'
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
        '"""O(n) linear scan comparison file for the static Big-O estimator."""\n\n\n'
        "def linear_search(arr: list[int], target: int) -> int:\n"
        "    for idx, value in enumerate(arr):\n"
        "        if value == target:\n"
        "            return idx\n"
        "    return -1\n\n\n"
        'if __name__ == "__main__":\n'
        "    print(linear_search([2, 5, 11, 17, 23, 31, 47], 47))\n"
    )
    cpp_bs = (
        "// C++17 Binary Search implementation\n"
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
        "# Binary Search, Traced\n\n"
        "- Open **Tools → Execution Lens** (`Trace with Execution Lens`) to watch `lo`, `mid`, `hi` update.\n"
        "- Try **Pace-Along** (`Ctrl+Shift+Space`) backed by `references/binary_search_ref.py`.\n\n"
        "## Slide 2\n"
        "### Classroom Share Quick Poll\n\n"
        "- **Question**: For $N = 1024$ sorted items, what is the maximum number of comparisons?\n"
        "  - A) 10   B) 11   C) 512   D) 1024\n"
    )
    store.write_text("src/binary_search.py", py_bs)
    store.write_text("src/linear_scan.py", py_linear)
    store.write_text("src/binary_search.cpp", cpp_bs)
    store.write_text("notes/notes.md", notes)
    _attach_ref_direct(root, "binary_search_ref.py", ref_py)
    cues = [
        Cue(id="cue_bs1", slide=1, kind=CueKind.OPEN_FILE, file="src/binary_search.py", line_start=4, line_end=17, label="Open binary_search.py"),
        Cue(id="cue_bs2", slide=2, kind=CueKind.OPEN_FILE, file="src/linear_scan.py", line_start=1, line_end=9, label="Compare O(n) linear scan"),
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
            ("Python First Lesson", ("Functions, lists, and clean loops", "Type along or use Pace-Along"), "Warm welcome."),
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
        store.write_text("notes/notes.md", "## Slide 1\n- Use **Pace-Along** (`Ctrl+Shift+Space`) to type from `lesson_solution.py`.\n")
        ref_tmp = root / ".pw" / "lesson_solution.py"
        atomic_write_text(ref_tmp, ref)
        controller.attach_reference_file(ref_tmp, copy=True)
        ref_tmp.unlink(missing_ok=True)
        controller.open_file("src/main.py")

    elif template_id == "algorithm_race":
        slides = [
            ("Algorithm Race", ("Two implementations, identical stdin contract", "Measure medians & fit Big-O curves"), "Explain race rules."),
            ("Empirical Complexity", ("Open Tools -> Empirical Complexity Studio", "Compare O(n²) vs O(n log n)"), "Run live study."),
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
            "## Slide 1\n- Open **Tools → Visualizer** or **Execution Lens** and press `Ctrl+F5`.\n",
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
        store.write_text("notes/notes.md", "## Slide 1\n- Ready for **File → Export → Student Lesson Pack…**.\n")
        ref_tmp = root / ".pw" / "practical_solution.py"
        atomic_write_text(ref_tmp, sol_py)
        controller.attach_reference_file(ref_tmp, copy=True)
        ref_tmp.unlink(missing_ok=True)
        controller.open_file("src/main.py")

    elif template_id == "interactive_class":
        slides = [
            ("Join Live Session", ("Scan the Classroom Share QR code on screen", "Follow notes and answer quick polls"), "Show Class Join Slide (Ctrl+Alt+J)."),
            ("Concept Check Poll #1", ("Which data structure gives O(1) average lookup?", "A) Sorted array  B) Hash table  C) Linked list"), "Launch the poll from Classroom -> Poll."),
            ("Discussion & Wrap-up", ("Review live class distribution", "Connect back to today's invariant"), "Discuss poll results."),
        ]
        deck = _write_deck(root / ".pw" / "_tpl_ic.pptx", "Interactive Class", slides, builds=True)
        controller.attach_presentation_file(deck, mode="copy")
        deck.unlink(missing_ok=True)
        notes = (
            "## Slide 1\n- Start **Classroom Share** (`Classroom → Share`) and press `Ctrl+Alt+J`.\n\n"
            "## Slide 2\n- Launch **Start Poll…** with options A/B/C.\n"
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
