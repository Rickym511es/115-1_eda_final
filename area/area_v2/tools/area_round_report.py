#!/usr/bin/env python3
"""Results of the area round with the structure screen (tools/run_area_round.py), 15 test circuits.

Per circuit: the teammates' inputs, the screen roots, this round, version 2b without the screen
(data/redo/online/test/<b>_v2b: same online settings and load, no screen roots) and the contest
best line (results/pareto_tables, VBS column). The best line is drawn and compared per depth for
reference only; the strategy never reads it, and no contest score is computed.

A run's output is its archive plus its verified shallower results (online.py logs those apart;
run_flow.py hands both on). dQ is Eq. (1) on the archive, against the circuit's own inputs (L0 and
A0 of the teammates' inputs), so the screen roots count as gain.

Writes into area/charts/area_round/:
  summary.csv, summary.md   per circuit: inputs, screen roots, end, actions, smallest, area at L0,
                            dQ, depths of the best line where the output is at or below it
  curves.png                15 panels: AND nodes against levels
  process.png               every action on its worker over time, and dQ over time

Windows Python with matplotlib, from the repository root:
  py area/area_v2/tools/area_round_report.py
"""
import csv
import json
from pathlib import Path
import re
import statistics
import sys

HERE = Path(__file__).resolve().parent
V2 = HERE.parent
REPO = V2.parents[1]
sys.path[:0] = [str(V2), str(REPO / "area/tools")]
import library as lib  # noqa: E402   pareto, quality, split_rows; no ABC call
from plot_curve import AXIS, BLUE, INK, INK_SECONDARY, MUTED, ORANGE, SURFACE, VIOLET, plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from matplotlib.ticker import FuncFormatter, LogLocator, NullFormatter  # noqa: E402

ROUND = V2 / "data/redo/area_round"
BASE = V2 / "data/redo/online/test"
TEST = "ex200 ex212 ex226 ex246 ex252 ex262 ex273 ex275 ex276 ex277 ex278 ex281 ex282 ex293 ex297".split()
DEADLINE = 1800
SLACK = 125        # the longest action is 120 s plus 2 s: a run that ends earlier has converged
FREE = ("ladder free", "deepsyn", "eslim2 -D2", "eslim2 -D0", "transtoch2")
KINDS = {"press": ("#1baf7a", "press (same depth)"),
         "ladder": (VIOLET, "ladder +25/50/100% (capped depth)"),
         "free": ("#eda100", "free ladder (deepsyn, &eslim2 -D2/-D0, ...)")}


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


def root_label(source):
    return re.sub(r"_L\d+_A\d+$", "", Path(source).stem)


def load_run(folder, sources=None):
    """nodes, actions, progress, output points and the input class of every node of a run."""
    nodes = rows(folder / "nodes.csv")
    actions = rows(folder / "actions.csv")
    shallower = rows(folder / "shallower.csv") if (folder / "shallower.csv").exists() else []
    by_id = {n["id"]: n for n in nodes}
    for n in nodes:
        if n["action"] == "input":
            src = (sources or {}).get(Path(n["path"]).name, n["path"])
            n["cls"] = "input" if "/area/data/github_in/" in src.replace("\\", "/") else "screen"
            n["label"] = "input" if n["cls"] == "input" else root_label(src)
    for n in nodes:   # the input every node descends from
        m = n
        while m["action"] != "input":
            m = by_id[m["parent"]]
        n["root"] = m["id"]
        n["lineage"] = m["cls"]
    archive = [(int(n["L"]), int(n["A"])) for n in nodes]
    output = archive + [(int(r["L"]), int(r["A"])) for r in shallower]
    return {"nodes": nodes, "by_id": by_id, "actions": actions, "archive": archive,
            "output": output, "shallower": shallower}


def q_series(run, L0, A0, q0):
    """(seconds, dQ) of the archive from the start (every input, screen roots included) and at
    every time a node appeared."""
    pts = [(int(n["L"]), int(n["A"])) for n in run["nodes"] if n["action"] == "input"]
    out = [(0.0, lib.quality(pts, L0, A0) - q0)]
    for n in sorted(run["nodes"], key=lambda n: float(n["born"])):
        if n["action"] == "input":
            continue
        pts.append((int(n["L"]), int(n["A"])))
        t = float(n["born"])
        q = lib.quality(pts, L0, A0) - q0
        if out and out[-1][0] == t:
            out[-1] = (t, q)
        else:
            out.append((t, q))
    return out


