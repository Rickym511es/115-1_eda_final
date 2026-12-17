#!/usr/bin/env python3
"""How a batch of curve.py runs went, step by step: a process chart and an animation.

For every benchmark that has a run called --name (see run_batch.py), it reads nodes.csv and
actions.csv and writes

    area/v10/charts/<name>/process.png    per benchmark: every action on its worker over time,
                                      coloured by kind, and the contest score over time
    area/v10/charts/<name>/process.html   an animation, opened in a browser: the points as the
                                      run found them, every action that was picked (and
                                      why), and where its result went (kept or dropped)

The contest score and the best-known curve are drawn for evaluation only; curve.py never
reads them. Runs before version 9 do not log the id of the AIG an action added; it is then
matched by parent, action and size.

Needs matplotlib (Windows Python):

    python area/v10/tools/animate_run.py --name gh_v9 --baseline gh_v8
"""

import argparse
import csv
import json
from pathlib import Path

from analyze_batch import CATEGORIES, load_vbs, pareto, score
from plot_curve import INK, INK_SECONDARY, MUTED, SURFACE, plt, style
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

REPO = Path(__file__).resolve().parents[3]
CURVES = REPO / "area" / "v10" / "data" / "curves"
KINDS = {   # kind: (colour, legend label)
    "press": ("#1baf7a", "press (&rrr2, &eslim3, &transduction)"),
    "pull": ("#d1408a", "pull left (&dch; &if -g or &sopb, then &rrr2 -Y 1)"),
    "ladder": ("#6250d6", "ladder / extend (more levels, fewer ANDs)"),
    "try": ("#eda100", "try a trial point (&eslim3)"),
}
TICKET_HATCH = "////"   # tickets (version 10 ladder, version 11 sweep): ladder colour, hatched
TICKETS = ("ladder ticket", "sweep ticket")
# Outcomes whose result was thrown away.
DROPPED = ("dropped", "no gain", "dominated", "not smallest", "too deep", "failed")


def kind_of(action):
    if action.startswith("pull"):
        return "pull"
    if action.startswith(("ladder", "extend", "sweep")):
        return "ladder"
    if action == "try":
        return "try"
    return "press"


def category(bench):
    for size in CATEGORIES:
        if (REPO / "out" / size / bench).is_dir():
            return size
    return ""


def level_area(text):
    a, l = text.split("/")
    return [int(l), int(a)]


def load(bench, name):
    run = CURVES / bench / name
    nodes = list(csv.DictReader(open(run / "nodes.csv")))
    actions = list(csv.DictReader(open(run / "actions.csv")))
    children = {}
    for n in nodes:
        if n["parent"]:
            children.setdefault((n["parent"], n["action"]), []).append(n)
    for a in actions:
        if not a.get("result"):
            same = [n for n in children.get((a["target"], a["action"]), [])
                    if a["after"] == f"{n['and']}/{n['lev']}"]
            a["result"] = same[0]["id"] if same else ""
    return nodes, actions


def score_series(nodes, vbs):
    """(seconds, contest score of every AIG met so far) at every time a node appeared."""
    series = []
    for t in sorted({float(n["created"]) for n in nodes}):
        alive = [(int(n["lev"]), int(n["and"])) for n in nodes if float(n["created"]) <= t]
        series.append((t, round(score(pareto(alive), vbs), 2)))
    return series


def assign_lanes(actions):
    """Worker lane of every action: the first lane free at its start."""
    ends = []
    for a in sorted(actions, key=lambda a: (int(a["start"]), int(a["end"]))):
        for lane, end in enumerate(ends):
            if end <= int(a["start"]):
                ends[lane], a["lane"] = int(a["end"]), lane
                break
        else:
            ends.append(int(a["end"]))
            a["lane"] = len(ends) - 1
    return len(ends)


