#!/usr/bin/env python3
"""One area round of the final module (area/online.py, v2b) from the multi-depth starts, 15 test circuits.

Data: area/data/final_r1/<bench>/run, written by area/data/final_r1/launch.sh (README command of
main 75d5758: knn k=5, --memory, --overhead 0, --root-quota 0.4 --root-smallest, --keep-shallower,
3600 s, 2 workers, inputs area/truth_study/starts/<bench>, ABC ff1075f9).

Reference lines, drawn and compared for reference only (the strategy never reads them):
  contest best line  results/pareto_tables/<bench>.txt, VBS column; compared per depth, no score
  v2b                area/data/compare/<bench>/v2b_r1: teammates' inputs + structure screen, the
                     same v2b search, 3600 s, under the same machine load (8 runs at a time)
A run's output is its archive plus its verified shallower results (shallower.csv).
dQ is Eq. (1) on the archive, against this run's starts: L0 = shallowest start, A0 = its ANDs.
The v2b dQ curve is drawn against the same L0, A0, so both lines share one scale.

Writes into --out (default area/charts/final_r1):
  summary.md, summary.csv  per circuit, A/L throughout
  curves.png               15 panels: AND nodes against levels
  process.png              every action on its worker over time, and dQ over time
  replay.html              replay of every action, one tab per circuit (template final_round_replay.html)

Windows Python with matplotlib, from the repository root:
  py area/tools/final_round_report.py
"""
import argparse
import csv
import json
from pathlib import Path
import re
import statistics
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from matplotlib.ticker import FuncFormatter, LogLocator, NullFormatter  # noqa: E402

HERE = Path(__file__).resolve().parent
AREA = HERE.parent
REPO = AREA.parent
sys.path.insert(0, str(AREA))
import library as lib  # noqa: E402   pareto, quality, split_rows; no ABC call

SIZE = {"small": ["ex275", "ex276", "ex277", "ex278", "ex212"],
        "medium": ["ex262", "ex281", "ex282", "ex246", "ex200"],
        "large": ["ex273", "ex293", "ex252", "ex226", "ex297"]}
TEST = [b for bs in SIZE.values() for b in bs]
CATEGORY = {b: c for c, bs in SIZE.items() for b in bs}
DEADLINE = 3600
SLACK = 125        # the longest action is 120 s plus 2 s: a run that ends earlier has converged
FREE = ("ladder free", "deepsyn", "eslim2 -D2", "eslim2 -D0", "transtoch2")

# chart style of area/archive/v10/tools/plot_curve.py
SURFACE, INK, INK_SECONDARY, MUTED = "#fcfcfb", "#0b0b0b", "#52514e", "#898781"
AXIS, BLUE, ORANGE, VIOLET, GREEN, YELLOW = "#c3c2b7", "#2a78d6", "#eb6834", "#6250d6", "#1baf7a", "#eda100"
KINDS = {"press": (GREEN, "press (same depth)"),
         "ladder": (VIOLET, "ladder +25/50/100% (capped depth)"),
         "free": (YELLOW, "free ladder (deepsyn, &eslim2 -D2/-D0, ...)")}
plt.rcParams.update({
    "font.family": ["Segoe UI", "DejaVu Sans", "sans-serif"], "font.size": 9,
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "axes.edgecolor": AXIS, "axes.labelcolor": INK_SECONDARY, "text.color": INK,
    "xtick.color": MUTED, "ytick.color": MUTED, "xtick.labelcolor": INK_SECONDARY,
    "ytick.labelcolor": INK_SECONDARY, "axes.linewidth": 0.8})

TITLE = "final area module (main 75d5758: v2b, keep shallower), one round of 3600 s from the multi-depth starts"
NAME = "this round"
BASELINE = "v2b"


def rows(path):
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def kind_of(action):
    if action in FREE:
        return "free"
    return "ladder" if action.startswith("ladder") else "press"


