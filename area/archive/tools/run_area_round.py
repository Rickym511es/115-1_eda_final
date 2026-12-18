#!/usr/bin/env python3
"""Prepare verified truth-table starts and run one Area round without loading Delay.

External AIGs are optional for the 15 supported tests. The area stage still uses ABC.

  prepare  prepare one circuit; write <out>/<bench>/screen*, round1/inputs and inputs.csv
  area     run online.py on those inputs into <out>/<bench>/round1/area; write round1/area.json

Run inside WSL from the repository root:
  python3 area/tools/run_area_round.py prepare --bench ex212 --out area/data/redo/area_round
  python3 area/tools/run_area_round.py area --bench ex212 --out area/data/redo/area_round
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
ROOT = V2.parent
sys.path[:0] = [str(V2), str(HERE)]
sys.modules.setdefault("delay_budget", types.ModuleType("delay_budget"))   # area only
import library as lib  # noqa: E402
import run_flow  # noqa: E402

ONLINE = ["--scheduler", "knn", "--k", "5", "--memory", "--overhead", "0", "--root-quota", "0.4",
          "--root-smallest"]


def prepare(bench, out, *, cached=False):
    out = out.resolve()
    case = out / bench
    case.mkdir(parents=True)
    truth = ROOT / "benchmarks/truth" / f"{bench}.truth"
    original = sorted(Path(lib.roots_dir(bench)).glob("*.aig"))
    t0 = time.time()
    with tempfile.TemporaryDirectory() as scratch:   # ABC writes its history to the cwd
        previous = Path.cwd()
        os.chdir(scratch)
        try:
            roots = run_flow.structural_starts(bench, truth, case, original, not cached,
                                               cec=bool(original) or Path(lib.ABC).is_file())
        finally:
            os.chdir(previous)
    run_flow.write_inputs(case / "round1", roots)
    info = {"bench": bench, "originals": len(original), "roots": len(roots),
            "screen_added": len(roots) - len(original), "prepare_seconds": round(time.time() - t0, 1),
            "generator": "truth_study", "screen": "cached" if cached else "live"}
    (case / "prepare.json").write_text(json.dumps(info, indent=2) + "\n")
    print(json.dumps(info), flush=True)


def area(bench, out, deadline, workers):
    marker = out / bench / "prepare.json"
    if not marker.is_file() or json.loads(marker.read_text()).get("generator") != "truth_study":
        raise ValueError(f"{bench}: prepare truth_study inputs in a new output directory first")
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
    ap.add_argument("--deadline", type=int, default=3600)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--screen", choices=("live", "cached"), default="live",
                    help="prepare from the models or recheck the bundled truth_study AIGs")
    args = ap.parse_args()
    out = args.out.resolve()
    if args.stage == "prepare":
        prepare(args.bench, out, cached=args.screen == "cached")
    else:
        area(args.bench, out, args.deadline, args.workers)


if __name__ == "__main__":
    main()
