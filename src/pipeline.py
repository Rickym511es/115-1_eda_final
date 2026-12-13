"""
Full flow of the project, one round =

  initial AIGs (gen_initial.py, out/)
     -> collect     select_inputs.py : Pareto per benchmark, CEC, contest names   work/r0_init/
     -> delay       delay_budget.py  : lower the level under an area budget       work/rK_delay/
     -> area        area/curve.py    : shrink the curve, one benchmark at a time  work/rK_area/
     -> merge       select_inputs.py : input + delay + area, Pareto again         work/rK_merged/
  (repeat delay -> area -> merge for --rounds rounds)
     -> package     final/ex2NN_LLL.aig + a flat zip for the contest

Only the teammates' scripts optimize; this file runs them in order, moves the files
between them and checks the result.  Everything it writes is under work/ and final/,
and out/ (the initial AIGs) is only ever read.

Examples (run inside WSL, from anywhere):
  python3 src/pipeline.py                                  # the 15-circuit test set
  python3 src/pipeline.py --cases ex275 --area-budget 60   # quick check on one circuit
  python3 src/pipeline.py --skip-area                      # only collect + delay + merge
  python3 src/pipeline.py --delay-recipes all --delay-steps 5   # delay exactly as the teammate ran it
  ESLIM_CMD=&eslim3 python3 src/pipeline.py               # area with an ABC that has &eslim3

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
from gen_initial import TEST_SET, OUT_DIR, TRUTH_DIR
import plot_pareto

# ---------------------------------------------------------------- paths
WORK_DIR = os.path.join(REPO_DIR, "work")
FINAL_DIR = os.path.join(REPO_DIR, "final")
LOG_DIR = os.path.join(WORK_DIR, "logs")

SELECT_PY = os.path.join(REPO_DIR, "delay_1126", "select_inputs.py")
DELAY_PY = os.path.join(REPO_DIR, "delay_1126", "delay_budget.py")
RECIPES = os.path.join(REPO_DIR, "delay_1126", "delay_recipes.csv")
AREA_PY = os.path.join(REPO_DIR, "area", "curve.py")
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


def run_cmd(cmd, log_name):
    """Run one external command; its output goes to work/logs/<log_name>.log. Raises on failure."""
    os.makedirs(LOG_DIR, exist_ok=True)
    log_path = os.path.join(LOG_DIR, f"{log_name}.log")
    print(f"  -> {log_name}  (log: {os.path.relpath(log_path, REPO_DIR)})", flush=True)
    start = time.time()
    with open(log_path, "w") as log:
        log.write("$ " + " ".join(cmd) + "\n\n")
        log.flush()
        result = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=REPO_DIR)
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
    (area/curve.py works on one benchmark at a time).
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


def area_action_times(args):
    """
    Seconds of one &rrr2 run / one &eslim3 slice / one extension slice inside curve.py.
    curve.py's defaults (120 / 300 / 180 s) are made for a 2400 s budget; with a short
    budget only one or two actions would fit, so by default they are scaled to the budget.
    """
    if args.area_rrr_time:
        rrr = args.area_rrr_time
    else:
        rrr = max(10, min(120, args.area_budget // 5))
    slice_ = args.area_slice or max(15, min(300, args.area_budget // 4))
    extend = max(10, min(180, slice_ * 3 // 5))
    return rrr, slice_, extend


def run_area_one(case, in_root, out_root, args, round_no, jobs):
    """curve.py on one benchmark. Returns None on success, the error message otherwise."""
    rrr, slice_, extend = area_action_times(args)
    cmd = [sys.executable, AREA_PY, os.path.join(in_root, case),
           "--out", os.path.join(out_root, case),
           "--budget", str(args.area_budget), "-j", str(jobs),
           "--rrr-time", str(rrr), "--slice", str(slice_), "--extend-slice", str(extend),
           "--abc", ABC_BIN, "--truth-dir", TRUTH_DIR]
    try:
        run_cmd(cmd, f"r{round_no}_area_{case}")
        return None
    except RuntimeError as err:
        return str(err)


def run_area(in_root, out_root, cases, args, round_no):
    """
    area/curve.py once per benchmark. --area-parallel benchmarks run at the same time,
    sharing --workers ABC runs (each gets workers // parallel). A failing benchmark is
    reported, not fatal.
    """
    check_inside(out_root, WORK_DIR)
    os.makedirs(out_root, exist_ok=True)
    todo = [c for c in cases if aig_files(os.path.join(in_root, c))]
    for c in cases:
        if c not in todo:
            print(f"  {c}: no input AIG, skipped", flush=True)
    parallel = max(1, min(args.area_parallel, len(todo) or 1))
    jobs = max(1, args.workers // parallel)
    rrr, slice_, extend = area_action_times(args)
    print(f"  {len(todo)} benchmarks, {parallel} at a time x {jobs} ABC runs each, "
          f"{args.area_budget} s per benchmark (rrr2 {rrr} s, eslim3 slice {slice_} s); "
          f"about {len(todo) * args.area_budget / parallel / 60:.0f} min", flush=True)
    failed = []
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        futures = {c: pool.submit(run_area_one, c, in_root, out_root, args, round_no, jobs)
                   for c in todo}
        for c, fut in futures.items():
            err = fut.result()
            if err:
                print(f"     !! {err}", flush=True)
                failed.append(c)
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
    """Contest score of one benchmark: average over VBS levels of floor(100*VBS/ours)."""
    if not vbs:
        return None
    total = 0
    for level, best in vbs.items():
        ours = [a for l, a in points if l <= level]
        total += int(100 * best / min(ours)) if ours else 0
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


# ---------------------------------------------------------------- main
def default_cases():
    return [c for circuits in TEST_SET.values() for c in circuits]


def main():
    p = argparse.ArgumentParser(description="Run init -> delay -> area -> merge -> package.")
    p.add_argument("--cases", nargs="+", default=default_cases(),
                   help="benchmarks to run (default: the 15 of TEST_SET in gen_initial.py)")
    p.add_argument("--rounds", type=int, default=1, help="delay+area rounds (default 1)")
    p.add_argument("--area-budget", type=int, default=300,
                   help="seconds of area/curve.py per benchmark (default 300)")
    p.add_argument("--area-parallel", type=int, default=4,
                   help="benchmarks optimized by area/curve.py at the same time (default 4, "
                        "each gets workers // 4 ABC runs)")
    p.add_argument("--area-rrr-time", type=int, default=0,
                   help="seconds of one &rrr2 run in curve.py (default: area budget / 5, max 120)")
    p.add_argument("--area-slice", type=int, default=0,
                   help="seconds of one &eslim3 slice in curve.py (default: area budget / 4, max 300)")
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
    est = len(cases) * args.area_budget * args.rounds / max(1, args.area_parallel) / 3600
    print(f"{len(cases)} benchmarks, {args.rounds} round(s); "
          f"area alone needs about {0 if args.skip_area else est:.1f} h", flush=True)
    os.makedirs(WORK_DIR, exist_ok=True)
    t0 = time.time()

    print("\n[collect] initial AIGs from out/", flush=True)
    init_dir = os.path.join(WORK_DIR, "r0_init")
    collect([os.path.join(OUT_DIR, "*", "*", "*.aig")], init_dir, cases, args, "r0_init")
    stages = {"init": init_dir}

    cur = init_dir
    for k in range(1, args.rounds + 1):
        sources = {"in": cur}
        if not args.skip_delay:
            print(f"\n[round {k}] delay", flush=True)
            sources["delay"] = run_delay(cur, os.path.join(WORK_DIR, f"r{k}_delay"), args,
                                         f"r{k}_delay")
        if not args.skip_area:
            print(f"\n[round {k}] area", flush=True)
            area_in = os.path.join(WORK_DIR, f"r{k}_area_in")
            area_out = os.path.join(WORK_DIR, f"r{k}_area")
            split_by_benchmark(sources, area_in, set(cases))
            fresh_dir(area_out)
            failed = run_area(area_in, area_out, cases, args, k)
            if failed:
                print(f"  !! area failed on {failed}; their delay/input points are still kept")
        print(f"\n[round {k}] merge", flush=True)
        patterns = [os.path.join(d, "*.aig") for d in sources.values()]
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
