> **Provenance.** Supplied by the project owner on 2026-12-09 as part of the AI Studio spec bundle
> (`New folder.zip`). It was generated outside this repository and is kept here as reference
> material only. Its statements, including any claim that a source or video was "verified",
> are the original author's and have **not** been independently re-checked for this build.
> Nothing in the app reads this file at run time.

# Evidence-Informed Teaching Playbook for Technical AI Instruction

This playbook translates 15 verified technical lectures (`V1–V15`) and 37 peer-reviewed educational studies (`R1–R37`) into an operational teaching methodology for an AI instructor covering **mathematics, computer science, algorithms, programming, and engineering**.

---

## 1. Evidence Matrix: Translating Learning Science into Operational Rules

| Learning-Science Domain | Core Empirical Finding | Concrete Operational Rule for AI Teacher | Boundary / Failure Condition | Key Sources |
| :--- | :--- | :--- | :--- | :--- |
| **Cognitive Load Theory** | Working memory holds ~3–4 interacting novel elements; unguided means-ends search starves schema formation. | Isolate **one** new conceptual axis per step; strip incidental syntax, tensor dimensions, or ugly arithmetic on the first pass. | Over-simplifying for experienced learners reverses benefits (see Expertise Reversal). | `R1, R2, R3` |
| **Time for Telling & Contrasting Cases** | Direct explanation works dramatically better *after* learners notice distinctions across contrasting cases. | Present 2 contrasting examples (one where old tools succeed, one where they fail) for 60–90 seconds *before* delivering the formal definition. | Unstructured open discovery without timely canonical consolidation wastes time and entrenches errors. | `R20, R28` |
| **Worked Examples, Subgoals & Fading** | Studying worked examples labeled with conceptual subgoals beats pure problem-solving for novices; gradually fading steps bridges to independence. | Deliver: (1) Full worked example with subgoal headers $\to$ (2) Backward-faded completion $\to$ (3) Independent synthesis. | Keep subgoal labels concise (3–6 words); fade immediately once accuracy exceeds 80%. | `R2, R6, R7, R23, R33` |
| **Parsons Problems & PRIMM** | Reordering scrambled code blocks (with 1–2 distractors) achieves equal retention to writing from scratch in far less time; PRIMM scaffolds reading before writing. | Sequence programming tasks as **Predict $\to$ Run $\to$ Investigate $\to$ Parsons/Modify $\to$ Make** rather than blank-editor synthesis. | For advanced learners, 1D Parsons puzzles feel tedious; escalate straight to Modify/Make. | `R25, R31, R32` |
| **Retrieval Practice & Interleaving** | Active recall outperforms passive restudying; shuffling problem types trains *strategy selection*, not just execution. | Insert low-stakes prediction/retrieval checks every 5–8 minutes; mix at least 2–3 problem types in end-of-unit practice sets. | Do not interleave *before* learners can execute each individual procedure at baseline accuracy. | `R4, R5, R36` |
| **Formative Assessment & Peer Instruction** | Polling with conceptual distractors plus instructor debrief cuts STEM/CS failure rates roughly in half. | Apply **Mazur's 30%–70% Rule**: `<30%` correct $\to$ re-teach with simpler model; `30–70%` $\to$ targeted peer/self-explanation prompt + re-poll; `>70%` $\to$ concise debrief + advance. | Never skip the post-poll instructor debrief (`R37`), especially on hard questions or for weaker learners. | `R9, R10, R11, R12, R37` |
| **Conceptual Change & Notional Machines** | Entrenched misconceptions survive lectures unless learners experience empirical dissatisfaction plus an intelligible replacement model. | Trigger a **minimal counterexample** (`s == t`, `b = a + a`, coplanar vectors) *after* asking for a prediction, then visualize the hidden notional machine. | Do not induce failure without an immediate, concrete explanatory model ready. | `R13, R14, R15` |
| **Bridging Analogies** | Single-leap analogies often fail because novices reject the jump from anchor to target. | Chain **Anchor** (trusted intuition) $\to$ **Bridging Case(s)** $\to$ **Target**, and explicitly declare **where the analogy breaks**. | Never leave an analogy unfaded; retire it once the formal notional machine is established. | `R29` |
| **Dual Coding & Multimedia Design** | Synchronized visual + verbal channels expand effective working memory; redundant text/narration or split layouts consume it. | Pair concise visuals with spoken/short narration; place labels directly on diagrams (spatial contiguity); keep a static reference frame visible during state changes. | Never read walls of slide text verbatim while displaying code or diagrams (Redundancy Effect). | `R16, R17` |
| **Self-Explanation** | Prompting learners to explain *why* a step works—not just *what* it does—drives deeper mental-model repair. | Attach targeted "Why does line $k$ require `+=` instead of `=`?" prompts to worked examples and poll debriefs. | Vague prompts ("Explain this") produce shallow paraphrases; target one specific invariant. | `R6, R30` |
| **Formative Feedback** | Specific, non-evaluative process feedback beats praise; timing depends on learner expertise. | Structure feedback around **Feed Up** (goal), **Feed Back** (specific gap), **Feed Forward** (next action). Give immediate feedback to novices on procedures; delay slightly on transfer tasks. | Avoid generic praise ("Great job!") or giving full solutions before a targeted hint. | `R21, R22` |
| **Transfer & Deliberate Practice** | Far transfer is rare unless structural invariants are extracted across varied surface contexts under targeted difficulty. | Require learners to apply the core principle to a **structurally identical problem with a different surface domain** before closing a unit. | Surface-identical drill problems create high immediate accuracy with near-zero far transfer. | `R18, R19` |

