#!/usr/bin/env python3
"""P pilot of the corrected experiment (docs/strategy_check.pdf, Sec. 5).

On each training circuit a random walk stands in for the converged curve the void run took from
curve.py on test circuits. Each worker repeatedly picks a point of the current front and an S0
candidate command (tools/screen_commands.py), both uniformly at random, runs the command once
(60 s limit), checks the result with &cec, and keeps it if no front point dominates it in
(levels, ANDs). Every candidate is equally likely, so the pilot favours no library. The budget
is a number of probes per circuit; like every timed stage it runs on a machine that is not
oversubscribed (ABC's -T limits are wall-clock).

Output per circuit, in <out>/<bench>/:
  log.csv    every probe (start, command, result, time, status, cec, accepted)
  front.csv  the final front (L, A, file), read by screen_commands.py as the late states

Run inside WSL from the repository root:
  python3 area/area_v2/tools/pilot.py -j 16 --workers 2 --probes 36
"""
import argparse
import csv
import os
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import screen_commands as sc  # noqa: E402


def front_of(points):
    """Non-dominated (L, A, file) points, sorted by L."""
    keep = []
    for p in sorted(points, key=lambda p: (p[0], p[1])):
        if not keep or p[1] < keep[-1][1]:
            keep.append(p)
    return keep


def claim(out):
    """True if this process may run the circuit: several pilot processes can share one list."""
    try:
        os.close(os.open(os.path.join(out, ".claimed"), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return True
    except FileExistsError:
        return False


def pilot(b, args):
    out = os.path.join(args.out, b)
    os.makedirs(out, exist_ok=True)
    if not claim(out):
        return
    rng = random.Random(f"{args.seed}-{b}")
    names = list(sc.COMMANDS)
    front = front_of(sc.input_points(b))
    lock = threading.Lock()
    log, count = [], [0]
    t0 = time.time()

    def worker():
        while True:
            with lock:
                if count[0] >= args.probes:
                    break
                start = rng.choice(front)
                name = rng.choice(names)
                count[0] += 1
                label = f"p{count[0]:04d}"
            try:
                row = sc.probe((b, label, start[2], start[:2], name), args.out)
            except Exception as e:                  # e.g. a CEC that times out
                row = {"bench": b, "start": label, "start_L": start[0], "start_A": start[1],
                       "command": name, "group": sc.COMMANDS[name][1], "L": "", "A": "",
                       "seconds": "", "status": f"error {type(e).__name__}", "cec": "", "file": ""}
            row["t"] = round(time.time() - t0, 1)
            with lock:
                ok = row["status"] == "ok" and row["cec"] == "ok"
                row["accepted"] = ok and not any(l <= row["L"] and a <= row["A"] for l, a, _ in front)
                if row["accepted"]:
                    front[:] = front_of(front + [(row["L"], row["A"], row["file"])])
                elif row["file"] and os.path.exists(row["file"]):
                    os.remove(row["file"])          # only kept results stay on disk
                log.append(row)

    threads = [threading.Thread(target=worker) for _ in range(args.workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with open(os.path.join(out, "log.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(log[0]) if log else ["bench"])
        w.writeheader()
        w.writerows(log)
    with open(os.path.join(out, "front.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["L", "A", "file"])
        w.writerows(front)
    kept = sum(r["accepted"] for r in log)
    roots = front_of(sc.input_points(b))
    print(f"{b}: {len(log)} probes, {kept} kept, front {[(l, a) for l, a, _ in roots]} -> "
          f"{[(l, a) for l, a, _ in front]}", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.path.join(sc.REDO, "pilot"))
    ap.add_argument("--bench", nargs="+", default=None, help="default: the training subset1")
    ap.add_argument("-j", "--jobs", type=int, default=16, help="workers in all")
    ap.add_argument("--workers", type=int, default=2, help="workers per circuit")
    ap.add_argument("--probes", type=int, default=36, help="probes per circuit")
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    args.out = os.path.abspath(args.out)
    benches = args.bench or sc.subset()
    with ThreadPoolExecutor(max(1, args.jobs // args.workers)) as pool:
        for f in [pool.submit(pilot, b, args) for b in benches]:
            f.result()


if __name__ == "__main__":
    main()
