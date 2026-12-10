"""Research-grounded pedagogical planner and pre-flight linter for ReplSlide AI Studio."""
from __future__ import annotations

from typing import Dict, List

from application.ai_studio.topics import SEARCH, SORTING, topic_family

from domain.ai_studio.models import (
    FormativeQuestion,
    IssueSeverity,
    LearnerBand,
    LearningObjective,
    LessonPlanSpec,
    LessonSegment,
    MisconceptionCheck,
    PollSpec,
    StudioSettings,
    ValidationIssue,
    WorkedExample,
)


def _phase_durations(total_min: int) -> List[int]:
    shares = [0.08, 0.14, 0.18, 0.20, 0.14, 0.18, 0.08]
    raw = [max(1, round(total_min * s)) for s in shares]
    diff = total_min - sum(raw)
    raw[3] = max(1, raw[3] + diff)
    return raw


_MATH_WORDS = ("eigen", "matrix", "matrices", "vector", "linear algebra", "calculus", "derivative", "integral", "probability",
               "statistic", "proof", "theorem", "equation", "polynomial", "geometry", "trigonometr", "limit")


def _prerequisites(topic: str) -> List[str]:
    """What the learner should already be able to do (mathematics vs programming topics)."""
    low = topic.lower()
    if any(w in low for w in _MATH_WORDS):
        return ["Introductory algebra: solving linear equations", "Vectors and matrix multiplication (for linear-algebra topics)"]
    return ["Basic programming: variables, conditionals, loops and functions", "Reading a short Python or C program"]


