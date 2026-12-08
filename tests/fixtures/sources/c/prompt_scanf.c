#include <stdio.h>

/* No fflush and no setvbuf on purpose: on a pipe the prompt may not appear before scanf. */
int main(void) {
    int n = 0;
    printf("Enter n: ");
    if (scanf("%d", &n) == 1) {
        printf("\nn squared is %d\n", n * n);
    }
    return 0;
}
