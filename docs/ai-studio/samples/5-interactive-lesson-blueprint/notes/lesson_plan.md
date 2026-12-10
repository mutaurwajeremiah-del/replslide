# Binary search (40 min)

- **Audience:** First-year university students (novice)
- **Duration:** 40 min
- **Teaching approach:** intuition first

## Objectives

| Objective | Evidence the plan provides |
|---|---|
| **obj_1** Trace a minimal example of Binary search by hand and predict its result before running it. | checked: check in 'Anchor & Diagnostic Probe', check in 'Impasse & Contrasting Cases', check in 'Formalization (intuition first)' |
| **obj_2** Apply the formal definition of Binary search and explain why a common misconception fails on an edge case. | transfer task: far-transfer prompt |

## Prerequisites

- Basic programming: variables, conditionals, loops and functions
- Reading a short Python or C program

## Sequence

| Minutes | Block | View | Teacher does | Learners do | Check |
|---|---|---|---|---|---|
| 0-3 | Anchor & Diagnostic Probe | slides | How many comparisons does searching 1,000,000 sorted items take if each probe halves the range? | answer the poll | Learner band classified; prior schema activated. |
| 3-9 | Impasse & Contrasting Cases | slides | Impasse & Contrasting Cases: isolate 1 axis per step | Predict before running: Binary search discards half the search space per comparison (~20 steps for 1,000,000 items). | Learner articulates why prior tool fails on Case B. |
| 9-16 | Notional Machine & Concrete Model | split | Notional Machine & Concrete Model: isolate 1 axis per step | follow, trace, ask | Learner hand-traces minimal engineered case. |
| 16-24 | Formalization (intuition first) | code_full | Formalization (intuition first): isolate 1 axis per step | Predict before running: Binary search discards half the search space per comparison (~20 steps for 1,000,000 items). | Learner predicts output on a 1-change variation. |
| 24-30 | Misconception Stress Test | poll | Misconception Stress Test: isolate 1 axis per step | answer the poll | >70% poll accuracy or counterexample diagnosed. |
| 30-37 | Faded Practice Ladder | code_full | Faded Practice Ladder: isolate 1 axis per step | follow, trace, ask | Learner completes target rung with Feed Up/Back/Forward feedback. |
| 37-40 | Consolidation & Far Transfer | slides | Consolidation & Far Transfer: isolate 1 axis per step | follow, trace, ask | Learner states invariant or solves surface-shifted transfer prompt. |

Total: 40 of 40 minutes.

## Demonstrations and worked examples

**Subgoal-Labeled Worked Example: Binary search**

1. Subgoal 1 (Establish invariant): Target, if present, always lies in arr[lo..hi].
2. Subgoal 2 (Probe midpoint): Compute mid = lo + (hi - lo) // 2 without overflow.
3. Subgoal 3 (Shrink strictly): Update lo = mid + 1 or hi = mid - 1 so interval shrinks every step.
4. Subgoal 4 (Terminate): Return mid on match, or -1 when lo > hi.

Contrasting cases: Case A: Linear scan checks every element up to 1,000,000 steps regardless of order. | Case B: Binary search discards half the search space per comparison (~20 steps for 1,000,000 items).

Ask: Why must Step 4 verify the boundary or scaling condition before accepting the result?

## Practice and formative checks

- Rung 1 (predict trace): Trace a 4-line minimal example of Binary search and predict the exact output before running.
- Rung 2 (parsons 2d): Arrange the 5 scrambled steps/blocks for Binary search (omit the 1 misconception distractor).
- Rung 3 (faded completion): Complete the missing final subgoal step in the worked example of Binary search.
- Rung 4 (modify bughunt): Diagnose and fix the intentional boundary bug in the Binary search counterexample.
- Poll poll_1: In binary search, why do we write lo = mid + 1 instead of lo = mid when arr[mid] < target? (4 options)

## Recap

Monotonic ordering lets a single comparison eliminate half the remaining candidates, reducing linear scan to logarithmic work.

## Extension

Git bisect / binary search on monotonic answer space (minimum ship capacity): how do you verify monotonicity before applying mid-halving?
