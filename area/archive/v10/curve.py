#!/usr/bin/env python3
"""Curve-based area optimization of one benchmark (the current strategy, version 10).

Input: several AIGs of the same benchmark at different depths (a delay/area curve).
Output: a better curve. The job of this script is area: it moves points down (fewer AND
nodes at the same depth), to the right (more levels, fewer ANDs) anywhere within the levels
the curve value counts, and its own small points left when that lowers the curve (pull).
Version 9 is version 8 with one change, the booking of deeper results (see below);
version 10 adds a two-step pull model and lends an idle ladder worker to the scheduler. An
earlier branch (old versions 9 to 11: kept pull results, a ladder choosing its steps, a seed
sweep and an equal start) is described in HISTORY.md and docs/strategy.pdf; none of it did
better than version 8 by more than one run differs from the next.

Model
-----
Curve. The working curve is the set of accepted AIGs that no other accepted AIG beats in
both AND count A and levels L; its smallest point is the tip P (levels L0, ANDs A0).

Curve value (version 5). Let a(L) be the smallest AND count of the output curve within L
levels. The value of the curve is
    phi = mean of log a(L) over the counted levels L = L_min .. L_max,
L_min the shallowest point, L_max = --depth-span x the deepest input (default 2x). Lower is
better. It is the log form of the contest score, whose share at level L is
100 x best(L) / a(L), but it needs no best-known table. An AIG (L', A') would lower phi by
    dphi(L', A') = mean over the counted levels of max(0, log(a(L) / A')) for L >= L'.
So a point that covers many levels (a wide step of the staircase) is worth more, and a
lineage that lies behind the curve is worth something only if it may get below it.

Deeper results (version 9). A result of an extension, a ladder step, a try or a pull that
no point of the working curve dominates is
    accepted     if it lies within the counted levels (L <= L_max): it joins the curve,
                 becomes a head that gets pressed and, if it is the smallest, the tip;
    trial point  if it lies deeper than L_max: it stays in the output curve (the depth
                 teammate gets it) and pulls can bring it back; a try on it is worth
                 nothing under phi, so it keeps only the FLOOR chance.
A dominated result is booked as dominated (kept in the archive, not a head). The depth
teammate and the pull press levels back, so a trade of levels for area is worth taking
within the range the curve value counts. Up to version 8 a deeper result had to lie below
the tangent at P, relaxed by a price of one level measured with &sopb on the smallest
input; on ex252, ex281 and ex297 &sopb removed no level there, and every deep result became
a trial point that only the floor would try again, although pulls brought such points back
(ex252 in version 8: 6 of 7 final points grew from the trial point 163/35).

Actions. Each scheduling step considers:
    press(i, op)      one level-preserving operator on lineage head i (see PRESS):
                      &rrr2, &rrr2 -Y 1, &rrr2 -X 2 or an &eslim3 slice, the only
                      commands that kept saving area in the operator benchmark, and
                      &transduction -l on AIGs of at most --small-nodes ANDs.
                      Heads are the curve points and every input lineage the curve
                      currently dominates; valued at the head's own depth
    extend(delta)     from P: &rrr2 -M with at most delta more levels, then &eslim3 within
                      that bound; valued at L0 + delta
    extend(free)      from P, no depth bound at all: &rrr2 -M -1 -Y 1, then &eslim3 -D 0;
                      valued at the level growth seen so far
    try(c)            one &eslim3 slice on a trial point c
    pull(p, op)       see below
Different kinds of action may run on the same point at the same time; the curve keeps
whichever result is better. Two &rrr2 variants do not (version 7): side by side on the same
AIG they often return the same result.

Gain model. Every action has a predicted relative gain g ~ Normal(mu, sigma):
    - not yet run on this point: the prior of the action, pulled towards the gains seen
      for the same action on other points of this benchmark (prior weight K);
    - already run on this point: the last observed gain times DECAY.

Scheduling (Thompson sampling). For each action a gain g is drawn from its distribution,
turned into the drop of the curve value its result would cause, dphi(L', (1 - g) A), and
divided by the expected run time; the best drop per second is run. When nothing reaches
--min-rate, a behind lineage or a trial point still gets run with probability FLOOR.

Guarantee (version 6). Before the curve value decides, every point of the working curve
gets one press: as long as a point sits at a depth whose point has not been pressed, one
of the presses on such points runs (the best drawn relative gain per second). Without it,
version 5 never pressed the shallow end: a shallow point is a(L) of one level only, while
the smallest point covers every level down to L_max.

Twins (version 7). A lineage that lies at most TWIN (1 %) above a point of the curve that is
no deeper is a twin of that point: pressing both does the same work twice, and only one of
them ends in the curve. A twin is not valued by the curve value; it only keeps the FLOOR
chance.

Pull (version 8). The small AIGs found by extensions and the ladder lie far to the right,
and the curve often jumps between two structures (version 7, ex281: 720/14, then 174/18).
pull(p, op) moves a point p of the output curve to fewer levels with op, a remapping that
trades a little area for depth (&dch; &if -g, or &sopb), and presses the result once
(&rrr2 -Y 1) so that the area it added is won back. Its result (L', A') is predicted from
the ratios L'/L and A'/A: a Gaussian per op whose mean starts at a prior (measured on the
version 7 curves: &dch; &if -g 0.80 of the levels at 1.02x the ANDs after the press,
&sopb 0.73 at 1.10x) and moves towards the ratios seen on this benchmark (prior weight K).
Version 10: a pull either removes a level or it does not, and a pull that keeps its depth
also kept its AND count (126 of 300 pulls in versions 8 and 9; on ex297 they took 24 % of the
worker time). So the model first draws whether the pull removes a level, with chance
q = (m + K q0) / (n + K) (m of the n pulls of this op on this benchmark removed one); a draw
that keeps the depth is worth nothing. Otherwise the ratios are drawn from the Gaussians
fitted to the pulls that removed a level (priors: the pulls of versions 8 and 9).
It is valued like any other action, by the drop of the curve value its result would cause.
A result that the working curve does not dominate is a new point (accepted if no deeper
than P, else booked as a deeper result); a dominated result is deleted. Each op runs once
per point.

Ladder (a fixed share of extensions). --ladder-workers of the parallel runs are reserved
for moves to the right. They work, in turn, on the depth caps C = L0 + max(1, s x L0),
s in LADDER_STEPS (+25 %, +50 %, +100 %), and on a free step: a capped step starts from the
smallest AIG of the output curve within C and runs &rrr2 -M m -Y 1 (m: the growth in percent
that still fits under C) and an &eslim3 slice; the free step starts from the smallest AIG
met so far, whatever its status, and runs &rrr2 -M -1 -Y 1 and &eslim3 -D 0. Every run gets
a new seed. A result that is not the smallest within its depth is discarded; otherwise it is
booked as a deeper result. When no step can run (every kind used up on its start), the
ladder's worker takes the scheduler's next pick until a step can run again (version 10).
The free step is a lottery: its median saving was 0.7 %, but a
few runs saved 10-58 % (ex252 in version 8: 308/24 -> 163/35), and such a jump is a fixed
function of start and seed, so each new smallest AIG gives it a new chance.

Output curve: the Pareto front of every AIG met (trial points included), so the depth
teammate also gets the small deep AIGs.

Stopping: the time budget runs out, or no action is expected to lower the curve value by
at least --min-rate percent per minute.

Outputs, under --out (default area/v10/data/curves/<benchmark>/run):
    front/<benchmark>_L<levels>_A<ands>.aig   the final curve (Pareto of every AIG met)
    nodes.csv     every AIG met: size, origin, status (input, pressed, accepted, trial,
                  ...); "(front)" marks the points of the final curve
    actions.csv   every action run: what, on which point, time, sizes before and after,
                  why it was picked (guarantee, value, floor or ladder), what became of the
                  result and the id of the AIG it added (result); for a pull, mu and sigma
                  are the drawn level and AND ratios

Usage (inside Ubuntu, from the repository root):

    python3 area/v10/curve.py area/v10/data/curves/ex204/input --budget 2400 -j 8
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

from common import CURVES, REPO, apply_script, check_equivalence, find_truth, write_csv

# The eSLIM command. &eslim3 only exists in ABC builds of 10-16 Nov 2026 (commits 5fa6c486
# to aedfb546); commit ab6cebdd removed it again and folded the work into &eslim2. With a
# missing command ABC aborts the whole script, so every press, extension and ladder run
# that contains it fails. Default &eslim3; on a newer ABC run with  ESLIM_CMD=&eslim2
# (src/pipeline.py checks the ABC and sets this by itself).
ESLIM = os.environ.get("ESLIM_CMD", "&eslim3")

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
LADDER_STEPS = (0.25, 0.50, 1.00, None)   # depth caps of the ladder (None: the free step)
FREE_GROWTH = 2.0       # expected relative level growth of a free extension before any run
PRIOR_WEIGHT = 2        # K: how many observations the prior is worth
DECAY = 0.5             # each repeat of an action on the same point gains about half
SIGMA_MIN = 0.005
FLOOR = 0.05            # chance to try an unpromising lineage or trial point when nothing
                        # else pays
# A lineage at most TWIN behind a point that is no deeper is a twin of it: pressing both is
# doing the work twice (v5, ex297: 29 of 53 minutes of pressing went to such lineages).
TWIN = 0.01
EXTEND_STEPS = (0.10, 0.25, 0.50)
# Pull (version 8): remap a point to fewer levels, then press it once. Priors (version 10)
# measured on the 300 pulls of versions 8 and 9: &dch; &if -g removed a level in 97 of 179,
# &sopb in 77 of 121; the ratios are those of the pulls that removed a level.
# kind: (ABC script of the remapping, prior chance to remove a level,
#        prior level ratio (mean, sd), prior AND ratio (mean, sd))
PULL = {
    "pull if": ("&get; &dch; &if -g; &put", 0.54, (0.87, 0.08), (1.06, 0.06)),
    "pull sopb": ("&get; &sopb; &put", 0.64, (0.87, 0.10), (1.11, 0.09)),
}

NODE_FIELDS = ["id", "and", "lev", "status", "origin", "parent", "action", "created",
               "cec", "file"]
ACTION_FIELDS = ["start", "end", "action", "target", "before", "after", "gain", "mu",
                 "sigma", "drawn", "value", "pick", "outcome", "result"]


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


class Curve:
    """All AIGs met for one benchmark, the working curve and the gain model."""

    def __init__(self, args, workdir):
        self.args, self.workdir = args, workdir
        self.nodes, self.lock = [], threading.Lock()
        self.first_gains = {name: [] for name in PRIORS}
        self.durations = {name: [] for name in [*PRIORS, *PULL]}
        self.pull_seen = {name: [] for name in PULL}   # (L'/L, A'/A) of pulls that removed a level
        self.pull_runs = {name: [0, 0] for name in PULL}   # [pulls, pulls that removed a level]
        self.free_levels = []   # relative level growth of every free extension
        self.depth_limit = 0    # L_max: deepest counted level (set from the inputs)
        self.pressed_levels = set()  # depths of the curve whose point got its first press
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

    def tip(self):
        """P: the smallest point of the working curve."""
        return self.front()[-1]

    def heads(self):
        """Lineages still open: accepted AIGs not superseded by a pressed child.

        Points of the working curve are heads; so are inputs and their pressed descendants
        that the curve currently dominates: a different structure that is behind now may
        still overtake after pressing.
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

    def book_deeper(self, node):
        """Version 9: the status of a result that may lie deeper than the tip. Accepted if the
        working curve does not dominate it and it lies within the counted levels, a trial
        point if it lies deeper than that, dominated otherwise. Returns the status."""
        if self.dominated(node):
            node.status = "dominated"
        elif node.level <= self.depth_limit:
            node.status = "accepted"
        else:
            node.status = "trial"
        return node.status

    def staircase(self):
        """{L: a(L)} for every counted level L: the smallest ANDs of the output curve within
        L levels, from its shallowest point down to depth_limit."""
        front = self.output_front()
        stair, best, k = {}, math.inf, 0
        for level in range(front[0].level, self.depth_limit + 1):
            while k < len(front) and front[k].level <= level:
                best = min(best, front[k].and_count)
                k += 1
            stair[level] = best
        return stair

    def value(self, stair, level, and_count):
        """How much a new AIG would lower the curve value phi = mean over the counted
        levels of log a(L): the mean of log(a(L) / ands) over the levels it would improve."""
        if not stair:
            return 0.0
        gain = sum(math.log(a / and_count) for l, a in stair.items()
                   if l >= level and a > and_count)
        return gain / len(stair)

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

    def pull_chance(self, name):
        """q: the chance that pull `name` removes a level, the prior counting as K pulls."""
        runs, removed = self.pull_runs[name]
        return (removed + PRIOR_WEIGHT * PULL[name][1]) / (runs + PRIOR_WEIGHT)

    def pull_draw(self, name, rng):
        """A drawn (level ratio, AND ratio) of pull `name`, or None if the draw keeps the depth
        (version 10). The ratios: the prior, pulled towards the ratios of the pulls on this
        benchmark that removed a level (prior weight K), the spread shrinking with them."""
        if rng.random() >= self.pull_chance(name):
            return None
        seen = self.pull_seen[name]
        n = len(seen)
        draws = []
        for k, (mu0, sigma0) in enumerate(PULL[name][2:]):
            mu = (sum(s[k] for s in seen) + PRIOR_WEIGHT * mu0) / (n + PRIOR_WEIGHT)
            draws.append(rng.gauss(mu, sigma0 / math.sqrt(1 + n / PRIOR_WEIGHT)))
        return draws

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
    """All actions worth considering now. "at" is the depth their result is valued at;
    "explore" marks the actions that keep a FLOOR chance when they are worth nothing."""
    actions = []
    slice_ = min(args.slice, int(remaining))
    # Only one &rrr2 variant per point at a time: run side by side on the same AIG they
    # often return the same result (v5: 0.7-6.4 minutes per benchmark).
    rrr_busy = {target for target, kind in busy if kind.startswith("rrr2")}
    for node in curve.heads():
        behind = curve.behind(node)
        operators = dict(PRESS)
        if node.and_count <= args.small_nodes:
            operators.update(SMALL_PRESS)
        for kind, (script, seconds, _, _) in operators.items():
            if "{slice}" in script and slice_ < 30:
                continue
            if kind.startswith("rrr2") and node.id in rrr_busy:
                continue
            limit_seconds = seconds or (slice_ if "{slice}" in script else args.rrr_time)
            actions.append({"kind": kind, "target": node, "model": kind,
                            "script": script.format(rrr=args.rrr_time, slice=slice_),
                            "seconds": curve.seconds(kind, limit_seconds),
                            "limit": node.level, "at": node.level, "explore": behind > 0,
                            "twin": 0 < behind <= TWIN})
    tip = curve.tip()
    ext_slice = min(args.extend_slice, int(remaining))
    if ext_slice >= 30:
        for step in EXTEND_STEPS:
            extra = max(1, round(tip.level * step))
            actions.append({
                "kind": f"extend+{extra}", "target": tip, "model": "extend",
                "script": (f"&get; &rrr2 -M {round(100 * extra / tip.level)} -Y 1 "
                           f"-T {args.rrr_time}; &put; &get; {ESLIM} -T {ext_slice} -V 0; "
                           f"&put"),
                "seconds": args.rrr_time + ext_slice, "limit": tip.level + extra,
                "at": tip.level + extra, "explore": False})   # valued at its deepest
        growth = curve.free_growth()
        actions.append({
            "kind": "extend free", "target": tip, "model": "extend free",
            "script": (f"&get; &rrr2 -M -1 -Y 1 -R {args.seed} -T {args.rrr_time}; &put; "
                       f"&get; {ESLIM} -D 0 -T {ext_slice} -V 0; &put"),
            "seconds": args.rrr_time + ext_slice, "limit": 10 ** 9,
            "at": round(tip.level * (1 + growth)), "explore": False})
    # Pull (version 8): every point of the output curve but the shallowest, valued at the
    # depth its result is drawn at (see choose).
    rrr = min(args.rrr_time, int(remaining))
    for node in curve.output_front()[1:] if rrr >= 30 else []:
        for kind, (script, *_) in PULL.items():
            actions.append({"kind": kind, "target": node, "model": kind, "pull": True,
                            "script": f"{script}; &get; &rrr2 -Y 1 -T {rrr}; &put",
                            "seconds": curve.seconds(kind, rrr), "limit": node.level - 1,
                            "explore": False})
    for node in curve.trials():
        if slice_ < 30:
            continue
        actions.append({"kind": "try", "target": node, "model": "eslim3",
                        "script": f"&get; {ESLIM} -T {slice_} -V 0; &put",
                        "seconds": slice_, "limit": node.level,
                        "at": node.level, "explore": True})
    # One run of each kind per point at a time; different kinds may run side by side.
    # An action that already found nothing on this very AIG is not repeated on it.
    return [a for a in actions if (a["target"].id, a["kind"]) not in busy
            and a["kind"] not in a["target"].exhausted]


