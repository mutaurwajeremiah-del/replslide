#include <cmath>
#include <iomanip>
#include <iostream>
#include <vector>

int main() {
    int n = 8;
    if (!(std::cin >> n) || n <= 0) n = 8;
    // Non-symmetric start vector: the uniform one is orthogonal to the dominant eigenvector.
    std::vector<double> v(n), w(n, 0.0);
    double s = 0.0;
    for (int i = 0; i < n; ++i) { v[i] = i + 1.0; s += v[i] * v[i]; }
    s = std::sqrt(s);
    for (int i = 0; i < n; ++i) v[i] /= s;
    double lam = 0.0;
    for (int step = 0; step < 400; ++step) {
        double norm2 = 0.0;
        for (int i = 0; i < n; ++i) {
            w[i] = 2.0 * v[i] - (i > 0 ? v[i - 1] : 0.0) - (i + 1 < n ? v[i + 1] : 0.0);
            norm2 += w[i] * w[i];
        }
        double norm = std::sqrt(norm2);
        if (norm == 0.0) norm = 1.0;
        for (int i = 0; i < n; ++i) v[i] = w[i] / norm;
        lam = 0.0;
        for (int i = 0; i < n; ++i) {
            double av = 2.0 * v[i] - (i > 0 ? v[i - 1] : 0.0) - (i + 1 < n ? v[i + 1] : 0.0);
            lam += v[i] * av;
        }
    }
    std::cout << std::fixed << std::setprecision(6) << lam << '\n';
    return 0;
}