def until_times(nodes, actions):
    """When a kept pull result was replaced, and when a trial point was tried."""
    until = {}
    for a in actions:
        if "replaces " in a["outcome"]:
            size = a["outcome"].split("replaces ")[1].rstrip(")")
            for n in nodes:
                if n["status"].startswith("dropped") and f"{n['and']}/{n['lev']}" == size \
                        and n["id"] not in until and float(n["created"]) <= int(a["end"]):
                    until[n["id"]] = int(a["end"])
                    break
        if a["action"] == "try":
            until.setdefault(a["target"], int(a["end"]))
    return until


def first_class(node):
    """What a node was when it was made: input, kept, trial or other."""
    status = node["status"].split(" ")[0]
    if status == "input":
        return "input"
    if status in ("kept", "dropped"):
        return "kept"
    if status in ("trial", "tried"):
        return "trial"
    return "other"


def bench_data(bench, name, baseline):
    nodes, actions = load(bench, name)
    vbs = load_vbs(bench)
    until = until_times(nodes, actions)
    inputs = pareto([(int(n["lev"]), int(n["and"])) for n in nodes
                     if n["status"].startswith("input")])
    front = pareto([(int(n["lev"]), int(n["and"])) for n in nodes if "(front)" in n["status"]])
    data = {
        "category": category(bench),
        "duration": max([int(a["end"]) for a in actions] + [1]),
        "depth": 2 * max(int(n["lev"]) for n in nodes if n["status"].startswith("input")),
        "inputs": [list(p) for p in inputs],
        "known": sorted([l, a] for l, a in vbs.items()),
        "nodes": [{"id": n["id"], "a": int(n["and"]), "l": int(n["lev"]),
                   "t": float(n["created"]), "cls": first_class(n),
                   "until": until.get(n["id"]), "act": n["action"], "par": n["parent"],
                   "front": "(front)" in n["status"]} for n in nodes],
        "actions": [{"s": int(a["start"]), "e": int(a["end"]), "k": a["action"],
                     "kind": kind_of(a["action"]), "tg": a["target"],
                     "b": level_area(a["before"]),
                     "af": level_area(a["after"]) if a["after"] else None,
                     "o": a["outcome"], "pick": a["pick"], "res": a["result"],
                     "drop": a["outcome"].startswith(DROPPED)} for a in actions],
        "score": score_series(nodes, vbs),
        "start": round(score(inputs, vbs), 1),
        "final": round(score(front, vbs), 1),
        "front": " ".join(f"{a}/{l}" for l, a in front),
    }
    base = CURVES / bench / baseline / "nodes.csv" if baseline else None
    if base and base.is_file():
        data["base"] = score_series(list(csv.DictReader(open(base))), vbs)
    return data, nodes, actions