def is_press(action):
    return action["kind"] in PRESS or action["kind"] in SMALL_PRESS


def choose(curve, actions, rng, args):
    """Thompson sampling: draw a gain for every action, turn it into the drop of the curve
    value it would cause, and pick the best drop per second.

    Guarantee first (version 6): as long as a point of the working curve sits at a depth
    whose point has not been pressed, one of the press actions on such points is run (the
    best drawn relative gain per second), whatever the curve value says."""
    stair = curve.staircase()
    on_curve = {n.id for n in curve.front()}
    for action in actions:
        target = action["target"]
        if action.get("pull"):
            # Drawn level and AND ratios; the result counts at the depth it is drawn at. A draw
            # that keeps the depth is worth nothing (version 10).
            draw = curve.pull_draw(action["model"], rng)
            if draw is None:
                action.update(at=target.level, mu=1.0, sigma=1.0, drawn=0.0, value=0.0)
                continue
            level_ratio, and_ratio = draw
            at = min(action["limit"], max(1, round(target.level * level_ratio)))
            ands = target.and_count * max(0.05, and_ratio)
            action.update(at=at, mu=level_ratio, sigma=and_ratio,
                          drawn=1 - ands / target.and_count,
                          value=curve.value(stair, at, ands))
            continue
        mu, sigma = curve.estimate(target, action["model"])
        drawn = max(0.0, rng.gauss(mu, sigma))
        value = curve.value(stair, action["at"], target.and_count * (1 - drawn))
        action.update(mu=mu, sigma=sigma, drawn=drawn, value=value)
    owed = [a for a in actions if is_press(a) and a["target"].id in on_curve
            and a["target"].level not in curve.pressed_levels]
    if owed:
        best = max(owed, key=lambda a: a["drawn"] / a["seconds"])
        best["pick"] = "guarantee"
        return best
    best, best_rate, fallback = None, args.min_rate / 100 / 60, None
    for action in actions:
        # A twin of a better point is not valued at all: it only keeps the FLOOR chance.
        if not action.get("twin") and action["value"] / action["seconds"] > best_rate:
            best, best_rate = action, action["value"] / action["seconds"]
        elif fallback is None and action["explore"] and rng.random() < FLOOR:
            fallback = action   # a behind lineage or a trial point keeps a small chance
    if best is not None:
        best["pick"] = "value"
        return best
    if fallback is not None:
        fallback["pick"] = "floor"
    return fallback


