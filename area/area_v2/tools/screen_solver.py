"""Recursive structure screen for complete multi-output truth tables (screen v3).

Worklist IWLS2026_Structure_Screen_Worklist, Steps 1-9. A state is (tables, k, lits): w output
tables over k local variables (tt.py layout) and the AIG literal that drives each local variable,
a primary input or an internal signal such as an encoder bit. Every state keeps the existing
constructions (a shared mux tree in two variable orders, and the grouped ROM of
structural_networks), then tries the registered decompositions that are switched on:

  shannon     split on a variable x: F = MUX(x, F0, F1), recursively on F0 and F1
  unate       in the split: F0 | (x & F1) if F0 & ~F1 == 0, F1 | (~x & F0) if F1 & ~F0 == 0
  davio       in the split: F0 ^ (x & D), F1 ^ (~x & D) with D = F0 ^ F1, D solved recursively
  ofd         output functional dependency Y = H(B) for a basis B of 1-3 other outputs
  dsd         F = G(U) op H(V) with disjoint U, V and op in AND, OR, XOR
  acd         Ashenhurst-Curtis: F = H(E(B), Z) with a code E of the distinct Z-subtables
  symmetry    F(X ^ M) = F(X) ^ C (self-duality and fixed masks), F(PX) = Q F(X) ^ C
  near        near-symmetry G (self-dual on an input pair) plus the exact correction E = F ^ G
  legacy_sub  the existing rotation, swappable-input, arithmetic and ROM checks on sub-tables

Each recursive step either shrinks the state (fewer variables or outputs) or spends one unit of
the depth budget, and a state that is already in progress is answered by its base constructions,
so the recursion terminates. All constructions go into one structurally hashed Builder, so
sub-results share gates; the cost of a candidate is the number of distinct ANDs reachable from
its outputs and the level of its deepest output. Every candidate that leaves the solver is
simulated on all rows against the input tables.
"""
from dataclasses import dataclass, field
import itertools
import math
import time

import tt
import structural_networks as sn
from arithmetic_roots import AdderTree, matching_models

