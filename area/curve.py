#!/usr/bin/env python3
"""Curve-based area optimization of one benchmark (the current strategy, version 4).

Input: several AIGs of the same benchmark at different depths (a delay/area curve).
Output: a better curve. The job of this script is area: it moves points down (fewer AND
nodes at the same depth) and to the right whenever that saves area at a price the depth
teammate can pay back (relaxed exchange rate, see kappa below). Moving points left is the
depth teammate's job.

Model
-----
Curve. The working curve is the set of accepted AIGs that no other accepted AIG beats in
both AND count A and levels L. Its lower convex hull gives, at every depth, the current
exchange rate lambda = |dA/dL|: how many AND nodes one level is worth on this curve.

Relaxation. We trust the depth teammate to pull points back to the left, so a level is
worth at most kappa AND nodes (--kappa): the exchange rate used below is
    lambda_eff = min(lambda, kappa).
kappa is the teammate's price of one level; &sopb measured 3-4 ANDs per level far from the
curve (ex204: 1093/102 -> 1229/59) and 15-50 close to it (1116/27 -> 1160/24 -> 1304/20).

Actions. Each scheduling step considers:
    press(i, op)      one level-preserving operator on lineage head i (see PRESS):
                      &rrr2, &rrr2 -Y 1, &rrr2 -X 2 or an &eslim3 slice, the only
                      commands that kept saving area in the operator benchmark, and
                      &transduction -l on AIGs of at most --small-nodes ANDs.
                      Heads are the curve points and every input lineage the curve
                      currently dominates; for the latter the need is how far behind the
                      curve they are, so they get work only when they may catch up
    extend(delta)     from the smallest point P (levels L0, ANDs A0): &rrr2 -M with at
                      most delta more levels, then &eslim3 within that bound
    extend(free)      from P, no depth bound at all: &rrr2 -M -1 -Y 1, then &eslim3 -D 0
                      (the recipe of the earlier area-only strategy, see HISTORY.md)
    try(c)            one &eslim3 slice on a trial point c (see below)
Different kinds of action may run on the same point at the same time; the curve keeps
whichever result is better.

Gain model. Every action has a predicted relative gain g ~ Normal(mu, sigma):
    - not yet run on this point: the prior of the action, pulled towards the gains seen
      for the same action on other points of this benchmark (prior weight K);
    - already run on this point: the last observed gain times DECAY.

Scheduling (Thompson sampling). For each action a gain g is drawn from its distribution
and turned into a rate per second; the best rate is run. Only points on the curve count,
so a pressed point keeps its value only while nothing dominates it.

Extension and trial points. A result of extend at levels L > L0 with ANDs A is judged
against the relaxed tangent at P:  T(L) = A0 - lambda_eff (L - L0).
    d = (A - T(L)) / A  is how far it lies above the tangent.
    d <= 0: accepted at once, it becomes part of the curve.
    d >  0: kept as a trial point. It is not rejected: trying it again is an action whose
            value is (g - d), so it is chosen with probability P(g > d) =
            1 - Phi((d - mu) / sigma), and with at least FLOOR when nothing else is worth
            running. Every try updates d and the gain model, so a point that does not get
            below the tangent fades away instead of being cut off.

Ladder (a fixed share of extensions). The scheduler alone rarely spends time deeper than
the curve when pressing pays better, so --ladder-workers of the parallel runs are reserved
for extensions. Relative to the depth L0 of the tip P they work, in turn, on the depth caps
C = L0 * (1 + s), s in LADDER_STEPS (+25 %, +50 %, +100 %, and no cap). A ladder run starts
from the smallest AIG found so far within C and runs &rrr2 -M m -Y 1 (m: the growth in
percent that still fits under C) and an &eslim3 slice; without a cap it runs &rrr2 -M -1
-Y 1 and &eslim3 -D 0. Its result is judged like an extension: accepted below the relaxed
tangent, else a trial point.

Output curve: the Pareto front of every AIG met (trial points included), so the depth
teammate also gets the small deep AIGs that did not make it into the working curve.

Stopping: the time budget runs out, or no action is expected to save at least
--min-rate percent of a point's ANDs per minute.

Outputs, under --out (default area/data/curves/<benchmark>/run):
    front/<benchmark>_L<levels>_A<ands>.aig   the final curve (Pareto of every AIG met)
    nodes.csv     every AIG met: size, origin, status (input, pressed, accepted, trial,
                  ...); "(front)" marks the points of the final curve
    actions.csv   every action run: what, on which point, time, sizes before and after

Usage (inside Ubuntu, from the repository root):

    python3 area/curve.py area/data/curves/ex204/input --budget 2400 -j 8
"""

