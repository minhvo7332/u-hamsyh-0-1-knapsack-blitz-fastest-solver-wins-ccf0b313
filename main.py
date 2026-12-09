"""Exact 0/1 knapsack solver (make.fun: 0/1 Knapsack Blitz).

Reads one batch from the input mount and writes one answer line per case
to the output mount.  The mounts are named by the environment, as the
house entries do (MAKEFUN_INPUT_DIR / MAKEFUN_OUTPUT_DIR, defaulting to
/input and /output -- the values the container drivers set); the input
mount holds the single <id>.in file and the program writes <id>.out.
Falls back to stdin/stdout when no input file exists (local testing
only: the grader always mounts the file and closes stdin).

Every answer is the EXACT optimal integer.  Per case, with n usable items
(weight <= W, value > 0), total usable weight Tw and total usable value Tv:

  * Tw <= W            -> every usable item fits: answer is Tv.
  * n * W <= 2,000,000 -> DP over capacities (min cost direction).
  * n * Tv <= 2,000,000 -> DP over values (min weight for each value).
  * n <= 30            -> meet in the middle (exact, 2**(n/2) subsets).
  * otherwise          -> Pareto-frontier DP (exact fallback; the rules
                          guarantee one of the four bounds above holds).

Both DPs run their inner loop in the fastest pure-Python form measured
for the table size (micro-benchmarked locally, Python 3.12): a plain
descending loop for small tables (dimension <= 400, where slice/list-comp
setup costs more than the cells), and a single-pass list comprehension
with a walrus-bound candidate for large tables --
``dp[w:] = [a if a >= (b := y + v) else b for a, y in
zip(dp[w:], dp[:W + 1 - w])]`` -- where the comprehension's inline
bytecode beats both a Python loop and the ``map(max, ...)`` trick (the
map version was ~2.4x slower: one C call per cell costs more than the
comprehension's inline ops).
The slices on the right are snapshots, so each update reads the
pre-item table.  That is what makes a pure-stdlib Python program fast
enough to be timed, not just correct.
"""

import os
import sys
from bisect import bisect_left, bisect_right
from itertools import accumulate

# A DP cell count above this is never chosen when a cheaper exact method
# exists; the rules guarantee n*W <= 2,000,000 or n*Tv <= 2,000,000 or
# n <= 30 or all-fit for every case, so 2,000,000 is the exact bound.
DP_CELL_CAP = 2000000
# Meet in the middle beats a DP once the cheaper DP would touch more than
# this many cells (2**15 subsets per half is ~30k; the DP's comp loop is
# ~60 ns/cell, so the crossover sits well below a million cells).
MITM_CELL_CAP = 500000
# Inner-loop crossover, micro-benchmarked: a descending loop wins at
# dimension <= 400, the walrus list comprehension above it.
SMALL_DIM = 400
INF = 1 << 62


def weight_dp(items, W):
    """Max value for each capacity 0..W. dp[c] after each item is exact."""
    dp = [0] * (W + 1)
    if W <= SMALL_DIM:
        for w, v in items:
            for c in range(W, w - 1, -1):
                nv = dp[c - w] + v
                if nv > dp[c]:
                    dp[c] = nv
    else:
        for w, v in items:
            dp[w:] = [a if a >= (b := y + v) else b
                      for a, y in zip(dp[w:], dp[:W + 1 - w])]
    return dp[W]


def value_dp(items, Tv, W):
    """Min weight achieving each exact value 0..Tv; answer is the largest
    value whose min weight fits.  The suffix minima are non-decreasing in
    the value, so the answer is one C-level accumulate plus a binary
    search instead of a Python-level scan of the table."""
    dp = [INF] * (Tv + 1)
    dp[0] = 0
    if Tv <= SMALL_DIM:
        for w, v in items:
            for c in range(Tv, v - 1, -1):
                nw = dp[c - v] + w
                if nw < dp[c]:
                    dp[c] = nw
    else:
        for w, v in items:
            dp[v:] = [a if a <= (b := y + w) else b
                      for a, y in zip(dp[v:], dp[:Tv + 1 - v])]
    # suf[u] = min weight to reach value >= Tv-u; non-increasing in u.
    suf = list(accumulate(reversed(dp), min))
    # First u with suf[u] <= W, i.e. -suf[u] >= -W on the negated
    # (non-decreasing) sequence; answer value is Tv - u.
    u = bisect_left(suf, -W, key=lambda x: -x)
    return Tv - u


