# ReplSlide AI Studio — Master Build & Product Specification

**Document ID:** RS-AI-STUDIO-MASTER-SPEC-001  
**Status:** Build specification / implementation baseline  
**Target repository:** `mutaurwajeremiah-del/replslide`  
**Target branch:** `spec/ai-studio-master-build` (branch creation attempted; GitHub integration rejected it with HTTP 403)  
**Audience:** Gemini implementation agent, subsequent Claude skill-engineering agent, maintainers  
**Primary rule:** Extend the existing ReplSlide application. Do not create a parallel product, duplicate working subsystems, or replace stable architecture without evidence.

---

## 0. Mission and sequencing

Build an integrated **ReplSlide AI Studio** that helps an educator or technical presenter research, plan, create, inspect, revise, and package teaching/presentation materials inside the existing ReplSlide workflow.

The AI Studio should be capable of orchestrating several artifact types:

- Editable PowerPoint presentations
- Lesson plans and teaching notes
- Code examples and complete code files
- Diagrams and mathematical visual explanations
- Polls, questions, and formative assessments
- Whiteboard-ready material
- Image and video references
- Exportable project/lesson bundles

The wider ReplSlide product also includes a handwriting-to-mathematics pipeline and a code-performance/algorithm-comparison workflow. The AI Studio must be designed to integrate with those existing capabilities rather than silently replacing them.

### Required sequence

| Phase | Owner | Deliverable | Gate |
|---|---|---|---|
| 0. Repository reconnaissance | Gemini | Architecture and feature inventory | Existing behavior and extension points documented |
| 1. Teaching research | Gemini | YouTube/video and educational-research dossier | Sources and observations verified |
| 2. Product/technical design | Gemini | Finalized implementation plan and contracts | Interfaces, data flow, privacy and tests agreed |
| 3. AI Studio implementation | Gemini | Working AI Studio integrated into ReplSlide | Acceptance suite passes |
| 4. Handwriting Stage 5 investigation and implementation | Gemini | Benchmarked recognition/geometry strategy | Correctness and performance gates pass |
| 5. Product verification | Gemini | Test report, demo project, known-limitations report | No unsupported completion claims |
| 6. Skill authoring | Claude | Modular PPTX and teaching skill files | Skills target the implemented, documented interfaces |

**Do not begin Phase 6 skill authoring before Phases 0–5 have produced stable interfaces and documentation.** The purpose of this specification and its eventual implementation branch is to give the later skill-building work a concrete, inspectable product context.

---

## 1. Existing product baseline — preserve and extend

The repository README currently describes ReplSlide as an offline Windows desktop application for presentations involving live coding. It describes these existing capabilities:

- PowerPoint presentation control, including builds/animations and video when PowerPoint is available; fallback slide viewing is available without it.
- ReplSlide Stage / projector output on a second display.
- Presenter view, speaker notes, timer, slide navigation, and lecture cues.
- C, C++ and Python editing, execution/build tools, terminal, Problems list, checkpoints, and Execution Lens.
- Complexity Studio for benchmarking multiple implementations and charting results.
- Session Replay.
- Whiteboard, maths stamps, handwriting-to-LaTeX (Math Ink), and equation history.
- Classroom Share and local-network polls.
- Lesson packs and short explainer clip exports.
- Rehearsal tools including Preflight, Pace-Along typing, and slide timings.

These are repository-level baseline claims, not proof that every implementation is complete or bug-free. Gemini must inspect the current code and tests before relying on any feature.

### Non-negotiable engineering constraints

1. Preserve the existing application architecture and its dependency boundaries.
2. Reuse working services, contracts, UI components, and persistence mechanisms.
3. Do not duplicate Complexity Studio, Math Ink, whiteboard, polls, projector control, or lesson packaging if the relevant capability already exists.
4. Do not regress offline use. AI features may require network access, but the rest of ReplSlide must remain usable offline.
5. Do not transmit user files, source code, handwriting, lecture content, or project data to an external provider without explicit user action and clear disclosure.
6. Do not automate browser sessions, scrape consumer AI accounts, or use private cookies/session tokens as a substitute for an official API.
7. Keep provider integrations behind a replaceable adapter boundary.
8. Keep expensive, long-running, or untrusted operations out of the UI thread.
9. Treat generated artifacts as untrusted until validated.
10. Do not mark a feature complete merely because a screen, button, prompt, or placeholder exists.

