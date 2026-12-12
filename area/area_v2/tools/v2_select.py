#!/usr/bin/env python3
"""Version 2 settings from the validation runs (strategy_check.pdf, "Version 2").

Rules fixed before the runs: per circuit, an arm's score is its dQ divided by the reference arm's
dQ, capped at 2; circuits where the reference gains nothing are left out; arms are compared by
the mean score.

  phase1   reference s5knn; prints the kept memory arm (memoh0 or memoh2, ties to memoh0)
  phase2   reference the kept arm (q = 0); prints the largest q in {0.4, 0.2} with mean >= 0.90,
           else 0
  phase3   version 2b (memoh0q40s) against version 2 (memoh0q40): prints "keep" if the mean
           score is at least 0.95 and the mean area cut at L0 at least 90% of version 2's
  report   prints dQ, the smallest AIG at L0 (A/L) and the front for every arm

Run inside WSL from the repository root:
  python3 area/area_v2/tools/v2_select.py phase1 --out area/area_v2/data/redo/online/val_v2
"""
import argparse
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import library as lib  # noqa: E402

ARGS = {"memoh0": "--overhead 0 --memory", "memoh2": "--memory"}


def read(path):
    return list(csv.DictReader(open(path))) if os.path.exists(path) else []


def summary(d):
    """dQ over the inputs, the smallest AIG at L0 and the front of one run, or None."""
    nodes = read(os.path.join(d, "nodes.csv"))
    if not nodes:
        return None
    ins = [n for n in nodes if n["action"] == "input"]
    L0 = min(int(n["L"]) for n in ins)
    A0 = min(int(n["A"]) for n in ins if int(n["L"]) == L0)
    pts = [(int(n["L"]), int(n["A"])) for n in nodes]
    q0 = lib.quality([(int(n["L"]), int(n["A"])) for n in ins], L0, A0)
    q = lib.quality(pts, L0, A0)
    return {"dq": q - q0, "L0": L0, "A0": A0, "A_L0": min(a for l, a in pts if l == L0),
            "front": lib.pareto(pts)}


def scores(out, benches, arm, ref):
    vals = []
    for b in benches:
        r, a = summary(os.path.join(out, f"{b}_{ref}")), summary(os.path.join(out, f"{b}_{arm}"))
        if r is None or a is None or r["dq"] <= 0:
            continue
        vals.append(min(2.0, a["dq"] / r["dq"]))
    return sum(vals) / len(vals) if vals else 0.0, len(vals)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["phase1", "phase2", "phase3", "report"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--kept", default="memoh0")
    ap.add_argument("--set", default="validation")
    ap.add_argument("--arms", nargs="+", default=None)
    args = ap.parse_args()
    benches = lib.bench_set(args.set)
    if args.mode == "phase1":
        m0, n0 = scores(args.out, benches, "memoh0", "s5knn")
        m2, n2 = scores(args.out, benches, "memoh2", "s5knn")
        print(f"memoh0 {m0:.3f} ({n0} circuits), memoh2 {m2:.3f} ({n2})", file=sys.stderr)
        print("memoh0" if m0 >= m2 else "memoh2")
    elif args.mode == "phase2":
        chosen = "0"
        for q in ("0.4", "0.2"):
            m, n = scores(args.out, benches, f"{args.kept}q{q[2:]}0", args.kept)
            print(f"q={q}: {m:.3f} ({n} circuits)", file=sys.stderr)
            if m >= 0.90 and chosen == "0":
                chosen = q
        print(chosen)
    elif args.mode == "phase3":
        m, n = scores(args.out, benches, "memoh0q40s", "memoh0q40")

        def cut(arm):
            c = [1 - s["A_L0"] / s["A0"] for s in (summary(os.path.join(args.out, f"{b}_{arm}"))
                                                    for b in benches) if s]
            return sum(c) / len(c)
        c2, c2b = cut("memoh0q40"), cut("memoh0q40s")
        print(f"score {m:.3f} ({n} circuits); L0 cut v2 {100 * c2:.1f}%, v2b {100 * c2b:.1f}%",
              file=sys.stderr)
        print("keep" if m >= 0.95 and c2b >= 0.9 * c2 else "reject")
    else:
        arms = args.arms or ["s5knn", "memoh2", "memoh0", f"{args.kept}q20", f"{args.kept}q40"]
        for b in benches:
            print(b)
            for arm in arms:
                s = summary(os.path.join(args.out, f"{b}_{arm}"))
                if s is None:
                    continue
                front = " ".join(f"{a}/{l}" for l, a in s["front"])
                print(f"  {arm:10s} dQ {1e3 * s['dq']:8.1f}  L0 {s['A_L0']}/{s['L0']} "
                      f"(input {s['A0']}/{s['L0']})  front {front}")
        for arm in arms[1:]:
            ref = "s5knn" if arm in ARGS else args.kept
            m, n = scores(args.out, benches, arm, ref)
            print(f"{arm} against {ref}: mean score {m:.3f} over {n} circuits")


if __name__ == "__main__":
    main()
