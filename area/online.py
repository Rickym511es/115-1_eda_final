#!/usr/bin/env python3
"""Online search of area_strategy.pdf, Sec. 5, with the four schedulers of its Sec. 6.

One root per benchmark (docs/strategy_check.pdf, item 5): every input AIG of the benchmark is a
start; L0 and A0 come from the shallowest input. Workers choose a (start, action, seed) tuple,
run it, check the result against the truth table, and book its gain in Q (Eq. 1) against the
live front at completion. Results shallower than their start are archived with --keep-shallower,
which the final version uses (the structural multi-depth starts are not ABC-normalized, so cheap
press actions often cut depth and ANDs together); without it they are only logged in
shallower.csv.

Schedulers
  random      uniform over eligible tuples
  exhaustive  every eligible action at one start, then the child of the best measured
              gain/time action, else the oldest start with untried tuples
  action      argmax of E[dQ]/E[t] over the pooled outcomes of the action
  knn         the same rule over the outcomes of the k nearest training starts

Version 2 (strategy_check.pdf, "Version 2"), for the action and knn schedulers:
  --overhead 0       the rate estimate uses the measured seconds (they include ABC and CEC)
  --memory           rank by (k*g + G_a) / (k*t + T_a), G_a and T_a the realized gain and
                     seconds of the action so far in this run (the pool counts as k runs)
  --root-quota q     while press actions at the root depth L0 hold less than a share q of the
                     worker time, the next action is a press action on an AIG at L0
  --root-smallest    version 2b: only on the smallest AIG at L0; the quota pauses once every
                     press action and seed has been tried there

Version 3 (area_strategy.pdf, Sec. 7), the deep-end lane:
  --deep-lane STEPS  one worker runs a chain on the smallest AIG of the archive, at any depth:
                     steps of --lane-time seconds cycling through STEPS (comma separated;
                     rrr = &rrr2 -Y 2 -M -1, es1 = &eslim2 -D 1, es0 = &eslim2 -D 0, oes0 =
                     orchestrate -l then &eslim2 -D 0), each from
                     the smallest AIG at that moment. The lane pauses after --lane-pause steps in
                     a row without a smaller AIG and resumes when another worker finds one. Its
                     results enter the archive under the usual rules (CEC, --keep-shallower);
                     its seconds are booked apart, so neither the memory nor the root quota sees
                     them.
  --lane-max-ands N  the lane runs only if the smallest input AIG has at most N ANDs (0: always)

Run inside WSL from the repository root:
  python3 area/online.py --bench ex276 --scheduler knn --k 5 --memory --overhead 0 \\
      --root-quota 0.4 --root-smallest --keep-shallower --out runs/ex276_area
The final version is the kNN line above (version 2b, keeping shallower results); --workers 2
and --deadline 3600 are the defaults, --pool defaults to area/pool. The 15 tests use
area/starts/<bench> (build_starts.py: the structural multi-depth starts and the teammates' input
AIG curve, v2b's inputs, the smallest AIG of every depth).
"""
import argparse
import csv
import glob
import math
import os
import random
import sys
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import library as lib  # noqa: E402
from structural_inputs import STARTS, add_snapshot_argument, verified_roots

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEEDS = 3
# version 3: steps of the deep-end lane (depth free, so they are free ladder steps)
LANE_STEPS = {
    "rrr": "&rrr2 -Y 2 -M -1 -R {seed} -T {t}",
    "es1": "&eslim2 -D 1 -T {t} -N {seed} -V 0",
    "es0": "&eslim2 -D 0 -T {t} -N {seed} -V 0",
    "oes0": "&put; orchestrate -l; &get; &eslim2 -D 0 -T {t} -N {seed} -V 0",
}


class Node:
    def __init__(self, ident, path, L, A, PI, PO, parent, action, born, family, digest):
        self.id, self.path, self.L, self.A = ident, path, L, A
        self.PI, self.PO, self.parent, self.action = PI, PO, parent, action
        self.born, self.family, self.hash = born, family, digest


