#!/usr/bin/env python3
"""Stage S5 (docs/strategy_check.pdf, Sec. 5): the frozen online comparison on the 15 test circuits.

Every (circuit, scheduler) pair runs online.py with the same library, seed, workers and
deadline; at most --slots runs at a time. Runs start circuit by circuit, so with 8 slots the
four schedulers of a circuit run side by side, two circuits at a time, under the same load. `report` prints final fronts (A/L), Q at the deadline
and paired results per benchmark.

Run inside WSL from the repository root, e.g.
  python3 area/area_v2/tools/run_online_batch.py run --deadline 1800 --workers 2 --slots 8 --k 10
  python3 area/area_v2/tools/run_online_batch.py report
"""
import argparse
import csv
import os
import shlex
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import library as lib  # noqa: E402
from structural_inputs import add_snapshot_argument

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
REDO = os.path.join(ROOT, "area/area_v2/data/redo")
SCHEDULERS = ["random", "exhaustive", "action", "knn"]


def arms(args):
    """(label, scheduler, extra online.py arguments) per arm: --arm entries, else --schedulers."""
    if args.arm:
        out = []
        for spec in args.arm:
            label, sched, extra = (spec.split(":", 2) + [""])[:3]
            out.append((label, sched, shlex.split(extra)))
        return out
    tag = ("_keep" if args.keep_shallower else "") + (f"_s{args.seed}" if args.seed != 1 else "")
    extra = ["--keep-shallower"] if args.keep_shallower else []
    return [(s + tag, s, extra) for s in args.schedulers]


def plan_jobs(path):
    """(bench, (label, scheduler, extra arguments)) per line of a plan file
    (bench,label,scheduler,arguments), as written by tools/v3_select.py."""
    return [(r[0], (r[1], r[2], shlex.split(r[3]))) for r in csv.reader(open(path)) if r]


def run(args):
    jobs = plan_jobs(args.plan) if args.plan else [(b, arm) for b in args.bench for arm in arms(args)]
    running = []
    t0 = time.time()
    while jobs or running:
        while jobs and len(running) < args.slots:
            b, (label, s, extra) = jobs.pop(0)
            out = os.path.join(args.out, f"{b}_{label}")
            if os.path.exists(os.path.join(out, "front.csv")):
                continue
            log = open(os.path.join(args.out, f"{b}_{label}.log"), "w")
            p = subprocess.Popen([sys.executable, os.path.join(ROOT, "area/area_v2/online.py"),
                                  "--bench", b, "--scheduler", s, "--workers", str(args.workers),
                                  "--deadline", str(args.deadline), "--out", out,
                                  "--seed", str(args.seed), "--k", str(args.k),
                                  "--pool", args.pool] + (["--structural-roots", args.structural_roots]
                                                         if args.structural_roots else []) + extra,
                                 stdout=log, stderr=subprocess.STDOUT)
            s = label
            running.append((p, b, s, log))
            print(f"{(time.time() - t0) / 60:5.1f} min: start {b} {s}", flush=True)
        time.sleep(5)
        for item in list(running):
            p, b, s, log = item
            if p.poll() is not None:
                log.close()
                running.remove(item)
                print(f"{(time.time() - t0) / 60:5.1f} min: done {b} {s} (exit {p.returncode})",
                      flush=True)
    print("finished", flush=True)


def report(args):
    print(f"{'bench':6s} " + " ".join(f"{s:>12s}" for s in args.schedulers) + "   best")
    wins = {s: 0 for s in args.schedulers}
    for b in args.bench:
        qs = {}
        for s in args.schedulers:
            p = os.path.join(args.out, f"{b}_{s}", "progress.csv")
            if os.path.exists(p):
                rows = list(csv.DictReader(open(p)))
                qs[s] = float(rows[-1]["Q"])
        if not qs:
            continue
        best = max(qs, key=qs.get)
        wins[best] += 1
        print(f"{b:6s} " + " ".join(f"{qs.get(s, float('nan')):12.5f}" for s in args.schedulers)
              + f"   {best}")
        for s in args.schedulers:
            f = os.path.join(args.out, f"{b}_{s}", "front.csv")
            if os.path.exists(f):
                pts = " ".join(f"{r['A']}/{r['L']}" for r in csv.DictReader(open(f)))
                print(f"        {s:10s} {pts}")
    print("wins:", wins)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["run", "report"])
    add_snapshot_argument(ap)
    ap.add_argument("--out")
    ap.add_argument("--pool", default=os.path.join(REDO, "stages"))
    ap.add_argument("--bench", nargs="+", default=None, help="default: the 15 test circuits")
    ap.add_argument("--schedulers", nargs="+", default=SCHEDULERS)
    ap.add_argument("--deadline", type=float, default=1800)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--slots", type=int, default=8)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--keep-shallower", action="store_true",
                    help="pass --keep-shallower to online.py; runs are saved as <b>_<s>_keep")
    ap.add_argument("--arm", action="append", default=[], metavar="LABEL:SCHEDULER:ARGS",
                    help='an arm with its own online.py arguments, saved as <b>_<LABEL>; '
                         'replaces --schedulers, e.g. "v2q20:knn:--overhead 0 --memory '
                         '--root-quota 0.2"')
    ap.add_argument("--set", default="test", help="circuits when --bench is not given")
    ap.add_argument("--plan", help="run: one job per line bench,label,scheduler,arguments "
                                   "(replaces --bench and --arm)")
    args = ap.parse_args()
    base = os.path.join(REDO, "online/test")
    if args.structural_roots:
        base = os.path.join(REDO, "online/test_structural", os.path.basename(os.path.normpath(args.structural_roots)))
    args.out = os.path.abspath(args.out or base)
    args.bench = args.bench or lib.bench_set(args.set)
    os.makedirs(args.out, exist_ok=True)
    {"run": run, "report": report}[args.mode](args)


if __name__ == "__main__":
    main()
