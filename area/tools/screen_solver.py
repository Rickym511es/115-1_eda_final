"""Recursive structure screen for complete multi-output truth tables (screen v3).

Worklist IWLS2026_Structure_Screen_Worklist, Steps 1-9. A state is (tables, k, lits): w output
tables over k local variables (tt.py layout) and the AIG literal that drives each local variable,
a primary input or an internal signal such as an encoder bit. Every state keeps the existing
constructions (a shared mux tree in two variable orders, and the grouped ROM of
structural_networks), then tries the registered decompositions that are switched on:

  shannon     split on a variable x: F = MUX(x, F0, F1), recursively on F0 and F1
  davio       in the split: F0 ^ (x & D), F1 ^ (~x & D) with D = F0 ^ F1, D solved recursively
  legacy_sub  the existing rotation, swappable-input, arithmetic and ROM checks on every
              sub-table a split produces (not on the top table, which the original screen covers)

The branch area-screen-v3 also had unate splits, output dependency, DSD, ACD, generalized
symmetry and near-symmetry. Only Shannon and Davio gave gains, so the others were deleted
(2026-12-18); legacy_sub is kept as the re-check of structure on every sub-table.

Each recursive step either shrinks the state (fewer variables or outputs) or spends one unit of
the depth budget, and a state that is already in progress is answered by its base constructions,
so the recursion terminates. All constructions go into one structurally hashed Builder, so
sub-results share gates; the cost of a candidate is the number of distinct ANDs reachable from
its outputs and the level of its deepest output. Every candidate that leaves the solver is
simulated on all rows against the input tables.
"""
from dataclasses import dataclass, field
import math
import time

import tt
import structural_networks as sn
from arithmetic_roots import AdderTree, matching_models

METHODS = ("shannon", "davio", "legacy_sub")
SPLIT = ("shannon", "davio")
# The flow's default: all three; "none" restores the original screen.
DEFAULT_METHODS = frozenset(METHODS)


def parse_methods(text):
    """'none', 'all', or a comma-separated list of METHODS. 'base' alone switches screen v3 on
    with its base constructions only (shared mux tree in two orders, grouped ROM), so their
    share of a gain can be told apart from the decompositions."""
    if text in (None, "", "none", "off"):
        return frozenset()
    if text == "all":
        return frozenset(METHODS)
    names = frozenset(x.strip() for x in text.split(",") if x.strip())
    bad = names - set(METHODS) - {"base"}
    if bad:
        raise ValueError(f"unknown screen methods: {sorted(bad)}")
    return names


@dataclass
class Config:
    methods: frozenset = frozenset()
    vars_per_level: int = 2         # split variables tried per state
    max_depth: int = 2              # split / ACD / correction levels
    keep: int = 3                   # candidates kept per state (plus the shallowest one)
    leaf_vars: int = 3              # states with at most this many variables use the base only
    max_states: int = 100000
    time_limit: float = 60.0        # seconds per circuit; the top state gives each method a share
    force_var: int = None           # tests: split the top state on this variable only
    emit: int = 12                  # candidates handed to ABC per circuit

    def on(self, name):
        return name in self.methods

    def key(self):
        return (tuple(sorted(self.methods)), self.vars_per_level, self.max_depth, self.keep,
                self.leaf_vars, self.force_var)


# ------------------------------------------------------------------------------ AIG builder

