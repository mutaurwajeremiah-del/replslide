# Recursion (50 min)

- **Audience:** First-year university students (novice)
- **Duration:** 50 min
- **Teaching approach:** intuition first

## Objectives

| Objective | Evidence the plan provides |
|---|---|
| **obj_1** Trace a minimal example of Recursion by hand and predict its result before running it. | checked: check in 'Anchor & Diagnostic Probe', check in 'Impasse & Contrasting Cases', check in 'Formalization (intuition first)' |
| **obj_2** Apply the formal definition of Recursion and explain why a common misconception fails on an edge case. | transfer task: far-transfer prompt |

## Prerequisites

- Basic programming: variables, conditionals, loops and functions
- Reading a short Python or C program

## Sequence

| Minutes | Block | View | Teacher does | Learners do | Check |
|---|---|---|---|---|---|
| 0-4 | Anchor & Diagnostic Probe | slides | Predict what happens in a minimal 2-element example of Recursion before reading the formal rule. | answer the poll | Learner band classified; prior schema activated. |
| 4-11 | Impasse & Contrasting Cases | slides | Impasse & Contrasting Cases: isolate 1 axis per step | Predict before running: Core invariant of Recursion isolates the single changing relationship cleanly. | Learner articulates why prior tool fails on Case B. |
| 11-20 | Notional Machine & Concrete Model | split | Notional Machine & Concrete Model: isolate 1 axis per step | follow, trace, ask | Learner hand-traces minimal engineered case. |
| 20-30 | Formalization (intuition first) | code_full | Formalization (intuition first): isolate 1 axis per step | Predict before running: Core invariant of Recursion isolates the single changing relationship cleanly. | Learner predicts output on a 1-change variation. |
| 30-37 | Misconception Stress Test | poll | Misconception Stress Test: isolate 1 axis per step | answer the poll | >70% poll accuracy or counterexample diagnosed. |
| 37-46 | Faded Practice Ladder | code_full | Faded Practice Ladder: isolate 1 axis per step | follow, trace, ask | Learner completes target rung with Feed Up/Back/Forward feedback. |
| 46-50 | Consolidation & Far Transfer | slides | Consolidation & Far Transfer: isolate 1 axis per step | follow, trace, ask | Learner states invariant or solves surface-shifted transfer prompt. |

Total: 50 of 50 minutes.

## Demonstrations and worked examples

**Subgoal-Labeled Worked Example: Recursion**

1. Subgoal 1 (Define state/inputs): Name exact inputs and invariant for Recursion.
2. Subgoal 2 (Trace minimal step): Execute one controlled transition by hand.
3. Subgoal 3 (Verify boundary): Test empty/zero/degenerate edge input.
4. Subgoal 4 (Generalize): Confirm the invariant holds across arbitrary valid inputs.

Contrasting cases: Case A: Naive approach fails when scale or interaction increases in Recursion. | Case B: Core invariant of Recursion isolates the single changing relationship cleanly.

Ask: Why must Step 4 verify the boundary or scaling condition before accepting the result?

## Practice and formative checks

- Rung 1 (predict trace): Trace a 4-line minimal example of Recursion and predict the exact output before running.
- Rung 2 (parsons 2d): Arrange the 5 scrambled steps/blocks for Recursion (omit the 1 misconception distractor).
- Rung 3 (faded completion): Complete the missing final subgoal step in the worked example of Recursion.
- Rung 4 (modify bughunt): Diagnose and fix the intentional boundary bug in the Recursion counterexample.
- Poll poll_1: Which statement best captures the invariant that makes Recursion work? (4 options)

## Recap

Recursion succeeds by maintaining an explicit invariant that reduces complex problem state into predictable steps.

## Extension

Apply the core invariant of Recursion to a new surface domain without changing its underlying structure.