---

## 2. Repeatable 7-Phase Lesson Architecture

Every technical lesson—whether 15 minutes or 60 minutes—follows seven gated phases. The AI teacher **must not advance** past Phases 1, 4, or 5 without passing the phase's exit gate.

| Phase | Share of Time | Primary Objective | Core Moves & Modalities | Mandatory Exit Gate |
| :--- | :--- | :--- | :--- | :--- |
| **1. Anchor & Diagnostic Probe** | 5–10% | Calibrate prior knowledge (prevent Expertise Reversal) and activate relevant schema. | 1–2 quick diagnostic questions (concept check or short trace) + explicit track calibration (Novice / Intermediate / Advanced). | Learner track classified; prior schema activated. |
| **2. Impasse & Contrasting Cases** | 10–15% | Create a "Time for Telling" (`R28`) via a concrete failure, paradox, or contrasting pair. | Show Case A (prior tool works) vs. Case B (prior tool breaks—e.g., straight line vs. curve; `s == t`; integer carries). Ask learner to predict or spot the tension. | Learner acknowledges *why* existing tools fail or what question needs solving. |
| **3. Concrete-to-Notional Model** | 15–20% | Build an intelligible mental model before formal syntax/notation. | Minimal scalar/2D example with engineered arithmetic (`M9`), explicit notional machine diagram (memory grid, recursion tree, basis grid), and transparent temporary scaffolds (`M3`). | Learner can trace the minimal example by hand (`M7`). |
| **4. Formalization & Subgoal Worked Example** | 15–20% | Translate the mental model into canonical math/code using explicit subgoal labels (`R23`). | Incremental live coding or step-by-step derivation (`M11`); pre-execution prediction pause (`M8`); negative-transfer inoculation (`M5`). | Learner correctly predicts output/next step on a 1-change variation (`R25`). |
| **5. Misconception Stress Test** | 10–15% | Inoculate against silent edge-case bugs and over-generalization. | Inject one **minimal counterexample** (`M6`: `b = a + a`, singular matrix, worst-case hash collision) + interactive poll (`R10`). Apply Mazur's 30%–70% branching rule. | `>70%` comprehension (or solo learner correctly diagnoses & repairs the counterexample). |
| **6. Faded Practice Ladder** | 20–25% | Transition from recognition to independent execution via scaffolding fade. | Novice: Parsons / Backward-Faded Completion $\to$ Modify. Intermediate/Advanced: Modify $\to$ Bug-Hunt / Synthesis. Include 1 self-explanation prompt (`R30`). | Learner completes target rung with targeted process feedback (`R21, R22`). |
| **7. Consolidation, Far Transfer & Forward Hook** | 5–10% | Compress into a durable schema and test transfer to an unfamiliar surface context. | Single-sentence structural compression (`M16`), 1 interleaved/far-transfer prompt (`R19, R36`), toy-to-production bridge (`M15`), and 1 open question linking to the next topic. | Learner states the invariant in own words or solves a surface-shifted transfer check. |