class Builder(sn.Balanced):
    """The screen's AND/inverter graph, with fanins kept for cost, simulation and BLIF output."""

    def __init__(self, n):
        super().__init__(n)
        self.fanin = {}

    def both(self, a, b):
        before = len(self.depth)
        r = super().both(a, b)
        if len(self.depth) != before:
            self.fanin[r >> 1] = (min(a, b), max(a, b))
        return r

    def cone(self, lits):
        seen = set()
        stack = [x >> 1 for x in lits]
        fan = self.fanin
        while stack:
            n = stack.pop()
            if n in seen or n not in fan:
                continue
            seen.add(n)
            a, b = fan[n]
            stack.append(a >> 1)
            stack.append(b >> 1)
        return seen

    def level(self, lits):
        return max((self.depth[x >> 1] for x in lits), default=0)

    def cost(self, lits):
        return len(self.cone(lits)), self.level(lits)

    def simulate(self, lits, n):
        """Tables of `lits` over the n primary inputs, all rows at once."""
        m = tt.full(n)
        val = {0: 0}
        for i, x in enumerate(self.inputs):
            val[x >> 1] = tt.var(i, n)
        for node in sorted(self.cone(lits)):
            a, b = self.fanin[node]
            val[node] = (val[a >> 1] ^ (m if a & 1 else 0)) & (val[b >> 1] ^ (m if b & 1 else 0))
        return tuple(val[x >> 1] ^ (m if x & 1 else 0) for x in lits)

    def evaluate_row(self, lits, row):
        """Reference evaluation of one row, node by node (independent of simulate)."""
        memo = {0: 0}
        for i, x in enumerate(self.inputs):
            memo[x >> 1] = (row >> i) & 1

        def value(lit):
            node = lit >> 1
            if node not in memo:
                a, b = self.fanin[node]
                memo[node] = value(a) & value(b)
            return memo[node] ^ (lit & 1)
        return [value(x) for x in lits]

    def blif(self, outputs):
        lines = [".model screen", ".inputs " + " ".join(f"n{x >> 1}" for x in self.inputs),
                 ".outputs " + " ".join(f"y{i}" for i in range(len(outputs))), ".names n0"]
        for node in sorted(self.cone(outputs)):
            a, b = self.fanin[node]
            lines.append(f".names n{a >> 1} n{b >> 1} n{node}")
            lines.append(f"{1 - (a & 1)}{1 - (b & 1)} 1")
        for i, lit in enumerate(outputs):
            lines.append(f".names n{lit >> 1} y{i}")
            lines.append(f"{1 - (lit & 1)} 1")
        lines.append(".end")
        return "\n".join(lines) + "\n"


class View:
    """The builder with a different input list, for legacy constructions that read g.inputs."""

    def __init__(self, g, inputs):
        self._g = g
        self.inputs = list(inputs)

    def __getattr__(self, name):
        return getattr(self._g, name)


class Refs:
    """Reference counts of the AND nodes under a set of output literals (incremental area)."""

    def __init__(self, g):
        self.fan = g.fanin
        self.ref = {}
        self.size = 0

    def add(self, lit):
        stack = [lit >> 1]
        fan, ref = self.fan, self.ref
        while stack:
            n = stack.pop()
            if n not in fan:
                continue
            c = ref.get(n, 0) + 1
            ref[n] = c
            if c == 1:
                self.size += 1
                a, b = fan[n]
                stack.append(a >> 1)
                stack.append(b >> 1)

    def remove(self, lit):
        stack = [lit >> 1]
        fan, ref = self.fan, self.ref
        while stack:
            n = stack.pop()
            if n not in fan:
                continue
            c = ref[n] - 1
            ref[n] = c
            if c == 0:
                self.size -= 1
                a, b = fan[n]
                stack.append(a >> 1)
                stack.append(b >> 1)


@dataclass
class Cand:
    """A construction of one state: output literals (the AIG roots, in the state's output
    order), its method summary (`tag`, with the split variable where there is one), the methods
    used anywhere below it, its cost, and the tags of its sub-functions (`src`)."""
    outs: tuple
    tag: str
    area: int
    depth: int
    used: frozenset = field(default_factory=frozenset)
    src: str = ""

    @property
    def method(self):
        return self.tag.split("(")[0].split(":")[0]


# ------------------------------------------------------------------------------ the solver

