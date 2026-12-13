"""
Pareto plots of one pipeline run, read from the manifests select_inputs.py writes.

  python3 src/plot_pareto.py work                # the current run
  python3 src/plot_pareto.py work_test15_v2      # a saved run

Writes <run>/plots/pareto_overview.png (all benchmarks) and <run>/plots/<case>.png.
Curves (at most three coloured ones, plus the contest VBS in black):
  1 round : Initial, After delay, Final
  N rounds: Initial, Round 1, ..., Round N (the last N-1 rounds if there are more than 3)
Needs matplotlib in the Python that runs it (pip install matplotlib); without it the
plots are skipped with a message, the rest of the pipeline is not affected.
"""
import csv
import math
import os
import re
import sys

from abc_runner import REPO_DIR

VBS_DIR = os.path.join(REPO_DIR, "results", "pareto_tables")
COLORS = ["#257de0", "#f47230", "#00b894"]          # categorical slots 1-3
MARKERS = ["o", "s", "D"]
INK, INK2, GRID = "#191919", "#666666", "#e5e5e5"


# ------------------------------------------------------------------ data
def pareto(points):
    """Non-dominated (level, area) points, sorted by level."""
    out, best = [], math.inf
    for level, area in sorted(set(points)):
        if area < best:
            out.append((level, area))
            best = area
    return out


def load_vbs(case):
    """VBS curve [(level, area)] from results/pareto_tables/<case>.txt (VBS = last column)."""
    path = os.path.join(VBS_DIR, f"{case}.txt")
    if not os.path.exists(path):
        return []
    vbs, ends = {}, None
    for line in open(path):
        line = line.rstrip("\r\n")
        if line.startswith("Level"):
            ends = {m.end(): m.group() for m in re.finditer(r"\S+", line)}
            continue
        if ends and re.match(r"\s*\d+\s", line):
            tokens = [(m.end(), int(m.group())) for m in re.finditer(r"\d+", line)]
            for end, value in tokens[1:]:
                if ends.get(end) == "VBS":
                    vbs[tokens[0][1]] = value
    return sorted(vbs.items())


def score(points, vbs):
    if not vbs:
        return None
    total = 0
    for level, best in vbs:
        ours = [a for l, a in points if l <= level]
        total += int(100 * best / min(ours)) if ours else 0
    return total / len(vbs)


def read_manifest(path):
    """(selected points per case, rows) of one select_inputs.py manifest."""
    selected, rows = {}, []
    if not os.path.exists(path):
        return selected, rows
    for row in csv.DictReader(open(path, newline="")):
        if not row["level"]:
            continue
        p = (int(row["level"]), int(row["area"]))
        row["point"] = p
        rows.append(row)
        if row["selected_as"].endswith(".aig"):
            selected.setdefault(row["case"], []).append(p)
    return selected, rows


def load_run(run_dir):
    """{curve name: {case: [(level, area)]}} for the curves to draw, in drawing order."""
    init, _ = read_manifest(os.path.join(run_dir, "r0_init_manifest.csv"))
    rounds = []
    k = 1
    while os.path.exists(os.path.join(run_dir, f"r{k}_merged_manifest.csv")):
        rounds.append(read_manifest(os.path.join(run_dir, f"r{k}_merged_manifest.csv")))
        k += 1
    if not init or not rounds:
        raise SystemExit(f"{run_dir}: no r0_init_manifest.csv / r1_merged_manifest.csv found")
    curves = {"Initial": init}
    if len(rounds) == 1:
        delay = {}
        for row in rounds[0][1]:
            if "/handoff_" in row["file"].replace("\\", "/"):
                delay.setdefault(row["case"], []).append(row["point"])
        if delay:
            curves["After delay"] = delay
        curves["Final"] = rounds[0][0]
    else:
        for i, (sel, _) in list(enumerate(rounds, 1))[-2:]:
            curves[f"Round {i}"] = sel
    return curves


# ------------------------------------------------------------------ drawing
def draw(ax, case, curves, small):
    from matplotlib.ticker import FuncFormatter, LogLocator
    vbs = pareto(load_vbs(case))
    ours = [p for c in curves.values() for p in c.get(case, [])]
    if not ours:
        ax.set_visible(False)
        return
    xmax = max(max(l for l, _ in ours), vbs[0][0] if vbs else 0) + 8
    cut = [p for p in vbs if p[0] > xmax]
    shown = [p for p in vbs if p[0] <= xmax]
    if shown:
        ax.step([l for l, _ in shown] + [xmax], [a for _, a in shown] + [shown[-1][1]],
                where="post", color=INK, lw=1.4, ls=(0, (4, 3)), label="VBS (contest best)", zorder=2)
    names = list(curves)
    for i, name in enumerate(names):
        p = pareto(curves[name].get(case, []))
        if not p:
            continue
        # middle curve wider underneath, so it stays visible where the last one lies on it
        lw = 3.4 if (len(names) == 3 and i == 1) else (1.8 if i == len(names) - 1 else 2.0)
        ax.step([l for l, _ in p] + [xmax], [a for _, a in p] + [p[-1][1]], where="post",
                color=COLORS[i], lw=lw, zorder=3, label=name)
        ax.plot([l for l, _ in p], [a for _, a in p], MARKERS[i], color=COLORS[i],
                ms=6 if small else 8, mec="white", mew=1.5, zorder=4)
    ax.set_yscale("log")
    ax.set_xlim(right=xmax)
    fmt = FuncFormatter(lambda v, _: f"{v:,.0f}")
    ax.yaxis.set_major_formatter(fmt)
    lo, hi = ax.get_ylim()
    if hi / lo < 30:
        ax.yaxis.set_minor_locator(LogLocator(base=10, subs=(2, 3, 5)))
        ax.yaxis.set_minor_formatter(fmt)
    elif hi / lo < 200:
        ax.yaxis.set_minor_locator(LogLocator(base=10, subs=(2, 5)))
        ax.yaxis.set_minor_formatter(fmt)
    else:
        ax.yaxis.set_minor_formatter(FuncFormatter(lambda v, _: ""))
    if cut:
        ax.text(0.99, 0.98, f"VBS continues to L{cut[-1][0]} (min area {cut[-1][1]:,})",
                transform=ax.transAxes, ha="right", va="top", fontsize=8 if small else 9,
                color=INK2, bbox=dict(facecolor="white", edgecolor="none", alpha=0.9, pad=2), zorder=6)
    first, last = curves[names[0]].get(case, []), curves[names[-1]].get(case, [])
    s0, s1 = score(first, vbs), score(last, vbs)
    title = case if s0 is None else f"{case}   score {s0:.1f} → {s1:.1f}"
    ax.set_title(title, fontsize=10 if small else 13, color=INK, loc="left")
    ax.grid(True, which="major", color=GRID, lw=0.8)
    ax.grid(True, which="minor", color=GRID, lw=0.4, alpha=0.6)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#bbbbbb")
    ax.tick_params(colors=INK2, labelsize=8 if small else 10)
    ax.xaxis.get_major_locator().set_params(integer=True)


