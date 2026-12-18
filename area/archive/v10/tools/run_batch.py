#!/usr/bin/env python3
"""Run curve.py on several benchmarks, a few at a time.

Each argument is a folder holding the input curve of one benchmark, for example the
teammates' out/medium/ex200/pareto. The runs share the machine: --parallel benchmarks run
at once, each with --jobs ABC processes. Every run writes to

    area/v10/data/curves/<benchmark>/<name>/     (front/, nodes.csv, actions.csv)
    area/v10/data/curves/<benchmark>/<name>.log  (what curve.py printed)

Usage (inside Ubuntu, from the repository root):

    python3 area/v10/tools/run_batch.py out/medium/*/pareto --name team --budget 1200
"""

import argparse
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AREA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AREA))
from common import CURVES  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("inputs", nargs="+", type=Path, help="one input folder per benchmark")
    parser.add_argument("--name", default="team", help="run name (default: team)")
    parser.add_argument("--budget", type=int, default=1200, help="seconds per benchmark")
    parser.add_argument("--jobs", type=int, default=4, help="ABC processes per benchmark")
    parser.add_argument("--ladder-workers", type=int, default=1)
    parser.add_argument("--parallel", type=int, default=3, help="benchmarks at once")
    parser.add_argument("--timeout", type=int, default=600, help="seconds per ABC call")
    args = parser.parse_args()

    def run(folder):
        folder = folder.resolve()
        bench = re.search(r"ex\d{3}", str(folder)).group(0)
        out = CURVES / bench / args.name
        log = CURVES / bench / f"{args.name}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        command = [sys.executable, str(AREA / "curve.py"), str(folder), "--out", str(out),
                   "--budget", str(args.budget), "-j", str(args.jobs),
                   "--ladder-workers", str(args.ladder_workers),
                   "--timeout", str(args.timeout)]
        begin = time.time()
        print(f"start {bench}", flush=True)
        with open(log, "w") as handle:
            code = subprocess.run(command, stdout=handle, stderr=subprocess.STDOUT).returncode
        print(f"done  {bench} in {(time.time() - begin) / 60:.1f} min, exit {code}", flush=True)
        return bench, code

    with ThreadPoolExecutor(max_workers=args.parallel) as pool:
        results = list(pool.map(run, args.inputs))
    failed = [bench for bench, code in results if code]
    print("all done" + (f", failed: {' '.join(failed)}" if failed else ""))


if __name__ == "__main__":
    main()
