#!/usr/bin/env python3
"""Depth-bounded area refinement: make an AIG as small as we can without making it deeper.

The result never has more levels than the input AIG (plus --level-slack percent, 0 by
default), and every step is accepted only if it lowers the AND count within that bound.

Phase 1 - choose the structure to start from
    The input AIG competes with a rebuilt one: the whole AIG is rebuilt with &ttopt,
    searched with &deepsyn for --time seconds, brought back to the level bound with &sopb
    and cleaned up with rewrite, refactor and resub. The smaller of the two is the starting
    point. A poorly structured input is replaced here; a good one is
    kept. Use --no-rebuild to skip this phase.

Phase 2 - refine under the level bound, in rounds
    Each round runs three steps on the current AIG:

    a. &rrr2   One pass of resubstitution over the whole AIG: for each node it looks for
               another existing signal that can replace one of the node's inputs, using a
               SAT solver to prove that no output changes, and removes what becomes
               unused. It does not allow any level growth.
    b. &eslim3 SAT-based local improvement, for --slice seconds. It repeatedly picks a
               small connected group of about five nodes, asks a SAT solver for the
               smallest sub-circuit that can replace the group given how the rest of the
               circuit uses it, and substitutes it when it is smaller. It runs in its
               depth-bounded mode: a replacement may not push the AIG beyond the depth
               bound. It also tries to shorten the AIG down to --depth-target percent of
               the input's levels when that costs no area.
    c. &transduction -l, only for AIGs of at most --polish-nodes AND nodes.

    The rounds stop after --rounds rounds or when a whole round brings no improvement.

Outputs, under --out (default area/out):

    refine/<name>.aig   the final AIG of each input
    refine.csv          one row per input, with the size after every step

Usage (inside Ubuntu, from the repository root):

    python3 area/refine.py area/samples_best -j 10
    python3 area/refine.py area/samples --rounds 3 --slice 600 -j 10
"""

import math
import re
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import (apply_script, check_equivalence, find_truth, make_parser, parse_args,
                    run_abc, write_csv)

CSV_FIELDS = ["file", "benchmark", "raw_and", "raw_lev", "level_limit", "start", "start_and",
              "start_lev", "and", "lev", "seconds", "cec", "steps", "note"]
SHAPE_RE = re.compile(r"i/o\s*=\s*(\d+)/\s*(\d+)")
POLISH_SCRIPT = "&get; &transduction -T 7 -l -V 0; &put"
# &sopb relaxation ratios, from the cheapest in area to the strongest in depth.
RECOVER_RATIOS = (40, 30, 20, 15, 10, 5, 0)
RECOVER_REPEATS = 3
CLEANUP_SCRIPT = "rewrite; refactor; resub; rewrite; resub; refactor"


def rebuild(src, workdir, args):
    """Rebuild the whole AIG with &ttopt. Returns the path of the smallest rebuilt AIG."""
    match = SHAPE_RE.search(run_abc(args.abc, f"read {src}; print_stats", args.timeout))
    if not match:
        raise RuntimeError(f"could not read the number of inputs/outputs of {src}")
    inputs, outputs = int(match.group(1)), int(match.group(2))
    if inputs > args.max_inputs:
        raise RuntimeError(f"{inputs} inputs: too many for a truth-table rebuild")
    best = None
    # &ttopt fails unless the group size divides the number of outputs.
    for group in sorted({1, outputs} | ({2} if outputs % 2 == 0 else set())):
        dst = workdir / f"rebuilt_{group}.aig"
        script = f"&get; &ttopt -I {inputs} -O {group}; &put"
        try:
            and_count, _, _ = apply_script(args.abc, src, script, dst, args.timeout)
        except (RuntimeError, subprocess.TimeoutExpired):
            continue
        if best is None or and_count < best[1]:
            best = (dst, and_count)
    if best is None:
        raise RuntimeError("&ttopt failed for every output group size")
    return best[0]


