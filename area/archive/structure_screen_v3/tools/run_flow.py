#!/usr/bin/env python3
"""Run initial synthesis, structure screening and alternating Area/Delay on the project circuits."""
import argparse
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

V2 = Path(__file__).resolve().parents[1]
ROOT = V2.parent
# The team's Delay module, used unchanged (on main it moved from delay_1126/ to delay/delay_ver1/).
sys.path[:0] = [str(V2), str(ROOT / "delay/delay_ver1")]
import delay_budget
import library as lib
import structure_screen
from structural_inputs import verified_roots


def read_rows(path):
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def write_rows(path, fields, rows):
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(fields)
        writer.writerows(rows)


def measure(truth, path):
    stats = lib.aig_stats(path)
    if not stats or lib.check(truth, path) != "ok":
        raise ValueError(f"{path}: could not measure and verify against {truth}")
    return (*stats[:2], path)


def dominated(point, points):
    return any(l <= point[0] and a <= point[1] for l, a, _ in points)


def descend_observed(job, observe):
    """The team's Delay descent, unchanged; every recipe result also goes to `observe`.
    `descend` looks up `run_recipe` at call time, so the module itself needs no hook."""
    run = delay_budget.run_recipe

    def watched(task):
        result = run(task)
        observe(result)
        return result

    delay_budget.run_recipe = watched
    try:
        return delay_budget.descend(job)
    finally:
        delay_budget.run_recipe = run


def delay_pass(points, truth, work, args):
    work.mkdir()
    recipes = {}
    for row in read_rows(ROOT / "delay/delay_recipes.csv"):
        recipes.setdefault(row["cmd"], "t" + row["trial"])
    moves = [(rid, cmd) for cmd, rid in recipes.items()]
    seeds = delay_budget.pareto(points)
    front = seeds.copy()
    outcomes = []
    delay_budget.init_worker(SimpleNamespace(
        abc=lib.ABC, rc=args.rc, extra_moves=args.extra_moves, extra_max_area=20000,
        steps=args.delay_steps, plateau=2, ls_time=3,
        timeout=300 if max(a for _, a, _ in seeds) > 20000 else 120))
    for index, (level, area, path) in enumerate(seeds):
        successes = 0
        attempts = 0
        with tempfile.TemporaryDirectory() as scratch:
            # Recipes and ABC always see simple paths, independent of the source filename.
            src = Path(scratch) / "seed.aig"
            shutil.copyfile(path, src)

            def observe(result):
                nonlocal front, successes, attempts
                attempts += 1
                if result is None:
                    return
                successes += 1
                rid, (l, a), raw = result
                if dominated((l, a), front):
                    return
                l, a, candidate = measure(truth, Path(raw))
                if dominated((l, a), front):
                    return
                dst = work / f"seed{index}_{rid}_L{l}_A{a}.aig"
                shutil.copyfile(candidate, dst)
                front = delay_budget.pareto([*front, (l, a, dst)])

            descend_observed((str(src), level, area, 10, moves, scratch), observe)
        outcomes.append((level, area, attempts, successes))
        if not successes:
            raise RuntimeError(f"every delay recipe failed for {path}")
    write_rows(work / "recipes.csv", ("seed_L", "seed_A", "attempts", "successful"), outcomes)
    return front


def generate(bench, case):
    # Reuse the team's initial synthesizer and its project-local ABC configuration.
    import team_pipeline
    sys.path.insert(0, str(ROOT / "src"))
    import abc_runner
    import gen_initial
    abc_runner.run_abc = lambda script, timeout=60: team_pipeline.abc(script, timeout or team_pipeline.CAP)
    team_pipeline.ABC = lib.ABC
    team_pipeline.RC = str(Path(lib.ABC).with_name("abc.rc"))
    gen_initial.OUT_DIR = str(case / "initial")
    gen_initial.TRUTH_DIR = str(ROOT / "benchmarks/truth")
    category = lib.split_rows()[bench]["category"]
    results = gen_initial.process_circuit(category, bench)
    gen_initial.save_csv(results, case / "initial/results.csv")
    return sorted((case / "initial" / category / bench / "pareto").glob("*.aig"))


def structural_starts(bench, truth, case, original, live,
                      methods=structure_screen.screen_solver.DEFAULT_METHODS, seconds=60.0):
    """Original inputs plus the verified screen AIGs that no original input dominates. `methods`
    are the screen v3 methods (default shannon, davio and legacy_sub); an empty set gives the original screen."""
    baseline = [measure(truth, p) for p in original]
    extra = verified_roots(V2 / "structural_roots/v1", bench, truth)
    if live:
        screen = case / "screen"
        log = []
        for kind, config, gates, depth, blif in structure_screen.candidates(bench):
            result = structure_screen.compile_job(bench, kind, config, blif, str(screen))
            log.append((kind, config, gates, depth, *result))
        if methods:
            v3, info = structure_screen.extended_candidates(bench, methods, seconds)
            for index, (kind, config, gates, depth, blif) in enumerate(v3):
                result = structure_screen.compile_job(bench, kind, str(index), blif, str(screen))
                log.append((kind, config, gates, depth, *result))
            (case / "screen_v3.json").write_text(json.dumps(info, indent=2) + "\n")
        write_rows(case / "screen.csv", ("kind", "config", "gates", "depth", "L", "A", "cec",
                   "dc3_L", "dc3_A", "dc3_cec", "seconds"), log)
        extra += sorted((screen / bench).glob("*.aig"))
    roots = list(original)
    digests = {lib.aig_hash(p) for p in original}
    for path in map(Path, extra):
        digest = lib.aig_hash(path)
        if digest not in digests and not dominated(measure(truth, path), baseline):
            roots.append(path)
            digests.add(digest)
    return roots


