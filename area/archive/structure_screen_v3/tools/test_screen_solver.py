#!/usr/bin/env python3
"""Tests of the extended structure screen (tt.py, screen_solver.py), Steps 1-10 of the worklist.

Every check compares against an independent reference: tables built row by row from Python
expressions, and AIGs evaluated row by row (Builder.evaluate_row), not the bit-parallel
simulation the solver uses itself. The ABC tests run only when $ABC names an ABC executable.

  python area/tools/test_screen_solver.py -v
"""
import itertools
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import tt  # noqa: E402
import screen_solver as ss  # noqa: E402
import structural_networks as sn  # noqa: E402

HITS = {}


def table(k, fn):
    """Reference table: fn(bits) with bits[j] = value of variable j."""
    return tt.evaluate_rows(lambda r: fn([(r >> j) & 1 for j in range(k)]), k)


def maj(a, b, c):
    return (a & b) | (a & c) | (b & c)


def rows_ok(s, cand, tables, k):
    for r in range(1 << k):
        vals = s.g.evaluate_row(cand.outs, r)
        if vals != [(t >> r) & 1 for t in tables]:
            return False
    return True


def run(tables, k, methods, **kw):
    cfg = ss.Config(methods=ss.parse_methods(methods) if isinstance(methods, str) else frozenset(methods), **kw)
    s = ss.Solver(k, cfg)
    cands = s.run(tuple(tables), k)
    for m, st in s.stats.items():
        acc = HITS.setdefault(m, {"hit": 0, "built": 0})
        for key, v in st.items():
            acc[key] = acc.get(key, 0) + v
    return s, cands


class Step1Tables(unittest.TestCase):
    def test_var_and_mask(self):
        for k in range(1, 7):
            for j in range(k):
                self.assertEqual(tt.var(j, k), table(k, lambda b: b[j]))
            self.assertEqual(tt.neg(0, k), tt.full(k))
            self.assertEqual(tt.neg(tt.full(k), k), 0)

    def test_cofactors_against_rows(self):
        rnd = random.Random(1)
        for k in range(1, 8):              # k < 6 is shorter than a 64-bit machine word
            for _ in range(5):
                f = rnd.getrandbits(1 << k)
                for j in range(k):
                    f0, f1, d = tt.cofactors(f, j, k)
                    for r in range(1 << (k - 1)):
                        lo, hi = r & ((1 << j) - 1), r >> j
                        base = lo | (hi << (j + 1))
                        self.assertEqual((f0 >> r) & 1, (f >> base) & 1)
                        self.assertEqual((f1 >> r) & 1, (f >> (base | (1 << j))) & 1)
                        self.assertEqual((d >> r) & 1, ((f0 ^ f1) >> r) & 1)
                    self.assertEqual(tt.fix(f, j, k, 0), tt.expand(f0, k - 1, [i for i in range(k) if i != j], k))

    def test_support_shrink_irrelevant(self):
        k = 5
        f = table(k, lambda b: b[1] ^ (b[3] & b[4]))          # variables 0 and 2 do not matter
        self.assertEqual(tt.support(f, k), [1, 3, 4])
        (g,), keep = tt.shrink([f], k)
        self.assertEqual(keep, [1, 3, 4])
        self.assertEqual(g, table(3, lambda b: b[0] ^ (b[1] & b[2])))
        self.assertEqual(tt.shrink([0, tt.full(k)], k), ((0, 1), []))

    def test_swap_permute_flip(self):
        rnd = random.Random(2)
        k = 5
        for _ in range(10):
            f = rnd.getrandbits(1 << k)
            order = list(range(k))
            rnd.shuffle(order)
            p = tt.permute(f, k, order)
            for r in range(1 << k):
                old = sum(((r >> i) & 1) << order[i] for i in range(k))
                self.assertEqual((p >> r) & 1, (f >> old) & 1)
            i, j = rnd.sample(range(k), 2)
            self.assertEqual(tt.swap(f, i, j, k), tt.permute(f, k, [j if x == i else i if x == j else x for x in range(k)]))
            M = rnd.getrandbits(k)
            fm = tt.flip_mask(f, M, k)
            self.assertTrue(all((fm >> r) & 1 == (f >> (r ^ M)) & 1 for r in range(1 << k)))

    def test_truth_lines_and_words(self):
        lines = [b"0110", b"1000"]                 # output 0: rows 1, 2; output 1: row 3
        k, tabs = tt.from_truth_lines(lines)
        self.assertEqual((k, tabs), (2, (0b0110, 0b1000)))
        words = tt.to_words(tabs, k)
        self.assertEqual(words, [0, 1, 1, 2])
        self.assertEqual(tt.from_words(words, 2), tabs)

    def test_output_order_and_constants(self):
        k = 4
        a = table(k, lambda b: b[0] & b[1] | b[2])
        b = table(k, lambda b: b[3] ^ b[0])
        for order in ([a, b, 0, tt.full(k)], [tt.full(k), b, 0, a]):
            s, cands = run(order, k, "all")
            self.assertTrue(cands)
            for c in cands:
                self.assertTrue(rows_ok(s, c, order, k))