def recover_level(src, and_count, level, limit, workdir, args):
    """Bring an AIG back to at most `limit` levels with &sopb.

    &sopb rewrites the logic on the longest paths as a two-level formula and rebuilds it as
    a shallow tree, at the cost of extra AND nodes. With -R r it only shortens paths to
    within r percent of the best depth it can reach, so a larger r costs less area. Returns
    (path, and, lev) of the smallest AIG found within the limit, or None.
    """
    if level <= limit:
        return src, and_count, level
    best = None
    last = None
    for ratio in RECOVER_RATIOS:
        dst = workdir / f"recover_{ratio}.aig"
        script = f"&get; &sopb -R {ratio}; &put; balance"
        try:
            new_and, new_lev, _ = apply_script(args.abc, src, script, dst, args.timeout)
        except (RuntimeError, subprocess.TimeoutExpired):
            continue
        last = dst
        if new_lev <= limit and (best is None or new_and < best[1]):
            best = (dst, new_and, new_lev)
    if best is not None or last is None:
        return best
    # Not shallow enough yet: apply the full-strength &sopb again to its own result.
    for repeat in range(RECOVER_REPEATS):
        dst = workdir / f"recover_again{repeat}.aig"
        try:
            new_and, new_lev, _ = apply_script(args.abc, last, "&get; &sopb; &put; balance",
                                               dst, args.timeout)
        except (RuntimeError, subprocess.TimeoutExpired):
            return None
        if new_lev <= limit:
            return dst, new_and, new_lev
        last = dst
    return None


class State:
    """The current best AIG of one input, and the record of what was tried on it."""

    def __init__(self, path, and_count, level, limit, workdir, args):
        self.path, self.and_count, self.level = path, and_count, level
        self.limit, self.workdir, self.args = limit, workdir, args
        self.steps = []
        self.counter = 0

    def try_script(self, name, script, timeout):
        """Apply an ABC script; keep the result if it is smaller and within the level limit."""
        self.counter += 1
        dst = self.workdir / f"step{self.counter}.aig"
        try:
            and_count, level, _ = apply_script(self.args.abc, self.path, script, dst, timeout)
        except subprocess.TimeoutExpired:
            self.steps.append(f"{name} timeout")
            return False
        except RuntimeError:
            self.steps.append(f"{name} failed")
            return False
        better = (and_count, level) < (self.and_count, self.level)
        if better and level <= self.limit:
            self.path, self.and_count, self.level = dst, and_count, level
            self.steps.append(f"{name} {and_count}/{level}")
            return True
        self.steps.append(f"{name} no gain")
        return False


def restructured_start(original, raw_and, raw_lev, limit, workdir, args):
    """Phase 1. Returns (path, and, lev) of the rebuilt AIG, or None if it is not usable."""
    try:
        rebuilt = rebuild(original, workdir, args)
        searched = workdir / "searched.aig"
        script = f"&get; &deepsyn -T {args.time} -S {args.seed}; &put"
        and_count, level, _ = apply_script(args.abc, rebuilt, script, searched,
                                           args.time + args.timeout)
    except (RuntimeError, subprocess.TimeoutExpired):
        return None
    recovered = recover_level(searched, and_count, level, limit, workdir, args)
    if recovered is None:
        return None
    path, and_count, level = recovered
    # rewrite, refactor and resub never add levels in their default mode.
    cleaned = workdir / "cleaned.aig"
    try:
        new_and, new_lev, _ = apply_script(args.abc, path, CLEANUP_SCRIPT, cleaned, args.timeout)
        if new_and < and_count and new_lev <= limit:
            path, and_count, level = cleaned, new_and, new_lev
    except (RuntimeError, subprocess.TimeoutExpired):
        pass
    if and_count < raw_and and level <= limit:
        return path, and_count, level
    return None


def slim_script(state, raw_lev, round_number, args):
    """The &eslim3 command for one round.

    &eslim3 -L is a percentage of the levels of the AIG it is given. It is set so that the
    depth it aims for stays at --depth-target percent of the original input in every round.
    """
    target = math.ceil(raw_lev * args.depth_target / 100)
    percent = min(100, math.ceil(100 * target / max(state.level, 1)))
    return (f"&get; &eslim3 -T {args.slice} -L {percent} -N {args.seed + round_number} -V 0; "
            f"&put")


