"""Reference quicksort used by completion and comparison tests."""


def swap(items, i, j):
    items[i], items[j] = items[j], items[i]


def partition(items, low, high):
    pivot = items[high]
    i = low - 1
    for j in range(low, high):
        if items[j] <= pivot:
            i += 1
            swap(items, i, j)
    swap(items, i + 1, high)
    return i + 1


def quick_sort(items, low, high):
    if low < high:
        p = partition(items, low, high)
        quick_sort(items, low, p - 1)
        quick_sort(items, p + 1, high)


def print_items(items):
    for value in items:
        print(value, end=" ")
    print()
