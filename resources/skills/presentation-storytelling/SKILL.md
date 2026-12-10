---
name: presentation-storytelling
description: Narrative structure for lectures, technical talks, product, research, tutorial, workshop and demo presentations — and the judgement to skip storytelling when a concise reference is better.
---

# Presentation Storytelling

Owns the *order* of ideas: what question opens the talk, how each slide earns the next,
and what the audience should be able to say at the end.

## Pick the arc from `presentation_style`

| Style | Arc (see `references/arcs.md`) |
|---|---|
| `academic_lecture` | Question → why it is hard → model → worked example → check → compression |
| `technical` | Problem → constraints → design → evidence (numbers) → trade-offs → decision |
| `product` | Situation → pain → what changes → proof → how to start |
| `research` | Gap → question → method → result → limits → implication |
| `tutorial` | Goal → setup → steps with checkpoints → common errors → next step |
| `workshop` | Goal → short demo → guided task → debrief → independent task → wrap-up |
| `demonstration` | What you will see → prediction → demo → what happened and why |
| `concise_reference` | **No story.** Definition → syntax/table → examples → pitfalls |
| `auto` | Lecture arc for teaching requests, technical arc otherwise |

## Rules

- The slide titles alone, read in order, must tell the whole story.
- Open with a question or a tension, not with an agenda of headings — except for
  `concise_reference`, where the reader wants the table, not the hook.
- One closing slide states the single sentence to remember (the lesson's structural
  compression). No "Thank you / Questions?" slide.
- 3–4 main points; more are not remembered.
- Do not force a narrative onto reference material, API docs or a cheat sheet.

## What the app does with it

When a deck is built, this skill (offline, deterministic):
- adds a **"Today's question"** slide after the title for lecture/tutorial/workshop styles
  when the deck has more than six slides and objectives exist;
- makes sure a **"Key takeaway"** closing slide exists before the citations (unless the
  style is `concise_reference` or the setting `require_closing` is off).

## Brief for the AI

Structure: open with the question or tension the audience cares about; 3-4 main points in an
order where each one needs the previous; end with one sentence the audience should remember.
Skip the story and go straight to definitions and examples when the request is a quick
reference or cheat sheet.

## Validators

`story.arc`.
