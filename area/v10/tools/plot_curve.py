#!/usr/bin/env python3
"""Charts of one run of area/v10/curve.py.

Reads nodes.csv and actions.csv of a run, and the contest's best known results, and
writes into the run folder:

    curve.png      the input curve and the final curve, with the best known curve behind
    progress.png   every action over time, and where the time and the savings went

Needs matplotlib (installed for the Windows Python on this machine, not inside Ubuntu):

    python area/v10/tools/plot_curve.py area/v10/data/curves/ex204/run
"""

import argparse
import csv
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
BLUE = "#2a78d6"
ORANGE = "#eb6834"
KINDS = [("&rrr2 (all variants)", "#2a78d6"), ("&eslim3", "#eb6834"),
         ("clean-up / transduction", "#1baf7a"), ("extend / try", "#eda100"),
         ("ladder", "#6250d6")]
VIOLET = "#6250d6"

plt.rcParams.update({
    "font.family": ["Segoe UI", "DejaVu Sans", "sans-serif"],
    "font.size": 9,
    "figure.facecolor": SURFACE,
    "axes.facecolor": SURFACE,
    "savefig.facecolor": SURFACE,
    "axes.edgecolor": AXIS,
    "axes.labelcolor": INK_SECONDARY,
    "text.color": INK,
    "xtick.color": MUTED,
    "ytick.color": MUTED,
    "xtick.labelcolor": INK_SECONDARY,
    "ytick.labelcolor": INK_SECONDARY,
    "axes.linewidth": 0.8,
})


def read_rows(path):
    with open(path, newline="") as handle:
        return list(csv.DictReader(handle))


def best_known(benchmark):
    points = []
    for line in open(REPO / "results" / "pareto_tables" / f"{benchmark}.txt"):
        match = re.match(r"\s*(\d+)\s.*?(\d+)\s*$", line)
        if match:
            points.append((int(match.group(1)), int(match.group(2))))
    return sorted(points)


def kind_of(action):
    """Group the action kinds of a run into the chart's categories."""
    if action.startswith("rrr2"):
        return "&rrr2 (all variants)"
    if action.startswith("eslim3"):
        return "&eslim3"
    if action in ("cleanup", "transduction"):
        return "clean-up / transduction"
    if action.startswith("extend") or action == "try":
        return "extend / try"
    if action.startswith("ladder"):
        return "ladder"
    return action


def style(ax, grid="both"):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.grid(axis=grid, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)


def staircase(points):
    """x, y of a curve drawn as steps between its points (levels, ands)."""
    points = sorted(points)
    xs, ys = [], []
    for index, (level, size) in enumerate(points):
        xs.append(level)
        ys.append(size)
        if index + 1 < len(points):
            xs.append(points[index + 1][0])
            ys.append(size)
    return xs, ys


def chart_curve(run, benchmark, nodes):
    inputs = [(int(n["lev"]), int(n["and"])) for n in nodes if n["status"].startswith("input")]
    inputs = [p for p in inputs if not any(q[0] <= p[0] and q[1] <= p[1] and q != p
                                           for q in inputs)]
    front = [(int(n["lev"]), int(n["and"])) for n in nodes if "(front)" in n["status"]]
    seeds = [(int(n["lev"]), int(n["and"])) for n in nodes
             if "(front)" in n["status"] and n["action"].startswith(("ladder", "extend"))]
    # Trial points still alive: not beaten (or matched) by a point of the result curve.
    trials = [(int(n["lev"]), int(n["and"])) for n in nodes if n["status"] == "trial"]
    trials = [t for t in trials if not any(f[0] <= t[0] and f[1] <= t[1] for f in front)]
    levels = [p[0] for p in inputs + front + trials]
    low, high = min(levels) - 2, max(levels) + 6
    known = [p for p in best_known(benchmark) if p[0] <= high]

    fig, ax = plt.subplots(figsize=(9, 5.4))
    if known:
        xs, ys = staircase(known)
        ax.plot(xs + [high], ys + [ys[-1]], color=AXIS, linewidth=2, zorder=1)
    xs, ys = staircase(inputs)
    ax.plot(xs + [high], ys + [ys[-1]], color=INK_SECONDARY, linewidth=1.2, zorder=2)
    ax.scatter(*zip(*inputs), s=40, color=INK_SECONDARY, edgecolor=SURFACE, linewidth=1.5,
               zorder=3)
    xs, ys = staircase(front)
    ax.plot(xs + [high], ys + [ys[-1]], color=BLUE, linewidth=2, zorder=4)
    ax.scatter(*zip(*front), s=48, color=BLUE, edgecolor=SURFACE, linewidth=1.5, zorder=5)
    if seeds:
        ax.scatter(*zip(*seeds), s=60, marker="D", color=VIOLET, edgecolor=SURFACE,
                   linewidth=1.5, zorder=6)
    for index, (level, size) in enumerate(sorted(front)):
        ax.annotate(f"{size}/{level}", (level, size), textcoords="offset points",
                    xytext=(4, -14) if index % 2 == 0 else (4, 8),
                    fontsize=8, color=INK)
    if trials:
        ax.scatter(*zip(*trials), s=44, facecolor=SURFACE, edgecolor=ORANGE, linewidth=1.5,
                   zorder=5)
    ax.set_xlim(low, high)
    ax.set_xlabel("levels")
    ax.set_ylabel("AND nodes")
    style(ax)
    handles = [Line2D([], [], color=AXIS, linewidth=2, label="Best known (contest)"),
               Line2D([], [], color=INK_SECONDARY, marker="o", label="Input curve"),
               Line2D([], [], color=BLUE, marker="o", linewidth=2, label="Result curve")]
    if seeds:
        handles.append(Line2D([], [], marker="D", linestyle="", color=VIOLET,
                              label="From a depth-relaxed run (ladder / extend)"))
    if trials:
        handles.append(Line2D([], [], marker="o", linestyle="", markerfacecolor=SURFACE,
                              markeredgecolor=ORANGE, label="Trial point (not yet accepted)"))
    fig.legend(handles=handles, loc="upper right", ncols=len(handles), frameon=False,
               bbox_to_anchor=(0.995, 0.955), fontsize=8.5)
    fig.suptitle(f"{benchmark}: input curve and result curve", x=0.01, ha="left",
                 fontsize=12, fontweight="bold")
    fig.text(0.01, 0.905, "Each curve is drawn as steps: at a given depth, the smallest AIG "
             "that is no deeper. Numbers: ANDs/levels of the result points.",
             color=INK_SECONDARY, va="top")
    fig.tight_layout(rect=(0, 0, 1, 0.86))
    fig.savefig(run / "curve.png", dpi=170)
    plt.close(fig)


