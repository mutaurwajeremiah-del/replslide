# Binary search (50 min)

- **Topic:** Binary search
- **Audience:** First-year university students (`novice`)
- **Teaching Mode:** `intuition_first`
- **Duration:** 50 min

## Learning Objectives

- **obj_1**: Trace a minimal example of Binary search by hand and predict its result before running it. _(Evidence: level_2_trace)_
- **obj_2**: Apply the formal definition of Binary search and explain why a common misconception fails on an edge case. _(Evidence: level_3_diagnosis_transfer)_

## Lesson Plan & Slide Cues

## Slide 1 — Anchor & Diagnostic Probe (4 min)
- View Mode: `slides` | Modalities: slides, poll
- Exit Gate: Learner band classified; prior schema activated.

## Slide 2 — Impasse & Contrasting Cases (7 min)
- View Mode: `slides` | Modalities: slides
- Exit Gate: Learner articulates why prior tool fails on Case B.
- Prediction Pause: Predict before running: Binary search discards half the search space per comparison (~20 steps for 1,000,000 items).

## Slide 3 — Notional Machine & Concrete Model (9 min)
- View Mode: `split` | Modalities: diagram, whiteboard, code
- Exit Gate: Learner hand-traces minimal engineered case.
- Scaffold: Full Tier 1 anchor + Tier 2 concrete notional machine + explicit temporary simplification. (Removal: Explicitly retire temporary toy simplification before Phase 6 independent practice.)

## Slide 4 — Formalization (intuition first) (10 min)
- View Mode: `code_full` | Modalities: code, slides
- Exit Gate: Learner predicts output on a 1-change variation.
- Prediction Pause: Predict before running: Binary search discards half the search space per comparison (~20 steps for 1,000,000 items).

## Slide 5 — Misconception Stress Test (7 min)
- View Mode: `poll` | Modalities: poll, code
- Exit Gate: >70% poll accuracy or counterexample diagnosed.

## Slide 6 — Faded Practice Ladder (9 min)
- View Mode: `code_full` | Modalities: assessment, code
- Exit Gate: Learner completes target rung with Feed Up/Back/Forward feedback.

## Slide 7 — Consolidation & Far Transfer (4 min)
- View Mode: `slides` | Modalities: slides, assessment
- Exit Gate: Learner states invariant or solves surface-shifted transfer prompt.

## Worked Example: Subgoal-Labeled Worked Example: Binary search
- Contrasting Cases: Case A: Linear scan checks every element up to 1,000,000 steps regardless of order. | Case B: Binary search discards half the search space per comparison (~20 steps for 1,000,000 items).

1. Subgoal 1 (Establish invariant): Target, if present, always lies in arr[lo..hi].
1. Subgoal 2 (Probe midpoint): Compute mid = lo + (hi - lo) // 2 without overflow.
1. Subgoal 3 (Shrink strictly): Update lo = mid + 1 or hi = mid - 1 so interval shrinks every step.
1. Subgoal 4 (Terminate): Return mid on match, or -1 when lo > hi.

- Self-Explanation Prompt: Why must Step 4 verify the boundary or scaling condition before accepting the result?

## Practice Exercises & Answer Key

### Rung 1: predict_trace
- Prompt: Trace a 4-line minimal example of Binary search and predict the exact output before running.
- Answer / Invariant: Monotonic ordering lets a single comparison eliminate half the remaining candidates, reducing linear scan to logarithmic work.
- Rubric: 2 pts: identifies invariant & repairs boundary; 1 pt: partial trace; 0 pts: exposure-only guess.

### Rung 2: parsons_2d
- Prompt: Arrange the 5 scrambled steps/blocks for Binary search (omit the 1 misconception distractor).
- Answer / Invariant: Monotonic ordering lets a single comparison eliminate half the remaining candidates, reducing linear scan to logarithmic work.
- Rubric: 2 pts: identifies invariant & repairs boundary; 1 pt: partial trace; 0 pts: exposure-only guess.

### Rung 3: faded_completion
- Prompt: Complete the missing final subgoal step in the worked example of Binary search.
- Answer / Invariant: Monotonic ordering lets a single comparison eliminate half the remaining candidates, reducing linear scan to logarithmic work.
- Rubric: 2 pts: identifies invariant & repairs boundary; 1 pt: partial trace; 0 pts: exposure-only guess.

### Rung 4: modify_bughunt
- Prompt: Diagnose and fix the intentional boundary bug in the Binary search counterexample.
- Answer / Invariant: Monotonic ordering lets a single comparison eliminate half the remaining candidates, reducing linear scan to logarithmic work.
- Rubric: 2 pts: identifies invariant & repairs boundary; 1 pt: partial trace; 0 pts: exposure-only guess.

## References & Attribution

- [L1] Peer Instruction: Ten years of experience and results (Crouch, C. H. & Mazur, E. (American Journal of Physics 69, 970), 2001) https://doi.org/10.1119/1.1374249 — Bibliographic metadata only; no text reproduced. _(not independently verified: check before citing)_
- [L2] A time for telling (Schwartz, D. L. & Bransford, J. D. (Cognition and Instruction 16(4)), 1998) https://doi.org/10.1207/s1532690xci1604_4 — Bibliographic metadata only; no text reproduced. _(not independently verified: check before citing)_
- [L3] Test-enhanced learning: Taking memory tests improves long-term retention (Roediger, H. L. & Karpicke, J. D. (Psychological Science 17(3)), 2006) https://doi.org/10.1111/j.1467-9280.2006.01693.x — Bibliographic metadata only; no text reproduced. _(not independently verified: check before citing)_
- [L4] Cognitive architecture and instructional design (Sweller, J., van Merrienboer, J. J. G. & Paas, F. G. W. C. (Educational Psychology Review 10(3)), 1998) https://doi.org/10.1023/A:1022193728205 — Bibliographic metadata only; no text reproduced. _(not independently verified: check before citing)_
- [L5] Learning from examples: Instructional principles from the worked examples research (Atkinson, R. K., Derry, S. J., Renkl, A. & Wortham, D. (Review of Educational Research 70(2)), 2000) https://doi.org/10.3102/00346543070002181 — Bibliographic metadata only; no text reproduced. _(not independently verified: check before citing)_

## Closing Structural Compression

Monotonic ordering lets a single comparison eliminate half the remaining candidates, reducing linear scan to logarithmic work.

## Far-Transfer Prompt

Git bisect / binary search on monotonic answer space (minimum ship capacity): how do you verify monotonicity before applying mid-halving?
