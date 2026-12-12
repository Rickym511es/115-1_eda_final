#!/usr/bin/env python3
"""Small test: does a longer &eslim2 run push the area of the deep end lower than the same time
spent in 60 s runs chained one after another (what the scheduler can do today)?

Not a stage of the staged experiment, and not recorded in strategy_check.pdf.

Starts ("deep AIG"): the smallest AIG of the current strategy's run where one exists (validation:
v2b = val_v2/<b>_memoh0q40s; test: online/test/<b>_v2b), else the smallest input AIG (training).
Arms per circuit and &eslim2 mode (-D 1 bounded depth, -D 0 area):
  long   one run of the longest checkpoint time, with AIG checkpoints (-K/-O) at CHECKS seconds
  chain  STEPS runs of T_SHORT seconds, each from the previous result, seed = step number
The choice of a new time limit is made on the training and validation circuits only; the three
test circuits are measured with the same arms as a check.

Usage (WSL, repository root):
  python3 area/area_v2/tools/eslim_long.py --out area/area_v2/data/redo/eslim_long -j 16
"""
import argparse
import csv
import glob
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import library as lib  # noqa: E402

RUNS = os.path.join(lib.REPO, "area/area_v2/data/redo/online")
TRUTH = os.path.join(lib.REPO, "benchmarks/truth")
CHECKS = [60, 120, 300, 600, 900]
T_SHORT, STEPS = 60, 15
CHAIN_REPORT = [1, 2, 5, 10, 15]          # chain steps reported (same seconds as CHECKS)
MODES = [1, 0]

# (bench, role, start source); roles: train / val choose the limit, test is only measured
CIRCUITS = [
    ("ex227", "val", "v2b"), ("ex206", "train", "input"), ("ex207", "train", "input"),
    ("ex296", "train", "input"), ("ex298", "train", "input"),
    ("ex216", "val", "v2b"), ("ex217", "val", "v2b"),
    ("ex211", "train", "input"), ("ex214", "train", "input"),
    ("ex212", "test", "v2b"), ("ex226", "test", "v2b"), ("ex297", "test", "v2b"),
]


def start_of(bench, role, src):
    """(path, L, A) of the deep AIG to start from."""
    if src == "input":
        best = None
        for f in glob.glob(os.path.join(lib.roots_dir(bench), "*.aig")):
            st = lib.aig_stats(f)
            if st and (best is None or (st[1], st[0]) < (best[2], best[1])):
                best = (f, st[0], st[1])
        return best
    d = (os.path.join(RUNS, "val_v2", f"{bench}_memoh0q40s") if role == "val"
         else os.path.join(RUNS, "test", f"{bench}_v2b"))
    rows = list(csv.DictReader(open(os.path.join(d, "nodes.csv"))))
    r = min(rows, key=lambda r: (int(r["A"]), int(r["L"])))
    return r["path"], int(r["L"]), int(r["A"])


def abc(script, timeout):
    with tempfile.NamedTemporaryFile("w", suffix=".abc", delete=False) as fh:
        fh.write(script)
        tmp = fh.name
    t0 = time.time()
    try:
        run = subprocess.run([lib.ABC, "-f", tmp], capture_output=True, text=True,
                             timeout=timeout, cwd=tempfile.gettempdir())
        text, status = run.stdout + run.stderr, "ok"
    except subprocess.TimeoutExpired:
        text, status = "", "killed"
    os.unlink(tmp)
    return status, text, time.time() - t0


def long_job(b, mode, start, d):
    pre = os.path.join(d, f"long_D{mode}")
    final = pre + ".final.aig"
    script = (f"&r {start}\n&eslim2 -D {mode} -T {CHECKS[-1]} -K {','.join(map(str, CHECKS))} "
              f"-O {pre} -N 1 -V 1\n&ps\n&w {final}\n")
    status, text, sec = abc(script, CHECKS[-1] * lib.KILL_FACTOR + lib.KILL_EXTRA)
    with open(pre + ".log", "w") as fh:
        fh.write(text)
    rows = []
    for t in CHECKS:
        f = f"{pre}.{t}s.aig"
        note = ""
        if not os.path.exists(f):            # the run ended before this checkpoint
            f, note = final, f"ended at {sec:.0f} s"
        st = lib.aig_stats(f) if os.path.exists(f) else None
        rows.append(dict(arm="long", t=t, L=st[0] if st else "", A=st[1] if st else "",
                         file=f if st else "", status=status, note=note))
    return rows


