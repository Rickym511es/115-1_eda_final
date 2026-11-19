#!/usr/bin/env python3
"""Draw charts of the area-optimization results for one sample set.

Reads the CSV files the strategy scripts wrote for that set, and the contest's best known
results in results/pareto_tables. A strategy whose CSV is missing is left out.

Charts, written to area/charts/<set>/:

    strategies.png     AND count and levels after each strategy, as a share of the input
    heatmap.png        AND nodes removed by each strategy, for every benchmark
    contribution.png   which command removed how many AND nodes, in the two SAT-based
                       strategies (refine.py, then minarea.py continuing from it)
    tradeoff.png       one panel per benchmark: levels against AND count for the input and
                       the two SAT-based strategies, with the best known results behind them
    gap.png            our AND count divided by the best known one: at the same depth or less
                       for refine.py, at any depth for minarea.py

The sets are "best" (area/samples_best, results in area/out_best; the default) and
"plain" (area/samples, results in area/out).

Needs matplotlib. It is installed for the Windows Python on this machine but not inside
Ubuntu, so run it from a Windows terminal in the repository root:

    python area/plot_results.py
    python area/plot_results.py --set plain
"""

import argparse
import csv
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
SETS = {
    "best": (REPO / "area" / "out_best", "strong samples (area/samples_best)"),
    "plain": (REPO / "area" / "out", "plain samples (area/samples)"),
}
# (label, short label for narrow columns, CSV file), in the order they were developed.
STRATEGIES = [
    ("Best single operation", "Best single\noperation", "baseline.csv"),
    ("Greedy 1", "Greedy 1", "greedy_h1.csv"),
    ("Greedy 2", "Greedy 2", "greedy_h2.csv"),
    ("deepsyn", "deepsyn", "deepsyn.csv"),
    ("Rebuild + deepsyn", "Rebuild +\ndeepsyn", "rebuild.csv"),
    ("Depth-bounded refine", "Depth-bounded\nrefine", "refine.csv"),
    ("Area only", "Area only", "minarea.csv"),
]
FINAL = [("Depth-bounded refine", "refine.csv"), ("Area only", "minarea.csv")]

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
BLUE = "#2a78d6"
ORANGE = "#eb6834"
AQUA = "#1baf7a"
FINAL_COLORS = {"Depth-bounded refine": BLUE, "Area only": ORANGE}
# Commands of the SAT-based strategies, and the step names in their CSVs that belong to them.
COMMANDS = [
    ("&rrr2", ("rrr2",), BLUE),
    ("&eslim3", ("eslim3",), ORANGE),
    ("&transduction / &transtoch", ("transduction", "transtoch"), AQUA),
]
RAMP = LinearSegmentedColormap.from_list(
    "blue", ["#f4f8fe", "#cde2fb", "#86b6ef", "#3987e5", "#256abf", "#184f95", "#0d366b"])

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
    if not path.is_file():
        return []
    with open(path, newline="") as handle:
        return list(csv.DictReader(handle))


def load_inputs(out_dir):
    """{benchmark: (and, lev)} of the input AIGs."""
    return {row["benchmark"]: (int(row["and"]), int(row["lev"]))
            for row in read_rows(out_dir / "baseline.csv") if row["stage"] == "raw"}


def load_strategy(out_dir, name):
    """{benchmark: (and, lev)} of one strategy's verified results."""
    rows = read_rows(out_dir / name)
    result = {}
    if name == "baseline.csv":
        # The best of the four single operations, per benchmark.
        for row in rows:
            if row["stage"] == "raw" or not row["and"]:
                continue
            point = (int(row["and"]), int(row["lev"]))
            if row["benchmark"] not in result or point < result[row["benchmark"]]:
                result[row["benchmark"]] = point
        return result
    for row in rows:
        if row.get("and") and row.get("cec") in ("ok", "skipped"):
            result[row["benchmark"]] = (int(row["and"]), int(row["lev"]))
    return result


