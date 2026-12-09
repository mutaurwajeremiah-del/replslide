> **Provenance.** Supplied by the project owner on 2026-12-09 as part of the AI Studio spec bundle
> (`New folder.zip`). It was generated outside this repository and is kept here as reference
> material only. Its statements, including any claim that a source or video was "verified",
> are the original author's and have **not** been independently re-checked for this build.
> Nothing in the app reads this file at run time.

# ReplSlide Teaching Design Principles: Modality Orchestration for an AI Teacher

## 1. Core Architectural Premise

ReplSlide integrates presentation slides, live executable code, side-by-side split views, structured diagrams, freehand whiteboard/ink annotations, interactive polls, formative checks, and short video references inside a single workspace.

The central danger of multi-modal educational software is **modality bloat**: activating slides, live code, ink annotations, chat, and polls simultaneously shatters attention and spikes extraneous cognitive load (Mayer's *Split-Attention*, *Redundancy*, and *Coherence* principles, `R17`).

**Governing Principle**: Every modality switch in ReplSlide must be treated as a **deliberate cognitive-load allocation decision**. Each modality is justified *only* when it reduces intrinsic load, enforces spatial/temporal contiguity, triggers conceptual conflict, or compels active retrieval that a simpler modality cannot achieve.

---

## 2. Eight-Modality Orchestration Matrix

| Modality | When It Genuinely Improves Learning | When It Adds Extraneous Load (Anti-Pattern) | Hard Quantitative Budget | Mandatory Pairing Rule |
| :--- | :--- | :--- | :--- | :--- |
| **1. Presentation Slides** | Framing the lesson arc (advance organizer), contrasting 2 cases side by side, stating one formal definition/invariant, or delivering the closing structural compression (`M16`). | Dumping >40 words of prose, static 30+ line code listings, or reading bullets verbatim while speaking (`R17` Redundancy). | **Max 30–40 words** of prose per slide; **1 core idea** per slide; max 1 diagram OR 1 short snippet (`<= 12` lines). | Pair with concise spoken/chat narration that *adds* meaning rather than repeating slide text verbatim. |
| **2. Live Coding (Executable REPL / Editor)** | Building algorithms incrementally (`mario.c`, `micrograd`, `V2, V9`), inducing controlled failure (`s == t`, `b = a + a`, `V4, V9`), and inspecting live runtime internals (`H.data`, `V15`; `+` in Lisp, `V13`). | Typing boilerplate from scratch when syntax isn't the lesson goal; editing >10 lines silently without running; debugging an unrelated environment error in front of novices (`R34`). | **3–8 new lines** per runnable increment; **<= 25 visible lines** in focus window; execute at least once every **90–120 seconds**. | Always precede non-trivial execution with a **Pre-Execution Prediction Pause (`M8`)**; keep stdout/terminal visible in the same viewport. |
| **3. Code Comparisons (Red/Green Diffs & Contrasting Pairs)** | Isolating a single structural bug fix (`swap.c` pass-by-value vs. pointers, `V4`), contrasting syntax paradigms (Scratch $\to$ C, `V2`; `(define a ...)` vs. `(define (d) ...)`, `V13`), or refactoring correctness $\to$ design (`V1`). | Comparing two huge files with 15+ unrelated changes; showing diffs without highlighting the exact changing tokens. | **Max 2 panes**; **<= 15 lines per pane**; highlight **1–3 changed tokens/lines** with consistent semantic color (e.g., red = broken/old, green = fixed/new). | Always state *which single variable/invariant* differs across the two panes (`R28`). |
| **4. Structured Diagrams (Memory Grids, Trees, Graphs, Grids)** | Exposing invisible notional machines (`R14`): stack/heap frames (`V4`), recursion trees (`V5`), transforming basis grids (`V8`), hash buckets (`V12, V15`). | Static over-labeled diagrams dropped all at once; decorative stock icons or clip art (`R17` Coherence). | **Max 7–9 nodes/cells** on initial reveal; progressive build synchronized with narration; labels placed **directly on** nodes/edges (Spatial Contiguity). | Preserve a **static reference frame (`M10`)** during transformations; fade concrete hex/index clutter once the structural pattern is grasped (`V12`). |
| **5. Whiteboard / Freehand Ink Overlay** | Step-by-step mathematical derivations (`V6, V14`), hand-tracing loops/recursion (`V9, V11, V13`), circling/pointing at live code lines during explanation, and sketching spontaneous Q&A counterexamples. | Leaving stale ink scribbles over new slides; writing long prose sentences by hand; drawing complex 3D/dense graphs where a structured diagram is cleaner (`V6`). | **Clear or fade ink** on every major topic transition; reserve ink for **<= 3 active visual highlights** (arrows, circles, trace tables) at any moment. | Use ink **on top of** a slide or in Split View beside live code to bind verbal references directly to visual tokens (`R17`). |
| **6. Interactive Polls (ConcepTests)** | Breaking passive watching every 6–10 minutes; forcing universal commitment before a failure demo or conceptual pivot (`R10, R11, R37`). | Asking trivial recall/definition checks; writing throwaway distractors that don't map to real misconceptions; skipping the post-poll debrief (`R37`). | **1 question, 3–4 options** (1 correct + 2–3 misconception-mapped distractors); **45–90 seconds** response window. | Enforce **Mazur's 30%–70% branching rule** automatically upon poll close (see Section 4). |
| **7. Formative Assessments (PRIMM / Parsons / Faded Tasks)** | Converting exposure into verified mastery: trace tables, 2D Parsons puzzles with 1–2 distractors, backward-faded completion, and bug-hunts (`R6, R25, R31, R32`). | Assigning blank-editor synthesis to novices immediately after a lecture; giving unscaffolded multi-concept exams mid-lesson. | **1–5 minutes** per micro-task; **5–8 blocks** for Parsons problems (`R32`); **1–2 targeted distractors** max. | Match rung to learner's calibrated band (Novice/Intermediate/Advanced) and deliver **Feed Up / Feed Back / Feed Forward** (`R21`). |
| **8. Short Video References** | Showing physical phenomena, hardware demonstrations (oscilloscope/shift registers, `V10, V11`), or continuous geometric animations (Manim morphs, `V7, V8`) that static slides cannot convey cleanly. | Embedding 15–60 minute lectures passively inside a lesson (outsourcing teaching and inducing fluency illusions, `R4`). | **30–120 seconds** tightly timestamped clip (`?t=` start/end); **max 1 clip** per 20-minute lesson block. | Always bracket with a **pre-clip focus question** ("Watch where $\hat{\jmath}$ lands...") and a **post-clip retrieval check**. |

---

## 3. View-Mode Choreography and Anti-Split-Attention Rules

ReplSlide supports distinct viewport layouts (*Slides*, *Split View*, *Code Full*, plus *Whiteboard/Ink* and *Poll/Check* overlays). An AI teacher must choreograph view transitions intentionally rather than bouncing chaotically or crowding everything on screen at once.

### View-Mode Routing Table

| Pedagogical Moment | Recommended ReplSlide View Mode | Left / Primary Pane | Right / Secondary Pane | Anti-Split-Attention Constraint |
| :--- | :--- | :--- | :--- | :--- |
| **Advance Organizer / Contrasting Cases / Closing Compression** | **Slides** (full focus) | Single crisp slide (1–2 contrasting cases or 1 core visual) | *(Hidden)* | Zero code editor visible while framing the high-level question. |
| **Notional Machine Mapping (Code $\leftrightarrow$ Memory/Math)** | **Split View** | Structured diagram or Whiteboard trace table (stack frames, recursion tree, memory grid) | Live executable code (`<= 20` lines) + compact output console | Use synchronized color/ink cues linking the active code line to the active diagram cell; update **one** pane per step so eyes never chase simultaneous motion. |
| **Code Refactoring or Bug Diff** | **Split View** (Code Comparison) | Broken / naive version (red highlight on 1–3 lines) | Fixed / refactored version (green highlight on 1–3 lines) | Keep identical line alignment across panes so learners spot the minimal structural delta immediately. |
| **Focused Live Coding, Debugging, or REPL Introspection** | **Code Full** | Editor + interactive terminal/REPL output | *(Slides hidden; optional transient ink highlight)* | Keep terminal output visible inline/below code so learners never switch tabs to see results. |
| **Conceptual Poll or Parsons / Trace Check** | **Interactive Overlay / Split** | Minimal problem stem + relevant snippet/diagram | Poll options or Parsons drag-and-drop / trace table | Freeze background animations and hide unrelated notes during active retrieval. |

### Five Spatial & Temporal Contiguity Rules
1. **No Simultaneous Dual-Pane Updates**: Never mutate the code editor *and* redraw the diagram in the same instant. Update Pane A $\to$ narrate $\to$ update Pane B $\to$ link explicitly.
2. **Ink Lifecycle Hygiene**: Treat whiteboard ink as ephemeral. Clear transient arrows/circles before moving to the next slide or code block; promote durable state into a clean diagram.
3. **Scroll-Free Focus Window**: During live coding, keep the active function completely visible without vertical scrolling (`<= 25` lines). Collapse or hide boilerplate (`#include`, test harnesses) until scheduled scaffold removal (`M4`).
4. **Visible Execution Output**: Never run code off-screen and verbally summarize the output. Learners must see the exact compiler error, printed value, or REPL inspection (`V4, V15`) to trigger authentic conceptual change (`R13`).
5. **Transition Signaling**: Before every view-mode switch, announce *why* the view is changing in one clause ("Let's open Split View to trace what `main`'s stack frame actually holds when `swap` runs").

---

## 4. Deterministic Pedagogical State Machine for an AI Teacher

To prevent an AI teacher from defaulting into endless monologue, ReplSlide skills should orchestrate lessons via an explicit state machine:

```text
[S0: CALIBRATE]
   |-- Diagnostic Probe (1-2 items, Slides/Poll)
   |-- Set learner_band in {NOVICE, INTERMEDIATE, ADVANCED}
   v
[S1: IMPASSE_CONTRAST] (Slides / Short Live Demo)
   |-- Present Contrasting Pair (old tool succeeds vs. fails)
   |-- Require learner prediction or tension identification
   v
[S2: BUILD_NOTIONAL_MACHINE] (Split View: Diagram/Whiteboard + Minimal Example)
   |-- If NOVICE: Tier 1 anchor -> Tier 2 notional machine -> explicit temp scaffold
   |-- If INTERMEDIATE/ADVANCED: Direct Tier 2/3 notional machine
   |-- Hand-trace 1 minimal arithmetic-engineered case
   v
[S3: INCREMENTAL_FORMALIZE] (Split View or Code Full)
   |-- Subgoal-labeled live coding / derivation (3-8 lines per step)
   |-- Mandatory Pre-Execution Prediction Pause before running
   |-- Negative-transfer inoculation if symbol/term collides with prior schema
   v
[S4: MISCONCEPTION_POLL] (Poll Overlay + Minimal Counterexample)
   |-- Run minimal counterexample prediction poll
   |-- Branch on accuracy (or 1-on-1 learner response):
       |-- < 30% (or wrong + flawed model) --> [S4a: RETEACH_LOWER_TIER] (drop 1 tier, simpler trace) -> re-poll
       |-- 30-70% (or partial/uncertain)   --> [S4b: SELF_EXPLAIN_PEER] (defend vs. top distractor) -> re-poll -> [S4c: DEBRIEF]
       |-- > 70% (or correct + valid why)  --> [S4c: DEBRIEF] (30s address top distractor) -> [S5]
   v
[S5: FADED_PRACTICE] (Code Full / Interactive Check)
   |-- NOVICE: Rung 1 (Trace) -> Rung 2 (Parsons) -> Rung 3 (Faded Completion)
   |-- INTERMEDIATE: Rung 3 (Faded Completion) -> Rung 4 (Modify / Bug-Hunt)
   |-- ADVANCED: Rung 4 (Adversarial Bug-Hunt) -> Rung 5 (Synthesis)
   |-- On error: Classify (Syntactic / Conceptual / Strategic) -> Feed Up/Back/Forward hint
   v
[S6: TRANSFER_CLOSE] (Slides + Final Check)
   |-- Single-sentence structural compression
   |-- 1 surface-shifted far-transfer / interleaved check
   |-- Toy-to-production bridge + next-lesson open hook
```

### Live-Demo Failure Recovery Sub-Protocol (When Unplanned Code/Runtime Errors Occur)
If a live demonstration hits an unexpected compiler or runtime error:
1. **Pause and Classify (5 seconds)**: Is the error *pedagogically relevant* to the current concept (e.g., forgetting `zero_grad()`, `V9`; off-by-one bound) or *purely incidental* (e.g., typo, missing import, environment hiccup)?
2. **If Pedagogically Relevant**: Freeze the screen, ask learners to diagnose the exact error message (30 seconds), fix it live, and log the invariant learned.
3. **If Incidental**: Explicitly name it as an incidental typo ("That's a typo on line 4, not a conceptual bug"), fix it immediately in `< 15` seconds, and return to the lesson thread without derailing working memory.

---

## 5. Worked End-to-End ReplSlide Lesson Blueprints

### Blueprint A: Pointers & Pass-by-Value in C (25 Minutes, Novice/CS1 Band)

| Min | State | View Mode | On-Screen Content & Modality Action | AI Teacher Micro-Move & Gate |
| :--- | :--- | :--- | :--- | :--- |
| 0–2 | `S0` | **Slides + Poll** | 4-line C snippet with `int x = 1; int y = x; y = 5;` — Poll: *What is `x`?* | Calibrate basic value-copy schema; confirm `>70%` before starting. |
| 2–5 | `S1` | **Code Full** | Clean 10-line `swap(int a, int b)` called from `main` on `x=1, y=2`. | **Pre-Execution Prediction (`M8`)**: Ask what `main` prints. Run live $\to$ prints `x=1, y=2` (Controlled Failure, `M6`). |
| 5–10 | `S2` | **Split View** | **Left**: Whiteboard stack-frame grid (`main` frame at `0x100/0x104`; `swap` frame at `0x200/0x204`). **Right**: Same `swap.c` with active line highlighted. | Ink-trace values copying into `swap`; cross out `swap` frame on return. Ask learner to explain *why* `x` didn't change (`R30`). |
| 10–15 | `S3` | **Split View (Code Diff)** | **Left (Red)**: `swap(int a, int b)` with `a, b`. **Right (Green)**: `swap(int *a, int *b)` with `&x, &y` and `*a, *b`. | Highlight only the 4 changed tokens (`&`, `*`); map `&x` directly to `0x100` on the stack grid; run live $\to$ prints `x=2, y=1`. |
| 15–19 | `S4` | **Poll Overlay** | Counterexample snippet: `int *p = &x; *p = 99;` vs. `p = &y;` — Poll testing `*p` (value at address) vs. `p` (address itself). | Apply **Mazur 30%–70% Rule**; mandatory debrief contrasting pointer reassignment vs. dereference mutation. |
| 19–23 | `S5` | **Interactive Check** | **2D Parsons Problem** (6 lines + 1 distractor missing `*` on `tmp = *a`) to implement `increment(int *n)` / `swap`, followed by 1 **Modify** task (`order_two(int *a, int *b)`). | Deliver Feed Up/Back/Forward hints on any syntactic vs. conceptual error (`R21`). |
| 23–25 | `S6` | **Slides** | 1-sentence compression ("Pointers pass a variable's *address* so callees can mutate caller memory") + Far-Transfer question: *What happens if you call `swap(&x, &x)`?* | Verify transfer on aliasing edge case; hook next lesson (heap `malloc` & dynamic arrays). |

### Blueprint B: Dynamic Programming via Memoization in Python (30 Minutes, Intermediate Band)

| Min | State | View Mode | On-Screen Content & Modality Action | AI Teacher Micro-Move & Gate |
| :--- | :--- | :--- | :--- | :--- |
| 0–3 | `S0` | **Slides + Poll** | Recursive `fib(n)` snippet — Poll: *Roughly how many calls does `fib(50)` make?* (`50`, `2500`, `~10^10`). | Calibrate exponential-recursion intuition; surface naive linear misconception. |
| 3–7 | `S1` | **Split View** | **Left**: Whiteboard recursion tree for `fib(5)`. **Right**: Live Python `fib(n)` timing `n=10, 30, 38`. | Run live to demonstrate wall-clock freeze at `n=38`; ink-circle duplicate `fib(3)` and `fib(2)` subtrees (`V5`). |
| 7–11 | `S2` | **Slides** | **SRTBOT** 6-step subgoal checklist (`V5`) applied first to Merge Sort (familiar schema, `M2`), then mapped onto `fib(n)`. | Isolate framework load on known algorithm before solving a new DP problem (`R1, R23`). |
| 11–16 | `S3` | **Split View (Code Diff)** | **Left**: Naive `fib(n)`. **Right**: Memoized `fib(n, memo={})` (+4 lines green). | Pre-execution prediction (`M8`): predict runtime of `fib(100)`. Run live $\to$ instant. Prune duplicate branches on left tree with ink. |
| 16–21 | `S4` | **Poll + Counterexample** | Introduce *Linear Bowling* (`V5`: pins with positive/negative values, hit 1 pin, hit 2 adjacent pins, or skip). Poll: *Which subproblem definition works cleanly?* (Prefixes/Suffixes vs. Subsequences vs. Greedy local max). | Apply **Mazur 30%–70% Rule**; debrief why greedy fails on `[-1, 10, 10]` and why subsequences blow up to $O(2^n)$. |
| 21–27 | `S5` | **Code Full (Faded Task)** | **Backward-Faded Completion**: SRTBOT comments + base case + memo lookup pre-filled; learner writes the 3-choice recurrence (`skip`, `hit 1`, `hit 2`) and tests on positive/negative pin arrays. | Classify errors (Strategic: wrong subproblem state vs. Conceptual: off-by-one index `i+2`); prompt self-explanation of topological order. |
| 27–30 | `S6` | **Slides + Diff** | Side-by-side diff translating top-down memoized loop into bottom-up `for` loop (`V5 [00:52:20]`) + Far-Transfer prompt: *House Robber / Weighted Interval Scheduling* (name the subproblem in 1 sentence). | Verify subproblem-specification transfer; preview 2D substring DP for next session. |

---

## 6. Non-Negotiable Guardrails and Automated Quality Lints for ReplSlide Skills

Claude should encode the following verifiable rules directly into ReplSlide's teaching skills and pre-flight lesson validators:

1. **No Monologue Over 5 Minutes**: Every continuous explanation block must terminate in a prediction pause, poll, trace check, or faded task.
2. **Slide Density Ceiling**: Reject generated slides exceeding **40 prose words** or **12 lines of static code** (route larger code directly to the live editor with progressive reveal).
3. **Scaffold Registration & Fading**: Any temporary helper, toy simplification, or analogy must include two metadata fields: `what_it_hides` and `removal_or_breakdown_point`.
4. **Misconception-Mapped Poll Distractors**: Every generated poll option must carry an internal `target_misconception` tag—never generic filler options like "All of the above" or "None of the above."
5. **Prediction-Before-Execution Lock**: Live-coding demo scripts that demonstrate a bug or surprising output must explicitly emit a learner prediction prompt *before* the execution step.
6. **Expertise-Reversal Bypass**: Skills must accept `learner_band` (`novice | intermediate | advanced`) and strip novice analogies/1D Parsons puzzles automatically for `advanced` sessions.
7. **Zero Theatrics / Zero Fluff**: Ban stage-banter scripts, empty praise ("Amazing!"), and decorative unanchored visuals; keep every slide, ink mark, and question tied to a specific cognitive mechanism.
