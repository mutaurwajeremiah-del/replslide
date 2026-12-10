# Practice: Binary search

_First-year university students. Answer every question; show your reasoning._

## Question 1 (multiple choice)

In binary search, why do we write lo = mid + 1 instead of lo = mid when arr[mid] < target?

A. To guarantee the interval strictly shrinks and avoid an infinite loop on 2 elements
B. Because mid is always even
C. To skip duplicate values automatically
D. It makes the algorithm O(1)

## Question 2 (Trace and predict)

Trace a 4-line minimal example of Binary search and predict the exact output before running.

## Question 3 (Put the steps in order)

Arrange the 5 scrambled steps/blocks for Binary search (omit the 1 misconception distractor).

    Subgoal 2 (Probe midpoint): Compute mid = lo + (hi - lo) // 2 without overflow.
    Subgoal 4 (Terminate): Return mid on match, or -1 when lo > hi.
    Subgoal 1 (Establish invariant): Target, if present, always lies in arr[lo..hi].
    Subgoal 3 (Shrink strictly): Update lo = mid + 1 or hi = mid - 1 so interval shrinks every step.

## Question 4 (Complete the solution)

Complete the missing final subgoal step in the worked example of Binary search.

## Question 5 (Find and fix the bug)

Diagnose and fix the intentional boundary bug in the Binary search counterexample.