### Architecture reconnaissance deliverable

Before implementation, create `docs/ai-studio/REPOSITORY_RECONNAISSANCE.md` containing:

- Actual application entry points and module boundaries
- Current AI-related code, if any
- Current PowerPoint parsing/export/rendering paths
- Current Math Ink stages and data contracts
- Existing code execution and benchmark services
- Current poll, whiteboard, classroom-share and lesson-pack interfaces
- Existing persistence and project-file formats
- Current test commands and test coverage
- Reusable components and known technical debt
- Proposed extension points, with file paths and reasons

Do not infer implementation details from README text alone.

---

## 2. AI Studio — product definition

### 2.1 User outcome

An educator should be able to describe a teaching or presentation goal in natural language and receive a structured, editable project that can be reviewed, modified, rehearsed, presented, and exported.

Example request:

> Prepare a 50-minute introductory lecture on eigenvalues for first-year applied mathematics students. Include intuition, formal definitions, worked matrix examples, a short live Python demonstration, a misconception check, a poll, speaker notes, and an editable PowerPoint deck.

The system should translate this into a project plan, ask only for genuinely missing essential information, gather sources when needed, create artifacts, validate them, and present a clear review workflow.

### 2.2 Core AI Studio workflow

`User request → Intent and constraints → Plan → Research (if needed) → Content → Pedagogy/design → Artifact specifications → Builders → Validation → Review/edit → Export`

Every stage must produce inspectable intermediate data. Do not rely on one enormous free-form prompt as the entire architecture.

### 2.3 Main workspaces

Implement the smallest coherent UI consistent with the existing ReplSlide design system:

1. **Create** — describe the intended lecture, deck, lesson, code demo, or teaching bundle.
2. **Plan** — inspect objectives, audience, duration, structure, selected artifacts, and source requirements.
3. **Research** — inspect source records, video references, timestamps, claims, and citation status.
4. **Build** — generate and revise selected artifacts.
5. **Preview** — inspect rendered slides, diagrams, code, polls, and lesson documents.
6. **Validate** — see factual, structural, visual, accessibility, and export checks.
7. **Package** — export selected deliverables and project source material.

The UI must make the current task, generated files, validation state, and outstanding user decisions visible. Avoid clutter and oversized decorative controls.

### 2.4 Intent routing

Support at least these intents:

- `presentation`
- `lesson_plan`
- `concept_explanation`
- `code_example`
- `diagram`
- `assessment`
- `poll`
- `research`
- `video_reference`
- `interactive_lesson`
- `complete_teaching_bundle`
- `revise_existing_artifact`

The router should select only the capabilities needed. A request for a short explanation must not automatically generate a PowerPoint deck. A request for a deck should not automatically invoke video research unless the user asks for it or the plan clearly needs sourced media.

### 2.5 User-controlled settings

Allow users to configure, where relevant:

- Audience and assumed prior knowledge
- Subject and learning level
- Lesson/presentation duration
- Teaching depth and technical detail
- Tone and language
- Presentation design theme
- Teaching approach
- Interactivity level
- Output artifact types
- Source/citation requirements
- AI provider/model selection
- Whether external research or external transmission is permitted

Persist settings using existing project/user configuration patterns. Provide sensible defaults and allow partial configuration.

---

## 3. Research and YouTube teaching-methodology workstream

Gemini has access to YouTube research. Use that capability before finalizing the teaching system.

### 3.1 Research objective

Analyze publicly accessible lectures from strong computer science, mathematics, and technical educators, including CS50 / David J. Malan and other relevant instructors. Study multiple lectures, not just one showcase video.

Investigate:

- Motivation and opening hooks
- How prior knowledge is activated
- Concept sequencing
- Analogies and mental models
- Visual reasoning and diagrams
- Live coding and demonstrations
- Worked examples and example variation
- Pacing and cognitive-load management
- Questions and predictions
- Misconception diagnosis
- Transition from intuition to formalism
- Feedback and formative checks
- Recap and retrieval
- Transfer to unfamiliar problems

### 3.2 Evidence discipline

Triangulate video observations with credible educational research, including (where relevant):

- Cognitive load theory
- Retrieval practice
- Worked examples and example fading
- Scaffolding
- Formative assessment
- Feedback design
- Multimedia learning
- Dual coding (without assuming that more visuals are always better)
- Deliberate practice
- Transfer of learning
- Conceptual change and misconception research