def _topic_profile(topic: str) -> Dict[str, object]:
    low = topic.lower()
    if "eigen" in low:
        return {
            "topic": "Eigenvalues & Eigenvectors",
            "anchor_q": "If matrix A scales x by 2 and y by 0.5, which vectors keep their exact direction?",
            "contrasting_a": "Arbitrary vector (1, 1) rotates off its original span under A = [[2, 1], [1, 2]].",
            "contrasting_b": "Special vector (1, 1) under A = [[2, 1], [1, 2]] lands on (3, 3) = 3*(1, 1): direction preserved!",
            "tiers": {
                "tier_1": "Most vectors twist when a linear map stretches space; eigenvectors are the rare directions that only scale.",
                "tier_2": "Track basis vectors on a static grid, then test A*v vs lambda*v to see collinearity.",
                "tier_3": "A*v = lambda*v (v != 0), solved via det(A - lambda*I) = 0 (characteristic polynomial).",
                "tier_4": "Numerical libraries compute eigenvalues via QR / Arnoldi iteration (not symbolic determinants, which are unstable for large n).",
            },
            "example_steps": [
                "Subgoal 1 (Form characteristic matrix): Write A - lambda*I for A = [[2, 1], [1, 2]].",
                "Subgoal 2 (Solve eigenvalues): det(A - lambda*I) = (2 - lambda)^2 - 1 = 0 => lambda = 3, 1.",
                "Subgoal 3 (Nullspace for eigenvectors): Solve (A - 3I)v = 0 => v1 = (1, 1); (A - I)v = 0 => v2 = (1, -1).",
                "Subgoal 4 (Verify): Check A*[1, 1]^T = [3, 3]^T = 3*[1, 1]^T.",
            ],
            "misconception": "Assuming v = 0 is a valid eigenvector or believing eigenvalues depend on basis choice.",
            "counterexample": "Try A*0 = lambda*0: every scalar lambda satisfies it, which would make every number an eigenvalue.",
            "poll_q": "For A = [[3, 0], [0, 3]], which non-zero vectors are eigenvectors?",
            "poll_opts": [
                "Every non-zero vector in R^2",
                "Only the standard basis vectors (1,0) and (0,1)",
                "No vectors, because off-diagonals are zero",
                "Only (3, 3)",
            ],
            "poll_tags": {
                "Every non-zero vector in R^2": "correct",
                "Only the standard basis vectors (1,0) and (0,1)": "confuses_diagonal_entries_with_unique_axes",
                "No vectors, because off-diagonals are zero": "misunderstands_identity_scaling",
                "Only (3, 3)": "equates_eigenvalue_with_coordinates",
            },
            "compression": "An eigenvector is a non-zero direction a linear map only stretches by its eigenvalue, exposing the map's invariant axes.",
            "transfer": "Google PageRank / Markov steady state: why is the stationary probability vector an eigenvector with lambda = 1?",
        }
    family = topic_family(topic)
    if family == SORTING:
        return {
            "topic": topic,
            "anchor_q": "Sorting 1,000 items: roughly how many comparisons does Bubble Sort need, and how many does a divide-and-conquer sort need?",
            "contrasting_a": "Bubble Sort swaps neighbours pass after pass: about n²/2 comparisons (~500,000 for 1,000 items).",
            "contrasting_b": "Merge Sort and Quick Sort split the list and sort the halves: about n log₂ n comparisons (~10,000 for 1,000 items).",
            "tiers": {
                "tier_1": "Like ordering a queue by height: swapping neighbours works, but splitting the queue into groups is far faster.",
                "tier_2": "Trace one Bubble Sort pass on [5, 2, 9, 1, 7], then one Quick Sort partition around the pivot 7.",
                "tier_3": "Bubble Sort is Θ(n²) comparisons in the worst case; Merge Sort is Θ(n log n); no comparison sort beats Ω(n log n).",
                "tier_4": "Quick Sort's worst case (bad pivots on sorted input), stability, extra memory for Merge Sort, and cache behaviour.",
            },
            "example_steps": [
                "Subgoal 1 (Compare neighbours): Bubble Sort compares a[i] and a[i+1] and swaps them when they are out of order.",
                "Subgoal 2 (Finish a pass): After one pass on [5, 2, 9, 1, 7] the largest value, 9, is in its final place: [2, 5, 1, 7, 9].",
                "Subgoal 3 (Partition): Quick Sort picks a pivot (7) and moves smaller values left of it: [5, 2, 1, 7, 9].",
                "Subgoal 4 (Recurse and count): Sort each side the same way, and count comparisons to see n² against n log n.",
            ],
            "misconception": "Thinking Quick Sort is always O(n log n), or that every sort needs about the same number of comparisons.",
            "counterexample": "Quick Sort with the last element as pivot on already-sorted [1, 2, 3, 4, 5] makes n(n-1)/2 = 10 comparisons, as many as Bubble Sort's worst case.",
            "poll_q": "After one full pass of Bubble Sort on [5, 2, 9, 1, 7], which element is certain to be in its final place?",
            "poll_opts": [
                "9, the largest value, at the end",
                "1, the smallest value, at the start",
                "5, because it was first",
                "None yet: nothing is final until the last pass",
            ],
            "poll_tags": {
                "9, the largest value, at the end": "correct",
                "1, the smallest value, at the start": "direction_confusion",
                "5, because it was first": "position_vs_value_confusion",
                "None yet: nothing is final until the last pass": "pass_invariant_missed",
            },
            "compression": "Swapping neighbours costs about n² comparisons; splitting the problem in half costs about n log n, and no comparison sort can do better.",
            "transfer": "A database sorting millions of rows that do not fit in memory: why does it use merge-based sorting rather than neighbour swaps?",
        }
    if family == SEARCH:
        return {
            "topic": topic,
            "anchor_q": "How many comparisons does searching 1,000,000 sorted items take if each probe halves the range?",
            "contrasting_a": "Linear scan checks every element up to 1,000,000 steps regardless of order.",
            "contrasting_b": "Binary search discards half the search space per comparison (~20 steps for 1,000,000 items).",
            "tiers": {
                "tier_1": "Like opening a dictionary in the middle and throwing away the half that cannot hold the word.",
                "tier_2": "Maintain closed/half-open invariant [lo, hi]; compare arr[mid] to target and shrink one boundary.",
                "tier_3": "Recurrence T(n) = T(n/2) + O(1) => Theta(log n) worst-case comparisons; Omega(log n) comparison lower bound.",
                "tier_4": "Watch for integer overflow in (lo + hi) // 2 in fixed-width C/C++ (use lo + (hi - lo) / 2) and cache locality vs. interpolation search.",
            },
            "example_steps": [
                "Subgoal 1 (Establish invariant): Target, if present, always lies in arr[lo..hi].",
                "Subgoal 2 (Probe midpoint): Compute mid = lo + (hi - lo) // 2 without overflow.",
                "Subgoal 3 (Shrink strictly): Update lo = mid + 1 or hi = mid - 1 so interval shrinks every step.",
                "Subgoal 4 (Terminate): Return mid on match, or -1 when lo > hi.",
            ],
            "misconception": "Thinking O(log n) still works on unsorted arrays, or setting lo = mid causing an infinite loop.",
            "counterexample": "Run binary search for 5 in [9, 2, 5, 7]: midpoint 2 < 5 discards the left, or unsorted [5, 1, 9] misses 5.",
            "poll_q": "In binary search, why do we write lo = mid + 1 instead of lo = mid when arr[mid] < target?",
            "poll_opts": [
                "To guarantee the interval strictly shrinks and avoid an infinite loop on 2 elements",
                "Because mid is always even",
                "To skip duplicate values automatically",
                "It makes the algorithm O(1)",
            ],
            "poll_tags": {
                "To guarantee the interval strictly shrinks and avoid an infinite loop on 2 elements": "correct",
                "Because mid is always even": "parity_confusion",
                "To skip duplicate values automatically": "duplicate_handling_confusion",
                "It makes the algorithm O(1)": "complexity_confusion",
            },
            "compression": "Monotonic ordering lets a single comparison eliminate half the remaining candidates, reducing linear scan to logarithmic work.",
            "transfer": "Git bisect / binary search on monotonic answer space (minimum ship capacity): how do you verify monotonicity before applying mid-halving?",
        }
    return {
        "topic": topic,
        "anchor_q": f"Predict what happens in a minimal 2-element example of {topic} before reading the formal rule.",
        "contrasting_a": f"Naive approach fails when scale or interaction increases in {topic}.",
        "contrasting_b": f"Core invariant of {topic} isolates the single changing relationship cleanly.",
        "tiers": {
            "tier_1": f"Intuitive physical/visual anchor explaining why {topic} exists.",
            "tier_2": f"Step-by-step notional machine trace of {topic} on a minimal concrete input.",
            "tier_3": f"Formal definition, invariants, and complexity/correctness conditions for {topic}.",
            "tier_4": f"Production edge cases, numerical/memory limits, and trade-offs for {topic}.",
        },
        "example_steps": [
            f"Subgoal 1 (Define state/inputs): Name exact inputs and invariant for {topic}.",
            "Subgoal 2 (Trace minimal step): Execute one controlled transition by hand.",
            "Subgoal 3 (Verify boundary): Test empty/zero/degenerate edge input.",
            "Subgoal 4 (Generalize): Confirm the invariant holds across arbitrary valid inputs.",
        ],
        "misconception": f"Over-generalizing surface syntax or toy assumptions in {topic} to edge cases.",
        "counterexample": f"Construct a minimal 2-case counterexample where naive assumptions about {topic} fail.",
        "poll_q": f"Which statement best captures the invariant that makes {topic} work?",
        "poll_opts": [
            "It preserves the structural invariant across every step",
            "It works only for a single hardcoded input size",
            "It skips validation on boundary cases",
            "It trades correctness for constant-time guesswork",
        ],
        "poll_tags": {
            "It preserves the structural invariant across every step": "correct",
            "It works only for a single hardcoded input size": "scale_misconception",
            "It skips validation on boundary cases": "boundary_neglect",
            "It trades correctness for constant-time guesswork": "heuristic_vs_invariant_confusion",
        },
        "compression": f"{topic} succeeds by maintaining an explicit invariant that reduces complex problem state into predictable steps.",
        "transfer": f"Apply the core invariant of {topic} to a new surface domain without changing its underlying structure.",
    }


