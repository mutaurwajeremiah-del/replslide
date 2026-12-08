#include <stdio.h>
void swap(int *x, int *y) { int t = *x; *x = *y; *y = t; }
int main(void) {
    int a[4] = {5, 2, 9, 1};
    int n = 4;
    for (int i = 0; i < n - 1; i++)
        for (int j = 0; j < n - 1 - i; j++)
            if (a[j] > a[j + 1]) swap(&a[j], &a[j + 1]);
    printf("%d %d %d %d\n", a[0], a[1], a[2], a[3]);
    return 0;
}
