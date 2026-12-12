#!/usr/bin/env python3
"""Report of tools/deep_chain.py next to the earlier deep-end tests (same starts).

Columns: eslim2 chains (tools/eslim_long.py), one 900 s run of each command (tools/deep_ops.py)
and the chains of tools/deep_chain.py. A/L after 900 s, cut against the start; * = smallest.

Usage: python area/area_v2/tools/deep_chain_report.py area/area_v2/data/redo
"""
import csv
import os
import re
import sys
from collections import defaultdict

base = sys.argv[1]
res, start, role, prog = {}, {}, {}, defaultdict(dict)
for r in csv.DictReader(open(os.path.join(base, "eslim_long", "results.csv"))):
    if r["arm"] == "chain" and r["A"]:
        prog[(r["bench"], f"es{r['mode']} chain")][int(r["t"])] = int(r["A"])
        if int(r["t"]) == 900:
            res[(r["bench"], f"es{r['mode']} chain")] = (int(r["A"]), int(r["L"]))
for r in csv.DictReader(open(os.path.join(base, "deep_ops", "results.csv"))):
    if r["A"]:
        res[(r["bench"], r["op"] + " single")] = (int(r["A"]), int(r["L"]))
chain = list(csv.DictReader(open(os.path.join(base, "deep_chain", "results.csv"))))
if os.path.exists(os.path.join(base, "deep_chain2", "results.csv")):     # second test
    chain += list(csv.DictReader(open(os.path.join(base, "deep_chain2", "results.csv"))))
for r in chain:
    start[r["bench"]] = (int(r["start_A"]), int(r["start_L"]))
    role[r["bench"]] = r["role"]
    prog[(r["bench"], r["arm"])][int(r["t"])] = int(r["A"])
    if int(r["t"]) == 900:
        res[(r["bench"], r["arm"])] = (int(r["A"]), int(r["L"]))
bad = [r for r in chain if r["cec"] not in ("ok", "start")]
print(f"deep_chain rows {len(chain)}, not cec ok: {len(bad)}")
# A single 900 s run that overran by more than 5 s was written to results.csv as the start
# (and its file removed) by the first version of deep_chain.py; take its result from the log.
for line in open(os.path.join(base, "deep_chain", "run.log")):
    m = re.search(r"done (\S+) (rrr single|stochsyn rrr): (\d+)/(\d+) after", line)
    if m:
        res[(m.group(1), m.group(2))] = (int(m.group(3)), int(m.group(4)))
        prog[(m.group(1), m.group(2))][900] = int(m.group(3))

groups = [("small (21x)", ["ex211", "ex214", "ex216", "ex217", "ex212"],
           ["es1 chain", "es0 chain", "rrr2 -Y2 single", "rrr chain", "rrr/es1", "rrr/es0"]),
          ("large", ["ex206", "ex207", "ex296", "ex298", "ex227", "ex226", "ex297"],
           ["es0 chain", "rrr single", "rrr chain", "rrr/es0", "stochsyn rrr", "oes0 chain",
            "rrr/oes0"])]
for title, benches, cols in groups:
    print(f"\n== {title}: A/L after 900 s (cut %); * = smallest")
    print(f"{'circuit':12s} {'start':>9s} " + " ".join(f"{c:>17s}" for c in cols))
    cuts, wins = defaultdict(list), defaultdict(int)
    for b in benches:
        if b not in start:
            continue
        sA, sL = start[b]
        vals = {c: res.get((b, c)) for c in cols}
        best = min(v[0] for v in vals.values() if v)
        cells = []
        for c in cols:
            v = vals[c]
            if not v:
                cells.append("-")
                continue
            cut = 100 * (1 - v[0] / sA)
            cells.append(f"{'*' if v[0] == best else ''}{v[0]}/{v[1]} ({cut:.1f})")
            if role[b] != "test":
                cuts[c].append(cut)
                wins[c] += v[0] == best
        print(f"{b + ' ' + role[b][:5]:12s} {f'{sA}/{sL}':>9s} " + " ".join(f"{x:>17s}" for x in cells))
    print("  train/val mean cut (best on): " + ", ".join(
        f"{c} {sum(cuts[c]) / len(cuts[c]):.1f}% ({wins[c]})" for c in cols if cuts[c]))

print("\n== mean cut of train/val roots at 60 / 120 / 300 / 600 / 900 s")
for title, benches, cols in groups:
    print(f"   {title}")
    for c in cols:
        row = []
        for t in (60, 120, 300, 600, 900):
            xs = [100 * (1 - prog[(b, c)][t] / start[b][0]) for b in benches
                  if b in start and role[b] != "test" and t in prog.get((b, c), {})]
            row.append(f"{sum(xs) / len(xs):5.1f}" if xs else "    -")
        print(f"     {c:16s} " + " ".join(row))