def build_lesson_plan(
    topic: str,
    settings: StudioSettings,
    objectives: List[LearningObjective],
) -> LessonPlanSpec:
    """Build a 7-phase research-grounded lesson plan tailored to learner_band and teaching_mode."""
    prof = _topic_profile(topic)
    durs = _phase_durations(settings.duration_min)
    band = settings.learner_band
    mode = settings.teaching_mode

    # Adapt Tier 1 scaffolding for Expertise Reversal (R3)
    if band == LearnerBand.ADVANCED:
        p3_scaffold = "Direct Tier 3/4 formal model (novice analogies bypassed to prevent expertise reversal)."
        p3_removal = "N/A (starts at formal tier)."
        rungs = [4, 5]
    elif band == LearnerBand.INTERMEDIATE:
        p3_scaffold = "Brief Tier 1 anchor (30s) -> Tier 2 notional machine -> Tier 3 formalization."
        p3_removal = "Fade concrete numerical coordinates once symbolic pattern is verified."
        rungs = [3, 4, 5]
    else:
        p3_scaffold = "Full Tier 1 anchor + Tier 2 concrete notional machine + explicit temporary simplification."
        p3_removal = "Explicitly retire temporary toy simplification before Phase 6 independent practice."
        rungs = [1, 2, 3, 4]

    phase_titles = [
        ("p1_calibrate", "Anchor & Diagnostic Probe", "slides", ["slides", "poll"], "Learner band classified; prior schema activated."),
        ("p2_impasse", "Impasse & Contrasting Cases", "slides", ["slides"], "Learner articulates why prior tool fails on Case B."),
        ("p3_model", "Notional Machine & Concrete Model", "split", ["diagram", "whiteboard", "code"], "Learner hand-traces minimal engineered case."),
        ("p4_formalize", f"Formalization ({mode.value.replace('_', ' ')})", "code_full", ["code", "slides"], "Learner predicts output on a 1-change variation."),
        ("p5_misconception", "Misconception Stress Test", "poll", ["poll", "code"], ">70% poll accuracy or counterexample diagnosed."),
        ("p6_practice", "Faded Practice Ladder", "code_full", ["assessment", "code"], "Learner completes target rung with Feed Up/Back/Forward feedback."),
        ("p7_transfer", "Consolidation & Far Transfer", "slides", ["slides", "assessment"], "Learner states invariant or solves surface-shifted transfer prompt."),
    ]
    segments: List[LessonSegment] = []
    for (pid, title, vmode, mods, gate), dur in zip(phase_titles, durs):
        segments.append(
            LessonSegment(
                phase_id=pid,
                title=title,
                duration_min=dur,
                view_mode=vmode,
                modalities=mods,
                objective_ids=[o.id for o in objectives],
                instructor_moves=[str(prof["anchor_q"]) if pid == "p1_calibrate" else f"{title}: isolate 1 axis per step"],
                exit_gate=gate,
                prediction_prompt=(
                    f"Predict before running: {prof['contrasting_b']}" if pid in ("p2_impasse", "p4_formalize") else ""
                ),
                scaffold_note=p3_scaffold if pid == "p3_model" else "",
                scaffold_removal=p3_removal if pid == "p3_model" else "",
            )
        )

    tiers: Dict[str, str] = dict(prof["tiers"])  # type: ignore[arg-type]
    if band == LearnerBand.ADVANCED:
        tiers.pop("tier_1", None)

    worked = WorkedExample(
        id="we_1",
        title=f"Subgoal-Labeled Worked Example: {prof['topic']}",
        tier="tier_2" if band == LearnerBand.NOVICE else "tier_3",
        subgoals=["1. Define invariant", "2. Isolate transition", "3. Compute/Trace", "4. Verify boundary"],
        steps=list(prof["example_steps"]),  # type: ignore[arg-type]
        contrasting_case=f"Case A: {prof['contrasting_a']} | Case B: {prof['contrasting_b']}",
        self_explanation_prompt="Why must Step 4 verify the boundary or scaling condition before accepting the result?",
    )
    misc = MisconceptionCheck(
        id="mc_1",
        misconception=str(prof["misconception"]),
        category="conceptual",
        probe_prompt=str(prof["poll_q"]),
        counterexample=str(prof["counterexample"]),
        repair_explanation=str(prof["compression"]),
    )
    poll = PollSpec(
        id="poll_1",
        question=str(prof["poll_q"]),
        kind="predict",
        options=list(prof["poll_opts"]),  # type: ignore[arg-type]
        distractor_tags=dict(prof["poll_tags"]),  # type: ignore[arg-type]
        correct_option=str(list(prof["poll_opts"])[0]),  # type: ignore[index]
        learning_objective=objectives[-1].statement if objectives else str(prof["topic"]),
        explanation=str(prof["compression"]),
        mazur_branches={
            "lt_30": "Step back one abstraction tier and hand-trace the minimal 2-element example.",
            "30_to_70": "Prompt peer/self-explanation defending top choice against the leading distractor, then re-poll and debrief.",
            "gt_70": "Confirm quickly, refute the top minority distractor in 30 seconds, and advance.",
        },
    )

    rung_templates = {
        1: ("predict_trace", f"Trace a 4-line minimal example of {prof['topic']} and predict the exact output before running."),
        2: ("parsons_2d", f"Arrange the 5 scrambled steps/blocks for {prof['topic']} (omit the 1 misconception distractor)."),
        3: ("faded_completion", f"Complete the missing final subgoal step in the worked example of {prof['topic']}."),
        4: ("modify_bughunt", f"Diagnose and fix the intentional boundary bug in the {prof['topic']} counterexample."),
        5: ("far_transfer", str(prof["transfer"])),
    }
    exercises: List[FormativeQuestion] = []
    for r in rungs:
        kind, prompt_txt = rung_templates[r]
        exercises.append(
            FormativeQuestion(
                id=f"ex_r{r}",
                rung=r,
                kind=kind,
                prompt=prompt_txt,
                starter_or_blocks=list(prof["example_steps"]) if r == 2 else [],  # type: ignore[arg-type]
                answer=str(prof["compression"]),
                explanation=f"Targets Rung {r} ({kind}) with Feed Up / Feed Back / Feed Forward guidance.",
                rubric="2 pts: identifies invariant & repairs boundary; 1 pt: partial trace; 0 pts: exposure-only guess.",
            )
        )

    return LessonPlanSpec(
        title=f"{prof['topic']} ({settings.duration_min} min)",
        topic=str(prof["topic"]),
        audience=settings.audience,
        learner_band=band,
        teaching_mode=mode,
        duration_min=settings.duration_min,
        objectives=objectives,
        prerequisites=_prerequisites(topic),
        segments=segments,
        tier_explanations=tiers,
        worked_examples=[worked],
        misconceptions=[misc],
        exercises=exercises,
        polls=[poll],
        instructor_notes=f"Calibrated for {band.value} learners using {mode.value} mode. Enforce prediction pauses before live execution.",
        student_explanation="\n\n".join(f"### {k.upper()}\n{v}" for k, v in tiers.items()),
        structural_compression=str(prof["compression"]),
        far_transfer_prompt=str(prof["transfer"]),
    )


