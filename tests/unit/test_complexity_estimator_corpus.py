"""Slice E (spec 2.7): 25+ fixture corpus for the static complexity estimator + '?' undecided cases."""
from __future__ import annotations

import pytest

from domain.complexity_estimate import estimate_file

CORPUS = [
    # -- O(1) time & space ---------------------------------------------------------------
    ("const_py.py", "def add(a, b):\n    return a + b\n", "O(1)", "O(1)"),
    ("const_c.c", "int main(void) { int a = 3, b = 4; return a + b; }\n", "O(1)", "O(1)"),
    ("const_loop_py.py", "def fixed():\n    s = 0\n    for i in range(10):\n        s += i\n    return s\n", "O(1)", "O(1)"),
    ("const_loop_c.c", "int f(int x) { int s = 0; for (int i = 0; i < 8; i++) s += i; return s; }\n", "O(1)", "O(1)"),

    # -- O(log n) ------------------------------------------------------------------------
    (
        "bsearch_py.py",
        "def bsearch(a, x):\n"
        "    lo, hi = 0, len(a) - 1\n"
        "    while lo <= hi:\n"
        "        mid = (lo + hi) // 2\n"
        "        if a[mid] == x: return mid\n"
        "        if a[mid] < x: lo = mid + 1\n"
        "        else: hi = mid - 1\n"
        "    return -1\n",
        "O(log n)",
        "O(1)",
    ),
    ("halve_while_py.py", "def digits(n):\n    c = 0\n    while n > 0:\n        n //= 2\n        c += 1\n    return c\n", "O(log n)", "O(1)"),
    ("pow2_for_c.c", "int steps(int n) { int c = 0; for (int i = 1; i < n; i *= 2) c++; return c; }\n", "O(log n)", "O(1)"),
    ("rec_bsearch_c.c", "int bs(int* a, int l, int r, int x) { if (l > r) return -1; int m = (l + r) / 2; if (a[m] == x) return m; return bs(a, m + 1, r, x); }\n", "O(log n)", "O(log n)"),
    ("cpp_lower_bound.cpp", "#include <algorithm>\n#include <vector>\nint find_it(const std::vector<int>& a, int x) { return *std::lower_bound(a.begin(), a.end(), x); }\n", "O(log n)", "O(1)"),

    # -- O(n) ----------------------------------------------------------------------------
    ("linear_py.py", "def total(a):\n    s = 0\n    for x in a:\n        s += x\n    return s\n", "O(n)", "O(1)"),
    ("linear_copy_py.py", "def cloned(a):\n    out = []\n    for x in a:\n        out.append(x * 2)\n    return out\n", "O(n)", "O(n)"),
    ("linear_c.c", "long sum_arr(const int* a, int n) { long s = 0; for (int i = 0; i < n; i++) s += a[i]; return s; }\n", "O(n)", "O(1)"),
    ("linear_vec_cpp.cpp", "#include <vector>\n#include <iostream>\nint main() { int n; std::cin >> n; std::vector<int> a(n); for (int x : a) {} return 0; }\n", "O(n)", "O(n)"),
    ("linear_cin_cpp.cpp", "#include <vector>\n#include <iostream>\nint main() { int n; std::cin >> n; std::vector<int> a(n); for (int i = 0; i < n; i++) std::cin >> a[i]; return 0; }\n", "O(n)", "O(1)"),
    ("rec_fact_py.py", "def fact(n):\n    if n <= 1: return 1\n    return n * fact(n - 1)\n", "O(n)", "O(n)"),

    # -- O(n log n) ----------------------------------------------------------------------
    ("sorted_py.py", "def top_sort(a):\n    return sorted(a)\n", "O(n log n)", "O(n)"),
    ("inplace_sort_py.py", "def sort_it(a):\n    a.sort()\n", "O(n log n)", "O(1)"),
    ("cpp_sort.cpp", "#include <algorithm>\n#include <vector>\nvoid go(std::vector<int>& a) { std::sort(a.begin(), a.end()); }\n", "O(n log n)", "O(1)"),
    ("c_qsort.c", "#include <stdlib.h>\nint cmp(const void* a, const void* b) { return *(const int*)a - *(const int*)b; }\nvoid go(int* a, int n) { qsort(a, n, sizeof(int), cmp); }\n", "O(n log n)", "O(1)"),
    (
        "mergesort_py.py",
        "def msort(a):\n"
        "    if len(a) <= 1: return a\n"
        "    mid = len(a) // 2\n"
        "    left = msort(a[:mid])\n"
        "    right = msort(a[mid:])\n"
        "    return left + right\n",
        "O(n log n)",
        "O(n)",
    ),
    ("n_log_loop_py.py", "from bisect import bisect_left\ndef count_lt(a, b):\n    return sum(bisect_left(a, x) for x in b)\n", "O(n log n)", "O(1)"),

    # -- O(n²) and O(n³) -----------------------------------------------------------------
    (
        "bubble_py.py",
        "def bubble(a):\n"
        "    n = len(a)\n"
        "    for i in range(n):\n"
        "        for j in range(n - 1):\n"
        "            if a[j] > a[j + 1]: a[j], a[j + 1] = a[j + 1], a[j]\n",
        "O(n²)",
        "O(1)",
    ),
    (
        "bubble_c.c",
        "void bubble(int* a, int n) {\n"
        "    for (int i = 0; i < n; i++)\n"
        "        for (int j = 0; j < n - 1; j++)\n"
        "            if (a[j] > a[j + 1]) { int t = a[j]; a[j] = a[j + 1]; a[j + 1] = t; }\n"
        "}\n",
        "O(n²)",
        "O(1)",
    ),
    ("matrix_alloc_py.py", "def grid(n):\n    return [[0 for _ in range(n)] for _ in range(n)]\n", "O(n²)", "O(n²)"),
    (
        "matmul_cpp.cpp",
        "template<typename T>\n"
        "void mm(int n, T* c) {\n"
        "    for (int i = 0; i < n; i++)\n"
        "        for (int j = 0; j < n; j++)\n"
        "            for (int k = 0; k < n; k++) c[i] += 1;\n"
        "}\n",
        "O(n³)",
        "O(1)",
    ),

    # -- O(2ⁿ) ---------------------------------------------------------------------------
    ("fib_py.py", "def fib(n):\n    if n <= 1: return n\n    return fib(n - 1) + fib(n - 2)\n", "O(2ⁿ)", "O(n)"),
    ("fib_c.c", "int fib(int n) { if (n <= 1) return n; return fib(n - 1) + fib(n - 2); }\n", "O(2ⁿ)", "O(n)"),
]


