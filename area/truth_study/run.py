"""From the repository root: python area/truth_study/run.py. Python 3.10+."""
import csv
import math
from pathlib import Path

import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from truth_study import models
from truth_study.initial import CASES, HERE, candidates, read
from truth_study.logic import AIG, verify


def check_case(case, n, words):
    """Check structural claims separately from gate-level equivalence."""
    if case == 200:
        assert all(models.exp_code(i) == v for i, v in enumerate(words))
        assert words.index(0x7f80) == 0x42b2 and words.index(0) == 0xc2af
    elif case == 212:
        assert words[:32768] == words[32768:]
        assert all(words[e*128+j] == words[8192+j] + 256*(e-64)
                   for e in range(64, 191) for j in range(128))
    elif case == 226:
        assert all(models.sin_code(i) == v for i, v in enumerate(words))
        assert next(i for i in range(1024, 32768) if words[i] != i) == 0x29c5
    elif case == 246:
        # Independent nearest-code check in units of 2^-32, ties to even.
        def units(i):
            return i if i < 4 else (4+i%4) << (i//4-1)
        values = [units(i) << 16 for i in range(127)]
        for x, y in enumerate(words):
            a, b = x & 127, x >> 8 & 127
            if max(a, b) == 127:
                assert y == 127
            else:
                v, t = y & 127, units(a)*units(b)
                assert v < 127 and (y & 128) == ((x ^ (x >> 8)) & 128)
                assert all((abs(values[v]-t), v%2) <= (abs(values[k]-t), k%2)
                           for k in (v-1, v+1) if 0 <= k < 127)
    elif case == 252:
        enc = {}
        for x, y in enumerate(words):
            v = sum((x >> j & 3)*(x >> (j+8) & 3) for j in (0, 2, 4, 6))
            assert enc.setdefault(v, y) == y
        assert set(range(37))-enc.keys() == {32, 34, 35} and len(set(words)) == 26
    elif case == 262:
        signed = lambda a: a if a < 32 else a - 64
        assert all((signed(x & 63)*signed(x >> 6)) % 4096 == v
                   for x, v in enumerate(words))
    elif case == 273:
        assert all(x*x == v for x, v in enumerate(words))
    elif 275 <= case <= 278:
        assert all(math.isqrt(x) == v for x, v in enumerate(words))
        assert all(words[k*k] == k and words[k*k-1] == k-1 for k in range(1, 1 << (n//2)))
    elif case in (281, 282):
        for x, y in enumerate(words):
            p, t = 0, []
            for i in range(n):
                p ^= x >> i & 1
                t.append((x >> ((-i-1 if p else i+1) % n)) & 1)
            r = 0
            for i in range(n):
                assert (y >> i & 1) == (r + t[i] + t[(i+2)%n] >= 2)
                r ^= t[i]
    elif case == 293:
        rot = lambda x, k: models.rol(x, k % 15, 15)
        # Derive the word before the last neighboring-bit operation.
        reverse = {z ^ (~rot(z, -1) & rot(z, -2)): z for z in range(32768)}
        assert len(reverse) == 32768
        for x, y in enumerate(words):
            l, h = x & 15, x >> 11
            assert reverse[y] == (rot(x, l ^ h) | (rot(x, l) ^ rot(x, -h)))
    elif case == 297:
        rot = lambda x, k: models.rol(x, k, 14)
        assert all(words[rot(x, 2)] == rot(y, 2) for x, y in enumerate(words))
        assert any(words[rot(x, 1)] != rot(y, 1) for x, y in enumerate(words))
        assert all(words[models.spread(t)*2] == models.spread(t)*2 for t in range(128))
        assert sum(x == y for x, y in enumerate(words)) == 479
        # A local don't-care for the odd bit x1, with all other bits free.
        seen = 0
        for x, v in enumerate(words):
            if x >> 12 in (0, 3) and x & 15 == 12:
                assert words[x ^ 2] == v
                seen += 1
        assert seen == 512


def one_case(case, folder):
    n, lines, w = read(case)
    check_case(case, n, w)
    base = AIG(n)
    roots = base.lut(base.x, w, len(lines))
    area, depth = base.measure(roots)
    verify(base.binary(roots), lines)
    del base
    for name, build in candidates(case, w):
        g = AIG(n)
        out = build(g)
        a, d = g.measure(out)
        data = g.binary(out)
        verify(data, lines)
        path = folder / f"ex{case}_{name}.aig"
        path.write_bytes(data)
        print(f"ex{case} {name}  {area}/{depth} -> {a}/{d}  {len(w)} rows OK", flush=True)
        yield [f"ex{case}", name, n, len(lines), len(w), len(set(w)), area, depth, a, d,
               f"{100*(1-a/area):.2f}", 0, path.name]


def main():
    if not __debug__:
        raise RuntimeError("Run without -O so all checks are active")
    folder = HERE / "aig"
    folder.mkdir(exist_ok=True)
    rows = [row for case in CASES for row in one_case(case, folder)]
    with (HERE / "metrics.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow("case variant inputs outputs rows unique_words mux_A mux_L A L "
                        "area_saved_pct bad_rows file".split())
        writer.writerows(rows)


if __name__ == "__main__":
    main()