def load_steps(out_dir, name):
    """{benchmark: steps string} from refine.csv or minarea.csv."""
    return {row["benchmark"]: row["steps"] for row in read_rows(out_dir / name)
            if row.get("steps")}


def load_best_known(benchmark):
    """[(level, and), ...] of the contest's best known results, by increasing level."""
    path = REPO / "results" / "pareto_tables" / f"{benchmark}.txt"
    points = []
    if path.is_file():
        for line in open(path):
            match = re.match(r"\s*(\d+)\s.*?(\d+)\s*$", line)
            if match:
                points.append((int(match.group(1)), int(match.group(2))))
    return sorted(points)


def best_known_within(benchmark, level):
    """Smallest best known AND count among results with at most `level` levels."""
    sizes = [size for lev, size in load_best_known(benchmark) if lev <= level]
    return min(sizes) if sizes else None


def complete_strategies(out_dir, inputs):
    """[(label, short label, results)] of the strategies with a result for every input."""
    shown = []
    for label, short, name in STRATEGIES:
        results = load_strategy(out_dir, name)
        if inputs and all(b in results for b in inputs):
            shown.append((label, short, results))
    return shown


def command_gains(steps):
    """AND nodes removed by each command group along one steps string."""
    gains = {label: 0 for label, _, _ in COMMANDS}
    previous = None
    for part in steps.split(" -> "):
        match = re.match(r"(\w+)(?:\([^)]*\))? (\d+)/(\d+)$", part)
        if not match:
            continue
        name, size = match.group(1), int(match.group(2))
        if name == "start":
            previous = size
            continue
        for label, names, _ in COMMANDS:
            if name in names and previous is not None:
                gains[label] += previous - size
        previous = size
    return gains


def nice_log_ticks(low, high):
    """A few round tick values between low and high for a log axis."""
    for multipliers in ((1, 1.5, 2, 3, 5, 7), (1, 2, 5), (1,)):
        ticks = []
        power = 10 ** int(f"{low:e}".split("e")[1])
        while power <= high * 10:
            ticks += [m * power for m in multipliers if low <= m * power <= high]
            power *= 10
        if len(ticks) <= 5:
            return ticks
    return ticks


def style_axes(ax, grid_axis):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    if grid_axis:
        ax.grid(axis=grid_axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)


def headline(fig, title, subtitle, top=0.9):
    fig.suptitle(title, x=0.01, ha="left", fontsize=12, fontweight="bold")
    fig.text(0.01, top, subtitle, color=INK_SECONDARY, va="top")


def chart_strategies(out_dir, title, path):
    """Mean share of the input's AND count and levels after each strategy."""
    inputs = load_inputs(out_dir)
    shown = complete_strategies(out_dir, inputs)
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.6), sharey=True)
    panels = ((0, "AND nodes, % of the input AIG"), (1, "levels, % of the input AIG"))
    for ax, (index, xlabel) in zip(axes, panels):
        all_shares = [[100 * results[b][index] / inputs[b][index] for b in inputs]
                      for _, _, results in shown]
        largest = max(100, *(max(shares) for shares in all_shares))
        for row, shares in enumerate(all_shares):
            mean = sum(shares) / len(shares)
            ax.barh(row, mean, height=0.46, color=BLUE, zorder=2)
            ax.scatter(shares, [row + 0.37] * len(shares), s=13, color=MUTED,
                       edgecolor=SURFACE, linewidth=0.6, zorder=3)
            # Right of the bar, and right of the 100% line when the bar ends near it.
            spot = 100 if 0 <= 100 - mean < largest * 0.075 else mean
            ax.text(spot + largest * 0.012, row, f"{mean:.1f}%", va="center", ha="left",
                    fontsize=8.5, color=INK)
        ax.axvline(100, color=INK_SECONDARY, linewidth=1, zorder=4)
        ax.set_xlim(0, largest * 1.16)
        ax.set_xlabel(xlabel)
        style_axes(ax, "x")
        ax.spines["bottom"].set_visible(False)
    axes[0].set_yticks(range(len(shown)), [label for label, _, _ in shown])
    axes[0].set_ylim(len(shown) - 0.4, -0.75)
    axes[0].set_title("Area", loc="left", fontsize=10)
    axes[1].set_title("Depth", loc="left", fontsize=10)
    headline(fig, f"Area and depth after each strategy - {title}",
             "Bar and figure: mean over the ten AIGs. Grey dots: the individual AIGs. "
             "Dark line: the input (100%). Lower is better in both panels.")
    fig.tight_layout(rect=(0, 0, 1, 0.88), w_pad=4)
    fig.savefig(path, dpi=170)
    plt.close(fig)
    return shown