def settle(curve, action, result, log, args):
    """Book the result of an action into the curve and the gain model."""
    target = action["target"]
    before = f"{target.and_count}/{target.level}"
    row = {"start": f"{action['started']:.0f}", "end": f"{time.time() - curve.start:.0f}",
           "action": action["kind"], "target": target.id, "before": before,
           "mu": f"{action['mu']:.4f}", "sigma": f"{action['sigma']:.4f}",
           "drawn": f"{action['drawn']:.4f}",
           "value": f"{action['value']:.5f}" if "value" in action else "",
           "pick": action.get("pick", "")}
    if result is None:
        if action.get("pull"):
            target.exhausted.add(action["kind"])
        row.update(after="", gain="", outcome="failed")
        log.append(row)
        return
    path, and_count, level = result
    gain = (target.and_count - and_count) / target.and_count
    row.update(after=f"{and_count}/{level}", gain=f"{gain:.4f}")
    if action.get("pull"):
        # A pull runs once per point; its result is a new point if the working curve does
        # not dominate it, whatever it cost in ANDs, and is deleted otherwise.
        target.exhausted.add(action["kind"])
        curve.durations[action["model"]].append(time.time() - curve.start - action["started"])
        curve.pull_runs[action["model"]][0] += 1
        if level < target.level:
            curve.pull_runs[action["model"]][1] += 1
            curve.pull_seen[action["model"]].append((level / target.level,
                                                     and_count / target.and_count))
        moved = (f"{target.level - level} levels fewer, "
                 f"{100 * (and_count / target.and_count - 1):+.1f}% ANDs")
        node = curve.add(path, and_count, level, "trial", "pull", target, action["kind"])
        status = curve.book_deeper(node)
        if status == "dominated":
            curve.nodes.pop()   # the archive keeps no dominated pull result (version 8)
            path.unlink(missing_ok=True)
            row["outcome"] = f"dominated ({moved})"
        else:
            row.update(result=node.id, outcome=f"{status} ({moved})")
        log.append(row)
        return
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
    if is_press(action):
        node = curve.add(path, and_count, level, "pressed", "press", target, action["kind"])
        target.superseded = True   # the child is smaller and no deeper
        row["outcome"] = "pressed" if curve.behind(node) == 0 else \
            f"pressed (behind {100 * curve.behind(node):.1f}%)"
    else:
        node = curve.add(path, and_count, level, "trial", action["kind"], target,
                         action["kind"])
        status = curve.book_deeper(node)
        row["outcome"] = status if status != "trial" else \
            f"trial (deeper than {curve.depth_limit})"
    row["result"] = node.id
    log.append(row)