def make_plots(run_dir, cases=None, groups=None, title=None):
    """
    Draw the plots of one run into <run_dir>/plots/. Returns the folder, or None when
    matplotlib is missing. groups: optional {column title: [cases]} for the overview
    (e.g. TEST_SET); otherwise the cases are laid out 5 per row.
    """
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("  plots skipped: matplotlib is not installed in this Python "
              f"({sys.executable}); install it with:  {sys.executable} -m pip install matplotlib")
        return None
    curves = load_run(run_dir)
    if cases is None:
        cases = sorted({c for curve in curves.values() for c in curve})
    out = os.path.join(run_dir, "plots")
    os.makedirs(out, exist_ok=True)
    plt.rcParams.update({"font.family": "DejaVu Sans"})

    # overview: one column per group if every group has the same length, else 5 per row
    if groups:
        groups = {g: [c for c in cs if c in cases] for g, cs in groups.items()}
        groups = {g: cs for g, cs in groups.items() if cs}
    if groups and len({len(cs) for cs in groups.values()}) == 1 \
            and sorted(c for cs in groups.values() for c in cs) == sorted(cases):
        ncol, nrow = len(groups), len(next(iter(groups.values())))
        grid = [[groups[g][r] for g in groups] for r in range(nrow)]
        colnames = list(groups)
    else:
        ncol = min(5, len(cases))
        nrow = math.ceil(len(cases) / ncol)
        grid = [[cases[r * ncol + c] if r * ncol + c < len(cases) else None for c in range(ncol)]
                for r in range(nrow)]
        colnames = None
    fig, axes = plt.subplots(nrow, ncol, figsize=(5 * ncol, 4 * nrow + 0.8), squeeze=False)
    for r in range(nrow):
        for c in range(ncol):
            if grid[r][c] is None:
                axes[r][c].set_visible(False)
            else:
                draw(axes[r][c], grid[r][c], curves, small=True)
    for ax in axes[-1]:
        ax.set_xlabel("Delay (levels)", color=INK2, fontsize=9)
    for ax in axes[:, 0]:
        ax.set_ylabel("Area (AND nodes, log scale)", color=INK2, fontsize=9)
    handles, labels = [], []
    for ax in axes.flat:
        h, l = ax.get_legend_handles_labels()
        if len(l) > len(labels):
            handles, labels = h, l
    fig.legend(handles, labels, loc="upper center", ncol=len(labels), frameon=False,
               fontsize=11, bbox_to_anchor=(0.5, 1 - 0.1 / (4 * nrow + 0.8)))
    head = title or f"Pareto curves: {os.path.basename(os.path.abspath(run_dir))}"
    if colnames:
        head += "   (columns: " + " / ".join(colnames) + ")"
    fig.suptitle(head, y=1 - 0.45 / (4 * nrow + 0.8), fontsize=14, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 1 - 0.8 / (4 * nrow + 0.8)))
    fig.savefig(os.path.join(out, "pareto_overview.png"), dpi=150, facecolor="white")
    plt.close(fig)

    for case in cases:
        fig, ax = plt.subplots(figsize=(7, 4.6))
        draw(ax, case, curves, small=False)
        ax.set_xlabel("Delay (levels)", color=INK2)
        ax.set_ylabel("Area (AND nodes, log scale)", color=INK2)
        ax.legend(frameon=False, fontsize=9)
        fig.tight_layout()
        fig.savefig(os.path.join(out, f"{case}.png"), dpi=150, facecolor="white")
        plt.close(fig)
    print(f"  plots: {os.path.relpath(out, REPO_DIR)}/pareto_overview.png and one PNG per benchmark")
    return out


if __name__ == "__main__":
    run = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO_DIR, "work")
    if not os.path.isabs(run) and not os.path.isdir(run):
        run = os.path.join(REPO_DIR, run)
    groups = None
    try:
        from gen_initial import TEST_SET
        groups = TEST_SET
    except Exception:
        pass
    make_plots(run, groups=groups)
