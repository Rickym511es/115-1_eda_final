#!/usr/bin/env python3
"""Small test: chains of short steps on the smallest AIG, for the deep-end lane.

Not a stage of the staged experiment, and not recorded in strategy_check.pdf. Starts and
circuits are those of tools/eslim_long.py; results compare with its eslim2 chains and with
tools/deep_ops.py (one 900 s run) at the same seconds.

A chain runs steps of STEP seconds, cycling through its commands. Each step starts from the
chain's current AIG; the result replaces it only if it has fewer ANDs (or as many ANDs and
fewer levels), the acceptance rule of the scheduler. A "single" arm is one step of T seconds.

Arms (depth free; RRR = &rrr2 -Y 2 -M -1):
  small (21x):  RRR chain, RRR <-> eslim2 -D 1, RRR <-> eslim2 -D 0
  large:        RRR single, RRR chain, RRR <-> eslim2 -D 0,
                &stochsyn with RRR on partitions of at most 1000 nodes (single)
  large, second test (--arms "oes0 chain" "rrr/oes0", out deep_chain2): every eslim2 -D 0 step
                preceded by "&put; orchestrate -l; &get" (a fast rewrite/refactor/resub pass
                that changes the structure), alone or alternating with RRR
The choice uses the training and validation circuits only; ex212, ex226, ex297 are only measured.

Usage (WSL, repository root):
  python3 area/area_v2/tools/deep_chain.py --out area/area_v2/data/redo/deep_chain -j 16
"""
import argparse
import csv
import os
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import library as lib  # noqa: E402
import eslim_long as el  # noqa: E402

SMALL = ["ex211", "ex214", "ex216", "ex217", "ex212"]
LARGE = ["ex206", "ex207", "ex296", "ex298", "ex227", "ex226", "ex297"]
RRR = "&rrr2 -Y 2 -M -1 -R {seed} -T {T}"
ES1 = "&eslim2 -D 1 -T {T} -N {seed} -V 0"
ES0 = "&eslim2 -D 0 -T {T} -N {seed} -V 0"
SS = '&stochsyn -M 1000 -I 1000000 -T {T} -S {seed} "&rrr2 -Y 2 -M -1 -T 2"'
OES0 = "&put; orchestrate -l; &get; " + ES0      # second test: orchestrate first, then eslim2
ARMS = {   # name: (circuits, commands cycled, single run?)
    "rrr chain": (SMALL + LARGE, [RRR], False),
    "rrr/es1": (SMALL, [RRR, ES1], False),
    "rrr/es0": (SMALL + LARGE, [RRR, ES0], False),
    "rrr single": (LARGE, [RRR], True),
    "stochsyn rrr": (LARGE, [SS], True),
    "oes0 chain": (LARGE, [OES0], False),         # second test (deep_chain2)
    "rrr/oes0": (LARGE, [RRR, OES0], False),      # second test (deep_chain2)
}
REPORT = [60, 120, 300, 600, 900]


def job(b, role, arm, start, sL, sA, out, total, step):
    d = os.path.join(out, b, arm.replace(" ", "_").replace("/", "-"))
    os.makedirs(d, exist_ok=True)
    cmds, single = ARMS[arm][1], ARMS[arm][2]
    cur, curL, curA = start, sL, sA
    t, i, trace, status = 0.0, 0, [], "ok"
    while total - t >= 10:
        T = int(total - t) if single else min(step, int(total - t))
        nxt = os.path.join(d, f"s{i + 1:02d}.aig")
        cmd = cmds[i % len(cmds)].format(T=T, seed=i + 1)
        st_, text, sec = el.abc(f"&r {cur}\n{cmd}\n&ps\n&w {nxt}\n", T * lib.KILL_FACTOR + 60)
        t += sec
        i += 1
        with open(os.path.join(d, "log.txt"), "a") as fh:
            fh.write(f"### step {i}: {cmd}\n{lib.ANSI.sub('', text)}\n")
        st = lib.stats_from_output(text) if st_ == "ok" and os.path.exists(nxt) else None
        if st is None:
            status = st_ if st_ != "ok" else "failed"
            break
        if st[1] < curA or (st[1] == curA and st[0] < curL):
            cur, curL, curA = nxt, st[0], st[1]
        trace.append((round(t, 1), curL, curA, cur))
        if single:
            break
    rows = []
    for c in REPORT:                       # state at each report time (last step ending by c + 5 s)
        # a single run that overran its T still reports at T (not CEC-checked otherwise)
        got = [x for x in trace if (min(x[0], total) if single else x[0]) <= c + 5]
        tL, tA, f = (got[-1][1], got[-1][2], got[-1][3]) if got else (sL, sA, start)
        rows.append(dict(bench=b, role=role, arm=arm, t=c, L=tL, A=tA, start_L=sL, start_A=sA,
                         steps=len(got), status=status, file=f))
    keep = {r["file"] for r in rows}
    for x in trace:                        # keep only the files that are reported
        if x[3] not in keep and os.path.exists(x[3]):
            os.remove(x[3])
    print(f"{time.strftime('%H:%M:%S')} done {b} {arm}: {curA}/{curL} after {i} steps, "
          f"{t:.0f} s ({status})", flush=True)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("-j", type=int, default=16)
    ap.add_argument("-T", type=int, default=900)
    ap.add_argument("--step", type=int, default=60)
    ap.add_argument("--bench", nargs="*")
    ap.add_argument("--arms", nargs="*")
    args = ap.parse_args()
    args.out = os.path.abspath(args.out)
    os.makedirs(args.out, exist_ok=True)
    role = {b: r for b, r, _ in el.CIRCUITS}
    src = {b: s for b, _, s in el.CIRCUITS}
    benches = [b for b in SMALL + LARGE if not args.bench or b in args.bench]
    starts = {b: el.start_of(b, role[b], src[b]) for b in benches}
    jobs = [(b, arm) for arm, (cs, _, _) in ARMS.items() for b in cs
            if b in benches and (not args.arms or arm in args.arms)]
    jobs.sort(key=lambda j: -starts[j[0]][2])           # large AIGs first
    rows = []
    with ThreadPoolExecutor(max_workers=args.j) as pool:
        futs = [pool.submit(job, b, role[b], arm, *starts[b], args.out, args.T, args.step)
                for b, arm in jobs]
        for f in as_completed(futs):
            rows.extend(f.result())
    files = sorted({r["file"] for r in rows if r["file"] != starts[r["bench"]][0]})
    with ThreadPoolExecutor(max_workers=args.j) as pool:
        cec = dict(zip(files, pool.map(
            lambda f: lib.check(os.path.join(el.TRUTH, f.split(os.sep)[-3] + ".truth"), f), files)))
    for r in rows:
        r["cec"] = cec.get(r["file"], "start")
    rows.sort(key=lambda r: (r["bench"], r["arm"], r["t"]))
    cols = ["bench", "role", "arm", "t", "L", "A", "start_L", "start_A", "steps", "status", "cec",
            "file"]
    with open(os.path.join(args.out, "results.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    bad = [r for r in rows if r["cec"] not in ("ok", "start")]
    print(f"{time.strftime('%H:%M:%S')} all done: {len(rows)} rows, {len(bad)} not cec ok",
          flush=True)


if __name__ == "__main__":
    main()