import argparse
import math
import random
import re
import shutil
import subprocess
import tempfile
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from statistics import NormalDist

from common import CURVES, REPO, apply_script, check_equivalence, find_truth, write_csv

# The eSLIM command. The public ABC (Nov 2026) has &eslim and &eslim2 but no &eslim3;
# with a missing command ABC aborts the whole script, so every press, extension and
# ladder run that contains it fails. Default &eslim2 (same -D/-T/-N/-V options);
# with an ABC that has &eslim3, run with  ESLIM_CMD=&eslim3.
ESLIM = os.environ.get("ESLIM_CMD", "&eslim2")

# Press operators: they never add levels. Chosen with the operator benchmark (HISTORY.md:
# 348 runs of 29 ABC commands on six strong samples, as given and after refine); the
# commands that saved nothing (&satsyn, &sresub, &simrsb, &reshape) or made AIGs larger
# (&mfs2, &mfs3, &syn3, &syn4) are left out.
# Script placeholders: {rrr} = --rrr-time, {slice} = eslim3 slice.
# kind: (ABC script, default seconds, prior mean gain, prior standard deviation)
PRESS = {
    "rrr2": ("&get; &rrr2 -T {rrr}; &put", None, 0.03, 0.02),            # median 3.2 %
    "rrr2 -Y1": ("&get; &rrr2 -Y 1 -T {rrr}; &put", None, 0.07, 0.03),  # median 7.5 %
    "rrr2 -X2": ("&get; &rrr2 -X 2 -T {rrr}; &put", None, 0.04, 0.02),  # median 3.9 %
    "eslim3": ("&get; " + ESLIM + " -T {slice} -V 0; &put", None, 0.08, 0.04),  # 6.4 % in 120 s
}
# Small AIGs only: transduction saved 0.4-1 % on AIGs under 300 ANDs and timed out on every
# AIG above ~1000 ANDs in the operator benchmark.
SMALL_PRESS = {"transduction": ("&get; &transduction -T 7 -l -V 0; &put", 120, 0.007, 0.005)}
# Prior relative gain (mean, standard deviation) of each action kind on an AIG it has not
# been run on yet.
PRIORS = {kind: (mu, sigma) for kind, (_, _, mu, sigma) in {**PRESS, **SMALL_PRESS}.items()}
# extend free: the earlier area-only strategy (HISTORY.md), first round on ex204
# (1198/18 -> 1153/76), about 4 %
PRIORS.update({"extend": (0.03, 0.03), "extend free": (0.04, 0.03),
               "ladder": (0.03, 0.03)})
LADDER_STEPS = (0.25, 0.50, 1.00, None)   # depth caps of the ladder (None: no cap)
FREE_GROWTH = 2.0       # expected relative level growth of a free extension before any run
PRIOR_WEIGHT = 2        # K: how many observations the prior is worth
DECAY = 0.5             # each repeat of an action on the same point gains about half
SIGMA_MIN = 0.005
FLOOR = 0.05            # chance to try an unpromising trial point when nothing else pays
EXTEND_STEPS = (0.10, 0.25, 0.50)
FALLBACK_RATE = 0.01    # lambda as a share of A0 per level when the curve has one point

NODE_FIELDS = ["id", "and", "lev", "status", "origin", "parent", "action", "created",
               "cec", "file"]
ACTION_FIELDS = ["start", "end", "action", "target", "before", "after", "gain", "mu",
                 "sigma", "drawn", "outcome"]


