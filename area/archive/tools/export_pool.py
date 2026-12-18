#!/usr/bin/env python3
"""Copy the kNN training pool into area/pool/, the part of the local data that is committed.

online.py's action-only and kNN schedulers read the pool (--pool, default area/pool):
  snapshots.csv   the training snapshots; the shallowest input row of a circuit gives its L0, A0
  S2.csv, S3.csv  every measured outcome of a library action on a training snapshot
  split.csv       train / validation / test of the 100 circuits (library.split)
The source is the local stage data (data/redo/stages, data/pipeline/split.csv). Absolute paths in
the file and path columns become repository-relative; the AIG files themselves are not copied.

  python3 area/tools/export_pool.py
"""
import csv
from pathlib import Path

HERE = Path(__file__).resolve().parent
AREA = HERE.parent
ROOT = next(p for p in HERE.parents if (p / "benchmarks/truth").is_dir())
STAGES = AREA / "data/redo/stages"
SPLIT = AREA / "data/pipeline/split.csv"
OUT = AREA / "pool"


def relative(path):
    """'/mnt/c/.../115-1_eda_final/area/area_v2/data/x' -> 'area/data/x'."""
    p = path.replace("\\", "/")
    marker = "/" + ROOT.name + "/"
    if marker in p:
        p = p.split(marker, 1)[1]
    return p.replace("area/area_v2/", "area/")


def copy(src, dst, columns=("file", "path")):
    with open(src, newline="") as fh:
        rows = list(csv.DictReader(fh))
        fields = list(rows[0])
    for r in rows:
        for c in columns:
            if r.get(c):
                r[c] = relative(r[c])
    with open(dst, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return len(rows)


def main():
    OUT.mkdir(exist_ok=True)
    for name in ("snapshots.csv", "S2.csv", "S3.csv"):
        print(name, copy(STAGES / name, OUT / name), "rows")
    print("split.csv", copy(SPLIT, OUT / "split.csv"), "rows")


if __name__ == "__main__":
    main()
