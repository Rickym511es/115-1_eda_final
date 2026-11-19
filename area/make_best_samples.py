#!/usr/bin/env python3
"""Generate the best stand-in input AIGs we can from the truth tables.

make_samples.py produces a deliberately plain AIG per benchmark. This script plays a
stronger teammate: for each benchmark it builds the AIG in several ways, searches from the
most promising ones, and keeps the smallest result (AND count first, levels second). The
plain samples in area/samples are not touched.

Stages, per benchmark:

    1. build    Build the AIG from the truth table in several ways and keep the --keep
                smallest: sum-of-products with shared divisors extracted (collapse or
                satclp, then sop; fx), and &ttopt with every output group size that
                divides the number of outputs.
    2. search   &deepsyn for --search-time seconds from each kept AIG; keep the smallest.
    3. rewire   &rewire for --rewire-time seconds (adds redundant connections to a node so
                that other connections or nodes become removable), then &deepsyn again for
                --second-time seconds with another seed. The pair is repeated --rounds
                times.
    4. polish   For AIGs of at most --polish-nodes AND nodes: &transduction with -l, which
                rewires without adding levels.
    5. balance  balance, which never adds AND nodes and can only reduce levels.

A stage after the first search is kept only if it makes the AIG smaller. Every result is
checked against its truth table.

Outputs, under --out (default area/samples_best):

    <benchmark>.aig   the AIG
    recipes.csv       for each AIG: its size, the ABC commands that produced it, and the
                      size after each stage

The recorded commands give the same kind of AIG but not the identical one when run again,
because &deepsyn and &rewire stop on a time limit.

Usage (inside Ubuntu, from the repository root):

    python3 area/make_best_samples.py                 # the benchmarks in area/samples
    python3 area/make_best_samples.py ex200 ex243     # chosen benchmarks
"""

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import REPO, STATS_RE, apply_script, check_equivalence, run_abc, write_csv

CSV_FIELDS = ["benchmark", "inputs", "outputs", "and", "lev", "cec", "commands", "stages"]
SHAPE_RE = re.compile(r"i/o\s*=\s*(\d+)/\s*(\d+)")
POLISH_SCRIPT = "&get; &transduction -T 7 -l -V 0; &put"


def build_recipes(inputs, outputs):
    """ABC command strings that turn the truth table into an AIG."""
    recipes = ["collapse; sop; fx; strash", "satclp; sop; fx; strash"]
    for group in range(1, outputs + 1):
        # &ttopt fails unless the group size divides the number of outputs.
        if outputs % group == 0:
            recipes.append(f"strash; &get; &ttopt -I {inputs} -O {group} -X 200; &put")
    return recipes


def build(benchmark, truth, workdir, args):
    """Stage 1. Returns (inputs, outputs, [candidate, ...]) with the smallest candidates.

    A candidate is a dict with the keys path, and, lev, commands (list) and stages (list).
    """
    shape = SHAPE_RE.search(run_abc(args.abc, f"read_truth -xf {truth}; strash; print_stats",
                                    args.timeout))
    if not shape:
        raise RuntimeError(f"could not read the number of inputs/outputs of {truth}")
    inputs, outputs = int(shape.group(1)), int(shape.group(2))
    candidates = []
    for index, recipe in enumerate(build_recipes(inputs, outputs)):
        dst = workdir / f"{benchmark}_build{index}.aig"
        commands = f"read_truth -xf {truth}; {recipe}; print_stats; write_aiger {dst}"
        try:
            stats = STATS_RE.findall(run_abc(args.abc, commands, args.timeout))
        except subprocess.TimeoutExpired:
            continue
        if not stats or not dst.is_file():
            continue
        and_count, level = int(stats[-1][0]), int(stats[-1][1])
        candidates.append({"path": dst, "and": and_count, "lev": level,
                           "commands": [recipe], "stages": [f"build {and_count}/{level}"]})
    if not candidates:
        raise RuntimeError(f"no way of building {benchmark} worked")
    candidates.sort(key=lambda c: (c["and"], c["lev"]))
    return inputs, outputs, candidates[:args.keep]


def step(candidate, name, script, dst, timeout, args, always=False):
    """Apply one ABC script to a candidate, in place.

    The result replaces the candidate if it is smaller (fewer ANDs, or the same number of
    ANDs and fewer levels), or unconditionally with always=True.
    """
    try:
        and_count, level, _ = apply_script(args.abc, candidate["path"], script, dst, timeout)
    except (RuntimeError, subprocess.TimeoutExpired):
        candidate["stages"].append(f"{name} failed")
        return
    if always or (and_count, level) < (candidate["and"], candidate["lev"]):
        candidate.update(path=dst, **{"and": and_count, "lev": level})
        candidate["commands"].append(script)
        candidate["stages"].append(f"{name} {and_count}/{level}")
    else:
        candidate["stages"].append(f"{name} no gain")


def search(job, args):
    """Stage 2 for one candidate."""
    benchmark, index, candidate, workdir = job
    step(candidate, "search", f"&get; &deepsyn -T {args.search_time} -S 0; &put",
         workdir / f"{benchmark}_search{index}.aig", args.search_time + args.timeout, args,
         always=True)
    return benchmark, candidate


