"""Small serial ABC comparison on the 15 given AIG cases. Run under Linux/WSL."""
import argparse
import csv
import hashlib
import os
from pathlib import Path
import re
import resource
import shutil
import subprocess
import tempfile
import time


ROOT = Path(__file__).resolve().parents[3]
GIVEN = ROOT / "area/data/github_in"
TRUTH = ROOT / "benchmarks/truth"
STATS = re.compile(r"and\s*=\s*(\d+).*?lev\s*=\s*(\d+)")


def header(path):
    with path.open("rb") as stream:
        magic, _, inputs, latches, outputs, ands, *_ = stream.readline().split()
    assert magic == b"aig" and int(latches) == 0
    return int(inputs), int(outputs), int(ands)


def run(abc, script, cwd, timeout):
    started = time.monotonic()
    try:
        process = subprocess.run([abc, "-s", "-c", script], cwd=cwd, capture_output=True,
                                 text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return "", "timeout", round(time.monotonic() - started, 3)
    log = re.sub(r"\x1b\[[0-9;]*m", "", process.stdout + process.stderr)
    status = "error" if process.returncode or re.search(r"(?im)^\s*(error[:!]|unknown command)", log) else "ok"
    return log, status, round(time.monotonic() - started, 3)


def probe(args, report, scratch, bench):
    sources = list((GIVEN / bench).glob("*.aig"))
    def rank(path):
        return header(path)[2], int(path.stem.split("_")[-1]), path.name
    source = min(sources, key=rank)
    inputs, outputs, area = header(source)
    depth = rank(source)[1]
    methods = {
        "global_sop_fx": "&put; collapse; sop; fx; strash; dc2; &get",
        "global_ttopt": f"&ttopt -I {inputs} -O {outputs} -X 2; &st",
        "lut6_control": "&if -a -K 6; &mfs; &st; &dc2",
        "lut6_fx": "&if -a -K 6; &mfs; &fx; &st; &dc2",
    }
    shutil.copyfile(source, scratch / "start.aig")
    shutil.copyfile(TRUTH / (bench + ".truth"), scratch / "spec.truth")
    for name, script in methods.items():
        dst = scratch / "trial.aig"
        dst.unlink(missing_ok=True)
        full = f"&r start.aig; &ps; {script}; &ps; &w trial.aig"
        log, status, seconds = run(args.abc, full, scratch, args.seconds)
        (args.out / f"{bench}_{name}.log").write_text(log if log else status)
        points = [tuple(map(int, p)) for p in STATS.findall(log)]
        after, level, cec, saved = "", "", "", ""
        if status == "ok" and (len(points) < 2 or not dst.exists()):
            status = "missing_result"
        if status == "ok":
            if points[0] != (area, depth):
                raise ValueError(f"{source}: expected {(area, depth)}, got {points[0]}")
            after, level = points[-1]
            assert header(dst)[2] == after
            log, verdict, _ = run(args.abc, "read_truth -xf spec.truth; st; &get; &cec -t trial.aig",
                                  scratch, args.cec_seconds)
            cec = ("pass" if "Networks are equivalent" in log and verdict == "ok"
                   else verdict if verdict != "ok" else "unverified")
            if cec == "pass" and all(a > after or l > level for a, l, _ in map(rank, sources)):
                saved = f"{bench}_{name}_L{level}_A{after}.aig"
                shutil.copyfile(dst, args.out / saved)
        report.writerow([bench, source.name, area, depth, name, script, status, after, level, seconds, cec, saved])
    print(bench, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--abc", default="/opt/abc-ff1075f9/abc")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=4)
    parser.add_argument("--cec-seconds", type=int, default=8)
    args = parser.parse_args()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    os.nice(19)
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    sha = hashlib.sha256()
    with open(args.abc, "rb") as binary:
        for chunk in iter(lambda: binary.read(2**20), b""):
            sha.update(chunk)
    (args.out / "build.txt").write_text(f"{args.abc}\nSHA-256 {sha.hexdigest()}\nsynthesis {args.seconds}s; CEC {args.cec_seconds}s\n")
    with (args.out / "results.csv").open("w", newline="") as f, tempfile.TemporaryDirectory(dir=args.out) as tmp:
        report = csv.writer(f)
        report.writerow("bench,start,start_A,start_L,method,script,status,A,L,synth_seconds,cec,pareto_file".split(","))
        for folder in sorted(GIVEN.glob("ex*")):
            if folder.is_dir():
                probe(args, report, Path(tmp), folder.name)
                f.flush()


if __name__ == "__main__":
    main()