def process_file(src, args):
    """Run both phases on one AIG. Returns its CSV row."""
    benchmark, truth = find_truth(src, args.truth_dir)
    if args.no_cec:
        truth = None
    row = {"file": src.name, "benchmark": benchmark, "note": ""}
    start = time.time()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            original = workdir / "original.aig"
            raw_and, raw_lev, _ = apply_script(args.abc, src, "", original, args.timeout)
            limit = raw_lev + raw_lev * args.level_slack // 100
            row.update(raw_and=raw_and, raw_lev=raw_lev, level_limit=limit)

            state = State(original, raw_and, raw_lev, limit, workdir, args)
            row["start"] = "input"
            if not args.no_rebuild:
                rebuilt = restructured_start(original, raw_and, raw_lev, limit, workdir, args)
                if rebuilt is not None:
                    state.path, state.and_count, state.level = rebuilt
                    row["start"] = "rebuilt"
            row.update(start_and=state.and_count, start_lev=state.level)
            state.steps.append(f"start {state.and_count}/{state.level}")

            for round_number in range(1, args.rounds + 1):
                gained = state.try_script("rrr2", f"&get; &rrr2 -T {args.rrr_time}; &put",
                                          args.rrr_time + args.timeout)
                gained |= state.try_script("eslim3",
                                           slim_script(state, raw_lev, round_number, args),
                                           args.slice + args.timeout)
                if state.and_count <= args.polish_nodes:
                    gained |= state.try_script("transduction", POLISH_SCRIPT, args.polish_time)
                if not gained:
                    break
            state.try_script("rrr2", f"&get; &rrr2 -T {args.rrr_time}; &put",
                             args.rrr_time + args.timeout)

            dst = args.out / "refine" / src.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(state.path, dst)
        row.update({
            "and": state.and_count, "lev": state.level,
            "seconds": f"{time.time() - start:.0f}", "steps": " -> ".join(state.steps),
            "cec": check_equivalence(args.abc, truth, dst, args.timeout),
        })
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as error:
        row.update({"cec": "ERROR", "note": str(error).splitlines()[0][:80]})
    return row


def print_summary(rows):
    print()
    print(f"{'file':<14}{'raw':>10}{'start':>20}{'result':>19}{'time':>8}")
    for row in rows:
        if "and" not in row:
            print(f"{row['file']:<14}  ERROR: {row['note']}")
            continue
        raw = f"{row['raw_and']}/{row['raw_lev']}"
        begin = f"{row['start_and']}/{row['start_lev']} ({row['start']})"
        change = 100 * (row["and"] - row["raw_and"]) / row["raw_and"] if row["raw_and"] else 0
        final = f"{row['and']}/{row['lev']} ({change:+.1f}%)"
        if row["cec"] not in ("ok", "skipped"):
            final += " !"
        print(f"{row['file']:<14}{raw:>10}{begin:>20}{final:>19}{row['seconds'] + 's':>8}")
    print("\ncells are AND-count/levels (change in AND count versus raw); '!' marks a failed check")
    print("start = the AIG the refinement started from: the input, or the rebuilt AIG")
    bad = [row for row in rows if row.get("cec") not in ("ok", "skipped")]
    if bad:
        print(f"WARNING: {len(bad)} result(s) failed or could not be verified - see the CSV")


def main():
    parser = make_parser("Depth-bounded area refinement with &rrr2 and &eslim3, optionally "
                         "starting from a rebuilt AIG.")
    parser.add_argument("--rounds", type=int, default=3,
                        help="refinement rounds at most (default: 3)")
    parser.add_argument("--slice", type=int, default=600,
                        help="seconds of &eslim3 per round (default: 600)")
    parser.add_argument("--rrr-time", type=int, default=120,
                        help="seconds allowed for one &rrr2 pass (default: 120)")
    parser.add_argument("--depth-target", type=int, default=80,
                        help="percent of the input's levels that &eslim3 aims for when it "
                             "costs no area (default: 80)")
    parser.add_argument("--level-slack", type=int, default=0,
                        help="percent by which the result may be deeper than the input "
                             "(default: 0)")
    parser.add_argument("--no-rebuild", action="store_true",
                        help="skip phase 1 and always start from the input AIG")
    parser.add_argument("--time", type=int, default=60,
                        help="seconds of &deepsyn on the rebuilt AIG in phase 1 (default: 60)")
    parser.add_argument("--seed", type=int, default=0, help="random seed (default: 0)")
    parser.add_argument("--max-inputs", type=int, default=16,
                        help="largest number of inputs for which a rebuild is attempted "
                             "(default: 16)")
    parser.add_argument("--polish-nodes", type=int, default=500,
                        help="run &transduction only on AIGs with at most this many AND "
                             "nodes; 0 turns the step off (default: 500)")
    parser.add_argument("--polish-time", type=int, default=120,
                        help="seconds allowed for &transduction (default: 120)")
    args, files = parse_args(parser)

    print(f"refine: {len(files)} AIG(s), {args.jobs} in parallel, up to {args.rounds} "
          f"round(s) of {args.slice}s, results in {args.out}", flush=True)
    rows = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for done, row in enumerate(pool.map(lambda f: process_file(f, args), files), 1):
            rows.append(row)
            print(f"  [{done}/{len(files)}] {row['file']}", flush=True)

    csv_path = args.out / "refine.csv"
    write_csv(csv_path, CSV_FIELDS, rows)
    print_summary(rows)
    print(f"\nCSV: {csv_path}")


if __name__ == "__main__":
    main()