def chart_process(runs, name, baseline, out):
    fig, axes = plt.subplots(len(runs), 2, figsize=(15, 1.9 * len(runs) + 1.6),
                             gridspec_kw={"width_ratios": [3.2, 1]}, squeeze=False)
    for row, (bench, (data, nodes, actions)) in enumerate(runs.items()):
        ax, sc = axes[row]
        lanes = assign_lanes(actions)
        front_ids = {n["id"] for n in nodes if "(front)" in n["status"]}
        for a in actions:
            color = KINDS[kind_of(a["action"])][0]
            ax.barh(a["lane"], (int(a["end"]) - int(a["start"])) / 60, left=int(a["start"]) / 60,
                    height=0.64, color=color, edgecolor=SURFACE, linewidth=0.6, zorder=2,
                    hatch=TICKET_HATCH if a["action"] in TICKETS else None)
        on_front = [a for a in actions if a["result"] in front_ids]
        dropped = [a for a in actions if a["outcome"].startswith(DROPPED)]
        ax.scatter([int(a["end"]) / 60 for a in on_front], [a["lane"] for a in on_front],
                   s=26, color=INK, edgecolor=SURFACE, linewidth=0.8, zorder=4)
        ax.scatter([int(a["end"]) / 60 for a in dropped], [a["lane"] for a in dropped],
                   s=12, marker="x", color=MUTED, linewidth=0.9, zorder=3)
        ax.set_yticks(range(lanes), [f"worker {k + 1}" for k in range(lanes)], fontsize=7.5)
        ax.set_ylim(lanes - 0.4, -0.6)
        ax.set_xlim(0, data["duration"] / 60 * 1.01)
        style(ax, "x")
        ax.set_title(f"{bench} ({data['category']}): {len(actions)} actions, score "
                     f"{data['start']} -> {data['final']}", loc="left", fontsize=9.5)
        times, scores = zip(*data["score"])
        end = data["duration"] / 60
        sc.step([t / 60 for t in times] + [end], list(scores) + [scores[-1]], where="post",
                color=INK, linewidth=1.6, zorder=3, label=name)
        if "base" in data:
            bt, bs = zip(*data["base"])
            sc.step([t / 60 for t in bt] + [end], list(bs) + [bs[-1]], where="post",
                    color=MUTED, linewidth=1.2, linestyle="--", zorder=2, label=baseline)
        sc.set_xlim(0, end)
        style(sc)
        sc.tick_params(labelsize=7.5)
        if row == 0:
            sc.set_title("contest score over time", loc="left", fontsize=9.5)
        if row == len(runs) - 1:
            ax.set_xlabel("minutes")
            sc.set_xlabel("minutes")
    handles = [Patch(color=c, label=label) for c, label in KINDS.values()]
    if any(a["action"] in TICKETS for _, _, acts in runs.values() for a in acts):
        handles.append(Patch(facecolor=KINDS["ladder"][0], edgecolor=SURFACE,
                             hatch=TICKET_HATCH, label="ticket (&rrr2 -M -1 -Y 1 alone)"))
    handles += [
        Line2D([], [], marker="o", linestyle="", color=INK, label="result in the final curve"),
        Line2D([], [], marker="x", linestyle="", color=MUTED, label="result dropped"),
        Line2D([], [], color=INK, label=f"score: {name}")]
    if baseline:
        handles.append(Line2D([], [], color=MUTED, linestyle="--", label=f"score: {baseline}"))
    fig.suptitle(f"{name}: what every worker did, and when", x=0.01, ha="left", fontsize=12,
                 fontweight="bold")
    fig.text(0.01, 1 - 0.55 / fig.get_figheight(), "Each bar is one action, from start to "
             "end. The score uses the contest's best-known table and is for evaluation "
             "only; the strategy never reads it.", color=INK_SECONDARY, va="top")
    fig.legend(handles=handles, loc="upper left", ncols=4, frameon=False, fontsize=8,
               bbox_to_anchor=(0.0, 1 - 0.8 / fig.get_figheight()))
    fig.tight_layout(rect=(0, 0, 1, 1 - 1.2 / fig.get_figheight()), h_pad=1.2)
    fig.savefig(out / "process.png", dpi=150)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description="Process chart and animation of a batch.")
    parser.add_argument("--name", required=True, help="the run name (as in run_batch.py)")
    parser.add_argument("--baseline", help="another run name, drawn in the score charts")
    args = parser.parse_args()
    order = {c: i for i, c in enumerate(CATEGORIES)}
    benches = sorted((p.parent.parent.name for p in CURVES.glob(f"ex*/{args.name}/nodes.csv")),
                     key=lambda b: (order.get(category(b), 9), b))
    runs = {b: bench_data(b, args.name, args.baseline) for b in benches}
    out = REPO / "area" / "v10" / "charts" / args.name
    out.mkdir(parents=True, exist_ok=True)
    chart_process(runs, args.name, args.baseline, out)
    payload = json.dumps({"name": args.name, "baseline": args.baseline or "",
                          "kinds": {k: v for k, v in KINDS.items()},
                          "benches": {b: r[0] for b, r in runs.items()}},
                         separators=(",", ":"))
    template = (Path(__file__).resolve().parent / "animate_run.html").read_text(encoding="utf-8")
    page = template.replace("/*DATA*/null", payload).replace("{{NAME}}", args.name)
    (out / "process.html").write_text(page, encoding="utf-8")
    for bench, (data, _, actions) in runs.items():
        print(f"{bench}: {len(actions)} actions, score {data['start']} -> {data['final']}")
    print(out / "process.png")
    print(out / "process.html")


if __name__ == "__main__":
    main()
