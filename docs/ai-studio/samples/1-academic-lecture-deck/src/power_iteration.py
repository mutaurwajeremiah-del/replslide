"""Power iteration demo for dominant eigenvalue of a symmetric matrix."""
import math
import sys

def power_iteration(n: int, steps: int = 400) -> tuple[float, list[float]]:
    # Tridiagonal symmetric stencil A: 2 on diag, -1 on off-diag.
    # Its eigenvalues are 2 - 2cos(k*pi/(n+1)); the largest is 2 + 2cos(pi/(n+1)).
    # Start from a NON-symmetric vector: the uniform vector is orthogonal to the
    # dominant eigenvector (for even n) and would converge to the wrong eigenvalue.
    v = [float(i + 1) for i in range(n)]
    s = math.sqrt(sum(x * x for x in v))
    v = [x / s for x in v]
    lam = 0.0
    for _ in range(steps):
        w = [2.0 * v[i] - (v[i - 1] if i > 0 else 0.0) - (v[i + 1] if i + 1 < n else 0.0) for i in range(n)]
        norm = math.sqrt(sum(x * x for x in w)) or 1.0
        v = [x / norm for x in w]
        lam = sum(v[i] * (2.0 * v[i] - (v[i - 1] if i > 0 else 0.0) - (v[i + 1] if i + 1 < n else 0.0)) for i in range(n))
    return lam, v

if __name__ == "__main__":
    raw = sys.stdin.read().split()
    n = int(raw[0]) if raw else 8
    lam, _ = power_iteration(n)
    print(f"{lam:.6f}")