def refine(job, args):
    """Stages 3 to 5 for the best candidate of one benchmark, then the check."""
    benchmark, candidate, truth, workdir = job
    for round_number in range(1, args.rounds + 1):
        step(candidate, "rewire",
             f"&get; &rewire -T {args.rewire_time} -S {round_number} -V 0; &put",
             workdir / f"{benchmark}_rewire{round_number}.aig",
             args.rewire_time + args.timeout, args)
        step(candidate, "search again",
             f"&get; &deepsyn -T {args.second_time} -S {round_number}; &put",
             workdir / f"{benchmark}_search_again{round_number}.aig",
             args.second_time + args.timeout, args)
    if candidate["and"] <= args.polish_nodes:
        step(candidate, "polish", POLISH_SCRIPT, workdir / f"{benchmark}_polish.aig",
             args.timeout, args)
    step(candidate, "balance", "balance", workdir / f"{benchmark}_balance.aig",
         args.timeout, args)

    dst = args.out / f"{benchmark}.aig"
    shutil.copyfile(candidate["path"], dst)
    candidate["cec"] = check_equivalence(args.abc, truth, dst, args.timeout)
    return benchmark, candidate


def main():
    parser = argparse.ArgumentParser(
        description="Generate the best stand-in input AIGs we can from the truth tables.")
    parser.add_argument("benchmarks", nargs="*",
                        help="benchmark names (default: those present in area/samples)")
    parser.add_argument("--out", type=Path, default=REPO / "area" / "samples_best",
                        help="output folder (default: area/samples_best)")
    parser.add_argument("--truth-dir", type=Path, default=REPO / "benchmarks" / "truth")
    parser.add_argument("--abc", default="abc")
    parser.add_argument("-j", "--jobs", type=int, default=15,
                        help="ABC runs in parallel (default: 15)")
    parser.add_argument("--timeout", type=int, default=600,
                        help="seconds allowed per ABC call besides its own time limit "
                             "(default: 600)")
    parser.add_argument("--keep", type=int, default=3,
                        help="built AIGs to search from, per benchmark (default: 3)")
    parser.add_argument("--search-time", type=int, default=300,
                        help="seconds of &deepsyn per kept AIG (default: 300)")
    parser.add_argument("--rewire-time", type=int, default=120,
                        help="seconds of &rewire (default: 120)")
    parser.add_argument("--second-time", type=int, default=120,
                        help="seconds of the second &deepsyn (default: 120)")
    parser.add_argument("--rounds", type=int, default=2,
                        help="times the rewire + second search pair is repeated "
                             "(default: 2)")
    parser.add_argument("--polish-nodes", type=int, default=500,
                        help="run &transduction only on AIGs with at most this many AND "
                             "nodes (default: 500)")
    args = parser.parse_args()
    args.out = args.out.resolve()
    args.truth_dir = args.truth_dir.resolve()

    benchmarks = args.benchmarks or sorted(
        path.stem for path in (REPO / "area" / "samples").glob("ex*.aig"))
    if not benchmarks:
        sys.exit("error: no benchmarks given and area/samples is empty")
    truths = {}
    for benchmark in benchmarks:
        truths[benchmark] = args.truth_dir / f"{benchmark}.truth"
        if not truths[benchmark].is_file():
            sys.exit(f"error: {truths[benchmark]} does not exist")
    args.out.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(args.jobs) as pool:
        workdir = Path(tmp)

        print(f"1. build: {len(benchmarks)} benchmark(s)", flush=True)
        built = dict(zip(benchmarks, pool.map(
            lambda b: build(b, truths[b], workdir, args), benchmarks)))

        jobs = [(b, i, c, workdir) for b in benchmarks for i, c in enumerate(built[b][2])]
        print(f"2. search: {len(jobs)} run(s) of {args.search_time}s", flush=True)
        best = {}
        for benchmark, candidate in pool.map(lambda j: search(j, args), jobs):
            current = best.get(benchmark)
            if current is None or (candidate["and"], candidate["lev"]) < (current["and"],
                                                                          current["lev"]):
                best[benchmark] = candidate

        print("3-5. rewire, search again, polish, balance", flush=True)
        jobs = [(b, best[b], truths[b], workdir) for b in benchmarks]
        results = dict(pool.map(lambda j: refine(j, args), jobs))

    rows = []
    print()
    for benchmark in benchmarks:
        candidate = results[benchmark]
        inputs, outputs, _ = built[benchmark]
        truth_name = truths[benchmark].name
        commands = f"read_truth -xf {truth_name}; " + "; ".join(candidate["commands"])
        rows.append({"benchmark": benchmark, "inputs": inputs, "outputs": outputs,
                     "and": candidate["and"], "lev": candidate["lev"],
                     "cec": candidate["cec"], "commands": commands,
                     "stages": " -> ".join(candidate["stages"])})
        mark = "" if candidate["cec"] == "ok" else f"   CHECK: {candidate['cec']}"
        print(f"{benchmark}.aig   and = {candidate['and']:>6}  lev = {candidate['lev']:>3}{mark}")
        print(f"    {' -> '.join(candidate['stages'])}")
    csv_path = args.out / "recipes.csv"
    write_csv(csv_path, CSV_FIELDS, rows)
    print(f"\nrecipes: {csv_path}")
    if any(row["cec"] != "ok" for row in rows):
        print("WARNING: some AIGs failed the check against their truth table")


if __name__ == "__main__":
    main()
