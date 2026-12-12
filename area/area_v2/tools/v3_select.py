#!/usr/bin/env python3
"""Version 3 (area_strategy.pdf, Sec. 7, deep-end lane): lane steps per size band from the
validation runs.

Rules fixed before the runs (2026-12-12, 19:45). Validation roots run version 2b (arm
memoh0q40s, done earlier) and version 3 with the lane, one arm per step set chosen on the
training and validation chain tests (tools/deep_chain.py):
  v3lane  steps rrr,es1 (best mean cut on the small roots), on roots below 5000 ANDs
  v3big   steps oes0    (best mean cut on the large roots), on roots of 1000 ANDs and more
Same deadline (600 s), workers (2), k (5) and seed as version 2b. Per root and arm:
  deep   = smallest AND count of the archive at the deadline, version 3 over version 2b
           (below 1: the lane left a smaller AIG)
  score  = dQ of version 3 over dQ of version 2b, capped at 2 (roots where 2b gains nothing
           are left out of the score), as for version 2
Bands by the smallest input AIG: below 1000, 1000-4999, 5000 and up ANDs. In a band an arm
passes if its mean deep is below 1 and its mean score is at least 0.90 (the tolerance used for
version 2); the band takes the passing arm with the lowest mean deep, else it gets no lane.

  select  the validation table, the choice per band and, with --plan FILE, the test plan
          (bench,label,scheduler,arguments) for the test roots of the bands that keep a lane
  report  the same table for one arm against one reference (e.g. --set test --arm v3 --ref v2b)

Run inside WSL from the repository root:
  python3 area/area_v2/tools/v3_select.py select --out area/area_v2/data/redo/online/val_v2 \\
      --arm v3lane:rrr,es1 --arm v3big:oes0 --plan area/area_v2/data/redo/online/test_v3_plan.csv
"""
import argparse
import csv
import glob
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import library as lib  # noqa: E402

BANDS = [(0, 999), (1000, 4999), (5000, 10 ** 9)]
BASE = "--overhead 0 --memory --root-quota 0.4 --root-smallest"


def band_name(band):
    lo, hi = band
    return f"{lo}-{hi}" if hi < 10 ** 9 else f"{lo}+"


def band_of(size):
    return next(b for b in BANDS if b[0] <= size <= b[1])


def smallest_input(bench):
    sizes = [s[1] for s in (lib.aig_stats(f) for f in
                            glob.glob(os.path.join(lib.roots_dir(bench), "*.aig"))) if s]
    return min(sizes)


def read(path):
    return list(csv.DictReader(open(path))) if os.path.exists(path) else []


def summary(d):
    nodes = read(os.path.join(d, "nodes.csv"))
    if not nodes:
        return None
    ins = [n for n in nodes if n["action"] == "input"]
    L0 = min(int(n["L"]) for n in ins)
    A0 = min(int(n["A"]) for n in ins if int(n["L"]) == L0)
    pts = [(int(n["L"]), int(n["A"])) for n in nodes]
    q0 = lib.quality([(int(n["L"]), int(n["A"])) for n in ins], L0, A0)
    small = min(nodes, key=lambda n: (int(n["A"]), int(n["L"])))
    acts = read(os.path.join(d, "actions.csv"))
    lane = [a for a in acts if a.get("lane") == "1"]
    return {"dq": lib.quality(pts, L0, A0) - q0, "in_min": min(int(n["A"]) for n in ins),
            "min": (int(small["A"]), int(small["L"])),
            "by_lane": small["action"].startswith("lane"),
            "lane_steps": len(lane), "lane_sec": sum(float(a["seconds"]) for a in lane),
            "front": lib.pareto(pts)}


