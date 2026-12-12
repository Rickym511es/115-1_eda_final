"""Training roots for the corrected experiment (docs/strategy_check.pdf, Sec. 5).

The test roots are the teammates' AIGs for the 15 GitHub circuits. Training roots for the other
85 benchmarks are made by the same pipeline, run unchanged from a copy of GitHub main in
area/area_v2/data/pipeline/team:

  category  raw truth-table AIG size -> small / medium / large (reproduces the teammates' labels)
  gen       src/gen_initial.py process_circuit() for every circuit, in parallel
  select    delay_1126/select_inputs.py: Pareto per circuit + equivalence check -> team_init<tag>/
  delay     delay_1126/delay_budget.py with the documented settings -> delay_out*/handoff_10pct/
            (on main these files are now delay/select_inputs.py and delay/delay_ver1/)
  roots     roots/<b>/init_<b>_LLL.aig + delay_<b>_LLL.aig, laid out like area/data/github_in
  split     68 training / 17 validation roots, stratified by category, fixed seed

This wrapper changes only paths, the circuit list and parallelism, plus one cap the original does
not have: every ABC call of gen_initial stops after CAP seconds.

Run inside WSL from the repository root, e.g.  python3 area/area_v2/tools/team_pipeline.py gen -j 12
"""
import argparse
import csv
import glob
import hashlib
import math
import multiprocessing
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
PIPE = os.path.join(ROOT, "area/area_v2/data/pipeline")
TEAM = os.path.join(PIPE, "team")
GEN = os.path.join(PIPE, "gen")                  # gen_initial's OUT_DIR
TRUTH = os.path.join(ROOT, "benchmarks/truth")
ABC = "/opt/abc-ff1075f9/abc"
RC = "/opt/abc-ff1075f9/abc.rc"
CAP = 1200
mp = multiprocessing.get_context("fork")   # Python 3.14's forkserver fails on WSL1

# The 15 GitHub circuits (TEST_SET of src/gen_initial.py): test only, never trained on.
TEST = {"small": ["ex275", "ex276", "ex277", "ex278", "ex212"],
        "medium": ["ex262", "ex281", "ex282", "ex246", "ex200"],
        "large": ["ex273", "ex293", "ex252", "ex226", "ex297"]}
TEST_IDS = {b for v in TEST.values() for b in v}
SMALL, MEDIUM = 2500, 25000                      # raw AIG ANDs; reproduces the 15 labels


def training_ids():
    ids = sorted(f[:-6] for f in os.listdir(TRUTH) if f.endswith(".truth"))
    return [b for b in ids if b not in TEST_IDS]


def abc(script, timeout=CAP):
    try:
        r = subprocess.run([ABC, "-c", f"source {RC}; {script}"], capture_output=True, text=True,
                           timeout=timeout, cwd=tempfile.gettempdir())
        return r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        return None


def raw_area(b):
    out = abc(f"read_truth -xf {TRUTH}/{b}.truth; strash; print_stats", 600) or ""
    m = re.findall(r"and\s*=\s*(\d+)", out)
    return int(m[-1]) if m else None


def label(area):
    return "small" if area < SMALL else "medium" if area < MEDIUM else "large"


def num_inputs(b):
    with open(f"{TRUTH}/{b}.truth") as f:
        return int(math.log2(len(f.readline().strip()) * 4))


