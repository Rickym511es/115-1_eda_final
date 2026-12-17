#!/usr/bin/env python3
"""Make a stand-in input curve for one benchmark, until the teammates' curves arrive.

The teammates will hand over several AIGs per benchmark, made in different ways and at
different depths. Two ways to imitate that:

--from-truth BENCH (default way)
    Build the AIG from the truth table in several ways (generators), clean each up with a
    few common ABC scripts (optimizers), and make a delay-oriented version of each with
    &sopb. From every generator family the versions that no other version of the same
    family beats are kept, so the set holds several different structures, some of which
    are beaten by other families. These stand for the teammates' AIGs only; they are not
    part of the area strategy.

--from-aig AIG
    Delay-oriented variants (SOP/DSD balancing) of one AIG, non-dominated ones kept. All
    points then share one structure (this is how the first trial curve was made).

Outputs, under --out (default area/v10/data/curves/<benchmark>/input):

    <benchmark>_<recipe>.aig   the kept AIGs
    recipes.csv                every version made: recipe, size, family, kept, check

Usage (inside Ubuntu, from the repository root):

    python3 area/v10/tools/make_curve.py --from-truth ex204
    python3 area/v10/tools/make_curve.py --from-aig AIG --out DIR
"""

import argparse
import math
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # common.py is in area/

from common import (CURVES, REPO, STATS_RE, apply_script, check_equivalence, find_truth,
                    run_abc, write_csv)

# --from-aig: delay-oriented variants of one AIG
VARIANTS = {
    "input": "",
    "balance": "balance",
    "b_d": "&get; &b -d; &put",
    "sopb40": "&get; &sopb -R 40; &put; balance",
    "sopb20": "&get; &sopb -R 20; &put; balance",
    "sopb10": "&get; &sopb -R 10; &put; balance",
    "sopb0": "&get; &sopb; &put; balance",
    "sopb0x2": "&get; &sopb; &put; balance; &get; &sopb; &put; balance",
    "dsdb": "&get; &dsdb; &put; balance",
    "dsdb_sopb": "&get; &dsdb; &put; balance; &get; &sopb; &put; balance",
}

# --from-truth: generators x optimizers x delay versions
GENERATORS = {
    "fx": "collapse; sop; fx; strash",
    "satclp": "satclp; sop; fx; strash",
    "bdd": "collapse; strash",
    "dsd": "collapse; dsd; strash",
    "tt1": "strash; &get; &ttopt -I {inputs} -O 1; &put",
    "ttmid": "strash; &get; &ttopt -I {inputs} -O {mid}; &put",
    "ttall": "strash; &get; &ttopt -I {inputs} -O {outputs}; &put",
}
OPTIMIZERS = {
    "raw": "",
    "resyn2": ("balance; rewrite; refactor; balance; rewrite; rewrite -z; balance; "
               "refactor -z; rewrite -z; balance"),
    "dc2": "&get; &dc2; &put",
    "deepsyn": "&get; &deepsyn -T {deepsyn_time}; &put",
}
DELAYS = {"": "", "+sopb": "&get; &sopb; &put; balance"}
SHAPE_RE = re.compile(r"i/o\s*=\s*(\d+)/\s*(\d+)")
FIELDS = ["recipe", "family", "script", "and", "lev", "kept", "cec"]


def pareto(versions):
    return [v for v in versions
            if not any(w["and"] <= v["and"] and w["lev"] <= v["lev"]
                       and (w["and"], w["lev"]) != (v["and"], v["lev"]) for w in versions)]


def from_aig(src, out, args):
    versions = []
    for name, script in VARIANTS.items():
        dst = out / f"{args.benchmark}_{name}.aig"
        try:
            and_count, level, _ = apply_script(args.abc, src, script, dst, args.timeout)
        except (RuntimeError, subprocess.TimeoutExpired):
            continue
        versions.append({"recipe": name, "family": "variants", "script": script,
                         "and": and_count, "lev": level, "path": dst})
    return versions