# ---------------------------------------------------------------------------- outcome pools

def features(L, A, PI, PO, L0, A0, family):
    return [math.log(max(A, 1)), L / max(L0, 1), A / max(A0, 1), math.log(max(PI, 1)),
            math.log(max(PO, 1)), 0.0 if family == "input" else 1.0]


class Pool:
    """Measured outcomes per action: (feature vector, L ratio, A ratio, seconds, ok)."""

    def __init__(self, stage_dir, names):
        self.rows = {n: [] for n in names}
        snaps = {}
        for f in ("snapshots.csv",):
            path = os.path.join(stage_dir, f)
            if os.path.exists(path):
                for s in csv.DictReader(open(path)):
                    snaps.setdefault(s["bench"], []).append(s)
        root = {}
        for b, ss in snaps.items():
            ins = [s for s in ss if s["prev"] == "input"]
            L0 = min(int(s["L"]) for s in ins)
            A0 = min(int(s["A"]) for s in ins if int(s["L"]) == L0)
            root[b] = (L0, A0)
        for f in ("S2.csv", "S3.csv"):
            path = os.path.join(stage_dir, f)
            if not os.path.exists(path):
                continue
            for r in csv.DictReader(open(path)):
                if r["action"] not in self.rows:
                    continue
                if not (r["variant"] in ("base", "seed2") or r["variant"].startswith("after ")):
                    continue
                L0, A0 = root[r["bench"]]
                sL, sA = int(r["start_L"]), int(r["start_A"])
                fam = "input" if r["prev"] == "input" else "other"
                x = features(sL, sA, int(r["PI"]), int(r["PO"]), L0, A0, fam)
                ok = r["status"] == "ok" and r["L"] != ""
                rl = int(r["L"]) / sL if ok else 1.0
                ra = int(r["A"]) / sA if ok else 1.0
                self.rows[r["action"]].append((x, rl, ra, float(r["seconds"]), ok))
        allx = [o[0] for rows in self.rows.values() for o in rows]
        n = max(len(allx), 1)
        dim = len(allx[0]) if allx else 6
        self.mean = [sum(x[i] for x in allx) / n for i in range(dim)]
        self.std = [max(1e-6, math.sqrt(sum((x[i] - self.mean[i]) ** 2 for x in allx) / n))
                    for i in range(dim)]

    def scaled(self, x):
        return [(v - m) / s for v, m, s in zip(x, self.mean, self.std)]

    def outcomes(self, name, x=None, k=None):
        rows = self.rows.get(name, [])
        if k is None or x is None or len(rows) <= k:
            return rows
        z = self.scaled(x)
        dist = [(sum((a - b) ** 2 for a, b in zip(z, self.scaled(o[0]))), i)
                for i, o in enumerate(rows)]
        dist.sort()
        return [rows[i] for _, i in dist[:k]]


# ---------------------------------------------------------------------------- the search

