#!/usr/bin/env python3
"""Stage S6 (docs/strategy_check.pdf, Sec. 5): analysis of the frozen online comparison.

  py area/area_v2/tools/analyze_online.py [--out area/area_v2/data/redo/online/test] [--figure ...]

Prints, per test benchmark and scheduler: Q at the deadline, its gain over the inputs, the final
front (ANDs/levels), how much Q the logged shallower results would add (item 1), actions that
kept failing on a root (item 6), and the share of worker time spent outside ABC.
"""
import argparse
import csv
import math
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import library as lib  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
REDO = os.path.join(ROOT, "area/area_v2/data/redo")
TEST = []   # the 15 test circuits, set in main() from split.csv
SCHEDULERS = ["random", "exhaustive", "action", "knn"]
LABEL = {"random": "uniform random", "exhaustive": "exhaustive greedy",
         "action": "action-only greedy", "knn": "AIG-specific (kNN) greedy"}
COLOR = {"random": "#52514E", "exhaustive": "#C2410C", "action": "#2563EB", "knn": "#1D9E75"}


def read(path):
    return list(csv.DictReader(open(path))) if os.path.exists(path) else []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(REDO, "online/test"))
    ap.add_argument("--figure", default=os.path.join(ROOT, "area/area_v2/docs/figures/redo_online_q.png"))
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--suffix", default="", help="run directory suffix, e.g. _keep or _s2")
    args = ap.parse_args()
    TEST[:] = lib.bench_set("test")
    runs = {}
    for b in TEST:
        for s in SCHEDULERS:
            d = os.path.join(args.out, f"{b}_{s}{args.suffix}")
            prog = read(os.path.join(d, "progress.csv"))
            if not prog:
                continue
            nodes = read(os.path.join(d, "nodes.csv"))
            acts = read(os.path.join(d, "actions.csv"))
            front = read(os.path.join(d, "front.csv"))
            shal = read(os.path.join(d, "shallower.csv"))
            ins = [n for n in nodes if n["action"] == "input"]
            L0 = min(int(n["L"]) for n in ins)
            A0 = min(int(n["A"]) for n in ins if int(n["L"]) == L0)
            pts = [(int(n["L"]), int(n["A"])) for n in nodes]
            q0 = lib.quality([(int(n["L"]), int(n["A"])) for n in ins], L0, A0)
            q = lib.quality(pts, L0, A0)
            qk = lib.quality(pts + [(int(x["L"]), int(x["A"])) for x in shal], L0, A0)
            busy = sum(float(a["seconds"]) for a in acts)
            span = float(prog[-1]["seconds"])
            fails = defaultdict(lambda: [0, 0])
            for a in acts:
                k = (a["node"], a["action"])
                fails[a["action"]][0] += 1
                if float(a["dQ"] or 0) > 0:
                    fails[a["action"]][1] += 1
            runs[(b, s)] = {"prog": prog, "q0": q0, "q": q, "keep": qk, "front": front,
                            "acts": acts, "busy": busy, "span": span, "fails": fails,
                            "inputs": lib.pareto([(int(n["L"]), int(n["A"])) for n in ins])}

    print("Q gain over the inputs at the deadline (x1e3); best per benchmark marked *")
    print(f"{'bench':6s} " + "".join(f"{s:>12s}" for s in SCHEDULERS))
    wins = defaultdict(float)
    rel = defaultdict(list)
    for b in TEST:
        gains = {s: 1e3 * (runs[(b, s)]["q"] - runs[(b, s)]["q0"]) for s in SCHEDULERS
                 if (b, s) in runs}
        if not gains:
            continue
        top = max(gains.values())
        best = [s for s, g in gains.items() if g >= top - 1e-9]
        for s in best:
            wins[s] += 1 / len(best)
        for s, g in gains.items():
            rel[s].append(g / top if top > 0 else 1.0)
        print(f"{b:6s} " + "".join(f"{gains[s]:11.1f}{'*' if s in best else ' '}"
                                     if s in gains else f"{'--':>12s}" for s in SCHEDULERS))
    print("wins   " + "".join(f"{wins[s]:12.1f}" for s in SCHEDULERS))
    print("mean share of the best gain "
          + "".join(f"{100 * sum(v) / len(v):11.0f}%" for s, v in
                    ((s, rel[s]) for s in SCHEDULERS) if v))

    print("\nFinal fronts (ANDs/levels):")
    for b in TEST:
        if not any((b, s) in runs for s in SCHEDULERS):
            continue
        r0 = next(runs[(b, s)] for s in SCHEDULERS if (b, s) in runs)
        print(f"{b} inputs: " + " ".join(f"{a}/{l}" for l, a in r0["inputs"]))
        for s in SCHEDULERS:
            if (b, s) in runs:
                print(f"   {s:10s} " + " ".join(f"{x['A']}/{x['L']}" for x in runs[(b, s)]["front"]))

    print("\nItem 1, shallower results: Q gain x1e3 strict / if kept (post hoc)")
    for s in SCHEDULERS:
        a = sum(runs[k]["q"] - runs[k]["q0"] for k in runs if k[1] == s)
        c = sum(runs[k]["keep"] - runs[k]["q0"] for k in runs if k[1] == s)
        n = sum(len(read(os.path.join(args.out, f"{k[0]}_{s}{args.suffix}", "shallower.csv")))
                for k in runs if k[1] == s)
        print(f"   {s:10s} {1e3 * a:8.1f} / {1e3 * c:8.1f}   ({n} shallower results)")

    print("\nItem 6, actions run at least 4 times on a root without any gain (action / knn):")
    for s in ("action", "knn"):
        for b in TEST:
            if (b, s) not in runs:
                continue
            bad = [f"{a} x{n}" for a, (n, ok) in runs[(b, s)]["fails"].items() if n >= 4 and ok == 0]
            if bad:
                print(f"   {s:6s} {b}: " + ", ".join(bad))

    print("\nWorker time outside ABC and checks (scheduling, I/O, idle):")
    for s in SCHEDULERS:
        ks = [k for k in runs if k[1] == s]
        if ks:
            busy = sum(runs[k]["busy"] for k in ks)
            total = sum(args.workers * runs[k]["span"] for k in ks)
            print(f"   {s:10s} {100 * (1 - busy / total):5.1f}%  ({len(ks)} runs, "
                  f"{sum(len(runs[k]['acts']) for k in ks)} actions)")

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    cols = 5
    rows = -(-len(TEST) // cols)
    fig, axes = plt.subplots(rows, cols, figsize=(15, 2.9 * rows + 0.6), sharex=True, squeeze=False)
    for ax, b in zip(axes.flat, TEST):
        for s in SCHEDULERS:
            if (b, s) not in runs:
                continue
            r = runs[(b, s)]
            t = [float(p["seconds"]) / 60 for p in r["prog"]]
            q = [1e3 * (float(p["Q"]) - r["q0"]) for p in r["prog"]]
            ax.step(t, q, where="post", color=COLOR[s], linewidth=1.6, label=LABEL[s])
        ax.set_title(b, fontsize=10)
        ax.grid(color="#E5E5E5", linewidth=0.6)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(labelsize=8)
    for ax in axes.flat[len(TEST):]:
        ax.set_visible(False)
    for ax in axes[-1]:
        ax.set_xlabel("minutes", fontsize=9)
    for ax in axes[:, 0]:
        ax.set_ylabel(r"$Q - Q_{\mathrm{inputs}}$ ($\times10^{3}$)", fontsize=9)
    handles, labels = axes.flat[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=4, frameon=False, fontsize=9)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    os.makedirs(os.path.dirname(args.figure), exist_ok=True)
    fig.savefig(args.figure, dpi=170)
    print("figure:", args.figure)


if __name__ == "__main__":
    main()
