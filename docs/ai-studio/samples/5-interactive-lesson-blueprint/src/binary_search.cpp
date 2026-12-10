#include <algorithm>
#include <iostream>
#include <vector>

int binary_search(const std::vector<int>& arr, int target) {
    int lo = 0, hi = static_cast<int>(arr.size()) - 1;
    while (lo <= hi) {
        int mid = lo + (hi - lo) / 2;
        if (arr[mid] == target) return mid;
        if (arr[mid] < target) lo = mid + 1;
        else hi = mid - 1;
    }
    return -1;
}

int main() {
    int n = 0;
    if (!(std::cin >> n) || n <= 0) { std::cout << -1 << '\n'; return 0; }
    std::vector<int> arr(n);
    for (int i = 0; i < n; ++i) std::cin >> arr[i];
    std::sort(arr.begin(), arr.end());
    std::cout << binary_search(arr, arr.back()) << '\n';
    return 0;
}