class Node:
    def __init__(self, ident, path, and_count, level, status, origin, parent, action, born):
        self.id, self.path = ident, path
        self.and_count, self.level = and_count, level
        self.status, self.origin, self.parent, self.action = status, origin, parent, action
        self.created = born
        self.history = {}       # action name -> observed gains on this lineage
        self.exhausted = set()  # action kinds that found nothing on this very AIG
        self.superseded = False # a press on this AIG produced a smaller, no deeper AIG
        self.cec = ""

    def key(self):
        return (self.and_count, self.level)


def pareto(nodes):
    return [n for n in nodes
            if not any(m.and_count <= n.and_count and m.level <= n.level
                       and m.key() != n.key() for m in nodes)]


def lower_hull(points):
    """Lower convex hull of (level, ands) points, by increasing level."""
    hull = []
    for p in sorted(set(points)):
        while len(hull) >= 2:
            (x1, y1), (x2, y2) = hull[-2], hull[-1]
            if (x2 - x1) * (p[1] - y1) - (y2 - y1) * (p[0] - x1) <= 0:
                hull.pop()
            else:
                break
        hull.append(p)
    return hull


class Curve:
    """All AIGs met for one benchmark, the working curve and the gain model."""

    def __init__(self, args, workdir):
        self.args, self.workdir = args, workdir
        self.nodes, self.lock = [], threading.Lock()
        self.first_gains = {name: [] for name in PRIORS}
        self.durations = {name: [] for name in PRIORS}
        self.free_levels = []   # relative level growth of every free extension
        self.start = time.time()

    def seconds(self, model, default):
        """Expected run time of an action: the mean seen so far, or its time limit."""
        seen = self.durations[model]
        return min(default, sum(seen) / len(seen)) if seen else default

    def add(self, path, and_count, level, status, origin, parent=None, action=""):
        node = Node(len(self.nodes), path, and_count, level, status, origin,
                    parent.id if parent else "", action, time.time() - self.start)
        if parent is not None:
            node.history = {k: list(v) for k, v in parent.history.items()}
        self.nodes.append(node)
        return node

    def front(self):
        accepted = [n for n in self.nodes if n.status in ("input", "pressed", "accepted")]
        return sorted(pareto(accepted), key=lambda n: n.level)

    def heads(self):
        """Lineages still open: accepted AIGs not superseded by a pressed child.

        Points of the working curve are heads; so are inputs (and their pressed
        descendants) that the curve currently dominates: a different structure that
        is behind now may still overtake after pressing.
        """
        return [n for n in self.nodes
                if n.status in ("input", "pressed", "accepted") and not n.superseded]

    def behind(self, node):
        """How far a node lies above the working curve at its depth, as a share of its ANDs
        (0 for a point of the curve)."""
        better = [f.and_count for f in self.front()
                  if f.level <= node.level and f is not node]
        if not better or min(better) > node.and_count:
            return 0.0
        return (node.and_count - min(better)) / node.and_count

    def output_front(self):
        """The final curve: the Pareto front of every AIG met, trial points included."""
        return sorted(pareto(self.nodes), key=lambda n: n.level)

    def best_within(self, cap):
        """The smallest AIG of the output curve that has at most `cap` levels."""
        within = [n for n in self.output_front() if n.level <= cap]
        return min(within, key=lambda n: (n.and_count, n.level)) if within else None

    def trials(self):
        front = self.front()
        return [n for n in self.nodes if n.status == "trial"
                and not any(f.and_count <= n.and_count and f.level <= n.level for f in front)]

    def dominated(self, node):
        return any(f.and_count <= node.and_count and f.level <= node.level
                   and f is not node for f in self.front())

    def tangent(self):
        """(P, lambda): the smallest point of the curve and the exchange rate at it."""
        front = self.front()
        tip = front[-1]
        hull = lower_hull([(n.level, n.and_count) for n in front])
        if len(hull) >= 2:
            (x1, y1), (x2, y2) = hull[-2], hull[-1]
            rate = (y1 - y2) / (x2 - x1)
        else:
            rate = FALLBACK_RATE * tip.and_count
        if self.args.kappa > 0:
            rate = min(rate, self.args.kappa)   # relaxed: the teammate buys levels back
        return tip, max(rate, 1e-9)

    def deficit(self, node):
        """How far a node lies above the tangent at the tip, as a share of its ANDs."""
        tip, rate = self.tangent()
        if node.level <= tip.level:
            # Not deeper than the curve: it either improves the curve or is beaten.
            return 1.0 if self.dominated(node) else -1.0
        line = tip.and_count - rate * (node.level - tip.level)
        return (node.and_count - line) / node.and_count

    def estimate(self, node, name):
        """(mu, sigma) of the relative gain of action `name` on `node`."""
        seen = node.history.get(name, [])
        if seen:
            mu = seen[-1] * DECAY
            return mu, max(SIGMA_MIN, 0.5 * mu)
        mu0, sigma0 = PRIORS[name]
        firsts = self.first_gains[name]
        n = len(firsts)
        mu = (sum(firsts) + PRIOR_WEIGHT * mu0) / (n + PRIOR_WEIGHT)
        sigma = max(SIGMA_MIN, sigma0 / math.sqrt(1 + n / PRIOR_WEIGHT))
        return mu, sigma

    def free_growth(self):
        """Relative level growth of a free extension: the mean seen so far, or the prior."""
        seen = self.free_levels
        return sum(seen) / len(seen) if seen else FREE_GROWTH

    def record(self, node, name, gain):
        if not node.history.get(name):
            self.first_gains[name].append(gain)
        node.history.setdefault(name, []).append(gain)


