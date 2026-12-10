"""Binary search vs linear scan demonstration with count_then_values input format."""
import sys

def binary_search(arr: list[int], target: int) -> int:
    lo, hi = 0, len(arr) - 1
    while lo <= hi:
        mid = lo + (hi - lo) // 2
        if arr[mid] == target:
            return mid
        if arr[mid] < target:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1

if __name__ == "__main__":
    nums = [int(x) for x in sys.stdin.read().split()]
    n = nums[0] if nums else 0
    arr = sorted(nums[1:1 + n])
    target = arr[-1] if arr else 0
    print(binary_search(arr, target))
