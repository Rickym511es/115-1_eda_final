"""Shared helpers for the area-optimization scripts: running ABC, measuring and checking AIGs."""

import argparse
import csv
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# The four basic AIG operations, with ABC's default options. Without -l, rewrite, refactor
# and resub refuse any replacement that would add levels, and balance minimizes levels.
OPERATIONS = {
    "balance": "balance",
    "rewrite": "rewrite",
    "refactor": "refactor",
    "resub": "resub",
}

STATS_RE = re.compile(r"and\s*=\s*(\d+)\s+lev\s*=\s*(\d+)")
BENCH_RE = re.compile(r"ex\d{3}")


def run_abc(abc, commands, timeout):
    """Run one ABC batch command string and return everything it printed."""
    # ABC drops an abc.history file in its working directory; keep that out of the repo.
    with tempfile.TemporaryDirectory() as workdir:
        proc = subprocess.run(
            [abc, "-q", commands],
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    return proc.stdout + proc.stderr


def apply_script(abc, src, script, dst, timeout):
    """Read src, apply an ABC script, optionally write dst. Returns (and, lev, seconds)."""
    commands = f"read {src}; strash; "
    if script:
        commands += script + "; "
    commands += "print_stats"
    if dst is not None:
        commands += f"; write_aiger {dst}"
    start = time.time()
    output = run_abc(abc, commands, timeout)
    seconds = time.time() - start
    stats = STATS_RE.findall(output)
    if not stats:
        raise RuntimeError(f"could not read AND/level from ABC output:\n{output.strip()}")
    and_count, level = stats[-1]
    return int(and_count), int(level), seconds


def find_truth(src, truth_dir):
    """Benchmark name taken from the file name, and its truth table if there is one."""
    match = BENCH_RE.search(src.stem)
    benchmark = match.group(0) if match else ""
    truth = truth_dir / f"{benchmark}.truth"
    return benchmark, (truth if benchmark and truth.is_file() else None)


def check_equivalence(abc, truth, aig, timeout):
    """The contest's own check of an AIG against its truth table."""
    if truth is None:
        return "skipped"
    try:
        output = run_abc(abc, f"read_truth -xf {truth}; cec -n {aig}", timeout)
    except subprocess.TimeoutExpired:
        return "timeout"
    return "ok" if "Networks are equivalent" in output else "FAIL"


def collect_inputs(paths, exclude):
    """All .aig files named by paths (files or folders), skipping anything under exclude."""
    files = []
    for path in paths:
        path = path.resolve()
        if path.is_dir():
            files.extend(sorted(path.rglob("*.aig")))
        elif path.is_file():
            files.append(path)
        else:
            sys.exit(f"error: {path} does not exist")
    files = [f for f in files if exclude not in f.parents]
    for path in files:
        if re.search(r"\s", str(path)):
            sys.exit(f"error: ABC cannot handle spaces in paths: {path}")
    if not files:
        sys.exit("error: no .aig files found in the given inputs")
    return files


def make_parser(description):
    """Argument parser with the options every flow shares."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("inputs", nargs="+", type=Path, help="AIG files, or folders containing .aig files")
    parser.add_argument("--out", type=Path, default=REPO / "area" / "out",
                        help="output folder (default: area/out)")
    parser.add_argument("--truth-dir", type=Path, default=REPO / "benchmarks" / "truth",
                        help="folder with exNNN.truth files (default: benchmarks/truth)")
    parser.add_argument("--abc", default="abc", help="ABC executable (default: abc)")
    parser.add_argument("-j", "--jobs", type=int, default=4, help="AIGs processed in parallel (default: 4)")
    parser.add_argument("--timeout", type=int, default=600, help="seconds allowed per ABC call (default: 600)")
    parser.add_argument("--no-cec", action="store_true", help="skip the equivalence checks")
    return parser


def parse_args(parser):
    """Parse the command line and resolve the paths. Returns (args, input files)."""
    args = parser.parse_args()
    if shutil.which(args.abc) is None:
        sys.exit(f"error: cannot find the ABC executable '{args.abc}'")
    args.out = args.out.resolve()
    args.truth_dir = args.truth_dir.resolve()
    files = collect_inputs(args.inputs, args.out)
    args.out.mkdir(parents=True, exist_ok=True)
    return args, files


def write_csv(path, fields, rows):
    with open(path, "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