def run_action(curve, action, args):
    """Run one action in ABC. Returns (path, and, lev) or None."""
    curve_dir = curve.workdir
    kind = re.sub(r"[^A-Za-z0-9]+", "_", action["kind"])  # ABC cannot read paths with spaces
    stamp = f"{kind}_{action['target'].id}_{random.randrange(10**9)}"
    dst = curve_dir / f"{stamp}.aig"
    timeout = action["seconds"] + args.timeout
    try:
        and_count, level, _ = apply_script(args.abc, action["target"].path, action["script"],
                                           dst, timeout)
    except (RuntimeError, subprocess.TimeoutExpired):
        return None
    return dst, and_count, level


def candidate_actions(curve, busy, args, remaining):
    """All actions worth considering now, with their gain distributions."""
    actions = []
    slice_ = min(args.slice, int(remaining))
    for node in curve.heads():
        need = curve.behind(node)
        operators = dict(PRESS)
        if node.and_count <= args.small_nodes:
            operators.update(SMALL_PRESS)
        for kind, (script, seconds, _, _) in operators.items():
            if "{slice}" in script and slice_ < 30:
                continue
            limit_seconds = seconds or (slice_ if "{slice}" in script else args.rrr_time)
            actions.append({"kind": kind, "target": node, "model": kind,
                            "script": script.format(rrr=args.rrr_time, slice=slice_),
                            "seconds": curve.seconds(kind, limit_seconds),
                            "limit": node.level, "need": need})
    tip, rate = curve.tangent()
    ext_slice = min(args.extend_slice, int(remaining))
    if ext_slice >= 30:
        for step in EXTEND_STEPS:
            extra = max(1, round(tip.level * step))
            need = rate * extra / tip.and_count   # the tangent asks for this much
            actions.append({
                "kind": f"extend+{extra}", "target": tip, "model": "extend",
                "script": (f"&get; &rrr2 -M {round(100 * extra / tip.level)} -Y 1 "
                           f"-T {args.rrr_time}; &put; &get; {ESLIM} -T {ext_slice} -V 0; "
                           f"&put"),
                "seconds": args.rrr_time + ext_slice, "limit": tip.level + extra,
                "need": need})
        growth = curve.free_growth()
        actions.append({
            "kind": "extend free", "target": tip, "model": "extend free",
            "script": (f"&get; &rrr2 -M -1 -Y 1 -R {args.seed} -T {args.rrr_time}; &put; "
                       f"&get; {ESLIM} -D 0 -T {ext_slice} -V 0; &put"),
            "seconds": args.rrr_time + ext_slice, "limit": 10 ** 9,
            "need": rate * growth * tip.level / tip.and_count})
    for node in curve.trials():
        if slice_ < 30:
            continue
        actions.append({"kind": "try", "target": node, "model": "eslim3",
                        "script": f"&get; {ESLIM} -T {slice_} -V 0; &put",
                        "seconds": slice_, "limit": node.level,
                        "need": max(0.0, curve.deficit(node))})
    # One run of each kind per point at a time; different kinds may run side by side.
    # An action that already found nothing on this very AIG is not repeated on it.
    return [a for a in actions if (a["target"].id, a["kind"]) not in busy
            and a["kind"] not in a["target"].exhausted]


