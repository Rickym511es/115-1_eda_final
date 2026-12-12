#!/usr/bin/env python3
"""Summaries of stages S2 and S3 of the corrected experiment (docs/strategy_check.pdf, Sec. 5).

  python3 area/area_v2/tools/analyze_stages.py [--out area/area_v2/data/redo/stages]

Every result is valued by its gain in Q (area_strategy.pdf, Eq. 1) against the frozen front
of its snapshot. "strict" follows the strategy (shallower results count zero); "keep" also
counts them (strategy_check.pdf, item 1).
"""
import argparse
import csv
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import library as lib  # noqa: E402
import probe_actions as pa  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))


def load(args):
    snaps = {(s["bench"], s["snapshot"]): s
             for s in csv.DictReader(open(os.path.join(args.out, "snapshots.csv")))}
    roots = {}
    for (b, _), s in snaps.items():
        if s["prev"] == "input":
            L, A = int(s["L"]), int(s["A"])
            if b not in roots or (L, A) < roots[b]:
                roots[b] = (L, A)
    stairs = {k: lib.Staircase(pa.parse_front(s["front"]), *roots[k[0]]) for k, s in snaps.items()}
    return snaps, roots, stairs


def value(r, stairs, snapshot=None, keep=False):
    if r["status"] != "ok" or r["L"] == "":
        return 0.0
    d = r["direction"]
    if d not in lib.LEGAL and not (keep and d == "shallower"):
        return 0.0
    st = stairs[(r["bench"], snapshot or r["snapshot"])]
    return st.gain(int(r["L"]), int(r["A"]))


def kind(label):
    return "input" if label in ("in_shallow", "in_small", "early") else "pilot"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "area/area_v2/data/redo/stages"))
    args = ap.parse_args()
    snaps, roots, stairs = load(args)
    s2 = list(csv.DictReader(open(os.path.join(args.out, "S2.csv"))))

    print("S2: every action on every snapshot (seed 1); dQ x1e3 summed, rate = dQ per minute")
    print(f"{'action':12s} {'n':>3s} {'fail':>4s} {'legal+':>6s} {'shal':>4s} "
          f"{'dQ in':>8s} {'dQ pl':>8s} {'keep pl':>9s} {'sec':>5s} {'rate in':>8s} {'rate pl':>8s}")
    by = defaultdict(list)
    for r in s2:
        if r["variant"] == "base" and r["seed"] == "1":
            by[r["action"]].append(r)
    for name in lib.LIBRARY:
        rows = by.get(name, [])
        if not rows:
            continue
        fail = sum(r["status"] != "ok" for r in rows)
        legal = sum(r["direction"] in lib.LEGAL for r in rows)
        shal = sum(r["direction"] == "shallower" for r in rows)
        qi = sum(value(r, stairs) for r in rows if kind(r["snapshot"]) == "input")
        qc = sum(value(r, stairs) for r in rows if kind(r["snapshot"]) == "pilot")
        kc = sum(value(r, stairs, keep=True) for r in rows if kind(r["snapshot"]) == "pilot")
        ti = sum(float(r["seconds"]) + lib.OVERHEAD for r in rows if kind(r["snapshot"]) == "input")
        tc = sum(float(r["seconds"]) + lib.OVERHEAD for r in rows if kind(r["snapshot"]) == "pilot")
        sec = sum(float(r["seconds"]) for r in rows) / len(rows)
        print(f"{name:12s} {len(rows):3d} {fail:4d} {legal:6d} {shal:4d} {1e3 * qi:8.2f} "
              f"{1e3 * qc:8.2f} {1e3 * kc:9.2f} {sec:5.0f} {6e4 * qi / max(ti, 1):8.3f} {6e4 * qc / max(tc, 1):8.3f}")
    allq = sum(value(r, stairs) for r in s2 if r["variant"] == "base")
    keepq = sum(value(r, stairs, keep=True) for r in s2 if r["variant"] == "base")
    print(f"strict total {1e3 * allq:.2f}, keeping shallower results {1e3 * keepq:.2f} "
          f"(+{100 * (keepq - allq) / max(allq, 1e-12):.0f}%)")

    # seed noise on the middle snapshots
    print("\nSeed noise (pl_mid): A of seed 1 / seed 2")
    pairs = defaultdict(dict)
    for r in s2:
        if r["snapshot"] == "pl_mid" and r["variant"] == "base" and r["status"] == "ok":
            pairs[(r["bench"], r["action"])][r["seed"]] = int(r["A"])
    for name in lib.LIBRARY:
        cells = []
        for b in sorted({k[0] for k in pairs}):
            p = pairs.get((b, name), {})
            if "1" in p and "2" in p:
                cells.append(f"{b}:{p['1']}/{p['2']}")
        if cells:
            print(f"  {name:12s} " + " ".join(cells))

    path = os.path.join(args.out, "S3.csv")
    if not os.path.exists(path):
        return
    s3 = list(csv.DictReader(open(path)))
    s2_1 = {(r["bench"], r["snapshot"], r["action"]): r for r in s2
            if r["variant"] == "base" and r["seed"] == "1"}
    long_names = sorted({r["action"][:-4] for r in s3 if r["action"].endswith(" T30")})
    print("\nS3 durations: mean dQ x1e3 per snapshot by time limit (S2: the S2 run, at the "
          "action's own limit; strict / keeping shallower results)")
    for name in long_names:
        at = defaultdict(list)
        lim = lib.LIBRARY[name].limit
        for r in s3:
            for t in (30, 120, 300):
                if r["action"] == f"{name} T{t}":
                    at[str(t)].append((value(r, stairs), value(r, stairs, keep=True)))
                    if t == 30:
                        first = s2_1.get((r["bench"], r["snapshot"], name))
                        if first:
                            at[f"{lim}(S2)"].append((value(first, stairs),
                                                     value(first, stairs, keep=True)))
        order = sorted(at, key=lambda k: (int(k.split("(")[0]), k))
        print(f"  {name}: " + "  ".join(
            f"{k}s {1e3 * sum(a for a, _ in at[k]) / len(at[k]):.2f}/"
            f"{1e3 * sum(b for _, b in at[k]) / len(at[k]):.2f}" for k in order)
            + f"  (n={len(at['30'])})")
    for name in sorted({r["action"][:-5] for r in s3 if r["action"].endswith(" T120")} - set(long_names)):
        a = [value(r, stairs) for r in s3 if r["action"] == f"{name} T120"]
        b = [value(s2_1[(r["bench"], r["snapshot"], name)], stairs) for r in s3
             if r["action"] == f"{name} T120" and (r["bench"], r["snapshot"], name) in s2_1]
        if a and b:
            print(f"  {name}: 60s {1e3 * sum(b) / len(b):.2f}  120s {1e3 * sum(a) / len(a):.2f}")

    # one 120 s run vs two independent 60 s runs vs a chained 60+60 s run
    paired = {r["variant"][6:] for r in s3 if r["variant"].startswith("after ")}
    for name in [n for n in long_names if n in paired]:
        one, two, chain = [], [], []
        for r in s3:
            if r["action"] != f"{name} T120":
                continue
            key = (r["bench"], r["snapshot"])
            front = pa.parse_front(snaps[key]["front"])
            L0, A0 = roots[r["bench"]]
            one.append(value(r, stairs))
            first = s2_1.get((r["bench"], r["snapshot"], name))
            second = [x for x in s3 if x["bench"] == r["bench"] and x["snapshot"] == r["snapshot"]
                      and x["action"] == name and x["variant"] == "seed2"]
            chained = [x for x in s3 if x["bench"] == r["bench"]
                       and x["snapshot"] == f"{r['snapshot']}+{name}" and x["action"] == name]
            pts = []
            for x in [first] + second:
                if x and x["status"] == "ok" and x["direction"] in lib.LEGAL:
                    pts.append((int(x["L"]), int(x["A"])))
            two.append(lib.gain(front, pts, L0, A0))
            pts = []
            if first and first["status"] == "ok" and first["direction"] in lib.LEGAL:
                pts.append((int(first["L"]), int(first["A"])))
                for x in chained:
                    if x["status"] == "ok" and x["direction"] in lib.LEGAL:
                        pts.append((int(x["L"]), int(x["A"])))
            chain.append(lib.gain(front, pts, L0, A0))
        if one:
            n = len(one)
            print(f"\nSame 120 s of {name}, three ways (mean dQ x1e3 per snapshot): one 120 s run "
                  f"{1e3 * sum(one) / n:.2f}   two 60 s seeds {1e3 * sum(two) / n:.2f}   "
                  f"chained 60+60 s {1e3 * sum(chain) / n:.2f}   (n={n})")

    # ordered pairs: extra return of j after i, against j run independently on the snapshot
    for keep in (False, True):
        pairs_table(s3, s2_1, snaps, roots, keep)