class Search:
    def __init__(self, args):
        self.args = args
        self.rng = random.Random(args.seed)
        self.actions = [lib.LIBRARY[n] for n in args.actions]
        self.truth = os.path.join(ROOT, "benchmarks/truth", f"{args.bench}.truth")
        self.out = args.out
        os.makedirs(os.path.join(self.out, "aig"), exist_ok=True)
        self.lock = threading.Lock()
        self.start = time.time()
        self.nodes, self.hashes = [], set()
        self.version, self.cache, self.base = 0, {}, None
        self.tried, self.reserved = set(), set()
        self.log, self.trace, self.shallower = [], [], []
        self.batch = None          # exhaustive scheduler: the running batch
        # strategy_check.pdf, item 1: optionally archive results shallower than their start
        self.legal = lib.LEGAL + (("shallower",) if args.keep_shallower else ())
        self.next_start = None
        # version 2: realized gain and seconds per action, worker time booked and running
        self.memory = {a.name: [0.0, 0.0] for a in self.actions}
        self.work = {"all": 0.0, "root": 0.0, "lane": 0.0}
        self.running = {}
        root_dir = args.input_dir or lib.roots_dir(args.bench)
        bundled = os.path.realpath(root_dir) == os.path.realpath(STARTS / args.bench)
        if bundled:
            inputs = verified_roots(STARTS, args.bench, self.truth)
        else:
            inputs = sorted(glob.glob(os.path.join(root_dir, "*.aig")))
        if args.structural_roots and not (bundled and os.path.realpath(args.structural_roots)
                                         == os.path.realpath(STARTS)):
            inputs.extend(verified_roots(args.structural_roots, args.bench, self.truth))
        for f in inputs:
            st = lib.aig_stats(f)
            digest = lib.aig_hash(f)
            if st and digest not in self.hashes:
                self.add(f, st[0], st[1], st[2], st[3], None, "input", "input", digest)
        if not self.nodes:
            raise ValueError(f"{args.bench}: no readable starting AIGs in {root_dir}")
        self.L0 = min(n.L for n in self.nodes)
        self.A0 = min(n.A for n in self.nodes if n.L == self.L0)
        # version 3: the deep-end lane, for roots whose smallest input is small enough
        self.lane = None
        if args.deep_lane and (args.lane_max_ands <= 0
                               or min(n.A for n in self.nodes) <= args.lane_max_ands):
            steps = [lib.Action(f"lane {s}", "ladder", LANE_STEPS[s], args.lane_time, cap="free")
                     for s in args.deep_lane.split(",")]
            self.lane = {"steps": steps, "count": 0, "fails": 0, "busy": False,
                         "paused": None, "cut": 0}
        self.pool = None
        if args.scheduler in ("action", "knn"):
            self.pool = Pool(args.pool, args.actions)
        self.note("start")

    # archive -----------------------------------------------------------------
    def elapsed(self):
        return time.time() - self.start

    def add(self, path, L, A, PI, PO, parent, action, family, digest):
        node = Node(len(self.nodes), path, L, A, PI, PO, parent, action,
                    time.time() - self.start, family, digest)
        self.nodes.append(node)
        self.hashes.add(digest)
        self.version += 1
        return node

    def points(self):
        return [(n.L, n.A) for n in self.nodes]

    def front_nodes(self):
        best, low = [], math.inf
        for n in sorted(self.nodes, key=lambda n: (n.L, n.A, n.id)):
            if n.A < low:
                best.append(n)
                low = n.A
        return best

    def Q(self):
        return lib.quality(self.points(), self.L0, self.A0)

    def note(self, event):
        self.trace.append({"seconds": round(self.elapsed(), 1), "event": event,
                           "Q": round(self.Q(), 6), "points": len(self.front_nodes()),
                           "archive": len(self.nodes)})

    # eligibility ---------------------------------------------------------------
    def remaining(self):
        return self.args.deadline - self.elapsed()

    def eligible(self):
        """Eligible (node, action, seed) tuples, first untried seed per (node, action)."""
        left = self.remaining()
        front = {n.id for n in self.front_nodes()}
        out = []
        for node in self.nodes:
            for act in self.actions:
                if act.limit + lib.OVERHEAD > left:
                    continue
                if act.family == "ladder" and node.id not in front:
                    continue
                for seed in act.seeds(SEEDS, self.args.seed_offset):
                    key = (node.id, act.name, seed)
                    if key in self.tried or key in self.reserved:
                        continue
                    if any((node.id, act.name, s) in self.reserved
                           for s in act.seeds(SEEDS, self.args.seed_offset)):
                        break   # one seed of an action per start at a time
                    out.append((node, act, seed))
                    break
        return out

    # scores ------------------------------------------------------------------
    def expected_rate(self, node, act):
        key = (node.id, act.name, self.version)
        if key in self.cache:
            return self.cache[key]
        if self.base is None or self.base[0] != self.version:
            self.base = (self.version, lib.Staircase(self.points(), self.L0, self.A0))
        x = features(node.L, node.A, node.PI, node.PO, self.L0, self.A0, node.family)
        k = self.args.k if self.args.scheduler == "knn" else None
        outs = self.pool.outcomes(act.name, x, k)
        if not outs:
            return 0.0, 0.0
        total_gain = total_time = 0.0
        for _, rl, ra, sec, ok in outs:
            total_time += sec + self.args.overhead
            if not ok:
                continue
            L = max(1, round(node.L * rl))
            A = node.A * ra
            if lib.direction(act, node.L, node.A, L, A) not in self.legal:
                continue
            total_gain += self.base[1].gain(L, A)
        n = len(outs)
        self.cache[key] = (total_gain / n, total_time / n)
        return self.cache[key]

    def choose(self):
        cands = self.eligible()
        if not cands:
            return None
        sched = self.args.scheduler
        if sched == "random":
            return self.rng.choice(cands)
        if sched == "exhaustive":
            return self.choose_exhaustive(cands)
        if self.root_due():
            root = [c for c in cands if self.is_root_press(c[0], c[1])]
            if self.args.root_smallest:   # version 2b: only the smallest AIG at L0
                target = min((n for n in self.nodes if n.L == self.L0), key=lambda n: (n.A, n.id))
                root = [c for c in root if c[0] is target]
            if root:   # smallest AIG first when every score is zero
                cands = sorted(root, key=lambda c: (c[0].A, c[0].id))
        best, best_score = None, 0.0
        for node, act, seed in cands:
            score = self.score(node, act)
            if score > best_score + 1e-15:
                best, best_score = (node, act, seed, score), score
        if best is not None:
            return best
        # all scores are zero: remaining legal tuples in rotation (fixed order)
        turn = len(self.log) % len(self.actions)
        order = self.actions[turn:] + self.actions[:turn]
        for act in order:
            for node, a, seed in cands:
                if a is act:
                    return node, a, seed, 0.0
        return cands[0]

    def score(self, node, act):
        g, t = self.expected_rate(node, act)
        if self.args.memory:
            G, T = self.memory[act.name]
            w = self.args.k
            g, t = w * g + G, w * t + T
        return g / max(t, 1e-3)

    def is_root_press(self, node, act):
        return act.family == "press" and node.L == self.L0

    def lane_target(self):
        """Version 3: the smallest AIG of the archive (fewest ANDs, then fewest levels)."""
        return min(self.nodes, key=lambda n: (n.A, n.L, n.id))

    def lane_pick(self):
        """Version 3: the next step of the deep-end lane, or None if it is busy or paused."""
        lane = self.lane
        if lane is None or lane["busy"]:
            return None
        target = self.lane_target()
        if lane["paused"] is not None:
            if target.id == lane["paused"]:
                return None
            lane["paused"], lane["fails"] = None, 0     # another worker found a smaller AIG
        act = lane["steps"][lane["count"] % len(lane["steps"])]
        if act.limit + lib.OVERHEAD > self.remaining():
            return None
        lane["count"] += 1
        lane["busy"] = True
        return target, act, lane["count"]

    def root_due(self):
        """Version 2: is the share of worker time on press actions at L0 below the quota?
        Running actions count with their predicted seconds."""
        q = self.args.root_quota
        if q <= 0:
            return False
        root = self.work["root"] + sum(t for t, r in self.running.values() if r)
        total = self.work["all"] + sum(t for t, _ in self.running.values())
        return root <= q * total

    def choose_exhaustive(self, cands):
        batch = self.batch
        if batch is not None and (batch["pending"] or batch["running"]):
            while batch["pending"]:
                node, act, seed = batch["pending"].pop(0)
                key = (node.id, act.name, seed)
                if key in self.tried or key in self.reserved:
                    continue
                if act.limit + lib.OVERHEAD > self.remaining():
                    continue
                batch["running"] += 1
                return node, act, seed
            return None      # wait until the batch has finished
        if batch is not None:
            self.finish_batch()
        start = self.next_start
        if start is None or not any(n is start for n, _, _ in cands):
            start = self.nodes[min(n.id for n, _, _ in cands)]   # the oldest eligible start
        self.batch = {"start": start, "pending": [(n, a, s) for n, a, s in cands if n is start],
                      "running": 0, "results": [], "front": list(self.points())}
        return self.choose_exhaustive(cands)

    def finish_batch(self):
        best, best_rate = None, 0.0
        for row, child in self.batch["results"]:
            if child is None:
                continue
            g = lib.gain(self.batch["front"], [(child.L, child.A)], self.L0, self.A0)
            r = g / (row["seconds"] + lib.OVERHEAD)
            if r > best_rate:
                best, best_rate = child, r
        self.next_start = best
        self.batch = None

    # running -----------------------------------------------------------------
    def run_one(self, node, act, seed):
        name = f"n{node.id}_{act.name}_{seed}".replace(" ", "_").replace("%", "pc").replace("+", "p")
        out = os.path.join(self.out, "aig", name + ".aig")
        started = self.elapsed()
        res = lib.run_action(act, node.path, node.L, out, seed, self.truth)
        return node, act, seed, started, res, out

    def book(self, node, act, seed, started, res, out, score, lane=False):
        end = self.elapsed()
        row = {"start": round(started, 1), "end": round(end, 1), "node": node.id,
               "start_LA": f"{node.A}/{node.L}", "action": act.name, "seed": seed,
               "score": f"{score:.3g}" if score is not None else "", "status": res["status"],
               "L": res["L"], "A": res["A"], "seconds": res["seconds"], "direction": "",
               "dQ": 0.0, "child": "", "lane": 1 if lane else 0}
        child = None
        if end > self.args.deadline + 5:
            row["status"] = "late"
        elif res["status"] == "ok":
            L, A = int(res["L"]), int(res["A"])
            d = lib.direction(act, node.L, node.A, L, A)
            row["direction"] = d
            if d in self.legal:
                digest = lib.aig_hash(out)
                row["dQ"] = round(lib.gain(self.points(), [(L, A)], self.L0, self.A0), 6)
                if digest not in self.hashes:
                    child = self.add(out, L, A, node.PI, node.PO, node.id, act.name, act.family,
                                     digest)
                    row["child"] = child.id
            elif d == "shallower":
                self.shallower.append((L, A, out))
        self.log.append(row)
        if lane:   # version 3: booked apart; a smaller AIG keeps the lane going
            self.work["lane"] += res["seconds"]
            self.lane["busy"] = False
            if child is not None and (child.A, child.L) < (node.A, node.L):
                self.lane["fails"] = 0
                self.lane["cut"] += node.A - child.A
            else:
                self.lane["fails"] += 1
                if self.lane["fails"] >= self.args.lane_pause:
                    self.lane["paused"] = self.lane_target().id
            self.note(f"{act.name} on {node.id}: {row['status']} {row['direction']}")
            return
        self.memory[act.name][0] += row["dQ"]
        self.memory[act.name][1] += res["seconds"]
        self.work["all"] += res["seconds"]
        if self.is_root_press(node, act):
            self.work["root"] += res["seconds"]
        if self.batch is not None and node is self.batch["start"]:
            self.batch["running"] -= 1
            self.batch["results"].append((row, child))
        self.note(f"{act.name} on {node.id}: {row['status']} {row['direction']}")

    def run(self):
        W = self.args.workers
        running = {}
        with ThreadPoolExecutor(W) as pool:
            while True:
                while len(running) < W and self.remaining() > 0:
                    pick = self.lane_pick()      # version 3: the lane first, if it is due
                    lane = pick is not None
                    if not lane:
                        pick = self.choose()
                    if pick is None:
                        break
                    node, act, seed = pick[:3]
                    score = pick[3] if len(pick) > 3 else None
                    key = (node.id, act.name, seed)
                    self.reserved.add(key)
                    if not lane:
                        t = self.expected_rate(node, act)[1] if self.pool else 0.0
                        self.running[key] = (t or act.limit, self.is_root_press(node, act))
                    fut = pool.submit(self.run_one, node, act, seed)
                    running[fut] = (key, score, lane)
                if not running:
                    break
                done, _ = wait(list(running), timeout=5, return_when=FIRST_COMPLETED)
                for fut in done:
                    key, score, lane = running.pop(fut)
                    self.reserved.discard(key)
                    self.running.pop(key, None)
                    self.tried.add(key)
                    self.book(*fut.result(), score, lane)
                if self.remaining() <= 0 and not running:
                    break
        self.note("end")
        self.write()

    def write(self):
        def dump(name, rows):
            if not rows:
                return
            with open(os.path.join(self.out, name), "w", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)
        dump("actions.csv", self.log)
        dump("progress.csv", self.trace)
        dump("nodes.csv", [{"id": n.id, "L": n.L, "A": n.A, "parent": n.parent,
                            "action": n.action, "born": round(n.born, 1), "path": n.path}
                           for n in self.nodes])
        dump("shallower.csv", [{"L": l, "A": a, "path": p} for l, a, p in self.shallower])
        front = self.front_nodes()
        dump("front.csv", [{"L": n.L, "A": n.A, "path": n.path} for n in front])
        lane = ""
        if self.lane is not None:
            lane = (f" | lane {self.lane['count']} steps, {self.work['lane']:.0f} s, "
                    f"-{self.lane['cut']} ANDs")
        print(f"{self.args.bench} {self.args.scheduler}: Q={self.Q():.5f} front "
              + " ".join(f"{n.A}/{n.L}" for n in front) + lane, flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    add_snapshot_argument(ap)
    ap.add_argument("--input-dir", type=os.path.abspath, help="starting AIG directory for this circuit")
    ap.add_argument("--bench", required=True)
    ap.add_argument("--scheduler", choices=["random", "exhaustive", "action", "knn"],
                    required=True)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--deadline", type=float, default=3600,
                    help="seconds of the round; the search also stops when no tuple is eligible")
    ap.add_argument("--pool", default=os.path.join(ROOT, "area/pool"),
                    help="kNN training pool (snapshots.csv, S2.csv, S3.csv)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=1, help="random scheduler only")
    ap.add_argument("--seed-offset", type=int, default=0,
                    help="added to the ABC seeds of seeded actions (replicate runs); 0 = seeds 1-3")
    ap.add_argument("--k", type=int, default=10, help="neighbours of the knn scheduler")
    ap.add_argument("--actions", nargs="+", default=list(lib.LIBRARY))
    ap.add_argument("--keep-shallower", action="store_true",
                    help="archive results shallower than their start (item 1); "
                         "part of the final version")
    ap.add_argument("--overhead", type=float, default=lib.OVERHEAD,
                    help="seconds added to each pooled outcome in the rate estimate "
                         "(S5: 2; version 2: 0)")
    ap.add_argument("--memory", action="store_true",
                    help="version 2: correct the pool with this run's own results per action")
    ap.add_argument("--root-quota", type=float, default=0.0,
                    help="version 2: share of worker time reserved for press actions at L0")
    ap.add_argument("--root-smallest", action="store_true",
                    help="version 2b: the quota forces press actions on the smallest AIG at L0 "
                         "only, and nothing once all of them have been tried there")
    ap.add_argument("--deep-lane", default="",
                    help="version 3: steps of the deep-end lane, e.g. rrr,es1 (empty: no lane)")
    ap.add_argument("--lane-time", type=int, default=60, help="seconds per lane step")
    ap.add_argument("--lane-pause", type=int, default=2,
                    help="lane steps in a row without a smaller AIG before the lane pauses")
    ap.add_argument("--lane-max-ands", type=int, default=0,
                    help="run the lane only if the smallest input has at most this many ANDs "
                         "(0: always)")
    args = ap.parse_args()
    for s in filter(None, args.deep_lane.split(",")):
        if s not in LANE_STEPS:
            ap.error(f"unknown lane step {s!r}; choose from {', '.join(LANE_STEPS)}")
    args.out = os.path.abspath(args.out)
    Search(args).run()


if __name__ == "__main__":
    main()