@pytest.mark.parametrize("filename, source, want_time, want_space", CORPUS, ids=[c[0] for c in CORPUS])
def test_estimator_corpus_gives_expected_big_o(filename: str, source: str, want_time: str, want_space: str) -> None:
    est = estimate_file(filename, source)
    assert est is not None, f"{filename} returned None"
    assert not est.unknown, f"{filename} unexpectedly marked unknown: {est.unknown_reason}"
    assert est.time.label == want_time, f"{filename}: expected {want_time}, got {est.time.label} ({est.reasons})"
    assert est.space.label == want_space, f"{filename}: expected space {want_space}, got {est.space.label}"


UNKNOWN_CASES = [
    ("dynamic_eval.py", "def run(expr):\n    return eval(expr)\n"),
    ("unbounded_wait.py", "while True:\n    x = input()\n    if x == 'q': break\n"),
    ("fn_ptr.c", "void apply(int n, void (*fn)(int)) { for (int i = 0; i < n; i++) fn(i); }\n"),
    ("unbounded_c.c", "#include <stdio.h>\nint main(void){ int x; while (1) { if (scanf(\"%d\", &x) != 1) break; } return 0; }\n"),
]


@pytest.mark.parametrize("filename, source", UNKNOWN_CASES, ids=[c[0] for c in UNKNOWN_CASES])
def test_estimator_shows_question_mark_when_undecidable(filename: str, source: str) -> None:
    est = estimate_file(filename, source)
    assert est is not None
    assert est.unknown is True
    assert est.unknown_reason
    assert est.summary.startswith("?")
    assert est.model_name() == ""