def cmd_category(args):
    ids = sorted(TEST_IDS) + training_ids()
    with mp.Pool(args.jobs) as pool:
        areas = pool.map(raw_area, ids)
    rows = []
    for b, a in zip(ids, areas):
        rows.append({"bench": b, "PI": num_inputs(b), "raw_area": a, "category": label(a),
                     "set": "test" if b in TEST_IDS else "train/val"})
    wrong = [(r["bench"], r["category"]) for r in rows if r["set"] == "test"
             and r["bench"] not in TEST[r["category"]]]
    print("test labels reproduced" if not wrong else f"label mismatch on the 15: {wrong}")
    os.makedirs(PIPE, exist_ok=True)
    with open(os.path.join(PIPE, "categories.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    tr = [r for r in rows if r["set"] != "test"]
    for c in ("small", "medium", "large"):
        print(c, sum(r["category"] == c for r in tr))


def categories():
    return {r["bench"]: r["category"] for r in csv.DictReader(open(os.path.join(PIPE, "categories.csv")))}


# ---- gen: the teammates' gen_initial.process_circuit, unchanged ------------------------------
def _init_worker():
    sys.path.insert(0, os.path.join(TEAM, "src"))
    import abc_runner
    import gen_initial

    def run_abc(script, timeout=60):              # abc_runner.run_abc with this machine's paths
        try:
            script = f"source {RC}; " + script
            result = subprocess.run([ABC, "-c", script], capture_output=True, text=True,
                                    timeout=timeout or CAP)
            return result.stdout + result.stderr
        except subprocess.TimeoutExpired:
            return None

    abc_runner.run_abc = run_abc
    abc_runner.ABC_DIR = ABC
    gen_initial.OUT_DIR = GEN
    gen_initial.TRUTH_DIR = TRUTH
    os.chdir(tempfile.mkdtemp(prefix="gen_"))     # abc.history lands here, not in the repo


def _gen_one(item):
    category, b = item
    import gen_initial
    t0 = time.time()
    log = os.path.join(GEN, "logs", f"{b}.log")
    with open(log, "w") as f:
        stdout = sys.stdout
        sys.stdout = f
        try:
            results = gen_initial.process_circuit(category, b)
        finally:
            sys.stdout = stdout
    gen_initial.save_csv(results, os.path.join(GEN, "csv", f"{b}.csv"))
    n = len(glob.glob(os.path.join(GEN, category, b, "pareto", "*.aig")))
    return b, category, round(time.time() - t0), n


def cmd_gen(args):
    cats = categories()
    ids = args.bench or training_ids()
    os.makedirs(os.path.join(GEN, "logs"), exist_ok=True)
    os.makedirs(os.path.join(GEN, "csv"), exist_ok=True)
    todo = [(cats[b], b) for b in ids if not os.path.exists(os.path.join(GEN, "csv", f"{b}.csv"))]
    order = {"large": 0, "medium": 1, "small": 2}  # long jobs first
    todo.sort(key=lambda x: order[x[0]])
    print(f"gen: {len(todo)} circuits on {args.jobs} workers", flush=True)
    t0 = time.time()
    with mp.Pool(args.jobs, initializer=_init_worker, maxtasksperchild=1) as pool:
        for i, (b, c, sec, n) in enumerate(pool.imap_unordered(_gen_one, todo), 1):
            print(f"gen: {i}/{len(todo)} done, {(time.time() - t0) / 60:.1f} min "
                  f"({b} {c}: {sec} s, {n} Pareto points)", flush=True)


# ---- select / delay / roots -------------------------------------------------------------------
RUN_FORK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "run_fork.py")


def py(script, *argv, log=None):
    cmd = [sys.executable, RUN_FORK, os.path.join(TEAM, "delay", script), *argv]
    with open(log, "w") if log else open(os.devnull, "w") as f:
        return subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=os.path.join(TEAM, "delay")).returncode


def gen_done():
    return [b for b in training_ids() if os.path.exists(os.path.join(GEN, "csv", f"{b}.csv"))]


def cmd_select(args):
    ids = args.bench or training_ids()
    out = os.path.join(PIPE, "team_init" + args.tag)
    rc = py("select_inputs.py", "--abc", ABC, "--truth", TRUTH, "--inputs",
            *[os.path.join(GEN, "*", b, "pareto", "*.aig") for b in ids],
            "--out", out, "--workers", str(args.jobs), log=os.path.join(PIPE, f"select{args.tag}.log"))
    print("select_inputs exit", rc, "->", len(glob.glob(os.path.join(out, "ex*_*.aig"))), "AIGs")


def init_area(path):
    out = abc(f"read {path}; strash; print_stats", 300) or ""
    m = re.findall(r"and\s*=\s*(\d+)", out)
    return int(m[-1]) if m else 0


def cmd_delay(args):
    ids = args.bench or training_ids()
    init = os.path.join(PIPE, "team_init" + args.tag)
    big, rest = [], []
    for b in ids:
        files = glob.glob(os.path.join(init, f"{b}_*.aig"))
        if not files:
            continue
        (big if max(init_area(f) for f in files) > 20000 else rest).append(b)
    common = ["--abc", ABC, "--rc", RC, "--truth", TRUTH, "--recipes", "delay_recipes.csv",
              "--budgets", "10", "--extra-moves", "--plateau", "2", "--steps", "5"]
    nbig = args.big_workers or max(1, args.jobs // 4)
    jobs = []
    if big and args.only in ("both", "big"):
        jobs.append(("delay_big" + args.tag, big, "300", nbig if args.only == "both" else args.jobs))
    if rest and args.only in ("both", "rest"):
        jobs.append(("delay_out" + args.tag, rest, "120", args.jobs - (nbig if big and args.only == "both" else 0)))
    procs = []
    for name, group, timeout, workers in jobs:
        inputs = [os.path.join(init, f"{b}_*.aig") for b in group]
        cmd = [sys.executable, RUN_FORK, os.path.join(TEAM, "delay", "delay_budget.py"), *common,
               "--timeout", timeout, "--workers", str(workers), "--report", os.path.join(PIPE, name),
               "--inputs", *inputs]
        log = open(os.path.join(PIPE, f"{name}.log"), "w")
        procs.append((name, len(group), subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT,
                                                         cwd=os.path.join(TEAM, "delay"))))
        print(f"delay: {name} on {len(group)} circuits, {workers} workers, timeout {timeout}", flush=True)
    for name, n, p in procs:
        print(f"delay: {name} exit {p.wait()}", flush=True)


