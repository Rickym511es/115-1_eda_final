"""
Full flow of the project, one round =

  first-round inputs: area/starts/<case> (the area teammate's start line, for the 15 test
  benchmarks) or, for any other benchmark, gen_initial.py's AIGs (out/ or --init-dir)
     -> collect     select_inputs.py : Pareto per benchmark, CEC, contest names   work/r0_init/
  round 1   area    area/online.py   : all of area/starts/<case> (no delay: the area README
                                       asks for these starts only in round 1)  work/r1_area/
  round 2+  delay   delay_budget_ver3.py : lower the level under an area budget   work/rK_delay/
            area    area/online.py   : merged set + delay results              work/rK_area/
  each round merge  select_inputs.py : input + delay + area, Pareto again         work/rK_merged/
  (from round --focus-from on, only the benchmarks whose score rose by at least --min-gain
   in the round before are run again, the others keep their points)
     -> package     final/ex2NN_LLL.aig + a flat zip for the contest

Only the teammates' scripts optimize; this file runs them in order, moves the files
between them and checks the result.  Everything it writes is under work/ and final/,
and out/ (the initial AIGs) is only ever read.

ABC: every step uses the same ABC, $ABC_BIN (default abc/abc); area/online.py gets it as $ABC.
The area module is written for ABC ff1075f9, so point ABC_BIN at that build:
  export ABC_BIN=~/abc-ff1075f9/abc

Examples (run inside WSL, from anywhere):
  python3 src/pipeline.py --rounds 3                       # 15 test benchmarks, 3600 s area runs
  python3 src/pipeline.py --cases ex275 --rounds 2 --area-budget 60   # quick check
  python3 src/pipeline.py --no-starts                      # round 1 from gen_initial.py only
  python3 src/gen_initial.py --cases ex266 --out out_demo  # demo: a new circuit from scratch
  python3 src/pipeline.py --cases ex266 --init-dir out_demo --rounds 2 --area-budget 60 --r1-seeds 2
  python3 src/pipeline.py --skip-area                      # only collect + delay + merge
  python3 src/pipeline.py --delay-recipes all --delay-steps 5   # delay exactly as the teammate ran it

At the end it draws work/plots/ (plot_pareto.py; needs matplotlib, else it is skipped).
"""
import argparse
import csv
import glob
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

from abc_runner import REPO_DIR, ABC_BIN, ABC_RC
from gen_initial import TEST_SET, TRUTH_DIR
import plot_pareto

# ---------------------------------------------------------------- paths
WORK_DIR = os.path.join(REPO_DIR, "work")
FINAL_DIR = os.path.join(REPO_DIR, "final")
LOG_DIR = os.path.join(WORK_DIR, "logs")

SELECT_PY = os.path.join(REPO_DIR, "delay", "select_inputs.py")
DELAY_PY = os.path.join(REPO_DIR, "delay", "delay_ver3", "delay_budget_ver3.py")
RECIPES = os.path.join(REPO_DIR, "delay", "delay_recipes.csv")
AREA_PY = os.path.join(REPO_DIR, "area", "online.py")
# the official setting of area/online.py (area/README.md, "只跑 Area 一輪"); --deadline,
# --workers and --seed-offset are added per run
AREA_FLAGS = ["--scheduler", "knn", "--k", "5", "--memory", "--overhead", "0",
              "--root-quota", "0.4", "--root-smallest", "--keep-shallower"]
VBS_DIR = os.path.join(REPO_DIR, "results", "pareto_tables")

CASE_RE = re.compile(r"^(ex\d+)")
CONTEST_NAME_RE = re.compile(r"^(ex\d{3})_(\d{3})\.aig$")


# ---------------------------------------------------------------- helpers
def check_inside(path, *roots):
    """Refuse to touch anything outside work/ or final/ (select_inputs.py deletes its --out)."""
    real = os.path.realpath(path)
    for root in roots:
        root = os.path.realpath(root)
        if real != root and real.startswith(root + os.sep):
            return
    raise RuntimeError(f"refusing to write to {path}: it must be inside {roots}")


