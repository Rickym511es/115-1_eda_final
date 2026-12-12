#!/usr/bin/env python3
"""Prepare a separate snapshot of CEC-verified arithmetic starting AIGs."""
import argparse
import csv
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from arithmetic_roots import AdderTree, matching_models

V2 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V2))
import library as lib

FIELDS = ("bench", "set", "inputs", "outputs", "status", "model", "L", "A",
          "truth_sha256", "aig_sha256", "aig")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def parse_truth(data):
    outputs = data.splitlines()
    size = len(outputs[0]) if outputs else 0
    if size < 2 or size & (size - 1):
        raise ValueError("expected a power-of-two row length for at least one input")
    if any(len(row) != size or row.strip(b"01") for row in outputs):
        raise ValueError("expected equal-width binary output rows")
    return size.bit_length() - 1, outputs


def compile_candidate(work, model, width, truth, abc):
    network = AdderTree(width)
    outputs = network.product(model)
    network.write_blif(work / "candidate.blif", outputs)
    (work / "candidate.truth").write_bytes(truth)
    # ABC sees local filenames, even when the supplied project path contains spaces.
    script = ("read_blif candidate.blif; strash; write_aiger candidate.aig; "
              "&r candidate.aig; &ps; read_truth -xf candidate.truth; st; &get; "
              "&cec -t candidate.aig")
    run = subprocess.run([abc, "-s", "-q", script], cwd=work, capture_output=True,
                         text=True, timeout=120)
    log = run.stdout + run.stderr
    stats = lib.stats_from_output(log)
    if run.returncode or not stats or "Networks are equivalent" not in log:
        raise RuntimeError(f"ABC could not verify {model}: {log[-1500:]}")
    depth, area, inputs, output_count = stats
    if inputs != width or output_count != len(outputs):
        raise ValueError(f"{model}: ABC read unexpected input/output counts")
    return work / "candidate.aig", depth, area


def prepare(snapshot, split, abc):
    cases = lib.split_rows()
    truth_dir = Path(lib.REPO) / "benchmarks/truth"
    with (snapshot / "manifest.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for bench, info in sorted(cases.items()):
            if split != "all" and info["set"] != split:
                continue
            truth = (truth_dir / f"{bench}.truth").read_bytes()
            width, outputs = parse_truth(truth)
            base = dict(bench=bench, set=info["set"], inputs=width, outputs=len(outputs),
                        truth_sha256=sha256(truth))
            matches = matching_models(outputs)
            if not matches:
                writer.writerow(dict(base, status="no_match"))
            for model in matches:
                with tempfile.TemporaryDirectory() as scratch:
                    aig, depth, area = compile_candidate(Path(scratch), model, width, truth, abc)
                    name = Path(bench) / f"{model}_L{depth}_A{area}.aig"
                    (snapshot / bench).mkdir(exist_ok=True)
                    shutil.copyfile(aig, snapshot / name)
                    writer.writerow(dict(base, status="cec_ok", model=model, L=depth, A=area,
                                         aig_sha256=sha256(aig.read_bytes()), aig=name.as_posix()))
                    print(f"{bench} {model}: {depth} levels, {area} ANDs, CEC OK", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="new standalone snapshot directory")
    parser.add_argument("--set", default="all", choices=["train", "validation", "test", "all"])
    parser.add_argument("--abc", default=lib.ABC, help="ABC executable (defaults to $ABC or the project build)")
    args = parser.parse_args()
    dest = args.out.resolve()
    if dest.exists():
        parser.error(f"snapshot already exists: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as scratch:
        staged = Path(scratch) / "snapshot"
        staged.mkdir()
        prepare(staged, args.set, args.abc)
        staged.rename(dest)
    print(f"Manifest: {dest / 'manifest.csv'}")


if __name__ == "__main__":
    main()