def lint_pedagogy(plan: LessonPlanSpec) -> List[ValidationIssue]:
    """Audit a LessonPlanSpec against ReplSlide research guardrails."""
    issues: List[ValidationIssue] = []
    if not plan.objectives:
        issues.append(ValidationIssue("PED_NO_OBJECTIVES", "Lesson plan lacks learning objectives.", IssueSeverity.ERROR))
    if not plan.segments:
        issues.append(ValidationIssue("PED_NO_SEGMENTS", "Lesson plan has no timed segments.", IssueSeverity.ERROR))
    for seg in plan.segments:
        if seg.duration_min > 12 and "poll" not in seg.modalities and not seg.prediction_prompt:
            issues.append(
                ValidationIssue(
                    "PED_MONOLOGUE_RISK",
                    f"Segment '{seg.title}' ({seg.duration_min}m) exceeds active checkpoint pacing without a poll or prediction pause.",
                    IssueSeverity.WARNING,
                    seg.phase_id,
                )
            )
        if seg.scaffold_note and not seg.scaffold_removal:
            issues.append(
                ValidationIssue(
                    "PED_UNFADED_SCAFFOLD",
                    f"Segment '{seg.title}' introduces a scaffold without a removal/breakdown rule.",
                    IssueSeverity.ERROR,
                    seg.phase_id,
                )
            )
    for poll in plan.polls:
        for opt in poll.options:
            if opt.lower() in ("all of the above", "none of the above"):
                issues.append(
                    ValidationIssue("PED_FILLER_DISTRACTOR", f"Poll '{poll.id}' uses banned filler option '{opt}'.", IssueSeverity.ERROR, poll.id)
                )
            if opt not in poll.distractor_tags:
                issues.append(
                    ValidationIssue("PED_UNTAGGED_DISTRACTOR", f"Poll option '{opt}' lacks a target_misconception tag.", IssueSeverity.WARNING, poll.id)
                )
    if plan.learner_band == LearnerBand.ADVANCED and any(e.rung == 2 for e in plan.exercises):
        issues.append(
            ValidationIssue(
                "PED_EXPERTISE_REVERSAL",
                "Advanced learner track includes a 1D/2D Parsons puzzle (expertise reversal risk).",
                IssueSeverity.WARNING,
            )
        )
    if not plan.structural_compression.strip():
        issues.append(ValidationIssue("PED_MISSING_COMPRESSION", "Missing closing structural compression.", IssueSeverity.WARNING))
    return issues
