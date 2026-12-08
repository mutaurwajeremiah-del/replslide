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
