"""Read the additional AIGs for a benchmark from a prepared structural snapshot."""
import csv
from hashlib import sha256
from pathlib import Path

from truth_study.initial import BENCHES, CACHE, initial_aigs


def add_snapshot_argument(parser):
    parser.add_argument("--structural-roots", nargs="?", metavar="SNAPSHOT",
                        const=str(CACHE),
                        help="append verified structural inputs from truth_study or a named snapshot")


def verified_roots(snapshot, bench, truth):
    """An unmatched case has no extra inputs. A changed candidate requires a fresh snapshot."""
    snapshot = Path(snapshot)
    if snapshot.resolve() == CACHE.resolve():
        if bench not in BENCHES:
            return []
        return [str(CACHE / f"{bench}_{variant}.aig")
                for variant, *_ in initial_aigs(bench, truth, cached=True)]
    with (snapshot / "manifest.csv").open(encoding="utf-8", newline="") as f:
        found = [row for row in csv.DictReader(f) if row["bench"] == bench and row["status"] == "cec_ok"]
    if not found:
        return []
    truth_digest = sha256(Path(truth).read_bytes()).hexdigest()
    paths = []
    for row in found:
        path = (snapshot / row["aig"]).resolve()
        if path.parent != (snapshot / bench).resolve() or row["truth_sha256"] != truth_digest:
            raise ValueError(f"{bench}: candidate does not match the benchmark or its truth file")
        if sha256(path.read_bytes()).hexdigest() != row["aig_sha256"]:
            raise ValueError(f"{bench}: changed AIG {path}")
        paths.append(str(path))
    return paths