def circuit(bench, category):
    folder = ROUND / bench / "round1"
    sources = {r["root"]: r["source"] for r in rows(folder / "inputs.csv")}
    run = load_run(folder / "area", sources)
    base = load_run(BASE / f"{bench}_v2b")
    ins = [(int(n["L"]), int(n["A"])) for n in run["nodes"] if n.get("cls") == "input"]
    screen = [(int(n["L"]), int(n["A"]), n["label"]) for n in run["nodes"] if n.get("cls") == "screen"]
    L0 = min(l for l, a in ins)
    A0 = min(a for l, a in ins if l == L0)
    q0 = lib.quality(ins, L0, A0)
    prog = rows(folder / "area/progress.csv")
    end = float(prog[-1]["seconds"])
    best = best_line(bench)
    small = min(run["archive"], key=lambda p: (p[1], p[0]))
    small_node = min(run["nodes"], key=lambda n: (int(n["A"]), int(n["L"]), int(n["id"])))
    front_ids = {n["id"] for n in run["nodes"]} & {n["id"] for n in front_nodes(run["nodes"])}

    def versus(points):
        ratios = [at(points, l) / b for l, b in best if at(points, l) is not None]
        return sum(r <= 1 for r in ratios), len(best), (statistics.median(ratios) if ratios else None)
    worker = sum(float(a["seconds"]) for a in run["actions"])
    on_screen = sum(float(a["seconds"]) for a in run["actions"]
                    if run["by_id"][a["node"]]["lineage"] == "screen")
    return {
        "bench": bench, "category": category, "L0": L0, "A0": A0, "inputs": lib.pareto(ins),
        "screen": screen, "run": run, "base": base, "best": best,
        "end": end, "converged": end < DEADLINE - SLACK, "actions": len(run["actions"]),
        "base_actions": len(base["actions"]),
        "smallest": small, "base_smallest": min(base["archive"], key=lambda p: (p[1], p[0])),
        "smallest_from": run["by_id"][small_node["root"]]["label"],
        "L0_area": (at(ins, L0), at(base["output"], L0), at(run["output"], L0), at(best, L0)),
        "dq": lib.quality(run["archive"], L0, A0) - q0,
        "base_dq": lib.quality(base["archive"], L0, A0) - q0,
        "vs_best": versus(run["output"]), "base_vs_best": versus(base["output"]),
        "front": lib.pareto(run["output"]), "base_front": lib.pareto(base["output"]),
        "front_from_screen": sum(run["by_id"][i]["lineage"] == "screen" for i in front_ids),
        "front_size": len(front_ids), "screen_time": on_screen / worker if worker else 0.0,
        "q": q_series(run, L0, A0, q0), "base_q": q_series(base, L0, A0, q0),
        "info": json.loads((folder / "area.json").read_text()) if (folder / "area.json").exists() else {},
    }


def front_nodes(nodes):
    best, low = [], float("inf")
    for n in sorted(nodes, key=lambda n: (int(n["L"]), int(n["A"]), int(n["id"]))):
        if int(n["A"]) < low:
            best.append(n)
            low = int(n["A"])
    return best


def fmt(p):
    return f"{p[1]}/{p[0]}" if p else "-"


