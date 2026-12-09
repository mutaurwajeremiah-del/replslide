> **Provenance.** Supplied by the project owner on 2026-12-09 as part of the AI Studio spec bundle
> (`New folder.zip`). It was generated outside this repository and is kept here as reference
> material only. Its statements, including any claim that a source or video was "verified",
> are the original author's and have **not** been independently re-checked for this build.
> Nothing in the app reads this file at run time.

# ReplSlide Teaching Skills — Executive Research Summary

This executive summary synthesizes findings from **15 verified technical YouTube lectures** across **9 educators** (`V1–V15`) and **37 peer-reviewed educational and computing education studies** (`R1–R37`) into an actionable architectural specification for Claude's next phase: building modular teaching skills for **ReplSlide**.

*(Scope reminder: This dossier is research-only. No software or final skill files have been generated.)*

---

## 1. Ten Highest-Leverage Empirical Findings for Skill Design

1. **Create a "Time for Telling" Before Formalizing (`R20, R28`; `V6, V10, V11, V14`)**: Direct explanation produces dramatically stronger transfer when preceded by 60–90 seconds of **contrasting cases** where prior tools succeed on Case A and fail on Case B (straight line vs. curve; integer sum vs. compensating checksum error; 2D lines vs. 3D planes).
2. **Control Expertise Reversal via Upfront Calibration (`R3`; `V1, V12`)**: Scaffolds that accelerate novices (extended analogies, `cs50.h` training wheels, full worked examples) *actively impede* experienced learners. Every ReplSlide session must classify learners into `novice | intermediate | advanced` before choosing explanation tier and exercise rung.
3. **Schedule Scaffold Removal When Creating Scaffolds (`R8, R26`; `V2, V4, V9, V12`)**: Temporary simplifications (scalar autograd, `cs50.h`, integer modulo, hex memory grids) must be explicitly labeled as temporary *and* paired with a scheduled unveiling or concreteness-fading checkpoint.
4. **Induce Controlled Failure to Drive Conceptual Change (`R13, R14, R15`; `V2, V4, V9`)**: Learners rarely abandon flawed mental models through verbal correction alone. Force a **prediction** (`M8`), run a **minimal counterexample** live (`s == t`, `b = a + a`, `swap.c`), expose the hidden notional machine in Split View, and show a red-vs.-green diff fix.
5. **Practice New Frameworks on Familiar Schemas First (`R1, R23`; `V5, V6`)**: When introducing a new notation or design checklist (e.g., SRTBOT, matrix column view), apply it to an *already-mastered* problem (Merge Sort, familiar $2\times 2$ system) before combining it with novel domain content.
6. **Bridge Examples to Independence via Subgoals, Parsons, and Backward Fading (`R6, R7, R23, R31–R33`)**: Never jump novices from passive watching to blank-editor synthesis. Route them through **Predict/Trace (PRIMM) $\to$ 2D Parsons with 1–2 distractors $\to$ Backward-Faded Completion $\to$ Modify $\to$ Synthesis**.
7. **Govern Polls with Mazur's 30%–70% Rule + Mandatory Debrief (`R10, R11, R37`)**: `<30%` correct $\to$ step down one abstraction tier; `30–70%` $\to$ peer/self-explanation defense + re-poll; `>70%` $\to$ concise debrief + advance. Never skip the instructor debrief (`R37`).
8. **Enforce Strict Multimedia & Anti-Split-Attention Budgets (`R16, R17, R24, R34`; `V8, V12`)**: Cap slides at 30–40 prose words, live-coding increments at 3–8 lines, and active panes at 2. Preserve static reference frames during transformations, keep labels spatially contiguous, and never update two panes simultaneously.
9. **Separate Pedagogical Signal from Charisma/Theatrics (`R4, R5`; `V1–V4, V12`)**: High production polish and fast lecturing create an *illusion of competence*. Strip CS50's stage banter and auditorium stunts; keep its cognitive architecture (color-mapped bridging, controlled failure, iterative refactoring, compositional trade-offs).
10. **Engineer Far Transfer Explicitly (`R19, R36`; `V2, V9, V11, V12`)**: Far transfer fails under blocked surface-identical drills. Close units with single-sentence structural compression (`M16`), toy-to-production equivalence proofs (`M15`), and interleaved practice across surface-shifted contexts.