def chain_job(b, mode, start, d):
    prev, total, rows = start, 0.0, []
    for i in range(1, STEPS + 1):
        out = os.path.join(d, f"chain_D{mode}_{i:02d}.aig")
        script = f"&r {prev}\n&eslim2 -D {mode} -T {T_SHORT} -N {i} -V 1\n&ps\n&w {out}\n"
        status, text, sec = abc(script, T_SHORT * lib.KILL_FACTOR + lib.KILL_EXTRA)
        total += sec
        st = lib.stats_from_output(text) if status == "ok" and os.path.exists(out) else None
        if st is None:                       # keep the previous AIG and go on
            out = prev
            st = lib.aig_stats(prev)
            status = status if status != "ok" else "failed"
        prev = out
        if i in CHAIN_REPORT:
            rows.append(dict(arm="chain", t=i * T_SHORT, L=st[0], A=st[1], file=out,
                             status=status, note=f"wall {total:.0f} s"))
    return rows


def job(b, role, mode, arm, start, sL, sA, out):
    d = os.path.join(out, b)
    os.makedirs(d, exist_ok=True)
    rows = (long_job if arm == "long" else chain_job)(b, mode, start, d)
    for r in rows:
        r.update(bench=b, role=role, mode=mode, start_L=sL, start_A=sA)
    print(f"{time.strftime('%H:%M:%S')} done {b} D{mode} {arm}: "
          + " ".join(f"{r['t']}s {r['A']}/{r['L']}" for r in rows), flush=True)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("-j", type=int, default=16)
    ap.add_argument("--bench", nargs="*", help="subset of CIRCUITS")
    ap.add_argument("--smoke", action="store_true", help="2 s checkpoints and two 2 s chain steps")
    args = ap.parse_args()
    args.out = os.path.abspath(args.out)     # ABC runs in the temp folder
    if args.smoke:
        global CHECKS, T_SHORT, STEPS, CHAIN_REPORT
        CHECKS, T_SHORT, STEPS, CHAIN_REPORT = [2, 4], 2, 2, [1, 2]
    os.makedirs(args.out, exist_ok=True)
    todo = [c for c in CIRCUITS if not args.bench or c[0] in args.bench]
    starts = {}
    for b, role, src in todo:
        starts[b] = start_of(b, role, src)
        print(f"start {b} ({role}, {src}): {starts[b][2]}/{starts[b][1]}  {starts[b][0]}", flush=True)
    jobs = [(b, role, m, arm) for b, role, _ in sorted(todo, key=lambda c: -starts[c[0]][2])
            for m in MODES for arm in ("long", "chain")]
    rows = []
    with ThreadPoolExecutor(max_workers=args.j) as pool:
        futs = [pool.submit(job, b, role, m, arm, *starts[b], args.out) for b, role, m, arm in jobs]
        for f in as_completed(futs):
            rows.extend(f.result())
    # equivalence of every reported AIG against the truth table
    with ThreadPoolExecutor(max_workers=args.j) as pool:
        files = sorted({r["file"] for r in rows if r["file"]})
        cec = dict(zip(files, pool.map(
            lambda f: lib.check(os.path.join(TRUTH, os.path.basename(os.path.dirname(f)) + ".truth"), f),
            files)))
    for r in rows:
        r["cec"] = cec.get(r["file"], "")
    cols = ["bench", "role", "mode", "arm", "t", "L", "A", "start_L", "start_A", "status", "cec",
            "note", "file"]
    rows.sort(key=lambda r: (r["bench"], -r["mode"], r["arm"], r["t"]))
    with open(os.path.join(args.out, "results.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    bad = [r for r in rows if r["cec"] != "ok"]
    print(f"{time.strftime('%H:%M:%S')} all done: {len(rows)} rows, {len(bad)} not cec ok", flush=True)


if __name__ == "__main__":
    main()
