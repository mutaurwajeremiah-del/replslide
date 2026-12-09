# Math Ink Stage 5 design

Spec reference: §7.

## What Stage 5 is

Stage 5 is an offline, Qt-free layer in `domain/math_ink_stage5.py`, orchestrated by `application/math_ink_stage5_service.py`. It has two parts:

- **5A, `GeometricMathRecogniser`**, which implements the existing `Recogniser` protocol from `domain/math_ink.py`:
  - Strokes are resampled to 24 points, normalised and grouped into clusters.
  - Each cluster is matched against built-in stroke templates: digits, Latin variables, operators, delimiters, Greek letters, and equality and inequality signs.
  - Layout rules handle fractions (horizontal bars), radicals, superscripts and subscripts, and multiple lines.
  - The output is ranked LaTeX candidates with a confidence. Below 0.45 it **abstains**, so the next recogniser or the teacher decides.
- **5B, `StrokeGeometryCorrector`**: bounded, reversible smoothing and line snapping. The raw strokes are always kept, and **Keep original** (`ai_studio.math_ink_keep_original`) turns the correction off.

`MathInkStage5Pipeline.process(ink, keep_original=...)` returns:

- the ranked result and the LaTeX check (`latex_problems`), which is the existing Stage 6 validation;
- the geometry result with its maximum deviation;
- latency and, optionally, peak memory.

## Integration

- At start-up, `WorkspaceController` registers `GeometricMathRecogniser` *first* in the Math Ink recogniser chain, when `ai_studio.math_ink_stage5_enabled` is on (the default) and the app is not in safe mode.
- The Math Ink dialog shows **Clean strokes** and **Revert** only when the pipeline exists.
- **NumPy is optional.** Stage 5 imports NumPy, which ships with matplotlib in the packaged app but is not listed in `requirements.txt`. The import now happens inside a `try` at start-up. Without NumPy, the app starts, logs a warning, and Math Ink runs on the earlier stages (`test_controller_starts_without_numpy_and_skips_stage5`).

## Model choice (spec §7.3–7.4)

The baseline chose a template-matching recogniser over a learned model. It needs no model download or mobile SDK, no network, and only about 27 KB of source (`model_footprint_bytes` 26,641). It also abstains predictably.

The spec asks for lightweight learned candidates to be investigated and compared. That comparison was **not carried out** in this rebuild, so this choice is recorded as a deviation, not as a reviewed decision.

## Measured results (`tools/benchmark_math_ink_stage5.py`, this machine, 2026-12-09)

| Measure | Value |
|---|---|
| Cold start (first sample) | 100.2 ms, 1,030 KB peak |
| Warm median / p95 | 9.4 ms / 18.7 ms |
| 1,500-point stroke | 136.6 ms, 182 KB peak |
| Geometry deviation | mean 0.020, ceiling 0.06 (normalised units) |
| Corpus accuracy | 42 / 42 across 11 categories |

**Read the accuracy with care.** The evaluation corpus (`domain/math_ink_corpus.py`) is synthetic: it is generated from the same stroke templates the recogniser matches against, with small perturbations. 42/42 shows the pipeline is wired correctly and is stable under small noise. It is **not** evidence of accuracy on real handwriting.

The demo (`tools/build_ai_studio_demo.py`) records 12 samples with their raw strokes, Stage 5 result, confidence, latency and memory in `math_ink/stage5_demo_results.json`.

## Not verified

- Recognition of real teachers' handwriting: no rights-cleared real corpus was available.
- Pen and touch input on the classroom display.
