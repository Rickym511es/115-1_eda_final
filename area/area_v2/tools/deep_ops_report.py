#!/usr/bin/env python3
"""Report of tools/deep_ops.py next to the eslim2 runs of tools/eslim_long.py (same starts).

Usage: python area/area_v2/tools/deep_ops_report.py area/area_v2/data/redo
"""
import csv
import os
import sys
from collections import defaultdict

base = sys.argv[1]
ops = list(csv.DictReader(open(os.path.join(base, "deep_ops", "results.csv"))))
esl = list(csv.DictReader(open(os.path.join(base, "eslim_long", "results.csv"))))
ref = {}
for r in esl:
    if int(r["t"]) == 900:
        ref[(r["bench"], f"eslim2 -D{r['mode']} {r['arm']}")] = (int(r["A"]), int(r["L"]))
res, start, role = {}, {}, {}
for r in ops:
    start[r["bench"]] = (int(r["start_A"]), int(r["start_L"]))
    role[r["bench"]] = r["role"]
    if r["A"]:
        res[(r["bench"], r["op"])] = (int(r["A"]), int(r["L"]))
bad = [r for r in ops if r["cec"] != "ok"]
print(f"deep_ops rows {len(ops)}, not cec ok: {len(bad)} {[(r['bench'], r['op'], r['status']) for r in bad]}")

groups = [("small (21x)", ["ex211", "ex214", "ex216", "ex217", "ex212"],
           ["deepsyn", "rrr2 -Y2"]),
          ("large", ["ex206", "ex207", "ex296", "ex298", "ex227", "ex226", "ex297"],
           ["deepsyn", "rrr2 -Y2 -K500", "eslim2 -W"])]
refs = ["eslim2 -D1 chain", "eslim2 -D0 chain", "eslim2 -D0 long"]
for title, benches, names in groups:
    cols = refs + names
    print(f"\n== {title}: A/L after 900 s (cut vs start); * = smallest")
    print(f"{'circuit':13s} {'start':>10s} " + " ".join(f"{c:>21s}" for c in cols))
    wins = defaultdict(int)
    cuts = defaultdict(list)
    for b in benches:
        if b not in start:
            continue
        sA, sL = start[b]
        vals = {c: (ref.get((b, c)) if c in refs else res.get((b, c))) for c in cols}
        best = min(v[0] for v in vals.values() if v)
        cells = []
        for c in cols:
            v = vals[c]
            if not v:
                cells.append("-")
                continue
            cut = 100 * (1 - v[0] / sA)
            cells.append(f"{'*' if v[0] == best else ''}{v[0]}/{v[1]} ({cut:4.1f}%)")
            if role[b] != "test":
                cuts[c].append(cut)
                wins[c] += v[0] == best
        print(f"{b + ' ' + role[b]:13s} {f'{sA}/{sL}':>10s} " + " ".join(f"{x:>21s}" for x in cells))
    print("   train/val mean cut: " + ", ".join(
        f"{c} {sum(cuts[c]) / len(cuts[c]):.1f}% (best on {wins[c]})" for c in cols if cuts[c]))

print("\n== deepsyn, best so far at 60 / 300 / 900 s")
for r in ops:
    if r["op"] == "deepsyn":
        print(f"   {r['bench']:6s} start {r['start_A']}/{r['start_L']}: {r['at60']}  {r['at300']}  {r['at900']}")
