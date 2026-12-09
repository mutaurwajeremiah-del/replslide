"""Math Ink Stage 5: offline geometric symbol/expression recogniser & stroke geometry corrector.

Qt-free. Pure Python + NumPy (MIT-compatible, zero external network or mobile-SDK dependencies).
Separates:
  - Stage 5A: GeometricMathRecogniser (Recogniser protocol) -> ranked LaTeX hypotheses + abstain
  - Stage 5B: StrokeGeometryCorrector -> bounded, reversible stroke smoothing & line-snapping
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from domain.math_ink import Candidate, Ink, InkStroke, Point

_RESAMPLE_N = 24
_DEFAULT_ABSTAIN_THRESHOLD = 0.45


def _resample_np(pts: Sequence[Point], n: int = _RESAMPLE_N) -> np.ndarray:
    arr = np.asarray(pts, dtype=np.float64)
    if len(arr) == 0:
        return np.zeros((n, 2), dtype=np.float64)
    if len(arr) == 1:
        return np.repeat(arr, n, axis=0)
    diffs = np.diff(arr, axis=0)
    segs = np.hypot(diffs[:, 0], diffs[:, 1])
    total = float(np.sum(segs))
    if total <= 1e-9:
        return np.repeat(arr[:1], n, axis=0)
    cum = np.concatenate(([0.0], np.cumsum(segs)))
    targets = np.linspace(0.0, total, n)
    xs = np.interp(targets, cum, arr[:, 0])
    ys = np.interp(targets, cum, arr[:, 1])
    return np.column_stack((xs, ys))


def _normalize_group_strokes(stks: Sequence[np.ndarray]) -> List[np.ndarray]:
    if not stks:
        return []
    all_pts = np.vstack(stks)
    mn = all_pts.min(axis=0)
    mx = all_pts.max(axis=0)
    span = max(float(mx[0] - mn[0]), float(mx[1] - mn[1]), 1e-6)
    cx = float(mx[0] + mn[0]) * 0.5
    cy = float(mx[1] + mn[1]) * 0.5
    return [
        np.column_stack(((arr[:, 0] - cx) / span + 0.5, (arr[:, 1] - cy) / span + 0.5))
        for arr in stks
    ]


def _bbox(strokes: Sequence[InkStroke]) -> Tuple[float, float, float, float]:
    pts = [p for s in strokes for p in s.points]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _stroke_bbox(s: InkStroke) -> Tuple[float, float, float, float]:
    xs = [p[0] for p in s.points]
    ys = [p[1] for p in s.points]
    return min(xs), min(ys), max(xs), max(ys)


def _aspect_feature(strokes: Sequence[InkStroke]) -> float:
    x0, y0, x1, y1 = _bbox(strokes)
    raw_w = max(x1 - x0, 0.0)
    raw_h = max(y1 - y0, 0.0)
    span = max(raw_w, raw_h, 1e-5)
    w = max(raw_w, 0.08 * span)
    h = max(raw_h, 0.08 * span)
    return math.log(w / h)


def _arc_points(cx: float, cy: float, rx: float, ry: float, a0_deg: float, a1_deg: float, steps: int = 24) -> Tuple[Point, ...]:
    angles = np.linspace(math.radians(a0_deg), math.radians(a1_deg), steps)
    return tuple((cx + rx * math.cos(a), cy + ry * math.sin(a)) for a in angles)


def _poly(pts: Sequence[Tuple[float, float]]) -> Tuple[Point, ...]:
    return tuple((float(x), float(y)) for x, y in pts)


def _build_templates() -> List[Tuple[str, List[Tuple[Point, ...]], float]]:
    """Build canonical geometric prototype templates (latex, strokes, expected_log_aspect)."""
    # Coordinates in a conceptual unit box [0,1]x[0,1], y growing downwards.
    templates: List[Tuple[str, List[Tuple[Point, ...]], float]] = [
        # Digits
        ("0", [_arc_points(0.5, 0.5, 0.32, 0.45, -90, 270)], -0.35),
        ("1", [_poly([(0.5, 0.05), (0.5, 0.95)])], -1.8),
        ("1", [_poly([(0.3, 0.2), (0.5, 0.05), (0.5, 0.95)])], -1.1),
        ("2", [_poly([(0.2, 0.25), (0.5, 0.05), (0.8, 0.25), (0.2, 0.95), (0.85, 0.95)])], -0.4),
        ("3", [_poly([(0.25, 0.1), (0.75, 0.25), (0.4, 0.5), (0.78, 0.75), (0.25, 0.92)])], -0.45),
        ("4", [_poly([(0.3, 0.1), (0.2, 0.6), (0.8, 0.6)]), _poly([(0.68, 0.1), (0.68, 0.95)])], -0.35),
        ("5", [_poly([(0.78, 0.08), (0.25, 0.08), (0.25, 0.48), (0.75, 0.58), (0.72, 0.88), (0.22, 0.92)])], -0.4),
        ("6", [_poly([(0.65, 0.08), (0.25, 0.45), (0.28, 0.88), (0.72, 0.88), (0.72, 0.55), (0.25, 0.58)])], -0.4),
        ("7", [_poly([(0.2, 0.1), (0.8, 0.1), (0.4, 0.95)])], -0.35),
        ("8", [_poly([(0.5, 0.48), (0.22, 0.24), (0.5, 0.05), (0.78, 0.24), (0.5, 0.48), (0.2, 0.74), (0.5, 0.95), (0.8, 0.74), (0.5, 0.48)])], -0.45),
        ("9", [_poly([(0.72, 0.3), (0.5, 0.08), (0.25, 0.28), (0.5, 0.5), (0.74, 0.32), (0.68, 0.95)])], -0.4),
        # Operators & relations
        ("+", [_poly([(0.1, 0.5), (0.9, 0.5)]), _poly([(0.5, 0.1), (0.5, 0.9)])], 0.0),
        ("-", [_poly([(0.1, 0.5), (0.9, 0.5)])], 2.0),
        ("=", [_poly([(0.1, 0.35), (0.9, 0.35)]), _poly([(0.1, 0.65), (0.9, 0.65)])], 0.8),
        ("\\neq", [_poly([(0.1, 0.35), (0.9, 0.35)]), _poly([(0.1, 0.65), (0.9, 0.65)]), _poly([(0.75, 0.1), (0.25, 0.9)])], 0.0),
        ("<", [_poly([(0.8, 0.15), (0.2, 0.5), (0.8, 0.85)])], -0.2),
        (">", [_poly([(0.2, 0.15), (0.8, 0.5), (0.2, 0.85)])], -0.2),
        ("\\le", [_poly([(0.8, 0.1), (0.2, 0.4), (0.8, 0.7)]), _poly([(0.2, 0.88), (0.8, 0.88)])], -0.15),
        ("\\ge", [_poly([(0.2, 0.1), (0.8, 0.4), (0.2, 0.7)]), _poly([(0.2, 0.88), (0.8, 0.88)])], -0.15),
        ("\\times", [_poly([(0.15, 0.15), (0.85, 0.85)]), _poly([(0.85, 0.15), (0.15, 0.85)])], 0.0),
        # Delimiters
        ("(", [_arc_points(0.7, 0.5, 0.35, 0.46, 120, 240)], -1.1),
        (")", [_arc_points(0.3, 0.5, 0.35, 0.46, -60, 60)], -1.1),
        ("[", [_poly([(0.7, 0.05), (0.3, 0.05), (0.3, 0.95), (0.7, 0.95)])], -1.0),
        ("]", [_poly([(0.3, 0.05), (0.7, 0.05), (0.7, 0.95), (0.3, 0.95)])], -1.0),
        ("\\{", [_poly([(0.7, 0.05), (0.45, 0.15), (0.45, 0.42), (0.25, 0.5), (0.45, 0.58), (0.45, 0.85), (0.7, 0.95)])], -0.9),
        ("\\}", [_poly([(0.3, 0.05), (0.55, 0.15), (0.55, 0.42), (0.75, 0.5), (0.55, 0.58), (0.55, 0.85), (0.3, 0.95)])], -0.9),
        # Latin variables
        ("x", [_poly([(0.18, 0.22), (0.50, 0.50), (0.18, 0.80)]), _poly([(0.82, 0.22), (0.48, 0.50), (0.82, 0.80)])], 0.0),
        ("y", [_poly([(0.2, 0.15), (0.5, 0.55)]), _poly([(0.8, 0.15), (0.25, 0.95)])], -0.25),
        ("z", [_poly([(0.15, 0.2), (0.85, 0.2), (0.15, 0.85), (0.85, 0.85)])], 0.0),
        ("a", [_poly([(0.72, 0.32), (0.42, 0.25), (0.22, 0.55), (0.45, 0.85), (0.72, 0.55), (0.78, 0.85)])], 0.0),
        ("b", [_poly([(0.22, 0.05), (0.22, 0.9), (0.65, 0.9), (0.75, 0.65), (0.55, 0.48), (0.22, 0.55)])], -0.45),
        ("c", [_arc_points(0.6, 0.5, 0.35, 0.35, 45, 315)], -0.2),
        ("n", [_poly([(0.2, 0.88), (0.2, 0.25), (0.5, 0.2), (0.8, 0.35), (0.8, 0.88)])], 0.0),
        ("i", [_poly([(0.5, 0.38), (0.5, 0.92)]), _poly([(0.5, 0.10), (0.5, 0.14)])], -1.3),
        # Greek letters
        ("\\alpha", [_poly([(0.82, 0.25), (0.45, 0.78), (0.18, 0.55), (0.42, 0.22), (0.82, 0.78)])], 0.0),
        ("\\beta", [_poly([(0.25, 0.95), (0.25, 0.1), (0.68, 0.18), (0.42, 0.45), (0.74, 0.65), (0.3, 0.82)])], -0.45),
        ("\\lambda", [_poly([(0.2, 0.1), (0.82, 0.9)]), _poly([(0.52, 0.52), (0.18, 0.9)])], -0.2),
        ("\\pi", [_poly([(0.12, 0.25), (0.88, 0.25)]), _poly([(0.34, 0.25), (0.34, 0.9)]), _poly([(0.66, 0.25), (0.66, 0.9)])], 0.1),
        ("\\theta", [_arc_points(0.5, 0.5, 0.32, 0.44, -90, 270), _poly([(0.18, 0.5), (0.82, 0.5)])], -0.35),
        ("\\Sigma", [_poly([(0.82, 0.1), (0.18, 0.1), (0.55, 0.5), (0.18, 0.9), (0.82, 0.9)])], -0.25),
        # Radical sign
        ("\\sqrt", [_poly([(0.1, 0.58), (0.25, 0.92), (0.48, 0.12), (0.95, 0.12)])], 0.15),
    ]
    return templates


_TEMPLATES_RAW = _build_templates()
_COMPILED_TEMPLATES: List[Tuple[str, List[np.ndarray], float]] = [
    (sym, _normalize_group_strokes([_resample_np(s) for s in stks]), asp)
    for sym, stks, asp in _TEMPLATES_RAW
]


def _stroke_dist(a: np.ndarray, b: np.ndarray) -> float:
    d_fwd = float(np.mean(np.linalg.norm(a - b, axis=1)))
    d_rev = float(np.mean(np.linalg.norm(a - b[::-1], axis=1)))
    return min(d_fwd, d_rev)


def _classify_cluster(strokes: Sequence[InkStroke]) -> Tuple[List[Candidate], bool]:
    """Classify a single clustered symbol into ranked Candidate hypotheses."""
    if not strokes:
        return [], True
    x0, y0, x1, y1 = _bbox(strokes)
    scale = max(x1 - x0, y1 - y0, 1e-6)
    cx = (x0 + x1) * 0.5
    cy = (y0 + y1) * 0.5
    norm_strokes: List[np.ndarray] = []
    for s in strokes:
        res = _resample_np(s.points)
        norm_pts = np.column_stack(((res[:, 0] - cx) / scale + 0.5, (res[:, 1] - cy) / scale + 0.5))
        norm_strokes.append(norm_pts)
    asp = _aspect_feature(strokes)
    n_stks = len(norm_strokes)

    # Check if very short incomplete dot/flick
    total_len = sum(s.length() for s in strokes)
    if total_len < 1e-4 and n_stks == 1:
        return [Candidate(".", 0.35)], True

    best_by_sym: Dict[str, float] = {}
    for sym, t_stks, t_asp in _COMPILED_TEMPLATES:
        # Handle retraced/extra strokes smoothly with penalty rather than hard fail
        if len(t_stks) == n_stks:
            d1 = sum(_stroke_dist(a, b) for a, b in zip(norm_strokes, t_stks)) / n_stks
            d2 = (
                sum(_stroke_dist(a, b) for a, b in zip(reversed(norm_strokes), t_stks)) / n_stks
                if n_stks == 2
                else d1
            )
            shape_dist = min(d1, d2)
        else:
            # Merge strokes or allow penalty for retracing
            merged = np.vstack(norm_strokes)
            merged_res = _resample_np([tuple(p) for p in merged])  # type: ignore[arg-type]
            t_merged = _resample_np([tuple(p) for p in np.vstack(t_stks)])  # type: ignore[arg-type]
            shape_dist = _stroke_dist(merged_res, t_merged) + 0.16 * abs(len(t_stks) - n_stks)

        asp_pen = 0.08 * abs(asp - t_asp)
        score = shape_dist + asp_pen
        if sym not in best_by_sym or score < best_by_sym[sym]:
            best_by_sym[sym] = score

    ranked_scores = sorted(best_by_sym.items(), key=lambda kv: kv[1])[:5]
    # Convert distances into calibrated probabilities/confidences
    logits = [math.exp(-4.2 * dist) for _, dist in ranked_scores]
    denom = sum(logits) or 1.0
    cands: List[Candidate] = []
    for (sym, dist), lg in zip(ranked_scores, logits):
        # Penalize high absolute geometric mismatch so garbage/ambiguous strokes get low confidence
        raw_fit = max(0.0, min(1.0, math.exp(-2.8 * max(0.0, dist - 0.06))))
        rel_prob = lg / denom
        conf = round(max(0.05, min(0.99, 0.55 * raw_fit + 0.45 * rel_prob)), 4)
        cands.append(Candidate(sym, conf))
    cands.sort(key=lambda c: (-c.confidence, c.latex))
    abstain = not cands or cands[0].confidence < _DEFAULT_ABSTAIN_THRESHOLD
    return cands, abstain


def _is_horizontal_bar(s: InkStroke) -> bool:
    x0, y0, x1, y1 = _stroke_bbox(s)
    w = x1 - x0
    h = y1 - y0
    return w > 1e-4 and (h / w) < 0.25 and (s.length() / max(w, 1e-6)) < 1.25


def _looks_like_radical(s: InkStroke) -> bool:
    if len(s.points) < 3:
        return False
    x0, y0, x1, y1 = _stroke_bbox(s)
    w, h = x1 - x0, y1 - y0
    if w < 1e-4 or h < 1e-4:
        return False
    # Check V-dip followed by upper-right horizontal roof
    ys = [p[1] for p in s.points]
    max_y_idx = max(range(len(ys)), key=lambda i: ys[i])
    return 0 < max_y_idx < len(s.points) - 1 and (s.points[-1][1] - y0) < 0.25 * h and (s.points[-1][0] - s.points[max_y_idx][0]) > 0.35 * w


def _cluster_strokes(strokes: Sequence[InkStroke]) -> List[List[InkStroke]]:
    """Group strokes belonging to the same symbol (crossings, =, i-dot, \\neq, \\le)."""
    if not strokes:
        return []
    boxes = [_stroke_bbox(s) for s in strokes]
    groups: List[List[int]] = []
    for idx, b in enumerate(boxes):
        x0, y0, x1, y1 = b
        w = max(x1 - x0, 1e-4)
        h = max(y1 - y0, 1e-4)
        merged = False
        for g in groups:
            gx0 = min(boxes[j][0] for j in g)
            gy0 = min(boxes[j][1] for j in g)
            gx1 = max(boxes[j][2] for j in g)
            gy1 = max(boxes[j][3] for j in g)
            gw = max(gx1 - gx0, 1e-4)
            gh = max(gy1 - gy0, 1e-4)
            # Never merge strokes inside a radical hook into the radical glyph
            if (len(g) == 1 and _looks_like_radical(strokes[g[0]])) or _looks_like_radical(strokes[idx]):
                continue
            h_overlap = min(x1, gx1) - max(x0, gx0)
            v_gap = max(0.0, max(y0 - gy1, gy0 - y1))
            # Two parallel horizontal bars of similar width -> '=' (or part of '\neq')
            both_hbars = _is_horizontal_bar(strokes[idx]) and any(_is_horizontal_bar(strokes[j]) for j in g)
            if both_hbars:
                ratio = min(w, gw) / max(w, gw)
                if h_overlap > 0.35 * min(w, gw) and ratio >= 0.6 and v_gap <= 0.85 * max(w, gw):
                    g.append(idx)
                    merged = True
                    break
                continue
            # Do NOT merge a numerator/denominator into a wide fraction bar
            if len(g) == 1 and _is_horizontal_bar(strokes[g[0]]) and w < 0.6 * gw and v_gap > 0.05 * gw:
                continue
            if _is_horizontal_bar(strokes[idx]) and gw < 0.6 * w and v_gap > 0.05 * w:
                continue
            if h_overlap > -0.15 * min(w, gw) and v_gap < 0.65 * max(h, gh, 0.35 * min(w, gw)):
                g.append(idx)
                merged = True
                break
        if not merged:
            groups.append([idx])
    return [[strokes[i] for i in g] for g in groups]


def _parse_expression_strokes(strokes: Sequence[InkStroke]) -> Tuple[List[Candidate], bool, List[str]]:
    """Recognize an expression (fractions, sup/sub, radicals, multi-line) from normalized Ink."""
    if not strokes:
        return [], True, []
    # Check multi-line split via wide vertical gaps across stroke bounding boxes
    sorted_y = sorted([(i, _stroke_bbox(s)) for i, s in enumerate(strokes)], key=lambda t: t[1][1])
    lines: List[List[InkStroke]] = []
    cur_line: List[InkStroke] = []
    cur_max_y = -1.0
    heights = [b[3] - b[1] for _, b in sorted_y if b[3] - b[1] > 0.02]
    med_h = float(np.median(heights)) if heights else 0.2
    for idx, b in sorted_y:
        if cur_line and b[1] > cur_max_y + max(0.18, 0.9 * med_h):
            # Could be fraction numerator/denominator or multi-line; check if any horizontal bar separates them
            lines.append(cur_line)
            cur_line = []
            cur_max_y = -1.0
        cur_line.append(strokes[idx])
        cur_max_y = max(cur_max_y, b[3])
    if cur_line:
        lines.append(cur_line)

    # If a wide horizontal bar exists between lines, treat as fraction rather than multi-line
    wide_bars = [
        s
        for s in strokes
        if _is_horizontal_bar(s) and (_stroke_bbox(s)[2] - _stroke_bbox(s)[0]) > 0.35
    ]
    if len(lines) > 1 and not wide_bars:
        line_texs: List[str] = []
        confs: List[float] = []
        abstained = False
        for ln in lines:
            cands, abs_ln, _ = _parse_single_line(ln)
            if not cands:
                return [], True, []
            line_texs.append(cands[0].latex)
            confs.append(cands[0].confidence)
            abstained = abstained or abs_ln
        expr = " \\\\ ".join(line_texs)
        avg_conf = round(float(np.mean(confs)), 4)
        return [Candidate(expr, avg_conf)], abstained, line_texs

    return _parse_single_line(strokes)


def _parse_single_line(strokes: Sequence[InkStroke]) -> Tuple[List[Candidate], bool, List[str]]:
    # 1. Detect fraction bar: a horizontal stroke covering other strokes above and below it
    for idx, s in enumerate(strokes):
        if not _is_horizontal_bar(s):
            continue
        bx0, by0, bx1, by1 = _stroke_bbox(s)
        bw = bx1 - bx0
        if bw < 0.22:
            continue
        above = [st for j, st in enumerate(strokes) if j != idx and (_stroke_bbox(st)[1] + _stroke_bbox(st)[3]) * 0.5 < by0 and _stroke_bbox(st)[0] >= bx0 - 0.1 * bw and _stroke_bbox(st)[2] <= bx1 + 0.1 * bw]
        below = [st for j, st in enumerate(strokes) if j != idx and (_stroke_bbox(st)[1] + _stroke_bbox(st)[3]) * 0.5 > by1 and _stroke_bbox(st)[0] >= bx0 - 0.1 * bw and _stroke_bbox(st)[2] <= bx1 + 0.1 * bw]
        if above and below:
            # Handle left/right prefix/suffix outside fraction span too
            left = [st for j, st in enumerate(strokes) if j != idx and st not in above and st not in below and _stroke_bbox(st)[2] < bx0]
            right = [st for j, st in enumerate(strokes) if j != idx and st not in above and st not in below and _stroke_bbox(st)[0] > bx1]
            num_c, abs_n, _ = _parse_single_line(above)
            den_c, abs_d, _ = _parse_single_line(below)
            if num_c and den_c:
                frac = f"\\frac{{{num_c[0].latex}}}{{{den_c[0].latex}}}"
                parts = [frac]
                confs = [num_c[0].confidence, den_c[0].confidence]
                if left:
                    lc, _, _ = _parse_single_line(left)
                    if lc:
                        parts.insert(0, lc[0].latex)
                        confs.append(lc[0].confidence)
                if right:
                    rc, _, _ = _parse_single_line(right)
                    if rc:
                        parts.append(rc[0].latex)
                        confs.append(rc[0].confidence)
                expr = "".join(parts)
                return [Candidate(expr, round(float(min(confs)), 4))], (abs_n or abs_d), parts

    # 2. Cluster into symbol groups ordered left-to-right
    clusters = _cluster_strokes(strokes)
    clusters.sort(key=lambda g: _bbox(g)[0])
    if len(clusters) == 1:
        cands, abs_one = _classify_cluster(clusters[0])
        return cands, abs_one, [cands[0].latex] if cands else []

    # 3. Check radical (\sqrt) spanning inner symbols
    tokens: List[Tuple[str, float, Tuple[float, float, float, float]]] = []
    skip_until = -1
    for i, grp in enumerate(clusters):
        if i <= skip_until:
            continue
        cands, _ = _classify_cluster(grp)
        if not cands:
            continue
        sym, conf = cands[0].latex, cands[0].confidence
        gb = _bbox(grp)
        if sym == "\\sqrt":
            inside = [clusters[j] for j in range(i + 1, len(clusters)) if _bbox(clusters[j])[0] >= gb[0] and _bbox(clusters[j])[2] <= gb[2] + 0.15]
            if inside:
                inner_stks = [st for g in inside for st in g]
                ic, _, _ = _parse_single_line(inner_stks)
                if ic:
                    tokens.append((f"\\sqrt{{{ic[0].latex}}}", min(conf, ic[0].confidence), gb))
                    skip_until = i + len(inside)
                    continue
        tokens.append((sym, conf, gb))

    # 4. Assemble left-to-right with superscript/subscript detection
    out_parts: List[str] = []
    confs: List[float] = []
    prev_box: Optional[Tuple[float, float, float, float]] = None
    prev_sym: str = ""
    for sym, conf, box in tokens:
        confs.append(conf)
        if prev_box is not None and prev_sym not in ("+", "-", "=", "\\neq", "<", ">", "\\le", "\\ge", "(", "["):
            py0, py1 = prev_box[1], prev_box[3]
            ph = max(py1 - py0, 1e-4)
            cy = (box[1] + box[3]) * 0.5
            bh = box[3] - box[1]
            if cy < py0 + 0.35 * ph and bh < 0.8 * ph:
                out_parts.append(f"^{{{sym}}}")
                continue
            if cy > py0 + 0.72 * ph and bh < 0.8 * ph:
                out_parts.append(f"_{{{sym}}}")
                continue
        out_parts.append(sym)
        prev_box = box
        prev_sym = sym

    joined = "".join(out_parts)
    avg_c = round(float(np.mean(confs)), 4) if confs else 0.0
    abstain = avg_c < _DEFAULT_ABSTAIN_THRESHOLD
    cands_out = [Candidate(joined, avg_c)]
    # Provide top alternative by swapping the lowest-confidence token if available
    if len(clusters) == 1:
        return _classify_cluster(clusters[0])[0], abstain, out_parts
    return cands_out, abstain, out_parts


@dataclass(frozen=True)
class Stage5RecognitionDetail:
    candidates: Tuple[Candidate, ...]
    abstained: bool
    ambiguous: bool
    token_breakdown: Tuple[str, ...]
    reason: str = ""


class GeometricMathRecogniser:
    """Offline geometric + elastic template Recogniser (Stage 5A)."""

    name: str = "stage5-geometric-offline"

    def __init__(self, *, abstain_threshold: float = _DEFAULT_ABSTAIN_THRESHOLD) -> None:
        self._abstain_threshold = abstain_threshold
        self.last_detail: Optional[Stage5RecognitionDetail] = None

    def availability(self) -> Tuple[bool, str]:
        return True, f"{self.name} ready (offline MIT-clean geometric recogniser)."

    def recognise_detailed(self, ink: Ink) -> Stage5RecognitionDetail:
        if ink.is_empty():
            detail = Stage5RecognitionDetail((), True, False, (), "Empty ink.")
            self.last_detail = detail
            return detail
        norm = ink.normalised()
        cands, abstained, breakdown = _parse_expression_strokes(norm.strokes)
        if cands and cands[0].confidence < self._abstain_threshold:
            abstained = True
        ambiguous = len(cands) >= 2 and (cands[0].confidence - cands[1].confidence) < 0.08
        reason = "Low confidence; verify or use Equation Editor." if abstained else ""
        detail = Stage5RecognitionDetail(
            candidates=tuple(cands[:5]),
            abstained=abstained,
            ambiguous=ambiguous,
            token_breakdown=tuple(breakdown),
            reason=reason,
        )
        self.last_detail = detail
        return detail

    def recognise(self, ink: Ink) -> Sequence[Candidate]:
        detail = self.recognise_detailed(ink)
        return detail.candidates


@dataclass(frozen=True)
class GeometryCorrectionResult:
    raw_ink: Ink
    corrected_ink: Ink
    applied: bool
    retained_original: bool
    max_deviation: float
    mean_deviation: float
    confidence: float
    reason: str = ""


class StrokeGeometryCorrector:
    """Bounded, reversible stroke geometry cleanup preserving stroke order and expression layout (Stage 5B)."""

    def __init__(
        self,
        *,
        abstain_confidence: float = _DEFAULT_ABSTAIN_THRESHOLD,
        max_displacement_ratio: float = 0.06,
    ) -> None:
        self._abstain_conf = abstain_confidence
        self._max_disp = max_displacement_ratio

    def correct(
        self,
        raw_ink: Ink,
        *,
        confidence: float = 1.0,
        keep_original: bool = False,
    ) -> GeometryCorrectionResult:
        if raw_ink.is_empty():
            return GeometryCorrectionResult(raw_ink, raw_ink, False, True, 0.0, 0.0, confidence, "Empty ink.")
        if keep_original:
            return GeometryCorrectionResult(raw_ink, raw_ink, False, True, 0.0, 0.0, confidence, "User opted to retain original handwriting.")
        if confidence < self._abstain_conf:
            return GeometryCorrectionResult(
                raw_ink,
                raw_ink,
                False,
                True,
                0.0,
                0.0,
                confidence,
                f"Abstained from modifying strokes because confidence ({confidence:.2f}) < {self._abstain_conf:.2f}.",
            )

        box = raw_ink.bbox()
        assert box is not None
        diag = max(math.hypot(box[2] - box[0], box[3] - box[1]), 1.0)
        max_shift = self._max_disp * diag

        corrected_strokes: List[InkStroke] = []
        all_devs: List[float] = []

        for stroke in raw_ink.strokes:
            pts = stroke.points
            n = len(pts)
            if n <= 2:
                corrected_strokes.append(stroke)
                all_devs.extend([0.0] * n)
                continue

            chord = math.dist(pts[0], pts[-1])
            arc = stroke.length()
            new_pts: List[Point] = [pts[0]]

            # Near-straight stroke (fraction bar, '-', '=', '1') -> bounded straight-line projection
            if arc > 1e-6 and (chord / arc) >= 0.96 and chord > 0.04 * diag:
                ax, ay = pts[0]
                bx, by = pts[-1]
                dx, dy = bx - ax, by - ay
                len2 = dx * dx + dy * dy or 1.0
                for p in pts[1:-1]:
                    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / len2))
                    proj = (ax + t * dx, ay + t * dy)
                    d = math.dist(p, proj)
                    if d > max_shift:
                        s = max_shift / d
                        proj = (p[0] + (proj[0] - p[0]) * s, p[1] + (proj[1] - p[1]) * s)
                    new_pts.append(proj)
                    all_devs.append(math.dist(p, proj) / diag)
            else:
                # Curved/multi-segment stroke -> endpoint-pinned bounded 3-point weighted smoothing
                for i in range(1, n - 1):
                    px, py = pts[i]
                    sx = 0.25 * pts[i - 1][0] + 0.5 * px + 0.25 * pts[i + 1][0]
                    sy = 0.25 * pts[i - 1][1] + 0.5 * py + 0.25 * pts[i + 1][1]
                    d = math.hypot(sx - px, sy - py)
                    if d > max_shift and d > 0:
                        k = max_shift / d
                        sx, sy = px + (sx - px) * k, py + (sy - py) * k
                    new_pts.append((sx, sy))
                    all_devs.append(math.hypot(sx - px, sy - py) / diag)

            new_pts.append(pts[-1])
            all_devs.extend([0.0, 0.0])
            corrected_strokes.append(InkStroke(tuple(new_pts), stroke.timestamps))

        corrected = Ink(tuple(corrected_strokes))
        max_dev = max(all_devs) if all_devs else 0.0
        mean_dev = float(sum(all_devs) / len(all_devs)) if all_devs else 0.0
        return GeometryCorrectionResult(
            raw_ink=raw_ink,
            corrected_ink=corrected,
            applied=True,
            retained_original=False,
            max_deviation=round(max_dev, 6),
            mean_deviation=round(mean_dev, 6),
            confidence=confidence,
            reason="Bounded stroke smoothing applied (raw strokes preserved).",
        )