def chart_progress(run, benchmark, nodes, actions):
    fig, (ax, bars) = plt.subplots(1, 2, figsize=(12, 4.8),
                                   gridspec_kw={"width_ratios": [2.2, 1]})
    for label, color in KINDS:
        rows = [a for a in actions if kind_of(a["action"]) == label and a["after"]]
        if rows:
            ax.scatter([int(a["end"]) / 60 for a in rows],
                       [int(a["after"].split("/")[0]) for a in rows], s=22, color=color,
                       edgecolor=SURFACE, linewidth=0.8, zorder=3, label=label)
    accepted = sorted((float(n["created"]), int(n["and"])) for n in nodes
                      if n["status"].split(" ")[0] != "dominated")
    times, best, current = [], [], None
    for created, size in accepted:
        current = size if current is None else min(current, size)
        times.append(created / 60)
        best.append(current)
    end = max(int(a["end"]) for a in actions) / 60 if actions else times[-1]
    ax.step(times + [end], best + [best[-1]], where="post", color=INK_SECONDARY,
            linewidth=1.5, zorder=2, label="smallest AIG so far")
    ax.set_xlabel("minutes")
    ax.set_ylabel("AND nodes of the result")
    ax.set_title("Every action over time", loc="left", fontsize=10)
    ax.legend(frameon=False, fontsize=8, loc="upper right")
    style(ax)

    labels, minutes, saved = [], [], []
    for label, color in KINDS:
        rows = [a for a in actions if kind_of(a["action"]) == label]
        if not rows:
            continue
        labels.append(label)
        minutes.append(sum(int(a["end"]) - int(a["start"]) for a in rows) / 60)
        saved.append(sum(int(a["before"].split("/")[0]) - int(a["after"].split("/")[0])
                         for a in rows if a["after"] and a["outcome"].startswith(
                             ("pressed", "accepted", "ladder", "trial"))))
    rows = range(len(labels))
    colors = [dict(KINDS)[label] for label in labels]
    bars.barh(rows, minutes, height=0.5, color=colors, zorder=2)
    for row, (spent, nodes_saved) in enumerate(zip(minutes, saved)):
        bars.text(spent + max(minutes) * 0.02, row,
                  f"{spent:.0f} min, {nodes_saved} ANDs saved", va="center", fontsize=8)
    bars.set_yticks(list(rows), labels)
    bars.invert_yaxis()
    bars.set_xlim(0, max(minutes) * 1.9)
    bars.set_xlabel("worker minutes")
    bars.set_title("Where the time went", loc="left", fontsize=10)
    style(bars, "x")
    fig.suptitle(f"{benchmark}: how the run spent its time", x=0.01, ha="left", fontsize=12,
                 fontweight="bold")
    fig.text(0.01, 0.905, "Left: the size of the AIG each action produced, coloured by "
             "action. Right: worker minutes per action and AND nodes they removed "
             "from the point they worked on.", color=INK_SECONDARY, va="top")
    fig.tight_layout(rect=(0, 0, 1, 0.86), w_pad=3)
    fig.savefig(run / "progress.png", dpi=170)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description="Charts of one run of area/v10/curve.py.")
    parser.add_argument("run", type=Path, help="the run folder (with nodes.csv)")
    args = parser.parse_args()
    run = args.run.resolve()
    nodes = read_rows(run / "nodes.csv")
    actions = read_rows(run / "actions.csv")
    benchmark = re.search(r"ex\d{3}", str(run)).group(0)
    chart_curve(run, benchmark, nodes)
    chart_progress(run, benchmark, nodes, actions)
    print(run / "curve.png")
    print(run / "progress.png")


if __name__ == "__main__":
    main()
