#!/usr/bin/env python3
"""Scheduler comparison on the 15 test circuits (2026-12-18), for the presentation.

Every arm starts from the same inputs: the truth_study AIGs plus optional external inputs, made once
per circuit by run_area_round.prepare. Every run is one area round of --deadline seconds with
--workers workers. Only the choice of the next (AIG, action, seed) differs:

  v2b         the final version: kNN (k=5), memory, no overhead, root quota 0.4 on the smallest
              AIG at L0
  action      the same flow with the action-only model (every pool row of the action, no
              neighbours)
  random      a uniformly random eligible tuple
  exhaustive  every eligible tuple of the oldest start, then the best result's child (S5)

Replicate r runs with --seed r (the random scheduler) and --seed-offset 10*(r-1) (the ABC seeds
of the seeded actions; dc3 and resyn3rs have none). The runs are interleaved, replicate by
replicate, circuit by circuit, with the arms in a shuffled order, so every arm sees about the
same machine load.

  prepare  the inputs of every circuit into <out>/<bench>/round1 (15-case models + optional external inputs)
  run      every (replicate, circuit, arm) not finished yet, --slots at a time; restartable
           (a folder without run.json is deleted and run again)
  status   finished, running and left

Run inside WSL from the repository root, e.g.
  python3 area/tools/run_compare.py prepare --out area/data/compare
  setsid nohup python3 area/tools/run_compare.py run --out area/data/compare \\
      > area/data/compare/run.log 2>&1 < /dev/null &
"""
import argparse
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
AREA = HERE.parent
ROOT = next(p for p in HERE.parents if (p / "benchmarks/truth").is_dir())

TEST = ["ex226", "ex297", "ex273", "ex293", "ex252", "ex200", "ex262", "ex281", "ex282", "ex246",
        "ex275", "ex276", "ex277", "ex278", "ex212"]          # largest first
V2B = ["--memory", "--overhead", "0", "--root-quota", "0.4", "--root-smallest"]
ARMS = {
    "v2b": ["--scheduler", "knn", "--k", "5", *V2B],
    "action": ["--scheduler", "action", *V2B],
    "random": ["--scheduler", "random"],
    "exhaustive": ["--scheduler", "exhaustive"],
}


def guard_inputs(args):
    for b in args.bench:
        marker = args.out / b / "prepare.json"
        if marker.exists() and json.loads(marker.read_text()).get("generator") != "truth_study":
            sys.exit(f"{b}: old structure screen inputs, choose a new --out")


def prepare(args):
    """run_area_round.py prepare per circuit, --slots circuits at a time."""
    guard_inputs(args)
    running = []
    todo = [b for b in args.bench if not (args.out / b / "prepare.json").exists()]
    for b in args.bench:
        if (args.out / b).exists() and b in todo:
            shutil.rmtree(args.out / b)          # an interrupted prepare
    failed = []
    while todo or running:
        while todo and len(running) < args.slots:
            b = todo.pop(0)
            log = open(args.out / f"{b}.prepare.log", "w")
            cmd = [sys.executable, str(HERE / "run_area_round.py"), "prepare", "--bench", b,
                   "--out", str(args.out)]
            running.append((b, subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT), log))
        time.sleep(2)
        for item in list(running):
            b, p, log = item
            if p.poll() is not None:
                log.close()
                running.remove(item)
                if p.returncode:
                    failed.append(b)
                print(f"{time.strftime('%H:%M:%S')} prepared {b} (exit {p.returncode})", flush=True)
    if failed:
        sys.exit(f"prepare failed for {failed}, see the prepare logs")


def jobs(args):
    out = []
    for r in range(1, args.replicates + 1):
        for b in args.bench:
            arms = list(args.arms)
            random.Random(f"{r}-{b}").shuffle(arms)
            out += [(r, b, a) for a in arms]
    return out


def folder(args, r, b, a):
    return args.out / b / f"{a}_r{r}"


def run(args):
    guard_inputs(args)
    todo = []
    for r, b, a in jobs(args):
        d = folder(args, r, b, a)
        if (d / "run.json").exists():
            continue
        if not (args.out / b / "prepare.json").exists():
            sys.exit(f"{b}: run prepare first")
        if d.exists():
            shutil.rmtree(d)
        todo.append((r, b, a))
    total, done = len(todo), 0
    print(f"{time.strftime('%H:%M:%S')} {total} runs to go, {args.slots} at a time, "
          f"{args.deadline} s each", flush=True)
    running = []
    while todo or running:
        while todo and len(running) < args.slots:
            r, b, a = todo.pop(0)
            d = folder(args, r, b, a)
            cmd = [sys.executable, str(AREA / "online.py"), "--bench", b,
                   "--input-dir", str(args.out / b / "round1/inputs"), "--out", str(d), *ARMS[a],
                   "--deadline", str(args.deadline), "--workers", str(args.workers),
                   "--seed", str(r), "--seed-offset", str(10 * (r - 1))]
            log = open(args.out / b / f"{a}_r{r}.log", "w")
            p = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT)
            running.append(((r, b, a), p, log, time.time(), cmd))
        time.sleep(5)
        for item in list(running):
            (r, b, a), p, log, t0, cmd = item
            if p.poll() is None:
                continue
            log.close()
            running.remove(item)
            done += 1
            info = {"bench": b, "arm": a, "replicate": r, "exit": p.returncode,
                    "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0)),
                    "wall_seconds": round(time.time() - t0, 1), "command": cmd[1:]}
            if p.returncode == 0:
                (folder(args, r, b, a) / "run.json").write_text(json.dumps(info, indent=2) + "\n")
            print(f"{time.strftime('%H:%M:%S')} {b} {a} r{r}: exit {p.returncode}, "
                  f"{info['wall_seconds']:.0f} s ({done}/{total})", flush=True)


def status(args):
    finished = [j for j in jobs(args) if (folder(args, *j) / "run.json").exists()]
    started = [j for j in jobs(args) if folder(args, *j).exists() and j not in finished]
    print(f"finished {len(finished)}, started but not finished {len(started)}, "
          f"left {len(jobs(args)) - len(finished) - len(started)} of {len(jobs(args))}")
    for j in started:
        print("  running or interrupted:", *j)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["prepare", "run", "status"])
    ap.add_argument("--out", type=Path, default=AREA / "data/compare")
    ap.add_argument("--bench", nargs="+", choices=TEST, default=TEST)
    ap.add_argument("--arms", nargs="+", default=list(ARMS), choices=list(ARMS))
    ap.add_argument("--replicates", type=int, default=3)
    ap.add_argument("--deadline", type=int, default=3600)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--slots", type=int, default=8, help="runs at the same time")
    args = ap.parse_args()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    {"prepare": prepare, "run": run, "status": status}[args.stage](args)


if __name__ == "__main__":
    main()
