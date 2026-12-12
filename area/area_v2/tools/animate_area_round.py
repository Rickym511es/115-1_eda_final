#!/usr/bin/env python3
"""Replay of the area round (tools/run_area_round.py): one page with a tab per circuit, every action.

Adapted from area/tools/animate_run.py (the curve.py replays). For every finished circuit the page
shows the AIGs as the run met them (levels across, AND nodes up), each action as an arrow from
its start AIG to its result, the teammates' inputs, the structure-screen roots, the curve so far,
the contest best line (reference only; the strategy never reads it) and dQ over time against
version 2b. Template: tools/animate_area_round.html.

Windows Python, from the repository root:
  py area/area_v2/tools/animate_area_round.py            -> area/charts/area_round/process.html
"""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import area_round_report as rep  # noqa: E402

NAME = "structure screen + v2b, one area round (2026-12-13)"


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
    final = {n["id"] for n in rep.front_nodes(run["nodes"])}
    nodes = [{"id": n["id"], "a": int(n["A"]), "l": int(n["L"]),
              "t": 0.0 if n["action"] == "input" else float(n["born"]),
              "cls": n["cls"] if n["action"] == "input" else "other", "lab": n.get("label", ""),
              "lin": n["lineage"], "act": n["action"], "par": n["parent"], "front": n["id"] in final}
             for n in run["nodes"]]
    actions = []
    for a in run["actions"]:
        sa, sl = (int(v) for v in a["start_LA"].split("/"))       # start_LA is A/L
        actions.append({"s": float(a["start"]), "e": float(a["end"]), "k": a["action"],
                        "kind": rep.kind_of(a["action"]), "tg": a["node"], "b": [sl, sa],
                        "af": [int(a["L"]), int(a["A"])] if a["status"] == "ok" and a["L"] else None,
                        "o": outcome(a), "pick": a["score"], "res": a["child"],
                        "drop": not a["child"]})
    ours = r["inputs"] + r["front"] + r["base_front"] + [(l, a) for l, a, _ in r["screen"]]
    deepest = max(l for l, _ in ours)
    floor = r["best"][-1][1] * 1.02          # the best line, up to where it levels off,
    knee = min(l for l, a in r["best"] if a <= floor)       # but at most 2.5x our depth
    depth = max(2 * max(l for l, _ in r["inputs"]), deepest, min(knee, int(2.5 * deepest)))
    return {"category": r["category"], "duration": max([a["e"] for a in actions] + [1.0]),
            "depth": depth, "inputs": [list(p) for p in r["inputs"]],
            "known": [list(p) for p in r["best"]], "nodes": nodes, "actions": actions,
            "score": [[t, round(1e3 * q, 2)] for t, q in r["q"]],
            "base": [[t, round(1e3 * q, 2)] for t, q in r["base_q"]],
            "start": 0, "final": round(1e3 * r["dq"], 1),
            "front": " ".join(f"{a}/{l}" for l, a in r["front"])}


def main():
    results = rep.collect(sys.argv[1:] or None)
    out = rep.REPO / "area/charts/area_round"
    out.mkdir(parents=True, exist_ok=True)
    data = {"name": NAME, "baseline": "v2b",
            "kinds": {k: list(v) for k, v in rep.KINDS.items()},
            "benches": {r["bench"]: payload(r) for r in results}}
    template = (HERE / "animate_area_round.html").read_text(encoding="utf-8")
    page = template.replace("/*DATA*/null", json.dumps(data, separators=(",", ":"))).replace("{{NAME}}", NAME)
    (out / "process.html").write_text(page, encoding="utf-8")
    for r in results:
        print(f"{r['bench']}: {r['actions']} actions, dQx1e3 {1e3 * r['dq']:.1f}, front "
              + " ".join(f"{a}/{l}" for l, a in r["front"]))
    print(out / "process.html")


if __name__ == "__main__":
    main()