---

## 2. Recommended Modular Skill Architecture (Blueprint for Next Phase)

Rather than one monolithic "teaching prompt," Claude should implement **8 composable, narrowly scoped skills** aligned to the pedagogical state machine in `replslide-teaching-design-principles.md`:

| # | Proposed Skill Name | Primary Responsibility | Key Inputs | Structured Outputs | Primary Dossier Reference |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `replslide-lesson-architect` | Designs the 7-phase gated lesson plan, diagnostic probe, time budgets, and view-mode choreography. | Topic, domain, target duration, `learner_band` | Ordered phase graph with entry/exit gates, scaffold registry, and modality assignments | `teaching-methodology.md` §2, §4; `replslide-teaching-design-principles.md` §4–5 |
| 2 | `replslide-concept-explainer` | Generates Tier 1–4 explanations, contrasting cases ("Time for Telling"), bridging analogies (with explicit breakdown), and negative-transfer inoculations. | Concept, `learner_band`, prior schema | Multi-tier explanation script + contrasting pair + analogy breakdown clause | `teaching-methodology.md` §3, §5; `youtube-teaching-research.md` §4 (`M1–M5`) |
| 3 | `replslide-slide-and-diagram-designer` | Authors concise slides (`<= 40` words), structured notional-machine diagrams, and whiteboard/ink annotation cues obeying Mayer's principles. | Phase objective, notional machine state | Slide deck spec + progressive diagram layers + ink lifecycle commands | `teaching-methodology.md` §11; `replslide-teaching-design-principles.md` §2–3 |
| 4 | `replslide-live-coding-choreographer` | Sequences incremental runnable code commits (3–8 lines), pre-execution prediction pauses, controlled failure demos, red/green diffs, and live-bug recovery. | Target algorithm/code, language, `learner_band` | Stepwise commit script, prediction prompts, diff highlights, REPL inspection commands | `cs50-pedagogical-analysis.md` §3; `replslide-teaching-design-principles.md` §2–4 |
| 5 | `replslide-poll-and-assessment-builder` | Creates ConcepTest polls with misconception-mapped distractors, Mazur 30%–70% branching scripts, and PRIMM/Parsons/faded exercise ladders. | Concept, misconception list, `learner_band` | Poll specs (tagged distractors + branches) + 5-rung exercise bank | `teaching-methodology.md` §7–8; `replslide-teaching-design-principles.md` §2, §4 |
| 6 | `replslide-misconception-diagnoser` | Classifies learner errors (Syntactic / Conceptual / Strategic), selects a minimal counterexample, and emits Hattie/Shute Feed Up/Back/Forward feedback. | Learner response/code, target invariant, `learner_band` | Error classification, minimal counterexample, calibrated hint/feedback | `teaching-methodology.md` §9 |
| 7 | `replslide-transfer-and-synthesis` | Generates closing structural compressions, toy-to-production bridges, and interleaved far-transfer checks across shifted surface domains. | Unit concepts, prior unit concepts | 1-sentence invariant, production bridge, interleaved transfer prompts | `teaching-methodology.md` §10; `youtube-teaching-research.md` §4 (`M15–M16`) |
| 8 | `replslide-pedagogy-linter` | Pre-flight validator that audits any generated lesson against hard cognitive-load budgets and research guardrails before delivery. | Complete lesson specification | Pass/Fail report + specific violations (e.g., slide >40 words, missing prediction pause, unfaded scaffold) | `replslide-teaching-design-principles.md` §6 |