def build_one(job, truth, out, args):
    name, family, script = job
    dst = out / f"{args.benchmark}_{name}.aig"
    commands = f"read_truth -xf {truth}; {script}; print_stats; write_aiger {dst}"
    try:
        stats = STATS_RE.findall(run_abc(args.abc, commands, args.timeout))
    except subprocess.TimeoutExpired:
        return None
    if not stats or not dst.is_file():
        return None
    return {"recipe": name, "family": family, "script": script, "and": int(stats[-1][0]),
            "lev": int(stats[-1][1]), "path": dst}


def from_truth(truth, out, args):
    shape = SHAPE_RE.search(run_abc(args.abc, f"read_truth -xf {truth}; strash; print_stats",
                                    args.timeout))
    inputs, outputs = int(shape.group(1)), int(shape.group(2))
    divisors = [d for d in range(2, outputs) if outputs % d == 0]
    mid = min(divisors, key=lambda d: abs(d - math.sqrt(outputs))) if divisors else None
    jobs = []
    for gen, gen_script in GENERATORS.items():
        if "{mid}" in gen_script and mid is None:
            continue
        for opt, opt_script in OPTIMIZERS.items():
            for delay, delay_script in DELAYS.items():
                parts = [gen_script, opt_script, delay_script]
                script = "; ".join(p for p in parts if p).format(
                    inputs=inputs, outputs=outputs, mid=mid, deepsyn_time=args.deepsyn_time)
                jobs.append((f"{gen}_{opt}{delay}", gen, script))
    with ThreadPoolExecutor(args.jobs) as pool:
        versions = [v for v in pool.map(lambda j: build_one(j, truth, out, args), jobs) if v]
    return versions


def main():
    parser = argparse.ArgumentParser(description="Make a stand-in input curve for one "
                                     "benchmark.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--from-truth", metavar="BENCH", help="benchmark name, e.g. ex204")
    source.add_argument("--from-aig", type=Path, metavar="AIG", help="one AIG to vary")
    parser.add_argument("--out", type=Path, help="output folder "
                        "(default: area/v10/data/curves/<benchmark>/input)")
    parser.add_argument("--truth-dir", type=Path, default=REPO / "benchmarks" / "truth")
    parser.add_argument("--abc", default="abc")
    parser.add_argument("-j", "--jobs", type=int, default=8)
    parser.add_argument("--deepsyn-time", type=int, default=30,
                        help="seconds of &deepsyn in the deepsyn optimizer (default: 30)")
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args()

    truth_dir = args.truth_dir.resolve()
    if args.from_aig:
        src = args.from_aig.resolve()
        args.benchmark, truth = find_truth(src, truth_dir)
    else:
        args.benchmark = args.from_truth
        truth = truth_dir / f"{args.benchmark}.truth"
    out = (args.out or CURVES / args.benchmark / "input").resolve()
    out.mkdir(parents=True, exist_ok=True)

    versions = from_aig(src, out, args) if args.from_aig else from_truth(truth, out, args)

    # Keep, from every family, the versions not beaten by another of the same family.
    kept = []
    for family in sorted({v["family"] for v in versions}):
        unique = {}
        for v in versions:
            if v["family"] == family:
                unique.setdefault((v["and"], v["lev"]), v)
        kept += pareto(list(unique.values()))
    rows = []
    for v in versions:
        v["kept"] = "yes" if v in kept else "no"
        if v["kept"] == "no":
            v["path"].unlink(missing_ok=True)
            v["cec"] = ""
        else:
            v["cec"] = check_equivalence(args.abc, truth, v["path"], args.timeout)
        rows.append({key: v[key] for key in FIELDS})
    write_csv(out / "recipes.csv", FIELDS, rows)

    front = pareto(kept)
    for v in sorted(kept, key=lambda v: (v["lev"], v["and"])):
        mark = "front" if v in front else ""
        print(f"{v['recipe']:<22} {v['and']:>6}/{v['lev']:<4} {v['cec']:<4} {mark}")
    print(f"\n{len(kept)} AIG(s) kept out of {len(versions)}, {len(front)} on the overall "
          f"front, in {out}")


if __name__ == "__main__":
    main()
