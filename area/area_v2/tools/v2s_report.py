#!/usr/bin/env python3
"""Final attempt (2026-12-12): version 2b with structure-screen AIGs as extra inputs (label v2s,
tools/online_structural.py) against version 2b without them (v2b on test, memoh0q40s on
validation). Same deadline, workers, k and seed.

Both runs are scored against the circuit's own inputs only, so the screen's AIGs count as gain:
  dQ      Q of the archive at the deadline minus Q of the inputs (Eq. 1, L0 and A0 of the inputs)
  score   dQ of v2s over dQ of v2b
  smallest  fewest ANDs at any depth, and its depth
  shallow   area of the front at L0, L0+1, L0+2

Run inside WSL from the repository root:
  python3 area/area_v2/tools/v2s_report.py
"""
import csv
import glob
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import library as lib  # noqa: E402

ONLINE = os.path.join(os.path.dirname(HERE), "data/redo/online")


def load(d, originals):
    nodes = list(csv.DictReader(open(os.path.join(d, "nodes.csv"))))
    pts = [(int(n["L"]), int(n["A"])) for n in nodes]
    ins = [(int(n["L"]), int(n["A"])) for n in nodes
           if n["action"] == "input" and os.path.basename(n["path"]) in originals]
    screen = [(int(n["L"]), int(n["A"])) for n in nodes
              if n["action"] == "input" and os.path.basename(n["path"]) not in originals]
    return pts, ins, screen


def at(pts, d):
    c = [a for l, a in pts if l <= d]
    return min(c) if c else None


def main():
    rows = []
    for ref, sub in (("memoh0q40s", "val_v2"), ("v2b", "test")):
        for d in sorted(glob.glob(os.path.join(ONLINE, sub, "*_v2s"))):
            if not os.path.exists(os.path.join(d, "nodes.csv")):
                continue
            b = os.path.basename(d)[:-4]
            originals = {os.path.basename(f) for f in glob.glob(os.path.join(lib.roots_dir(b), "*.aig"))}
            pts_s, ins, screen = load(d, originals)
            pts_r, ins_r, _ = load(os.path.join(ONLINE, sub, f"{b}_{ref}"), originals)
            L0 = min(l for l, a in ins)
            A0 = min(a for l, a in ins if l == L0)
            q0 = lib.quality(ins, L0, A0)
            dq_s, dq_r = lib.quality(pts_s, L0, A0) - q0, lib.quality(pts_r, L0, A0) - q0
            ms = min(pts_s, key=lambda p: (p[1], p[0]))
            mr = min(pts_r, key=lambda p: (p[1], p[0]))
            msc = min(screen, key=lambda p: (p[1], p[0])) if screen else None
            rows.append((sub, b, ref, L0, A0, mr, ms, msc, dq_r, dq_s,
                         [at(pts_r, L0 + k) for k in range(3)], [at(pts_s, L0 + k) for k in range(3)],
                         lib.pareto(pts_r), lib.pareto(pts_s)))
    print(f"{'set':7s} {'root':6s} {'L0':>3s} {'ref smallest':>13s} {'screen AIG':>11s} {'v2s smallest':>13s} "
          f"{'cut':>7s} {'ref dQ':>7s} {'v2s dQ':>7s} {'score':>6s}  shallow ref -> v2s")
    for sub, b, ref, L0, A0, mr, ms, msc, dq_r, dq_s, sh_r, sh_s, fr, fs in rows:
        sc = dq_s / dq_r if dq_r > 0 else float("nan")
        print(f"{sub:7s} {b:6s} {L0:3d} {mr[1]:>8d}/{mr[0]:<4d} "
              + (f"{msc[1]:>6d}/{msc[0]:<4d}" if msc else f"{'-':>11s}")
              + f" {ms[1]:>8d}/{ms[0]:<4d} {100 * (ms[1] / mr[1] - 1):+6.1f}% {1e3 * dq_r:7.1f} {1e3 * dq_s:7.1f} "
              f"{sc:6.2f}  {'/'.join(map(str, sh_r))} -> {'/'.join(map(str, sh_s))}")
        print(f"{'':7s} {ref:>10s} front {' '.join(f'{a}/{l}' for l, a in fr)}")
        print(f"{'':7s} {'v2s':>10s} front {' '.join(f'{a}/{l}' for l, a in fs)}")


if __name__ == "__main__":
    main()