### Skill Composition Flow
`lesson-architect` orchestrates the 7-phase skeleton $\to$ delegates content generation to `concept-explainer`, `slide-and-diagram-designer`, `live-coding-choreographer`, `poll-and-assessment-builder`, and `transfer-and-synthesis` $\to$ validates the assembled lesson through `pedagogy-linter` $\to$ invokes `misconception-diagnoser` dynamically during live learner interaction.

---

## 3. Acceptance Rubric for Evaluating Generated ReplSlide Lessons

Before shipping any skill built from this dossier, test generated lessons against these **10 binary pass/fail criteria**:

1. **Diagnostic Gate Present**: Does the lesson calibrate `learner_band` before committing to novice vs. advanced scaffolding?
2. **Impasse Before Definition**: Does the lesson present a concrete failure, paradox, or contrasting pair *before* stating the formal definition/syntax?
3. **Single-Axis Progression**: Does every live-coding or derivation step introduce at most one new conceptual axis?
4. **Prediction Lock**: Does every non-trivial code execution or failure demo require a learner prediction *before* running?
5. **Notional Machine Visibility**: Is the underlying execution model (memory grid, stack frame, recursion tree, geometric grid) made explicitly visible in Split View?
6. **Scaffold Expiration**: Does every temporary helper or analogy explicitly declare what it hides and where it breaks/fades?
7. **Slide & Code Density Compliance**: Does every slide stay within `<= 40` prose words and every live-coding increment within `3–8` lines?
8. **Misconception-Mapped Assessment**: Do polls use misconception-grounded distractors (zero filler options) and implement Mazur's 30%–70% branching + debrief?
9. **Scaffolded Exercise Ramp**: Do novice exercises progress through Predict/Trace $\to$ Parsons/Faded Completion before blank-editor synthesis?
10. **Transfer & Compression Close**: Does the lesson end with a 1-sentence structural compression and at least one surface-shifted transfer check?

---

## 4. High-Risk Anti-Patterns ("Do Not Automate")

- **Do not automate charisma**: Ban theatrical jokes, faux auditorium banter, and empty praise ("Awesome job!").
- **Do not dump finished code**: Presenting a clean 30-line final solution on Slide 1 destroys both design rationale and element-interactivity control.
- **Do not treat nodding as mastery**: Never advance past a core concept based on self-reported comprehension ("Does that make sense?").
- **Do not embed long passive videos**: Cap any external video reference at 30–120 seconds with mandatory pre/post framing.
- **Do not leave ink or dual-pane clutter**: Clear transient whiteboard marks between transitions and never animate two panes simultaneously.

---

## 5. Dossier Navigation Map

| File | Primary Audience / Purpose in Implementation Phase |
| :--- | :--- |
| `research-summary.md` | **Start here**: 10 core principles, 8-skill architecture blueprint, 10-point acceptance rubric, and anti-patterns. |
| `replslide-teaching-design-principles.md` | **Product & UX specification**: 8-modality budgets, view-mode choreography, deterministic state machine, 2 worked lesson blueprints, and automated lints. |
| `teaching-methodology.md` | **Core pedagogical engine**: 7-phase lesson architecture, 4-tier explanation ladder, expertise-reversal control, analogy governance, 5-rung exercise ladder, misconception catalog, and 5 weak-vs.-strong scripts. |
| `cs50-pedagogical-analysis.md` | **CS50 deep dive**: Multi-week scaffold lifecycle (Weeks 0–5), 8 generalizable patterns with failure modes, SIGCSE triangulation, and signal-vs.-theatrics filter. |
| `youtube-teaching-research.md` | **Raw empirical log**: 15 verified lectures (`V1–V15`), 70+ timestamped observations with confidence ratings, 16 micro-moves, 13-dimension synthesis, and limitations. |
| `research-source-register.md` | **Audit & attribution ledger**: Complete verified metadata, URLs, DOIs, licenses, and supported claims for all 15 videos and 37 peer-reviewed papers. |
