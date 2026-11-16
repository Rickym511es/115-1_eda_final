#!/usr/bin/env python3
"""Heavy area strategies built on ABC's &deepsyn. Delay is ignored: only the AND count matters.

Strategy "deepsyn" (--strategy deepsyn):
    Run &deepsyn on the input AIG for --time seconds. &deepsyn is ABC's randomized search
    that keeps re-expressing the circuit with lookup tables and converting it back, and
    remembers the smallest AIG it has seen.

Strategy "rebuild" (--strategy rebuild, the default):
    First rebuild the whole AIG from the functions of its outputs with &ttopt (truth tables,
    a decision diagram with a searched variable order, converted back to AND nodes), then run
    &deepsyn on the rebuilt AIG for --time seconds. &ttopt processes the outputs in groups;
    a few group sizes are tried and the smallest rebuilt AIG is kept. The rebuild needs the
    truth tables of all outputs, so it is only attempted for circuits with at most
    --max-inputs inputs.

Either strategy returns the input itself if its own result has more AND nodes.

Outputs, under --out (default area/out), with S the strategy name:

    S/<name>.aig    the final AIG of each input
    S.csv           one row per input

Usage (inside Ubuntu, from the repository root):

    python3 area/heavy.py area/samples --strategy deepsyn --time 60
    python3 area/heavy.py area/samples --strategy rebuild --time 60
"""

import re
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import (apply_script, check_equivalence, find_truth, make_parser, parse_args,
                    run_abc, write_csv)

CSV_FIELDS = ["file", "benchmark", "strategy", "raw_and", "raw_lev", "rebuilt_and",
              "rebuilt_lev", "group", "and", "lev", "seconds", "cec", "note"]
SHAPE_RE = re.compile(r"i/o\s*=\s*(\d+)/\s*(\d+)")


def circuit_shape(abc, src, timeout):
    """Number of inputs and outputs of an AIG."""
    match = SHAPE_RE.search(run_abc(abc, f"read {src}; print_stats", timeout))
    if not match:
        raise RuntimeError(f"could not read the number of inputs/outputs of {src}")
    return int(match.group(1)), int(match.group(2))


def rebuild(src, workdir, args):
    """Rebuild the whole AIG with &ttopt. Returns (path, and, lev, group size) of the best try."""
    inputs, outputs = circuit_shape(args.abc, src, args.timeout)
    if inputs > args.max_inputs:
        raise RuntimeError(f"{inputs} inputs: too many for a truth-table rebuild")
    # &ttopt fails unless the group size divides the number of outputs.
    groups = sorted({1, outputs} | ({2} if outputs % 2 == 0 else set()))
    best = None
    for group in groups:
        dst = workdir / f"rebuilt_{group}.aig"
        script = f"&get; &ttopt -I {inputs} -O {group}; &put"
        try:
            and_count, level, _ = apply_script(args.abc, src, script, dst, args.timeout)
        except (RuntimeError, subprocess.TimeoutExpired):
            continue
        if best is None or and_count < best[1]:
            best = (dst, and_count, level, group)
    if best is None:
        raise RuntimeError("&ttopt failed for every output group size")
    return best


def process_file(src, args):
    """Run the selected strategy on one AIG. Returns its CSV row."""
    benchmark, truth = find_truth(src, args.truth_dir)
    if args.no_cec:
        truth = None
    row = {"file": src.name, "benchmark": benchmark, "strategy": args.strategy, "note": ""}
    start = time.time()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            original = workdir / "original.aig"
            raw_and, raw_lev, _ = apply_script(args.abc, src, "", original, args.timeout)
            row.update(raw_and=raw_and, raw_lev=raw_lev)

            start_point = original
            if args.strategy == "rebuild":
                start_point, rebuilt_and, rebuilt_lev, group = rebuild(original, workdir, args)
                row.update(rebuilt_and=rebuilt_and, rebuilt_lev=rebuilt_lev, group=group)

            result = workdir / "result.aig"
            script = f"&get; &deepsyn -T {args.time} -S {args.seed}; &put"
            and_count, level, _ = apply_script(args.abc, start_point, script, result,
                                               args.time + args.timeout)
            if and_count > raw_and:
                result, and_count, level = original, raw_and, raw_lev
                row["note"] = "kept the input"

            dst = args.out / args.strategy / src.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(result, dst)
        row.update({
            "and": and_count, "lev": level, "seconds": f"{time.time() - start:.1f}",
            "cec": check_equivalence(args.abc, truth, dst, args.timeout),
        })
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as error:
        row.update({"cec": "ERROR", "note": str(error).splitlines()[0][:80]})
    return row


def print_summary(rows, strategy):
    print()
    header = f"{'file':<14}{'raw':>10}"
    if strategy == "rebuild":
        header += f"{'rebuilt':>12}"
    print(header + f"{'result':>19}")
    for row in rows:
        if "and" not in row:
            print(f"{row['file']:<14}  ERROR: {row['note']}")
            continue
        line = f"{row['file']:<14}{str(row['raw_and']) + '/' + str(row['raw_lev']):>10}"
        if strategy == "rebuild":
            line += f"{str(row['rebuilt_and']) + '/' + str(row['rebuilt_lev']):>12}"
        change = 100 * (row["and"] - row["raw_and"]) / row["raw_and"] if row["raw_and"] else 0
        final = f"{row['and']}/{row['lev']} ({change:+.1f}%)"
        if row["cec"] not in ("ok", "skipped"):
            final += " !"
        print(line + f"{final:>19}" + (f"   {row['note']}" if row["note"] else ""))
    print("\ncells are AND-count/levels (change in AND count versus raw); '!' marks a failed check")
    bad = [row for row in rows if row.get("cec") not in ("ok", "skipped")]
    if bad:
        print(f"WARNING: {len(bad)} result(s) failed or could not be verified - see the CSV")


def main():
    parser = make_parser("Long area search with &deepsyn, optionally after rebuilding the "
                         "whole AIG with &ttopt.")
    parser.add_argument("--strategy", choices=("deepsyn", "rebuild"), default="rebuild",
                        help="deepsyn = search from the input AIG; rebuild = rebuild the whole "
                             "AIG with &ttopt first, then search (default: rebuild)")
    parser.add_argument("--time", type=int, default=60,
                        help="seconds of &deepsyn per AIG (default: 60)")
    parser.add_argument("--seed", type=int, default=0,
                        help="random seed for &deepsyn, 0 to 100 (default: 0)")
    parser.add_argument("--max-inputs", type=int, default=16,
                        help="largest number of inputs for which a rebuild is attempted "
                             "(default: 16)")
    args, files = parse_args(parser)

    print(f"strategy {args.strategy}: {len(files)} AIG(s), {args.jobs} in parallel, "
          f"{args.time}s of &deepsyn each, results in {args.out}")
    rows = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for done, row in enumerate(pool.map(lambda f: process_file(f, args), files), 1):
            rows.append(row)
            print(f"  [{done}/{len(files)}] {row['file']}", flush=True)

    csv_path = args.out / f"{args.strategy}.csv"
    write_csv(csv_path, CSV_FIELDS, rows)
    print_summary(rows, args.strategy)
    print(f"\nCSV: {csv_path}")


if __name__ == "__main__":
    main()