def chart_heatmap(out_dir, title, path):
    """AND nodes removed, % of the input, for every benchmark and strategy."""
    inputs = load_inputs(out_dir)
    shown = complete_strategies(out_dir, inputs)
    benchmarks = sorted(inputs, key=lambda b: inputs[b][0])
    values = [[100 - 100 * results[b][0] / inputs[b][0] for _, _, results in shown]
              for b in benchmarks]
    top = max(max(row) for row in values)
    fig, ax = plt.subplots(figsize=(9.5, 5.4))
    mesh = ax.pcolormesh(values, cmap=RAMP, vmin=0, vmax=top, edgecolors=SURFACE,
                         linewidth=2)
    for row, line in enumerate(values):
        for column, value in enumerate(line):
            text = f"{value:.1f}" if value < 9.95 else f"{value:.0f}"
            dark = value > 0.55 * top
            ax.text(column + 0.5, row + 0.5, text, ha="center", va="center", fontsize=8.5,
                    color="#ffffff" if dark else INK)
    ax.set_xticks([c + 0.5 for c in range(len(shown))], [short for _, short, _ in shown])
    ax.set_yticks([r + 0.5 for r in range(len(benchmarks))],
                  [f"{b}  ({inputs[b][0]:,})" for b in benchmarks])
    ax.xaxis.tick_top()
    ax.invert_yaxis()
    for side in ax.spines.values():
        side.set_visible(False)
    ax.tick_params(length=0)
    bar = fig.colorbar(mesh, ax=ax, fraction=0.03, pad=0.02)
    bar.outline.set_visible(False)
    bar.ax.tick_params(length=0)
    bar.set_label("AND nodes removed, % of the input")
    headline(fig, f"AND nodes removed by each strategy - {title}",
             "Each cell: % of the input's AND nodes removed (darker = more). In brackets: "
             "the input's AND count.", top=0.935)
    fig.tight_layout(rect=(0, 0, 1, 0.9))
    fig.savefig(path, dpi=170)
    plt.close(fig)


