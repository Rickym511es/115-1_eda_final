#!/usr/bin/env python3
"""How much rotation structure a truth table has, beyond the original screen's exact check.

For each circuit:
  strict     f(rot(x, s)) = rot(f(x), s) on every row (what structure_screen.rotation_step needs)
  word rows  the share of rows where that holds, for the best step s (only when w == n)
  relaxed    f_i(rot(x, s)) = f_q(i)(x) ^ C_i for an output permutation q (invariant if q = id)
  sub-table  one input fixed to 0/1: outputs of the rotated (n-1)-input cofactor that equal some
             cofactor output or its complement (best over inputs, values and steps)
  block      only a contiguous block of 3..n-1 inputs rotated: outputs that equal some output or
             its complement (best over blocks and steps)

  python area/area_v2/tools/rotation_probe.py ex252 ex297 ...
"""
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent), str(HERE)]
import tt  # noqa: E402
import screen_solver as ss  # noqa: E402


def matched(T, F, k):
    m = tt.full(k)
    idx = set(F) | {m ^ f for f in F}
    return sum(t in idx for t in T)


def rot_order(k, s, pos=None):
    pos = list(range(k)) if pos is None else pos
    order = list(range(k))
    for i, p in enumerate(pos):
        order[p] = pos[(i + s) % len(pos)]
    return order


def probe(bench):
    n, F = tt.read_truth(ROOT / "benchmarks/truth" / f"{bench}.truth")
    w = len(F)
    m = tt.full(n)
    solver = ss.Solver(n, ss.Config())
    rows = 0.0
    if w == n:
        for s in range(1, n):
            T = [tt.permute(f, n, rot_order(n, s)) for f in F]
            agree = m
            for i in range(n):
                agree &= m ^ (T[i] ^ F[(i - s) % n])
            rows = max(rows, agree.bit_count() / (1 << n))
    relaxed = "-"
    for s in range(1, n):
        rel = solver.permutation_relation(list(F), n, rot_order(n, s))
        if rel:
            q, C = rel
            strict = w == n and q == [(i - s) % n for i in range(n)] and not any(C)
            kind = "strict" if strict else ("invariant" if q == list(range(w)) and not any(C) else f"q={q}")
            relaxed = f"step {s}, group {n // math.gcd(s, n)}, {kind}"
            break
    sub = (0, "")
    for v in range(n):
        for c in (0, 1):
            G = [tt.cofactor(f, v, n, c) for f in F]
            for s in range(1, n - 1):
                e = matched([tt.permute(g, n - 1, rot_order(n - 1, s)) for g in G], G, n - 1)
                sub = max(sub, (e, f"x{v}={c} rot{s}"))
    block = (0, "")
    for L in range(3, n):
        for a in range(n - L + 1):
            for s in range(1, L):
                order = rot_order(n, s, list(range(a, a + L)))
                e = matched([tt.permute(f, n, order) for f in F], F, n)
                block = max(block, (e, f"x{a}..x{a + L - 1} rot{s}"))
    print(f"{bench} n={n} w={w}: word rows {rows:.3f}; relaxed {relaxed}; "
          f"sub-table {sub[0]}/{w} ({sub[1]}); block {block[0]}/{w} ({block[1]})", flush=True)


if __name__ == "__main__":
    for b in sys.argv[1:]:
        probe(b)
