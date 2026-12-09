"""P2-10: Complexity Studio dialog renders fits, crossovers and CSV (fake study runner)."""
from __future__ import annotations

import math

from PySide6.QtGui import QImage

from application.complexity_service import run_study
from ui.dialogs.complexity_studio import ComplexityStudioDialog


def _fake_start(spec, on_progress, on_done):
    def round_(n, _data):
        return {"src/bubble.c": 2.0 * n * n, "src/quick.c": 400.0 * n * math.log2(n)}

    on_done(run_study(spec, round_, on_progress=on_progress))


def test_dialog_runs_study_and_shows_results(app) -> None:
    dlg = ComplexityStudioDialog(["src/bubble.c", "src/quick.c"], start_study=_fake_start)
    dlg.spin_from.setValue(10)
    dlg.spin_count.setValue(10)
    dlg.show()
    dlg.run()
    assert dlg.study_result is not None and dlg.btn_run.isEnabled() and dlg.btn_csv.isEnabled()
    assert [dlg.table.item(r, 1).text() for r in range(2)] == ["O(n²)", "O(n log n)"]
    assert "quick.c overtakes bubble.c" in dlg.lbl_cross.text()
    assert "src/bubble.c" in dlg.csv_text() and "O(n²)" in dlg.csv_text()
    for log in (False, True):
        dlg.chk_log.setChecked(log)
        img = QImage(dlg.chart.size(), QImage.Format.Format_ARGB32)
        img.fill(0)
        dlg.chart.render(img)  # paints without errors on both axes
    assert "R²" in dlg.chart.accessibleDescription()
    dlg.close()


def test_needs_a_ticked_implementation(app) -> None:
    started = []
    dlg = ComplexityStudioDialog(["a.c"], start_study=lambda *a: started.append(a))
    from PySide6.QtCore import Qt

    dlg.impl_list.item(0).setCheckState(Qt.CheckState.Unchecked)
    dlg.run()
    assert not started and "Tick at least one" in dlg.lbl_cross.text()
    dlg.close()


def test_expected_vs_measured_memory_colours_and_projector(app) -> None:
    from PySide6.QtGui import QColor

    from domain.complexity_estimate import N, NLOGN, ONE, Cost, Estimate
    from ui.dialogs.complexity_studio import MEMORY, ComplexityChart

    expected = {
        "src/bubble.c": Estimate(Cost(poly=2), ONE, ("nested loops",)),
        "src/quick.c": Estimate(NLOGN, N, ("divide and conquer",)),
    }
    colors = {"src/bubble.c": QColor("#56B4E9"), "src/quick.c": QColor("#E69F00")}
    projected: list[ComplexityChart] = []

    def start(spec, on_progress, on_done):
        def round_(n, _data):
            return {
                "src/bubble.c": (2.0 * n * n, 4_000_000),  # flat memory: the runtime's own
                "src/quick.c": (400.0 * n * math.log2(n), 4_000_000 + 64 * n),
            }

        on_done(run_study(spec, round_, on_progress=on_progress))

    dlg = ComplexityStudioDialog(
        ["src/bubble.c", "src/quick.c"],
        start_study=start,
        color_for=lambda p: colors[p],
        expected_for=expected.get,
        show_on_projector=projected.append,
    )
    dlg.spin_from.setValue(100)
    dlg.spin_to.setValue(100_000)
    dlg.spin_count.setValue(10)
    dlg.show()
    assert "expected O(n²)" in dlg.impl_list.item(0).text()
    assert dlg.spec().implementations == ("src/bubble.c", "src/quick.c")
    dlg.run()
    rows = {dlg.table.item(r, 0).text(): [dlg.table.item(r, c).text() for c in range(8)] for r in range(2)}
    assert rows["src/bubble.c"][1] == "O(n²)" and rows["src/bubble.c"][4:6] == ["O(n²)", "✓"]
    assert rows["src/bubble.c"][3].endswith("%")
    assert rows["src/quick.c"][4:6] == ["O(n log n)", "✓"]
    assert rows["src/bubble.c"][6] == "flat" and rows["src/quick.c"][6] == "O(n)"
    assert rows["src/quick.c"][7] == "O(n)"
    assert dlg.table.item(0, 0).foreground().color() == colors["src/bubble.c"]
    assert dlg.chart.series_color(0, "src/quick.c") == colors["src/quick.c"]

    dlg.combo_metric.setCurrentIndex(1)
    assert dlg.chart.graph_metric == MEMORY
    for log in (False, True):
        dlg.chk_log.setChecked(log)
        img = QImage(dlg.chart.size(), QImage.Format.Format_ARGB32)
        img.fill(0)
        dlg.chart.render(img)

    assert dlg.btn_projector.isEnabled()
    dlg.btn_projector.click()
    assert projected == [dlg.chart]
    dlg.close()


def test_runs_per_size_error_bars_band_and_r_export(app) -> None:
    from ui.dialogs.complexity_studio import ComplexityChart

    specs = []

    def start(spec, on_progress, on_done):
        specs.append(spec)

        def round_(n, _data):
            runs = tuple(int(2.0 * n * n * k) for k in (0.9, 0.95, 1.0, 1.05, 1.2))
            return {"src/bubble.c": (int(2.0 * n * n), 3_000_000, runs)}

        on_done(run_study(spec, round_, on_progress=on_progress))

    dlg = ComplexityStudioDialog(["src/bubble.c"], start_study=start)
    dlg.spin_from.setValue(100)
    dlg.spin_to.setValue(5000)
    dlg.spin_runs.setValue(7)
    dlg.show()
    dlg.run()
    assert specs[0].repetitions == 7
    res = dlg.study_result
    q = res.spread["src/bubble.c"][-1]
    assert q is not None and q[0] < res.series["src/bubble.c"][-1] < q[1]
    assert dlg.table.horizontalHeaderItem(3).text() == "Sure"
    assert "q1_ms" in dlg.csv_text() and "support" in dlg.csv_text()
    assert dlg.btn_r.isEnabled()
    for log in (False, True):
        dlg.chk_log.setChecked(log)
        img = QImage(dlg.chart.size(), QImage.Format.Format_ARGB32)
        img.fill(0)
        dlg.chart.render(img)
    big = ComplexityChart()
    big.copy_settings_from(dlg.chart)
    big.scale = 2.5
    big.resize(1920, 1080)
    img = QImage(big.size(), QImage.Format.Format_ARGB32)
    img.fill(0)
    big.render(img)  # the projector copy: band and bars at projector scale
    script = dlg.r_script_text("C:/x/complexity.png")
    assert 'png_path <- "C:/x/complexity.png"' in script and "log_axes <- TRUE" in script
    assert "geom_errorbar" in script and "polygon(" in script
    dlg.close()
