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
okabe_ito <- c("#1F78B4", "#B86E00", "#007A5A", "#A8457F", "#C24E00", "#0B4F8A", "#8C7A00", "#4D8A00")
if (length(missing)) colours[missing] <- rep(okabe_ito, length.out = length(missing))
y_label <- {r_string(unit)}
title <- {r_string(title)}
subtitle <- "Points: median  \u00b7  bars: middle half of runs  \u00b7  shaded: 95% confidence band"
log_axes <- {"TRUE" if log_log else "FALSE"}
png_path <- {r_string(png_path)}

if (requireNamespace("ggplot2", quietly = TRUE)) {{
  library(ggplot2)
  shapes <- setNames(rep(c(21, 23, 22, 24), length.out = length(files)), files)
  ys_pos <- c(points$value, curves$value, curves$lo)
  ys_pos <- ys_pos[is.finite(ys_pos) & ys_pos > 0]
  y_base_gg <- if (log_axes) (if (length(ys_pos)) min(ys_pos) * 0.85 else 1e-3) else 0
  curves_gg <- if (log_axes) curves[is.finite(curves$value) & curves$value > 0, ] else curves
  p <- ggplot(points, aes(n, value, colour = file, fill = file, shape = file)) +
    geom_ribbon(data = curves, aes(ymin = lo, ymax = hi), alpha = 0.14,
                colour = NA, na.rm = TRUE)
  for (frac in seq(0.2, 1.0, length.out = 6)) {{
    slice <- curves_gg
    slice$ymin <- y_base_gg
    slice$ymax <- y_base_gg + (slice$value - y_base_gg) * frac
    p <- p + geom_ribbon(data = slice, aes(ymin = ymin, ymax = ymax, fill = file),
                         alpha = 0.032, colour = NA, inherit.aes = FALSE,
                         x = slice$n, na.rm = TRUE)
  }}
  p <- p +
    geom_line(data = curves, linewidth = 3.2, alpha = 0.18, linetype = "solid",
              show.legend = FALSE, na.rm = TRUE) +
    geom_line(data = curves, linewidth = 1.35, linetype = "solid", na.rm = TRUE) +
    geom_errorbar(aes(ymin = lo, ymax = hi), width = 0, linewidth = 0.7, alpha = 0.85,
                  na.rm = TRUE) +
    geom_point(size = 3.2, colour = "#FFFFFF", stroke = 1.2) +
    scale_colour_manual(values = colours) +
    scale_fill_manual(values = colours) +
    scale_shape_manual(values = shapes) +
    labs(x = if (log_axes) "N (log scale)" else "N", y = y_label,
         colour = NULL, fill = NULL, shape = NULL,
         title = title, subtitle = subtitle) +
    theme_minimal(base_size = 13) +
    theme(
      plot.background = element_rect(fill = "#FAFBFD", colour = NA),
      panel.background = element_rect(fill = "#FFFFFF", colour = "#DDE3EE"),
      panel.grid.major.y = element_line(colour = "#E6ECF4", linewidth = 0.6),
      panel.grid.major.x = element_blank(),
      panel.grid.minor = element_blank(),
      legend.position = "top",
      legend.justification = "left",
      plot.title = element_text(face = "bold", colour = "#141824"),
      plot.subtitle = element_text(colour = "#556078", size = 10)
    )
  if (log_axes) p <- p + scale_x_log10() + scale_y_log10()
  ggsave(png_path, p, width = 8.5, height = 5.2, dpi = 200)
  if (interactive()) print(p)
}} else {{
  deoverlap <- function(ys, min_gap, lo, hi) {{
    n <- length(ys)
    if (n <= 1) return(pmin(hi, pmax(lo, ys)))
    ord <- order(ys)
    v <- pmin(hi, pmax(lo, ys[ord]))
    if (hi - lo < min_gap * (n - 1)) {{
      v <- seq(lo, hi, length.out = n)
    }} else {{
      for (iter in 1:16) {{
        for (k in 2:n) {{
          if (v[k] - v[k - 1] < min_gap) {{
            d <- (min_gap - (v[k] - v[k - 1])) * 0.5
            v[k - 1] <- v[k - 1] - d
            v[k] <- v[k] + d
          }}
        }}
        if (v[1] < lo) {{
          v[1] <- lo
          for (k in 2:n) if (v[k] < v[k - 1] + min_gap) v[k] <- v[k - 1] + min_gap
        }}
        if (v[n] > hi) {{
          v[n] <- hi
          for (k in (n - 1):1) if (v[k] > v[k + 1] - min_gap) v[k] <- v[k + 1] - min_gap
        }}
      }}
    }}
    out <- numeric(n)
    out[ord] <- pmin(hi, pmax(lo, v))
    out
  }}
  draw <- function() {{
    ys <- c(points$value, points$lo, points$hi, curves$lo, curves$hi)
    ys <- ys[is.finite(ys) & (!log_axes | ys > 0)]
    old_par <- par(bg = "#FAFBFD", mar = c(4.6, 5.2, 4.6, 10.6), las = 1)
    on.exit(par(old_par), add = TRUE)
    plot(range(points$n), range(ys), type = "n", log = if (log_axes) "xy" else "",
         axes = FALSE, frame.plot = FALSE, xlab = "", ylab = "")
    usr <- par("usr")
    x0 <- if (log_axes) 10^usr[1] else usr[1]
    x1 <- if (log_axes) 10^usr[2] else usr[2]
    y0 <- if (log_axes) 10^usr[3] else usr[3]
    y1 <- if (log_axes) 10^usr[4] else usr[4]
    rect(x0, y0, x1, y1, col = "#FFFFFF", border = "#DDE3EE", lwd = 1)
    y_ticks <- axTicks(2)
    abline(h = y_ticks, col = "#E6ECF4", lwd = 0.9)
    axis(1, col = "#758096", col.ticks = "#758096", col.axis = "#556078", cex.axis = 0.92)
    axis(2, at = y_ticks, col = "#758096", col.ticks = "#758096", col.axis = "#556078", cex.axis = 0.92)
    pchs <- rep(c(21, 23, 22, 24), length.out = length(files))
    y_base <- if (log_axes) y0 else max(0, y0)
    end_x <- numeric(length(files))
    end_y <- numeric(length(files))
    for (idx in seq_along(files)) {{
      f <- files[[idx]]
      col <- colours[[f]]
      cv <- curves[curves$file == f & is.finite(curves$lo) & is.finite(curves$hi) & is.finite(curves$value), ]
      if (log_axes) cv <- cv[cv$lo > 0 & cv$value > 0, ]
      if (nrow(cv) > 1) {{
        for (w in c(1.0, 0.55)) {{
          lo_b <- cv$value - (cv$value - cv$lo) * w
          hi_b <- cv$value + (cv$hi - cv$value) * w
          polygon(c(cv$n, rev(cv$n)), c(lo_b, rev(hi_b)),
                  col = grDevices::adjustcolor(col, alpha.f = 0.09), border = NA)
        }}
        lines(cv$n, cv$lo, col = grDevices::adjustcolor(col, alpha.f = 0.40), lty = 3, lwd = 1.0)
        lines(cv$n, cv$hi, col = grDevices::adjustcolor(col, alpha.f = 0.40), lty = 3, lwd = 1.0)
      }}
      cl <- curves[curves$file == f & is.finite(curves$value), ]
      if (log_axes) cl <- cl[cl$value > 0, ]
      if (nrow(cl) > 1) {{
        # Layered vertical gradient fade beneath the curve.
        fracs <- seq(0.18, 1.0, length.out = 8)
        alphas <- seq(0.012, 0.052, length.out = 8)
        for (s_i in seq_along(fracs)) {{
          y_top <- if (log_axes) 10^(usr[3] + (log10(pmax(cl$value, y_base)) - usr[3]) * fracs[s_i]) else y_base + (cl$value - y_base) * fracs[s_i]
          polygon(c(cl$n, rev(cl$n)), c(rep(y_base, nrow(cl)), rev(y_top)),
                  col = grDevices::adjustcolor(col, alpha.f = alphas[s_i]), border = NA)
        }}
        lines(cl$n, cl$value, col = grDevices::adjustcolor(col, alpha.f = 0.13), lty = 1, lwd = 7.5)
        lines(cl$n, cl$value, col = grDevices::adjustcolor(col, alpha.f = 0.25), lty = 1, lwd = 4.5)
        lines(cl$n, cl$value, col = col, lty = 1, lwd = 2.9)
      }}
      pt <- points[points$file == f, ]
      bars <- is.finite(pt$lo) & is.finite(pt$hi) & pt$hi > pt$lo
      # Bars too short to see are skipped by arrows(); its warning about them is noise.
      if (any(bars)) suppressWarnings(arrows(pt$n[bars], pt$lo[bars], pt$n[bars], pt$hi[bars],
                                             angle = 90, code = 3, length = 0.035, lwd = 1.4,
                                             col = grDevices::adjustcolor(col, alpha.f = 0.85)))
      points(pt$n, pt$value, pch = 19, col = grDevices::adjustcolor(col, alpha.f = 0.22), cex = 2.2)
      points(pt$n, pt$value, pch = pchs[[idx]], bg = col, col = "#FFFFFF", lwd = 1.6, cex = 1.45)
      if (nrow(pt) > 0) {{
        end_x[idx] <- pt$n[nrow(pt)]
        end_y[idx] <- pt$value[nrow(pt)]
      }}
    }}
    mtext(title, side = 3, line = 2.5, adj = 0, cex = 1.24, font = 2, col = "#141824")
    mtext(subtitle, side = 3, line = 1.1, adj = 0, cex = 0.85, col = "#556078")
    mtext(if (log_axes) "N (log scale)" else "N", side = 1, line = 2.7, cex = 1.0, col = "#141824")
    mtext(y_label, side = 2, line = 3.7, las = 0, cex = 1.0, col = "#141824")

    # Direct right-margin endpoint callouts (de-overlapped in visual Y space).
    valid_end <- end_x > 0 & is.finite(end_y) & (!log_axes | end_y > 0)
    if (any(valid_end)) {{
      old_xpd <- par(xpd = NA)
      on.exit(par(old_xpd), add = TRUE)
      vis_y <- if (log_axes) log10(end_y[valid_end]) else end_y[valid_end]
      min_g <- (usr[4] - usr[3]) * 0.095
      adj_vis <- deoverlap(vis_y, min_g, usr[3] + (usr[4] - usr[3]) * 0.05, usr[4] - (usr[4] - usr[3]) * 0.05)
      lbl_x <- if (log_axes) 10^(usr[2] + (usr[2] - usr[1]) * 0.03) else usr[2] + (usr[2] - usr[1]) * 0.03
      meas_map <- setNames(fits$measured, fits$file)
      k_end <- which(valid_end)
      for (j in seq_along(k_end)) {{
        idx <- k_end[j]
        f <- files[[idx]]
        col <- colours[[f]]
        ly <- if (log_axes) 10^adj_vis[j] else adj_vis[j]
        segments(end_x[idx], end_y[idx], lbl_x * 0.995, ly,
                 col = grDevices::adjustcolor(col, alpha.f = 0.55), lwd = 1.1)
        tag <- if (!is.na(meas_map[f])) paste0(f, "  ", meas_map[f]) else f
        points(lbl_x, ly, pch = pchs[[idx]], bg = col, col = "#FFFFFF", lwd = 1.2, cex = 1.15)
        text(lbl_x, ly, labels = paste0("  ", tag), pos = 4, offset = 0.35, cex = 0.85, font = 2, col = "#141824")
      }}
    }}
    legend("topleft", legend = files, col = colours[files], pt.bg = colours[files],
           pch = pchs, lty = 1, lwd = 2.4, pt.cex = 1.2,
           bg = grDevices::adjustcolor("#FAFBFD", alpha.f = 0.92),
           box.col = "#DDE3EE", text.col = "#141824", inset = 0.02)
  }}
  grDevices::png(png_path, width = 1720, height = 1040, res = 200)
  draw()
  invisible(grDevices::dev.off())
  if (interactive()) draw()
}}
cat("Saved", png_path, "\\n")
{refit}'''
