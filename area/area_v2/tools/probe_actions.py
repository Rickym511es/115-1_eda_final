#!/usr/bin/env python3
"""Stages S1-S3 of the corrected experiment (docs/strategy_check.pdf, Sec. 5).

  snapshots  S1: five snapshots per training circuit of the given stages (split.csv): the
             shallowest and the smallest root, the best S0 result at root depth (if S0 ran on
             the circuit), and the middle and smallest point of the P pilot front
  s2         S2: every library action once on every snapshot (seed 1), seed 2 on pl_mid
  s3         S3: durations (separate runs at 30, 120 and 300 s; this ABC has no checkpoints),
             a second 60 s seed, a chained 60+60 s run, and ordered pairs of three press actions

Every probe writes one row to <out>/<stage>.csv; reruns skip probes already recorded. Run
inside WSL from the repository root, e.g.
  python3 area/area_v2/tools/probe_actions.py snapshots --stages subset1
  python3 area/area_v2/tools/probe_actions.py s2 -j 16
"""
import argparse
import csv
import glob
import os
import random
import re
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import library as lib  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
REDO = os.path.join(ROOT, "area/area_v2/data/redo")
FIELDS = ["stage", "bench", "snapshot", "start_L", "start_A", "PI", "PO", "prev", "action",
          "seed", "variant", "L", "A", "status", "cec", "seconds", "direction", "file"]
SNAP_FIELDS = ["bench", "snapshot", "path", "L", "A", "PI", "PO", "prev", "front"]


def truth_of(b):
    return os.path.join(ROOT, "benchmarks/truth", f"{b}.truth")


def front_text(points):
    return ";".join(f"{l}:{a}" for l, a in lib.pareto(points))


def parse_front(text):
    return [tuple(int(x) for x in p.split(":")) for p in text.split(";") if p]


def inputs_of(b):
    pts = []
    for f in sorted(glob.glob(os.path.join(lib.roots_dir(b), "*.aig"))):
        s = lib.aig_stats(f)
        if s:
            pts.append((s[0], s[1], f, s[2], s[3]))
    return pts


def pilot_front(b):
    path = os.path.join(REDO, "pilot", b, "front.csv")
    return sorted((int(r["L"]), int(r["A"]), r["file"]) for r in csv.DictReader(open(path)))