def fresh_dir(path):
    """Empty folder under work/, or final/ itself (deletes its old content)."""
    if os.path.realpath(path) != os.path.realpath(FINAL_DIR):
        check_inside(path, WORK_DIR, FINAL_DIR)
    shutil.rmtree(path, ignore_errors=True)
    os.makedirs(path)


def check_no_old_run(zip_name):
    """
    Stop before anything is overwritten: a finished run leaves work/rK_merged, final/ and the
    zip behind, and a new run would empty them. Move them away first (e.g. to work_test15_vN/).
    """
    zip_path = os.path.join(REPO_DIR, zip_name)
    old = []
    if glob.glob(os.path.join(WORK_DIR, "r*_merged*")):
        old.append("work/  (results of an earlier run)")
    if aig_files(FINAL_DIR):
        old.append("final/")
    if os.path.exists(zip_path):
        old.append(zip_name)
    if old:
        raise SystemExit(
            "an earlier run is still here and would be overwritten:\n    " + "\n    ".join(old) +
            "\nmove it away first, e.g.\n"
            "    mv work work_test15_vN && mv final work_test15_vN/final && "
            f"mv {zip_name} work_test15_vN/")


def run_cmd(cmd, log_name, env=None):
    """Run one external command; its output goes to work/logs/<log_name>.log. Raises on failure."""
    os.makedirs(LOG_DIR, exist_ok=True)
    log_path = os.path.join(LOG_DIR, f"{log_name}.log")
    print(f"  -> {log_name}  (log: {os.path.relpath(log_path, REPO_DIR)})", flush=True)
    start = time.time()
    with open(log_path, "w") as log:
        log.write("$ " + " ".join(cmd) + "\n\n")
        log.flush()
        result = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=REPO_DIR, env=env)
    minutes = (time.time() - start) / 60
    if result.returncode != 0:
        raise RuntimeError(f"{log_name} failed (exit {result.returncode}) after {minutes:.1f} min, "
                           f"see {log_path}")
    print(f"     {log_name} done in {minutes:.1f} min", flush=True)


def aig_files(folder):
    return sorted(glob.glob(os.path.join(folder, "*.aig")))


# ---------------------------------------------------------------- steps
def collect(patterns, out_dir, cases, args, log_name):
    """select_inputs.py: per benchmark keep the Pareto AIGs, CEC them, name them ex2NN_LLL.aig."""
    check_inside(out_dir, WORK_DIR)                 # select_inputs.py rmtree()s its --out
    cmd = [sys.executable, SELECT_PY, "--inputs", *patterns, "--out", out_dir,
           "--abc", ABC_BIN, "--truth", TRUTH_DIR, "--workers", str(args.workers),
           "--cases", *cases]
    if args.vbs:
        cmd += ["--vbs", VBS_DIR]
    run_cmd(cmd, log_name)
    if not aig_files(out_dir):
        raise RuntimeError(f"{log_name}: no AIG was selected into {out_dir}")


def select_recipes(args):
    """
    The recipe file given to delay_budget.py. With --delay-recipes all it is the teammate's
    delay_recipes.csv; otherwise a copy holding only the listed trial ids (work/delay_recipes_selected.csv).
    The default six are the recipes found in the Pareto results of the first 15-circuit run
    (work/r1_delay/steps.csv); dropping the other four cost about 0.1 point there.
    """
    if args.delay_recipes == ["all"]:
        return RECIPES
    keep = set(args.delay_recipes)
    with open(RECIPES, newline="") as fh:
        rows = list(csv.DictReader(fh))
    chosen = [r for r in rows if r["trial"].strip() in keep]
    missing = keep - {r["trial"].strip() for r in chosen}
    if missing:
        raise SystemExit(f"--delay-recipes: no trial {sorted(missing)} in {RECIPES}")
    path = os.path.join(WORK_DIR, "delay_recipes_selected.csv")
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(chosen)
    return path


