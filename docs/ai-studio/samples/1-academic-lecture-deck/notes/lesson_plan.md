# Eigenvalues & Eigenvectors (50 min)

- **Audience:** First-year university students (intermediate)
- **Duration:** 50 min
- **Teaching approach:** intuition first

## Objectives

| Objective | Evidence the plan provides |
|---|---|
| **obj_1** Trace a minimal example of Eigenvalues by hand and predict its result before running it. | checked: check in 'Anchor & Diagnostic Probe', check in 'Impasse & Contrasting Cases', check in 'Formalization (intuition first)' |
| **obj_2** Apply the formal definition of Eigenvalues and explain why a common misconception fails on an edge case. | transfer task: exercise ex_r5 (rung 5), far-transfer prompt |

## Prerequisites

- Introductory algebra: solving linear equations
- Vectors and matrix multiplication (for linear-algebra topics)

## Sequence

| Minutes | Block | View | Teacher does | Learners do | Check |
|---|---|---|---|---|---|
| 0-4 | Anchor & Diagnostic Probe | slides | If matrix A scales x by 2 and y by 0.5, which vectors keep their exact direction? | answer the poll | Learner band classified; prior schema activated. |
| 4-11 | Impasse & Contrasting Cases | slides | Impasse & Contrasting Cases: isolate 1 axis per step | Predict before running: Special vector (1, 1) under A = [[2, 1], [1, 2]] lands on (3, 3) = 3*(1, 1): direction preserved! | Learner articulates why prior tool fails on Case B. |
| 11-20 | Notional Machine & Concrete Model | split | Notional Machine & Concrete Model: isolate 1 axis per step | follow, trace, ask | Learner hand-traces minimal engineered case. |
| 20-30 | Formalization (intuition first) | code_full | Formalization (intuition first): isolate 1 axis per step | Predict before running: Special vector (1, 1) under A = [[2, 1], [1, 2]] lands on (3, 3) = 3*(1, 1): direction preserved! | Learner predicts output on a 1-change variation. |
| 30-37 | Misconception Stress Test | poll | Misconception Stress Test: isolate 1 axis per step | answer the poll | >70% poll accuracy or counterexample diagnosed. |
| 37-46 | Faded Practice Ladder | code_full | Faded Practice Ladder: isolate 1 axis per step | follow, trace, ask | Learner completes target rung with Feed Up/Back/Forward feedback. |
| 46-50 | Consolidation & Far Transfer | slides | Consolidation & Far Transfer: isolate 1 axis per step | follow, trace, ask | Learner states invariant or solves surface-shifted transfer prompt. |

Total: 50 of 50 minutes.

## Demonstrations and worked examples

**Subgoal-Labeled Worked Example: Eigenvalues & Eigenvectors**

1. Subgoal 1 (Form characteristic matrix): Write A - lambda*I for A = [[2, 1], [1, 2]].
2. Subgoal 2 (Solve eigenvalues): det(A - lambda*I) = (2 - lambda)^2 - 1 = 0 => lambda = 3, 1.
3. Subgoal 3 (Nullspace for eigenvectors): Solve (A - 3I)v = 0 => v1 = (1, 1); (A - I)v = 0 => v2 = (1, -1).
4. Subgoal 4 (Verify): Check A*[1, 1]^T = [3, 3]^T = 3*[1, 1]^T.

Contrasting cases: Case A: Arbitrary vector (1, 1) rotates off its original span under A = [[2, 1], [1, 2]]. | Case B: Special vector (1, 1) under A = [[2, 1], [1, 2]] lands on (3, 3) = 3*(1, 1): direction preserved!

Ask: Why must Step 4 verify the boundary or scaling condition before accepting the result?

## Practice and formative checks

- Rung 3 (faded completion): Complete the missing final subgoal step in the worked example of Eigenvalues & Eigenvectors.
- Rung 4 (modify bughunt): Diagnose and fix the intentional boundary bug in the Eigenvalues & Eigenvectors counterexample.
- Rung 5 (far transfer): Google PageRank / Markov steady state: why is the stationary probability vector an eigenvector with lambda = 1?
- Poll poll_1: For A = [[3, 0], [0, 3]], which non-zero vectors are eigenvectors? (4 options)

## Recap

An eigenvector is a non-zero direction a linear map only stretches by its eigenvalue, exposing the map's invariant axes.

## Extension

Google PageRank / Markov steady state: why is the stationary probability vector an eigenvector with lambda = 1?
