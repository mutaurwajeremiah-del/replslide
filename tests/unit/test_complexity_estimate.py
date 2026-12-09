"""Expected Big O read from the code (classroom estimates) for Python and C."""
from __future__ import annotations

import pytest

from domain.complexity_estimate import EXP, LOG, N, NLOGN, ONE, Cost, estimate_file

PY_BUBBLE = '''
import sys
def bubble(a):
    n = len(a)
    for i in range(n):
        for j in range(n - 1 - i):
            if a[j] > a[j + 1]:
                a[j], a[j + 1] = a[j + 1], a[j]
    return a
data = list(map(int, sys.stdin.read().split()))
print(bubble(data[1:]))
'''

PY_MERGE = '''
import sys
def merge_sort(a):
    if len(a) <= 1:
        return a
    mid = len(a) // 2
    left = merge_sort(a[:mid])
    right = merge_sort(a[mid:])
    out = []
    i = j = 0
    while i < len(left) and j < len(right):
        if left[i] <= right[j]:
            out.append(left[i]); i += 1
        else:
            out.append(right[j]); j += 1
    out.extend(left[i:]); out.extend(right[j:])
    return out
values = [int(x) for x in input().split()]
print(merge_sort(values))
'''

PY_BINARY = '''
def search(a, x):
    lo, hi = 0, len(a) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if a[mid] == x:
            return mid
        if a[mid] < x:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1
'''

PY_FIB = '''
def fib(n):
    return n if n < 2 else fib(n - 1) + fib(n - 2)
print(fib(int(input())))
'''

PY_BRUTE_MAX_SUBARRAY = '''
def best(a):
    best = a[0]
    for i in range(len(a)):
        s = 0
        for j in range(i, len(a)):
            s += a[j]
            best = max(best, s)
    return best
nums = list(map(int, input().split()))
print(best(nums))
'''

PY_SORTED = '''
nums = list(map(int, input().split()))
print(sorted(nums)[len(nums) // 2])
'''

C_BUBBLE = '''
#include <stdio.h>
#include <stdlib.h>
static int read_values(int **out, int *n) {
    if (scanf("%d", n) != 1) return 0;
    int *a = (int*)malloc((size_t)(*n) * sizeof(int));
    for (int i=0; i<*n; ++i) if (scanf("%d", &a[i]) != 1) { free(a); return 0; }
    *out=a; return 1;
}
int main(void) {
    int *a=NULL, n=0; if(!read_values(&a,&n)) return 2;
    for(int i=0;i<n;i++) {
        int swapped=0;
        for(int j=0;j+1<n-i;j++) if(a[j]>a[j+1]) { int t=a[j]; a[j]=a[j+1]; a[j+1]=t; swapped=1; }
        if(!swapped) break;
    }
    for (int i = 0; i < 3; i++) printf("%d\n", a[i]);  /* a constant loop */
    free(a); return 0;
}
'''

C_MERGE = '''
#include <stdio.h>
#include <stdlib.h>
static void merge(int *a, int *tmp, int lo, int mid, int hi) {
    int i = lo, j = mid, k = lo;
    while (i < mid && j < hi) tmp[k++] = a[i] <= a[j] ? a[i++] : a[j++];
    while (i < mid) tmp[k++] = a[i++];
    while (j < hi) tmp[k++] = a[j++];
    for (k = lo; k < hi; k++) a[k] = tmp[k];
}
static void sort(int *a, int *tmp, int lo, int hi) {
    if (hi - lo < 2) return;
    int mid = lo + (hi - lo) / 2;
    sort(a, tmp, lo, mid);
    sort(a, tmp, mid, hi);
    merge(a, tmp, lo, mid, hi);
}
int main(void) {
    int n; if (scanf("%d", &n) != 1) return 1;
    int *a = malloc(n * sizeof *a);
    for (int i = 0; i < n; i++) scanf("%d", &a[i]);
    int *tmp = malloc(n * sizeof *tmp);
    sort(a, tmp, 0, n);
    return 0;
}
'''

C_BINARY = '''
int find(const int *a, int n, int x) {
    int lo = 0, hi = n - 1;
    while (lo <= hi) {
        int mid = lo + (hi - lo) / 2;
        if (a[mid] == x) return mid;
        if (a[mid] < x) lo = mid + 1; else hi = mid - 1;
    }
    return -1;
}
'''


@pytest.mark.parametrize(
    ("path", "source", "time", "space"),
    [
        ("bubble.py", PY_BUBBLE, Cost(poly=2), ONE),
        ("merge_sort.py", PY_MERGE, NLOGN, N),
        ("binary.py", PY_BINARY, LOG, ONE),
        ("fib.py", PY_FIB, EXP, N),
        ("brute.py", PY_BRUTE_MAX_SUBARRAY, Cost(poly=2), ONE),
        ("median.py", PY_SORTED, NLOGN, N),
        ("bubble.c", C_BUBBLE, Cost(poly=2), ONE),
        ("merge.c", C_MERGE, NLOGN, N),
        ("binary.c", C_BINARY, LOG, ONE),
    ],
)
def test_classroom_algorithms(path: str, source: str, time: Cost, space: Cost) -> None:
    est = estimate_file(path, source)
    assert est is not None
    assert est.time == time, (est.time.label, est.reasons)
    assert est.space == space, (est.space.label, est.reasons)
    assert est.reasons, "every estimate says why"


def test_labels_and_model_names() -> None:
    assert Cost(poly=2).label == "O(n²)"
    assert NLOGN.label == "O(n log n)"
    assert ONE.label == "O(1)" and LOG.label == "O(log n)" and EXP.label == "O(2ⁿ)"
    est = estimate_file("merge_sort.py", PY_MERGE)
    assert est.model_name() == "n log n"
    assert est.summary == "O(n log n) time · O(n) extra space"


def test_other_files_and_broken_code_give_no_estimate() -> None:
    assert estimate_file("notes.md", "# hi") is None
    assert estimate_file("broken.py", "def f(:\n") is None
    assert estimate_file("empty.c", "") is None
