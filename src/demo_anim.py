"""
Demo animation: draw the AIG of every stage of one run and play the change in a web page.

Stages (one AIG each, by default the smallest one of the stage's Pareto set):
  raw      the truth table turned straight into an AIG (read_truth; strash), from gen_initial
  init     the best initial AIG (gen_initial.py: constructions, variable orders, ABC scripts)
  round K  after round K of the pipeline (delay -> area -> merge)

Usage (after gen_initial.py and pipeline.py have run on the demo circuit):
  python3 src/demo_anim.py --case ex265 --init-dir out_demo
  python3 src/demo_anim.py --case ex265 --init-dir out_demo --pick delay   # follow the fastest AIG
Writes <run>/demo/<case>_anim.html: one self-contained file, opens offline in any browser.
Keys in the page: right / left arrow = next / previous stage, space = play / pause.
"""
import argparse
import csv
import glob
import json
import os
import sys

from abc_runner import REPO_DIR
import pipeline                      # load_vbs, score: the same scoring as the pipeline summary


# ---------------------------------------------------------------- AIGER (binary) reader
def _decode(data, pos):
    """One unsigned LEB128-style number of the binary AIGER delta encoding."""
    x, shift = 0, 0
    while True:
        b = data[pos]
        pos += 1
        x |= (b & 0x7F) << shift
        if not b & 0x80:
            return x, pos
        shift += 7


