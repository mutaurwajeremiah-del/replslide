# Gated lesson phases

Summarised from `docs/ai-studio/research/replslide-teaching-design-principles.md` §4 (project
dossier, not re-checked). ReplSlide's offline planner (`pedagogy_engine.build_lesson_plan`)
implements the seven phases below as `LessonSegment`s.

| Phase | Purpose | Gate to move on |
|---|---|---|
| p1 Calibrate | 1–2 item diagnostic; activate prior knowledge | learner band confirmed |
| p2 Impasse | Contrasting cases: the old method fails on case B | learner says why it fails |
| p3 Model | Notional machine / concrete model, hand-traced | learner traces the minimal case |
| p4 Formalise | Subgoal-labelled code or derivation, prediction before each run | learner predicts a 1-change variation |
| p5 Misconception test | Poll with misconception-mapped options; branch on results | majority correct or counterexample diagnosed |
| p6 Practice | Faded ladder: trace → Parsons → completion → bug-hunt → synthesis | target rung reached with feedback |
| p7 Transfer | One-sentence compression + far-transfer question | invariant stated or transfer solved |

Branching after a poll (hypothesis, R10/R37): under ~30 % correct → reteach one tier lower;
~30–70 % → peers defend answers, re-poll, debrief; over ~70 % → 30-second debrief, continue.

Live-demo failure: classify the error as relevant (use it: freeze, ask for diagnosis) or
incidental (name it a typo, fix in seconds, return to the thread).
