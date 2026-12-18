"""Read the additional AIGs for a benchmark from a prepared structural snapshot."""
import csv
from hashlib import sha256
from pathlib import Path

from truth_study.initial import BENCHES, HERE
from truth_study.logic import verify

STARTS = HERE / "starts"


def add_snapshot_argument(parser):
    parser.add_argument("--structural-roots", nargs="?", metavar="SNAPSHOT",
                        const=str(STARTS),
                        help="append verified multi-depth starts or a named snapshot")


def verified_roots(snapshot, bench, truth):
    """An unmatched case has no extra inputs. A changed candidate requires a fresh snapshot."""
    snapshot = Path(snapshot)
    with (snapshot / "manifest.csv").open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        multi = "seed_sha256" in (reader.fieldnames or ())
        found = [row for row in reader if row["bench"] == bench
                 and (multi or row["status"] == "cec_ok")]
    if multi and bench in BENCHES and not found:
        raise ValueError(f"{bench}: missing multi-depth starts")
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
