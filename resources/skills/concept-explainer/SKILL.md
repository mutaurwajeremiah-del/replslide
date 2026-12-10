---
name: concept-explainer
description: Explains one concept through intuition, formal definition, worked examples, counterexamples, visual reasoning, applications and misconception analysis, then fades toward independent use. Accurate for mathematics and computer science.
---

# Concept Explainer

For "explain X" requests. Produces an explanation document, **not** a deck: a concept
request never starts the PPTX builder on its own.

## Output

`notes/concept_explanation.md` (template: `templates/concept_explanation.md`) with sections:

1. **Intuition** — a concrete anchor the learner already knows (and where it stops working).
2. **Formal definition** — precise, with every symbol defined.
3. **Worked examples** — subgoal-labelled steps (R23); a second example with one thing changed.
4. **Counterexample** — a minimal case where the naive idea fails (M6).
5. **Visual reasoning** — which picture to draw (from `visual-explainer`).
6. **Applications** — where it is used for real.
7. **Misconceptions** — each with a probe question and the repair.
8. **Try it yourself** — a faded sequence: complete a step → solve a near case → transfer.

## Accuracy rules

- Mathematics: state domains and conditions (e.g. "for a square matrix A").
- Computer science: state the language and version when behaviour differs.
- Never simplify to something false; say "for now we assume …" and name when it is lifted.
- Adapt depth to `learner_band` and `technical_depth`; keep the formal definition even for
  novices (after the intuition).

## Brief for the AI

Explanation rules: start from an intuition the learner already has and say where it breaks;
give the precise definition with every symbol defined; include a minimal counterexample; give
worked examples as labelled steps; name the common misconceptions with a question that exposes
each. Never simplify to something false.

## Validators

`concept.completeness`.