class Solver:
    def __init__(self, n, config=None):
        self.n = n
        self.cfg = config or Config()
        self.g = Builder(n)
        self.cache = {}
        self.active = set()
        self.states = 0
        self.t0 = time.time()
        self.deadline = self.t0 + self.cfg.time_limit
        self.local = math.inf           # the current top-level method's share of the time
        self.stats = {}
        self.events = []        # (method, detail) of detector hits, for tests and reports

    # ---------------------------------------------------------------- bookkeeping
    def count(self, method, what, k=1):
        s = self.stats.setdefault(method, {"hit": 0, "built": 0})
        s[what] = s.get(what, 0) + k

    def hit(self, method, detail=""):
        self.count(method, "hit")
        if len(self.events) < 10000:
            self.events.append((method, detail))

    def over(self):
        now = time.time()
        return self.states >= self.cfg.max_states or now > self.deadline or now > self.local

    def cand(self, outs, tag, used=(), src=""):
        outs = tuple(outs)
        a, d = self.g.cost(outs)
        return Cand(outs, tag, a, d, frozenset(used), src[:400])

    def select(self, cands):
        unique = {}
        for c in cands:
            if c.outs not in unique or (c.area, c.depth) < (unique[c.outs].area, unique[c.outs].depth):
                unique[c.outs] = c
        ranked = sorted(unique.values(), key=lambda c: (c.area, c.depth, c.tag))
        keep = ranked[:self.cfg.keep]
        shallow = min(ranked, key=lambda c: (c.depth, c.area, c.tag))
        if shallow not in keep:
            keep.append(shallow)
        return keep

    # ---------------------------------------------------------------- normalization
    def trivial(self, f, k, lits):
        if f == 0:
            return 0
        m = tt.full(k)
        if f == m:
            return 1
        if f.bit_count() == 1 << (k - 1):
            for j in range(k):
                v = tt.var(j, k)
                if f == v:
                    return lits[j]
                if f == m ^ v:
                    return lits[j] ^ 1
        return None

    def normalize(self, fs, k, lits):
        """Constants, single literals, duplicate or complementary outputs, output polarity and
        unused variables. Returns None for a core state, else (core, kk, core_lits, fixed, where)."""
        m = tt.full(k)
        fixed = [None] * len(fs)
        where = [None] * len(fs)
        index = {}
        core = []
        changed = False
        for j, f in enumerate(fs):
            lit = self.trivial(f, k, lits)
            if lit is not None:
                fixed[j] = lit
                changed = True
                continue
            phase = f & 1
            h = f ^ m if phase else f
            changed |= bool(phase)
            if h in index:
                changed = True
            else:
                index[h] = len(core)
                core.append(h)
            where[j] = (index[h], phase)
        if core:
            sub, keep = tt.shrink(core, k)
            changed |= len(keep) != k
        else:
            sub, keep = (), []
        if not changed:
            return None
        return sub, len(keep), [lits[i] for i in keep], fixed, where

    def remap(self, c, fixed, where):
        outs = [fixed[j] if fixed[j] is not None else c.outs[where[j][0]] ^ where[j][1]
                for j in range(len(fixed))]
        return self.cand(outs, c.tag, c.used, c.src)

    # ---------------------------------------------------------------- entry points
    def solve(self, fs, k, lits, depth):
        fs = tuple(fs)
        lits = tuple(lits)
        key = (fs, k, lits, depth, self.cfg.key())
        if key in self.cache:
            return self.cache[key]
        if key in self.active:              # a state in progress: answer with the base only
            return self.select(self.base(fs, k, lits))
        self.active.add(key)
        try:
            norm = self.normalize(fs, k, lits)
            if norm is None:
                result = self.select(self.core(fs, k, lits, depth))
            else:
                sub, kk, sl, fixed, where = norm
                if sub:
                    inner = self.solve(sub, kk, sl, depth)
                    result = [self.remap(c, fixed, where) for c in inner]
                else:
                    result = [self.cand(fixed, "const")]
        finally:
            self.active.discard(key)
        self.cache[key] = result
        return result

    def run(self, fs, k=None):
        """All candidates of the top state (not trimmed), mapped to the original outputs,
        verified by simulation. Each top method keeps its smallest and its shallowest."""
        k = self.n if k is None else k
        lits = tuple(self.g.inputs[:k])
        norm = self.normalize(tuple(fs), k, lits)
        if norm is None:
            cands = self.core(tuple(fs), k, lits, self.cfg.max_depth, top=True)
        else:
            sub, kk, sl, fixed, where = norm
            cands = ([self.remap(c, fixed, where) for c in self.core(sub, kk, sl, self.cfg.max_depth, top=True)]
                     if sub else [self.cand(fixed, "const")])
        good = []
        for c in cands:
            if self.g.simulate(c.outs, k) == tuple(fs):
                good.append(c)
            else:
                self.count("verify", "fail")
        return good

    def emitted(self, cands):
        """The smallest and the shallowest candidate of every top method, then the joint front."""
        chosen = {}
        for c in cands:
            for key in ((c.method, "area"), (c.method, "depth")):
                rank = (c.area, c.depth) if key[1] == "area" else (c.depth, c.area)
                if key not in chosen or rank < chosen[key][0]:
                    chosen[key] = (rank, c)
        out = {}
        for _, c in sorted(chosen.values(), key=lambda x: (x[1].area, x[1].depth)):
            out.setdefault(c.outs, c)
        front = []
        for c in sorted(cands, key=lambda c: (c.depth, c.area)):
            if not front or c.area < front[-1].area:
                front.append(c)
        for c in front:
            out.setdefault(c.outs, c)
        return list(out.values())[:self.cfg.emit]

    # ---------------------------------------------------------------- one core state
    def core(self, fs, k, lits, depth, top=False):
        self.states += 1
        cfg = self.cfg
        cands = list(self.base(fs, k, lits, top))
        if k <= cfg.leaf_vars:
            return cands
        tries = []
        if cfg.on("legacy_sub") and not top:
            tries.append(lambda: self.legacy(fs, k, lits))
        if any(cfg.on(x) for x in SPLIT) and depth > 0:
            tries.append(lambda: self.split(fs, k, lits, depth, top))
        for i, attempt in enumerate(tries):
            if self.over():
                self.count("budget", "hit")
                if not top:
                    break
                continue
            if top:                     # each top-level method gets an equal share of what is left
                now = time.time()
                self.local = now + (self.deadline - now) / (len(tries) - i)
            try:
                cands.extend(attempt())
            finally:
                if top:
                    self.local = math.inf
        return cands

    # ---------------------------------------------------------------- base constructions
    def mux_tree(self, fs, k, lits):
        """Shared mux tree (a BDD with complemented edges), variable k-1 at the root."""
        g = self.g
        memo = {}

        def build(f, kk):
            if f == 0:
                return 0
            m = tt.full(kk)
            if f == m:
                return 1
            key = (f, kk)
            r = memo.get(key)
            if r is not None:
                return r
            if f & 1:
                r = build(f ^ m, kk) ^ 1
            else:
                lo = f & tt.full(kk - 1)
                hi = f >> (1 << (kk - 1))
                r = build(lo, kk - 1) if lo == hi else g.mux(lits[kk - 1], build(lo, kk - 1), build(hi, kk - 1))
            memo[key] = r
            return r
        return [build(f, k) for f in fs]

    def base(self, fs, k, lits, top=False):
        out = [self.cand(self.mux_tree(fs, k, lits), "bdd")]
        if k >= 2:
            order = list(reversed(range(k)))
            rev = [tt.permute(f, k, order) for f in fs]
            out.append(self.cand(self.mux_tree(rev, k, [lits[i] for i in order]), "bdd_rev"))
        if k >= 3:
            words = tt.to_words(fs, k)
            out.append(self.cand(self.g.rom(list(lits), words, len(fs), 3), "rom3"))
        self.count("base", "built", len(out))
        return out

    # ---------------------------------------------------------------- legacy checks on sub-tables
    def legacy(self, fs, k, lits):
        g = View(self.g, lits)
        w = len(fs)
        words = tt.to_words(fs, k)
        out = []
        step = next((s for s in range(1, k) if k % s == 0 and w == k
                     and all(words[sn.rot(x, s, k)] == sn.rot(y, s, k) for x, y in enumerate(words))), None)
        if step:
            self.hit("legacy_sub", f"rotation step {step} on {k} vars")
            out.append(self.cand(sn.canonical_rom(g, words, step, 3), f"legacy:rotate({step})", {"legacy_sub"}))
        groups = sn.swappable(words, k)
        if any(len(x) > 1 for x in groups):
            self.hit("legacy_sub", f"swappable {[x for x in groups if len(x) > 1]} on {k} vars")
            out.append(self.cand(sn.count_rom(g, words, groups, w), "legacy:count_rom", {"legacy_sub"}))
        lines = [format(f, f"0{1 << k}b").encode() for f in fs]
        for model in matching_models(lines):
            self.hit("legacy_sub", f"arithmetic {model}")
            out.append(self.cand(AdderTree.product(g, model), f"legacy:product({model})", {"legacy_sub"}))
        if w == (k + 1) // 2 and all(v == math.isqrt(i) for i, v in enumerate(words)):
            self.hit("legacy_sub", "sqrt")
            for mode in ("nonrestoring", "threshold"):
                out.append(self.cand(sn.square_root(g, mode), f"legacy:sqrt({mode})", {"legacy_sub"}))
        if 5 <= k <= 12:
            for block in (1, 3):
                out.append(self.cand(sn.offset_rom(g, words, w, block, 3), f"legacy:offset({block})", {"legacy_sub"}))
        self.count("legacy_sub", "built", len(out))
        return out

    # ---------------------------------------------------------------- Steps 2-4: split
    def rank_vars(self, fs, k):
        davio = self.cfg.on("davio")
        scores = []
        sup = [len(tt.support(f, k)) for f in fs]
        for x in range(k):
            s = 0.0
            for f, sf in zip(fs, sup):
                f0, f1, d = tt.cofactors(f, x, k)
                m = tt.full(k - 1)
                if f0 == f1:
                    s += 4
                    continue
                if d == m:
                    s += 3
                s += (sf - len(tt.support(f0, k - 1))) + (sf - len(tt.support(f1, k - 1)))
                if davio:
                    s += 2 * (1 - d.bit_count() / (1 << (k - 1)))
            scores.append((-s, x))
        return [x for _, x in sorted(scores)]

    def split(self, fs, k, lits, depth, top):
        cfg = self.cfg
        if top and cfg.force_var is not None:
            xs = [cfg.force_var]
        else:
            xs = self.rank_vars(fs, k)[:cfg.vars_per_level]
        out = []
        for x in xs:
            if self.over():
                break
            parts = [tt.cofactors(f, x, k) for f in fs]
            F0 = tuple(p[0] for p in parts)
            F1 = tuple(p[1] for p in parts)
            D = tuple(p[2] for p in parts)
            rest = lits[:x] + lits[x + 1:]
            c0 = self.solve(F0, k - 1, rest, depth - 1)
            c1 = self.solve(F1, k - 1, rest, depth - 1)
            cd = self.solve(D, k - 1, rest, depth - 1) if cfg.on("davio") else [None]
            for a in c0[:2]:
                for b in c1[:2]:
                    for d in cd[:1]:
                        out.extend(self.recombine(fs, k, x, lits[x], F0, F1, a, b, d))
        return out

    def recombine(self, fs, k, x, xl, F0, F1, a, b, d):
        """Per output: Shannon or Davio, chosen by the joint AND count of all outputs."""
        g = self.g
        w = len(fs)
        opts = []
        for j in range(w):
            o = [("shannon", g.mux(xl, a.outs[j], b.outs[j]))]
            if d is not None:
                o.append(("pdavio", g.xor(a.outs[j], g.both(xl, d.outs[j]))))
                o.append(("ndavio", g.xor(b.outs[j], g.both(xl ^ 1, d.outs[j]))))
            opts.append(o)
        used = set(a.used) | set(b.used) | (set(d.used) if d else set())
        results = []
        # area-greedy coordinate descent from all-Shannon
        refs = Refs(g)
        cur = [o[0] for o in opts]
        for name, lit in cur:
            refs.add(lit)
        best = (refs.size, g.level([lit for _, lit in cur]))
        for _ in range(2):
            moved = False
            for j in range(w):
                for choice in opts[j][1:] + opts[j][:1]:
                    if choice[1] == cur[j][1]:
                        continue
                    old = cur[j]
                    refs.remove(old[1])
                    refs.add(choice[1])
                    cur[j] = choice
                    trial = (refs.size, g.level([lit for _, lit in cur]))
                    if trial < best:
                        best = trial
                        moved = True
                    else:
                        refs.remove(choice[1])
                        refs.add(old[1])
                        cur[j] = old
            if not moved:
                break
        results.append(list(cur))
        # depth-first variant
        results.append([min(o, key=lambda c: (g.depth[c[1] >> 1], ["shannon", "pdavio", "ndavio"].index(c[0])))
                        for o in opts])
        out = []
        for chosen in results:
            names = [n for n, _ in chosen]
            mix = {n: names.count(n) for n in dict.fromkeys(names)}
            u = set(used) | {"shannon" if self.cfg.on("shannon") else "split"}
            if mix.get("pdavio") or mix.get("ndavio"):
                u.add("davio")
                self.count("davio", "hit")
            tag = f"split(x{x}):" + ",".join(f"{n}*{c}" for n, c in mix.items())
            src = f"F0[{a.tag}] F1[{b.tag}]" + (f" D[{d.tag}]" if d else "")
            out.append(self.cand([lit for _, lit in chosen], tag, u, src))
        for method in ("shannon", "davio"):
            if any(method in c.used for c in out):
                self.count(method, "built")
        return out


def solve_tables(tables, n, config):
    """Run the solver on a complete table; returns (solver, verified candidates, emitted)."""
    s = Solver(n, config)
    cands = s.run(tables, n)
    return s, cands, s.emitted(cands)
