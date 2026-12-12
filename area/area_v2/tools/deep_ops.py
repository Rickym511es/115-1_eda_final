#!/usr/bin/env python3
"""Small test: other ABC commands for the deep end, one run of T seconds from the smallest AIG.

Not a stage of the staged experiment, and not recorded in strategy_check.pdf. Starts and
circuits are those of tools/eslim_long.py, so the results compare with its eslim2 runs
(15 chained 60 s runs, or one 900 s run) at the same seconds.

Small circuits (21x family), depth free:
  deepsyn        &deepsyn -T T -S 1 -v          whole-circuit randomized resynthesis
  rrr2 -Y2       &rrr2 -Y 2 -M -1 -R 1 -T T     resubstitution iterated like deepsyn
Large circuits (25-38K ANDs), depth free:
  deepsyn        as above
  rrr2 -Y2 -K500 &rrr2 -Y 2 -K 500 -M -1 -R 1 -T T   the same on partitions of at most 500 nodes
  eslim2 -W      &eslim2 -D 0 -W 30 1000 -Z 1 -T T  eslim2 area mode on 30 windows of 1000 nodes
The choice uses the training and validation circuits only; ex212, ex226, ex297 are only measured.

Usage (WSL, repository root):
  python3 area/area_v2/tools/deep_ops.py --out area/area_v2/data/redo/deep_ops -j 16
"""
import argparse
import csv
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import library as lib  # noqa: E402
import eslim_long as el  # noqa: E402

SMALL = ["ex211", "ex214", "ex216", "ex217", "ex212"]
LARGE = ["ex206", "ex207", "ex296", "ex298", "ex227", "ex226", "ex297"]
OPS = {   # name: (circuits, ABC command with {T})
    "deepsyn": (SMALL + LARGE, "&deepsyn -T {T} -S 1 -v"),
    "rrr2 -Y2": (SMALL, "&rrr2 -Y 2 -M -1 -R 1 -T {T}"),
    "rrr2 -Y2 -K500": (LARGE, "&rrr2 -Y 2 -K 500 -M -1 -R 1 -T {T}"),
    "eslim2 -W": (LARGE, "&eslim2 -D 0 -W 30 1000 -Z 1 -T {T} -N 1 -V 1"),
}
CHECKS = [60, 300, 900]    # deepsyn prints each improvement with its time
DS_LINE = re.compile(r"Time\s+([\d.]+)\s+sec\s*:\s*And\s*=\s*(\d+)\s+Lev\s*=\s*(\d+)\s*<== best")


def job(b, role, op, start, sL, sA, out, T):
    d = os.path.join(out, b)
    os.makedirs(d, exist_ok=True)
    tag = op.replace(" ", "_")
    # a run that stops early with a gain is repeated from its result until T seconds are used
    cur, curL, curA, aig = start, sL, sA, ""
    total, rounds, status, texts = 0.0, 0, "ok", []
    while T - total >= 10 and rounds < 50:
        left = int(T - total)
        nxt = os.path.join(d, f"{tag}_r{rounds}.aig")
        st_, text, sec = el.abc(f"&r {cur}\n{OPS[op][1].format(T=left)}\n&ps\n&w {nxt}\n",
                                left * lib.KILL_FACTOR + 60)
        total += sec
        rounds += 1
        texts.append(lib.ANSI.sub("", text))
        st = lib.stats_from_output(text) if st_ == "ok" and os.path.exists(nxt) else None
        if st is None:
            status = st_ if st_ != "ok" else "failed"
            break
        gained = st[1] < curA
        cur, curL, curA, aig = nxt, st[0], st[1], nxt
        if not gained or sec >= left - 5:
            break
    with open(os.path.join(d, tag + ".log"), "w") as fh:
        fh.write("\n".join(texts))
    row = dict(bench=b, role=role, op=op, start_L=sL, start_A=sA, seconds=round(total, 1),
               rounds=rounds, status=status, L=curL if aig else "", A=curA if aig else "",
               file=aig)
    text = texts[0] if texts else ""
    if op == "deepsyn":                      # best so far at each checkpoint (first round)
        best = [(float(t), int(a), int(l)) for t, a, l in DS_LINE.findall(text)]
        for c in CHECKS:
            got = [(a, l) for t, a, l in best if t <= c]
            row[f"at{c}"] = f"{min(got)[0]}/{min(got)[1]}" if got else f"{sA}/{sL}"
    print(f"{time.strftime('%H:%M:%S')} done {b} {op}: {row['A']}/{row['L']} "
          f"({row['status']}, {row['seconds']} s)", flush=True)
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("-j", type=int, default=16)
    ap.add_argument("-T", type=int, default=900)
    ap.add_argument("--bench", nargs="*")
    args = ap.parse_args()
    args.out = os.path.abspath(args.out)
    os.makedirs(args.out, exist_ok=True)
    role = {b: r for b, r, _ in el.CIRCUITS}
    src = {b: s for b, _, s in el.CIRCUITS}
    benches = [b for b in SMALL + LARGE if not args.bench or b in args.bench]
    starts = {b: el.start_of(b, role[b], src[b]) for b in benches}
    for b in benches:
        print(f"start {b} ({role[b]}): {starts[b][2]}/{starts[b][1]}", flush=True)
    jobs = [(b, op) for op, (cs, _) in OPS.items() for b in cs if b in benches]
    jobs.sort(key=lambda j: -starts[j[0]][2])           # large AIGs first
    rows = []
    with ThreadPoolExecutor(max_workers=args.j) as pool:
        futs = [pool.submit(job, b, role[b], op, *starts[b], args.out, args.T) for b, op in jobs]
        for f in as_completed(futs):
            rows.append(f.result())
    with ThreadPoolExecutor(max_workers=args.j) as pool:
        files = [r["file"] for r in rows if r["file"]]
        cec = dict(zip(files, pool.map(
            lambda f: lib.check(os.path.join(el.TRUTH, os.path.basename(os.path.dirname(f)) + ".truth"), f),
            files)))
    for r in rows:
        r["cec"] = cec.get(r["file"], "")
    cols = ["bench", "role", "op", "start_L", "start_A", "L", "A", "seconds", "rounds", "status", "cec",
            "at60", "at300", "at900", "file"]
    rows.sort(key=lambda r: (r["bench"], r["op"]))
    with open(os.path.join(args.out, "results.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    bad = [r for r in rows if r["cec"] != "ok"]
    print(f"{time.strftime('%H:%M:%S')} all done: {len(rows)} rows, {len(bad)} not cec ok", flush=True)


if __name__ == "__main__":
    main()