METHODS = ("shannon", "unate", "davio", "ofd", "dsd", "acd", "symmetry", "near", "legacy_sub")
SPLIT = ("shannon", "unate", "davio")
# The flow's default (2026-12-18): on the 15 test circuits, recursive Shannon with Davio
# recombination was the best single setting (SCREEN_V3.md, Sec. 4); "none" restores the
# original screen.
DEFAULT_METHODS = frozenset({"shannon", "davio"})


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
    ofd_basis: int = 3
    dsd_part: int = 3               # largest |U| tried by DSD (up to k // 2)
    acd_bound: tuple = (2, 3)
    acd_sets: int = 2
    sym_perms: bool = True
    near_count: int = 2
    near_fraction: float = 0.125    # give up when the exceptions exceed this share of the rows
    force_var: int = None           # tests: split the top state on this variable only
    emit: int = 12                  # candidates handed to ABC per circuit

    def on(self, name):
        return name in self.methods

    def key(self):
        return (tuple(sorted(self.methods)), self.vars_per_level, self.max_depth, self.keep,
                self.leaf_vars, self.ofd_basis, self.dsd_part, self.acd_bound, self.acd_sets,
                self.sym_perms, self.near_count, self.near_fraction, self.force_var)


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
        if cfg.on("ofd") and len(fs) >= 2:
            tries.append(lambda: self.ofd(fs, k, lits, depth))
        if cfg.on("dsd"):
            tries.append(lambda: self.dsd(fs, k, lits, depth))
        if cfg.on("symmetry"):
            tries.append(lambda: self.symmetry(fs, k, lits, depth))
        if cfg.on("near") and depth > 0:
            tries.append(lambda: self.near(fs, k, lits, depth))
        if cfg.on("acd") and depth > 0:
            tries.append(lambda: self.acd(fs, k, lits, depth))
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
        unate = self.cfg.on("unate")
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
                if unate and (f0 & ~f1 & m == 0 or f1 & ~f0 & m == 0):
                    s += 1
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
        """Per output: Shannon, unate or Davio, chosen by the joint AND count of all outputs."""
        g = self.g
        m = tt.full(k - 1)
        w = len(fs)
        opts = []
        for j in range(w):
            o = [("shannon", g.mux(xl, a.outs[j], b.outs[j]))]
            if self.cfg.on("unate"):
                if F0[j] & (m ^ F1[j]) == 0:
                    self.hit("unate", "positive")
                    o.append(("pos_unate", g.either(a.outs[j], g.both(xl, b.outs[j]))))
                if F1[j] & (m ^ F0[j]) == 0:
                    self.hit("unate", "negative")
                    o.append(("neg_unate", g.either(b.outs[j], g.both(xl ^ 1, a.outs[j]))))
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
        results.append([min(o, key=lambda c: (g.depth[c[1] >> 1], ["shannon", "pos_unate", "neg_unate", "pdavio", "ndavio"].index(c[0])))
                        for o in opts])
        out = []
        for chosen in results:
            names = [n for n, _ in chosen]
            mix = {n: names.count(n) for n in dict.fromkeys(names)}
            u = set(used) | {"shannon" if self.cfg.on("shannon") else "split"}
            if mix.get("pos_unate") or mix.get("neg_unate"):
                u.add("unate")
            if mix.get("pdavio") or mix.get("ndavio"):
                u.add("davio")
                self.count("davio", "hit")
            tag = f"split(x{x}):" + ",".join(f"{n}*{c}" for n, c in mix.items())
            src = f"F0[{a.tag}] F1[{b.tag}]" + (f" D[{d.tag}]" if d else "")
            out.append(self.cand([lit for _, lit in chosen], tag, u, src))
        for method in ("shannon", "unate", "davio"):
            if any(method in c.used for c in out):
                self.count(method, "built")
        return out

    # ---------------------------------------------------------------- Step 5: OFD
    def dependency(self, fs, k, t, basis):
        """H as {code: value} if fs[t] is a function of the outputs in `basis`, else None."""
        m = tt.full(k)
        y = fs[t]
        ny = m ^ y
        regions = [(0, m)]
        for i, b in enumerate(basis):
            fb = fs[b]
            nb = m ^ fb
            regions = [(c | (bit << i), r & v) for c, r in regions for bit, v in ((0, nb), (1, fb))]
        h = {}
        for c, r in regions:
            if r == 0:
                continue
            if y & r == 0:
                h[c] = 0
            elif ny & r == 0:
                h[c] = 1
            else:
                return None
        return h

    @staticmethod
    def kind_of(h, size):
        if size == 1:
            return "same" if h.get(1, 1) == 1 and h.get(0, 0) == 0 else "complement"
        if size == 2:
            ones = [c for c, v in h.items() if v]
            zeros = [c for c, v in h.items() if not v]
            if len(ones) == 1 or len(zeros) == 1:
                return "and" if len(ones) == 1 else "or"
            if all(v == (bin(c).count("1") & 1) for c, v in h.items()) or \
               all(v != (bin(c).count("1") & 1) for c, v in h.items()):
                return "xor"
        return f"h{size}"

    def small_function(self, h, size, basis_lits):
        """The cheapest literal for H over `size` inputs with don't-cares (all fills tried)."""
        g = self.g
        dc = [c for c in range(1 << size) if c not in h]
        base = sum(1 << c for c, v in h.items() if v)
        best = None
        ref = g.cone(basis_lits)
        for fill in range(1 << len(dc)) if len(dc) <= 8 else [0]:
            f = base | sum(1 << c for i, c in enumerate(dc) if (fill >> i) & 1)
            for lits in (basis_lits, list(reversed(basis_lits))):
                table = f if lits is basis_lits else tt.permute(f, size, list(reversed(range(size))))
                lit = self.mux_tree([table], size, lits)[0]
                extra = len(g.cone([lit]) - ref)
                rank = (extra, g.depth[lit >> 1])
                if best is None or rank < best[0]:
                    best = (rank, lit)
        return best[1]

    def ofd(self, fs, k, lits, depth):
        w = len(fs)
        cfg = self.cfg
        priority = {"same": 0, "complement": 0, "and": 1, "or": 1, "xor": 2, "h2": 3, "h3": 4}
        found = {}
        for t in range(w):
            for size in range(1, cfg.ofd_basis + 1):
                if size == 3 and (w > 16 or self.over()):
                    break
                good = []
                for basis in itertools.combinations([i for i in range(w) if i != t], size):
                    h = self.dependency(fs, k, t, basis)
                    if h is not None:
                        kind = self.kind_of(h, size)
                        good.append((priority.get(kind, 5), basis, h, kind))
                        if len(good) >= 8:
                            break
                if good:
                    found[t] = min(good, key=lambda x: (x[0], x[1]))
                    break
        if not found:
            return []
        for t, (_, basis, h, kind) in found.items():
            self.hit("ofd", f"y{t} = {kind}({','.join(f'y{b}' for b in basis)})")
        # acyclic choice: a target may use outputs that do not depend on it, directly or not
        sup = [len(tt.support(f, k)) for f in fs]
        dep = {}

        def reaches(src, dst):
            stack, seen = [src], set()
            while stack:
                u = stack.pop()
                if u == dst:
                    return True
                if u in seen:
                    continue
                seen.add(u)
                stack.extend(dep.get(u, ()))
            return False
        for t in sorted(found, key=lambda t: (-sup[t], t)):
            basis = found[t][1]
            if any(reaches(b, t) for b in basis):
                continue
            dep[t] = basis
        indep = [i for i in range(w) if i not in dep]
        if not indep:
            return []
        inner = self.solve([fs[i] for i in indep], k, lits, depth)
        out = []
        for c in inner[:2]:
            lit = {i: c.outs[n] for n, i in enumerate(indep)}
            pending = dict(dep)
            while pending:
                ready = [t for t, b in pending.items() if all(x in lit for x in b)]
                for t in ready:
                    _, basis, h, _ = found[t]
                    lit[t] = self.small_function(h, len(basis), [lit[b] for b in basis])
                    del pending[t]
            tag = f"ofd({len(dep)}/{w}):" + ",".join(f"y{t}<-{found[t][3]}" for t in sorted(dep))
            src = f"independent{indep}[{c.tag}] " + " ".join(f"y{t}=H(y{','.join(map(str, b))})"
                                                             for t, b in sorted(dep.items()))
            out.append(self.cand([lit[i] for i in range(w)], tag, set(c.used) | {"ofd"}, src))
        self.count("ofd", "built", len(out))
        return out

    # ---------------------------------------------------------------- Step 6: DSD
    @staticmethod
    def column(f, k, U, base):
        """The |U|-variable table u -> f(row base with the U bits set to u)."""
        g = 0
        for u in range(1 << len(U)):
            row = base
            for i, j in enumerate(U):
                if (u >> i) & 1:
                    row |= 1 << j
            g |= ((f >> row) & 1) << u
        return g

    def dsd_check(self, f, k, U, V, op):
        """(op, G, H) if f = G(U) op H(V), else None. G is a |U|-variable table in the order of
        U; H is a k-variable table that does not depend on U. The guess is taken from one row and
        one column of the U x V matrix and confirmed on the whole table."""
        m = tt.full(k)
        if op == "or":
            r = self.dsd_check(m ^ f, k, U, V, "and")
            return None if r is None else ("or", tt.full(len(U)) ^ r[1], m ^ r[2])
        vmask = sum(1 << j for j in V)
        if op == "and":
            if f == 0:
                return None
            row = (f & -f).bit_length() - 1          # a 1 of the matrix: row u*, column v*
            H = tt.restrict(f, k, {j: (row >> j) & 1 for j in U})
            gs = self.column(f, k, U, row & vmask)
            return ("and", gs, H) if tt.expand(gs, len(U), U, k) & H == f else None
        H = tt.restrict(f, k, {j: 0 for j in U})     # reference row U = 0, column V = 0
        gs = self.column(f, k, U, 0)
        if f & 1:
            H ^= m                                   # the corner value f(0, 0)
        return ("xor", gs, H) if tt.expand(gs, len(U), U, k) ^ H == f else None

    def dsd_find(self, f, k, limit=None):
        limit = self.cfg.dsd_part if limit is None else limit
        top = min(k // 2, limit if k > 8 else max(limit, k // 2))
        for size in range(1, top + 1):
            found = []
            for U in itertools.combinations(range(k), size):
                V = [j for j in range(k) if j not in U]
                for op in ("and", "or", "xor"):
                    r = self.dsd_check(f, k, U, V, op)
                    if r:
                        found.append((op, list(U), V, r[1], r[2]))
            if found:
                return found
            if self.over():
                break
        return []

    def dsd(self, fs, k, lits, depth):
        if len(fs) == 1:
            return self.dsd_single(fs[0], k, lits, depth)
        # several outputs: outputs with a DSD are built alone (DSD, OFD and symmetry only, no new
        # split levels), the rest jointly
        peel = []
        for j, f in enumerate(fs):
            if self.over():
                return []
            if self.dsd_find(f, k, 2):
                peel.append(j)
        if not peel:
            return []
        rest = [j for j in range(len(fs)) if j not in peel]
        lit = {}
        used = {"dsd"}
        for j in peel:
            c = self.solve([fs[j]], k, lits, 0)[0]
            lit[j] = c.outs[0]
            used |= c.used
        if rest:
            c = self.solve([fs[j] for j in rest], k, lits, depth)[0]
            used |= c.used
            for n, j in enumerate(rest):
                lit[j] = c.outs[n]
        self.count("dsd", "built")
        return [self.cand([lit[j] for j in range(len(fs))], f"dsd_peel({len(peel)}/{len(fs)})", used)]

    def dsd_single(self, f, k, lits, depth):
        found = self.dsd_find(f, k)
        out = []
        for op, U, V, G, H in found[:2]:
            self.hit("dsd", f"{op} |U|={len(U)} |V|={len(V)}")
            hs, hk = tt.shrink([H], k, keep=V)
            cg = self.solve([G], len(U), [lits[i] for i in U], depth)
            ch = self.solve(hs, len(hk), [lits[i] for i in hk], depth)
            join = {"and": self.g.both, "or": self.g.either, "xor": self.g.xor}[op]
            for a in cg[:2]:
                for b in ch[:2]:
                    out.append(self.cand([join(a.outs[0], b.outs[0])], f"dsd({op},{len(U)}|{len(V)})",
                                         set(a.used) | set(b.used) | {"dsd"},
                                         f"G(x{','.join(map(str, U))})[{a.tag}] H[{b.tag}]"))
        self.count("dsd", "built", len(out))
        return out

    # ---------------------------------------------------------------- Step 7: ACD
    def to_top(self, fs, k, B):
        """Move the variables of B to the top positions with at most |B| swaps.
        Returns (tables, order) where order[i] is the original variable at position i."""
        order = list(range(k))
        b = len(B)
        tops = list(range(k - b, k))
        out = list(fs)
        free = [p for p in tops if order[p] not in B]
        for v in B:
            p = order.index(v)
            if p >= k - b:
                continue
            q = free.pop()
            out = [tt.swap(f, p, q, k) for f in out]
            order[p], order[q] = order[q], order[p]
        return out, order

    def acd_options(self, fs, k):
        found = []
        for b in self.cfg.acd_bound:
            if b >= k:
                continue
            for B in itertools.combinations(range(k), b):
                if self.over():
                    return found
                tabs, order = self.to_top(fs, k, set(B))
                low = k - b
                parts = [tt.slices(f, k, b) for f in tabs]
                keys = [tuple(p[beta] for p in parts) for beta in range(1 << b)]
                classes = list(dict.fromkeys(keys))
                bits = (len(classes) - 1).bit_length()
                if bits < b:
                    found.append((b - bits, len(classes), False, order, low, keys, None))
                m = tt.full(low)
                phases = [tuple(p[beta] & 1 for p in parts) for beta in range(1 << b)]
                canon = [tuple(x ^ m if ph else x for x, ph in zip(key, phase)) for key, phase in zip(keys, phases)]
                pclasses = list(dict.fromkeys(canon))
                pbits = (len(pclasses) - 1).bit_length()
                if pbits < min(bits, b) and any(any(ph) for ph in phases):
                    found.append((b - pbits, len(pclasses), True, order, low, canon, phases))
        found.sort(key=lambda x: (-x[0], x[1], x[2]))
        return found

    def acd(self, fs, k, lits, depth):
        out = []
        w = len(fs)
        for save, mu, polar, order, low, keys, phases in self.acd_options(fs, k)[:self.cfg.acd_sets]:
            b = k - low
            self.hit("acd", f"|B|={b} mu={mu} polarity={polar}")
            classes = list(dict.fromkeys(keys))
            code = {c: i for i, c in enumerate(classes)}
            bits = (len(classes) - 1).bit_length()
            blits = [lits[v] for v in order[low:]]
            zlits = [lits[v] for v in order[:low]]
            enc = [sum(1 << beta for beta in range(1 << b) if (code[keys[beta]] >> i) & 1) for i in range(bits)]
            pol = ([sum(1 << beta for beta in range(1 << b) if phases[beta][j]) for j in range(w)]
                   if polar else [])
            ce = self.solve(enc + pol, b, blits, depth - 1)[0] if enc or pol else None
            elits = list(ce.outs[:bits]) if ce else []
            plits = list(ce.outs[bits:]) if ce and polar else [0] * w
            tables = []
            for j in range(w):
                parts = []
                for c in range(1 << bits):
                    cls = c if c < len(classes) else c & ~(1 << (bits - 1))
                    parts.append(classes[cls][j])
                tables.append(tt.join(parts, low))
            ch = self.solve(tables, low + bits, zlits + elits, depth - 1)
            for c in ch[:2]:
                outs = [self.g.xor(o, p) if p else o for o, p in zip(c.outs, plits)]
                used = set(c.used) | (set(ce.used) if ce else set()) | {"acd"}
                src = f"B=x{','.join(map(str, order[low:]))} E[{ce.tag if ce else '-'}] H[{c.tag}]"
                out.append(self.cand(outs, f"acd(|B|={b},mu={mu}{',pol' if polar else ''})", used, src))
        self.count("acd", "built", len(out))
        return out

    # ---------------------------------------------------------------- Step 8: symmetry
    def masks(self, k):
        allm = (1 << k) - 1
        half = (1 << (k // 2)) - 1
        even = sum(1 << i for i in range(0, k, 2))
        return list(dict.fromkeys(m for m in (allm, half, allm ^ half, even, allm ^ even) if m))

    def mask_relation(self, fs, k, M):
        m = tt.full(k)
        C = []
        for f in fs:
            t = tt.flip_mask(f, M, k)
            if t == f:
                C.append(0)
            elif t == m ^ f:
                C.append(1)
            else:
                return None
        return C

    def pivot(self, fs, k, lits, M, C, depth, tag, used):
        """F(X ^ M) = F(X) ^ C: the representative has x_p = 0 for the top variable p of M."""
        g = self.g
        p = M.bit_length() - 1
        xp = lits[p]
        ys = [g.xor(lits[i], xp) if (M >> i) & 1 else lits[i] for i in range(k) if i != p]
        G = [tt.cofactor(f, p, k, 0) for f in fs]
        out = []
        for c in self.solve(G, k - 1, ys, depth)[:2]:
            outs = [g.xor(o, xp) if cj else o for o, cj in zip(c.outs, C)]
            out.append(self.cand(outs, tag, set(c.used) | set(used), f"pivot x{p} G[{c.tag}]"))
        return out

    def permutation_relation(self, fs, k, perm):
        """q, C with F_i(PX) = F_q(i)(X) ^ C_i for the involution perm, or None."""
        m = tt.full(k)
        index = {}
        for j, f in enumerate(fs):
            index.setdefault(f, (j, 0))
            index.setdefault(m ^ f, (j, 1))
        q, C = [], []
        for f in fs:
            t = tt.permute(f, k, perm)
            if t not in index:
                return None
            q.append(index[t][0])
            C.append(index[t][1])
        if sorted(q) != list(range(len(fs))):
            return None
        return q, C

    def comparator(self, fs, k, lits, perm, q, C, tag):
        """Representative min(X, PX) by a comparator, ROM with don't-cares, output restoration."""
        g = self.g
        px = [lits[perm[i]] for i in range(k)]
        s = g.less(px, list(lits))                 # 1 when PX < X: X is not the representative
        addr = [g.mux(s, a, b) for a, b in zip(lits, px)]
        words = tt.to_words(fs, k)
        rep = [None] * len(words)
        for x, wd in enumerate(words):
            y = sum(((x >> perm[i]) & 1) << i for i in range(k))
            if x <= y:
                rep[x] = wd
        out = []
        for chunk in (1, 3):
            G = g.rom(addr, rep, len(fs), chunk)
            outs = [None] * len(fs)
            for i in range(len(fs)):
                outs[q[i]] = g.mux(s, G[q[i]], G[i] ^ C[i])
            out.append(self.cand(outs, f"{tag}:rom{chunk}", {"symmetry"}))
        return out

    def symmetry(self, fs, k, lits, depth):
        out = []
        for M in self.masks(k):
            C = self.mask_relation(fs, k, M)
            if C is None:
                continue
            name = "selfdual" if M == (1 << k) - 1 and all(C) else f"mask{M:x}"
            self.hit("symmetry", f"{name} C={''.join(map(str, C))}")
            out += self.pivot(fs, k, lits, M, C, depth, f"symmetry({name})", {"symmetry"})
        if self.cfg.sym_perms and k >= 2:
            perms = {"reverse": [k - 1 - i for i in range(k)]}
            if k % 2 == 0:
                perms["halves"] = [(i + k // 2) % k for i in range(k)]
            for name, perm in perms.items():
                if perm == list(range(k)):
                    continue
                rel = self.permutation_relation(fs, k, perm)
                if rel is None:
                    continue
                q, C = rel
                self.hit("symmetry", f"{name} q={q} C={''.join(map(str, C))}")
                out += self.comparator(fs, k, lits, perm, q, C, f"symmetry({name})")
        self.count("symmetry", "built", len(out))
        return out

    # ---------------------------------------------------------------- Step 9: near-symmetry
    def near(self, fs, k, lits, depth):
        m = tt.full(k)
        w = len(fs)
        masks = [(1 << i) | (1 << j) for i, j in itertools.combinations(range(k), 2)] + [(1 << k) - 1]
        scored = []
        for M in masks:
            exc, C = 0, []
            for f in fs:
                d0 = (tt.flip_mask(f, M, k) ^ f).bit_count()
                d1 = (1 << k) - d0
                C.append(0 if d0 <= d1 else 1)
                exc += min(d0, d1) // 2
            if exc:
                scored.append((exc, M, C))
            if self.over():
                break
        scored.sort(key=lambda x: (x[0], x[1]))
        out = []
        for exc, M, C in scored[:self.cfg.near_count]:
            if exc > self.cfg.near_fraction * (1 << k) * w / 2:
                self.count("near", "too_large")
                break
            self.hit("near", f"mask {M:x} exceptions {exc}")
            p = M.bit_length() - 1
            vp = tt.var(p, k)
            E = []
            for f, cj in zip(fs, C):
                mirrored = tt.flip_mask(f, M, k) ^ (m if cj else 0)
                G = (f & (m ^ vp)) | (mirrored & vp)
                E.append(f ^ G)
            base = self.pivot(fs, k, lits, M, C, depth, "near", {"near"})
            ce = self.solve(E, k, lits, depth - 1)
            for gcand in base[:1]:
                for ecand in ce[:2]:
                    outs = [self.g.xor(a, b) for a, b in zip(gcand.outs, ecand.outs)]
                    out.append(self.cand(outs, f"near(mask{M:x},exc={exc})",
                                         set(gcand.used) | set(ecand.used) | {"near"},
                                         f"G[{gcand.src}] E[{ecand.tag}]"))
        self.count("near", "built", len(out))
        return out


def solve_tables(tables, n, config):
    """Run the solver on a complete table; returns (solver, verified candidates, emitted)."""
    s = Solver(n, config)
    cands = s.run(tables, n)
    return s, cands, s.emitted(cands)
