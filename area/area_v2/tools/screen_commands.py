#!/usr/bin/env python3
"""S0 of the corrected experiment: screen ABC commands for area reduction on fixed starts.

Each probe runs one command once on one start AIG, under the same time limit, and checks the
result against the truth table with `cec` (docs/strategy_check.pdf, Sec. 5).

Starts, per training circuit of the first subset (data/pipeline/split.csv, stage subset1):
  in_shallow  the shallowest root (lib.roots_dir: the pipeline's AIGs for the 85 circuits)
  pl_mid      the middle point of the P pilot's final front (tools/pilot.py)
  pl_tip      its smallest point
Results on in_ starts are scored against the roots' front, results on pl_ starts against the
pilot front plus the roots.

Run inside WSL from the repository root:
  python3 area/area_v2/tools/screen_commands.py run -j 16
  python3 area/area_v2/tools/screen_commands.py report
"""
import argparse
import bisect
import csv
import glob
import math
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, "area/area_v2"))
import library as lib  # noqa: E402  (roots_dir, split)

REDO = os.path.join(ROOT, "area/area_v2/data/redo")


def subset(stage="subset1"):
    return lib.bench_set("train", (stage,))

ABC = os.environ.get("ABC", "/opt/abc-ff1075f9/abc")
T = 60          # time limit of every command that has one
KILL = 120      # a probe is killed after this many seconds
KILL_LONG = 210  # &transduction has no time option (its nominal limit is 120 s)

# name: (ABC script, group, kill seconds)
#   keep: commands that should keep the depth
#   free: commands that may change the depth (area first)
# ABC ff1075f9 has no &eslim3; its &eslim2 modes take its place (-D 1 bounded depth,
# -D 0 area, -D 2 area then depth).
COMMANDS = {
    "rrr2":           (f"&rrr2 -T {T}", "keep", KILL),
    "rrr2 -Y1":       (f"&rrr2 -Y 1 -T {T}", "keep", KILL),
    "rrr2 -X2":       (f"&rrr2 -X 2 -T {T}", "keep", KILL),
    "rrr2 -Y2":       (f"&rrr2 -Y 2 -T {T}", "keep", KILL),
    "transduction":   ("&transduction -T 7 -l -V 0", "keep", KILL_LONG),
    "dc3":            ("&dc3", "keep", KILL),
    "resyn3rs":       ("&resyn3rs", "keep", KILL),
    "eslim2 -D1":     (f"&eslim2 -D 1 -T {T} -V 0", "keep", KILL),
    "eslim2 -D1 -S6": (f"&eslim2 -D 1 -S 6 -T {T} -V 0", "keep", KILL),
    "eslim2 -D1 -v":  (f"&eslim2 -D 1 -v -T {T} -V 0", "keep", KILL),
    "rewire2 -R1":    (f"&rewire2 -R 1 -T {T} -S 1 -V 0", "keep", KILL),
    "eslim2 -D0":     (f"&eslim2 -D 0 -T {T} -V 0", "free", KILL),
    "eslim2 -D2":     (f"&eslim2 -D 2 -T {T} -V 0", "free", KILL),
    "deepsyn":        (f"&deepsyn -T {T} -S 1", "free", KILL),
    "transtoch2":     (f"&transtoch2 -T {T} -R 1 -o -V 0", "free", KILL),
    "rewire2 -R0":    (f"&rewire2 -R 0 -T {T} -S 1 -V 0", "free", KILL),
    "lut mfs":        ("&dch -f; &if -a -K 6; &mfs; &st; &dc2", "free", KILL),
    "collapse sop":   ("&put; collapse; sop; fx; strash; dc2; &get", "free", KILL),
}
FIRST_ROUND = list(COMMANDS)

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def stats_from_output(text):
    """(levels, ands) from the last `&ps` line of an ABC log, or None."""
    text = ANSI.sub("", text)
    last = None
    for line in text.splitlines():
        a = re.search(r"and\s*=\s*(\d+)", line)
        l = re.search(r"lev\s*=\s*(\d+)", line)
        if a and l:
            last = (int(l.group(1)), int(a.group(1)))
    return last