def ladder_action(curve, args, remaining, turn, busy):
    """The next ladder run: the first step of the rotation, from `turn` on, that can run.
    Capped steps start from the smallest AIG of the output curve within their cap, the free
    step from the smallest AIG met so far. Every run gets a new seed."""
    if remaining < 120:
        return None
    tip = curve.tip()
    rrr = min(args.rrr_time, int(remaining / 3))
    slice_ = min(args.extend_slice, int(remaining) - rrr)
    seed = args.seed + turn
    for k in range(len(LADDER_STEPS)):
        step = LADDER_STEPS[(turn + k) % len(LADDER_STEPS)]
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
                "seconds": rrr + slice_, "limit": cap, "mu": mu, "sigma": sigma, "drawn": mu,
                "pick": "ladder"}
    return None


def main():
    parser = argparse.ArgumentParser(description="Curve-based area optimization of one "
                                     "benchmark.")
    parser.add_argument("inputs", type=Path, help="folder with the AIGs of one benchmark")
    parser.add_argument("--out", type=Path, help="output folder "
                        "(default: area/v10/data/curves/<benchmark>/run)")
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
    parser.add_argument("--depth-span", type=float, default=2.0,
                        help="the curve value counts, and deeper results are accepted, up to "
                             "this multiple of the deepest input's levels (default: 2)")
    parser.add_argument("--ladder-workers", type=int, default=2,
                        help="parallel runs reserved for the ladder, 0 turns it off "
                             "(default: 2)")
    parser.add_argument("--min-rate", type=float, default=0.01,
                        help="least expected drop of the curve value worth running, in "
                             "percent per minute (default: 0.01)")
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
        curve.depth_limit = math.ceil(args.depth_span * max(n.level for n in curve.nodes))
        print(f"curve value counts, and deeper results are accepted, up to "
              f"{curve.depth_limit} levels", flush=True)

        busy, running = set(), {}
        idle_rounds, ladder_turn = 0, 0
        scheduled = max(1, args.jobs - args.ladder_workers)

        def launch(action):
            action["started"] = time.time() - curve.start
            busy.add((action["target"].id, action["kind"]))
            running[pool.submit(run_action, curve, action, args)] = action

        with ThreadPoolExecutor(max_workers=max(args.jobs, scheduled + args.ladder_workers)) as pool:
            while True:
                remaining = args.budget - (time.time() - curve.start)
                # The ladder's workers are reserved for it; one with no step to run serves the
                # scheduler until a step can run again (version 10). At most J runs at a time.
                ladder_idle = False
                while sum(a["kind"].startswith("ladder")
                          for a in running.values()) < args.ladder_workers \
                        and len(running) < args.jobs:
                    action = ladder_action(curve, args, remaining, ladder_turn, busy)
                    if action is None:
                        ladder_idle = True
                        break
                    ladder_turn += 1
                    launch(action)
                while remaining > 30 and len(running) < args.jobs and (ladder_idle or sum(
                        not a["kind"].startswith("ladder") for a in running.values()) < scheduled):
                    action = choose(curve, candidate_actions(curve, busy, args, remaining),
                                    rng, args)
                    if action is None:
                        break
                    if is_press(action):
                        # Marked at the start, so the other workers do not pick it too.
                        curve.pressed_levels.add(action["target"].level)
                    launch(action)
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
