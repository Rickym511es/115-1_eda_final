"""
Demo: how the Pareto curve of each benchmark changes from round to round.

Reads the manifests one pipeline run leaves in its work folder (r0_init_manifest.csv and
r{k}_merged_manifest.csv) and writes one self-contained HTML page. Each point of a round is
marked by where it came from: kept from the previous round, new from the delay module, or
new from the area module.

    python3 src/demo_rounds.py work_test15_v8/work            # -> demo/rounds.html
    python3 src/demo_rounds.py work --out demo/rounds_live.html
"""
import argparse
import csv
import json
import os
import sys

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "src"))
from plot_pareto import load_vbs, read_manifest  # noqa: E402

TEMPLATE = os.path.join(REPO_DIR, "src", "demo_rounds_template.html")


def score(points, vbs):
    """Contest score of one benchmark: per VBS level floor(100 * VBS / ours), at most 100."""
    if not vbs:
        return None
    total = 0
    for level, best in vbs:
        ours = [a for l, a in points if l <= level]
        total += min(100, int(100 * best / min(ours))) if ours else 0
    return round(total / len(vbs), 1)


def origin(row, k):
    path = row["file"].replace("\\", "/")
    if f"/r{k}_delay/" in path:
        return "delay"
    if f"/r{k}_area/" in path:
        return "area"
    return "kept"


def load(run_dir):
    manifests = [os.path.join(run_dir, "r0_init_manifest.csv")]
    k = 1
    while os.path.exists(os.path.join(run_dir, f"r{k}_merged_manifest.csv")):
        manifests.append(os.path.join(run_dir, f"r{k}_merged_manifest.csv"))
        k += 1
    if len(manifests) < 2:
        raise SystemExit(f"{run_dir}: no r0_init_manifest.csv / r1_merged_manifest.csv")

    rounds = []                                   # per round: {case: [[level, area, origin], ...]}
    for k, path in enumerate(manifests):
        _, rows = read_manifest(path)
        cur, worked = {}, set()
        for row in rows:
            if row["selected_as"].endswith(".aig"):
                cur.setdefault(row["case"], []).append(row)
            if k == 0 or origin(row, k) != "kept":
                worked.add(row["case"])      # delay or area ran on this case in round k
        rounds.append((cur, worked))

    cases = sorted(set().union(*[set(r) for r, _ in rounds]))
    data = {}
    for case in cases:
        vbs = load_vbs(case)
        steps, prev = [], None
        for k, (cur, worked) in enumerate(rounds):
            ran = case in worked
            if case in cur:
                pts = []
                for row in cur[case]:
                    p = row["point"]
                    if k == 0:
                        o = "start"
                    elif prev is not None and list(p) in [q[:2] for q in prev]:
                        o = "kept"
                    else:
                        o = origin(row, k)
                    pts.append([p[0], p[1], o])
            else:                                 # not rerun this round (focus rounds)
                pts = [[l, a, "kept"] for l, a, _ in prev]
            pts.sort()
            steps.append({"ran": ran, "points": pts,
                          "score": score([(l, a) for l, a, _ in pts], vbs)})
            prev = pts
        data[case] = {"vbs": vbs, "rounds": steps}

    averages = []
    for k in range(len(rounds)):
        s = [data[c]["rounds"][k]["score"] for c in cases if data[c]["rounds"][k]["score"] is not None]
        averages.append(round(sum(s) / len(s), 1) if s else None)
    delay_rounds = [os.path.isdir(os.path.join(run_dir, f"r{k}_delay")) for k in range(len(rounds))]
    return {"cases": cases, "data": data, "averages": averages, "delay_rounds": delay_rounds,
            "labels": ["Start"] + [f"Round {k}" for k in range(1, len(rounds))]}


def main():
    p = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    p.add_argument("run_dir", help="work folder of one pipeline run")
    p.add_argument("--out", default=os.path.join("demo", "rounds.html"))
    p.add_argument("--title", default=None)
    args = p.parse_args()

    payload = load(args.run_dir)
    payload["title"] = args.title or f"Pareto curve per round ({len(payload['cases'])} benchmarks)"
    html = open(TEMPLATE, encoding="utf-8").read()
    html = html.replace("/*DATA*/null", json.dumps(payload, separators=(",", ":")))
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"{len(payload['cases'])} benchmarks, {len(payload['labels'])} stages; "
          f"average score {' -> '.join(str(a) for a in payload['averages'])}")
    print(f"open in a browser: {args.out}")


if __name__ == "__main__":
    main()
