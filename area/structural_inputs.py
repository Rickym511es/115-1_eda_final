"""Read the starting AIGs of a benchmark from a verified snapshot with a manifest."""
import csv
from hashlib import sha256
from pathlib import Path

from truth_study.initial import BENCHES
from truth_study.logic import verify

# The first-round input line of the 15 test circuits (build_starts.py): the structural
# multi-depth starts of truth_study/starts united with the teammates' input AIG curve
# (out/<size>/<bench>/pareto, v2b's inputs), the smallest AIG of every depth.
STARTS = Path(__file__).resolve().parent / "starts"


def add_snapshot_argument(parser):
    parser.add_argument("--structural-roots", nargs="?", metavar="SNAPSHOT",
                        const=str(STARTS),
                        help="append the verified first-round starts or a named snapshot")


def verified_roots(snapshot, bench, truth):
    """An unmatched case has no extra inputs. A changed candidate requires a fresh snapshot.
    Manifests with a sha256 column (starts/, truth_study/starts/) are checked against the truth
    table row by row; the older screen snapshot format has status and aig_sha256 instead."""
    snapshot = Path(snapshot)
    with (snapshot / "manifest.csv").open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        multi = "sha256" in (reader.fieldnames or ())
        found = [row for row in reader if row["bench"] == bench
                 and (multi or row["status"] == "cec_ok")]
    if multi and bench in BENCHES and not found:
        raise ValueError(f"{bench}: missing starts in {snapshot}")
    if not found:
        return []
    spec = Path(truth).read_bytes()
    truth_digest = sha256(spec).hexdigest()
    paths = []
    for row in found:
        path = (snapshot / row["aig"]).resolve()
        if path.parent != (snapshot / bench).resolve() or (not multi and row["truth_sha256"] != truth_digest):
            raise ValueError(f"{bench}: candidate does not match the benchmark or its truth file")
        data = path.read_bytes()
        if sha256(data).hexdigest() != row["sha256" if multi else "aig_sha256"]:
            raise ValueError(f"{bench}: changed AIG {path}")
        if multi and verify(data, spec.split()) != (int(row["A"]), int(row["L"])):
            raise ValueError(f"{bench}: AIG metrics do not match {path}")
        paths.append(str(path))
    return paths
