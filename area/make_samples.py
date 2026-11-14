#!/usr/bin/env python3
"""Generate stand-in input AIGs to try the area flow on, until the teammates' AIGs arrive.

One AIG per benchmark is produced with plain ABC commands. It only imitates "an AIG handed
to us"; it is not part of the area-optimization strategy itself.

Usage (inside Ubuntu, from the repository root):

    python3 area/make_samples.py                 # a small default set
    python3 area/make_samples.py ex200 ex243     # chosen benchmarks
"""

import argparse
import subprocess
import sys
from pathlib import Path

from common import REPO, STATS_RE, run_abc

# ABC commands that turn the truth table into an AIG: build BDDs, convert them to
# sum-of-products, extract shared divisors, then convert to an AIG. No balancing here,
# because delay is not this part of the project's job.
RECIPE = "collapse; sop; fx; strash"
DEFAULT_BENCHMARKS = ["ex265", "ex232", "ex243"]


def main():
    parser = argparse.ArgumentParser(description="Generate stand-in input AIGs from the truth tables.")
    parser.add_argument("benchmarks", nargs="*", default=DEFAULT_BENCHMARKS,
                        help=f"benchmark names (default: {' '.join(DEFAULT_BENCHMARKS)})")
    parser.add_argument("--out", type=Path, default=REPO / "area" / "samples",
                        help="output folder (default: area/samples)")
    parser.add_argument("--truth-dir", type=Path, default=REPO / "benchmarks" / "truth")
    parser.add_argument("--abc", default="abc")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()

    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    for benchmark in args.benchmarks:
        truth = args.truth_dir.resolve() / f"{benchmark}.truth"
        if not truth.is_file():
            sys.exit(f"error: {truth} does not exist")
        dst = out / f"{benchmark}.aig"
        commands = f"read_truth -xf {truth}; {RECIPE}; print_stats; write_aiger {dst}"
        try:
            stats = STATS_RE.findall(run_abc(args.abc, commands, args.timeout))
        except subprocess.TimeoutExpired:
            stats = []
        if stats and dst.is_file():
            print(f"{dst.name:<14} and = {stats[-1][0]:>6}  lev = {stats[-1][1]:>3}")
        else:
            print(f"{dst.name:<14} FAILED")


if __name__ == "__main__":
    main()