def snapshots(args):
    """S1: five snapshots per training circuit; appends circuits not yet in snapshots.csv."""
    path = os.path.join(args.out, "snapshots.csv")
    rows = list(csv.DictReader(open(path))) if os.path.exists(path) else []
    have = {r["bench"] for r in rows}
    s0 = os.path.join(REDO, "cmdscreen", "results.csv")
    screen = list(csv.DictReader(open(s0))) if os.path.exists(s0) else []
    for b in lib.bench_set("train", args.stages):
        if b in have:
            continue
        if not os.path.exists(os.path.join(REDO, "pilot", b, "front.csv")):
            print(b, "skipped: no pilot front yet", flush=True)
            continue
        ins = inputs_of(b)
        pi, po = ins[0][3], ins[0][4]
        in_front = [(l, a) for l, a, *_ in ins]
        shallow = min(ins, key=lambda p: (p[0], p[1]))
        small = min(ins, key=lambda p: (p[1], p[0]))
        # the best S0 result at root depth from the shallowest root (an early state)
        cands = [r for r in screen if r["bench"] == b and r["start"] == "in_shallow"
                 and r["status"] == "ok" and r["cec"] == "ok"
                 and int(r["L"]) == shallow[0] and int(r["A"]) < shallow[1]]
        early = min(cands, key=lambda r: int(r["A"])) if cands else None
        pl = pilot_front(b)
        pl_front = in_front + [(l, a) for l, a, _ in pl]
        chosen = [("in_shallow", shallow[2], shallow[0], shallow[1], "input", in_front),
                  ("in_small", small[2], small[0], small[1], "input", in_front)]
        if early:
            chosen.append(("early", early["file"], int(early["L"]), int(early["A"]), "press",
                           in_front + [(int(early["L"]), int(early["A"]))]))
        for label, p in (("pl_mid", pl[len(pl) // 2]), ("pl_tip", pl[-1])):
            chosen.append((label, p[2], p[0], p[1], "pilot", pl_front))
        seen = set()
        for label, path_, l, a, prev, front in chosen:
            if path_ in seen:              # e.g. a single root is both shallowest and smallest
                continue
            seen.add(path_)
            rows.append({"bench": b, "snapshot": label, "path": path_, "L": l, "A": a, "PI": pi,
                         "PO": po, "prev": prev, "front": front_text(front)})
            print(b, label, f"{a}/{l}", os.path.basename(path_), flush=True)
    os.makedirs(args.out, exist_ok=True)
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=SNAP_FIELDS)
        w.writeheader()
        w.writerows(rows)


def load_snapshots(args, name="snapshots.csv"):
    return list(csv.DictReader(open(os.path.join(args.out, name))))


def probe(job, args):
    """One probe: (stage, snap, action name, seed, variant, start path, start levels, extra)."""
    stage, snap, name, seed, variant, start, levels, extra = job
    action = lib.LIBRARY[name]
    safe = re.sub(r"[^A-Za-z0-9]+", "_", f"{snap['snapshot']}__{name}__{seed}__{variant}")
    outdir = os.path.join(args.out, "aig", snap["bench"])
    os.makedirs(outdir, exist_ok=True)
    out = os.path.join(outdir, safe.strip("_") + ".aig")
    res = lib.run_action(action, start, levels, out, seed, truth_of(snap["bench"]), extra)
    base = {"stage": stage, "bench": snap["bench"], "snapshot": snap["snapshot"],
            "start_L": snap["L"], "start_A": snap["A"], "PI": snap["PI"], "PO": snap["PO"],
            "prev": snap["prev"], "action": name, "seed": seed, "variant": variant}
    rows = []
    sL, sA = int(snap["L"]), int(snap["A"])
    # checkpoints written by -O/-K (S3 durations)
    for ck in sorted(glob.glob(out[:-4] + "_ck.*s.aig"),
                     key=lambda p: int(re.search(r"\.(\d+)s\.aig$", p).group(1))):
        sec = int(re.search(r"\.(\d+)s\.aig$", ck).group(1))
        st = lib.aig_stats(ck)
        cec = lib.check(truth_of(snap["bench"]), ck) if st else ""
        row = dict(base, variant=f"{variant}@{sec}", L=st[0] if st else "",
                   A=st[1] if st else "", status="ok" if st and cec == "ok" else "failed",
                   cec=cec, seconds=sec + lib.OVERHEAD, file=ck)
        row["direction"] = (lib.direction(action, sL, sA, int(row["L"]), int(row["A"]))
                            if row["status"] == "ok" else "")
        rows.append(row)
    row = dict(base, **res, file=out if res["status"] == "ok" else "")
    row["direction"] = (lib.direction(action, sL, sA, int(res["L"]), int(res["A"]))
                        if res["status"] == "ok" else "")
    rows.append(row)
    return rows


def run_jobs(jobs, args, stage):
    path = os.path.join(args.out, f"{stage}.csv")
    done = set()
    if os.path.exists(path):   # resume: skip probes already recorded
        for r in csv.DictReader(open(path)):
            done.add((r["bench"], r["snapshot"], r["action"], r["seed"], r["variant"].split("@")[0]))
    jobs = [j for j in jobs if (j[1]["bench"], j[1]["snapshot"], j[2], str(j[3]), j[4]) not in done]
    random.Random(7).shuffle(jobs)
    jobs.sort(key=lambda j: -lib.LIBRARY[j[2]].limit)   # long probes first
    print(f"{stage}: {len(jobs)} probes on {args.jobs} workers", flush=True)
    t0 = time.time()
    new = not os.path.exists(path)
    with ThreadPoolExecutor(args.jobs) as pool, open(path, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        if new:
            w.writeheader()
        futures = [pool.submit(probe, j, args) for j in jobs]
        for k, fut in enumerate(as_completed(futures), 1):
            for row in fut.result():
                w.writerow({f: row.get(f, "") for f in FIELDS})
            fh.flush()
            if k % 25 == 0 or k == len(jobs):
                print(f"{stage}: {k}/{len(jobs)} done, {(time.time() - t0) / 60:.1f} min",
                      flush=True)


def s2(args):
    snaps = load_snapshots(args)
    jobs = []
    for s in snaps:
        for name, action in lib.LIBRARY.items():
            seeds = [1] if s["snapshot"] != "pl_mid" else action.seeds(2)
            for seed in seeds:
                jobs.append(("S2", s, name, seed, "base", s["path"], int(s["L"]), ""))
    run_jobs(jobs, args, "S2")


def s3(args):
    if not (args.long and args.pairs):
        sys.exit("s3: set --long, --rrr and --pairs from the S2 report")
    define_long_actions(args)
    pool = sorted({s["bench"] for s in load_snapshots(args)})
    benches = set(random.Random(3).sample(pool, min(args.s3_circuits, len(pool))))
    snaps = [s for s in load_snapshots(args) if s["bench"] in benches
             and s["snapshot"] in ("in_small", "early", "pl_mid")]
    s2rows = list(csv.DictReader(open(os.path.join(args.out, "S2.csv"))))
    out_of = {(r["bench"], r["snapshot"], r["action"]): r for r in s2rows
              if r["seed"] == "1" and r["variant"] == "base"}
    jobs = []
    for s in snaps:
        for name in args.long:
            for t in (30, 120, 300):
                jobs.append(("S3", s, f"{name} T{t}", 1, f"T{t}", s["path"], int(s["L"]), ""))
        for name in args.rrr:
            jobs.append(("S3", s, name + " T120", 1, "T120", s["path"], int(s["L"]), ""))
        for name in args.pairs:
            jobs.append(("S3", s, name, 2, "seed2", s["path"], int(s["L"]), ""))
        # ordered pairs i -> j (i -> i is the chained run), second step on i's S2 result
        for i in args.pairs:
            first = out_of.get((s["bench"], s["snapshot"], i))
            if not first or first["status"] != "ok" or not first["file"]:
                continue
            mid = dict(s, snapshot=f"{s['snapshot']}+{i}", path=first["file"], L=first["L"],
                       A=first["A"], prev="press")
            for j in args.pairs:
                jobs.append(("S3", mid, j, 2, f"after {i}", first["file"], int(first["L"]), ""))
    run_jobs(jobs, args, "S3")


def define_long_actions(args):
    """30, 120 and 300 s versions of the long actions (S2 has the 60 s run), and 120 s
    versions of the --rrr actions, for S3."""
    for name in args.long:
        base = lib.LIBRARY[name]
        for t in (30, 120, 300):
            lib.LIBRARY[f"{name} T{t}"] = lib.Action(f"{name} T{t}", base.family, base.template,
                                                     t, cap=base.cap)
    for name in args.rrr:
        base = lib.LIBRARY[name]
        lib.LIBRARY[name + " T120"] = lib.Action(name + " T120", base.family, base.template,
                                                 120, cap=base.cap)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["snapshots", "s2", "s3"])
    ap.add_argument("--out", default=os.path.join(REDO, "stages"))
    ap.add_argument("-j", "--jobs", type=int, default=16)
    ap.add_argument("--stages", nargs="+", default=["subset1"],
                    help="snapshots: training circuits of these split stages")
    ap.add_argument("--long", nargs="*", default=[],
                    help="S3: actions run at 30, 120 and 300 s")
    ap.add_argument("--rrr", nargs="*", default=[], help="S3: actions run at 120 s")
    ap.add_argument("--pairs", nargs="*", default=[],
                    help="S3: the three press actions whose ordered pairs are measured")
    ap.add_argument("--s3-circuits", type=int, default=10)
    args = ap.parse_args()
    args.out = os.path.abspath(args.out)
    {"snapshots": snapshots, "s2": s2, "s3": s3}[args.mode](args)


if __name__ == "__main__":
    main()
