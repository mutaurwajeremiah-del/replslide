# Teaching pipeline

## 1. Routing (`application/ai_studio/router.py`)

The router classifies the request into one of 12 intents:

- presentation, lesson plan, concept explanation, code example;
- diagram, assessment, poll, research, video reference;
- interactive lesson, complete teaching bundle, revise existing artifact.

Rules:

- Keywords match whole words only, so "poll" does not match "polling", and "C++" is handled.
- The intent decides the modules: pedagogy, notes, deck, design, code, diagram, whiteboard, poll, assessment, research or video reference. Video and research modules are added only when the prompt asks for them.
- The topic comes from the prompt (`_infer_topic_title`). For example:
  - "lecture on eigenvalues for first-year students" gives "Eigenvalues";
  - "Explain how to decode base64" gives "Decode base64".

  A prompt too short to name a topic (under 8 characters) gets a missing-info question with no default answer. The baseline pre-filled that answer with an eigenvalues topic.
- A duration in the prompt ("45-minute", "30 mins") overrides the default and is clamped to 5–240 minutes.

## 2. Lesson plan (`application/ai_studio/pedagogy_engine.py`)

The offline scaffold has seven phases, with time shares of 8/14/18/20/14/18/8 % of the duration:

1. anchor question;
2. contrasting cases;
3. tiered explanation;
4. worked example;
5. misconception check;
6. retrieval and poll;
7. compression and far transfer.

Two topics have hand-written content: **eigenvalues** and **searching/algorithms**. Any other topic gets a generic scaffold built from the topic name. The teacher must edit it, or use a provider to draft the outline (see [PROVIDER_INTEGRATION.md](PROVIDER_INTEGRATION.md)).

`lint_pedagogy` flags lessons with these problems:

- no objectives or segments;
- long monologue stretches;
- expertise reversal for advanced learners;
- scaffolds that never fade;
- filler or untagged distractors;
- a missing closing compression.

## 3. Research (`application/ai_studio/research_library.py`)

There is no network access. The lesson gets:

- five teaching-method references, all marked unverified at run time:
  - Crouch & Mazur 2001 (peer instruction);
  - Schwartz & Bransford 1998 (a time for telling);
  - Roediger & Karpicke 2006 (testing effect);
  - Sweller et al. 1998 (cognitive architecture and instructional design);
  - Atkinson et al. 2000 (learning from worked examples);
- any YouTube or Vimeo link the teacher typed, with its `t=` start time.

One `ClaimRecord` with status `unverified` records that nothing was checked against live sources.

The research dossier supplied with the spec is kept under [research/](research/) as reference material with a provenance header. The app does not read it.

## 4. Artifacts (`application/ai_studio/builders.py`)

- **Lesson notes** (`notes/ai_studio_lesson.md`) contain:
  - objectives, segments with timing and prediction prompts;
  - worked examples with answers and rubrics;
  - misconception checks, polls and formative questions;
  - references, each marked unverified, then the compression and the far-transfer prompt.
- **Code:** equivalent Python and C++ programs with correctness tests:
  - Eigenvalues get power iteration on the n×n tridiagonal (2, −1) matrix. It prints the dominant eigenvalue, and input 8 gives 3.879385 = 2 + 2cos(π/9).
  - Other topics get the binary-search vs linear-scan sample.

  The baseline's power iteration started from a vector orthogonal to the dominant eigenvector for even n, so it printed the wrong value. It now starts from vᵢ = i+1 and runs 400 steps. Both languages are compiled or run in tests.
- **Complexity study:** the two programs are registered with Complexity Studio (`BenchmarkService`) for runtime and peak-memory comparison.
- **Diagram:** exported to a whiteboard board file.
- **Deck:** a `DeckSpec` and a `.pptx`; see [PPTX_PIPELINE.md](PPTX_PIPELINE.md).
- **Lesson and student pack:** a zip containing the README, slide outline, PPTX, starter code and toolchain notes.

## 5. Validate and revise

`validate_all` combines:

- provider outline issues;
- `SOURCES_UNVERIFIED`;
- the pedagogy lint;
- DeckSpec validation;
- PPTX QA.

The Validate tab lists them. Single slides can be revised from the Preview tab, which bumps the artifact revision. Revisions are stored under `.pw/ai_studio/`.
