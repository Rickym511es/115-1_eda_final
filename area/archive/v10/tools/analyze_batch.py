#!/usr/bin/env python3
"""Results of a batch of curve.py runs (see run_batch.py): scores, tables and charts.

For every benchmark that has a run called --name, it compares the input curve (the input
AIGs no other input beats), the result curve (front/) and the contest's best known curve
(results/pareto_tables), and writes

    area/v10/data/curves/<name>_summary.csv   one row per benchmark (see FIELDS)
    area/v10/charts/<name>/overview.png       input, result and best-known curve per benchmark
    area/v10/charts/<name>/scores.png         contest score of the input and of the result
    area/v10/charts/<name>/gains.png          area change at the same depth, and where it came from

The score is the contest's (the same formula as delay_1126/select_inputs.py): for every
level L of the best known table, 100 * best / (our smallest AIG within L levels), at most
100, and 0 when we have no AIG within L levels; averaged over the levels.

Needs matplotlib (Windows Python):

    python area/v10/tools/analyze_batch.py --name team
"""

import argparse
import csv
import math
import re
import statistics
from pathlib import Path

from plot_curve import (AXIS, BLUE, GRID, INK, INK_SECONDARY, MUTED, ORANGE, SURFACE, plt,
                        staircase, style)
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator

REPO = Path(__file__).resolve().parents[3]
CURVES = REPO / "area" / "v10" / "data" / "curves"
CATEGORIES = ("small", "medium", "large")
FIELDS = ["benchmark", "category", "inputs", "input_curve", "result_curve", "best_known_min",
          "score_input", "score_result", "same_depth_median", "same_depth_best",
          "fast_end", "min_area", "actions", "press_waste", "cec"]


def load_vbs(benchmark):
    vbs = {}
    for line in open(REPO / "results" / "pareto_tables" / f"{benchmark}.txt"):
        fields = line.split()
        if fields and fields[0].isdigit():
            vbs[int(fields[0])] = int(fields[-1])
    return vbs


