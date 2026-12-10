# Lesson blueprint: Eigenvalues & Eigenvectors (50 min)

50 minutes, intermediate learners.

| Min | Phase | View | Uses | Teacher move | Predict | Check | Why this view |
|---|---|---|---|---|---|---|---|
| 0-4 | Anchor & Diagnostic Probe | slides | s1_title, s_question, s2_contrast, poll poll_1 | If matrix A scales x by 2 and y by 0.5, which vectors keep their exact direction? | - | Learner band classified; prior schema activated. | frames the question with one idea on screen |
| 4-11 | Impasse & Contrasting Cases | slides | s1_title, s_question, s2_contrast | Impasse & Contrasting Cases: isolate 1 axis per step | Predict before running: Special vector (1, 1) under A = [[2, 1], [1, 2]] lands on (3, 3) = 3*(1, 1): direction preserved! | Learner articulates why prior tool fails on Case B. | frames the question with one idea on screen |
| 11-20 | Notional Machine & Concrete Model | split | s2_contrast, s3_notional, src/power_iteration.py/power_iteration.py, src/power_iteration.cpp/power_iteration.cpp, whiteboards/ai_studio_diagram.board.json | Notional Machine & Concrete Model: isolate 1 axis per step | - | Learner hand-traces minimal engineered case. | keeps the model and the code side by side so references stay in view |
| 20-30 | Formalization (intuition first) | code_full | s4_code_compare, s5_chart_table, src/power_iteration.py/power_iteration.py, src/power_iteration.cpp/power_iteration.cpp | Formalization (intuition first): isolate 1 axis per step | Predict before running: Special vector (1, 1) under A = [[2, 1], [1, 2]] lands on (3, 3) = 3*(1, 1): direction preserved! | Learner predicts output on a 1-change variation. | running code shows the real output instead of describing it |
| 30-37 | Misconception Stress Test | poll | s6_poll, src/power_iteration.py/power_iteration.py, src/power_iteration.cpp/power_iteration.cpp, poll poll_1 | Misconception Stress Test: isolate 1 axis per step | - | >70% poll accuracy or counterexample diagnosed. | every learner commits to an answer, which shows what to teach next |
| 37-46 | Faded Practice Ladder | code_full | s4_code_compare, s5_chart_table, src/power_iteration.py/power_iteration.py, src/power_iteration.cpp/power_iteration.cpp | Faded Practice Ladder: isolate 1 axis per step | Predict the output before we run it. | Learner completes target rung with Feed Up/Back/Forward feedback. | running code shows the real output instead of describing it |
| 46-50 | Consolidation & Far Transfer | slides | s1_title, s_question, s2_contrast | Consolidation & Far Transfer: isolate 1 axis per step | - | Learner states invariant or solves surface-shifted transfer prompt. | frames the question with one idea on screen |

Visual: geometric construction: 'eigen' suggests it has a geometric meaning.
