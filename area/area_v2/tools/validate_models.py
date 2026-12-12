#!/usr/bin/env python3
"""Stage S4 (docs/strategy_check.pdf, Sec. 5): check the outcome models on the validation circuits.

  pilot      a 10-minute random-scheduler run per validation circuit (online.py, 2 workers each,
             at most -j workers busy)
  snapshots  three snapshots per circuit (--snaps; default the shallowest root and the middle
             and smallest point of the pilot's front), valued against the pilot's front
  probe      every library action once on every snapshot
  evaluate   for each snapshot, the action each model ranks first, against the measured rates

Run inside WSL from the repository root, e.g.
  python3 area/area_v2/tools/validate_models.py pilot
  python3 area/area_v2/tools/validate_models.py snapshots
  python3 area/area_v2/tools/validate_models.py probe -j 16
  python3 area/area_v2/tools/validate_models.py evaluate
"""
import argparse
import csv
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import library as lib  # noqa: E402
import online  # noqa: E402
import probe_actions as pa  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
REDO = os.path.join(ROOT, "area/area_v2/data/redo")


def pilot(args):
    todo, running = list(lib.bench_set("validation")), []
    while todo or running:
        running = [p for p in running if p.poll() is None]
        while todo and 2 * (len(running) + 1) <= args.jobs:
            b = todo.pop(0)
            out = os.path.join(args.out, "pilot", b)
            running.append(subprocess.Popen(
                [sys.executable, os.path.join(ROOT, "area/area_v2/online.py"), "--bench", b,
                 "--scheduler", "random", "--workers", "2", "--deadline", str(args.pilot_seconds),
                 "--out", out, "--seed", "11", "--pool", args.pool]))
            print("pilot", b, flush=True)
        time.sleep(5)


