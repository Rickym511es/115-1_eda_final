#!/usr/bin/env python3
"""Build initial AIGs for the 15 test cases directly from their truth tables."""
import argparse
import csv
from pathlib import Path
import sys
import time

AREA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AREA))
import library as lib
from truth_study.initial import BENCHES, TABLES, initial_aigs

FIELDS = ("bench", "kind", "config", "L", "A", "verification", "cec", "seconds", "aig")


def generate(bench, truth, dest, *, cached=False, cec=False):
    """Only return files produced and verified in this call. No directory scan."""
    folder = Path(dest) / bench
    folder.mkdir(parents=True, exist_ok=False)
    rows = []
    start = time.monotonic()
    for variant, data, area, depth in initial_aigs(bench, truth, cached):
        path = folder / f"{bench}_{variant}_L{depth}_A{area}.aig"
        path.write_bytes(data)
        status = lib.check(truth, path) if cec else "skip"
        if cec and status != "ok":
            raise ValueError(f"{path}: ABC equivalence check {status}")
        rows.append(dict(bench=bench, kind="truth_study", config=variant,
                         L=depth, A=area, verification="all_rows", cec=status,
                         seconds=round(time.monotonic()-start, 3), aig=str(path)))
        start = time.monotonic()
    return rows


def write_report(file, rows):
    with file.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--bench", nargs="+", choices=BENCHES, default=BENCHES)
    parser.add_argument("--cached", action="store_true", help="recheck the bundled truth_study AIGs")
    parser.add_argument("--cec", action="store_true", help="also check with the configured ABC")
    args = parser.parse_args()
    out = args.out.resolve()
    rows = []
    for bench in dict.fromkeys(args.bench):
        batch = generate(bench, TABLES / f"{bench}.truth", out / "aig",
                         cached=args.cached, cec=args.cec)
        rows.extend(batch)
        print(f"{bench}: {len(batch)} verified initial AIGs", flush=True)
    write_report(out / "results.csv", rows)


if __name__ == "__main__":
    main()
