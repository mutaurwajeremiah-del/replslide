"""The Studio's "expected" Big O for files that are not open in an editor tab.

Live run 2026-12-09: unopened insertion_sort.py / merge_sort.py were labelled O(1) and the
unopened C files had no label, because buffer_text() returns "" for a file with no buffer
and that empty text was estimated instead of the file on disk.
"""
from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtWidgets import QStatusBar

from ui.complexity_hint import ComplexityHints

PY_INSERTION = """\
def insertion_sort(a):
    for i in range(1, len(a)):
        key = a[i]
        j = i - 1
        while j >= 0 and a[j] > key:
            a[j + 1] = a[j]
            j -= 1
        a[j + 1] = key
    return a

if __name__ == "__main__":
    import sys
    print(insertion_sort(list(map(int, sys.stdin.read().split()))))
"""

C_LINEAR = """\
#include <stdio.h>
int main(void) {
    int n, x; long s = 0;
    if (scanf("%d", &n) != 1) return 2;
    for (int i = 0; i < n; ++i) { scanf("%d", &x); s += x; }
    printf("%ld\\n", s);
    return 0;
}
"""


def _hints(app, root, open_buffers: dict[str, str]) -> ComplexityHints:
    controller = SimpleNamespace(
        buffer_text=lambda key: open_buffers.get(key, ""),
        projects=SimpleNamespace(root=str(root)),
    )
    window = SimpleNamespace(controller=controller, execute_command=lambda _c: None)
    bar = QStatusBar()
    hints = ComplexityHints(window, bar, notify=lambda _m: None)
    hints.test_bar = bar  # keep the parent widget alive for the test
    return hints


def test_unopened_files_are_estimated_from_disk(app, tmp_path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "insertion_sort.py").write_text(PY_INSERTION, encoding="utf-8")
    (tmp_path / "src" / "sum.c").write_text(C_LINEAR, encoding="utf-8")
    hints = _hints(app, tmp_path, open_buffers={})

    py = hints.estimate_for("src/insertion_sort.py")
    c = hints.estimate_for("src/sum.c")
    assert py is not None and py.time.label == "O(n²)"
    assert c is not None and c.time.label == "O(n)"


def test_an_open_buffer_still_wins_over_the_file_on_disk(app, tmp_path) -> None:
    (tmp_path / "a.py").write_text("print(1)\n", encoding="utf-8")
    hints = _hints(app, tmp_path, open_buffers={"a.py": PY_INSERTION})
    est = hints.estimate_for("a.py")
    assert est is not None and est.time.label == "O(n²)"


def test_status_bar_button_draws_its_text_not_just_an_icon(app, tmp_path) -> None:
    """Live run: the button was icon-only (decorate() ran before any text), so the
    "O(n²) time · O(n) space" label never appeared in the status bar."""
    from PySide6.QtCore import Qt

    (tmp_path / "a.py").write_text(PY_INSERTION, encoding="utf-8")
    hints = _hints(app, tmp_path, open_buffers={})
    est = hints.estimate_for("a.py")
    hints._show("a.py", est, stale=False)
    assert hints.button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon
    assert hints.button.text().startswith("O(n²)")
    assert hints.button.sizeHint().width() > hints.button.fontMetrics().horizontalAdvance("O(n²)")
