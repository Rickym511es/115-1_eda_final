"""Shared helpers of curve.py and its tools: running ABC, measuring and checking AIGs."""

import csv
import re
import subprocess
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# Everything the scripts generate lives under area/data (ignored by git).
DATA = REPO / "area" / "v10" / "data"
CURVES = DATA / "curves"     # per benchmark: input/ (the input curve), run*/ (curve.py runs)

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
    """Check an AIG against its truth table.

    Uses "&cec -t" (the second check given in the contest description): same verdict as
    "cec -n", but much faster on large AIGs (ex252: 0.26 s instead of 171 s)."""
    if truth is None:
        return "skipped"
    try:
        output = run_abc(abc, f"read_truth -xf {truth}; st; &get; &cec -t {aig}", timeout)
    except subprocess.TimeoutExpired:
        return "timeout"
    return "ok" if "Networks are equivalent" in output else "FAIL"


def write_csv(path, fields, rows):
    with open(path, "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