def chart_contribution(out_dir, title, path):
    """AND nodes removed by each command in refine.py and in minarea.py after it."""
    inputs = load_inputs(out_dir)
    benchmarks = sorted(inputs, key=lambda b: inputs[b][0])
    panels = [("Depth-bounded refine (starting from the input)", "refine.csv"),
              ("Area only (continuing from the refine result)", "minarea.csv")]
    panels = [(label, load_steps(out_dir, name)) for label, name in panels]
    panels = [(label, steps) for label, steps in panels if steps]
    if not panels:
        return
    fig, axes = plt.subplots(1, len(panels), figsize=(11.5, 5), sharey=True, squeeze=False)
    axes = axes[0]
    largest = 0
    for ax, (label, steps) in zip(axes, panels):
        for row, benchmark in enumerate(benchmarks):
            if benchmark not in steps:
                continue
            gains = command_gains(steps[benchmark])
            left = 0
            for command, _, color in COMMANDS:
                share = 100 * gains[command] / inputs[benchmark][0]
                if share > 0:
                    ax.barh(row, share, left=left, height=0.5, color=color,
                            edgecolor=SURFACE, linewidth=1.2, zorder=2)
                left += share
            largest = max(largest, left)
            ax.text(left + 0.4, row, f"{left:.1f}%", va="center", ha="left", fontsize=8,
                    color=INK)
        ax.set_title(label, loc="left", fontsize=10)
        ax.set_xlabel("AND nodes removed, % of the input AIG")
        style_axes(ax, "x")
        ax.spines["bottom"].set_visible(False)
    for ax in axes:
        ax.set_xlim(0, largest * 1.15)
    axes[0].set_yticks(range(len(benchmarks)), benchmarks)
    axes[0].invert_yaxis()
    handles = [Patch(color=color, label=command) for command, _, color in COMMANDS]
    fig.legend(handles=handles, loc="upper right", ncols=len(handles), frameon=False,
               bbox_to_anchor=(0.995, 0.965))
    headline(fig, f"Which command removed the AND nodes - {title}",
             "Summed over all rounds. Both panels are measured against the original input, "
             "so the right panel's bars add to the left panel's.", top=0.905)
    fig.tight_layout(rect=(0, 0, 1, 0.87), w_pad=3)
    fig.savefig(path, dpi=170)
    plt.close(fig)


def chart_tradeoff(out_dir, title, path):
    """Levels against AND count per benchmark, with the best known results behind."""
    inputs = load_inputs(out_dir)
    finals = [(label, load_strategy(out_dir, name)) for label, name in FINAL]
    finals = [(label, results) for label, results in finals if results]
    benchmarks = sorted(inputs, key=lambda b: inputs[b][0])
    columns = 5
    lines = -(-len(benchmarks) // columns)
    fig, axes = plt.subplots(lines, columns, figsize=(13, 2.9 * lines + 0.9), squeeze=False)
    for ax in axes.flat:
        ax.set_visible(False)
    for ax, benchmark in zip(axes.flat, benchmarks):
        ax.set_visible(True)
        known = load_best_known(benchmark)
        if known:
            ax.step([lev for lev, _ in known], [size for _, size in known], where="post",
                    color=AXIS, linewidth=2, zorder=2)
        size, level = inputs[benchmark]
        ax.scatter([level], [size], s=52, color=INK_SECONDARY, edgecolor=SURFACE,
                   linewidth=1.5, zorder=4)
        for label, results in finals:
            if benchmark in results:
                size, level = results[benchmark]
                ax.scatter([level], [size], s=52, color=FINAL_COLORS[label],
                           edgecolor=SURFACE, linewidth=1.5, zorder=5)
        ax.set_xscale("log")
        ax.set_yscale("log")
        x_low, x_high = ax.get_xlim()
        y_low, y_high = ax.get_ylim()
        ax.xaxis.set_major_locator(FixedLocator(nice_log_ticks(x_low, x_high)))
        ax.xaxis.set_minor_locator(NullLocator())
        ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
        ax.yaxis.set_major_locator(FixedLocator(nice_log_ticks(y_low, y_high)))
        ax.yaxis.set_minor_locator(NullLocator())
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.0f}"))
        ax.set_title(benchmark, loc="left", fontsize=10, color=INK)
        style_axes(ax, "both")
    for ax in axes[-1]:
        ax.set_xlabel("levels (log scale)")
    for line in axes:
        line[0].set_ylabel("AND nodes (log scale)")
    handles = [Line2D([], [], color=AXIS, linewidth=2, label="Best known, per level"),
               Line2D([], [], marker="o", linestyle="", color=INK_SECONDARY, markersize=7,
                      label="Input AIG")]
    handles += [Line2D([], [], marker="o", linestyle="", color=FINAL_COLORS[label],
                       markersize=7, label=label) for label, _ in finals]
    fig.legend(handles=handles, loc="upper right", ncols=len(handles), frameon=False,
               bbox_to_anchor=(0.995, 0.965))
    headline(fig, f"Area against depth - {title}",
             "Each panel has its own scales. Down is smaller, left is shallower. Where a "
             "strategy changed nothing, its point covers the input's.", top=0.935)
    fig.tight_layout(rect=(0, 0, 1, 0.91))
    fig.savefig(path, dpi=170)
    plt.close(fig)


