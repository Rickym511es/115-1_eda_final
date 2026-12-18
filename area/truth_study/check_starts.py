"""Validate a complete 15-case handoff without rerunning the depth search."""
import argparse
import csv
from hashlib import sha256
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from truth_study.depths import seed
from truth_study.initial import BENCHES, HERE, TABLES
from truth_study.logic import verify
from truth_study.rewrite import decode


def check(folder):
    with (folder / "manifest.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    paths = {r["aig"] for r in rows}
    actual = {p.relative_to(folder).as_posix() for p in folder.rglob("*.aig")}
    if paths != actual or len(paths) != len(rows) or {r["bench"] for r in rows} != set(BENCHES):
        raise ValueError("incomplete handoff, duplicate paths or unexpected AIG files")
    total = front = 0
    for bench in BENCHES:
        lines = (TABLES / f"{bench}.truth").read_bytes().split()
        parent = seed(bench, lines)
        digest = sha256(parent.read_bytes()).hexdigest()
        group = sorted((r for r in rows if r["bench"] == bench), key=lambda r: int(r["L"]))
        depths = [int(r["L"]) for r in group]
        if len(depths) < 6 or len(depths) != len(set(depths)):
            raise ValueError(f"{bench}: missing or duplicate levels")
        minimum = float("inf")
        for row in group:
            a, l = int(row["A"]), int(row["L"])
            rel = f"{bench}/{bench}_L{l}_A{a}.aig"
            if row["aig"] != rel or row["seed"] != parent.name or row["seed_sha256"] != digest:
                raise ValueError(f"unexpected source or name: {rel}")
            data = (folder / rel).read_bytes()
            if sha256(data).hexdigest() != row["sha256"]:
                raise ValueError(f"changed file: {rel}")
            graph, outputs = decode(data)
            if graph.measure(outputs) != (a, l) or verify(data, lines) != (a, l):
                raise ValueError(f"wrong reachable area or depth: {rel}")
            if int(row["pareto"]) != int(a < minimum):
                raise ValueError(f"wrong Pareto flag: {rel}")
            if int(row["bad_rows"]) or int(row["rows"]) != len(lines[0]):
                raise ValueError(f"wrong row counts: {rel}")
            total += len(lines[0])
            front += a < minimum
            minimum = min(minimum, a)
        print(f"{bench}  depths {depths}  OK")
    print(f"{len(rows)} AIGs, {front} Pareto points, {total} input assignments checked")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", nargs="?", type=Path, default=HERE / "starts")
    check(cli.parse_args().folder)