def aig_stats(path):
    out = subprocess.run([ABC, "-q", f"&r {path}; &ps"], capture_output=True, text=True,
                         timeout=120).stdout
    return stats_from_output(out)


def pareto(points):
    """Non-dominated (levels, ands) points, sorted by levels."""
    best = []
    for l, a in sorted(set(points)):
        if not best or a < best[-1][1]:
            best.append((l, a))
    return best


def value(front, levels, ands):
    """Value of a result against a front, each point counted once (process.pdf, eq. 1)."""
    m = len(front)
    if m == 0:
        return 0.0
    lv = [p[0] for p in front]
    av = [p[1] for p in front]
    i = bisect.bisect_left(lv, levels)
    total = 0.0
    if (i == m or lv[i] != levels) and i > 0 and av[i - 1] > ands:
        total += math.log(av[i - 1] / ands)
    for j in range(i, m):
        if av[j] <= ands:
            break
        total += math.log(av[j] / ands)
    return total / m


def pilot_front(b, pilot_dir=None):
    """Final front of the P pilot (tools/pilot.py): (L, A, file), sorted by L."""
    path = os.path.join(pilot_dir or os.path.join(REDO, "pilot"), b, "front.csv")
    return sorted((int(r["L"]), int(r["A"]), r["file"]) for r in csv.DictReader(open(path)))


def input_points(b):
    pts = []
    for f in sorted(glob.glob(os.path.join(lib.roots_dir(b), "*.aig"))):
        s = aig_stats(f)
        if s:
            pts.append((s[0], s[1], f))
    return pts


