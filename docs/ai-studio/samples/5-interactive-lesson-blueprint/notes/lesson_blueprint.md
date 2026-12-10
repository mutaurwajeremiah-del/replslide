# Lesson blueprint: Binary search (40 min)

40 minutes, novice learners.

| Min | Phase | View | Uses | Teacher move | Predict | Check | Why this view |
|---|---|---|---|---|---|---|---|
| 0-3 | Anchor & Diagnostic Probe | slides | s1_title, s_question, s2_contrast, poll poll_1 | How many comparisons does searching 1,000,000 sorted items take if each probe halves the range? | - | Learner band classified; prior schema activated. | frames the question with one idea on screen |
| 3-9 | Impasse & Contrasting Cases | slides | s1_title, s_question, s2_contrast | Impasse & Contrasting Cases: isolate 1 axis per step | Predict before running: Binary search discards half the search space per comparison (~20 steps for 1,000,000 items). | Learner articulates why prior tool fails on Case B. | frames the question with one idea on screen |
| 9-16 | Notional Machine & Concrete Model | split | s2_contrast, s3_notional, src/binary_search.py/binary_search.py, src/binary_search.cpp/binary_search.cpp, whiteboards/ai_studio_diagram.board.json | Notional Machine & Concrete Model: isolate 1 axis per step | - | Learner hand-traces minimal engineered case. | keeps the model and the code side by side so references stay in view |
| 16-24 | Formalization (intuition first) | code_full | s4_code_compare, s5_chart_table, src/binary_search.py/binary_search.py, src/binary_search.cpp/binary_search.cpp | Formalization (intuition first): isolate 1 axis per step | Predict before running: Binary search discards half the search space per comparison (~20 steps for 1,000,000 items). | Learner predicts output on a 1-change variation. | running code shows the real output instead of describing it |
| 24-30 | Misconception Stress Test | poll | s6_poll, src/binary_search.py/binary_search.py, src/binary_search.cpp/binary_search.cpp, poll poll_1 | Misconception Stress Test: isolate 1 axis per step | - | >70% poll accuracy or counterexample diagnosed. | every learner commits to an answer, which shows what to teach next |
| 30-37 | Faded Practice Ladder | code_full | s4_code_compare, s5_chart_table, src/binary_search.py/binary_search.py, src/binary_search.cpp/binary_search.cpp | Faded Practice Ladder: isolate 1 axis per step | Predict the output before we run it. | Learner completes target rung with Feed Up/Back/Forward feedback. | running code shows the real output instead of describing it |
| 37-40 | Consolidation & Far Transfer | slides | s1_title, s_question, s2_contrast | Consolidation & Far Transfer: isolate 1 axis per step | - | Learner states invariant or solves surface-shifted transfer prompt. | frames the question with one idea on screen |

Visual: process flow: 'search' suggests it is a sequence of steps.
