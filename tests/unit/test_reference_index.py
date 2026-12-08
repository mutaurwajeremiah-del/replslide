from __future__ import annotations

import builtins
from pathlib import Path
from typing import Any

import pytest

from contracts.errors import ValidationError
from infrastructure.analysis import reference_index
from infrastructure.analysis.reference_index import (
    ReferenceStore,
    index_c,
    index_python,
)


def test_python_index_sort_ref_fixture() -> None:
    """index_python extracts function names, params, calls, and flow from sort_ref.py."""
    fixture = Path("tests/fixtures/reference/sort_ref.py")
    text = fixture.read_text(encoding="utf-8")
    symbols, _imports, identifiers = index_python(text, str(fixture))

    by_name = {s.name: s for s in symbols if s.kind in ("function", "method")}
    assert "partition" in by_name
    assert "quick_sort" in by_name

    part = by_name["partition"]
    assert len(part.params) == 3
    assert part.flow["for"] >= 1
    assert part.flow["if"] >= 1
    assert part.flow["return"] >= 1

    qs = by_name["quick_sort"]
    assert len(qs.params) == 3
    assert "partition" in qs.calls
    assert "quick_sort" in qs.calls
    assert qs.flow["if"] >= 1
    assert "partition" in identifiers


def test_c_index_sort_ref_fixture() -> None:
    """index_c extracts swap(static), partition, quick_sort, print_array, params, and calls from sort_ref.c."""
    fixture = Path("tests/fixtures/reference/sort_ref.c")
    text = fixture.read_text(encoding="utf-8")
    symbols, _imports, identifiers = index_c(text, str(fixture))

    by_name = {s.name: s for s in symbols if s.kind == "function"}
    assert {"swap", "partition", "quick_sort", "print_array"}.issubset(by_name.keys())

    swap_sym = by_name["swap"]
    assert len(swap_sym.params) == 2

    part_sym = by_name["partition"]
    assert part_sym.params == ("arr", "low", "high")
    assert "swap" in part_sym.calls
    assert part_sym.flow["for"] >= 1
    assert part_sym.flow["if"] >= 1

    qs_sym = by_name["quick_sort"]
    assert qs_sym.params == ("arr", "low", "high")
    assert "partition" in qs_sym.calls
    assert "quick_sort" in qs_sym.calls

    pa_sym = by_name["print_array"]
    assert len(pa_sym.params) == 2
    assert "partition" in identifiers


def test_syntax_error_python_falls_back_to_lexical(tmp_path: Path) -> None:
    """Broken Python syntax falls back to lexical indexing with lexical_only=True."""
    broken = tmp_path / "broken.py"
    broken.write_text(
        "def broken_fn(a, b):\n    if a > :\n        return a\n",
        encoding="utf-8",
    )
    store = ReferenceStore()
    ref = store.add(broken, "python")
    assert ref.lexical_only is True
    assert any(s.name == "broken_fn" and s.params == ("a", "b") for s in ref.symbols)


def test_binary_oversize_and_unsupported_errors(tmp_path: Path) -> None:
    """ReferenceStore rejects binary files, oversized files, and unsupported languages."""
    store = ReferenceStore(max_bytes=64)

    binary_file = tmp_path / "bin.c"
    binary_file.write_bytes(b"int main() {\x00}\n")
    with pytest.raises(ValidationError) as exc_bin:
        store.add(binary_file, "c")
    assert exc_bin.value.info.code == "REF_BINARY"

    big_file = tmp_path / "big.c"
    big_file.write_text("int x = 1;\n" * 20, encoding="utf-8")
    with pytest.raises(ValidationError) as exc_big:
        store.add(big_file, "c")
    assert exc_big.value.info.code == "REF_TOO_LARGE"

    ok_file = tmp_path / "ok.c"
    ok_file.write_text("int x = 1;\n", encoding="utf-8")
    with pytest.raises(ValidationError) as exc_lang:
        store.add(ok_file, "javascript")
    assert exc_lang.value.info.code == "REF_UNSUPPORTED"


def test_refresh_only_reindexes_changed_file_and_increments_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """refresh() re-indexes only files whose content hash changed and tracks version/missing."""
    f1 = tmp_path / "one.py"
    f2 = tmp_path / "two.py"
    f1.write_text("def alpha(x):\n    return x\n", encoding="utf-8")
    f2.write_text("def beta(y):\n    return y\n", encoding="utf-8")

    store = ReferenceStore()
    assert store.version == 0
    store.add(f1, "python")
    assert store.version == 1
    store.add(f2, "python")
    assert store.version == 2

    calls: list[str] = []
    orig_index_python = reference_index.index_python

    def spy_index_python(text: str, path: str) -> Any:
        calls.append(Path(path).name)
        return orig_index_python(text, path)

    monkeypatch.setattr(reference_index, "index_python", spy_index_python)

    assert store.refresh() == []
    assert calls == []
    assert store.version == 2

    f2.write_text("def beta(y):\n    return y + 1\n", encoding="utf-8")
    changed = store.refresh()
    assert changed == [str(f2.resolve())]
    assert calls == ["two.py"]
    assert store.version == 3

    f1.unlink()
    assert store.missing() == [str(f1.resolve())]
    assert store.remove(f1) is True
    assert store.version == 4


def test_file_immutability_and_opened_only_with_rb(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ReferenceStore opens files strictly with 'rb' and leaves file bytes untouched."""
    src = tmp_path / "immutable.c"
    raw_before = b"int compute(int a) {\n    return a * 2;\n}\n"
    src.write_bytes(raw_before)

    modes: list[str] = []
    real_open = builtins.open

    def tracking_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        modes.append(mode)
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", tracking_open)

    store = ReferenceStore()
    ref = store.add(src, "c")
    assert ref.read_only is True
    assert modes == ["rb"]
    assert src.read_bytes() == raw_before