def cmd_roots(args):
    ids = args.bench or training_ids()
    out = os.path.join(PIPE, "roots")
    n = 0
    for b in ids:
        d = os.path.join(out, b)
        os.makedirs(d, exist_ok=True)
        for f in glob.glob(os.path.join(PIPE, "team_init*", f"{b}_*.aig")):
            shutil.copy(f, os.path.join(d, "init_" + os.path.basename(f)))
        for f in glob.glob(os.path.join(PIPE, "delay_*", "handoff_10pct", f"{b}_*.aig")):
            shutil.copy(f, os.path.join(d, "delay_" + os.path.basename(f)))
        n += bool(os.listdir(d))
    print(f"roots: {n} circuits in {out}")


def quota(sizes, total):
    """Split `total` over the groups in proportion to `sizes` (largest remainder)."""
    n = sum(sizes.values())
    exact = {c: sizes[c] * total / n for c in sizes}
    q = {c: math.floor(x) for c, x in exact.items()}
    for c in sorted(sizes, key=lambda c: -(exact[c] - q[c]))[:total - sum(q.values())]:
        q[c] += 1
    return q


def cmd_split(args):
    """Fixed before any root is used (strategy_check.pdf Sec. 5): validation and training drawn
    at random within each size category; training circuits get an order of use (stage):
    subset1 (the first 20), grow1 and grow2 (10 each, the growth steps), reserve."""
    cats = categories()
    ids = training_ids()
    rng = random.Random(args.seed)
    order = ("small", "medium", "large")
    groups = {c: sorted(b for b in ids if cats[b] == c) for c in order}
    for c in order:
        rng.shuffle(groups[c])
    nval = quota({c: len(groups[c]) for c in order}, args.val)
    rows = []
    for c in order:
        rows += [{"bench": b, "category": c, "set": "validation", "stage": ""} for b in groups[c][:nval[c]]]
        groups[c] = groups[c][nval[c]:]
    for stage, size in (("subset1", 20), ("grow1", 10), ("grow2", 10)):
        q = quota({c: len(groups[c]) for c in order}, size)
        for c in order:
            rows += [{"bench": b, "category": c, "set": "train", "stage": stage} for b in groups[c][:q[c]]]
            groups[c] = groups[c][q[c]:]
    for c in order:
        rows += [{"bench": b, "category": c, "set": "train", "stage": "reserve"} for b in groups[c]]
    rows += [{"bench": b, "category": c, "set": "test", "stage": ""} for c, v in TEST.items() for b in v]
    with open(os.path.join(PIPE, "split.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["bench", "category", "set", "stage"])
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: r["bench"]))
    for s, st in (("validation", ""), ("train", "subset1"), ("train", "grow1"), ("train", "grow2"),
                  ("train", "reserve"), ("test", "")):
        sel = [r for r in rows if r["set"] == s and r["stage"] == st]
        print(f"{s:<10} {st:<8} {len(sel):>3}  " +
              " ".join(f"{c} {sum(r['category'] == c for r in sel)}" for c in order))


def abc_hash():
    return hashlib.sha256(open(ABC, "rb").read()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["category", "gen", "select", "delay", "roots", "split", "hash"])
    ap.add_argument("-j", "--jobs", type=int, default=12)
    ap.add_argument("--bench", nargs="*", default=None)
    ap.add_argument("--done", action="store_true", help="only circuits whose gen run has finished")
    ap.add_argument("--only", choices=["both", "big", "rest"], default="both",
                    help="delay: run only the circuits above 20000 ANDs (big) or only the others")
    ap.add_argument("--big-workers", type=int, default=0, help="delay: workers for the big circuits")
    ap.add_argument("--tag", default="", help="suffix for team_init/delay_* folders (runs in parts)")
    ap.add_argument("--val", type=int, default=17)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    if args.done:
        args.bench = [b for b in (args.bench or gen_done()) if b in set(gen_done())]
    if args.mode == "hash":
        print(abc_hash())
        return
    {"category": cmd_category, "gen": cmd_gen, "select": cmd_select, "delay": cmd_delay,
     "roots": cmd_roots, "split": cmd_split}[args.mode](args)


if __name__ == "__main__":
    main()