def best_line(bench):
    out = []
    for line in open(REPO / "results/pareto_tables" / f"{bench}.txt"):
        f = line.split()
        if f and f[0].isdigit():
            out.append((int(f[0]), int(f[-1])))
    return sorted(out)


def at(points, depth):
    """Fewest ANDs of any point with at most `depth` levels."""
    c = [a for l, a in points if l <= depth]
    return min(c) if c else None


def fmt(p):
    return f"{p[1]}/{p[0]}" if p else "-"


def load_run(folder):
    nodes = rows(folder / "nodes.csv")
    actions = rows(folder / "actions.csv") if (folder / "actions.csv").exists() else []
    shallower = rows(folder / "shallower.csv") if (folder / "shallower.csv").exists() else []
    by_id = {n["id"]: n for n in nodes}
    for n in nodes:
        if n["action"] == "input":
            m = re.search(r"_L(\d+)_A(\d+)$", Path(n["path"]).stem)
            n["label"] = f"L{m.group(1)}" if m else Path(n["path"]).stem
    for n in nodes:   # the start every node descends from
        m = n
        while m["action"] != "input":
            m = by_id[m["parent"]]
        n["root"] = m["id"]
        n["start"] = m["label"]
    archive = [(int(n["L"]), int(n["A"])) for n in nodes]
    output = archive + [(int(r["L"]), int(r["A"])) for r in shallower]
    prog = rows(folder / "progress.csv")
    return {"nodes": nodes, "by_id": by_id, "actions": actions, "archive": archive,
            "output": output, "shallower": shallower,
            "end": float(prog[-1]["seconds"]) if prog else 0.0}


def q_series(run, L0, A0, q0):
    """(seconds, dQ) of the archive at the start and at every time a node appeared."""
    pts = [(int(n["L"]), int(n["A"])) for n in run["nodes"] if n["action"] == "input"]
    out = [(0.0, lib.quality(pts, L0, A0) - q0)]
    for n in sorted(run["nodes"], key=lambda n: float(n["born"])):
        if n["action"] == "input":
            continue
        pts.append((int(n["L"]), int(n["A"])))
        t, q = float(n["born"]), lib.quality(pts, L0, A0) - q0
        if out[-1][0] == t:
            out[-1] = (t, q)
        else:
            out.append((t, q))
    return out


def front_nodes(nodes):
    best, low = [], float("inf")
    for n in sorted(nodes, key=lambda n: (int(n["L"]), int(n["A"]), int(n["id"]))):
        if int(n["A"]) < low:
            best.append(n)
            low = int(n["A"])
    return best


def versus(points, best):
    """Best-line depths where `points` is at or below the line, how many there are, the median
    ratio of areas over the depths we reach, and how many best-line depths are shallower than us."""
    ratios = [at(points, l) / b for l, b in best if at(points, l) is not None]
    return {"le": sum(r <= 1 for r in ratios), "n": len(best),
            "median": statistics.median(ratios) if ratios else None,
            "short": sum(at(points, l) is None for l, _ in best)}


def circuit(bench, data, compare):
    run = load_run(data / bench / "run")
    ins = [(int(n["L"]), int(n["A"])) for n in run["nodes"] if n["action"] == "input"]
    L0 = min(l for l, _ in ins)
    A0 = min(a for l, a in ins if l == L0)
    q0 = lib.quality(ins, L0, A0)
    best = best_line(bench)
    small_node = min(run["nodes"], key=lambda n: (int(n["A"]), int(n["L"]), int(n["id"])))
    front = lib.pareto(run["output"])
    r = {"bench": bench, "category": CATEGORY[bench], "run": run, "L0": L0, "A0": A0,
         "starts": sorted(ins), "start_front": lib.pareto(ins), "best": best, "front": front,
         "end": run["end"], "converged": run["end"] < DEADLINE - SLACK, "actions": len(run["actions"]),
         "smallest": min(run["output"], key=lambda p: (p[1], p[0])),
         "smallest_from": small_node["start"], "best_smallest": min(best, key=lambda p: (p[1], p[0])),
         "dq": lib.quality(run["archive"], L0, A0) - q0, "q": q_series(run, L0, A0, q0),
         "vs": versus(run["output"], best), "start_vs": versus(ins, best),
         "at_L0": (at(ins, L0), at(run["output"], L0), at(best, L0)),
         "kinds": {k: sum(float(a["seconds"]) for a in run["actions"] if kind_of(a["action"]) == k)
                   for k in KINDS}}
    prev_dir = compare / bench / "v2b_r1"
    if (prev_dir / "run.json").exists():
        prev = load_run(prev_dir)
        r["prev"] = {"front": lib.pareto(prev["output"]), "q": q_series(prev, L0, A0, q0),
                     "smallest": min(prev["output"], key=lambda p: (p[1], p[0])),
                     "vs": versus(prev["output"], best), "at_L0": at(prev["output"], L0)}
    return r


