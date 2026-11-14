#!/usr/bin/env python3
"""Greedy area optimization with the four basic operations (balance, rewrite, refactor, resub).

Heuristic 1 (--heuristic 1): greedy descent.
    At every step all four operations are tried on the current AIG. Results are compared by
    AND count first and by levels second. The best candidate is kept if it is better than the
    current AIG in that same sense: fewer AND nodes, or the same number of AND nodes and fewer
    levels. This repeats until no operation improves on the current AIG.

Heuristic 2 (--heuristic 2, the default): greedy descent with random zero-gain moves.
    Run heuristic 1 until it is stuck; that ends one round. Then apply one randomly chosen
    zero-gain operation (rewrite -z, refactor -z or resub -z), which changes the structure
    without adding AND nodes or levels, and run heuristic 1 again. Stop when --patience
    consecutive rounds (default 3) end with the same AND count and levels.

All operations run without -l, so they do not add levels; any result that would nevertheless
be deeper (or, for a zero-gain move, larger) than the current AIG is rejected, so neither the
level nor the AND count ever grows. Remaining ties go to the order in OPERATIONS.

Outputs, under --out (default area/out), with N the heuristic number:

    greedy_hN/<name>.aig    the final AIG of each input
    greedy_hN.csv           one row per input: start, end, rounds, steps, operations chosen
    greedy_hN_trace.csv     one row per step: what each operation would give, what was chosen

Usage (inside Ubuntu, from the repository root):

    python3 area/greedy.py area/samples
    python3 area/greedy.py area/samples --heuristic 1
    python3 area/greedy.py area/samples --seed 7 --patience 5
"""

import random
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import (OPERATIONS, apply_script, check_equivalence, find_truth, make_parser,
                    parse_args, write_csv)

# Zero-gain moves used by heuristic 2 when the greedy descent is stuck.
ZERO_GAIN = {
    "rewrite-z": "rewrite -z",
    "refactor-z": "refactor -z",
    "resub-z": "resub -z",
}

SUMMARY_FIELDS = ["file", "benchmark", "raw_and", "raw_lev", "and", "lev", "rounds", "steps",
                  "stopped_by", "seconds", "cec", "sequence"]
TRACE_FIELDS = (["file", "round", "step", "and_before", "lev_before"]
                + [f"{name}_{what}" for name in OPERATIONS for what in ("and", "lev")]
                + ["chosen", "and_after", "lev_after"])


class Search:
    """The AIG being optimized, plus the record of every step taken on it."""

    def __init__(self, src, workdir, args):
        self.src = src
        self.args = args
        self.workdir = Path(workdir)
        self.current = self.workdir / "current.aig"
        self.and_count, self.level, _ = apply_script(args.abc, src, "", self.current, args.timeout)
        self.round = 1
        self.trace = []
        self.sequence = []

    def state(self):
        return self.and_count, self.level

    def log(self, row, chosen):
        row.update({
            "file": self.src.name, "round": self.round, "step": len(self.trace) + 1,
            "chosen": chosen, "and_after": self.and_count, "lev_after": self.level,
        })
        self.trace.append(row)
        if chosen:
            self.sequence.append(chosen)

    def descend(self):
        """Heuristic 1: keep taking the best of the four operations until none improves."""
        order = list(OPERATIONS)
        while len(self.sequence) < self.args.max_steps:
            row = {"and_before": self.and_count, "lev_before": self.level}
            candidates = {}
            for name, command in OPERATIONS.items():
                result = apply_script(self.args.abc, self.current, command,
                                      self.workdir / f"{name}.aig", self.args.timeout)
                row[f"{name}_and"], row[f"{name}_lev"] = result[0], result[1]
                if result[1] <= self.level:
                    candidates[name] = (result[0], result[1], order.index(name))
            best = min(candidates, key=candidates.get) if candidates else None
            if best is None or candidates[best][:2] >= self.state():
                self.log(row, "")
                return
            (self.workdir / f"{best}.aig").replace(self.current)
            self.and_count, self.level = candidates[best][:2]
            self.log(row, best)

    def perturb(self, rng):
        """One random zero-gain move; kept only if it adds neither AND nodes nor levels."""
        name = rng.choice(list(ZERO_GAIN))
        moved = self.workdir / "moved.aig"
        row = {"and_before": self.and_count, "lev_before": self.level}
        and_count, level, _ = apply_script(self.args.abc, self.current, ZERO_GAIN[name], moved,
                                           self.args.timeout)
        if and_count <= self.and_count and level <= self.level:
            moved.replace(self.current)
            self.and_count, self.level = and_count, level
            self.log(row, name)
        else:
            self.log(row, f"{name}(rejected)")