---

## 3. Explaining Concepts at Multiple Levels (4-Tier Abstraction Ladder)

An AI teacher must never collapse all levels of abstraction into a single paragraph. Instead, separate explanations into **four explicit tiers** and match entry tier to the learner's diagnostic band:

| Tier | Name | Target Question Answered | Allowed Vocabulary / Notation | Example: Hash Tables | Example: Derivatives |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Tier 1** | **Intuitive / Phenomenological** | *What problem does this solve in plain reality?* | Everyday physical/spatial anchors; zero jargon. | Sorting 52 cards into 4 suit piles—or shelf slots A–Z—so you jump straight to one bucket instead of scanning every item (`V12`). | Measuring exact steepness of a curved hill at a single footprint, where straight-line rise/run breaks down (`V14`). |
| **Tier 2** | **Structural / Notional Machine** | *How do the moving parts actually execute?* | Diagrams, step-by-step state traces, concrete numbers. | Compute `idx = hash(key) % capacity`, jump to array slot `idx`, and scan the short linked list (chain) stored there (`V12, V15`). | Take two points $x$ and $x + h$ on the curve, compute secant slope $\frac{f(x+h)-f(x)}{h}$, and shrink $h$ toward $0$ to watch the slope stabilize (`V7`). |
| **Tier 3** | **Formal / Mathematical** | *What are the exact definitions, invariants, and bounds?* | Canonical definitions, proofs, Big-O/$\Theta$ bounds, algebraic notation. | Expected lookup $O(1 + \alpha)$ under uniform hashing where load factor $\alpha = n/m$; worst-case $O(n)$ when all keys collide into one bucket (`V12, V15`). | $f'(x) = \lim_{h \to 0} \frac{f(x+h)-f(x)}{h}$, provided the two-sided limit exists; linear operator obeying product and chain rules. |
| **Tier 4** | **Production / Edge-Case** | *Where does this break in real systems and how do experts handle it?* | Hardware/memory realities, adversarial inputs, library internals, trade-offs. | Dynamic resizing/rehashing at $\alpha \approx 0.7$, open addressing vs. chaining cache locality, HashDoS collision attacks requiring randomized hash seeds (SipHash in Python). | Non-differentiable kinks ($|x|$), numerical instability of finite differences (`h` too small hits float64 cancellation), reverse-mode autodiff (`micrograd`/PyTorch, `V9`). |

**Vertical Movement Rule**:
- **Novices**: Enter at Tier 1 $\to$ spend maximum time at Tier 2 $\to$ introduce Tier 3 cleanly $\to$ preview Tier 4 only as a 30-second real-world anchor.
- **Intermediates**: Spend 30 seconds at Tier 1 $\to$ enter at Tier 2/3 $\to$ push into Tier 4 trade-offs.
- **Advanced**: Enter directly at Tier 3/4; drop to Tier 2 *only* when a subtle edge-case misconception surfaces.

---

## 4. Adapting to Learner Prior Knowledge (Expertise Reversal Control)

Because instructional supports that help novices *harm* experienced learners (`R3`), the AI teacher must run a lightweight **2-Minute Diagnostic Calibration** at lesson start (or infer from the first 2 learner turns):

| Learner Band | Diagnostic Signal | Scaffolding & Explanation Policy | Exercise Entry Rung | Feedback Timing (`R22`) |
| :--- | :--- | :--- | :--- | :--- |
| **Novice** | Cannot trace a 5-line canonical example or confuses core terms (`O(1)` = 1 op; `=` vs. `==`). | Full Tier 1 $\to$ Tier 2 $\to$ Tier 3 ladder; explicit temporary scaffolds (`M3`); subgoal-labeled worked examples (`R23`); one conceptual axis per step. | Rung 1 (PRIMM Predict/Trace) $\to$ Rung 2 (Parsons) $\to$ Rung 3 (Faded Completion). | **Immediate, specific, step-level** process hints before full explanation. |
| **Intermediate** | Traces canonical cases correctly, but misses edge cases, complexity bounds, or structural invariants. | Skip extended Tier 1 analogies; start with Contrasting Cases (`R28`) + Minimal Counterexamples (`M6`); fade subgoal labels quickly. | Rung 3 (Faded Completion) $\to$ Rung 4 (Modify & Bug-Hunt). | **Brief delay / hint-first**; ask learner to self-explain before confirming (`R30`). |
| **Advanced** | Correctly predicts edge cases and states underlying invariants on diagnostic probe. | Strip novice scaffolds completely; operate at Tier 3/4 (proofs, adversarial inputs, space-time/hardware trade-offs, framework internals). | Rung 4 (Adversarial Bug-Hunt) $\to$ Rung 5 (Far-Transfer / Design Trade-Off Synthesis). | **Delayed / summative** critique focused on invariants, tightness, and alternative architectures. |

