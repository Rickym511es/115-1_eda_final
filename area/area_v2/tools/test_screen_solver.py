#!/usr/bin/env python3
"""Tests of the extended structure screen (tt.py, screen_solver.py), Steps 1-10 of the worklist.

Every check compares against an independent reference: tables built row by row from Python
expressions, and AIGs evaluated row by row (Builder.evaluate_row), not the bit-parallel
simulation the solver uses itself. The ABC tests run only when $ABC names an ABC executable.

  python area/area_v2/tools/test_screen_solver.py -v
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


class Step2Unate(unittest.TestCase):
    def test_conditions(self):
        k = 3                                       # x = variable 0, a = 1, b = 2
        pos = table(k, lambda v: maj(v[0], v[1], v[2]))
        negf = table(k, lambda v: maj(1 - v[0], v[1], v[2]))
        xr = table(k, lambda v: v[0] ^ v[1])
        m = tt.full(k - 1)
        for f, p, n in ((pos, True, False), (negf, False, True), (xr, False, False)):
            f0, f1, _ = tt.cofactors(f, 0, k)
            self.assertEqual(f0 & (m ^ f1) == 0, p)
            self.assertEqual(f1 & (m ^ f0) == 0, n)

    def test_merge_cost_same_subgraphs(self):
        g = ss.Builder(3)
        x, a, b = g.inputs
        f0 = g.both(a, b)                           # Maj(x, a, b) at x = 0
        f1 = g.either(a, b)                         # at x = 1
        shannon = g.mux(x, f0, f1)
        unate = g.either(f0, g.both(x, f1))
        self.assertEqual(g.cost([shannon])[0] - g.cost([f0, f1])[0], 3)
        self.assertEqual(g.cost([unate])[0] - g.cost([f0, f1])[0], 2)
        ref = table(3, lambda v: maj(v[0], v[1], v[2]))
        for lit in (shannon, unate):
            self.assertEqual(g.simulate([lit], 3)[0], ref)

    def test_whole_aig_not_worse(self):
        k = 5
        f = table(k, lambda v: maj(v[0], v[1] ^ v[2], v[3] & v[4]))
        _, c0 = run([f], k, "shannon", leaf_vars=1)
        _, c1 = run([f], k, "shannon,unate", leaf_vars=1)
        self.assertLessEqual(min(c.area for c in c1), min(c.area for c in c0))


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


class Step5Dependency(unittest.TestCase):
    def test_and_xor_dependency(self):
        rnd = random.Random(5)
        k = 5
        # row 0 is 0 in every output, so output polarity normalization keeps the AND / XOR names
        y0, y1 = rnd.getrandbits(32) & ~1, rnd.getrandbits(32) & ~1
        tabs = [y0, y1, y0 & y1, y0 ^ y1]
        s, cands = run(tabs, k, "ofd")
        found = [d for m, d in s.events if m == "ofd"]
        self.assertTrue(any(d.startswith("y2 = and") for d in found), found)
        self.assertTrue(any(d.startswith("y3 = xor") for d in found), found)
        ofd = [c for c in cands if c.method == "ofd"]
        self.assertTrue(ofd)
        self.assertTrue(all(rows_ok(s, c, tabs, k) for c in cands))
        best = min(ofd, key=lambda c: c.area)
        indep = min((c for c in cands if c.method != "ofd"), key=lambda c: c.area)
        print(f"\n  OFD all-PO area/deepest {best.area}/{best.depth} vs independent {indep.area}/{indep.depth}")

    def test_counterexample(self):
        k = 3
        y0 = table(k, lambda v: v[0])
        y1 = table(k, lambda v: v[1])
        y2 = table(k, lambda v: v[0] & v[1] if v[2] else v[0] | v[1])   # y0=1, y1=0 -> 0 and 1
        s = ss.Solver(k, ss.Config())
        self.assertIsNone(s.dependency([y0, y1, y2], k, 2, (0, 1)))
        self.assertIsNotNone(s.dependency([y0, y1, y0 & y1], k, 2, (0, 1)))

    def test_no_cycles(self):
        k = 4
        a, b = table(k, lambda v: v[0] & v[1]), table(k, lambda v: v[2] | v[3])
        tabs = [a, b, a ^ b, a | b, (a ^ b) & a]
        s, cands = run(tabs, k, "ofd")
        self.assertTrue(all(rows_ok(s, c, tabs, k) for c in cands))


class Step6Dsd(unittest.TestCase):
    def test_and_split(self):
        k = 4
        f = table(k, lambda v: (v[0] ^ v[1]) & (v[2] | v[3]))
        s = ss.Solver(k, ss.Config(methods=frozenset({"dsd"})))
        found = s.dsd_find(f, k)
        self.assertTrue(any(op == "and" and set(U) in ({0, 1}, {2, 3}) for op, U, *_ in found), found)
        s2, cands = run([f], k, "dsd", leaf_vars=1)
        self.assertTrue(any(c.method == "dsd" for c in cands))
        self.assertTrue(all(rows_ok(s2, c, [f], k) for c in cands))

    def test_fixed_partition_rejected(self):
        k = 4
        f = table(k, lambda v: (v[0] & v[2]) | (v[1] & v[3]))
        s = ss.Solver(k, ss.Config())
        for op in ("and", "or", "xor"):
            self.assertIsNone(s.dsd_check(f, k, [0, 1], [2, 3], op))

    def test_or_xor_split(self):
        k = 5
        for f in (table(k, lambda v: (v[0] & v[1]) | (v[2] ^ v[3] ^ v[4])),
                  table(k, lambda v: maj(v[0], v[1], v[2]) ^ (v[3] | v[4]))):
            s, cands = run([f], k, "dsd", leaf_vars=1)
            self.assertTrue(any(c.method == "dsd" for c in cands))
            self.assertTrue(all(rows_ok(s, c, [f], k) for c in cands))


class Step7Acd(unittest.TestCase):
    def test_three_classes(self):
        k = 5                                       # Z = variables 0, 1; B = variables 2, 3, 4
        z0, z1 = tt.var(0, 2), tt.var(1, 2)
        parts = [z0, z1, z0, z0 & z1, z1, z0 & z1, z0, z0 & z1]
        f = tt.join(parts, 2)
        s = ss.Solver(k, ss.Config(methods=frozenset({"acd"})))
        opts = s.acd_options([f], k)
        best = [o for o in opts if o[3][2:] in ([2, 3, 4], [2, 4, 3], [3, 2, 4], [3, 4, 2], [4, 2, 3], [4, 3, 2])]
        self.assertTrue(any(o[1] == 3 and o[0] == 1 for o in best), [(o[0], o[1], o[3]) for o in opts])
        s2, cands = run([f], k, "acd", leaf_vars=1)
        acd = [c for c in cands if c.method == "acd"]
        rom = [c for c in cands if c.method == "rom3"]
        self.assertTrue(acd)
        self.assertTrue(all(rows_ok(s2, c, [f], k) for c in cands))
        print(f"\n  ACD {min((c.area, c.depth) for c in acd)} vs grouped ROM {min((c.area, c.depth) for c in rom)}")

    def test_multi_output_joint_classes(self):
        rnd = random.Random(7)
        k = 6
        z = [rnd.getrandbits(8) for _ in range(3)]
        pick = [0, 1, 0, 2, 1, 2, 0, 1]
        tabs = [tt.join([z[p] ^ (j * 0x5A & 0xFF) for p in pick], 3) for j in range(2)]
        s, cands = run(tabs, k, "acd", leaf_vars=1)
        self.assertTrue(any(c.method == "acd" for c in cands))
        self.assertTrue(all(rows_ok(s, c, tabs, k) for c in cands))

    def test_polarity(self):
        rnd = random.Random(8)
        k = 5
        z0 = rnd.getrandbits(4)
        z1 = rnd.getrandbits(4)
        parts = [z0, z0 ^ 15, z1, z1 ^ 15, z0, z1, z0 ^ 15, z1]
        f = tt.join(parts, 2)
        s, cands = run([f], k, "acd", leaf_vars=1)
        self.assertTrue(any("pol" in d or "polarity=True" in d for m, d in s.events if m == "acd"))
        self.assertTrue(all(rows_ok(s, c, [f], k) for c in cands))


class Step8Symmetry(unittest.TestCase):
    def test_majority_self_dual(self):
        k = 3
        f = table(k, lambda v: maj(*v))
        s = ss.Solver(k, ss.Config())
        self.assertEqual(s.mask_relation([f], k, 7), [1])
        s2, cands = run([f], k, "symmetry", leaf_vars=1)
        sym = [c for c in cands if c.method == "symmetry"]
        self.assertTrue(sym)
        self.assertTrue(all(rows_ok(s2, c, [f], k) for c in cands))

    def test_and_not_self_dual(self):
        k = 3
        f = table(k, lambda v: v[0] & v[1] & v[2])
        s = ss.Solver(k, ss.Config())
        self.assertIsNone(s.mask_relation([f], k, 7))

    def test_outputs_swap(self):
        k = 4
        f0 = table(k, lambda v: (v[0] & (1 - v[3])) | (v[1] & (1 - v[2])))
        f1 = table(k, lambda v: (v[3] & (1 - v[0])) | (v[2] & (1 - v[1])))
        s = ss.Solver(k, ss.Config())
        self.assertEqual(s.permutation_relation([f0, f1], k, [3, 2, 1, 0]), ([1, 0], [0, 0]))
        s2, cands = run([f0, f1], k, "symmetry", leaf_vars=1)
        self.assertTrue(any(c.method == "symmetry" for c in cands))
        self.assertTrue(all(rows_ok(s2, c, [f0, f1], k) for c in cands))

    def test_fixed_mask(self):
        k = 4                                       # F(X ^ 0b0011) = ~F(X)
        f = table(k, lambda v: v[0] ^ (((v[0] ^ v[1]) & v[2]) | (v[3] & (1 - v[2]))))
        s = ss.Solver(k, ss.Config())
        self.assertEqual(s.mask_relation([f], k, 0b0011), [1])
        self.assertIsNone(s.mask_relation([f], k, 0b1111))
        s2, cands = run([f], k, "symmetry", leaf_vars=1)
        self.assertTrue(any("mask3" in d for m, d in s2.events if m == "symmetry"))
        self.assertTrue(all(rows_ok(s2, c, [f], k) for c in cands))


class Step9Near(unittest.TestCase):
    def self_dual(self, k, seed):
        rnd = random.Random(seed)
        f = 0
        top = 1 << (k - 1)
        for r in range(top):
            if rnd.getrandbits(1):
                f |= 1 << r
            else:
                f |= 1 << (r ^ ((1 << k) - 1))
        return f

    def test_one_flipped_bit(self):
        k = 6
        f = self.self_dual(k, 9)
        s = ss.Solver(k, ss.Config())
        self.assertEqual(s.mask_relation([f], k, (1 << k) - 1), [1])
        g = f ^ (1 << 13)
        self.assertIsNone(s.mask_relation([g], k, (1 << k) - 1))
        s2, cands = run([g], k, "near", leaf_vars=1)
        near = [c for c in cands if c.method == "near"]
        self.assertTrue(near)
        self.assertTrue(any("exceptions 1" in d for m, d in s2.events if m == "near"))
        self.assertTrue(all(rows_ok(s2, c, [g], k) for c in cands))

    def test_large_correction_falls_back(self):
        rnd = random.Random(10)
        k = 6
        f = rnd.getrandbits(1 << k)
        s, cands = run([f], k, "near", leaf_vars=1, near_fraction=0.01)
        self.assertFalse(any(c.method == "near" for c in cands))
        self.assertTrue(s.stats.get("near", {}).get("too_large", 0) >= 1)
        self.assertTrue(all(rows_ok(s, c, [f], k) for c in cands))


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
        self.assertEqual(ss.DEFAULT_METHODS, frozenset({"shannon", "davio"}))
        self.assertEqual(ss.parse_methods("none"), frozenset())
        self.assertEqual(ss.parse_methods("shannon,davio"), ss.DEFAULT_METHODS)


class StepZCoverage(unittest.TestCase):
    """Sorted after Step1-Step9, so it sees their hits: every detector must have fired."""

    def test_every_detector_hit(self):
        for method in ("unate", "davio", "ofd", "dsd", "acd", "symmetry", "near", "legacy_sub"):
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