def score(points, vbs):
    """The contest score of a set of (levels, ands) points against the best known table."""
    total = 0
    for level, best in vbs.items():
        within = [a for l, a in points if l <= level]
        total += min(100, 100 * best // min(within)) if within else 0
    return total / len(vbs)


def pareto(points):
    return sorted(p for p in set(points)
                  if not any(q[0] <= p[0] and q[1] <= p[1] and q != p for q in points))


def smallest_within(points, level):
    within = [a for l, a in points if l <= level]
    return min(within) if within else None


def fmt(points):
    return " ".join(f"{a}/{l}" for l, a in sorted(points))


def category_of(benchmark):
    for category in CATEGORIES:
        if (REPO / "out" / category / benchmark).is_dir():
            return category
    return "other"


def kind_of(action):
    if action.startswith("rrr2"):
        return "&rrr2"
    if action.startswith("eslim3"):
        return "&eslim3"
    if action == "transduction":
        return "&transduction"
    if action.startswith("pull"):
        return "pull (version 8)"
    return "extend / ladder / try"


def size_of(text):
    match = re.match(r"(\d+)/(\d+)", text or "")
    return (int(match.group(2)), int(match.group(1))) if match else None


def analyze(benchmark, run):
    nodes = list(csv.DictReader(open(run / "nodes.csv")))
    actions = list(csv.DictReader(open(run / "actions.csv")))
    inputs = pareto([(int(n["lev"]), int(n["and"])) for n in nodes
                     if n["status"].startswith("input")])
    result = sorted((int(m.group(1)), int(m.group(2))) for m in
                    (re.search(r"_L(\d+)_A(\d+)", f.stem) for f in (run / "front").glob("*.aig")))
    vbs = load_vbs(benchmark)
    known = sorted(vbs.items())
    # Area at the same depth: each input point against our smallest AIG within its levels.
    ratios = [smallest_within(result, l) / a for l, a in inputs]
    fast = min(inputs)
    small_in, small_out = min(inputs, key=lambda p: p[1]), min(result, key=lambda p: p[1])
    saved = {}
    for row in actions:
        before, after = size_of(row["before"]), size_of(row["after"])
        if before and after and after[1] < before[1]:
            kind = kind_of(row["action"])
            saved[kind] = saved.get(kind, 0) + before[1] - after[1]
    front_cec = [n["cec"] for n in nodes if "(front)" in n["status"]]
    # Press time spent on lineages that did not end in the result curve.
    by_id = {n["id"]: n for n in nodes}
    useful = set()
    for n in nodes:
        if "(front)" in n["status"]:
            while n:
                useful.add(n["id"])
                n = by_id.get(n["parent"])
    press = [(float(a["end"]) - float(a["start"]), a["target"] in useful) for a in actions
             if not a["action"].startswith(("ladder", "extend", "try", "sweep"))]
    waste = sum(t for t, ok in press if not ok) / (sum(t for t, _ in press) or 1)
    return {
        "benchmark": benchmark, "category": category_of(benchmark),
        "inputs": sum(n["status"].startswith("input") for n in nodes),
        "input_curve": fmt(inputs), "result_curve": fmt(result),
        "best_known_min": fmt([min(known, key=lambda p: p[1])]),
        "score_input": round(score(inputs, vbs), 1), "score_result": round(score(result, vbs), 1),
        "same_depth_median": round(statistics.median(ratios), 3),
        "same_depth_best": round(min(ratios), 3),
        "fast_end": f"{fast[1]}/{fast[0]} -> {smallest_within(result, fast[0])}/"
                    f"{max(l for l, a in result if l <= fast[0])}",
        "min_area": f"{small_in[1]}/{small_in[0]} -> {small_out[1]}/{small_out[0]}",
        "actions": len(actions), "press_waste": round(waste, 3),
        "cec": f"{front_cec.count('ok')}/{len(front_cec)} ok",
        # not written to the CSV
        "_inputs": inputs, "_result": result, "_known": known, "_saved": saved,
        "_ratios": ratios,
    }


def chart_overview(rows, out):
    """One column per size class, one panel per benchmark."""
    columns = list(dict.fromkeys(r["category"] for r in rows))   # rows are sorted by class
    depth = max(sum(r["category"] == c for r in rows) for c in columns)
    fig, axes = plt.subplots(depth, len(columns), figsize=(5.2 * len(columns), 3.7 * depth + 1),
                             squeeze=False)
    for ax in axes.flat:
        ax.set_visible(False)
    for c, category in enumerate(columns):
        for r, row in enumerate([x for x in rows if x["category"] == category]):
            ax = axes[r][c]
            ax.set_visible(True)
            inputs, result, known = row["_inputs"], row["_result"], row["_known"]
            levels = [l for l, _ in inputs + result]
            low, high = min(levels) - 1, max(levels) + 2
            shown = [p for p in known if p[0] <= high]
            if shown:
                xs, ys = staircase(shown)
                ax.plot(xs + [high], ys + [ys[-1]], color=AXIS, linewidth=1.8, zorder=1)
            for points, color, width in ((inputs, INK_SECONDARY, 1.1), (result, BLUE, 1.8)):
                xs, ys = staircase(points)
                ax.plot(xs + [high], ys + [ys[-1]], color=color, linewidth=width, zorder=3)
                ax.scatter(*zip(*points), s=14, color=color, edgecolor=SURFACE, linewidth=0.8,
                           zorder=4)
            for index, (level, size) in enumerate(sorted(result)):
                ax.annotate(f"{size}/{level}", (level, size), textcoords="offset points",
                            xytext=(3, 5 if index % 2 == 0 else -11), fontsize=7,
                            color=INK, zorder=6,
                            bbox=dict(facecolor=SURFACE, edgecolor="none", pad=0.6,
                                      alpha=0.85))
            ax.set_xlim(low, high)
            ax.set_ylim(0, max(a for _, a in inputs) * 1.1)
            ax.xaxis.set_major_locator(MaxNLocator(integer=True))
            ax.set_title(f"{row['benchmark']} ({category})   score {row['score_input']:.0f}"
                         f" -> {row['score_result']:.0f}", loc="left", fontsize=9.5)
            style(ax)
            ax.tick_params(labelsize=7.5)
            if c == 0:
                ax.set_ylabel("AND nodes", fontsize=8.5)
            ax.set_xlabel("levels", fontsize=8.5)
    handles = [Line2D([], [], color=AXIS, linewidth=1.8, label="best known (contest)"),
               Line2D([], [], color=INK_SECONDARY, marker="o", markersize=4, linewidth=1.1,
                      label="input curve"),
               Line2D([], [], color=BLUE, marker="o", markersize=4, linewidth=1.8,
                      label="result of curve.py")]
    fig.suptitle(f"Area strategy on {len(rows)} benchmarks",
                 x=0.01, ha="left", fontsize=12, fontweight="bold")
    fig.text(0.01, 0.94, "Steps: the smallest AIG within that many levels. Labels: ANDs/levels "
             "of the result points.\nTitle: contest score of the input and of the result "
             "(100 = best known at every level).",
             color=INK_SECONDARY, va="top")
    fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.0, 0.89), frameon=False,
               ncol=3, fontsize=9)
    fig.tight_layout(rect=(0, 0, 1, 0.85), h_pad=1.6, w_pad=1.2)
    fig.savefig(out / "overview.png", dpi=150)
    plt.close(fig)


