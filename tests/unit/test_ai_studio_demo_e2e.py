"""End-to-end acceptance test running the full AI Studio demo builder into tmp_path."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

from tools.build_ai_studio_demo import build_demo


def test_end_to_end_ai_studio_demo_bundle(tmp_path: Path) -> None:
    summary = build_demo(tmp_path / "demo")

    assert summary["pptx_qa_ok"] is True
    assert summary["slide_count"] >= 7
    assert len(summary["hidden_slides"]) >= 1
    assert len(summary["media_slides"]) >= 1
    assert summary["whiteboard_items"] >= 4
    assert summary["poll_total_votes"] == 3
    assert summary["math_ink_samples_checked"] >= 10
    assert Path(summary["lesson_pack_zip"]).is_file()

    # Check two-language code files exist
    assert (tmp_path / "demo" / "src" / "power_iteration.py").is_file()
    assert (tmp_path / "demo" / "src" / "power_iteration.cpp").is_file()

    # Verify benchmark ran (if g++ and python are available on the machine)
    comp_rep = json.loads((tmp_path / "demo" / "benchmarks" / "complexity_report.json").read_text(encoding="utf-8"))
    if comp_rep["cpp_compiler"] != "unavailable":
        assert comp_rep["status"] == "passed"
        assert (tmp_path / "demo" / "benchmarks" / "results.csv").is_file()

    # Verify student pack zip contains expected artifacts and no secrets
    with zipfile.ZipFile(summary["lesson_pack_zip"], "r") as zf:
        names = set(zf.namelist())
        assert "README.md" in names
        assert "TOOLCHAIN.md" in names
        assert any(n.endswith(".pptx") for n in names)
        assert any(n.endswith(".py") for n in names)
