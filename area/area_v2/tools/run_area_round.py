#!/usr/bin/env python3
"""One area round with the structure screen wired in (2026-12-13), on the 15 test circuits.

Area only. The roots are exactly those of tools/run_flow.py (its structural_starts, live screen):
the teammates' inputs plus every verified AIG of the structural_roots/v1 snapshot and of the live
screen (structure_screen.candidates, compile_job) that no input dominates. online.py then runs
with run_flow.py's arguments (version 2b: kNN, k=5, --memory, --overhead 0, --root-quota 0.4,
--root-smallest, 2 workers, seed 1) until every legal tuple has been tried or --deadline seconds
have passed. run_flow.py imports the Delay module at the top; this round never loads it.

  prepare  screen one circuit; write <out>/<bench>/screen*, round1/inputs (links) and inputs.csv
  area     run online.py on those inputs into <out>/<bench>/round1/area; write round1/area.json

Run inside WSL from the repository root:
  python3 area/area_v2/tools/run_area_round.py prepare --bench ex212 --out area/area_v2/data/redo/area_round
  python3 area/area_v2/tools/run_area_round.py area --bench ex212 --out area/area_v2/data/redo/area_round
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import types

HERE = Path(__file__).resolve().parent
V2 = HERE.parent
ROOT = V2.parents[1]
sys.path[:0] = [str(V2), str(HERE)]
sys.modules.setdefault("delay_budget", types.ModuleType("delay_budget"))   # area only
import library as lib  # noqa: E402
import run_flow  # noqa: E402

ONLINE = ["--scheduler", "knn", "--k", "5", "--memory", "--overhead", "0", "--root-quota", "0.4",
          "--root-smallest"]


def prepare(bench, out, methods=run_flow.structure_screen.screen_solver.DEFAULT_METHODS, seconds=60.0):
    case = out / bench
    case.mkdir(parents=True)
    truth = ROOT / "benchmarks/truth" / f"{bench}.truth"
    original = sorted(Path(lib.roots_dir(bench)).glob("*.aig"))
    if not original:
        raise RuntimeError(f"{bench}: no input AIGs in {lib.roots_dir(bench)}")
    t0 = time.time()
    with tempfile.TemporaryDirectory() as scratch:   # ABC writes its history to the cwd
        previous = Path.cwd()
        os.chdir(scratch)
        try:
            roots = run_flow.structural_starts(bench, truth, case, original, True, methods, seconds)
        finally:
            os.chdir(previous)
    inputs = case / "round1/inputs"
    inputs.mkdir(parents=True)
    for index, path in enumerate(roots):
        (inputs / f"root{index:04d}.aig").symlink_to(path)
    run_flow.write_rows(case / "round1/inputs.csv", ("root", "source"),
                        ((f"root{i:04d}.aig", p) for i, p in enumerate(roots)))
    info = {"bench": bench, "originals": len(original), "roots": len(roots),
            "screen_added": len(roots) - len(original), "prepare_seconds": round(time.time() - t0, 1),
            "screen_methods": sorted(methods)}
    (case / "prepare.json").write_text(json.dumps(info, indent=2) + "\n")
    print(json.dumps(info), flush=True)


def area(bench, out, deadline, workers):
    folder = out / bench / "round1"
    cmd = [sys.executable, str(V2 / "online.py"), "--bench", bench,
           "--input-dir", str(folder / "inputs"), "--out", str(folder / "area"), *ONLINE,
           "--deadline", str(deadline), "--workers", str(workers)]
    t0 = time.time()
    subprocess.run(cmd, check=True)
    info = {"bench": bench, "deadline": deadline, "workers": workers,
            "started": time.strftime("%H:%M:%S", time.localtime(t0)),
            "wall_seconds": round(time.time() - t0, 1), "command": cmd}
    (folder / "area.json").write_text(json.dumps(info, indent=2) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["prepare", "area"])
    ap.add_argument("--bench", required=True, choices=sorted(lib.split()))
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--deadline", type=int, default=1800)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--screen-methods", type=run_flow.structure_screen.screen_solver.parse_methods,
                    default=run_flow.structure_screen.screen_solver.DEFAULT_METHODS, metavar="LIST",
                    help="screen v3 methods (prepare; default shannon,davio): none for the original "
                         "screen, all, or a comma list")
    ap.add_argument("--screen-seconds", type=float, default=60.0)
    args = ap.parse_args()
    out = args.out.resolve()
    if args.stage == "prepare":
        prepare(args.bench, out, args.screen_methods, args.screen_seconds)
    else:
        area(args.bench, out, args.deadline, args.workers)


if __name__ == "__main__":
    main()
