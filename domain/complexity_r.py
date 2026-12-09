"""Complexity Studio -> R script (pure).

Writes one self-contained .R file: the measured points (median, middle half of the runs),
the fitted curve with its 95% band, each file's colour, and the drawing code. It uses
ggplot2 when that package is installed and plain R graphics otherwise, so it runs on any R.
Saving a PNG next to the script is part of the script.
"""
from __future__ import annotations

import math
from datetime import date
from pathlib import PurePath
from typing import Mapping, Optional, Sequence

from domain.complexity import FitResult

#: R formula term for each model, to refit a file the way the Studio does.
R_TERMS = {
    "1": "1",
    "log n": "I(log2(n))",
    "n": "n",
    "n log n": "I(n * log2(n))",
    "n²": "I(n^2)",
    "n³": "I(n^3)",
}
CURVE_POINTS = 40


def r_string(text: str) -> str:
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def _num(v: Optional[float]) -> str:
    if v is None or not math.isfinite(v):
        return "NA"
    return f"{v:.6g}"


def _vec(items: Sequence[str]) -> str:
    # Wrap long vectors so the script stays readable.
    out, line = [], []
    for item in items:
        line.append(item)
        if sum(len(x) + 2 for x in line) > 88:
            out.append(", ".join(line))
            line = []
    if line:
        out.append(", ".join(line))
    return "c(" + ",\n    ".join(out) + ")"


