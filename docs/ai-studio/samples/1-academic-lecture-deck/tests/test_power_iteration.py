import math

from power_iteration import power_iteration

def test_power_iteration_matches_the_exact_dominant_eigenvalue():
    lam, _ = power_iteration(8)
    assert abs(lam - (2 + 2 * math.cos(math.pi / 9))) < 1e-6  # 3.879385...