class Step3Davio(unittest.TestCase):
    def check(self, f0, f1, k):
        """Variable 0 is x; f0, f1 are tables over the other k-1 variables."""
        d = f0 ^ f1
        g = ss.Builder(k)
        x, rest = g.inputs[0], g.inputs[1:]
        s = ss.Solver(k, ss.Config())
        s.g = g
        l0, l1, ld = s.mux_tree([f0, f1, d], k - 1, rest)
        forms = {"shannon": g.mux(x, l0, l1), "pdavio": g.xor(l0, g.both(x, ld)),
                 "ndavio": g.xor(l1, g.both(x ^ 1, ld))}
        ref = tt.evaluate_rows(lambda r: ((f1 if r & 1 else f0) >> (r >> 1)) & 1, k)
        for name, lit in forms.items():
            for r in range(1 << k):
                self.assertEqual(g.evaluate_row([lit], r)[0], (ref >> r) & 1, name)
        return d

    def test_or_xor_gives_and(self):
        f0 = table(2, lambda v: v[0] | v[1])
        f1 = table(2, lambda v: v[0] ^ v[1])
        d = self.check(f0, f1, 3)
        self.assertEqual(d, table(2, lambda v: v[0] & v[1]))

    def test_zero_one_dense(self):
        rnd = random.Random(3)
        f0 = rnd.getrandbits(8)
        self.assertEqual(self.check(f0, f0, 4), 0)
        self.assertEqual(self.check(f0, f0 ^ tt.full(3), 4), tt.full(3))
        self.check(rnd.getrandbits(8), rnd.getrandbits(8), 4)

    def test_davio_chosen_for_sparse_difference(self):
        k = 6                                   # F = G(rest) ^ (x & a & b & c): D is one cube
        f = table(k, lambda v: (v[1] ^ v[2] ^ v[3] ^ v[4] ^ v[5]) ^ (v[0] & v[1] & v[2] & v[3]))
        s, cands = run([f], k, "shannon,davio", leaf_vars=2, force_var=0)
        self.assertTrue(any("davio" in c.used for c in cands))
        self.assertTrue(all(rows_ok(s, c, [f], k) for c in cands))


class Step4Recursion(unittest.TestCase):
    def setUp(self):
        # variables a=0, b=1, c=2, s=3: F = s ? (a & ~b) : Maj(a, b, c)
        self.k = 4
        self.f = table(4, lambda v: (v[0] & (1 - v[1])) if v[3] else maj(v[0], v[1], v[2]))

    def test_whole_table_not_symmetric(self):
        groups = sn.swappable(tt.to_words([self.f], 4), 4)
        self.assertFalse(any(set(x) >= {0, 1, 2} for x in groups))

    def test_forced_split_finds_subtable_symmetry(self):
        s, cands = run([self.f], self.k, "shannon,legacy_sub", leaf_vars=2, force_var=3)
        hits = [d for m, d in s.events if m == "legacy_sub" and "swappable" in d]
        self.assertTrue(any("[0, 1, 2]" in d for d in hits), hits)
        self.assertTrue(all(rows_ok(s, c, [self.f], self.k) for c in cands))
        print(f"\n  forced split on s: best {min((c.area, c.depth) for c in cands)}; hits {hits}")

    def test_automatic_split(self):
        s, cands = run([self.f], self.k, "shannon,legacy_sub", leaf_vars=2)
        top = s.rank_vars([self.f], self.k)[:2]
        print(f"\n  automatic split: variables ranked {top}; best {min((c.area, c.depth) for c in cands)}")
        self.assertTrue(all(rows_ok(s, c, [self.f], self.k) for c in cands))

    def test_budget_fallback(self):
        s, cands = run([self.f], self.k, "all", time_limit=0.0)
        self.assertTrue(cands)
        self.assertTrue(all(c.method in ("bdd", "bdd_rev", "rom3") for c in cands))
        self.assertTrue(all(rows_ok(s, c, [self.f], self.k) for c in cands))

    def test_cache_and_cycle_guard(self):
        s = ss.Solver(4, ss.Config(methods=ss.parse_methods("all"), leaf_vars=1))
        lits = tuple(s.g.inputs)
        a = s.solve((self.f,), 4, lits, 1)
        b = s.solve((self.f,), 4, lits, 1)
        self.assertIs(a, b)
        key = ((self.f,), 4, lits, 2, s.cfg.key())
        s.active.add(key)
        guarded = s.solve((self.f,), 4, lits, 2)
        self.assertTrue(all(c.method in ("bdd", "bdd_rev", "rom3") for c in guarded))