def _subsets(part, W):
    """All (weight, value) subset sums of part with weight <= W.

    Weights are >= 1, so a subset already over W can never become
    feasible by adding items: pruning it during the build is exact.
    """
    res = [(0, 0)]
    for w, v in part:
        res += [(sw + w, sv + v) for sw, sv in res if sw + w <= W]
    return res


def meet_in_middle(items, W):
    """Exact MITM for n <= 30: enumerate both halves, keep the Pareto
    frontier of the right half (weight ascending, value strictly
    increasing), then binary-search the best right partner per left pair.
    """
    half = len(items) // 2
    left = _subsets(items[:half], W)
    right = _subsets(items[half:], W)
    right.sort()
    rw = []
    rv = []
    best = -1
    for w, v in right:
        if v > best:
            best = v
            rw.append(w)
            rv.append(v)
    ans = 0
    for w, v in left:
        i = bisect_right(rw, W - w) - 1
        if i >= 0:
            s = v + rv[i]
            if s > ans:
                ans = s
    return ans


def pareto_dp(items, W):
    """Exact sparse DP over nondominated (weight, value) pairs.  Fallback
    only: the rules guarantee a case always meets a cheaper bound."""
    front = [(0, 0)]
    for w, v in items:
        cand = front + [(fw + w, fv + v) for fw, fv in front if fw + w <= W]
        cand.sort(key=lambda p: (p[0], -p[1]))
        new = []
        best = -1
        for fw, fv in cand:
            if fv > best:
                best = fv
                new.append((fw, fv))
        front = new
    return front[-1][1] if front else 0


def solve_case(items, W, tot_w, tot_v):
    """items: usable (weight <= W, value > 0) pairs; tot_w/tot_v their sums."""
    n = len(items)
    if n == 0 or W == 0:
        return 0
    if tot_w <= W:
        return tot_v
    cost_w = n * W
    cost_v = n * tot_v
    if n <= 30 and min(cost_w, cost_v) > MITM_CELL_CAP:
        return meet_in_middle(items, W)
    if cost_w <= cost_v and cost_w <= DP_CELL_CAP:
        return weight_dp(items, W)
    if cost_v <= DP_CELL_CAP:
        return value_dp(items, tot_v, W)
    if n <= 30:
        return meet_in_middle(items, W)
    return pareto_dp(items, W)


def solve_all(nums):
    """Parse the flat int list: T, then per case N, W, then N (w, v) pairs."""
    if not nums:
        return []
    t = nums[0]
    idx = 1
    out = []
    for _ in range(t):
        n = nums[idx]
        W = nums[idx + 1]
        idx += 2
        items = []
        tot_w = 0
        tot_v = 0
        for _ in range(n):
            w = nums[idx]
            v = nums[idx + 1]
            idx += 2
            if w <= W and v > 0:
                items.append((w, v))
                tot_w += w
                tot_v += v
        out.append(str(solve_case(items, W, tot_w, tot_v)))
    return out


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    in_path = None
    out_path = None
    try:
        names = os.listdir(in_dir)
    except OSError:
        names = []
    in_files = sorted(name for name in names if name.endswith(".in"))
    if in_files:
        stem = in_files[0][:-3]
        in_path = os.path.join(in_dir, in_files[0])
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, stem + ".out")
    if in_path is not None:
        with open(in_path, "rb") as f:
            data = f.read()
    else:
        data = sys.stdin.buffer.read()
    answers = solve_all(list(map(int, data.split())))
    text = "\n".join(answers)
    if text:
        text += "\n"
    if out_path is not None:
        with open(out_path, "w") as f:
            f.write(text)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