def choose(curve, actions, rng, args):
    """Thompson sampling: draw a gain for every action and pick the best rate."""
    best, best_rate = None, args.min_rate / 100 / 60
    for action in actions:
        mu, sigma = curve.estimate(action["target"], action["model"])
        drawn = max(0.0, rng.gauss(mu, sigma))
        rate = (drawn - action["need"]) / action["seconds"]
        if rate <= 0 and action["need"] > 0 and not action["kind"].startswith("extend") \
                and rng.random() < FLOOR:
            rate = 1e-12   # a behind lineage or a trial point keeps a small chance
        action.update(mu=mu, sigma=sigma, drawn=drawn)
        if rate > best_rate or (best is None and rate > 0 and action["need"] > 0):
            best, best_rate = action, max(rate, best_rate)
    return best


def settle(curve, action, result, log, args):
    """Book the result of an action into the curve and the gain model."""
    target = action["target"]
    before = f"{target.and_count}/{target.level}"
    row = {"start": f"{action['started']:.0f}", "end": f"{time.time() - curve.start:.0f}",
           "action": action["kind"], "target": target.id, "before": before,
           "mu": f"{action['mu']:.4f}", "sigma": f"{action['sigma']:.4f}",
           "drawn": f"{action['drawn']:.4f}"}
    if result is None:
        row.update(after="", gain="", outcome="failed")
        log.append(row)
        return
    path, and_count, level = result
    gain = (target.and_count - and_count) / target.and_count
    row.update(after=f"{and_count}/{level}", gain=f"{gain:.4f}")
    curve.record(target, action["model"], max(0.0, gain))
    curve.durations[action["model"]].append(time.time() - curve.start - action["started"])
    if action["limit"] >= 10 ** 9:
        curve.free_levels.append(level / target.level - 1)
    if action["kind"] == "try":
        # The trial point is replaced by what came out of it, whatever that is.
        target.status = "tried"
    if action["kind"].startswith("ladder") and curve.best_within(level) is not None \
            and curve.best_within(level).and_count <= and_count:
        target.exhausted.add(action["kind"])
        row["outcome"] = "not smallest within its depth"
        path.unlink(missing_ok=True)
        log.append(row)
        return
    if level > action["limit"] or and_count >= target.and_count:
        target.exhausted.add(action["kind"])
        row["outcome"] = "no gain" if level <= action["limit"] else "too deep"
        path.unlink(missing_ok=True)
        log.append(row)
        return
    if action["kind"] in PRESS or action["kind"] in SMALL_PRESS:
        node = curve.add(path, and_count, level, "pressed", "press", target, action["kind"])
        target.superseded = True   # the child is smaller and no deeper
        row["outcome"] = "pressed" if curve.behind(node) == 0 else \
            f"pressed (behind {100 * curve.behind(node):.1f}%)"
    else:
        node = curve.add(path, and_count, level, "trial", action["kind"], target,
                         action["kind"])
        if curve.deficit(node) <= 0:
            node.status = "accepted"
            row["outcome"] = "accepted"
        elif curve.dominated(node):
            node.status = "dominated"
            row["outcome"] = "dominated"
        else:
            mu, sigma = curve.estimate(node, "eslim3")
            d = curve.deficit(node)
            chance = 1 - NormalDist(mu, max(sigma, SIGMA_MIN)).cdf(d)
            row["outcome"] = f"trial d={100 * d:.1f}% p={100 * max(chance, FLOOR):.0f}%"
    log.append(row)