def process_file(src, args):
    """Optimize one AIG with the selected heuristic. Returns (summary row, trace rows)."""
    benchmark, truth = find_truth(src, args.truth_dir)
    if args.no_cec:
        truth = None
    summary = {"file": src.name, "benchmark": benchmark}
    trace = []
    start = time.time()
    try:
        with tempfile.TemporaryDirectory() as workdir:
            search = Search(src, workdir, args)
            trace = search.trace
            summary.update(raw_and=search.and_count, raw_lev=search.level)
            search.descend()
            stopped_by = "no gain"
            if args.heuristic == 2:
                # A fixed seed per file keeps a run reproducible whatever the job order.
                rng = random.Random(f"{args.seed}:{src.name}")
                same_rounds = 1
                stopped_by = "max rounds"
                while search.round < args.max_rounds:
                    before = search.state()
                    search.round += 1
                    search.perturb(rng)
                    search.descend()
                    same_rounds = same_rounds + 1 if search.state() == before else 1
                    if same_rounds >= args.patience:
                        stopped_by = "patience"
                        break
            if len(search.sequence) >= args.max_steps:
                stopped_by = "max steps"
            dst = args.out / args.name / src.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(search.current, dst)
        summary.update({
            "and": search.and_count, "lev": search.level, "rounds": search.round,
            "steps": len(search.sequence), "stopped_by": stopped_by,
            "seconds": f"{time.time() - start:.1f}",
            "cec": check_equivalence(args.abc, truth, dst, args.timeout),
            "sequence": " ".join(search.sequence),
        })
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as error:
        summary.update({"cec": "ERROR: " + str(error).splitlines()[0][:80]})
    return summary, trace


def print_summary(rows):
    print()
    print(f"{'file':<14}{'raw':>10}{'result':>19}{'rounds':>8}{'steps':>7}   operations chosen")
    for row in rows:
        if "and" not in row:
            print(f"{row['file']:<14}  {row['cec']}")
            continue
        raw = f"{row['raw_and']}/{row['raw_lev']}"
        change = 100 * (row["and"] - row["raw_and"]) / row["raw_and"] if row["raw_and"] else 0
        final = f"{row['and']}/{row['lev']} ({change:+.1f}%)"
        if row["cec"] not in ("ok", "skipped"):
            final += " !"
        counts = Counter(row["sequence"].split())
        chosen = "  ".join(f"{name} x{counts[name]}" for name in list(OPERATIONS) + list(ZERO_GAIN)
                           if counts[name])
        print(f"{row['file']:<14}{raw:>10}{final:>19}{row['rounds']:>8}{row['steps']:>7}   {chosen}")
    print("\ncells are AND-count/levels (change in AND count versus raw); '!' marks a failed check")
    bad = [row for row in rows if row.get("cec") not in ("ok", "skipped")]
    if bad:
        print(f"WARNING: {len(bad)} result(s) failed or could not be verified - see the CSV")
    capped = [row["file"] for row in rows if row.get("stopped_by") in ("max rounds", "max steps")]
    if capped:
        print(f"note: stopped by a safety limit, not by convergence: {', '.join(capped)}")


def main():
    parser = make_parser("Greedy choice among balance, rewrite, refactor and resub.")
    parser.add_argument("--heuristic", type=int, choices=(1, 2), default=2,
                        help="1 = greedy descent only; 2 = also make a random zero-gain move "
                             "whenever the descent is stuck (default: 2)")
    parser.add_argument("--patience", type=int, default=3,
                        help="heuristic 2 stops when this many consecutive rounds end with the "
                             "same result (default: 3)")
    parser.add_argument("--seed", type=int, default=1,
                        help="random seed for heuristic 2 (default: 1)")
    parser.add_argument("--max-rounds", type=int, default=100,
                        help="safety limit on the number of rounds of heuristic 2 (default: 100)")
    parser.add_argument("--max-steps", type=int, default=2000,
                        help="safety limit on the total number of steps (default: 2000)")
    args, files = parse_args(parser)
    args.name = f"greedy_h{args.heuristic}"

    print(f"heuristic {args.heuristic}: {len(files)} AIG(s), {args.jobs} in parallel, "
          f"results in {args.out}")
    summaries, trace = [], []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for done, (summary, steps) in enumerate(pool.map(lambda f: process_file(f, args), files), 1):
            summaries.append(summary)
            trace.extend(steps)
            print(f"  [{done}/{len(files)}] {summary['file']}", flush=True)

    summary_csv = args.out / f"{args.name}.csv"
    trace_csv = args.out / f"{args.name}_trace.csv"
    write_csv(summary_csv, SUMMARY_FIELDS, summaries)
    write_csv(trace_csv, TRACE_FIELDS, trace)
    print_summary(summaries)
    print(f"\nCSV: {summary_csv}\ntrace: {trace_csv}")


if __name__ == "__main__":
    main()