def run_delay(in_dir, report_dir, args, log_name):
    """delay_budget.py on every AIG of in_dir; returns its handoff folder."""
    check_inside(report_dir, WORK_DIR)
    cmd = [sys.executable, DELAY_PY, "--inputs", os.path.join(in_dir, "*.aig"),
           "--recipes", select_recipes(args), "--budgets", f"{args.delay_budget:g}",
           "--steps", str(args.delay_steps), "--plateau", "2", "--extra-moves",
           "--timeout", str(args.delay_timeout), "--workers", str(args.workers),
           "--abc", ABC_BIN, "--rc", ABC_RC, "--truth", TRUTH_DIR, "--report", report_dir]
    if args.vbs:
        cmd += ["--vbs", VBS_DIR]
    run_cmd(cmd, log_name)
    handoff = os.path.join(report_dir, f"handoff_{args.delay_budget:g}pct")
    if not aig_files(handoff):
        raise RuntimeError(f"{log_name}: {handoff} is empty")
    return handoff


def split_by_benchmark(sources, dst_root, cases):
    """
    Copy the AIGs of several folders into dst_root/<case>/, one folder per benchmark
    (area/online.py works on one benchmark at a time).
    sources: {tag: folder}; the tag goes into the file name so equal names do not clash,
    e.g. ex281_013.aig from the delay folder becomes ex281_delay_013.aig.
    """
    fresh_dir(dst_root)
    found = {}
    for tag, folder in sources.items():
        for f in aig_files(folder):
            name = os.path.basename(f)
            m = CASE_RE.match(name)
            if not m or m.group(1) not in cases:
                continue
            case = m.group(1)
            rest = name[len(case):].lstrip("_")
            case_dir = os.path.join(dst_root, case)
            os.makedirs(case_dir, exist_ok=True)
            shutil.copy(f, os.path.join(case_dir, f"{case}_{tag}_{rest}"))
            found[case] = found.get(case, 0) + 1
    return found


def starts_of(case, starts_root):
    """area/starts/<case> if it holds AIGs (the 15 test benchmarks), else None."""
    if not starts_root:
        return None
    folder = os.path.join(starts_root, case)
    return folder if aig_files(folder) else None


def run_area_one(case, in_dir, out_root, args, round_no, jobs, rep_no, tag):
    """
    area/online.py on one benchmark. Its own output goes to out_root/<case><tag>/run/; the
    AIGs of its front.csv (L, A, path; a path may point into in_dir) are copied to
    out_root/<case><tag>/front/<case>_L<L>_A<A>.aig, where the merge step picks them up.
    rep_no > 0 shifts the ABC seeds of its seeded actions (--seed-offset 3 * rep_no; seeds
    1-3 are the default). Returns None on success, the error message otherwise.
    """
    case_dir = os.path.join(out_root, case + tag)
    run_dir = os.path.join(case_dir, "run")
    cmd = [sys.executable, AREA_PY, "--bench", case, "--input-dir", in_dir, "--out", run_dir,
           *AREA_FLAGS, "--deadline", str(args.area_budget), "--workers", str(jobs),
           "--seed-offset", str(3 * rep_no)]
    try:
        run_cmd(cmd, f"r{round_no}_area_{case}{tag}", env={**os.environ, "ABC": ABC_BIN})
        front_csv = os.path.join(run_dir, "front.csv")
        if not os.path.exists(front_csv):
            return f"r{round_no}_area_{case}{tag}: no front.csv in {run_dir}"
        front_dir = os.path.join(case_dir, "front")
        os.makedirs(front_dir, exist_ok=True)
        for row in csv.DictReader(open(front_csv, newline="")):
            shutil.copy(row["path"], os.path.join(front_dir, f"{case}_L{row['L']}_A{row['A']}.aig"))
        return None
    except (RuntimeError, OSError, KeyError) as err:
        return str(err)