# ------------------------------------------------------------------------------------- tables
def write_tables(results, out):
    head = ["circuit", "size", "starts (front)", "end", "actions", "front after the round",
            "smallest (from start)", "best line smallest", "area at L0: starts / round / best",
            "best-line depths at or below", "median area / best", "dQx1e3",
            "v2b: smallest", "v2b: depths at or below",
            "v2b: median area / best"]
    table = []
    for r in results:
        p = r.get("prev")
        table.append([
            r["bench"], r["category"],
            f"{len(r['starts'])} ({' '.join(fmt(x) for x in r['start_front'])})",
            f"{r['end']:.0f} s" + (" converged" if r["converged"] else " limit"), r["actions"],
            " ".join(fmt(x) for x in r["front"]), f"{fmt(r['smallest'])} ({r['smallest_from']})",
            fmt(r["best_smallest"]), " / ".join(str(v) for v in r["at_L0"]),
            f"{r['vs']['le']} of {r['vs']['n']}" + (f" ({r['vs']['short']} shallower than us)" if r["vs"]["short"] else ""),
            f"{r['vs']['median']:.3f}", f"{1e3 * r['dq']:.1f}",
            fmt(p["smallest"]) if p else "-",
            f"{p['vs']['le']} of {p['vs']['n']}" if p else "-",
            f"{p['vs']['median']:.3f}" if p else "-"])
    with open(out / "summary.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(head)
        w.writerows(table)
    lines = [f"# {TITLE}", "",
             "A/L = AND nodes / levels. Output = archive + verified shallower results. dQ = Eq. (1) on the "
             "archive against the run's own starts. Best line = contest best (results/pareto_tables, VBS), "
             "reference only. 'At or below' counts best-line depths d where our fewest ANDs within d levels "
             "is at most the best line's; the median ratio is taken over the best-line depths we reach.", "",
             "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in table]
    le = sum(r["vs"]["le"] for r in results)
    n = sum(r["vs"]["n"] for r in results)
    lines += ["", f"Total: {le} of {n} best-line depths at or below; sum dQx1e3 "
              f"{1e3 * sum(r['dq'] for r in results):.1f}; "
              f"{sum(r['converged'] for r in results)} of {len(results)} runs ended early."]
    prev = [r for r in results if "prev" in r]
    if prev:
        lines.append(f"v2b (compare r1) on the same circuits: {sum(r['prev']['vs']['le'] for r in prev)} of "
                     f"{sum(r['prev']['vs']['n'] for r in prev)} best-line depths at or below.")
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return head, table


# ------------------------------------------------------------------------------------- charts
def stair(ax, points, xmax, **kw):
    pts = sorted(points)
    xs, ys = [], []
    for i, (l, a) in enumerate(pts):
        nxt = pts[i + 1][0] if i + 1 < len(pts) else xmax
        xs += [l, nxt]
        ys += [a, a]
    ax.plot(xs, ys, **kw)


def x_extent(r):
    ours = r["starts"] + r["front"] + (r["prev"]["front"] if "prev" in r else [])
    deepest = max(l for l, _ in ours)
    floor = r["best"][-1][1] * 1.02      # the best line, up to where it levels off,
    knee = min(l for l, a in r["best"] if a <= floor)    # but at most 2.5x our depth
    return ours, max(deepest, min(knee, int(2.5 * deepest))) + 2


def chart_curves(results, out):
    cols = 3
    nrows = (len(results) + cols - 1) // cols
    fig, axes = plt.subplots(nrows, cols, figsize=(15, 3.3 * nrows + 1.2), squeeze=False)
    for ax in axes.flat[len(results):]:
        ax.axis("off")
    for ax, r in zip(axes.flat, results):
        ours, xmax = x_extent(r)
        pts = ours + [(l, a) for l, a in r["best"] if l <= xmax]
        xmin = min(l for l, _ in pts) - 1
        lo, hi = min(a for _, a in pts), max(a for _, a in pts)
        beyond = [(l, a) for l, a in r["best"] if l > xmax]
        if hi / lo > 3:
            ax.set_ylim(lo / 1.12, hi * 1.12)
            ax.set_yscale("log")
            ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1.0, 2.0, 5.0)))
            ax.yaxis.set_minor_formatter(NullFormatter())
        else:
            pad = (hi - lo) * 0.06 or hi * 0.05
            ax.set_ylim(lo - pad, hi + pad)
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.0f}"))
        stair(ax, r["best"], xmax, color=INK_SECONDARY, lw=1.4, ls=(0, (5, 3)), zorder=2)
        stair(ax, r["start_front"], xmax, color=MUTED, lw=1.0, zorder=2)
        ax.scatter([l for l, _ in r["starts"]], [a for _, a in r["starts"]], s=12, color=MUTED, zorder=3)
        if "prev" in r:
            stair(ax, r["prev"]["front"], xmax, color=ORANGE, lw=1.3, zorder=3)
        stair(ax, r["front"], xmax, color=BLUE, lw=2.0, zorder=4)
        ax.scatter([l for l, _ in r["front"]], [a for _, a in r["front"]], s=14, color=BLUE,
                   edgecolor=SURFACE, linewidth=0.8, zorder=5)
        ax.set_xlim(xmin, xmax)
        ax.grid(True, color="#e7e6df", lw=0.6, zorder=0)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(labelsize=7.5)
        p = r.get("prev")
        ax.set_title(f"{r['bench']} ({r['category']}): smallest {fmt(r['smallest'])}"
                     + (f" (v2b {fmt(p['smallest'])})" if p else "") + f", best {fmt(r['best_smallest'])}\n"
                     f"at/below best at {r['vs']['le']} of {r['vs']['n']} depths"
                     + (f" (v2b {p['vs']['le']})" if p else "")
                     + (f"; best line goes on to {beyond[-1][1]}/{beyond[-1][0]}" if beyond else ""),
                     loc="left", fontsize=9)
    for ax in axes[-1]:
        ax.set_xlabel("levels")
    for ax in axes[:, 0]:
        ax.set_ylabel("AND nodes")
    handles = [Line2D([], [], color=BLUE, lw=2, marker="o", ms=4, label="this round (final module: v2b, keep shallower)"),
               Line2D([], [], color=MUTED, lw=1.0, marker="o", ms=3.5, label="multi-depth starts"),
               Line2D([], [], color=ORANGE, lw=1.3, label="v2b (compare r1: teammates' inputs + screen, no keep-shallower, 3600 s)"),
               Line2D([], [], color=INK_SECONDARY, lw=1.4, ls=(0, (5, 3)), label="contest best line (reference)")]
    H = fig.get_figheight()
    fig.suptitle("One area round of the final module: 15 test circuits, 3600 s or convergence",
                 x=0.01, y=1 - 0.15 / H, ha="left", va="top", fontsize=12, fontweight="bold")
    fig.text(0.01, 1 - 0.47 / H, "Each line is a front (fewest ANDs at each depth). "
             "Runs include their verified shallower results. Log scale where areas span more than 3x.",
             color=INK_SECONDARY, va="top")
    fig.legend(handles=handles, loc="upper left", ncols=4, frameon=False, fontsize=8.5,
               bbox_to_anchor=(0.0, 1 - 0.68 / H))
    fig.tight_layout(rect=(0, 0, 1, 1 - 1.05 / H), h_pad=1.4)
    fig.savefig(out / "curves.png", dpi=140)
    plt.close(fig)


