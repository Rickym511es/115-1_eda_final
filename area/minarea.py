#!/usr/bin/env python3
"""Area-only minimization: make an AIG as small as we can, whatever happens to its depth.

Levels are not limited at all here; a step is accepted whenever it lowers the AND count
(or keeps it and lowers the levels). Compare refine.py, which never goes deeper than the
input.

Phase 1 - choose the structure to start from
    Candidates, the smallest of which is kept:
    - the input AIG;
    - a rebuilt AIG: the whole AIG is rebuilt from its output functions with &ttopt (best
      of a few output group sizes) and searched with &deepsyn -t for --time seconds;
    - any AIG of the same name found in the --also-start folders, for example the results
      of refine.py, so that this strategy can continue from an earlier one.

Phase 2 - shrink without a depth limit, in rounds
    Each round runs these steps on the current AIG:

    a. &rrr2 -M -1 -Y 1   Resubstitution with a SAT solver, repeated with random choices
                          for --rrr-time seconds: for each node it looks for existing
                          signals that can replace its inputs without changing any output,
                          and removes what becomes unused. -M -1 lifts the limit on level
                          growth, which lets it use signals from anywhere in the circuit.
    b. &eslim3 -D 0       SAT-based local improvement for --slice seconds: picks small
                          connected groups of nodes and replaces each by the smallest
                          equivalent sub-circuit a SAT solver can find. -D 0 is its area
                          mode, without a depth bound.
    c. &transduction -T 8 For AIGs of at most --polish-nodes AND nodes: the strongest
                          transduction script, without -l, so it may add levels.
    d. &transtoch         For AIGs of at most --tiny-nodes AND nodes: transduction
                          repeated with random parameters and restarts.

    The rounds stop after --rounds rounds or when a whole round brings no improvement.
    A final balance lowers the levels where it costs no AND node.

Outputs, under --out (default area/out):

    minarea/<name>.aig   the final AIG of each input
    minarea.csv          one row per input, with the size after every step

Usage (inside Ubuntu, from the repository root):

    python3 area/minarea.py area/samples_best -j 10
    python3 area/minarea.py area/samples_best --also-start area/out_best/refine -j 10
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

CSV_FIELDS = ["file", "benchmark", "raw_and", "raw_lev", "start", "start_and", "start_lev",
              "and", "lev", "seconds", "cec", "steps", "note"]
SHAPE_RE = re.compile(r"i/o\s*=\s*(\d+)/\s*(\d+)")


class State:
    """The current best AIG of one input, and the record of what was tried on it."""

    def __init__(self, path, and_count, level, workdir, args):
        self.path, self.and_count, self.level = path, and_count, level
        self.workdir, self.args = workdir, args
        self.steps = []
        self.counter = 0

    def try_script(self, name, script, timeout):
        """Apply an ABC script; keep the result if it has fewer ANDs (or equal and shallower)."""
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
        if (and_count, level) < (self.and_count, self.level):
            self.path, self.and_count, self.level = dst, and_count, level
            self.steps.append(f"{name} {and_count}/{level}")
            return True
        self.steps.append(f"{name} no gain")
        return False


def rebuilt_start(src, workdir, args):
    """Rebuild the whole AIG with &ttopt, then search it with &deepsyn.

    Returns (path, and, lev), or None if the circuit has too many inputs or &ttopt fails.
    """
    match = SHAPE_RE.search(run_abc(args.abc, f"read {src}; print_stats", args.timeout))
    if not match:
        return None
    inputs, outputs = int(match.group(1)), int(match.group(2))
    if inputs > args.max_inputs:
        return None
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
        return None
    searched = workdir / "searched.aig"
    script = f"&get; &deepsyn -t -T {args.time} -S {args.seed}; &put"
    try:
        and_count, level, _ = apply_script(args.abc, best[0], script, searched,
                                           args.time + args.timeout)
    except (RuntimeError, subprocess.TimeoutExpired):
        return None
    return searched, and_count, level


def choose_start(src, original, raw_and, raw_lev, workdir, args):
    """Phase 1. Returns (label, path, and, lev) of the smallest candidate."""
    candidates = [("input", original, raw_and, raw_lev)]
    if not args.no_rebuild:
        rebuilt = rebuilt_start(original, workdir, args)
        if rebuilt is not None:
            candidates.append(("rebuilt",) + rebuilt)
    for folder in args.also_start:
        other = folder / src.name
        if not other.is_file():
            continue
        copy = workdir / f"start_{folder.name}.aig"
        try:
            and_count, level, _ = apply_script(args.abc, other, "", copy, args.timeout)
        except (RuntimeError, subprocess.TimeoutExpired):
            continue
        candidates.append((folder.name, copy, and_count, level))
    return min(candidates, key=lambda c: (c[2], c[3]))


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
            row.update(raw_and=raw_and, raw_lev=raw_lev)

            label, path, and_count, level = choose_start(src, original, raw_and, raw_lev,
                                                         workdir, args)
            state = State(path, and_count, level, workdir, args)
            row.update(start=label, start_and=and_count, start_lev=level)
            state.steps.append(f"start({label}) {and_count}/{level}")

            for round_number in range(1, args.rounds + 1):
                seed = args.seed + round_number
                gained = state.try_script(
                    "rrr2", f"&get; &rrr2 -M -1 -Y 1 -R {seed} -T {args.rrr_time}; &put",
                    args.rrr_time + args.timeout)
                gained |= state.try_script(
                    "eslim3", f"&get; &eslim3 -D 0 -T {args.slice} -N {seed} -V 0; &put",
                    args.slice + args.timeout)
                if state.and_count <= args.polish_nodes:
                    gained |= state.try_script("transduction",
                                               "&get; &transduction -T 8 -V 0; &put",
                                               args.polish_time)
                if state.and_count <= args.tiny_nodes:
                    gained |= state.try_script("transtoch",
                                               f"&get; &transtoch -R {seed} -V 0; &put",
                                               args.polish_time)
                if not gained:
                    break
            state.try_script("balance", "balance", args.timeout)

            dst = args.out / "minarea" / src.name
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
    print(f"{'file':<14}{'raw':>10}{'start':>22}{'result':>19}{'time':>8}")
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
        print(f"{row['file']:<14}{raw:>10}{begin:>22}{final:>19}{row['seconds'] + 's':>8}")
    print("\ncells are AND-count/levels (change in AND count versus raw); '!' marks a failed check")
    print("start = the AIG phase 2 started from: the input, the rebuilt AIG, or an --also-start one")
    bad = [row for row in rows if row.get("cec") not in ("ok", "skipped")]
    if bad:
        print(f"WARNING: {len(bad)} result(s) failed or could not be verified - see the CSV")


def main():
    parser = make_parser("Area-only minimization with &rrr2 and &eslim3, without any depth "
                         "limit.")
    parser.add_argument("--rounds", type=int, default=3,
                        help="rounds at most (default: 3)")
    parser.add_argument("--slice", type=int, default=450,
                        help="seconds of &eslim3 per round (default: 450)")
    parser.add_argument("--rrr-time", type=int, default=150,
                        help="seconds of &rrr2 per round (default: 150)")
    parser.add_argument("--also-start", type=Path, nargs="*", default=[],
                        help="folders with earlier results to consider as starting points")
    parser.add_argument("--no-rebuild", action="store_true",
                        help="do not consider a rebuilt AIG as a starting point")
    parser.add_argument("--time", type=int, default=60,
                        help="seconds of &deepsyn on the rebuilt AIG (default: 60)")
    parser.add_argument("--seed", type=int, default=0, help="random seed (default: 0)")
    parser.add_argument("--max-inputs", type=int, default=16,
                        help="largest number of inputs for which a rebuild is attempted "
                             "(default: 16)")
    parser.add_argument("--polish-nodes", type=int, default=500,
                        help="run &transduction on AIGs with at most this many AND nodes "
                             "(default: 500)")
    parser.add_argument("--tiny-nodes", type=int, default=100,
                        help="run &transtoch on AIGs with at most this many AND nodes "
                             "(default: 100)")
    parser.add_argument("--polish-time", type=int, default=300,
                        help="seconds allowed for &transduction and &transtoch (default: 300)")
    args, files = parse_args(parser)
    args.also_start = [folder.resolve() for folder in args.also_start]

    print(f"minarea: {len(files)} AIG(s), {args.jobs} in parallel, up to {args.rounds} "
          f"round(s) of {args.rrr_time}s + {args.slice}s, results in {args.out}", flush=True)
    rows = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for done, row in enumerate(pool.map(lambda f: process_file(f, args), files), 1):
            rows.append(row)
            print(f"  [{done}/{len(files)}] {row['file']}", flush=True)

    csv_path = args.out / "minarea.csv"
    write_csv(csv_path, CSV_FIELDS, rows)
    print_summary(rows)
    print(f"\nCSV: {csv_path}")


if __name__ == "__main__":
    main()
