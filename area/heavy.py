#!/usr/bin/env python3
"""Heavy area strategies built on ABC's &deepsyn. The search itself ignores delay: only the
AND count matters there.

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

Final step for small circuits (both strategies):
    If the AIG has at most --polish-nodes AND nodes, run &transduction on it. This command
    rewires an existing AIG: for each node it works out which other signals could replace
    its inputs without changing any output, and reconnects it so that nodes become unused.
    It is run with -l, which forbids any change that makes the circuit deeper, so the result
    never has more levels. The result is kept only if it has fewer AND nodes. The step is
    limited to small circuits because its running time grows quickly with size; if it does
    not finish within --polish-time seconds, the AIG is left as it was.

Level-safe mode (--keep-level, both strategies):
    &deepsyn and &ttopt only look at the AND count, so their result can have more levels
    than the input. With --keep-level the final AIG never has more levels than the input:

    1. If the searched AIG is deeper than the input, shorten its long paths with &sopb
       (SOP balancing: the logic on the longest paths is rewritten as a two-level formula and
       rebuilt as a shallow tree, which costs some extra AND nodes). &sopb -R r only
       shortens paths to within r percent of the best depth it can reach, so a larger r
       costs less area. Several values of r are tried and the smallest AIG that is no
       deeper than the input is kept. If even repeated &sopb is not enough, the input
       itself is used.
    2. A short pass of rewrite, refactor and resub follows. In their default mode these
       never add levels; the pass is kept only if it reduces the AND count.

    Results of this mode go to S_level/ and S_level.csv, so they do not overwrite the
    area-only results.

Outputs, under --out (default area/out), with S the strategy name:

    S/<name>.aig    the final AIG of each input
    S.csv           one row per input

Usage (inside Ubuntu, from the repository root):

    python3 area/heavy.py area/samples --strategy deepsyn --time 60
    python3 area/heavy.py area/samples --strategy rebuild --time 60
    python3 area/heavy.py area/samples --strategy rebuild --time 60 --keep-level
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
              "rebuilt_lev", "group", "search_and", "search_lev", "recover", "polish", "and",
              "lev", "seconds", "cec", "note"]
POLISH_SCRIPT = "&get; &transduction -T 7 -l -V 0; &put"
# &sopb relaxation ratios, from the cheapest in area to the strongest in depth.
RECOVER_RATIOS = (40, 30, 20, 15, 10, 5, 0)
RECOVER_REPEATS = 3
CLEANUP_SCRIPT = "rewrite; refactor; resub; rewrite; resub; refactor"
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


def recover_level(src, and_count, level, limit, workdir, args):
    """Bring an AIG back to at most `limit` levels with &sopb.

    Returns (path, and, lev, how) for the smallest AIG found that is within the limit, or
    None if none was found.
    """
    if level <= limit:
        return src, and_count, level, "not needed"
    best = None
    deepest_try = None
    for ratio in RECOVER_RATIOS:
        dst = workdir / f"recover_{ratio}.aig"
        script = f"&get; &sopb -R {ratio}; &put; balance"
        try:
            new_and, new_lev, _ = apply_script(args.abc, src, script, dst, args.timeout)
        except (RuntimeError, subprocess.TimeoutExpired):
            continue
        deepest_try = (dst, new_and, new_lev)
        if new_lev <= limit and (best is None or new_and < best[1]):
            best = (dst, new_and, new_lev, f"sopb -R {ratio}")
    if best is not None or deepest_try is None:
        return best
    # Not shallow enough yet: apply the full-strength &sopb again to its own result.
    current, _, _ = deepest_try
    for repeat in range(2, RECOVER_REPEATS + 2):
        dst = workdir / f"recover_x{repeat}.aig"
        try:
            new_and, new_lev, _ = apply_script(args.abc, current, "&get; &sopb; &put; balance",
                                               dst, args.timeout)
        except (RuntimeError, subprocess.TimeoutExpired):
            return None
        if new_lev <= limit:
            return dst, new_and, new_lev, f"sopb x{repeat}"
        current = dst
    return None


def cleanup(src, and_count, level, limit, workdir, args):
    """Level-preserving rewrite/refactor/resub pass. Returns (path, and, lev)."""
    dst = workdir / "cleaned.aig"
    try:
        new_and, new_lev, _ = apply_script(args.abc, src, CLEANUP_SCRIPT, dst, args.timeout)
    except (RuntimeError, subprocess.TimeoutExpired):
        return src, and_count, level
    if new_and < and_count and new_lev <= limit:
        return dst, new_and, new_lev
    return src, and_count, level


def polish(src, and_count, level, workdir, args):
    """Run level-preserving &transduction on a small AIG.

    Returns (path, and, lev, outcome). The outcome is "skipped" (too large), "timeout",
    "failed", "no gain" or "improved"; only "improved" returns a new AIG.
    """
    if and_count > args.polish_nodes:
        return src, and_count, level, "skipped"
    dst = workdir / "polished.aig"
    try:
        new_and, new_lev, _ = apply_script(args.abc, src, POLISH_SCRIPT, dst, args.polish_time)
    except subprocess.TimeoutExpired:
        return src, and_count, level, "timeout"
    except RuntimeError:
        return src, and_count, level, "failed"
    if new_and < and_count and new_lev <= level:
        return dst, new_and, new_lev, "improved"
    return src, and_count, level, "no gain"


def process_file(src, args):
    """Run the selected strategy on one AIG. Returns its CSV row."""
    benchmark, truth = find_truth(src, args.truth_dir)
    if args.no_cec:
        truth = None
    row = {"file": src.name, "benchmark": benchmark, "strategy": output_name(args), "note": ""}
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
            row.update(search_and=and_count, search_lev=level)

            if args.keep_level:
                recovered = recover_level(result, and_count, level, raw_lev, workdir, args)
                if recovered is None:
                    result, and_count, level = original, raw_and, raw_lev
                    row["recover"] = "failed"
                    row["note"] = "kept the input"
                else:
                    result, and_count, level, row["recover"] = recovered
                result, and_count, level = cleanup(result, and_count, level, raw_lev,
                                                   workdir, args)
            if and_count > raw_and:
                result, and_count, level = original, raw_and, raw_lev
                row["note"] = "kept the input"

            result, and_count, level, row["polish"] = polish(result, and_count, level,
                                                             workdir, args)

            dst = args.out / output_name(args) / src.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(result, dst)
        row.update({
            "and": and_count, "lev": level, "seconds": f"{time.time() - start:.1f}",
            "cec": check_equivalence(args.abc, truth, dst, args.timeout),
        })
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as error:
        row.update({"cec": "ERROR", "note": str(error).splitlines()[0][:80]})
    return row


def output_name(args):
    """Name of the output folder and CSV for the selected options."""
    return args.strategy + ("_level" if args.keep_level else "")


def print_summary(rows, strategy, keep_level):
    print()
    header = f"{'file':<14}{'raw':>10}"
    if strategy == "rebuild":
        header += f"{'rebuilt':>12}"
    header += f"{'search':>12}"
    if keep_level:
        header += f"{'recover':>14}"
    print(header + f"{'polish':>10}{'result':>19}")
    for row in rows:
        if "and" not in row:
            print(f"{row['file']:<14}  ERROR: {row['note']}")
            continue
        line = f"{row['file']:<14}{str(row['raw_and']) + '/' + str(row['raw_lev']):>10}"
        if strategy == "rebuild":
            line += f"{str(row['rebuilt_and']) + '/' + str(row['rebuilt_lev']):>12}"
        line += f"{str(row['search_and']) + '/' + str(row['search_lev']):>12}"
        if keep_level:
            line += f"{row['recover']:>14}"
        line += f"{row['polish']:>10}"
        change = 100 * (row["and"] - row["raw_and"]) / row["raw_and"] if row["raw_and"] else 0
        final = f"{row['and']}/{row['lev']} ({change:+.1f}%)"
        if row["cec"] not in ("ok", "skipped"):
            final += " !"
        print(line + f"{final:>19}" + (f"   {row['note']}" if row["note"] else ""))
    print("\ncells are AND-count/levels (change in AND count versus raw); '!' marks a failed check")
    print("search = after &deepsyn; polish = outcome of the &transduction step")
    if keep_level:
        print("recover = how the AIG was brought back to the input's number of levels")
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
    parser.add_argument("--polish-nodes", type=int, default=500,
                        help="run &transduction at the end only on AIGs with at most this "
                             "many AND nodes; 0 turns the step off (default: 500)")
    parser.add_argument("--polish-time", type=int, default=120,
                        help="seconds allowed for &transduction (default: 120)")
    parser.add_argument("--keep-level", action="store_true",
                        help="guarantee that the result has no more levels than the input")
    args, files = parse_args(parser)

    print(f"strategy {output_name(args)}: {len(files)} AIG(s), {args.jobs} in parallel, "
          f"{args.time}s of &deepsyn each, &transduction up to {args.polish_nodes} ANDs, "
          f"results in {args.out}")
    rows = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for done, row in enumerate(pool.map(lambda f: process_file(f, args), files), 1):
            rows.append(row)
            print(f"  [{done}/{len(files)}] {row['file']}", flush=True)

    csv_path = args.out / f"{output_name(args)}.csv"
    write_csv(csv_path, CSV_FIELDS, rows)
    print_summary(rows, args.strategy, args.keep_level)
    print(f"\nCSV: {csv_path}")


if __name__ == "__main__":
    main()