def table(out, benches, arm, ref):
    """Per-root rows (size, bench, ref summary, arm summary) and the printed table."""
    rows = []
    for b in benches:
        r = summary(os.path.join(out, f"{b}_{ref}"))
        a = summary(os.path.join(out, f"{b}_{arm}"))
        if r and a:
            rows.append((r["in_min"], b, r, a))
    rows.sort()
    print(f"== {arm} against {ref}")
    print(f"{'root':6s} {'input':>6s} {ref + ' smallest':>16s} {arm + ' smallest':>14s} {'deep':>6s} "
          f"{'ref dQ':>7s} {'dQ':>7s} {'score':>6s}  lane")
    for size, b, r, a in rows:
        deep = a["min"][0] / r["min"][0]
        sc = min(2.0, a["dq"] / r["dq"]) if r["dq"] > 0 else float("nan")
        print(f"{b:6s} {size:6d} {r['min'][0]:>11d}/{r['min'][1]:<4d} {a['min'][0]:>9d}/{a['min'][1]:<4d} "
              f"{deep:6.3f} {1e3 * r['dq']:7.1f} {1e3 * a['dq']:7.1f} {sc:6.2f}  "
              f"{a['lane_steps']} steps {a['lane_sec']:.0f} s"
              + (", smallest from the lane" if a["by_lane"] else ""))
        print(f"{'':6s} {ref:>10s} front {' '.join(f'{x}/{l}' for l, x in r['front'])}")
        print(f"{'':6s} {arm:>10s} front {' '.join(f'{x}/{l}' for l, x in a['front'])}")
    return rows


def band_means(rows, band):
    sel = [(r, a) for size, _, r, a in rows if band[0] <= size <= band[1]]
    if not sel:
        return None
    deep = sum(a["min"][0] / r["min"][0] for r, a in sel) / len(sel)
    scs = [min(2.0, a["dq"] / r["dq"]) for r, a in sel if r["dq"] > 0]
    return len(sel), deep, (sum(scs) / len(scs) if scs else 0.0)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["select", "report"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--arm", action="append", required=True,
                    help="select: LABEL:STEPS (repeat); report: LABEL")
    ap.add_argument("--ref", default="memoh0q40s")
    ap.add_argument("--set", default="validation")
    ap.add_argument("--plan", help="select: write the test plan here")
    args = ap.parse_args()
    benches = lib.bench_set(args.set)
    if args.mode == "report":
        rows = table(args.out, benches, args.arm[0], args.ref)
        for band in BANDS:
            m = band_means(rows, band)
            if m:
                print(f"band {band_name(band)}: {m[0]} roots, mean deep {m[1]:.3f}, "
                      f"mean score {m[2]:.3f}")
        return
    arms = [a.split(":", 1) for a in args.arm]
    rows = {label: table(args.out, benches, label, args.ref) for label, _ in arms}
    choice = {}
    for band in BANDS:
        best = None
        for label, steps in arms:
            m = band_means(rows[label], band)
            if m is None:
                continue
            ok = m[1] < 1 and m[2] >= 0.90
            print(f"band {band_name(band)} {label} ({steps}): {m[0]} roots, mean deep {m[1]:.3f}, "
                  f"mean score {m[2]:.3f} -> {'pass' if ok else 'fail'}")
            if ok and (best is None or m[1] < best[2]):
                best = (label, steps, m[1])
        choice[band] = best
        print(f"band {band_name(band)}: " + (f"lane {best[1]} ({best[0]})" if best else "no lane"))
    if args.plan:
        plan = []
        for b in lib.bench_set("test"):
            size = smallest_input(b)
            best = choice[band_of(size)]
            if best:
                plan.append((size, b, best[1]))
        plan.sort()
        with open(args.plan, "w", newline="") as fh:
            w = csv.writer(fh)
            for size, b, steps in plan:
                w.writerow([b, "v3", "knn", f"{BASE} --deep-lane {steps}"])
        print(f"test plan: {len(plan)} roots: " + " ".join(f"{b}({steps})" for _, b, steps in plan))


if __name__ == "__main__":
    main()