Separate direct video observations, interpretations, and research-backed claims. Popularity or entertainment value is not proof of learning effectiveness.

### 3.3 Required research files

Create:

- `docs/ai-studio/research/youtube-teaching-research.md`
- `docs/ai-studio/research/cs50-pedagogical-analysis.md`
- `docs/ai-studio/research/teaching-methodology.md`
- `docs/ai-studio/research/replslide-teaching-design-principles.md`
- `docs/ai-studio/research/research-source-register.md`
- `docs/ai-studio/research/research-summary.md`

For video evidence, record title, creator, URL, timestamp or time range, observed technique, interpretation, and confidence where possible. Do not invent timestamps or quotations. Do not reproduce transcripts, proprietary slides, or distinctive scripts. Extract generalizable teaching principles.

### 3.4 Modality decision rules

Specify when each ReplSlide modality helps learning:

- Slides
- Live code
- Code comparison
- Whiteboard
- Diagrams
- Polls
- Short video references
- Practice exercises
- Speaker notes

The teacher should not use every modality in every lesson. Each must serve an explicit learning objective.

---

## 4. Presentation and native PPTX generation

### 4.1 Design and generation are separate responsibilities

Separate:

- **Presentation design:** audience, narrative, information hierarchy, slide composition, typography, visual language, chart/diagram selection.
- **PPTX construction:** deterministic conversion of a validated deck specification into an editable PowerPoint file.
- **PPTX QA:** structural validation, rendering, visual inspection, and correction.

Do not make a language model directly position every PowerPoint element without a structured specification and validation layer.

### 4.2 External references to inspect

Inspect the current contents and license of each repository before adaptation:

- Rich627/slides-skill — https://github.com/Rich627/slides-skill
- siril9/presentation-skill — https://github.com/siril9/presentation-skill
- hunkim/slide-skill — https://github.com/hunkim/slide-skill
- slidor-style-skill — https://github.com/njh20030605-code/slidor-style-skill

Compare Rich627 and Siril9 as potential generation/workflow references against ReplSlide's actual existing PPTX path. Select one coherent approach or retain ReplSlide's existing engine if it is already the better fit. Do not merge two engines indiscriminately.

### 4.3 Deck specification contract