def ladder_action(curve, args, remaining, turn, busy):
    """The next ladder run: the first cap, from `turn` on, with something left to try."""
    if remaining < 120:
        return None
    tip, _ = curve.tangent()
    rrr = min(args.rrr_time, int(remaining / 3))
    slice_ = min(args.extend_slice, int(remaining) - rrr)
    for k in range(len(LADDER_STEPS)):
        step = LADDER_STEPS[(turn + k) % len(LADDER_STEPS)]
        seed = args.seed + turn
        if step is None:
            cap, kind = 10 ** 9, "ladder free"
            start = min(curve.nodes, key=lambda n: (n.and_count, n.level))
            script = (f"&get; &rrr2 -M -1 -Y 1 -R {seed} -T {rrr}; &put; &get; "
                      f"{ESLIM} -D 0 -T {slice_} -N {seed} -V 0; &put")
        else:
            cap = tip.level + max(1, round(tip.level * step))
            kind = f"ladder+{round(100 * step)}%"
            start = curve.best_within(cap)
            if start is None:
                continue
            growth = max(0, int(100 * (cap / start.level - 1)))   # &rrr2 -M is in percent
            script = (f"&get; &rrr2 -M {growth} -Y 1 -R {seed} -T {rrr}; &put; &get; "
                      f"{ESLIM} -T {slice_} -N {seed} -V 0; &put")
        if kind in start.exhausted or (start.id, kind) in busy:
            continue
        mu, sigma = curve.estimate(start, "ladder")
        return {"kind": kind, "target": start, "model": "ladder", "script": script,
                "seconds": rrr + slice_, "limit": cap, "need": 0.0,
                "mu": mu, "sigma": sigma, "drawn": mu}
    return None


