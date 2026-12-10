# Eigenvalues & Eigenvectors (50 min)

- **Topic:** Eigenvalues & Eigenvectors
- **Audience:** First-year university students (`intermediate`)
- **Teaching Mode:** `intuition_first`
- **Duration:** 50 min

## Learning Objectives

- **obj_1**: Trace a minimal example of Eigenvalues by hand and predict its result before running it. _(Evidence: level_2_trace)_
- **obj_2**: Apply the formal definition of Eigenvalues and explain why a common misconception fails on an edge case. _(Evidence: level_3_diagnosis_transfer)_

## Lesson Plan & Slide Cues

## Slide 1 — Anchor & Diagnostic Probe (4 min)
- View Mode: `slides` | Modalities: slides, poll
- Exit Gate: Learner band classified; prior schema activated.

## Slide 2 — Impasse & Contrasting Cases (7 min)
- View Mode: `slides` | Modalities: slides
- Exit Gate: Learner articulates why prior tool fails on Case B.
- Prediction Pause: Predict before running: Special vector (1, 1) under A = [[2, 1], [1, 2]] lands on (3, 3) = 3*(1, 1): direction preserved!

## Slide 3 — Notional Machine & Concrete Model (9 min)
- View Mode: `split` | Modalities: diagram, whiteboard, code
- Exit Gate: Learner hand-traces minimal engineered case.
- Scaffold: Brief Tier 1 anchor (30s) -> Tier 2 notional machine -> Tier 3 formalization. (Removal: Fade concrete numerical coordinates once symbolic pattern is verified.)

## Slide 4 — Formalization (intuition first) (10 min)
- View Mode: `code_full` | Modalities: code, slides
- Exit Gate: Learner predicts output on a 1-change variation.
- Prediction Pause: Predict before running: Special vector (1, 1) under A = [[2, 1], [1, 2]] lands on (3, 3) = 3*(1, 1): direction preserved!

## Slide 5 — Misconception Stress Test (7 min)
- View Mode: `poll` | Modalities: poll, code
- Exit Gate: >70% poll accuracy or counterexample diagnosed.

## Slide 6 — Faded Practice Ladder (9 min)
- View Mode: `code_full` | Modalities: assessment, code
- Exit Gate: Learner completes target rung with Feed Up/Back/Forward feedback.

## Slide 7 — Consolidation & Far Transfer (4 min)
- View Mode: `slides` | Modalities: slides, assessment
- Exit Gate: Learner states invariant or solves surface-shifted transfer prompt.

## Worked Example: Subgoal-Labeled Worked Example: Eigenvalues & Eigenvectors
- Contrasting Cases: Case A: Arbitrary vector (1, 1) rotates off its original span under A = [[2, 1], [1, 2]]. | Case B: Special vector (1, 1) under A = [[2, 1], [1, 2]] lands on (3, 3) = 3*(1, 1): direction preserved!

1. Subgoal 1 (Form characteristic matrix): Write A - lambda*I for A = [[2, 1], [1, 2]].
1. Subgoal 2 (Solve eigenvalues): det(A - lambda*I) = (2 - lambda)^2 - 1 = 0 => lambda = 3, 1.
1. Subgoal 3 (Nullspace for eigenvectors): Solve (A - 3I)v = 0 => v1 = (1, 1); (A - I)v = 0 => v2 = (1, -1).
1. Subgoal 4 (Verify): Check A*[1, 1]^T = [3, 3]^T = 3*[1, 1]^T.

- Self-Explanation Prompt: Why must Step 4 verify the boundary or scaling condition before accepting the result?

## Practice Exercises & Answer Key

### Rung 3: faded_completion
- Prompt: Complete the missing final subgoal step in the worked example of Eigenvalues & Eigenvectors.
- Answer / Invariant: An eigenvector is a non-zero direction a linear map only stretches by its eigenvalue, exposing the map's invariant axes.
- Rubric: 2 pts: identifies invariant & repairs boundary; 1 pt: partial trace; 0 pts: exposure-only guess.

### Rung 4: modify_bughunt
- Prompt: Diagnose and fix the intentional boundary bug in the Eigenvalues & Eigenvectors counterexample.
- Answer / Invariant: An eigenvector is a non-zero direction a linear map only stretches by its eigenvalue, exposing the map's invariant axes.
- Rubric: 2 pts: identifies invariant & repairs boundary; 1 pt: partial trace; 0 pts: exposure-only guess.

### Rung 5: far_transfer
- Prompt: Google PageRank / Markov steady state: why is the stationary probability vector an eigenvector with lambda = 1?
- Answer / Invariant: An eigenvector is a non-zero direction a linear map only stretches by its eigenvalue, exposing the map's invariant axes.
- Rubric: 2 pts: identifies invariant & repairs boundary; 1 pt: partial trace; 0 pts: exposure-only guess.

## References & Attribution

- [L1] Peer Instruction: Ten years of experience and results (Crouch, C. H. & Mazur, E. (American Journal of Physics 69, 970), 2001) https://doi.org/10.1119/1.1374249 — Bibliographic metadata only; no text reproduced. _(not independently verified: check before citing)_
- [L2] A time for telling (Schwartz, D. L. & Bransford, J. D. (Cognition and Instruction 16(4)), 1998) https://doi.org/10.1207/s1532690xci1604_4 — Bibliographic metadata only; no text reproduced. _(not independently verified: check before citing)_
- [L3] Test-enhanced learning: Taking memory tests improves long-term retention (Roediger, H. L. & Karpicke, J. D. (Psychological Science 17(3)), 2006) https://doi.org/10.1111/j.1467-9280.2006.01693.x — Bibliographic metadata only; no text reproduced. _(not independently verified: check before citing)_
- [L4] Cognitive architecture and instructional design (Sweller, J., van Merrienboer, J. J. G. & Paas, F. G. W. C. (Educational Psychology Review 10(3)), 1998) https://doi.org/10.1023/A:1022193728205 — Bibliographic metadata only; no text reproduced. _(not independently verified: check before citing)_
- [L5] Learning from examples: Instructional principles from the worked examples research (Atkinson, R. K., Derry, S. J., Renkl, A. & Wortham, D. (Review of Educational Research 70(2)), 2000) https://doi.org/10.3102/00346543070002181 — Bibliographic metadata only; no text reproduced. _(not independently verified: check before citing)_

## Closing Structural Compression

An eigenvector is a non-zero direction a linear map only stretches by its eigenvalue, exposing the map's invariant axes.

## Far-Transfer Prompt

Google PageRank / Markov steady state: why is the stationary probability vector an eigenvector with lambda = 1?