def chart_gap(out_dir, title, path):
    """Our AND count divided by the best known one."""
    inputs = load_inputs(out_dir)
    benchmarks = sorted(inputs, key=lambda b: inputs[b][0])
    finals = [(label, load_strategy(out_dir, name)) for label, name in FINAL]
    finals = [(label, results) for label, results in finals if results]
    fig, ax = plt.subplots(figsize=(9, 5.4))
    height = 0.36
    for index, (label, results) in enumerate(finals):
        offset = (index - (len(finals) - 1) / 2) * (height + 0.04)
        for row, benchmark in enumerate(benchmarks):
            if benchmark not in results:
                continue
            size, level = results[benchmark]
            # The depth-bounded strategy is compared at its own depth; the area-only one
            # ignores depth, so it is compared with the smallest known AIG.
            best = best_known_within(benchmark, level if label != "Area only" else 10**6)
            if best is None:
                continue
            ratio = size / best
            ax.barh(row + offset, ratio, height=height, color=FINAL_COLORS[label], zorder=2)
            ax.text(ratio + 0.04, row + offset, f"{ratio:.2f}x", va="center", ha="left",
                    fontsize=8, color=INK)
    ax.axvline(1, color=INK_SECONDARY, linewidth=1, zorder=3)
    ax.set_yticks(range(len(benchmarks)), benchmarks)
    ax.invert_yaxis()
    ax.set_xlim(0, ax.get_xlim()[1] + 0.35)
    ax.set_xlabel("our AND count / best known AND count")
    style_axes(ax, "x")
    ax.spines["bottom"].set_visible(False)
    handles = [Line2D([], [], marker="s", linestyle="", color=FINAL_COLORS[label],
                      markersize=8, label=label) for label, _ in finals]
    fig.legend(handles=handles, loc="upper right", ncols=len(handles), frameon=False,
               bbox_to_anchor=(0.995, 0.965))
    headline(fig, f"Distance from the best known result - {title}",
             "1.00x = equal to the contest's best known AIG. Depth-bounded refine: the best "
             "one no deeper than ours.\nArea only: the smallest one at any depth. Benchmarks "
             "are ordered by input size.", top=0.915)
    fig.tight_layout(rect=(0, 0, 1, 0.84))
    fig.savefig(path, dpi=170)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description="Draw charts of the area results.")
    parser.add_argument("--set", choices=sorted(SETS), default="best",
                        help="which sample set to chart (default: best)")
    args = parser.parse_args()
    out_dir, title = SETS[args.set]
    charts = REPO / "area" / "charts" / args.set
    charts.mkdir(parents=True, exist_ok=True)

    shown = chart_strategies(out_dir, title, charts / "strategies.png")
    chart_heatmap(out_dir, title, charts / "heatmap.png")
    chart_contribution(out_dir, title, charts / "contribution.png")
    chart_tradeoff(out_dir, title, charts / "tradeoff.png")
    chart_gap(out_dir, title, charts / "gap.png")

    inputs = load_inputs(out_dir)
    print(f"{'strategy':<24}{'AND left':>10}{'levels':>10}")
    for label, _, results in shown:
        area = sum(results[b][0] / inputs[b][0] for b in inputs) / len(inputs)
        depth = sum(results[b][1] / inputs[b][1] for b in inputs) / len(inputs)
        print(f"{label:<24}{100 * area:>9.1f}%{100 * depth:>9.1f}%")
    for path in sorted(charts.glob("*.png")):
        print(path.relative_to(REPO))


if __name__ == "__main__":
    main()