def main():
    parser = argparse.ArgumentParser(description="Curve-based area optimization of one "
                                     "benchmark (prototype).")
    parser.add_argument("inputs", type=Path, help="folder with the AIGs of one benchmark")
    parser.add_argument("--out", type=Path, help="output folder "
                        "(default: area/data/curves/<benchmark>/run)")
    parser.add_argument("--truth-dir", type=Path, default=REPO / "benchmarks" / "truth")
    parser.add_argument("--abc", default="abc")
    parser.add_argument("-j", "--jobs", type=int, default=8, help="ABC runs in parallel")
    parser.add_argument("--budget", type=int, default=2400, help="wall-clock seconds")
    parser.add_argument("--slice", type=int, default=300, help="seconds of one &eslim3 run")
    parser.add_argument("--rrr-time", type=int, default=120, help="seconds of one &rrr2 run")
    parser.add_argument("--extend-slice", type=int, default=180,
                        help="seconds of &eslim3 after &rrr2 -M in an extension")
    parser.add_argument("--small-nodes", type=int, default=500,
                        help="AIGs up to this many ANDs also get &transduction (default: 500)")
    parser.add_argument("--kappa", type=float, default=4.0,
                        help="most AND nodes one level is worth (the depth teammate's price "
                             "of a level); 0 keeps the curve's own exchange rate (default: 4)")
    parser.add_argument("--ladder-workers", type=int, default=2,
                        help="parallel runs reserved for the depth-capped ladder, 0 turns it "
                             "off (default: 2)")
    parser.add_argument("--min-rate", type=float, default=0.1,
                        help="least expected saving worth running, in percent of a "
                             "point's ANDs per minute (default: 0.1)")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args()

    files = sorted(args.inputs.resolve().glob("*.aig"))
    if not files:
        raise SystemExit(f"no .aig files in {args.inputs}")
    benchmark, truth = find_truth(files[0], args.truth_dir.resolve())
    out = (args.out or CURVES / benchmark / "run").resolve()
    rng = random.Random(args.seed)
    log = []

    with tempfile.TemporaryDirectory() as tmp:
        curve = Curve(args, Path(tmp))
        for src in files:
            copy = Path(tmp) / f"input_{src.stem}.aig"
            and_count, level, _ = apply_script(args.abc, src, "", copy, args.timeout)
            curve.add(copy, and_count, level, "input", src.stem)
        start_front = [(n.and_count, n.level) for n in curve.front()]
        print(f"{benchmark}: {len(files)} input AIG(s), curve "
              + " ".join(f"{a}/{l}" for a, l in start_front), flush=True)

        busy, running = set(), {}
        idle_rounds, ladder_turn = 0, 0
        scheduled = max(1, args.jobs - args.ladder_workers)
        with ThreadPoolExecutor(max_workers=scheduled + args.ladder_workers) as pool:
            while True:
                remaining = args.budget - (time.time() - curve.start)
                while sum(a["kind"].startswith("ladder")
                          for a in running.values()) < args.ladder_workers:
                    action = ladder_action(curve, args, remaining, ladder_turn, busy)
                    if action is None:
                        break
                    ladder_turn += 1
                    action["started"] = time.time() - curve.start
                    busy.add((action["target"].id, action["kind"]))
                    running[pool.submit(run_action, curve, action, args)] = action
                while remaining > 30 and sum(
                        not a["kind"].startswith("ladder") for a in running.values()) < scheduled:
                    action = choose(curve, candidate_actions(curve, busy, args, remaining),
                                    rng, args)
                    if action is None:
                        break
                    action["started"] = time.time() - curve.start
                    busy.add((action["target"].id, action["kind"]))
                    running[pool.submit(run_action, curve, action, args)] = action
                if not running:
                    idle_rounds += 1
                    if remaining <= 30 or idle_rounds > 3:
                        break
                    time.sleep(1)
                    continue
                idle_rounds = 0
                done, _ = wait(list(running), timeout=30, return_when=FIRST_COMPLETED)
                for future in done:
                    action = running.pop(future)
                    busy.discard((action["target"].id, action["kind"]))
                    settle(curve, action, future.result(), log, args)
                    last = log[-1]
                    print(f"  [{last['end']:>5}s] {last['action']:<10} on {last['before']:<9}"
                          f" -> {last.get('after') or '-':<9} {last['outcome']}", flush=True)

        # Write the final curve and check it against the truth table.
        front_dir = out / "front"
        if front_dir.exists():
            shutil.rmtree(front_dir)
        front_dir.mkdir(parents=True)
        for node in curve.output_front():
            dst = front_dir / f"{benchmark}_L{node.level}_A{node.and_count}.aig"
            shutil.copyfile(node.path, dst)
            node.cec = check_equivalence(args.abc, truth, dst, args.timeout)
            node.file = dst.name
        front_ids = {n.id for n in curve.output_front()}
        rows = []
        for node in curve.nodes:
            rows.append({"id": node.id, "and": node.and_count, "lev": node.level,
                         "status": node.status + (" (front)" if node.id in front_ids else ""),
                         "origin": node.origin, "parent": node.parent, "action": node.action,
                         "created": f"{node.created:.0f}", "cec": node.cec,
                         "file": getattr(node, "file", "")})
        write_csv(out / "nodes.csv", NODE_FIELDS, rows)
        write_csv(out / "actions.csv", ACTION_FIELDS, log)

    print("\nlevels  input  result   (ANDs of the smallest AIG within that many levels)")
    final = {n.level: n for n in curve.output_front()}
    for level in sorted({l for _, l in start_front} | set(final)):
        before = min((a for a, l in start_front if l <= level), default=None)
        after = min((n.and_count for n in final.values() if n.level <= level), default=None)
        note = ""
        if level in final:
            note = f"  ({final[level].cec}, {final[level].status}, {final[level].action})"
        print(f"{level:>6}  {before if before else '-':>5}  {after if after else '-':>6}{note}")
    print(f"\nactions: {len(log)}, results in {out}")


if __name__ == "__main__":
    main()