def chart_scores(rows, out):
    fig, ax = plt.subplots(figsize=(10, 6))
    names = [r["benchmark"] for r in rows][::-1]
    for y, row in enumerate(rows[::-1]):
        a, b = row["score_input"], row["score_result"]
        ax.plot([a, b], [y, y], color=GRID, linewidth=2.4, zorder=1)
        ax.scatter([a], [y], s=46, color=INK_SECONDARY, edgecolor=SURFACE, linewidth=1.2,
                   zorder=3)
        ax.scatter([b], [y], s=56, color=BLUE, edgecolor=SURFACE, linewidth=1.2, zorder=4)
        ax.text(max(a, b) + 1.5, y, f"{a:.1f} -> {b:.1f}", va="center", fontsize=8,
                color=INK)
    ax.set_yticks(range(len(names)))
    ax.set_yticklabels([f"{n} ({next(r['category'] for r in rows if r['benchmark'] == n)})"
                        for n in names])
    ax.set_xlim(0, 112)
    ax.set_xlabel("contest score (average over the best-known levels of min(100, 100 x "
                  "best / ours))")
    style(ax, "x")
    mean_in = statistics.mean(r["score_input"] for r in rows)
    mean_out = statistics.mean(r["score_result"] for r in rows)
    ax.legend(handles=[
        Line2D([], [], marker="o", linestyle="", color=INK_SECONDARY, label="input"),
        Line2D([], [], marker="o", linestyle="", color=BLUE, label="after curve.py")],
        frameon=False, loc="lower right", fontsize=9)
    fig.suptitle("Contest score per benchmark: input curve and result",
                 x=0.01, ha="left", fontsize=12, fontweight="bold")
    fig.text(0.01, 0.905, f"Mean over the {len(rows)} benchmarks: {mean_in:.1f} -> "
             f"{mean_out:.1f}. The score uses every level, so it counts both area and delay.",
             color=INK_SECONDARY, va="top")
    fig.tight_layout(rect=(0, 0, 1, 0.88))
    fig.savefig(out / "scores.png", dpi=170)
    plt.close(fig)