def starts_of(b):
    ins = input_points(b)
    pl = pilot_front(b)
    chosen = {
        "in_shallow": min(ins, key=lambda p: (p[0], p[1])),
        "pl_mid": pl[len(pl) // 2],
        "pl_tip": pl[-1],
    }
    in_front = pareto([(l, a) for l, a, _ in ins])
    pl_front = pareto([(l, a) for l, a, _ in pl] + in_front)
    return chosen, in_front, pl_front


def probe(job, outdir):
    b, label, path, start, name = job
    script, group, kill = COMMANDS[name]
    safe = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")
    out = os.path.join(outdir, b, f"{label}__{safe}.aig")
    with tempfile.NamedTemporaryFile("w", suffix=".abc", delete=False) as fh:
        fh.write(f"&r {path}\n{script}\n&ps\n&w {out}\n")
        tmp = fh.name
    t0 = time.time()
    status, res = "ok", None
    try:
        run = subprocess.run([ABC, "-f", tmp], capture_output=True, text=True, timeout=kill,
                             cwd=tempfile.gettempdir())
        res = stats_from_output(run.stdout + run.stderr)
        if res is None or not os.path.exists(out):
            status = "failed"
    except subprocess.TimeoutExpired:
        status = "killed"
    seconds = time.time() - t0
    os.unlink(tmp)
    cec = ""
    if status == "ok":
        truth = os.path.join(ROOT, "benchmarks/truth", f"{b}.truth")
        chk = subprocess.run([ABC, "-q", f"read_truth -xf {truth}; st; &get; &cec -t {out}"],
                             capture_output=True, text=True, timeout=300,
                             cwd=tempfile.gettempdir())
        cec = "ok" if "Networks are equivalent" in ANSI.sub("", chk.stdout) else "FAIL"
    return {"bench": b, "start": label, "start_L": start[0], "start_A": start[1],
            "command": name, "group": group,
            "L": res[0] if res else "", "A": res[1] if res else "",
            "seconds": round(seconds, 1), "status": status, "cec": cec, "file": out}


def run(args):
    os.makedirs(args.out, exist_ok=True)
    jobs, fronts = [], []
    for b in args.bench:
        os.makedirs(os.path.join(args.out, b), exist_ok=True)
        chosen, in_front, pl_front = starts_of(b)
        fronts.append({"bench": b, "input_front": in_front, "pilot_front": pl_front})
        for label, (l, a, path) in chosen.items():
            for name in args.commands:
                jobs.append((b, label, path, (l, a), name))
    with open(os.path.join(args.out, "fronts.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["bench", "kind", "L", "A"])
        for f in fronts:
            for kind in ("input_front", "pilot_front"):
                for l, a in f[kind]:
                    w.writerow([f["bench"], kind, l, a])
    random.Random(1).shuffle(jobs)
    print(f"{len(jobs)} probes on {args.jobs} workers", flush=True)
    rows = []
    path = os.path.join(args.out, f"results{args.tag}.csv")
    with ThreadPoolExecutor(args.jobs) as pool, open(path, "w", newline="") as fh:
        futures = [pool.submit(probe, j, args.out) for j in jobs]
        writer = None
        for k, fut in enumerate(as_completed(futures), 1):
            row = fut.result()
            if writer is None:
                writer = csv.DictWriter(fh, fieldnames=list(row))
                writer.writeheader()
            writer.writerow(row)
            fh.flush()
            rows.append(row)
            if k % 25 == 0:
                print(f"{k}/{len(jobs)} done", flush=True)
    print("finished", flush=True)


def quality(points, L0, alpha=1.0):
    """Q of area_strategy.pdf, eq. (1), up to a constant: sum over depths d >= L0 of
    (1-r) r^(d-L0) * -log(a(d)+1), with h = alpha * max(1, L0). Points shallower than L0
    are counted at L0."""
    r = 2 ** (-1 / (alpha * max(1, L0)))
    stair = []
    for l, a in sorted((max(l, L0), a) for l, a in points):
        if not stair or a < stair[-1][1]:
            if stair and stair[-1][0] == l:
                stair[-1] = (l, a)
            else:
                stair.append((l, a))
    total = 0.0
    for i, (l, a) in enumerate(stair):
        w = r ** (l - L0) - (r ** (stair[i + 1][0] - L0) if i + 1 < len(stair) else 0.0)
        total -= w * math.log(a + 1)
    return total


def report(args):
    fronts = {}
    with open(os.path.join(args.out, "fronts.csv")) as fh:
        for r in csv.DictReader(fh):
            fronts.setdefault((r["bench"], r["kind"]), []).append((int(r["L"]), int(r["A"])))
    rows = []
    for f in sorted(glob.glob(os.path.join(args.out, "results*.csv"))):
        rows += list(csv.DictReader(open(f)))
    for r in rows:
        r["ok"] = r["status"] == "ok" and r["cec"] == "ok"
    for r in rows:
        if not r["ok"]:
            continue
        L, A, Ls, As = int(r["L"]), int(r["A"]), int(r["start_L"]), int(r["start_A"])
        kind = "input_front" if r["start"].startswith("in_") else "pilot_front"
        front = fronts[(r["bench"], kind)]
        L0 = min(l for l, _ in fronts[(r["bench"], "input_front")])
        base = quality(front, L0)
        r["dA"] = 100.0 * (As - A) / As
        r["dL"] = L - Ls
        r["gain"] = A < As and L <= Ls
        r["dQ"] = quality(front + [(L, A)], L0) - base
    print("dQ: gain of Q (area_strategy.pdf eq. 1, h = L0) against the frozen front of the start's kind.")
    print(f"{'command':15s} {'group':5s} {'n':>3s} {'bad':>3s} {'gain%':>5s} {'med dA%':>7s} "
          f"{'shal%':>5s} {'dQ x1e3':>7s} {'dQ>0':>4s} {'sec':>4s} {'dQ/min x1e3':>11s}")
    for name, (_, group, _) in COMMANDS.items():
        mine = [r for r in rows if r["command"] == name]
        if not mine:
            continue
        good = [r for r in mine if r["ok"]]
        sec = sum(float(r["seconds"]) for r in mine) / len(mine)
        if not good:
            print(f"{name:15s} {group:5s} {len(mine):3d} all failed")
            continue
        dA = sorted(r["dA"] for r in good)
        gain = 100.0 * sum(r["gain"] for r in good) / len(good)
        shallow = 100.0 * sum(r["dL"] < 0 for r in good) / len(good)
        dq = sum(r["dQ"] for r in good)
        per_min = 1e3 * dq / (sum(float(r["seconds"]) for r in mine) / 60)
        print(f"{name:15s} {group:5s} {len(mine):3d} {len(mine) - len(good):3d} {gain:5.0f} "
              f"{dA[len(dA) // 2]:7.1f} {shallow:5.0f} {1e3 * dq:7.2f} "
              f"{sum(r['dQ'] > 1e-9 for r in good):4d} {sec:4.0f} {per_min:11.3f}")
    lost = sum(r["dQ"] for r in rows if r["ok"] and r["dL"] < 0)
    total = sum(r["dQ"] for r in rows if r["ok"])
    print(f"\nShare of all dQ from results shallower than their start: {100 * lost / total:.0f}%")

    print("\ndQ x1e3 by start kind (roots / pilot front points):")
    for name in COMMANDS:
        good = [r for r in rows if r["command"] == name and r["ok"]]
        qi = sum(r["dQ"] for r in good if r["start"].startswith("in_"))
        qc = sum(r["dQ"] for r in good if r["start"].startswith("pl_"))
        print(f"  {name:13s} {1e3 * qi:8.2f} {1e3 * qc:8.2f}")

    # Forward selection: add the command whose union with the chosen set gains the most
    # Q per worker-second; separately on root starts and on pilot-front starts.
    base, point, cost = {}, {}, {}
    for r in rows:
        s = (r["bench"], r["start"])
        kind = "input_front" if r["start"].startswith("in_") else "pilot_front"
        base[s] = (fronts[(r["bench"], kind)],
                   min(l for l, _ in fronts[(r["bench"], "input_front")]))
        key = (r["command"], r["start"][:3])
        cost[key] = cost.get(key, 0.0) + float(r["seconds"])
        if r["ok"]:
            point[(s, r["command"])] = (int(r["L"]), int(r["A"]))

    for prefix, title in (("in_", "roots"), ("pl_", "pilot front points")):
        starts = sorted(s for s in base if s[1].startswith(prefix))

        def set_value(chosen):
            v = 0.0
            for s in starts:
                front, L0 = base[s]
                extra = [point[(s, c)] for c in chosen if (s, c) in point]
                v += quality(front + extra, L0) - quality(front, L0)
            return v

        names = [c for c in COMMANDS if (c, prefix) in cost]
        every = set_value(names)
        spent = sum(cost[(c, prefix)] for c in names)
        print(f"\nForward selection on {title} ({len(starts)} starts; all {len(names)} commands: "
              f"{1e3 * every:.2f} x1e3 in {spent / 3600:.2f} worker-h)")
        print(f"  {'step':>4s} {'command':13s} {'gain x1e3':>9s} {'per min':>8s} {'share':>6s} {'hours':>6s}")
        chosen, value_now, hours = [], 0.0, 0.0
        left = list(names)
        while left:
            best = max(left, key=lambda c: (set_value(chosen + [c]) - value_now)
                       / max(cost[(c, prefix)], 1.0))
            gain = set_value(chosen + [best]) - value_now
            chosen.append(best)
            left.remove(best)
            value_now += gain
            hours += cost[(best, prefix)] / 3600
            print(f"  {len(chosen):4d} {best:13s} {1e3 * gain:9.2f} "
                  f"{1e3 * gain / (cost[(best, prefix)] / 60):8.3f} "
                  f"{100 * value_now / every if every else 0:5.0f}% {hours:6.2f}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["run", "report"])
    ap.add_argument("--out", default=os.path.join(REDO, "cmdscreen"))
    ap.add_argument("-j", "--jobs", type=int, default=16)
    ap.add_argument("--bench", nargs="+", default=None, help="default: the training subset1")
    ap.add_argument("--commands", nargs="+", default=FIRST_ROUND,
                    help="names from COMMANDS to run (default: the first round)")
    ap.add_argument("--tag", default="", help="results file is results<tag>.csv")
    args = ap.parse_args()
    args.out = os.path.abspath(args.out)  # ABC runs in the temp directory
    args.bench = args.bench or subset()
    run(args) if args.mode == "run" else report(args)


if __name__ == "__main__":
    main()