Define a versioned, machine-validatable `DeckSpec` (JSON or the project's established equivalent). It should represent:

- Deck metadata and intended audience
- Theme and design tokens
- Slide order and stable slide IDs
- Slide type/layout
- Titles, body content, equations, code, tables and charts
- Images/diagrams with provenance and alt text
- Speaker notes
- Build/fragment sequence where supported
- Hidden-slide state
- Video/media references and playback requirements
- Source citations
- Presenter cues or workspace actions where supported

The schema must explicitly distinguish content from presentation geometry. Unknown fields must be handled safely. Include schema versioning and migration strategy.

### 4.4 Editable PPTX requirements

Prefer native editable PowerPoint elements for:

- Text
- Shapes
- Tables
- Charts
- Lines and arrows
- Simple diagrams
- Layouts and visual groupings

Use raster images only when the content genuinely requires them. Do not flatten an entire slide into an image just to make generation easier.

Retain source assets and the DeckSpec so the deck can be regenerated.

### 4.5 PPTX quality gates

Validate:

- File opens and is structurally valid
- Slide count and order
- Hidden-slide metadata
- Build/animation preservation where supported
- Video/media links or embedding behavior
- Speaker notes
- Text and shape overflow
- Element collisions
- Contrast and font size
- Alignment and spacing
- Missing/broken assets
- Repeated or monotonous layouts
- Content omitted or duplicated
- Editability of generated elements

Render slides for visual inspection where available. A successful export alone is not a passing QA result.

### 4.6 Required PPTX demo fixture

Create a reproducible sample deck containing:

- Multiple slides with builds/animations
- At least one hidden slide
- A video/media slide
- Speaker notes, including clearly marked shareable/non-shareable sections if supported by the current notes model
- A chart and a table
- Native editable shapes and text
- A source/citation slide

Document expected behavior with PowerPoint installed and the fallback behavior without PowerPoint.

---

## 5. Teaching and lesson-generation capabilities

AI Studio should be ready for modular skills later, but this phase should first establish the actual product workflows, data contracts, and artifact builders.

### 5.1 Teacher workflow

The teacher should:

1. Establish audience, objective, and prerequisites.
2. Identify likely misconceptions.
3. Choose an explanation sequence.
4. Select examples and demonstrations.
5. Decide which modalities support each learning objective.
6. Create formative checks.
7. Adapt based on learner responses when interaction data is available.
8. End with a recap and a transfer/application task.

It must distinguish content exposure from demonstrated understanding. Do not claim a learner has mastered a topic simply because a lesson or video was generated.

### 5.2 Required lesson artifacts

Support generation of:

- Lesson plan with duration and segment timings
- Learning objectives and prerequisite map
- Instructor notes
- Student-facing explanation
- Worked examples
- Practice exercises
- Poll questions
- Retrieval questions
- Misconception checks
- Answer keys and explanations
- Assessment rubric where appropriate
- Reference/source list

### 5.3 Required teaching modes

Support these as selectable approaches, not rigid templates:

- Intuition-first
- Formal-definition-first
- Worked-example-led
- Socratic/question-led
- Demonstration-led
- Problem-based
- Revision/retrieval session
- Technical workshop

---

## 6. Code, algorithm comparison, runtime and memory analysis

ReplSlide already advertises code execution, an interactive terminal, Problems, Execution Lens, and Complexity Studio. Extend these existing systems.

### 6.1 Code artifact generation

AI Studio may generate or revise code examples in the languages supported by the existing editor/runtime. The initial acceptance fixture must include at least two languages, for example Python and C++.

Each code artifact should include:

- Language and runtime assumptions
- File name and project location
- Purpose and learning objective
- Dependencies
- Input/output contract
- Example inputs and outputs
- Tests or validation cases
- Explanation of important implementation choices
- Known limitations

Generated code must not be executed automatically without the application's existing execution permissions and safety checks.

### 6.2 Algorithm comparison visualizer

Build on Complexity Studio rather than create a second benchmark engine.

Support comparison of alternative implementations/algorithmic styles, including:

- Side-by-side source code
- Input-size and workload selection
- Correctness checks before timing
- Warm-up runs where appropriate
- Repeated measurements
- Median and distribution summaries
- Runtime charts
- Peak memory usage
- Environment/runtime metadata
- Big-O discussion as a theoretical companion to empirical measurements
- Explanation of trade-offs

Do not present one timing result as a universal performance truth. Label machine, interpreter/compiler, version, build mode, input, repetitions, and measurement method. Separate measured data from theoretical complexity claims.

### 6.3 Benchmark acceptance criteria

- Compare only implementations that pass equivalent correctness tests.
- Use repeatable inputs and record the workload.
- Report measurement variability.
- Record runtime and peak-memory method.
- Detect and report failed, timed-out, or invalid runs.
- Avoid misleading comparisons across materially different environments.
- Keep execution isolated according to the current ReplSlide process-execution architecture.

---

## 7. Math Ink / handwriting pipeline — Stage 5 specification

### 7.1 Goal

Improve conversion of handwritten mathematical strokes into clean, useful mathematical notation while preserving the writer's intent.

This is not one problem. It contains two distinct possible Stage 5 tasks:

**A. Symbol/glyph recognition**

Input: timestamped stroke vectors, such as `(x, y, t)` plus pen-state or stroke-boundary data.  
Output: character, symbol, or shape hypotheses with confidence and alternatives.

**B. Stroke geometry correction**

Input: the original or normalized stroke sequence.  
Output: adjusted stroke coordinates or a cleaner vector path while preserving the original symbol identity and, if desired, the user's handwriting style.

Do not confuse character classification with geometry cleanup. A model that recognizes a symbol does not automatically know how to reshape the original strokes correctly.

### 7.2 Required Stage 4/5/6 contract inspection

Gemini must inspect the current Math Ink implementation and document the actual pipeline. Do not assume the stage names or tensor formats match this document.

Create `docs/ai-studio/math-ink-stage5-design.md` describing:

- Current Stage 1–6 behavior and file locations
- Current stroke representation
- Coordinate normalization and resampling
- Pen-up/pen-down representation
- Timestamp handling
- Symbol segmentation assumptions
- Current confidence/error behavior
- Stage 4 output contract
- Stage 6 input/output contract
- Latency and memory baseline
- Test corpus and known failure classes

If the current pipeline differs from the proposed model, adapt the design to the real contracts.

### 7.3 Lightweight model candidates to investigate

Investigate these as candidates, not pre-approved dependencies:

1. **Google ML Kit Digital Ink Recognition**  
   Documentation: https://developers.google.com/ml-kit/vision/digital-ink-recognition  
   Evaluate language/script support, mathematical-symbol coverage, platform support, model delivery, offline behavior, privacy, licensing/terms, latency, and memory on the actual target platform. Do not assume general handwriting support means reliable mathematical notation recognition.

2. **OnlineHTR / online handwriting recognition**  
   Repository reference supplied for investigation: https://github.com/PellelNitram/OnlineHTR  
   Verify repository availability, implementation status, model provenance, license, supported input representation, pretrained checkpoint availability, and reproducibility before considering adoption.

3. **Magenta Sketch-RNN**  
   Repository: https://github.com/magenta/magenta-js  
   Investigate vector-stroke sequence representation and whether its intended task is actually appropriate. Sketch generation is not automatically a handwriting denoiser or mathematical-symbol recognizer. Verify the relevant implementation and checkpoint license.

4. **Small temporal models**  
   Evaluate 1D CNN/TCN and small GRU/BiGRU architectures for sequence-level recognition or pointwise geometry correction. Treat proposed parameter counts, file sizes, RAM usage, and latency as hypotheses to benchmark, not guaranteed performance.

5. **Recognition-independent handwriting enhancement research**  
   Search for peer-reviewed and vendor research on online handwriting enhancement, trajectory correction, and style-preserving stroke cleanup. Verify claims and distinguish research prototypes from deployable libraries.

### 7.4 Model selection decision

Choose based on the intended Stage 5 output:

- If Stage 6 replaces handwriting with a clean font or canonical glyph, use recognition/classification and a symbol-to-rendering path.
- If Stage 6 preserves the user's handwritten appearance, evaluate geometry correction that outputs corrected stroke coordinates.
- A hybrid approach may be justified: recognition proposes symbol identity while a separate constrained geometry model improves the original strokes.

Do not select a model based only on parameter count. Evaluate mathematical-symbol accuracy, stroke fidelity, latency, memory, model size, offline support, portability, license, and failure behavior.

### 7.5 Geometry-preservation constraints

For stroke correction:

- Preserve stroke order and pen-up/pen-down boundaries unless a documented transformation requires otherwise.
- Avoid changing a symbol into a different valid symbol.
- Preserve relative positioning of superscripts, subscripts, fraction bars, radicals, delimiters, and multi-character expressions.
- Keep a copy of the raw input strokes.
- Make correction reversible and expose confidence/uncertainty.
- Do not silently alter low-confidence writing.
- Use bounded corrections and validate geometric plausibility.
- Include an option to retain the original handwriting.

### 7.6 Recognition constraints

For symbol recognition:

- Return top-k hypotheses and calibrated or interpretable confidence where feasible.
- Support ambiguous-symbol alternatives.
- Use mathematical context only as a ranking aid, not as permission to rewrite the user's input without confirmation.
- Test confusable symbols and context-sensitive forms.
- Include an abstain/uncertain outcome.

### 7.7 Benchmark targets

Do not promise fixed latency or memory values before measuring. Establish a reproducible baseline on the actual supported Windows hardware and any intended mobile/web target.

Measure:

- Model file size
- Peak resident memory
- Cold-start and warm inference latency
- Median and tail latency
- Throughput for short and long stroke sequences
- Recognition accuracy by symbol class, if applicable
- Geometry deviation and stroke-fidelity metrics, if applicable
- Performance with and without hardware acceleration
- Behavior under offline conditions

### 7.8 Required Math Ink tests

Build a small, rights-cleared evaluation corpus covering:

- Digits and Latin variables
- Common operators
- Parentheses, brackets, braces
- Fractions and fraction bars
- Superscripts and subscripts
- Roots and radicals
- Greek letters
- Equality/inequality symbols
- Multi-line expressions
- Crossings, retracing, slow strokes, and pen lifts
- Ambiguous or incomplete input

Evaluate both recognition correctness and geometric fidelity separately. Include regression fixtures for all known Math Ink failure cases.

---

## 8. Interactive lesson and classroom integration

AI Studio must produce artifacts that work with ReplSlide's existing classroom capabilities.

### 8.1 Whiteboard

- Generate board-ready diagrams, equations, and step sequences.
- Preserve editable/vector representations where possible.
- Allow the presenter to transfer a selected artifact to the existing whiteboard.
- Do not clear or overwrite existing board content without confirmation.

### 8.2 Polls and questions

- Generate single-choice, multiple-choice, short-answer, and prediction questions where supported.
- Include intended learning objective and explanation.
- Allow the presenter to preview and edit before publishing.
- Use existing Classroom Share and poll infrastructure.
- Do not create a parallel classroom networking implementation.

### 8.3 Video references

- Store title, creator, URL, timestamp/range, description, and source date where available.
- Distinguish an external link from an embedded/downloaded asset.
- Respect copyright and platform restrictions.
- Do not download or redistribute video unless permitted.
- Make it clear when a reference requires internet access.

### 8.4 Lesson packs and explainer clips

Use existing export services where possible. Generated lesson bundles should preserve file structure, references, and attribution. Do not claim that a generated clip contains a video or media asset unless it actually does.

---

## 9. Skill-ready architecture — build interfaces now, author skills later

This implementation phase should make AI Studio ready for modular skills without prematurely bundling a large library of external skills.

### 9.1 Required architecture

Use a clear separation:

- **Orchestrator:** interprets user intent and coordinates tasks.
- **Provider adapters:** official API/provider integrations behind a stable interface.
- **Research layer:** source gathering, citation records, video references.
- **Pedagogy layer:** lesson objectives, instructional sequence, checks for understanding.
- **Design layer:** deck narrative, visual hierarchy, diagram decisions.
- **Artifact specifications:** typed/validated intermediate representations.
- **Artifact builders:** deterministic PPTX, document, code, diagram, and poll generation.
- **Quality layer:** schema, factual, structural, visual, accessibility, and provenance checks.
- **Project integration:** persistence, preview, revision, export, and existing ReplSlide workspace actions.

### 9.2 Skill manifest contract

Define a versioned manifest contract for future skills. At minimum:

- `id`
- `name`
- `version`
- `description`
- `activation_triggers`
- `inputs`
- `outputs`
- `dependencies`
- `required_tools`
- `optional_tools`
- `permissions`
- `external_transmission`
- `license`
- `source`
- `attribution`
- `validation`

The exact file format should follow repository conventions. Include validation and examples. Skills must be independently enabled/disabled and composable.

### 9.3 Future skill families

The later Claude phase is expected to author modular skills in these families:

**Presentation**
- Presentation Design
- Native PPTX Builder
- PPTX Visual QA
- Presentation Storytelling
- Visual Explainer

**Teaching**
- Master Teacher
- Lesson Planner
- Concept Explainer
- Active Learning Designer
- Technical Lesson Designer
- Assessment Designer
- Research & Media Curator

These are future skill deliverables, not a requirement to implement all of their prompt content during this build phase. Implement the contracts and integration points they will need.

### 9.4 External skill/repository references

Inspect before adapting:

- https://github.com/Rich627/slides-skill
- https://github.com/siril9/presentation-skill
- https://github.com/hunkim/slide-skill
- https://github.com/njh20030605-code/slidor-style-skill
- https://github.com/learning-commons-org/agent-skills
- https://github.com/kunbo928/k-teach

For each, verify current repository state, license, notices, dependencies, and whether relevant assets/data have separate licenses. Preserve notices for adapted code. Do not assume every file in a repository is covered by its top-level license.

---

## 10. Provider, privacy, and offline behavior

- Use official APIs or user-configured provider integrations.
- Never treat a consumer web-app login as an API.
- Never ask the user to paste private cookies, session tokens, or account credentials into prompts.
- Show which content will be sent to a provider before external transmission.
- Provide explicit user confirmation for uploading project files, source code, handwriting, or private teaching material.
- Keep local artifact generation and existing core app features available offline.
- Clearly mark features that require a network connection.
- Store API secrets using an appropriate OS credential store; never write secrets to project files, logs, or exported lesson packs.
- Provide cancellation and useful error recovery for provider timeouts and quota failures.

---

## 11. Artifact provenance and editability

Every generated artifact should retain, where applicable:

- Original user request or task summary
- Artifact specification/source
- Model/provider metadata where disclosure is appropriate
- Source references and citations
- Third-party asset provenance
- Creation timestamp
- Validation report
- Revision history or stable IDs

Users must be able to edit generated artifacts in the existing ReplSlide workflow. Avoid outputs that are only a flattened preview or opaque binary when a source representation is practical.

---

## 12. Testing and acceptance

### 12.1 Automated tests

Add or update tests for:

- AI Studio intent routing
- Provider adapter behavior and failure handling
- User consent and external-transmission gates
- Schema validation and versioning
- Skill-manifest validation
- Artifact generation and export
- PPTX structural correctness
- Speaker notes and hidden-slide behavior
- Video/media references
- Code artifact correctness and execution permissions
- Benchmark correctness, timing, and memory reporting
- Math Ink Stage 5 correctness and performance
- Poll and whiteboard integration
- Lesson-pack integration
- Existing feature regression

### 12.2 End-to-end demo project

Create a realistic sample project that demonstrates the product as a whole:

**Presentation deck**
- Several slides with builds
- One hidden slide
- One video/media slide
- Editable text, shapes, chart, and table
- Speaker notes with clearly marked shareable sections

**Code**
- Two languages (for example Python and C++)
- Equivalent implementations of at least one algorithm
- Correctness tests
- Runtime and peak-memory comparison
- Complexity discussion and visual comparison

**Classroom**
- Whiteboard content
- At least one poll
- At least one formative question
- Presenter notes and timing

**Teaching artifacts**
- Lesson plan
- Learning objectives
- Worked example
- Misconception check
- Answer explanation
- Source register

**Math Ink**
- A representative set of handwritten mathematical expressions
- Raw strokes retained
- Stage 5 result
- Stage 6 result
- Confidence/uncertainty behavior
- Measured latency and memory

### 12.3 Pass/fail reporting

For every major capability, provide:

- Test or scripted action
- Expected result
- Actual result
- PASS/FAIL/BLOCKED
- Evidence (test name, output, screenshot, or artifact)
- Known limitation

Run the existing test suite and the repository's verification/package checks. Report exact commands and results. Do not hide failures or change tests merely to make the suite green without preserving the intended behavior.

### 12.4 Definition of done

The AI Studio build is complete only when:

- It is integrated into the actual ReplSlide application.
- It reuses existing services where appropriate.
- It produces real, editable artifacts.
- Generated outputs pass relevant validators.
- The end-to-end demo project works.
- External transmission is explicit and user-controlled.
- Existing offline workflows continue to work.
- Regression tests pass or remaining failures are explicitly documented.
- Technical documentation matches the implementation.
- No placeholder is described as a completed feature.

---

## 13. Required implementation documentation

Create or update:

- `docs/ai-studio/REPOSITORY_RECONNAISSANCE.md`
- `docs/ai-studio/ARCHITECTURE.md`
- `docs/ai-studio/ARTIFACT_CONTRACTS.md`
- `docs/ai-studio/PROVIDER_INTEGRATION.md`
- `docs/ai-studio/PRIVACY_AND_PERMISSIONS.md`
- `docs/ai-studio/PPTX_PIPELINE.md`
- `docs/ai-studio/TEACHING_PIPELINE.md`
- `docs/ai-studio/MATH_INK_STAGE5_DESIGN.md`
- `docs/ai-studio/TEST_PLAN_AND_RESULTS.md`
- `docs/ai-studio/THIRD_PARTY_PROVENANCE.md`
- `docs/ai-studio/IMPLEMENTATION_REPORT.md`

Keep this master specification as the top-level product/build reference. If implementation reveals a necessary deviation, record the reason, affected requirement, and decision in the architecture/decision log rather than silently ignoring the specification.

---

## 14. Final handoff to Claude — later skill-building phase

When Gemini completes the build, Claude must be given:

1. This master specification.
2. The final repository reconnaissance report.
3. The actual AI Studio architecture and artifact contracts.
4. The YouTube teaching research dossier.
5. The final teaching methodology and CS50 analysis.
6. The actual PPTX pipeline and QA documentation.
7. The Math Ink Stage 5 design and benchmark report.
8. The sample end-to-end project and test results.
9. Third-party license/provenance documentation.

Claude's task is then to author the modular skill files against the implemented interfaces. Claude must inspect the actual code and tests before writing integration assumptions. It must not invent tools, APIs, schemas, or features that do not exist.

### Final principle

**Build the product capabilities and stable contracts first. Build the skills on top of the real product second.**

The skills should make ReplSlide's capabilities easier to invoke and compose; they should not become a substitute for reliable artifact builders, validation, application logic, or tested integrations.
