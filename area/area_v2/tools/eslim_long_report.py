#!/usr/bin/env python3
"""Report of tools/eslim_long.py: long run vs chained 60 s runs, A/L at equal seconds.

Usage: python area/area_v2/tools/eslim_long_report.py area/area_v2/data/redo/eslim_long/results.csv
"""
import csv
import sys
from collections import defaultdict

rows = list(csv.DictReader(open(sys.argv[1])))
by = defaultdict(dict)
start = {}
for r in rows:
    key = (r["role"], r["bench"], int(r["mode"]))
    by[key][(r["arm"], int(r["t"]))] = (r["A"], r["L"], r["cec"])
    start[r["bench"]] = (int(r["start_A"]), int(r["start_L"]))
times = sorted({int(r["t"]) for r in rows})
order = {"train": 0, "val": 1, "test": 2}
bad = [r for r in rows if r["cec"] != "ok"]
print(f"rows {len(rows)}, not cec ok: {len(bad)}")
for mode in (1, 0):
    print(f"\n== &eslim2 -D {mode}: A/L after t seconds, long run | chain of 60 s runs")
    print(f"{'circuit':14s} {'start':>11s} | " + " ".join(f"{t:>11d}" for t in times)
          + " | " + " ".join(f"{t:>11d}" for t in times))
    for key in sorted((k for k in by if k[2] == mode), key=lambda k: (order[k[0]], k[1])):
        role, b, _ = key
        sA, sL = start[b]
        cells = []
        for arm in ("long", "chain"):
            for t in times:
                v = by[key].get((arm, t))
                cells.append(f"{v[0]}/{v[1]}" if v and v[0] else "-")
        print(f"{b + ' ' + role:14s} {f'{sA}/{sL}':>11s} | " + " ".join(f"{c:>11s}" for c in cells[:len(times)])
              + " | " + " ".join(f"{c:>11s}" for c in cells[len(times):]))
    # area cut relative to the start at the last time, long vs chain
    print(f"\n   cut at {times[-1]} s (long vs chain), and the long run's cut at each time as a share of its final cut")
    for key in sorted((k for k in by if k[2] == mode), key=lambda k: (order[k[0]], k[1])):
        role, b, _ = key
        sA, _ = start[b]
        def cut(arm, t):
            v = by[key].get((arm, t))
            return 100 * (1 - int(v[0]) / sA) if v and v[0] else float("nan")
        lf, cf = cut("long", times[-1]), cut("chain", times[-1])
        share = " ".join(f"{(cut('long', t) / lf * 100 if lf > 0 else float('nan')):5.0f}%" for t in times)
        print(f"   {b:6s} {role:5s} long {lf:5.1f}%  chain {cf:5.1f}%   long-run progress: {share}")