def chart_gains(rows, out):
    fig, (left, right) = plt.subplots(1, 2, figsize=(13, 6))
    names = [r["benchmark"] for r in rows][::-1]
    for y, row in enumerate(rows[::-1]):
        ratios = row["_ratios"]
        left.plot([min(ratios), max(ratios)], [y, y], color=GRID, linewidth=2.4, zorder=1)
        left.scatter(ratios, [y] * len(ratios), s=16, color=MUTED, zorder=2)
        median = statistics.median(ratios)
        left.scatter([median], [y], s=60, color=BLUE, edgecolor=SURFACE, linewidth=1.2,
                     zorder=3)
        left.text(1.02, y, f"{(1 - median) * 100:.0f} %", va="center", fontsize=8,
                  color=INK)
    left.axvline(1, color=INK_SECONDARY, linewidth=1)
    left.set_xlim(0, 1.12)
    left.set_yticks(range(len(names)))
    left.set_yticklabels(names)
    left.set_xlabel("result / input AND count at the same depth")
    left.set_title("Area at the same depth (dots: each input point;\nblue: median, "
                   "label: median saving)", loc="left", fontsize=10, pad=24)
    style(left, "x")

    kinds = [("&rrr2", BLUE), ("&eslim3", ORANGE), ("&transduction", "#1baf7a"),
             ("extend / ladder / try", "#6250d6"), ("pull (version 8)", "#d1408a")]
    for y, row in enumerate(rows[::-1]):
        total = sum(row["_saved"].values()) or 1
        start = 0
        for kind, color in kinds:
            share = row["_saved"].get(kind, 0) / total
            if share:
                right.barh(y, share, left=start, color=color, height=0.62,
                           edgecolor=SURFACE, linewidth=1)
            start += share
    right.set_yticks(range(len(names)))
    right.set_yticklabels(names)
    right.set_xlim(0, 1)
    right.set_xlabel("share of all ANDs saved by improving actions")
    right.set_title("Which commands did the saving", loc="left", fontsize=10, pad=24)
    used = [(k, c) for k, c in kinds if any(r["_saved"].get(k) for r in rows)]
    right.legend(handles=[Line2D([], [], marker="s", linestyle="", color=c, label=k)
                          for k, c in used], frameon=False, fontsize=8.5, ncol=len(used),
                 loc="lower left", bbox_to_anchor=(0, 1.0), borderaxespad=0.2,
                 handletextpad=0.3, columnspacing=1.2)
    style(right, "x")
    fig.suptitle("Where the area went down", x=0.01, ha="left", fontsize=12,
                 fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    fig.savefig(out / "gains.png", dpi=170)
    plt.close(fig)


def chart_compare(rows, base, name, base_name, out, note="same time"):
    """Score and press waste of this run against a baseline run of the same benchmarks."""
    base = {r["benchmark"]: r for r in base}
    rows = [r for r in rows if r["benchmark"] in base]
    fig, (left, right) = plt.subplots(1, 2, figsize=(13, 5.6))
    names = [r["benchmark"] for r in rows][::-1]
    for y, row in enumerate(rows[::-1]):
        b = base[row["benchmark"]]
        values = (row["score_input"], b["score_result"], row["score_result"])
        left.plot([min(values), max(values)], [y, y], color=GRID, linewidth=2.4, zorder=1)
        for x, color, size in zip(values, (MUTED, INK_SECONDARY, BLUE), (40, 46, 56)):
            left.scatter([x], [y], s=size, color=color, edgecolor=SURFACE, linewidth=1.2,
                         zorder=3)
        left.text(max(values) + 1.5, y, f"{b['score_result']:.1f} -> {row['score_result']:.1f}",
                  va="center", fontsize=8, color=INK)
        for offset, value, color in ((-0.17, b["press_waste"], INK_SECONDARY),
                                     (0.17, row["press_waste"], BLUE)):
            right.barh(y + offset, value * 100, height=0.32, color=color)
            right.text(value * 100 + 1, y + offset, f"{value * 100:.0f} %", va="center",
                       fontsize=7.5, color=INK)
    for ax in (left, right):
        ax.set_yticks(range(len(names)))
        ax.set_yticklabels(names)
    left.set_xlim(0, 112)
    left.set_xlabel("contest score")
    left.set_title("Contest score", loc="left", fontsize=10)
    right.set_xlim(0, 100)
    right.set_xlabel("press time on lineages that did not end in the result curve (%)")
    right.set_title("Wasted press time", loc="left", fontsize=10)
    style(left, "x")
    style(right, "x")
    handles = [Line2D([], [], marker="o", linestyle="", color=MUTED, label="input"),
               Line2D([], [], marker="o", linestyle="", color=INK_SECONDARY, label=base_name),
               Line2D([], [], marker="o", linestyle="", color=BLUE, label=name)]
    fig.legend(handles=handles, frameon=False, ncol=3, fontsize=9, loc="upper left",
               bbox_to_anchor=(0.0, 0.9))
    mean_b = statistics.mean(base[r["benchmark"]]["score_result"] for r in rows)
    mean_r = statistics.mean(r["score_result"] for r in rows)
    fig.suptitle(f"{name} against {base_name}: same benchmarks, {note}",
                 x=0.01, ha="left", fontsize=12, fontweight="bold")
    fig.text(0.01, 0.935, f"Mean score {mean_b:.1f} -> {mean_r:.1f}.", color=INK_SECONDARY,
             va="top")
    fig.tight_layout(rect=(0, 0, 1, 0.84))
    fig.savefig(out / "compare.png", dpi=170)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--name", default="team", help="run name given to run_batch.py")
    parser.add_argument("--baseline", help="another run name to compare with (compare.png)")
    parser.add_argument("--note", default="same time",
                        help="how the two runs differ, for the title of compare.png "
                             "(default: same time)")
    args = parser.parse_args()
    rows = []
    for run in sorted(CURVES.glob(f"ex*/{args.name}")):
        if (run / "nodes.csv").is_file():
            rows.append(analyze(run.parent.name, run))
    order = {c: i for i, c in enumerate(CATEGORIES)}
    rows.sort(key=lambda r: (order.get(r["category"], 9), r["benchmark"]))
    with open(CURVES / f"{args.name}_summary.csv", "w", newline="", encoding="utf-8") as h:
        writer = csv.DictWriter(h, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    out = REPO / "area" / "v10" / "charts" / args.name
    out.mkdir(parents=True, exist_ok=True)
    chart_overview(rows, out)
    chart_scores(rows, out)
    chart_gains(rows, out)
    if args.baseline:
        base = [analyze(r["benchmark"], CURVES / r["benchmark"] / args.baseline) for r in rows
                if (CURVES / r["benchmark"] / args.baseline / "nodes.csv").is_file()]
        chart_compare(rows, base, args.name, args.baseline, out, args.note)
        for b in base:
            print(f"baseline {b['benchmark']}: score {b['score_result']}  press waste "
                  f"{b['press_waste']}  result {b['result_curve']}")
    for r in rows:
        print(f"{r['benchmark']} {r['category']:6s} score {r['score_input']:5.1f} -> "
              f"{r['score_result']:5.1f}  same depth x{r['same_depth_median']:.3f} "
              f"(best x{r['same_depth_best']:.3f})  fast end {r['fast_end']}  "
              f"min area {r['min_area']}  known min {r['best_known_min']}  "
              f"press waste {r['press_waste']}  {r['cec']}")
        print(f"      input  {r['input_curve']}\n      result {r['result_curve']}")
    print("mean score", round(statistics.mean(r["score_input"] for r in rows), 1), "->",
          round(statistics.mean(r["score_result"] for r in rows), 1))
    print(out)


if __name__ == "__main__":
    main()