def write_tables(results, out):
    head = ["circuit", "size", "L0", "inputs smallest", "screen roots", "end", "actions",
            "smallest (v2b)", "smallest (round)", "smallest from", "area at L0: inputs / v2b / round / best",
            "dQx1e3 v2b", "dQx1e3 round", "best-line depths at or below (v2b)",
            "best-line depths at or below (round)", "median area / best (v2b)",
            "median area / best (round)", "front points from screen", "worker time on screen lineages"]
    table = []
    for r in results:
        sm_in = min(r["inputs"], key=lambda p: (p[1], p[0]))
        sm_sc = min(r["screen"], key=lambda p: (p[1], p[0])) if r["screen"] else None
        table.append([
            r["bench"], r["category"], r["L0"], fmt(sm_in),
            f"{len(r['screen'])}" + (f" (smallest {sm_sc[1]}/{sm_sc[0]})" if sm_sc else ""),
            f"{r['end']:.0f} s" + (" converged" if r["converged"] else " limit"),
            f"{r['actions']} ({r['base_actions']})", fmt(r["base_smallest"]), fmt(r["smallest"]),
            r["smallest_from"], " / ".join(str(v) for v in r["L0_area"]),
            f"{1e3 * r['base_dq']:.1f}", f"{1e3 * r['dq']:.1f}",
            f"{r['base_vs_best'][0]} of {r['base_vs_best'][1]}", f"{r['vs_best'][0]} of {r['vs_best'][1]}",
            f"{r['base_vs_best'][2]:.3f}", f"{r['vs_best'][2]:.3f}",
            f"{r['front_from_screen']} of {r['front_size']}", f"{100 * r['screen_time']:.0f}%"])
    with open(out / "summary.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        w.writerows(table)
    with open(out / "summary.md", "w", encoding="utf-8") as fh:
        fh.write("| " + " | ".join(head) + " |\n|" + "---|" * len(head) + "\n")
        for row in table:
            fh.write("| " + " | ".join(str(c) for c in row) + " |\n")
    return head, table


def stair(ax, points, xmax, **kw):
    pts = sorted(points)
    xs, ys = [], []
    for i, (l, a) in enumerate(pts):
        nxt = pts[i + 1][0] if i + 1 < len(pts) else xmax
        xs += [l, nxt]
        ys += [a, a]
    ax.plot(xs, ys, **kw)


def chart_curves(results, out):
    cols = 3
    rows_ = (len(results) + cols - 1) // cols
    fig, axes = plt.subplots(rows_, cols, figsize=(15, 3.3 * rows_ + 1.2), squeeze=False)
    for ax in axes.flat[len(results):]:
        ax.axis("off")
    for ax, r in zip(axes.flat, results):
        ours = r["inputs"] + r["front"] + r["base_front"] + [(l, a) for l, a, _ in r["screen"]]
        deepest = max(l for l, _ in ours)
        floor = r["best"][-1][1] * 1.02      # the best line, up to where it levels off,
        knee = min(l for l, a in r["best"] if a <= floor)    # but at most 2.5x our depth
        xmax = max(deepest, min(knee, int(2.5 * deepest))) + 2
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
        stair(ax, r["inputs"], xmax, color=MUTED, lw=1.0, zorder=2)
        stair(ax, r["base_front"], xmax, color=ORANGE, lw=1.4, zorder=3)
        stair(ax, r["front"], xmax, color=BLUE, lw=2.0, zorder=4)
        ax.scatter([l for l, _ in r["front"]], [a for _, a in r["front"]], s=14, color=BLUE,
                   edgecolor=SURFACE, linewidth=0.8, zorder=5)
        if r["screen"]:
            ax.scatter([l for l, _, _ in r["screen"]], [a for _, a, _ in r["screen"]], s=26,
                       marker="D", facecolor="none", edgecolor=VIOLET, linewidth=1.1, zorder=6)
        ax.set_xlim(xmin, xmax)
        ax.grid(True, color="#e7e6df", lw=0.6, zorder=0)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(labelsize=7.5)
        ax.set_title(f"{r['bench']} ({r['category']}): smallest {fmt(r['smallest'])}, "
                     f"v2b {fmt(r['base_smallest'])}"
                     + (f"; best line to {beyond[-1][1]}/{beyond[-1][0]}" if beyond else ""),
                     loc="left", fontsize=9.5)
    for ax in axes[-1]:
        ax.set_xlabel("levels")
    for ax in axes[:, 0]:
        ax.set_ylabel("AND nodes")
    handles = [Line2D([], [], color=BLUE, lw=2, marker="o", ms=4, label="this round (screen roots + v2b search)"),
               Line2D([], [], color=ORANGE, lw=1.4, label="v2b, same search without the screen"),
               Line2D([], [], color=INK_SECONDARY, lw=1.4, ls=(0, (5, 3)), label="contest best line (reference)"),
               Line2D([], [], color=MUTED, lw=1.0, label="teammates' inputs"),
               Line2D([], [], color=VIOLET, marker="D", ls="", mfc="none", label="structure-screen roots")]
    H = fig.get_figheight()
    fig.suptitle("One area round with the structure screen: 15 test circuits, 1800 s or convergence",
                 x=0.01, y=1 - 0.15 / H, ha="left", va="top", fontsize=12, fontweight="bold")
    fig.text(0.01, 1 - 0.47 / H, "Each line is a front (fewest ANDs at each depth). "
             "Runs include their verified shallower results. Log scale where areas span more than 3x.",
             color=INK_SECONDARY, va="top")
    fig.legend(handles=handles, loc="upper left", ncols=5, frameon=False, fontsize=8.5,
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
        n = lanes(run["actions"])
        final = {n_["id"] for n_ in front_nodes(run["nodes"])}
        for a in run["actions"]:
            s, e = float(a["start"]) / 60, float(a["end"]) / 60
            screen = run["by_id"][a["node"]]["lineage"] == "screen"
            ax.barh(a["lane_no"], e - s, left=s, height=0.66, color=KINDS[kind_of(a["action"])][0],
                    edgecolor=SURFACE, linewidth=0.5, hatch="////" if screen else None, zorder=2)
            if a["child"] and a["child"] in final:
                ax.scatter(e, a["lane_no"], s=18, color=INK, edgecolor=SURFACE, linewidth=0.7, zorder=4)
        ax.set_yticks(range(n), [f"w{k + 1}" for k in range(n)], fontsize=7)
        ax.set_ylim(n - 0.4, -0.6)
        ax.set_xlim(0, DEADLINE / 60)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.tick_params(labelsize=7.5, length=0)
        ax.set_title(f"{r['bench']} ({r['category']}): {r['actions']} actions, ended at "
                     f"{r['end'] / 60:.1f} min ({'converged' if r['converged'] else 'time limit'}), "
                     f"{100 * r['screen_time']:.0f}% of worker time on screen-root lineages",
                     loc="left", fontsize=8.5)
        for series, color, ls, lw in ((r["base_q"], ORANGE, "-", 1.2), (r["q"], BLUE, "-", 1.7)):
            t = [p[0] / 60 for p in series] + [DEADLINE / 60]
            v = [1e3 * p[1] for p in series]
            qa.step(t, v + [v[-1]], where="post", color=color, lw=lw, ls=ls)
        qa.set_xlim(0, DEADLINE / 60)
        for side in ("top", "right"):
            qa.spines[side].set_visible(False)
        qa.tick_params(labelsize=7)
        qa.grid(True, axis="y", color="#e7e6df", lw=0.6)
        if row == 0:
            qa.set_title("dQ x 1e3 over time (against the inputs)", loc="left", fontsize=8.5)
    axes[-1][0].set_xlabel("minutes")
    axes[-1][1].set_xlabel("minutes")
    handles = [Patch(color=c, label=l) for c, l in KINDS.values()]
    handles += [Patch(facecolor="#ffffff", edgecolor=INK_SECONDARY, hatch="////",
                      label="action on a screen-root lineage"),
                Line2D([], [], marker="o", ls="", color=INK, label="result on the final front"),
                Line2D([], [], color=BLUE, lw=1.7, label="dQ: this round"),
                Line2D([], [], color=ORANGE, lw=1.2, label="dQ: v2b")]
    H = fig.get_figheight()
    fig.suptitle("What every worker did in the area round, and when", x=0.01, y=1 - 0.15 / H,
                 ha="left", va="top", fontsize=12, fontweight="bold")
    fig.legend(handles=handles, loc="upper left", ncols=4, frameon=False, fontsize=8,
               bbox_to_anchor=(0.0, 1 - 0.5 / H))
    fig.tight_layout(rect=(0, 0, 1, 1 - 1.05 / H), h_pad=0.9)
    fig.savefig(out / "process.png", dpi=130)
    plt.close(fig)


def collect(benches=None):
    cat = {b: r["category"] for b, r in lib.split_rows().items()}
    order = {"small": 0, "medium": 1, "large": 2}
    done = [b for b in (benches or TEST) if (ROUND / b / "round1/area/nodes.csv").exists()]
    done.sort(key=lambda b: (order.get(cat[b], 9), b))
    return [circuit(b, cat[b]) for b in done]


def main():
    results = collect(sys.argv[1:] or None)
    out = REPO / "area/charts/area_round"
    out.mkdir(parents=True, exist_ok=True)
    head, table = write_tables(results, out)
    chart_curves(results, out)
    chart_process(results, out)
    for row in table:
        print(" | ".join(str(c) for c in row))
    print(out / "summary.md")


if __name__ == "__main__":
    main()