def pairs_table(s3, s2_1, snaps, roots, keep):
    """Ordered pairs. Strict: a first result that is not legal (e.g. shallower) is never
    archived, so the pair does not exist and its second step counts zero; keep: shallower
    first results are archived and used as starts (S5b)."""
    ok = lib.LEGAL + (("shallower",) if keep else ())
    print(f"\nOrdered pairs i -> j ({'keeping shallower results' if keep else 'strict'}): "
          f"mean extra dQ x1e3 of the second step (after i / independent j)")
    names = sorted({r["variant"][6:] for r in s3 if r["variant"].startswith("after ")})
    for i in names:
        cells = []
        for j in names:
            after, indep = [], []
            for r in s3:
                if r["variant"] != f"after {i}" or r["action"] != j:
                    continue
                snap = r["snapshot"].split("+")[0]
                key = (r["bench"], snap)
                front = pa.parse_front(snaps[key]["front"])
                L0, A0 = roots[r["bench"]]
                first = s2_1.get((r["bench"], snap, i))
                pre = []
                if first and first["status"] == "ok" and first["direction"] in ok:
                    pre.append((int(first["L"]), int(first["A"])))
                base = front + pre
                pt = []
                if pre and r["status"] == "ok" and r["direction"] in ok:
                    pt.append((int(r["L"]), int(r["A"])))
                after.append(lib.gain(base, pt, L0, A0))
                ind = [x for x in s3 if x["bench"] == r["bench"] and x["snapshot"] == snap
                       and x["action"] == j and x["variant"] == "seed2"]
                ip = [(int(x["L"]), int(x["A"])) for x in ind
                      if x["status"] == "ok" and x["direction"] in ok]
                indep.append(lib.gain(base, ip, L0, A0))
            if after:
                cells.append(f"{j}: {1e3 * sum(after) / len(after):.2f}/"
                             f"{1e3 * sum(indep) / len(indep):.2f}")
        print(f"  after {i:9s} " + "   ".join(cells))


if __name__ == "__main__":
    main()