def lanes(actions):
    ends = []
    for a in sorted(actions, key=lambda a: (float(a["start"]), float(a["end"]))):
        for k, e in enumerate(ends):
            if e <= float(a["start"]) + 1e-6:
                ends[k] = float(a["end"])
                a["lane_no"] = k
                break
        else:
            ends.append(float(a["end"]))
            a["lane_no"] = len(ends) - 1
    return len(ends)


def chart_process(results, out):
    fig, axes = plt.subplots(len(results), 2, figsize=(15, 1.25 * len(results) + 1.6),
                             gridspec_kw={"width_ratios": [3.2, 1]}, squeeze=False)
    for row, r in enumerate(results):
        ax, qa = axes[row]
        run = r["run"]
        n = max(1, lanes(run["actions"]))
        final = {n_["id"] for n_ in front_nodes(run["nodes"])}
        for a in run["actions"]:
            s, e = float(a["start"]) / 60, float(a["end"]) / 60
            ax.barh(a["lane_no"], e - s, left=s, height=0.66, color=KINDS[kind_of(a["action"])][0],
                    edgecolor=SURFACE, linewidth=0.5, zorder=2)
            if a["child"] and a["child"] in final:
                ax.scatter(e, a["lane_no"], s=18, color=INK, edgecolor=SURFACE, linewidth=0.7, zorder=4)
        ax.set_yticks(range(n), [f"w{k + 1}" for k in range(n)], fontsize=7)
        ax.set_ylim(n - 0.4, -0.6)
        ax.set_xlim(0, DEADLINE / 60)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.tick_params(labelsize=7.5, length=0)
        work = sum(r["kinds"].values()) or 1.0
        ax.set_title(f"{r['bench']} ({r['category']}): {r['actions']} actions, ended at "
                     f"{r['end'] / 60:.1f} min ({'converged' if r['converged'] else 'time limit'}); worker time "
                     + ", ".join(f"{k} {100 * v / work:.0f}%" for k, v in r["kinds"].items()),
                     loc="left", fontsize=8.5)
        series = [(r["q"], BLUE, 1.7)]
        if "prev" in r:
            series.insert(0, (r["prev"]["q"], ORANGE, 1.2))
        for s_, color, lw in series:
            t = [p[0] / 60 for p in s_] + [DEADLINE / 60]
            v = [1e3 * p[1] for p in s_]
            qa.step(t, v + [v[-1]], where="post", color=color, lw=lw)
        qa.axhline(0, color=AXIS, lw=0.8)
        qa.set_xlim(0, DEADLINE / 60)
        for side in ("top", "right"):
            qa.spines[side].set_visible(False)
        qa.tick_params(labelsize=7)
        qa.grid(True, axis="y", color="#e7e6df", lw=0.6)
        if row == 0:
            qa.set_title("dQ x 1e3 over time (against this run's starts)", loc="left", fontsize=8.5)
    axes[-1][0].set_xlabel("minutes")
    axes[-1][1].set_xlabel("minutes")
    handles = [Patch(color=c, label=l) for c, l in KINDS.values()]
    handles += [Line2D([], [], marker="o", ls="", color=INK, label="result on the final front"),
                Line2D([], [], color=BLUE, lw=1.7, label="dQ: this round"),
                Line2D([], [], color=ORANGE, lw=1.2, label="dQ: v2b (same reference)")]
    H = fig.get_figheight()
    fig.suptitle("What every worker did in the area round, and when", x=0.01, y=1 - 0.15 / H,
                 ha="left", va="top", fontsize=12, fontweight="bold")
    fig.legend(handles=handles, loc="upper left", ncols=6, frameon=False, fontsize=8,
               bbox_to_anchor=(0.0, 1 - 0.5 / H))
    fig.tight_layout(rect=(0, 0, 1, 1 - 1.05 / H), h_pad=0.9)
    fig.savefig(out / "process.png", dpi=130)
    plt.close(fig)