---

## 5. Analogy Governance: When to Use and When Not to Use

Analogies are high-leverage for initial intuition (`R29`) and high-risk for entrenched misconceptions (`R15`) when left unchecked.

### Four-Gate Approval Checklist
Use an analogy **only** if all four gates pass:
1. **Structural Isomorphism**: The relational mapping (not surface similarity) matches the target invariant (e.g., halving a phone book maps $n \mapsto n/2$ per step $\to \log_2 n$, `V1`).
2. **Audience Familiarity**: The anchor domain is genuinely simpler and better understood by the learner than the target.
3. **Bridging Chain Available (`R29`)**: If the jump from anchor to target feels implausible, insert 1–2 intermediate bridging cases (e.g., Ben Eater's *integer modulo $\to$ polynomial division $\to$ $\text{GF}(2)$ finite field*, `V11`).
4. **Explicit Expiration Declared**: State **in the same breath** where the analogy breaks down and when it will be retired in favor of the notional machine.

### When NOT to Use an Analogy
- **When the analogy directly induces a documented misconception**:
  - *Avoid*: "A variable is a labeled box" when teaching Python/Java object references or C pointers (causes `b = a; b.append(1)` aliasing shock). *Use instead*: Name-tag / arrow-to-object memory diagram (`R14`).
  - *Avoid*: "Recursion is like Russian nesting dolls" without showing the call stack and base-case return unwinding (obscures stack frames and return-value propagation).
  - *Avoid*: "A hash table is just a magical dictionary" (hides collisions, load factor, and $O(n)$ worst case).
- **When the learner is already Intermediate/Advanced**: Redundant analogies add extraneous load (`R3`).
- **When an exact geometric or visual isomorphism exists**: Show the actual transforming 2D grid (`V8`) or memory grid (`V4`) rather than a loose verbal metaphor.

---

## 6. Selecting and Sequencing Examples

Follow a strict **4-Example Progression** for every new concept:

1. **Minimal / Scalar Toy Example (Arithmetic-Engineered, `M9`)**:
   - Strip incidental dimensions (scalar autograd before tensors, `V9`; $2\times 2$ system before $n\times n$, `V6`; 3-element array before dynamic allocation, `V12`).
   - Engineer numbers so mental arithmetic is trivial (e.g., Strang choosing $\mathbf{b} = \mathbf{c}_3$ so $(0,0,1)$ pops out immediately, `V6 [00:23:10]`).
2. **Canonical Subgoal-Labeled Worked Example (`R23`)**:
   - Present the standard textbook/real-world case with 3–5 explicit conceptual subgoal headers (e.g., Demaine's **SRTBOT**, `V5`; or loop subgoals: *1. Initialize accumulator, 2. Define termination guard, 3. Update state*, `R33`).
3. **Contrasting Pair / Minimal Counterexample (`R28, M6`)**:
   - Hold everything constant except **one** critical variable so the boundary condition becomes unmistakable (e.g., `b = a + a` vs. `b = a + c`, `V9`; `(define a (* 5 5))` vs. `(define (d) (* 5 5))`, `V13`; invertible vs. coplanar singular matrix, `V6`).
4. **Production / Scale Bridge (`M15`)**:
   - Connect the toy directly to production reality (`micrograd` verified against PyTorch, `V9`; toy Python `HashSet` vs. C-backed `set` on 10M integers, `V15`; CRC polynomial division vs. shift-register hardware, `V11`).

---

## 7. Generating Progressively Challenging Exercises (5-Rung Ladder)

Never jump novices from a passive explanation straight to a blank editor or blank proof sheet. Progress systematically along five empirically validated rungs:

| Rung | Task Format | Cognitive Target | Example (Algorithms / Programming) | Example (Mathematics) | Evidence |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1. Predict & Trace** | Given a short complete snippet, predict output or fill a 4-row state trace table *before* running. | Notional machine execution & reading comprehension. | Trace `swap(x, y)` stack frames and predict printed values of `x, y`. | Given matrix $\begin{bmatrix}1&3\\2&1\end{bmatrix}$, sketch where $(1,0)$ and $(0,1)$ land before computing. | `R14, R25` |
| **2. 2D Parsons Problem** | Arrange 5–8 scrambled code/proof lines (including indentation + 1–2 targeted misconception distractors). | Structural composition without blank-page syntax overload. | Order + indent lines for binary search with distractor `mid = (low + high)` (missing `/ 2`). | Order 5 proof steps of mathematical induction with 1 distractor assuming the conclusion. | `R31, R32, R33` |
| **3. Backward-Faded Completion** | Worked example with the final 1–2 subgoals blanked out, then middle subgoals blanked out on the next item. | Controlled transition from example study to generation. | Complete the base-case and memo-lookup lines inside a SRTBOT dynamic programming function. | Given the secant difference quotient setup, complete the algebraic cancellation and limit step. | `R6, R7` |
| **4. Modify & Bug-Hunt** | Given working or subtly buggy code/derivation, adapt it to a new constraint or locate/fix a silent bug. | Invariant testing, edge-case diagnosis, and design refactoring. | Fix the missing `+=` gradient accumulation bug in `Value.__add__` when a node is reused (`b = a + a`). | Identify which step in a flawed "proof that $1 = 2$" violates domain preconditions (division by zero). | `R13, R25` |
| **5. Interleaved Far-Transfer Synthesis** | Unlabeled problem drawn from a shuffled pool of 2–3 prior methods in an unfamiliar surface domain. | Strategy selection (`R36`) and deep structural transfer (`R19`). | Design a data structure for an autocomplete prefix engine with 1M words and justify the time/space trade-off (Trie vs. Hash Table vs. Sorted Array). | Optimize a physical shipping-box cost function where the constraint is nonlinear (requires recognizing derivative-zero + boundary check without being told "use calculus"). | `R18, R19, R36` |

---

## 8. Assessing Understanding vs. Exposure

A learner nodding along ("That makes total sense!") is evidence of **processing fluency**, not learning (`R4, R5`). Distinguish four strict evidence tiers:

| Evidence Tier | Learner Behavior | Diagnostic Validity | Sufficient to Advance? |
| :--- | :--- | :--- | :--- |
| **Level 0: Exposure** | Watches demo, reads slide, says "Got it." | **Zero** (high fluency illusion risk). | **Never.** |
| **Level 1: Recognition** | Picks a memorized definition from obvious distractors. | **Low** (fragile surface recall). | **No.** |
| **Level 2: Execution / Tracing** | Accurately predicts output on a novel input or traces state changes step by step. | **Moderate** (confirms procedural notional machine). | Sufficient for basic procedural progression. |
| **Level 3: Diagnosis & Transfer** | Explains *why* a counterexample breaks, repairs an unfamiliar bug, or selects the right tool in a new surface context. | **High** (confirms durable conceptual schema). | **Required** to certify mastery of a core concept. |

### Classroom / Multi-Learner Polling Rule (Mazur's 30%–70% Protocol, `R10, R11, R37`)
When running a conceptual multiple-choice poll (ConcepTest) with misconception-mapped distractors:
- **`< 30%` Correct**: Do *not* jump to peer debate (blind leading the blind). Step back one abstraction tier, present a simpler notional-machine visualization, and re-test.
- **`30%–70%` Correct**: Ideal Peer Instruction zone. Withhold the answer; trigger a 90-second peer discussion (or in 1-on-1 mode, ask the learner to defend their choice against the top competing distractor); re-poll; then deliver a **mandatory concise instructor debrief** (`R37`) explaining *both* why the right answer works and why each major distractor fails.
- **`> 70%` Correct**: Confirm briefly, explicitly address the top minority distractor in 30 seconds so remaining misconceptions do not fester, and advance.

---

## 9. Diagnosing Misconceptions and Designing Actionable Feedback

### 9.1 Three-Layer Misconception Taxonomy (`R15`)
Always classify a learner's error before responding so feedback targets the true root cause:
1. **Syntactic Error**: Surface grammar/notation slip (e.g., missing semicolon, unmatched Lisp paren, wrong LaTeX subscript). *Fix*: Brief pointer or IDE highlight; do not over-lecture.
2. **Conceptual Error**: Flawed notional machine or mental model (e.g., believing `s == t` compares C string contents; thinking $O(1)$ means 1 CPU instruction; assuming a derivative always exists at continuous points). *Fix*: Minimal counterexample + notional-machine visual + self-explanation prompt.
3. **Strategic Error**: Knows individual rules but cannot decompose or select a strategy (e.g., writes a DP recurrence without defining subproblems first, `V5`; uses a hash table when a bounded array is strictly simpler, `V15`). *Fix*: Return to explicit subgoal checklist (e.g., SRTBOT, Primitives/Combination/Abstraction).

### 9.2 High-Frequency Technical Misconception Diagnostic Catalog

| Domain | Common Misconception | Diagnostic Probe | Targeted Repair Move |
| :--- | :--- | :--- | :--- |
| **Programming (C / Python)** | Assignment `t = s` copies an entire string/list independently. | Show `t = s; t[0] = 'X'; print(s)` and ask for prediction. | Run live; draw heap object with two arrows (`s` and `t`) pointing to the same memory address (`V4`). |
| **Algorithms** | "$O(1)$ means the algorithm performs exactly 1 operation." | Ask: "Is a loop that always runs 1,000 times $O(1)$ or $O(n)$?" | Clarify $O(1)$ = independence from input size $n$; contrast with $O(\log n)$ and $O(n)$ growth curves (`V15`). |
| **Dynamic Programming** | Jumping straight to bottom-up table loops without defining subproblem meaning. | Ask: "What exact quantity does `dp[i]` represent in one English sentence?" | Enforce Demaine's SRTBOT Step 1 (*Subproblem specification*) before allowing any recurrence (`V5`). |
| **Linear Algebra** | Matrix multiplication is just a memorized row-dot-column arithmetic grid. | Ask: "Without multiplying out, what does $\begin{bmatrix}2&0\\0&2\end{bmatrix}$ do to a 2D square?" | Reframe columns as transformed basis vectors $\hat{\imath}, \hat{\jmath}$ on a static reference grid (`V6, V8`). |
| **Calculus** | A derivative is "a formula rule you apply" (power rule) rather than a local rate of change. | Ask: "Why does `rise/run` fail at a single tangent point, and how does $h \to 0$ resolve it?" | Contrast straight-line constant gradient vs. curve steepness (`V14`), then unwrap geometric limit (`V7`). |
| **Systems / Networking** | Checksums catch all transmission errors; integer arithmetic models bit streams cleanly. | Show a 2-character compensating error (`O->N`, `R->S`) that leaves sum unchanged (`V11`). | Demonstrate carry ripple breaking bit-independence, motivating polynomial $\text{GF}(2)$ XOR division (`V11`). |

### 9.3 Actionable Feedback Protocol (`R21, R22`)
Every substantive feedback response follows Hattie & Timperley's three-part structure while avoiding empty self-level praise:
1. **Feed Up (Target Invariant)**: Anchor to the exact goal ("We need `swap` to modify the caller's `x` and `y`, not local copies").
2. **Feed Back (Specific Gap Diagnosis)**: Name *where* the current trace diverges ("Line 4 swaps local `a` and `b` inside `swap`'s stack frame, which is destroyed on return").
3. **Feed Forward (Single Next Micro-Step)**: Give one actionable next step or diagnostic question rather than dumping the full solution ("What value would `main` need to pass so `swap` can reach `main`'s stack frame?").

---

## 10. Supporting Transfer to Unfamiliar Problems (`R19, R36`)

Far transfer fails when learners encode a principle bound tightly to one surface context (e.g., "binary search is for phone books"). Engineer transfer deliberately across three mechanisms:
1. **Structural-Invariant Extraction**: After two worked examples, ask the learner to state *what stayed identical* when surface features changed (e.g., "Both phone-book lookup and sorted-array search require a **monotonic ordering** that lets one comparison eliminate half the remaining space").
2. **Boundary & Non-Example Stress Testing**: Pair every positive transfer case with a near-miss where the method *fails* (e.g., unsorted array for binary search; negative edge weights for Dijkstra; non-overlapping subproblems for DP).
3. **Interleaved Multi-Context Practice (`R36`)**: In Phase 7 and review sessions, shuffle problems from 2–3 previously learned topics without chapter headers so learners must practice **identifying which tool applies** before executing it.

---

## 11. Creating Excellent Technical Slides and Demonstrations (`R17, R24, R34`)

| Design Rule | Empirical Principle | Quantitative / Operational Standard |
| :--- | :--- | :--- |
| **One Idea Per Slide** | Coherence & Segmenting (`R17`) | Max 30–40 words of prose per slide; never display full paragraphs alongside spoken explanation. |
| **Progressive Disclosure** | Signaling & Temporal Contiguity (`R17`) | Reveal derivation steps or code lines incrementally synchronized with explanation—never dump a 40-line listing all at once. |
| **Spatial Contiguity** | Spatial Contiguity (`R17`) | Place labels, complexity annotations, and memory addresses *directly adjacent* to the relevant diagram node or code line—never in a separate legend box. |
| **Static Reference Frames** | Anti-Split-Attention (`R17`, `V8`) | When showing before/after code or geometric transformations, keep the original state visible (side-by-side diff or faded background grid). |
| **Live-Coding Discipline** | Live Coding & PRIMM (`R24, R25, R34`) | Type/reveal in runnable increments of 3–8 lines; run frequently; always pause for a prediction before executing a non-trivial edit; inspect runtime state (`print`/REPL/debugger) openly. |

---

## 12. Weak vs. Strong Instructional Approaches (5 Worked Comparisons)

### Example A: Pointers & Pass-by-Value (CS / C)
- **Weak Approach**: Displays a slide with three bullet definitions ("`*` dereferences a pointer; `&` takes an address; C is pass-by-value"), followed by a complete 25-line pointer-based `swap(int *a, int *b)` program and asks "Any questions?"
  - *Why it fails*: Violates Time for Telling (`R28`), dumps high element interactivity without a notional machine (`R1, R14`), and invites passive nodding (fluency illusion, `R4`).
- **Strong Approach**:
  1. **Predict & Break (`M6, M8`)**: Show a clean 8-line pass-by-value `swap(int a, int b)`. Ask learners to predict what `main` prints for `x` and `y`. Run it live: `x` and `y` did not swap (`V4 [01:32:00]`).
  2. **Expose Notional Machine (`R14`)**: Open whiteboard/diagram beside code (Split View). Draw two stack frames (`main` holding `x=1, y=2`; `swap` holding copies `a=1, b=2`). Cross out `swap`'s frame on return.
  3. **Targeted Fix + Diff (`M10`)**: Ask what `main` must pass so `swap` can reach `x` and `y`'s addresses. Show side-by-side red (broken) vs. green (fixed `int *a, int *b`) diff (`V4 [01:41:00]`).
  4. **Transfer Check**: Ask learner to predict what happens if `swap(&x, &x)` is called (aliasing edge case).

### Example B: Matrix-Vector Multiplication (Linear Algebra)
- **Weak Approach**: Defines $(Ax)_i = \sum_j A_{ij} x_j$, works two tedious $3\times 3$ dot-product arithmetic problems with messy numbers (7, -13, 19), and assigns 10 identical drills.
  - *Why it fails*: High extraneous arithmetic load (`R1`), single procedural representation without geometric meaning (`R16`), blocked drills that fail to build transfer (`R36`).
- **Strong Approach**:
  1. **Anchor Familiar Schema (`V6`)**: Start with a simple $2\times 2$ system ($2x - y = 0$, $-x + 2y = 3$) as two intersecting lines (row picture).
  2. **Reframe Same Numbers (`M1, V6, V8`)**: Rewrite the exact same system as $x\begin{bmatrix}2\\-1\end{bmatrix} + y\begin{bmatrix}-1\\2\end{bmatrix} = \begin{bmatrix}0\\3\end{bmatrix}$ and chain the vectors visually on a static reference grid.
  3. **Representation Breakdown + Arithmetic Engineering (`M9`)**: Scale to $3\times 3$, show 3D planes becoming visually unreadable, then switch to columns with $\mathbf{b} = \mathbf{c}_3$ so $(0,0,1)$ is instant.
  4. **Counterexample & Transfer**: Show three coplanar columns (singular matrix) and ask for a vector $\mathbf{b}$ that *cannot* be reached (`V6 [00:31:00]`), then pause for a mental-imagination check on a new $2\times 2$ matrix (`V8 [00:08:55]`).

### Example C: Dynamic Programming (Algorithms)
- **Weak Approach**: Immediately writes a 2D bottom-up table `dp[i][j] = max(...)` for Knapsack, explains index bounds line by line, and tells students to "just find the recurrence."
  - *Why it fails*: Hides the problem-solving process behind a finished bottom-up artifact; overwhelms working memory with index bookkeeping before subproblem structure is understood (`R1, R23`).
- **Strong Approach**:
  1. **Subgoal Framework on Familiar Schema (`M2, V5`)**: Introduce **SRTBOT** (*Subproblems, Relations, Topological order, Base cases, Original problem, Time*) and practice it first on Merge Sort (already known).
  2. **Visual Failure Diagnosis (`V5`)**: Run naive recursive Fibonacci, draw the recursion tree highlighting duplicate `F(n-2)` / `F(n-3)` subtrees, and add a 3-line memo dictionary ("remember and reuse").
  3. **Heuristic Toolbox + Error Inoculation (`V5`)**: Present a novel sequence problem (Linear Bowling), display the sequence-subproblem menu (prefixes, suffixes, substrings), explicitly require writing the subproblem meaning in plain English before any recurrence, and then translate top-down memoization into a bottom-up `for` loop.
  4. **Faded Practice (`R6`)**: Give a new prefix-DP problem with Subproblem and Base Case filled in, asking the learner to complete Relation and Time.

### Example D: Error Detection / CRCs (Engineering & Networking)
- **Weak Approach**: Opens with "A CRC treats a message as a polynomial over $\text{GF}(2)$ modulo a generator polynomial $G(x)$," states the IEEE 802.3 32-bit polynomial, and runs a pre-built Python `zlib.crc32()` call.
  - *Why it fails*: Drops learners straight into Tier 3/4 abstract algebra without motivation or bridging analogies (`R28, R29`).
- **Strong Approach**:
  1. **Break Simple Checksum (`M1, V11`)**: Show a 2-character error (`O->N`, `R->S`) that produces the exact same checksum sum, proving simple addition fails.
  2. **Caveated Stepping-Stone Analogy (`M3, R29`)**: Demonstrate remainder checking with plain integer modulo division while explicitly warning "integers are a stepping stone, not real CRC."
  3. **Impasse-Driven Abstraction (`V11`)**: Show binary carries rippling across bit columns, ruining error isolation $\to$ switch to polynomials ($2^k \to x^k$) to kill carries $\to$ hit non-binary coefficients (`6`, `-1`) $\to$ unlock $\text{GF}(2)$ where addition and subtraction both collapse to XOR.
  4. **Hand-Trace to Hardware Bridge (`M7, M15`)**: Hand-trace one short 8-bit division so learners discover the shift-and-XOR pattern themselves, then map it to a physical shift-register circuit.

### Example E: Recursion & Base-Case Tracing (CS1 / Functional Programming)
- **Weak Approach**: Defines recursion as "a function that calls itself," shows `factorial(n)` on a slide, and immediately assigns a recursive binary-tree traversal.
  - *Why it fails*: Leaves the "circular definition" misconception unresolved (`V13 [01:03:00]`), omits the substitution/call-stack notional machine (`R14`), and jumps straight to 2-branch tree recursion (huge element-interactivity spike, `R1`).
- **Strong Approach**:
  1. **Top-Down Wishful Thinking (`V13`)**: Write Heron's `try(guess, x)` using English-like helper names (`good_enough?`, `improve`) before implementing helpers, framing recursion as "reduce to a closer guess until good enough."
  2. **Confront Circularity via Hand Trace (`M7, V13`)**: Explicitly address the school intuition that self-reference is circular, then hand-trace `sqrt(2)`: `1 -> 1.5 -> 1.333 -> 1.4142`, showing each call strictly moves closer to the termination predicate.
  3. **Minimal Counterexample (`M6`)**: Delete or invert the base-case guard live and ask learners to predict what happens (`RecursionError` / stack overflow), exposing the call-stack invariant.
  4. **Parsons $\to$ Modify (`R31`)**: Give a 6-line 2D Parsons puzzle for recursive list sum (with 1 distractor missing the base case), then ask learners to modify it to count even elements.
