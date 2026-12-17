"""Prototype (2026-12-17, not part of the screen): ex252 = invariant under rotating 8 2-bit digits and under swapping digit i with i+4.
(a) rotation canonical over the 8 digit rotations (tournament), ROM with don't-cares
(b) sort each pair (d_i, d_{i+4}), rotation canonical over the 4 pairs, ROM with don't-cares
Compile each with strash / CEC / &dc3 / CEC and print A/L.

  ABC=<abc> python area/area_v2/tools/probe_ex252_rotation.py ex252 [--b-only]"""
import os
import shutil
import subprocess
import sys
import tempfile

R = str(__import__("pathlib").Path(__file__).resolve().parents[3])
sys.path[:0] = [R + r"\area\area_v2", R + r"\area\area_v2\tools"]
import tt  # noqa: E402
import screen_solver as ss  # noqa: E402
import structural_networks as sn  # noqa: E402

ABC = os.environ["ABC"]
bench = sys.argv[1] if len(sys.argv) > 1 else "ex252"
n, F = tt.read_truth(rf"{R}\benchmarks\truth\{bench}.truth")
w = len(F)
words = tt.to_words(F, n)


def compile_(g, outs, tag):
    with tempfile.TemporaryDirectory() as td:
        shutil.copyfile(rf"{R}\benchmarks\truth\{bench}.truth", os.path.join(td, "spec.truth"))
        open(os.path.join(td, "in.blif"), "w").write(g.blif(outs))
        run = lambda s: subprocess.run([ABC, "-q", s], cwd=td, capture_output=True, text=True).stdout
        run("read_blif in.blif; strash; &get; &w raw.aig")
        a = run("&r raw.aig; &ps; read_truth -xf spec.truth; st; &get; &cec -t raw.aig")
        run("&r raw.aig; &dc3; &w dc3.aig")
        b = run("&r dc3.aig; &ps; read_truth -xf spec.truth; st; &get; &cec -t dc3.aig")
        import library as lib
        sa, sb = lib.stats_from_output(a), lib.stats_from_output(b)
        print(f"{tag}: pre-ABC {g.cost(outs)[0]}/{g.cost(outs)[1]}  raw {sa[1]}/{sa[0]} "
              f"{'ok' if 'equivalent' in a else 'FAIL'}  dc3 {sb[1]}/{sb[0]} {'ok' if 'equivalent' in b else 'FAIL'}",
              flush=True)


def tournament(g, variants, tables_index):
    """min over the variants (literal vectors, LSB first) by a comparator tournament."""
    leaves = list(variants)
    while len(leaves) > 1:
        nxt = []
        for a, b in zip(leaves[::2], leaves[1::2]):
            choose = g.less(b, a)
            nxt.append([g.mux(choose, x, y) for x, y in zip(a, b)])
        leaves = nxt + (leaves[-1:] if len(leaves) % 2 else [])
    return leaves[0]


def as_int(bits):
    return sum(b << i for i, b in enumerate(bits))


CHUNKS_A = [] if "--b-only" in sys.argv else (1, 3)
CHUNKS_B = (2, 4, (4, 4, 4, 4), (2, 2, 4, 4, 4)) if "--b-only" in sys.argv else (1, 3)
# (a) 8 digit rotations of the raw inputs
for chunk in CHUNKS_A:
    g = ss.Builder(n)
    variants = [sn.rotate_word(g.inputs, 2 * j) for j in range(n // 2)]
    addr = tournament(g, variants, None)
    table = [None] * (1 << n)
    for x in range(1 << n):
        rep = min(sn.rot(x, 2 * j, n) for j in range(n // 2))
        assert table[rep] in (None, words[x])
        table[rep] = words[x]
    compile_(g, g.rom(addr, table, w, chunk), f"(a) digit rotation, chunk {chunk}")

# (b) sort the pairs (d_i, d_{i+4}), then rotate the 4 sorted pairs
for chunk in CHUNKS_B:
    g = ss.Builder(n)
    d = [g.inputs[2 * i:2 * i + 2] for i in range(8)]
    units = []
    for i in range(4):
        lo, hi = d[i], d[i + 4]
        swap = g.less(hi, lo)                         # hi < lo: exchange
        mn = [g.mux(swap, a, b) for a, b in zip(lo, hi)]
        mx = [g.mux(swap, b, a) for a, b in zip(lo, hi)]
        units.append(mn + mx)
    variants = [sum(units[j:] + units[:j], []) for j in range(4)]
    addr = tournament(g, variants, None)
    table = [None] * (1 << n)
    for x in range(1 << n):
        dig = [(x >> (2 * i)) & 3 for i in range(8)]
        u = [min(dig[i], dig[i + 4]) | (max(dig[i], dig[i + 4]) << 2) for i in range(4)]
        reps = [sum(u[(k + j) % 4] << (4 * k) for k in range(4)) for j in range(4)]
        rep = min(reps)
        assert table[rep] in (None, words[x]), x
        table[rep] = words[x]
    care = sum(v is not None for v in table)
    print(f"(b) care rows {care} of {1 << n}")
    compile_(g, g.rom(addr, table, w, chunk), f"(b) pair sort + 4-pair rotation, chunk {chunk}")