# ------------------------------------------------------------------------------------- replay
def outcome(a):
    if a["status"] != "ok":
        return a["status"]                       # failed, killed, late, cec FAIL
    d = a["direction"]
    if a["child"]:
        return f"{d}, kept (dQ x 1e3 {1e3 * float(a['dQ']):+.3g})"
    if d in ("same depth", "deeper"):
        return f"{d}, the same AIG as one met before"
    if d == "shallower":
        return "shallower: handed on, not archived"
    return f"{d}: not kept"


def payload(r):
    run = r["run"]
    final = {n["id"] for n in front_nodes(run["nodes"])}
    nodes = [{"id": n["id"], "a": int(n["A"]), "l": int(n["L"]),
              "t": 0.0 if n["action"] == "input" else float(n["born"]),
              "cls": "input" if n["action"] == "input" else "other", "lab": n.get("label", ""),
              "lin": n["start"], "act": n["action"], "par": n["parent"], "front": n["id"] in final}
             for n in run["nodes"]]
    actions = []
    for a in run["actions"]:
        sa, sl = (int(v) for v in a["start_LA"].split("/"))       # start_LA is A/L
        actions.append({"s": float(a["start"]), "e": float(a["end"]), "k": a["action"],
                        "kind": kind_of(a["action"]), "tg": a["node"], "b": [sl, sa],
                        "af": [int(a["L"]), int(a["A"])] if a["status"] == "ok" and a["L"] else None,
                        "o": outcome(a), "pick": a["score"], "res": a["child"], "drop": not a["child"]})
    ours, xmax = x_extent(r)
    out = {"category": r["category"], "duration": max([a["e"] for a in actions] + [1.0]),
           "depth": max(2 * max(l for l, _ in r["starts"]), xmax - 2),
           "inputs": [list(p) for p in r["start_front"]], "known": [list(p) for p in r["best"]],
           "nodes": nodes, "actions": actions,
           "score": [[t, round(1e3 * q, 2)] for t, q in r["q"]],
           "final": round(1e3 * r["dq"], 1),
           "vs": f"at or below at {r['vs']['le']} of {r['vs']['n']} depths; smallest "
                 f"{fmt(r['smallest'])} vs best {fmt(r['best_smallest'])}"}
    if "prev" in r:
        out["base"] = [[t, round(1e3 * q, 2)] for t, q in r["prev"]["q"]]
    return out


def write_replay(results, out):
    data = {"name": NAME, "baseline": BASELINE, "deadline": DEADLINE,
            "kinds": {k: list(v) for k, v in KINDS.items()},
            "benches": {r["bench"]: payload(r) for r in results}}
    template = (HERE / "final_round_replay.html").read_text(encoding="utf-8")
    page = template.replace("/*DATA*/null", json.dumps(data, separators=(",", ":"))).replace("{{NAME}}", TITLE)
    (out / "replay.html").write_text(page, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=AREA / "data/final_r1")
    ap.add_argument("--compare", type=Path, default=AREA / "data/compare")
    ap.add_argument("--out", type=Path, default=AREA / "charts/final_r1")
    ap.add_argument("bench", nargs="*", default=TEST)
    args = ap.parse_args()
    done = [b for b in args.bench if (args.data / b / "run/nodes.csv").exists()]
    results = [circuit(b, args.data, args.compare) for b in done]
    args.out.mkdir(parents=True, exist_ok=True)
    head, table = write_tables(results, args.out)
    chart_curves(results, args.out)
    chart_process(results, args.out)
    write_replay(results, args.out)
    for row in table:
        print(" | ".join(str(c) for c in row))
    print(args.out)


if __name__ == "__main__":
    main()
