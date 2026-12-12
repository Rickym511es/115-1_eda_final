#!/usr/bin/env python3
"""Version 2 on the 15 test circuits against the S5 runs of the same seed (strategy_check.pdf,
"Version 2"). Prints per circuit dQ x1e3, the smallest AIG at the root depth L0 and the smallest
AIG overall (A/L), then paired wins, the share of worker time on gainless repeated actions and
on press actions at L0.

  python3 area/area_v2/tools/analyze_v2.py [--out area/area_v2/data/redo/online/test]
"""
import argparse
import collections
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import library as lib  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
ARMS = ["random", "action", "knn", "v2"]
PRESS = {n for n, a in lib.LIBRARY.items() if a.family == "press"}


def read(path):
    return list(csv.DictReader(open(path))) if os.path.exists(path) else []


def summary(d):
    nodes = read(os.path.join(d, "nodes.csv"))
    acts = read(os.path.join(d, "actions.csv"))
    if not nodes:
        return None
    ins = [n for n in nodes if n["action"] == "input"]
    L0 = min(int(n["L"]) for n in ins)
    A0 = min(int(n["A"]) for n in ins if int(n["L"]) == L0)
    pts = [(int(n["L"]), int(n["A"])) for n in nodes]
    dq = lib.quality(pts, L0, A0) - lib.quality([(int(n["L"]), int(n["A"])) for n in ins], L0, A0)
    small = min(pts, key=lambda p: (p[1], p[0]))
    # gainless repeats: an action run at least 4 times on the AIGs grown from one input, never
    # with a gain (as in the S5 analysis of item 6)
    parent = {n["id"]: n["parent"] for n in nodes}

    def root(i):
        while parent.get(i):
            i = parent[i]
        return i
    by = collections.defaultdict(list)
    for a in acts:
        by[(root(a["node"]), a["action"])].append(a)
    busy = sum(float(a["seconds"]) for a in acts) or 1.0
    waste = sum(float(a["seconds"]) for rs in by.values()
                if len(rs) >= 4 and all(float(a["dQ"] or 0) <= 0 for a in rs) for a in rs)
    rootp = sum(float(a["seconds"]) for a in acts
                if a["action"] in PRESS and int(a["start_LA"].split("/")[1]) == L0)
    return {"dq": 1e3 * dq, "L0": L0, "A0": A0, "A_L0": min(a for l, a in pts if l == L0),
            "small": small, "waste": waste / busy, "root": rootp / busy}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "area/area_v2/data/redo/online/test"))
    ap.add_argument("--arms", nargs="+", default=ARMS, help="the last arm is compared with the rest")
    args = ap.parse_args()
    ARMS[:] = args.arms
    main_arm = ARMS[-1]
    runs = {}
    for b in lib.bench_set("test"):
        for s in ARMS:
            r = summary(os.path.join(args.out, f"{b}_{s}"))
            if r:
                runs[(b, s)] = r
    benches = [b for b in lib.bench_set("test") if all((b, s) in runs for s in ARMS)]
    print("dQ x1e3 | smallest AIG at L0 (input) | smallest AIG overall, A/L")
    for b in benches:
        r0 = runs[(b, "knn")]
        print(f"{b}  L0={r0['L0']} input {r0['A0']}/{r0['L0']}")
        for s in ARMS:
            r = runs[(b, s)]
            print(f"  {s:7s} dQ {r['dq']:8.1f}   at L0 {r['A_L0']:6d}/{r['L0']:<3d} "
                  f"smallest {r['small'][1]}/{r['small'][0]}   waste {100 * r['waste']:4.0f}%"
                  f"   L0 press {100 * r['root']:4.0f}%")
    print()
    tot = {s: sum(runs[(b, s)]["dq"] for b in benches) for s in ARMS}
    print("total dQ x1e3: " + "  ".join(f"{s} {tot[s]:.0f}" for s in ARMS))
    best = {b: max(runs[(b, s)]["dq"] for s in ARMS) for b in benches}
    for s in ARMS:
        share = [runs[(b, s)]["dq"] / best[b] for b in benches if best[b] > 0]
        print(f"{s:7s} mean share of best {100 * sum(share) / len(share):5.1f}%   "
              f"mean waste {100 * sum(runs[(b, s)]['waste'] for b in benches) / len(benches):4.1f}%   "
              f"mean L0 press {100 * sum(runs[(b, s)]['root'] for b in benches) / len(benches):4.1f}%")
    for s in ARMS[:-1]:
        w = sum(runs[(b, main_arm)]["dq"] > runs[(b, s)]["dq"] + 1e-9 for b in benches)
        t = sum(abs(runs[(b, main_arm)]["dq"] - runs[(b, s)]["dq"]) <= 1e-9 for b in benches)
        a = sum(runs[(b, main_arm)]["A_L0"] < runs[(b, s)]["A_L0"] for b in benches)
        e = sum(runs[(b, main_arm)]["A_L0"] == runs[(b, s)]["A_L0"] for b in benches)
        print(f"{main_arm} against {s:7s}: dQ wins {w} (ties {t}) of {len(benches)};"
              f" smaller AIG at L0 on {a} (equal {e})")
    for s in ARMS:
        red = [1 - runs[(b, s)]["A_L0"] / runs[(b, s)]["A0"] for b in benches]
        print(f"{s:7s} mean area cut at L0 {100 * sum(red) / len(red):5.1f}%")


if __name__ == "__main__":
    main()
