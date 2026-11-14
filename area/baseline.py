#!/usr/bin/env python3
"""Baseline: each of the four basic ABC operations applied exactly once to every input AIG.

For every input AIG, balance, rewrite, refactor and resub are each run once, always starting
from the original input, so the columns show what a single operation can do on its own.
Each result is written as an AIG, measured, and checked against the truth table.

Area is the number of AND nodes ("and"), delay is the number of levels ("lev").

Usage (inside Ubuntu, from the repository root):

    python3 area/baseline.py area/samples
    python3 area/baseline.py path/to/ex243_v1.aig path/to/more_aigs/ -j 8

The benchmark is taken from the file name (it must contain "ex2NN", e.g. ex243_v1.aig) so that
the matching truth table in benchmarks/truth can be used for the equivalence check.
"""

import subprocess
from concurrent.futures import ThreadPoolExecutor

from common import (OPERATIONS, apply_script, check_equivalence, find_truth, make_parser,
                    parse_args, write_csv)

CSV_FIELDS = ["file", "benchmark", "stage", "and", "lev", "seconds", "cec"]


def process_file(src, args):
    """Run every operation once on one AIG. Returns one result row per stage."""
    benchmark, truth = find_truth(src, args.truth_dir)
    if args.no_cec:
        truth = None
    rows = []

    def record(stage, and_count, level, seconds, aig):
        rows.append({
            "file": src.name, "benchmark": benchmark, "stage": stage,
            "and": and_count, "lev": level, "seconds": f"{seconds:.1f}",
            "cec": check_equivalence(args.abc, truth, aig, args.timeout),
        })

    try:
        # raw: also verifies that the AIG we were handed is itself correct.
        and_count, level, seconds = apply_script(args.abc, src, "", None, args.timeout)
        record("raw", and_count, level, seconds, src)
        for name, command in OPERATIONS.items():
            folder = args.out / "baseline" / name
            folder.mkdir(parents=True, exist_ok=True)
            dst = folder / src.name
            and_count, level, seconds = apply_script(args.abc, src, command, dst, args.timeout)
            record(name, and_count, level, seconds, dst)
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as error:
        rows.append({
            "file": src.name, "benchmark": benchmark, "stage": "ERROR",
            "and": "", "lev": "", "seconds": "", "cec": str(error).splitlines()[0][:80],
        })
    return rows


def print_summary(rows):
    stages = ["raw"] + list(OPERATIONS)
    print()
    print(f"{'file':<20}" + "".join(f"{stage:>19}" for stage in stages))
    by_file = {}
    for row in rows:
        by_file.setdefault(row["file"], {})[row["stage"]] = row
    for name, result in by_file.items():
        if "ERROR" in result:
            print(f"{name:<20}  ERROR: {result['ERROR']['cec']}")
            continue
        raw_and = result["raw"]["and"]
        line = f"{name:<20}"
        for stage in stages:
            row = result[stage]
            cell = f"{row['and']}/{row['lev']}"
            if stage != "raw" and raw_and:
                cell += f" ({100 * (row['and'] - raw_and) / raw_and:+.0f}%)"
            if row["cec"] not in ("ok", "skipped"):
                cell += " !"
            line += f"{cell:>19}"
        print(line)
    print("\ncells are AND-count/levels (change in AND count versus raw); '!' marks a failed check")
    bad = [row for row in rows if row["cec"] not in ("ok", "skipped") or row["stage"] == "ERROR"]
    if bad:
        print(f"WARNING: {len(bad)} result(s) failed or could not be verified - see the CSV")


def main():
    parser = make_parser("Apply each of balance, rewrite, refactor and resub once to every input AIG.")
    args, files = parse_args(parser)

    print(f"{len(files)} AIG(s), {args.jobs} in parallel, results in {args.out}")
    rows = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for done, file_rows in enumerate(pool.map(lambda f: process_file(f, args), files), 1):
            rows.extend(file_rows)
            print(f"  [{done}/{len(files)}] {file_rows[0]['file']}", flush=True)

    csv_path = args.out / "baseline.csv"
    write_csv(csv_path, CSV_FIELDS, rows)
    print_summary(rows)
    print(f"\nCSV: {csv_path}")


if __name__ == "__main__":
    main()