def run_area(in_dirs, out_root, args, round_no, reps=1):
    """
    area/online.py once per benchmark (in_dirs: {case: input folder}) and replicate.
    --area-parallel runs at the same time, sharing --workers ABC runs (each gets
    workers // parallel). A failing run is reported, not fatal. With several replicates every
    one writes its own folder out_root/<case>_s<k>/; the merge step takes all their fronts.
    """
    check_inside(out_root, WORK_DIR)
    os.makedirs(out_root, exist_ok=True)
    todo = {c: d for c, d in in_dirs.items() if aig_files(d)}
    for c in in_dirs:
        if c not in todo:
            print(f"  {c}: no input AIG, skipped", flush=True)
    multi = reps > 1
    tasks = [(c, k, f"_s{k + 1}" if multi else "") for c in sorted(todo) for k in range(reps)]
    parallel = max(1, min(args.area_parallel, len(tasks) or 1))
    jobs = max(1, args.workers // parallel)
    rep_note = f" x {reps} seed sets" if multi else ""
    waves = -(-len(tasks) // parallel)
    print(f"  {len(todo)} benchmarks{rep_note}, {parallel} at a time x {jobs} workers each, "
          f"{args.area_budget} s per run; at most about {waves * args.area_budget / 60:.0f} min",
          flush=True)
    failed = []
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        futures = {c + tag: pool.submit(run_area_one, c, todo[c], out_root, args, round_no,
                                        jobs, k, tag)
                   for c, k, tag in tasks}
        for name, fut in futures.items():
            err = fut.result()
            if err:
                print(f"     !! {err}", flush=True)
                failed.append(name)
    return failed


def package(merged_dir, cases, zip_name):
    """Copy the contest-named AIGs into final/ and make a flat zip (no folders inside)."""
    fresh_dir(FINAL_DIR)
    per_case = {}
    for f in aig_files(merged_dir):                 # *.aig only: plots/ is left behind
        name = os.path.basename(f)
        m = CONTEST_NAME_RE.match(name)
        if not m:
            print(f"  !! skipped {name}: not in the contest format ex2NN_LLL.aig")
            continue
        shutil.copy(f, os.path.join(FINAL_DIR, name))
        per_case.setdefault(m.group(1), []).append(name)

    missing = [c for c in cases if c not in per_case]
    if missing:
        print(f"  !! no AIG at all for {missing}: these benchmarks would score 0")

    zip_path = os.path.join(REPO_DIR, zip_name)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for case in sorted(per_case):
            for name in sorted(per_case[case]):
                z.write(os.path.join(FINAL_DIR, name), arcname=name)   # file name only
    total = sum(len(v) for v in per_case.values())
    print(f"  final/: {total} AIGs for {len(per_case)} benchmarks;  zip: {zip_name}")
    return per_case


# ---------------------------------------------------------------- scoring summary
def load_vbs(case):
    """VBS curve {level: area} from results/pareto_tables/<case>.txt (VBS = last column)."""
    path = os.path.join(VBS_DIR, f"{case}.txt")
    if not os.path.exists(path):
        return {}
    vbs, ends = {}, None
    for line in open(path):
        line = line.rstrip("\r\n")
        if line.startswith("Level"):
            ends = {m.end(): m.group() for m in re.finditer(r"\S+", line)}
            continue
        if ends and re.match(r"\s*\d+\s", line):
            tokens = [(m.end(), int(m.group())) for m in re.finditer(r"\d+", line)]
            for end, value in tokens[1:]:
                if ends.get(end) == "VBS":
                    vbs[tokens[0][1]] = value
    return vbs


def score(points, vbs):
    """
    Contest score of one benchmark: average over VBS levels of floor(100*VBS/ours), at most
    100 per level. The published VBS does not hold our points, but the contest's VBS will:
    where we beat it, our point becomes the VBS and that level scores exactly 100.
    """
    if not vbs:
        return None
    total = 0
    for level, best in vbs.items():
        ours = [a for l, a in points if l <= level]
        total += min(100, int(100 * best / min(ours))) if ours else 0
    return total / len(vbs)


def read_manifest(out_dir):
    """Selected (level, area) per benchmark from select_inputs.py's <out>_manifest.csv."""
    pts = {}
    path = out_dir.rstrip("/") + "_manifest.csv"
    if not os.path.exists(path):
        return pts
    for row in csv.DictReader(open(path, newline="")):
        if row["selected_as"].endswith(".aig"):
            pts.setdefault(row["case"], []).append((int(row["level"]), int(row["area"])))
    return pts


def summary(stages, cases):
    """Print and save the score of every stage per benchmark (work/summary.csv)."""
    names = list(stages)
    pts = {n: read_manifest(d) for n, d in stages.items()}
    rows = []
    print(f"\n{'case':<7}" + "".join(f"{n:>12}" for n in names) + f"{'#points':>9}")
    for case in cases:
        vbs = load_vbs(case)
        row = {"case": case}
        for n in names:
            s = score(pts[n].get(case, []), vbs)
            row[n] = "" if s is None else round(s, 1)
        row["points"] = len(pts[names[-1]].get(case, []))
        rows.append(row)
        print(f"{case:<7}" + "".join(f"{row[n]:>12}" for n in names) + f"{row['points']:>9}")
    for n in names:
        vals = [r[n] for r in rows if r[n] != ""]
        if vals:
            print(f"average {n}: {sum(vals) / len(vals):.1f}")
    path = os.path.join(WORK_DIR, "summary.csv")
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["case", *names, "points"])
        w.writeheader()
        w.writerows(rows)
    print(f"scores per stage: {os.path.relpath(path, REPO_DIR)}")


def focus_cases(stages, cases, min_gain):
    """
    Benchmarks worth another round: score(last round) - score(round before) >= min_gain.
    A big gain usually means area found a much smaller circuit at some level that delay has
    not pushed to lower levels yet, so the next delay -> area round can use it; benchmarks that
    only moved by a point or two are close to saturated.
    """
    names = list(stages)
    before, last = read_manifest(stages[names[-2]]), read_manifest(stages[names[-1]])
    chosen = []
    print(f"  gain {names[-2]} -> {names[-1]} (run again if >= {min_gain:g}):", flush=True)
    for case in cases:
        vbs = load_vbs(case)
        s0, s1 = score(before.get(case, []), vbs), score(last.get(case, []), vbs)
        if s0 is None or s1 is None:
            print(f"    {case}: no VBS table, skipped")
            continue
        gain = s1 - s0
        mark = "run" if gain >= min_gain else "-"
        print(f"    {case}  {s0:5.1f} -> {s1:5.1f}  ({gain:+5.1f})  {mark}")
        if gain >= min_gain:
            chosen.append(case)
    return chosen


def copy_cases(src_dir, dst_dir, cases):
    """Copy the AIGs of the given benchmarks from src_dir into a fresh dst_dir (under work/)."""
    fresh_dir(dst_dir)
    for f in aig_files(src_dir):
        m = CASE_RE.match(os.path.basename(f))
        if m and m.group(1) in cases:
            shutil.copy(f, dst_dir)


# ---------------------------------------------------------------- main
def default_cases():
    return [c for circuits in TEST_SET.values() for c in circuits]


def main():
    p = argparse.ArgumentParser(description="Run init -> delay -> area -> merge -> package.")
    p.add_argument("--cases", nargs="+", default=default_cases(),
                   help="benchmarks to run (default: the 15 of TEST_SET in gen_initial.py)")
    p.add_argument("--init-dir", default="out",
                   help="folder of gen_initial.py's AIGs (<dir>/<category>/<case>/*.aig), "
                        "relative to the repository (default out; e.g. out_demo for the demo)")
    p.add_argument("--starts", default="area/starts",
                   help="the area teammate's first-round start line, <dir>/<case>/*.aig "
                        "(default area/starts; benchmarks without a folder there use --init-dir)")
    p.add_argument("--no-starts", dest="starts", action="store_const", const="",
                   help="ignore area/starts: every benchmark starts from gen_initial.py's AIGs")
    p.add_argument("--rounds", type=int, default=1, help="rounds (default 1)")
    p.add_argument("--focus-from", type=int, default=3,
                   help="from this round on, only rerun the benchmarks that gained at least "
                        "--min-gain points in the round before (default 3; 0 = always run all)")
    p.add_argument("--min-gain", type=float, default=3.0,
                   help="score gain that earns a benchmark another round (default 3)")
    p.add_argument("--r1-seeds", type=int, default=1,
                   help="round 1 runs area/online.py N times per benchmark with different ABC "
                        "seeds (--seed-offset 0, 3, 6, ...) and merges them (default 1)")
    p.add_argument("--area-budget", type=int, default=3600,
                   help="seconds of area/online.py per benchmark and run, its --deadline "
                        "(default 3600, the area module's own default)")
    p.add_argument("--area-parallel", type=int, default=4,
                   help="benchmarks optimized by area/online.py at the same time (default 4, "
                        "each gets workers // 4 workers)")
    p.add_argument("--delay-budget", type=float, default=10,
                   help="area budget of delay_budget.py in percent (default 10)")
    p.add_argument("--delay-steps", type=int, default=3,
                   help="max greedy steps per input in delay_budget.py (default 3; the teammate used 5)")
    p.add_argument("--delay-recipes", nargs="+", default=["162", "199", "126", "110", "108", "18"],
                   help="trial ids of delay_recipes.csv to use, or 'all' (default: the six that "
                        "produced Pareto results in the first run)")
    p.add_argument("--delay-timeout", type=int, default=300,
                   help="seconds per ABC call in delay_budget.py (default 300)")
    p.add_argument("--workers", type=int, default=8,
                   help="parallel ABC runs (default 8: 12 cores / 9.7 GB in WSL)")
    p.add_argument("--skip-delay", action="store_true")
    p.add_argument("--skip-area", action="store_true")
    p.add_argument("--no-vbs", dest="vbs", action="store_false",
                   help="do not score / plot against the contest VBS")
    p.add_argument("--no-plots", dest="plots", action="store_false",
                   help="do not draw the Pareto plots (work/plots/)")
    p.add_argument("--zip-name", default="NTU_EDA_final.zip",
                   help="name of the submission zip (the contest wants the school in it)")
    args = p.parse_args()

    for path in (ABC_BIN, TRUTH_DIR, SELECT_PY, DELAY_PY, RECIPES, AREA_PY):
        if not os.path.exists(path):
            raise SystemExit(f"missing: {path}")
    cases = sorted(set(args.cases))
    init_src = os.path.join(REPO_DIR, args.init_dir)      # an absolute --init-dir stays as is
    starts_root = os.path.join(REPO_DIR, args.starts) if args.starts else ""
    starts = {c: starts_of(c, starts_root) for c in cases}
    starts = {c: d for c, d in starts.items() if d}
    missing = [c for c in cases if c not in starts
               and not glob.glob(os.path.join(init_src, "*", c, "*.aig"))]
    if missing:
        raise SystemExit(f"no initial AIG in {init_src} for {missing}: run first\n"
                         f"    python3 src/gen_initial.py --cases {' '.join(missing)} "
                         f"--out {args.init_dir}")
    focus_on = 2 <= args.focus_from <= args.rounds
    if focus_on and not args.vbs:
        raise SystemExit("--focus-from needs the VBS scores: drop --no-vbs or use --focus-from 0")
    check_no_old_run(args.zip_name)
    print(f"ABC: {ABC_BIN}", flush=True)
    if starts:
        print(f"round-1 starts from {os.path.relpath(starts_root, REPO_DIR)}/ for "
              f"{len(starts)} of {len(cases)} benchmarks", flush=True)
    if args.r1_seeds < 1:
        raise SystemExit("--r1-seeds must be at least 1")
    full_rounds = args.focus_from - 1 if focus_on else args.rounds
    passes = full_rounds + (args.r1_seeds - 1 if args.rounds >= 1 else 0)
    est = len(cases) * args.area_budget * passes / max(1, args.area_parallel) / 3600
    print(f"{len(cases)} benchmarks, {args.rounds} round(s)"
          + (f" (from round {args.focus_from} on only those gaining >= {args.min_gain:g})"
             if focus_on else "")
          + f"; area alone needs about {0 if args.skip_area else est:.1f} h"
          + (" for the full rounds" if focus_on else ""), flush=True)
    os.makedirs(WORK_DIR, exist_ok=True)
    t0 = time.time()

    print("\n[collect] first-round inputs", flush=True)
    init_dir = os.path.join(WORK_DIR, "r0_init")
    patterns = [os.path.join(d, "*.aig") for d in starts.values()]
    patterns += [os.path.join(init_src, "*", c, "*.aig") for c in cases if c not in starts]
    collect(patterns, init_dir, cases, args, "r0_init")
    stages = {"init": init_dir}

    cur = init_dir
    for k in range(1, args.rounds + 1):
        # which benchmarks this round works on (all of them, unless it is a focus round)
        todo, round_in = cases, cur
        if focus_on and k >= args.focus_from:
            print(f"\n[round {k}] choose benchmarks", flush=True)
            todo = focus_cases(stages, cases, args.min_gain)
            if not todo:
                print(f"  no benchmark gained {args.min_gain:g} points: stop after round {k - 1}")
                break
            print(f"  round {k} runs on {len(todo)} of {len(cases)}: {' '.join(todo)}", flush=True)
            round_in = os.path.join(WORK_DIR, f"r{k}_in")      # only their AIGs go to delay
            copy_cases(cur, round_in, set(todo))

        # round 1: benchmarks with area/starts go straight to area with all their starts
        from_starts = {c: starts[c] for c in todo if c in starts} if k == 1 else {}
        delay_cases = [c for c in todo if c not in from_starts]
        sources = {"in": round_in}
        if not args.skip_delay and delay_cases:
            print(f"\n[round {k}] delay", flush=True)
            delay_in = round_in
            if len(delay_cases) < len(todo):
                delay_in = os.path.join(WORK_DIR, f"r{k}_delay_in")
                copy_cases(round_in, delay_in, set(delay_cases))
            sources["delay"] = run_delay(delay_in, os.path.join(WORK_DIR, f"r{k}_delay"), args,
                                         f"r{k}_delay")
        if not args.skip_area:
            print(f"\n[round {k}] area", flush=True)
            area_in = os.path.join(WORK_DIR, f"r{k}_area_in")
            area_out = os.path.join(WORK_DIR, f"r{k}_area")
            split_by_benchmark(sources, area_in, set(delay_cases))
            fresh_dir(area_out)
            in_dirs = {c: os.path.join(area_in, c) for c in delay_cases}
            in_dirs.update(from_starts)
            # several seed sets only in round 1: there the first big step decides which region
            # the curve ends up in (tests of 13 Dec 2026 with the old area module)
            failed = run_area(in_dirs, area_out, args, k, args.r1_seeds if k == 1 else 1)
            if failed:
                print(f"  !! area failed on {failed}; their delay/input points are still kept")
        print(f"\n[round {k}] merge", flush=True)
        # cur holds every benchmark, so the ones skipped this round keep their points
        folders = list(dict.fromkeys([cur, *sources.values()]))    # unique, in order
        patterns = [os.path.join(d, "*.aig") for d in folders]
        if not args.skip_area:
            patterns.append(os.path.join(WORK_DIR, f"r{k}_area", "*", "front", "*.aig"))
        merged = os.path.join(WORK_DIR, f"r{k}_merged")
        collect(patterns, merged, cases, args, f"r{k}_merged")
        stages[f"round{k}"] = merged
        cur = merged

    print("\n[package]", flush=True)
    package(cur, cases, args.zip_name)
    summary(stages, cases)
    if args.plots:
        print("\n[plots]", flush=True)
        try:
            plot_pareto.make_plots(WORK_DIR, cases=cases, groups=TEST_SET)
        except Exception as err:          # a plotting problem must not cost a finished run
            print(f"  !! plots failed: {err}  (redraw later: python3 src/plot_pareto.py work)")
    print(f"\ntotal time {(time.time() - t0) / 60:.1f} min")


if __name__ == "__main__":
    main()