class Step10Regression(unittest.TestCase):
    def test_exhaustive_up_to_three_inputs(self):
        total = 0
        for k in range(0, 4):
            for f in range(1 << (1 << k)):
                kk = max(k, 1)
                tab = f if k else (tt.full(1) if f else 0)
                s, cands = run([tab], kk, "all", leaf_vars=0)
                self.assertTrue(cands, (k, f))
                self.assertEqual(s.stats.get("verify", {}).get("fail", 0), 0)
                for c in cands:
                    self.assertTrue(rows_ok(s, c, [tab], kk), (k, f, c.tag))
                total += 1
        self.assertEqual(total, 2 + 4 + 16 + 256)

    def test_seeded_multi_output(self):
        rnd = random.Random(11)
        for trial in range(25):
            k = rnd.randint(2, 6)
            w = rnd.randint(1, 4)
            tabs = []
            for j in range(w):
                pick = rnd.random()
                if pick < 0.1:
                    tabs.append(rnd.choice([0, tt.full(k)]))
                elif pick < 0.2 and tabs:
                    tabs.append(tabs[-1] ^ tt.full(k))          # complemented output
                elif pick < 0.3:
                    j0 = rnd.randrange(k)
                    tabs.append(tt.var(j0, k) ^ (tt.full(k) if rnd.random() < 0.5 else 0))
                else:
                    f = rnd.getrandbits(1 << k)
                    if k > 2 and rnd.random() < 0.5:              # an irrelevant input
                        f = tt.fix(f, rnd.randrange(k), k, 0)
                    tabs.append(f)
            s, cands = run(tabs, k, "all", leaf_vars=1)
            self.assertTrue(cands)
            self.assertEqual(s.stats.get("verify", {}).get("fail", 0), 0)
            for c in cands:
                self.assertTrue(rows_ok(s, c, tabs, k), (trial, c.tag))

    def test_corrupted_candidate_rejected(self):
        k = 4
        f = table(k, lambda v: maj(v[0], v[1], v[2]) ^ v[3])
        s, cands = run([f], k, "all", leaf_vars=1)
        c = cands[0]
        broken = (c.outs[0] ^ 1,)
        self.assertNotEqual(s.g.simulate(broken, k), (f,))
        bad = ss.Cand(broken, "broken", 0, 0)
        self.assertFalse(rows_ok(s, bad, [f], k))


class Defaults(unittest.TestCase):
    def test_flow_default_and_off_switch(self):
        self.assertEqual(ss.DEFAULT_METHODS, frozenset({"shannon", "davio", "legacy_sub"}))
        self.assertEqual(ss.parse_methods("none"), frozenset())
        self.assertEqual(ss.parse_methods("shannon,davio,legacy_sub"), ss.DEFAULT_METHODS)
        self.assertEqual(ss.parse_methods("all"), ss.DEFAULT_METHODS)


class StepZCoverage(unittest.TestCase):
    """Sorted after the Step classes, so it sees their hits: every detector must have fired."""

    def test_every_detector_hit(self):
        for method in ("davio", "legacy_sub"):
            self.assertGreater(HITS.get(method, {}).get("hit", 0), 0, method)
        self.assertGreater(HITS.get("shannon", {}).get("built", 0), 0)
        print("\n  detector hits over the tests: "
              + ", ".join(f"{m} {v.get('hit', 0)}/{v.get('built', 0)}" for m, v in sorted(HITS.items())))


@unittest.skipUnless(os.environ.get("ABC") and Path(os.environ["ABC"]).is_file(), "set $ABC to run ABC checks")
class Step10Abc(unittest.TestCase):
    """strash, CEC against the truth table, &dc3, CEC again; a damaged candidate must fail."""

    def abc(self, script, cwd):
        r = subprocess.run([os.environ["ABC"], "-q", script], cwd=cwd, capture_output=True, text=True, timeout=120)
        return r.stdout + r.stderr

    def compile(self, blif, tabs, k):
        with tempfile.TemporaryDirectory() as td:
            lines = [format(t, f"0{1 << k}b") for t in tabs]
            Path(td, "spec.truth").write_text("\n".join(lines) + "\n")
            Path(td, "in.blif").write_text(blif)
            self.abc("read_blif in.blif; strash; &get; &w raw.aig", td)
            raw = self.abc("&r raw.aig; read_truth -xf spec.truth; st; &get; &cec -t raw.aig", td)
            self.abc("&r raw.aig; &dc3; &w dc3.aig", td)
            dc3 = self.abc("&r dc3.aig; read_truth -xf spec.truth; st; &get; &cec -t dc3.aig", td)
            return "Networks are equivalent" in raw, "Networks are equivalent" in dc3

    def test_candidates_pass_cec(self):
        rnd = random.Random(12)
        k = 6
        tabs = [rnd.getrandbits(64), 0, tt.full(k)]
        tabs.append(tabs[0] & tt.var(2, k))
        s, cands = run(tabs, k, "all", leaf_vars=1)
        for c in s.emitted(cands):
            self.assertEqual(self.compile(s.g.blif(c.outs), tabs, k), (True, True), c.tag)
        broken = list(cands[0].outs)
        broken[0] ^= 1
        self.assertEqual(self.compile(s.g.blif(broken), tabs, k)[0], False)


if __name__ == "__main__":
    unittest.main()