def r_script(
    sizes: Sequence[int],
    values: Mapping[str, Sequence[Optional[float]]],
    fits: Mapping[str, FitResult],
    *,
    spread: Optional[Mapping[str, Sequence[Optional[tuple[float, float]]]]] = None,
    colors: Optional[Mapping[str, str]] = None,
    memory: bool = False,
    log_log: bool = False,
    png_path: str = "complexity.png",
    today: Optional[date] = None,
) -> str:
    """The R script for one Complexity Studio graph (runtime in ms, or peak memory in MB)."""
    scale = 1.0 / (1 << 20) if memory else 1e-6
    unit = "peak memory (MB)" if memory else "time (ms)"
    spread = spread or {}
    colors = colors or {}
    names = [n for n in values if any(v for v in values[n])]
    label = {n: PurePath(n.replace("\\", "/")).name for n in names}

    p_file, p_n, p_val, p_lo, p_hi = [], [], [], [], []
    for name in names:
        sp = spread.get(name, [])
        for i, (n, v) in enumerate(zip(sizes, values[name])):
            if not v:
                continue
            q = sp[i] if i < len(sp) else None
            p_file.append(r_string(label[name]))
            p_n.append(str(int(n)))
            p_val.append(_num(v * scale))
            p_lo.append(_num(q[0] * scale) if q else "NA")
            p_hi.append(_num(q[1] * scale) if q else "NA")

    c_file, c_n, c_val, c_lo, c_hi = [], [], [], [], []
    f_file, f_meas, f_r2, f_sup = [], [], [], []
    lo_n, hi_n = (min(sizes), max(sizes)) if sizes else (1, 1)
    for name in names:
        fit = fits.get(name)
        if fit is None:
            continue
        f_file.append(r_string(label[name]))
        f_meas.append(r_string(fit.verdict))
        f_r2.append(_num(fit.best.r2))
        f_sup.append(_num(fit.support_of(fit.best.model)))
        for k in range(CURVE_POINTS + 1):
            n = lo_n * (hi_n / lo_n) ** (k / CURVE_POINTS) if lo_n > 0 else lo_n + (hi_n - lo_n) * k / CURVE_POINTS
            mid = fit.best.predict(n)
            band = fit.best.interval(n)
            c_file.append(r_string(label[name]))
            c_n.append(_num(n))
            c_val.append(_num(mid * scale))
            c_lo.append(_num(max(band[0], 0.0) * scale) if band else "NA")
            c_hi.append(_num(band[1] * scale) if band else "NA")

    palette = ", ".join(f"{r_string(label[n])} = {r_string(colors[n])}" for n in names if colors.get(n))
    what = "Peak memory" if memory else "Runtime"
    title = f"{what} against input size N"
    first = next((n for n in names if n in fits), None)
    refit = ""
    if first is not None and not memory:
        term = R_TERMS.get(fits[first].best.model, "n")
        refit = (
            "\n# Refit one file the way the Studio does (least squares on relative error):\n"
            f"# d <- subset(points, file == {r_string(label[first])})\n"
            f"# summary(lm(value ~ {term}, data = d, weights = 1 / value^2))\n"
        )
    stamp = (today or date.today()).isoformat()
    return f'''# {title}: exported from the ReplSlide Complexity Studio on {stamp}.
# Run it in R or RStudio: source("this file"). It saves the graph as a PNG (path below) and
# also draws it on screen when R is interactive.
# With the ggplot2 package installed (install.packages("ggplot2")) you get a ggplot2 chart;
# without it, the same graph is drawn with plain R graphics.
#
# Points: the median of the timed runs at each N; bars: the middle half of those runs
# (25th to 75th percentile). Dashed line: the fitted Big O curve; shaded: its 95% band.

points <- data.frame(
  file = {_vec(p_file)},
  n = {_vec(p_n)},
  value = {_vec(p_val)},
  lo = {_vec(p_lo)},
  hi = {_vec(p_hi)}
)

curves <- data.frame(
  file = {_vec(c_file) if c_file else "character(0)"},
  n = {_vec(c_n) if c_n else "numeric(0)"},
  value = {_vec(c_val) if c_val else "numeric(0)"},
  lo = {_vec(c_lo) if c_lo else "numeric(0)"},
  hi = {_vec(c_hi) if c_hi else "numeric(0)"}
)

fits <- data.frame(
  file = {_vec(f_file) if f_file else "character(0)"},
  measured = {_vec(f_meas) if f_meas else "character(0)"},
  r2 = {_vec(f_r2) if f_r2 else "numeric(0)"},
  support = {_vec(f_sup) if f_sup else "numeric(0)"}
)
print(fits)

colours <- c({palette})
files <- unique(points$file)
missing <- setdiff(files, names(colours))
if (length(missing)) colours[missing] <- grDevices::hcl.colors(length(missing), "Dark 3")
y_label <- {r_string(unit)}
title <- {r_string(title)}
log_axes <- {"TRUE" if log_log else "FALSE"}
png_path <- {r_string(png_path)}

if (requireNamespace("ggplot2", quietly = TRUE)) {{
  library(ggplot2)
  p <- ggplot(points, aes(n, value, colour = file)) +
    geom_ribbon(data = curves, aes(ymin = lo, ymax = hi, fill = file), alpha = 0.15,
                colour = NA, na.rm = TRUE) +
    geom_line(data = curves, linetype = "dashed", na.rm = TRUE) +
    geom_errorbar(aes(ymin = lo, ymax = hi), width = 0, na.rm = TRUE) +
    geom_point(size = 2.5) +
    scale_colour_manual(values = colours) +
    scale_fill_manual(values = colours) +
    labs(x = "N", y = y_label, colour = NULL, fill = NULL, title = title) +
    theme_minimal(base_size = 13)
  if (log_axes) p <- p + scale_x_log10() + scale_y_log10()
  ggsave(png_path, p, width = 8, height = 5, dpi = 200)
  if (interactive()) print(p)
}} else {{
  draw <- function() {{
    ys <- c(points$value, points$lo, points$hi, curves$lo, curves$hi)
    ys <- ys[is.finite(ys) & (!log_axes | ys > 0)]
    plot(range(points$n), range(ys), type = "n", log = if (log_axes) "xy" else "",
         xlab = "N", ylab = y_label, main = title)
    for (f in files) {{
      col <- colours[[f]]
      cv <- curves[curves$file == f & is.finite(curves$lo) & is.finite(curves$hi), ]
      if (log_axes) cv <- cv[cv$lo > 0, ]
      if (nrow(cv) > 1) polygon(c(cv$n, rev(cv$n)), c(cv$lo, rev(cv$hi)),
                                col = grDevices::adjustcolor(col, alpha.f = 0.15), border = NA)
      cl <- curves[curves$file == f, ]
      lines(cl$n, cl$value, col = col, lty = 2, lwd = 2)
      pt <- points[points$file == f, ]
      bars <- is.finite(pt$lo) & is.finite(pt$hi) & pt$hi > pt$lo
      # Bars too short to see are skipped by arrows(); its warning about them is noise.
      if (any(bars)) suppressWarnings(arrows(pt$n[bars], pt$lo[bars], pt$n[bars], pt$hi[bars],
                                             angle = 90, code = 3, length = 0.03, col = col))
      points(pt$n, pt$value, pch = 19, col = col)
    }}
    legend("topleft", legend = files, col = colours[files], pch = 19, lty = 2, bty = "n")
  }}
  grDevices::png(png_path, width = 1600, height = 1000, res = 200)
  draw()
  invisible(grDevices::dev.off())
  if (interactive()) draw()
}}
cat("Saved", png_path, "\\n")
{refit}'''
