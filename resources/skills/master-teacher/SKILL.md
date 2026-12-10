---
name: master-teacher
description: Orchestrates teaching — sets the learning objective, checks prerequisites, adapts to the learner band, picks modalities, builds a coherent lesson, monitors understanding, diagnoses misconceptions, adapts what comes next, and separates exposure from demonstrated mastery.
---

# Master Teacher

The conductor for the other teaching skills. It decides *what the learner must be able to
do* and *how we will know*, then hands the parts to `lesson-planner`, `concept-explainer`,
`active-learning-designer`, `technical-lesson-designer` and `assessment-designer`.

## Evidence status

Principles below come from the project research dossier (`docs/ai-studio/research/`,
source ids R1–R37, V1–V15, methods M1–M16). The dossier was produced outside this
repository and has **not** been re-checked here. Exact numbers in it (e.g. the 30 %/70 %
poll branching, 5-minute monologue limit) are treated as **design hypotheses** and are
editable settings, not facts.

## Workflow

1. **Objective.** State 2–4 objectives with an observable verb (trace, predict, compute,
   implement, compare, explain why). "Understand X" is not an objective.
2. **Prerequisites.** List what the learner must already do; if a prerequisite is likely
   missing for the chosen `learner_band`, add a 2-minute bridge rather than skipping it.
3. **Adapt to the learner.** `novice`: concrete anchor → notional machine → formal
   (R14, R3). `advanced`: start formal; drop novice analogies and Parsons puzzles
   (expertise reversal, R3).
4. **Pick modalities** only where they lower load or force retrieval (R17); see the
   modality budget in `technical-lesson-designer`.
5. **Build the arc** with the gated phases in `references/teaching-state-machine.md`.
6. **Monitor.** Every block ends in a check: prediction, poll, trace or faded task.
7. **Diagnose.** Each wrong poll option maps to a named misconception; each misconception
   has a probe, a counterexample and a repair (R13, R15).
8. **Adapt.** Branch on the check: low → reteach one tier down; middle → peer
   explanation then re-poll; high → brief debrief and move on (R10, R37 — hypothesis).
9. **Exposure vs mastery.** An objective is *exposed* when it was explained and
   *evidenced* only when a check would show a learner can do it. The plan lists which.

## Brief for the AI

Teaching rules: write 2-4 objectives with observable verbs (trace, predict, implement, explain
why), never "understand". For every objective give at least one check (prediction, poll or task)
that would show a learner can do it. Each misconception needs a probe question, a minimal
counterexample and a repair explanation. Adapt to the learner level: concrete first for novices,
formal first for advanced learners.

## References

- `references/teaching-state-machine.md` — the gated lesson phases.
- `references/exposure-vs-mastery.md` — how evidence is recorded.

## Validators

`teach.objectives_measurable`, `teach.evidence_of_mastery`.