def snapshots(args):
    rows = []
    for b in lib.bench_set("validation"):
        d = os.path.join(args.out, "pilot", b)
        nodes = list(csv.DictReader(open(os.path.join(d, "nodes.csv"))))
        for n in nodes:
            n["L"], n["A"] = int(n["L"]), int(n["A"])
        pts = [(n["L"], n["A"]) for n in nodes]
        front = lib.pareto(pts)
        ins = [n for n in nodes if n["action"] == "input"]
        made = [n for n in nodes if n["action"] != "input"]
        L0 = min(n["L"] for n in ins)
        stats = lib.aig_stats(ins[0]["path"])
        pi, po = stats[2], stats[3]
        pick = {"in_shallow": min(ins, key=lambda n: (n["L"], n["A"])),
                "in_small": min(ins, key=lambda n: (n["A"], n["L"]))}
        root_depth = [n for n in made if n["L"] == L0]
        if root_depth:
            pick["early"] = min(root_depth, key=lambda n: n["A"])
        fr = sorted([n for n in made if (n["L"], n["A"]) in front], key=lambda n: n["L"])
        if fr:
            pick["mid"] = fr[len(fr) // 2]
            pick["tip"] = fr[-1]
        seen = set()
        for label in args.snaps:
            n = pick.get(label) or pick.get("early")
            if n is None or n["path"] in seen:
                continue
            seen.add(n["path"])
            rows.append({"bench": b, "snapshot": label, "path": n["path"], "L": n["L"],
                         "A": n["A"], "PI": pi, "PO": po,
                         "prev": "input" if n["action"] == "input" else "press",
                         "front": pa.front_text(pts)})
            print(b, label, f"{n['A']}/{n['L']}", flush=True)
    with open(os.path.join(args.out, "val_snapshots.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=pa.SNAP_FIELDS)
        w.writeheader()
        w.writerows(rows)


def probe(args):
    snaps = list(csv.DictReader(open(os.path.join(args.out, "val_snapshots.csv"))))
    jobs = [("S4", s, name, 1, "base", s["path"], int(s["L"]), "")
            for s in snaps for name in lib.LIBRARY]
    pa.run_jobs(jobs, args, "S4")


def evaluate(args):
    snaps = {(s["bench"], s["snapshot"]): s
             for s in csv.DictReader(open(os.path.join(args.out, "val_snapshots.csv")))}
    probes = list(csv.DictReader(open(os.path.join(args.out, "S4.csv"))))
    names = list(lib.LIBRARY)
    pool = online.Pool(args.pool, names)
    roots = {}
    for s in snaps.values():
        if s["prev"] == "input":
            L0 = min(int(x["L"]) for x in snaps.values()
                     if x["bench"] == s["bench"] and x["prev"] == "input")
            A0 = min(int(x["A"]) for x in snaps.values() if x["bench"] == s["bench"]
                     and x["prev"] == "input" and int(x["L"]) == L0)
            roots[s["bench"]] = (L0, A0)
    measured = {}
    for r in probes:
        if r["variant"] != "base":
            continue
        s = snaps[(r["bench"], r["snapshot"])]
        L0, A0 = roots[r["bench"]]
        front = pa.parse_front(s["front"])
        g = 0.0
        if r["status"] == "ok" and r["direction"] in lib.LEGAL:
            g = lib.gain(front, [(int(r["L"]), int(r["A"]))], L0, A0)
        measured[(r["bench"], r["snapshot"], r["action"])] = g / (float(r["seconds"]) + lib.OVERHEAD)
    models = {"action-only": None, **{f"knn k={k}": k for k in args.ks}}
    rows = []
    summary = {m: [] for m in list(models) + ["random", "oracle"]}
    for key, s in snaps.items():
        b, label = key
        L0, A0 = roots[b]
        front = pa.parse_front(s["front"])
        stair = lib.Staircase(front, L0, A0)
        L, A = int(s["L"]), int(s["A"])
        x = online.features(L, A, int(s["PI"]), int(s["PO"]), L0, A0,
                            "input" if s["prev"] == "input" else "other")
        rates = {a: measured.get((b, label, a)) for a in names}
        rates = {a: v for a, v in rates.items() if v is not None}
        if not rates:
            continue
        best = max(rates.values())
        summary["oracle"].append(best)
        summary["random"].append(sum(rates.values()) / len(rates))
        for m, k in models.items():
            pred = {}
            for a in rates:
                act = lib.LIBRARY[a]
                outs = pool.outcomes(a, x, k)
                tg = tt = 0.0
                for _, rl, ra, sec, ok in outs:
                    tt += sec + lib.OVERHEAD
                    if not ok:
                        continue
                    nl, na = max(1, round(L * rl)), A * ra
                    if lib.direction(act, L, A, nl, na) in lib.LEGAL:
                        tg += stair.gain(nl, na)
                pred[a] = tg / max(tt, 1e-3)
            order = sorted(pred, key=lambda a: -pred[a])
            top1 = rates[order[0]]
            top2 = max(rates[order[0]], rates[order[1]]) if len(order) > 1 else top1
            summary[m].append(top1)
            rows.append({"bench": b, "snapshot": label, "model": m, "pick": order[0],
                         "pick_rate": top1, "top2_rate": top2, "best": best,
                         "best_action": max(rates, key=rates.get)})
    with open(os.path.join(args.out, "S4_eval.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{'model':14s} {'mean rate of pick':>18s} {'share of oracle':>16s} {'top-1 hits':>10s}")
    oracle = sum(summary["oracle"])
    for m in list(models) + ["random", "oracle"]:
        v = summary[m]
        hits = ""
        if m in models:
            mine = [r for r in rows if r["model"] == m]
            hits = f"{sum(r['pick_rate'] >= r['best'] - 1e-12 for r in mine)}/{len(mine)}"
        print(f"{m:14s} {1e6 * sum(v) / max(len(v), 1):18.3f} {100 * sum(v) / oracle:15.0f}% "
              f"{hits:>10s}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["pilot", "snapshots", "probe", "evaluate"])
    ap.add_argument("--out", default=os.path.join(REDO, "stages"))
    ap.add_argument("--pool", default=os.path.join(REDO, "stages"))
    ap.add_argument("-j", "--jobs", type=int, default=16)
    ap.add_argument("--snaps", nargs="+", default=["in_shallow", "mid", "tip"],
                    help="snapshots per circuit (in_shallow, in_small, early, mid, tip)")
    ap.add_argument("--pilot-seconds", type=int, default=600)
    ap.add_argument("--ks", nargs="+", type=int, default=[5, 10, 20])
    args = ap.parse_args()
    args.out = os.path.abspath(args.out)
    {"pilot": pilot, "snapshots": snapshots, "probe": probe, "evaluate": evaluate}[args.mode](args)


if __name__ == "__main__":
    main()