def run_case(bench, output, args):
    case = output / bench
    case.mkdir()
    truth = ROOT / "benchmarks/truth" / (bench + ".truth")
    if args.from_truth:
        initial = generate(bench, case)
        if not initial:
            raise RuntimeError(f"{bench}: initial synthesis produced no verified AIG")
        early = delay_pass([measure(truth, p) for p in initial], truth, case / "first_delay", args)
        original = list(dict.fromkeys(initial + [p for _, _, p in early]))
    else:
        original = sorted(Path(lib.roots_dir(bench)).glob("*.aig"))
    if not original:
        raise RuntimeError(f"{bench}: missing initial handoff")
    roots = structural_starts(bench, truth, case, original, args.screen == "live",
                              args.screen_methods, args.screen_seconds)
    for number in range(1, args.rounds + 1):
        folder = case / f"round{number}"
        inputs = folder / "inputs"
        inputs.mkdir(parents=True)
        for index, path in enumerate(roots):
            (inputs / f"root{index:04d}.aig").symlink_to(path)
        write_rows(folder / "inputs.csv", ("root", "source"), (
            (f"root{i:04d}.aig", p) for i, p in enumerate(roots)))
        area = folder / "area"
        subprocess.run([sys.executable, str(V2 / "online.py"), "--bench", bench,
                        "--input-dir", str(inputs), "--out", str(area), "--scheduler", "knn",
                        "--k", "5", "--memory", "--overhead", "0", "--root-quota", "0.4",
                        "--root-smallest", "--deadline", str(args.area_seconds),
                        "--workers", str(args.workers)], check=True)
        points = []
        for name in ("front.csv", "shallower.csv"):
            if (area / name).exists():
                points.extend((int(r["L"]), int(r["A"]), Path(r["path"]))
                              for r in read_rows(area / name))
        front = delay_pass(points, truth, folder / "delay", args)
        roots = [p.resolve() for _, _, p in front]
        write_rows(folder / "front.csv", ("L", "A", "source"), front)
        print(f"{bench} round {number}: {len(front)} verified tradeoffs", flush=True)
    rows = []
    for depth, area, path in front:
        dst = output / "handoff" / f"{bench}_{depth:03d}.aig"
        shutil.copyfile(path, dst)
        if measure(truth, dst)[:2] != (depth, area):
            raise ValueError(f"{dst}: final AIG metrics differ from the front")
        rows.append((depth, area, str(dst.relative_to(output)), "ok"))
    write_rows(case / "front.csv", ("L", "A", "aig", "cec"), rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bench", nargs="+", choices=sorted(lib.split()), default=lib.bench_set("test"))
    parser.add_argument("--out", required=True, type=Path, help="new run directory")
    parser.add_argument("--from-truth", action="store_true", help="regenerate initial synthesis and first delay")
    parser.add_argument("--screen", choices=("live", "cached"), default="live")
    parser.add_argument("--screen-methods", type=structure_screen.screen_solver.parse_methods,
                        default=structure_screen.screen_solver.DEFAULT_METHODS, metavar="LIST",
                        help="screen v3 methods for the live screen (default shannon,davio,legacy_sub): none "
                             "for the original screen, all, or a comma list of "
                             + ",".join(structure_screen.screen_solver.METHODS))
    parser.add_argument("--screen-seconds", type=float, default=60.0,
                        help="screen v3 time limit per circuit (default 60)")
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--area-seconds", type=int, default=1800)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--delay-steps", type=int, default=5)
    parser.add_argument("--no-extra-moves", dest="extra_moves", action="store_false",
                        help="use only the tuned delay recipes")
    args = parser.parse_args()
    if min(args.rounds, args.workers, args.delay_steps) < 1 or args.area_seconds < 0:
        parser.error("rounds, workers and delay steps must be positive; area seconds must be nonnegative")
    args.rc = str(Path(lib.ABC).with_name("abc.rc"))
    if not Path(args.rc).is_file() or not Path(lib.ABC).is_file():
        parser.error("run in WSL with the pinned ABC binary and its sibling abc.rc")
    output = args.out.resolve()
    if output.exists():
        parser.error(f"choose a new output directory: {output}")
    output.mkdir(parents=True)
    (output / "handoff").mkdir()
    settings = {**vars(args), "screen_methods": sorted(args.screen_methods), "out": str(output), "abc": lib.ABC,
                "abc_sha256": sha256(Path(lib.ABC).read_bytes()).hexdigest()}
    (output / "run.json").write_text(json.dumps(settings, indent=2) + "\n")
    # ABC writes history to its cwd.
    with tempfile.TemporaryDirectory() as scratch:
        previous = Path.cwd()
        try:
            os.chdir(scratch)
            for bench in dict.fromkeys(args.bench):
                run_case(bench, output, args)
        finally:
            os.chdir(previous)


if __name__ == "__main__":
    main()