def read_aig(path):
    """
    Combinational binary AIGER -> (num_inputs, ands, outputs).
    ands: {var: (lit0, lit1)}; outputs: [lit]. A literal is 2*var + complement bit.
    """
    data = open(path, "rb").read()
    end = data.index(b"\n")
    head = data[:end].split()
    if head[0] != b"aig":
        raise ValueError(f"{path}: not a binary AIGER file")
    _, i, latches, o, a = map(int, head[1:6])
    if latches:
        raise ValueError(f"{path}: has latches")
    pos = end + 1
    outputs = []
    for _ in range(o):
        end = data.index(b"\n", pos)
        outputs.append(int(data[pos:end]))
        pos = end + 1
    ands = {}
    for k in range(a):
        lhs = 2 * (i + k + 1)
        d0, pos = _decode(data, pos)
        d1, pos = _decode(data, pos)
        rhs0 = lhs - d0
        ands[lhs // 2] = (rhs0, rhs0 - d1)
    return i, ands, outputs


# ---------------------------------------------------------------- layout
def layout(path):
    """
    Layered drawing: inputs in column 0, an AND gate in the column of its level (longest path
    from the inputs), outputs in the last column. Inside a column the nodes are ordered by the
    barycenter heuristic (mean position of their neighbours) to cut down edge crossings.
    """
    n_in, ands, outputs = read_aig(path)
    level = {v: 0 for v in range(1, n_in + 1)}
    level[0] = 0                                   # constant
    for v in sorted(ands):                         # AIGER lists fanins before their gate
        l0, l1 = ands[v]
        level[v] = 1 + max(level[l0 // 2], level[l1 // 2])
    depth = max([level[v] for v in ands] + [0])
    for lit in outputs:                            # outputs driven by a gate deeper than depth
        depth = max(depth, level[lit // 2])
    out_col = depth + 1

    used_const = any(lit // 2 == 0 for lit in outputs) or \
        any(l // 2 == 0 for pair in ands.values() for l in pair)
    cols = {0: list(range(1, n_in + 1)) + ([0] if used_const else [])}
    for v in sorted(ands):
        cols.setdefault(level[v], []).append(v)
    po_ids = [f"o{k}" for k in range(len(outputs))]
    cols[out_col] = po_ids[:]

    fanin = {v: [l // 2 for l in ands[v]] for v in ands}
    for k, lit in enumerate(outputs):
        fanin[f"o{k}"] = [lit // 2]
    fanout = {}
    for v, fs in fanin.items():
        for f in fs:
            fanout.setdefault(f, []).append(v)

    pos = {}
    for c in sorted(cols):
        for r, v in enumerate(cols[c]):
            pos[v] = r / max(1, len(cols[c]) - 1)

    def reorder(c, neigh):
        def key(v):
            ns = [pos[u] for u in neigh.get(v, []) if u in pos]
            return sum(ns) / len(ns) if ns else pos[v]
        cols[c].sort(key=key)
        for r, v in enumerate(cols[c]):
            pos[v] = r / max(1, len(cols[c]) - 1)

    for _ in range(12):
        for c in range(1, out_col + 1):            # inputs keep their order x0, x1, ...
            if c in cols:
                reorder(c, fanin)
        for c in range(out_col - 1, 0, -1):
            if c in cols:
                reorder(c, fanout)

    tallest = max(len(v) for v in cols.values())
    nodes = []
    for c in sorted(cols):
        n = len(cols[c])
        for r, v in enumerate(cols[c]):
            y = 0.5 + (r - (n - 1) / 2) / max(1, tallest - 1) if tallest > 1 else 0.5
            if isinstance(v, str):
                kind, label = "po", f"y{v[1:]}"
            elif v == 0:
                kind, label = "const", "0"
            elif v <= n_in:
                kind, label = "pi", f"x{v - 1}"
            else:
                kind, label = "and", f"n{v}"
            nodes.append({"id": str(v), "kind": kind, "col": c, "y": round(y, 4), "label": label,
                          "level": level.get(v, out_col) if not isinstance(v, str) else out_col})
    edges = []
    for v in sorted(ands):
        for lit in ands[v]:
            edges.append([str(lit // 2), str(v), lit & 1])
    for k, lit in enumerate(outputs):
        edges.append([str(lit // 2), f"o{k}", lit & 1])
    return {"inputs": n_in, "outputs": len(outputs), "ands": len(ands), "levels": depth,
            "cols": out_col + 1, "tallest": tallest, "nodes": nodes, "edges": edges}


# ---------------------------------------------------------------- stages
def manifest_points(run, name):
    """Selected (level, area, path) of <run>/<name>_manifest.csv; path = the copy in <run>/<name>/."""
    path = os.path.join(run, f"{name}_manifest.csv")
    pts = []
    if os.path.exists(path):
        for row in csv.DictReader(open(path, newline="")):
            if row["selected_as"].endswith(".aig"):
                pts.append((int(row["level"]), int(row["area"]),
                            os.path.join(run, name, row["selected_as"]), row["case"]))
    return pts


def pick(points, how):
    key = (lambda p: (p[1], p[0])) if how == "area" else (lambda p: (p[0], p[1]))
    return min(points, key=key)


DESCRIPTIONS = {
    "raw": "Truth table 直接轉成 AIG（read_truth; strash），完全沒有最佳化",
    "init": "gen_initial：7 種建構方法 × variable order search × ABC 腳本，挑出 Pareto 點",
    "round": "Round {k}：delay 模組壓層數 → area 模組（rrr2 / eSLIM）縮面積 → 合併取 Pareto",
}


def build_stages(case, run, init_dir, how):
    stages = []
    raws = glob.glob(os.path.join(init_dir, "*", case, f"{case}_raw.aig"))
    if raws:
        lay = layout(raws[0])
        stages.append({"key": "raw", "title": "Truth table → AIG", "desc": DESCRIPTIONS["raw"],
                       "pareto": [[lay["levels"], lay["ands"]]], "graph": lay})
    names = ["r0_init"] + sorted(
        (os.path.basename(p)[:-len("_manifest.csv")]
         for p in glob.glob(os.path.join(run, "r*_merged_manifest.csv"))),
        key=lambda n: int(n[1:n.index("_")]))
    for name in names:
        pts = [p for p in manifest_points(run, name) if p[3] == case]
        if not pts:
            continue
        lvl, area, path, _ = pick(pts, how)
        lay = layout(path)
        if (lay["levels"], lay["ands"]) != (lvl, area):
            print(f"  note: {path} reads as ({lay['levels']}, {lay['ands']}), "
                  f"manifest says ({lvl}, {area})")
        if name == "r0_init":
            title, desc = "gen_initial", DESCRIPTIONS["init"]
        else:
            k = int(name[1:name.index("_")])
            title, desc = f"Round {k}", DESCRIPTIONS["round"].format(k=k)
        stages.append({"key": name, "title": title, "desc": desc,
                       "pareto": sorted([[p[0], p[1]] for p in pts]), "graph": lay})
    return stages


def main():
    p = argparse.ArgumentParser(description="Animate the AIG of every stage of a demo run.")
    p.add_argument("--case", required=True, help="benchmark, e.g. ex265")
    p.add_argument("--run", default="work", help="run folder of pipeline.py (default work)")
    p.add_argument("--init-dir", default="out_demo", help="gen_initial.py output (default out_demo)")
    p.add_argument("--pick", choices=["area", "delay"], default="area",
                   help="which AIG of each stage to draw: the smallest (area, default) or the "
                        "one with the fewest levels (delay)")
    p.add_argument("--out", help="output HTML (default <run>/demo/<case>_anim.html)")
    args = p.parse_args()

    run = os.path.join(REPO_DIR, args.run)
    init_dir = os.path.join(REPO_DIR, args.init_dir)
    stages = build_stages(args.case, run, init_dir, args.pick)
    if len(stages) < 2:
        raise SystemExit(f"found {len(stages)} stage(s) for {args.case} in {run} / {init_dir}: "
                         "run gen_initial.py and pipeline.py first")
    vbs = pipeline.load_vbs(args.case)
    for s in stages:
        sc = pipeline.score([tuple(x) for x in s["pareto"]], vbs)
        s["score"] = None if sc is None else round(sc, 1)
    data = {"case": args.case, "pick": args.pick,
            "vbs": sorted([[l, a] for l, a in vbs.items()]), "stages": stages}

    out = args.out or os.path.join(run, "demo", f"{args.case}_anim.html")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    template = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "demo_anim_template.html"), encoding="utf-8").read()
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(template.replace("/*__DATA__*/null", json.dumps(data, separators=(",", ":"))))
    for s in stages:
        g = s["graph"]
        print(f"  {s['title']:<18} ({g['levels']:>2} levels, {g['ands']:>4} ANDs)  score {s['score']}")
    print(f"open in a browser: {os.path.relpath(out, REPO_DIR)}")


if __name__ == "__main__":
    main()
