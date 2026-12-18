"""First-round input line of the 15 test circuits: the structural multi-depth starts of
truth_study/starts united with the teammates' input AIG curve (v2b's inputs before any screen),
one AIG per depth.

  build  read both sources, keep for every depth L that a source reaches the AIG with the fewest
         ANDs at that depth, and write starts/<bench>/<bench>_L<L>_A<A>.aig plus
         starts/manifest.csv. A point is kept even when a shallower point has fewer ANDs: the
         search starts from every depth the sources cover.
  check  re-read starts/: names, SHA-256, AND count and depth, every row of the truth table,
         and that the folder holds exactly the smallest AIG of every depth of the sources

Sources, both in git:
  truth  truth_study/starts/<bench>/*.aig, every row of truth_study/starts/manifest.csv
  team   out/<size>/<bench>/pareto/*.aig, the teammates' independent input curve
A point is measured as online.py's archive sees it: the AND count and AND depth of the AIG body.
The symbol table and comment are dropped, so every kept file is one plain binary AIGER body.
Equal points (same L and A) keep the structural start. Every source file is simulated on all rows
of its truth table before it is considered. Only the Python standard library is needed.

  python3 area/build_starts.py build     # rewrites area/starts
  python3 area/build_starts.py check     # only reads
"""
import argparse
import csv
from hashlib import sha256
from pathlib import Path
import shutil
import sys

AREA = Path(__file__).resolve().parent
REPO = AREA.parent
sys.path.insert(0, str(AREA))

from truth_study.initial import BENCHES, TABLES  # noqa: E402
from truth_study.logic import verify  # noqa: E402

OUT = AREA / "starts"
TRUTH_STARTS = AREA / "truth_study" / "starts"
SOURCES = ("truth", "team")
FIELDS = ("bench", "L", "A", "source", "origin", "rows", "bad_rows", "aig", "sha256")
ATTRIBUTES = "*/*.aig binary\nmanifest.csv text eol=lf\n"     # no end-of-line conversion of AIGs


def body(data):
    """The header, outputs and AND section of a combinational binary AIGER file."""
    end = data.index(b"\n") + 1
    head = data[:end].split()
    if head[0] != b"aig" or len(head) < 6 or any(int(x) for x in (head[3], *head[6:])):
        raise ValueError("expected a combinational binary AIGER file")
    for _ in range(int(head[4])):
        end = data.index(b"\n", end) + 1
    for _ in range(2 * int(head[5])):
        while data[end] & 0x80:
            end += 1
        end += 1
    return data[:end]


def per_depth(points):
    """The smallest point of every depth, by depth; for equal (L, A) the first one listed."""
    best = {}
    for p in sorted(points, key=lambda p: (p["L"], p["A"], p["rank"])):
        best.setdefault(p["L"], p)
    return [best[l] for l in sorted(best)]


def team_folder(bench):
    found = [REPO / "out" / size / bench / "pareto" for size in ("small", "medium", "large")]
    found = [f for f in found if f.is_dir()]
    if len(found) != 1:
        raise ValueError(f"{bench}: expected one out/<size>/{bench}/pareto folder")
    return found[0]


def candidates(bench):
    lines = (TABLES / f"{bench}.truth").read_bytes().split()
    with (TRUTH_STARTS / "manifest.csv").open(encoding="utf-8", newline="") as stream:
        truth = sorted((TRUTH_STARTS / r["aig"] for r in csv.DictReader(stream) if r["bench"] == bench))
    team = sorted(team_folder(bench).glob("*.aig"))
    if not truth or not team:
        raise ValueError(f"{bench}: a source is empty")
    seen, points = set(), []
    for rank, (source, path) in enumerate([("truth", p) for p in truth] + [("team", p) for p in team]):
        data = body(path.read_bytes())
        A, L = verify(data, lines)                       # raises on any wrong row
        digest = sha256(data).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        points.append({"source": source, "origin": path.relative_to(REPO).as_posix(), "data": data,
                       "A": A, "L": L, "rank": rank, "sha256": digest, "rows": len(lines[0])})
    return points


def describe(points):
    return " ".join(f"{p['A']}/{p['L']}" + ("" if p["source"] == "truth" else "*") for p in points)


def build():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    (OUT / ".gitattributes").write_text(ATTRIBUTES, encoding="utf-8", newline="\n")
    rows = []
    for bench in BENCHES:
        points = candidates(bench)
        kept = per_depth(points)
        (OUT / bench).mkdir()
        for p in kept:
            rel = f"{bench}/{bench}_L{p['L']}_A{p['A']}.aig"
            (OUT / rel).write_bytes(p["data"])
            rows.append((bench, p["L"], p["A"], p["source"], p["origin"], p["rows"], 0, rel, p["sha256"]))
        counts = {s: sum(p["source"] == s for p in points) for s in SOURCES}
        print(f"{bench}: {counts['truth']} truth + {counts['team']} team -> {len(kept)} points  "
              f"{describe(kept)}", flush=True)
    with (OUT / "manifest.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows(rows)
    print(f"{len(rows)} AIGs written to {OUT}  (A/L, * = from the teammates' curve)")


def check(folder):
    with (folder / "manifest.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    paths = {r["aig"] for r in rows}
    actual = {p.relative_to(folder).as_posix() for p in folder.rglob("*.aig")}
    if paths != actual or len(paths) != len(rows) or {r["bench"] for r in rows} != set(BENCHES):
        raise ValueError("incomplete starts, duplicate paths or unexpected AIG files")
    total = 0
    for bench in BENCHES:
        lines = (TABLES / f"{bench}.truth").read_bytes().split()
        group = sorted((r for r in rows if r["bench"] == bench), key=lambda r: int(r["L"]))
        expected = [(p["L"], p["A"], p["source"], p["sha256"]) for p in per_depth(candidates(bench))]
        if [(int(r["L"]), int(r["A"]), r["source"], r["sha256"]) for r in group] != expected:
            raise ValueError(f"{bench}: not the smallest AIG of every depth of the sources")
        for row in group:
            a, l = int(row["A"]), int(row["L"])
            rel = f"{bench}/{bench}_L{l}_A{a}.aig"
            if row["aig"] != rel or row["source"] not in SOURCES:
                raise ValueError(f"unexpected name or source: {row['aig']}")
            data = (folder / rel).read_bytes()
            if sha256(data).hexdigest() != row["sha256"] or body(data) != data:
                raise ValueError(f"changed file: {rel}")
            if verify(data, lines) != (a, l):
                raise ValueError(f"wrong AND count or depth: {rel}")
            if int(row["bad_rows"]) or int(row["rows"]) != len(lines[0]):
                raise ValueError(f"wrong row counts: {rel}")
            total += len(lines[0])
        print(f"{bench}  {describe([{'A': r['A'], 'L': r['L'], 'source': r['source']} for r in group])}  OK")
    print(f"{len(rows)} AIGs, one per depth of the sources, {total} input assignments checked  "
          "(A/L, * = from the teammates' curve)")


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("stage", choices=["build", "check"])
    cli.add_argument("--folder", type=Path, default=OUT, help="check: the starts folder")
    args = cli.parse_args()
    if args.stage == "build":
        build()
    else:
        check(args.folder)


if __name__ == "__main__":
    main()
