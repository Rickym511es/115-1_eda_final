#!/usr/bin/env python3
"""Local rotation structure inside the teammates' AIGs (not in the whole truth table).

Every AND node of an input AIG has a global function of the primary inputs (all 2^n rows,
bit-parallel). For an input rotation sigma (all inputs by a step, or a contiguous block of
inputs by a step), a node g maps to g o sigma; if that function (or its complement) is again a
node of the AIG, the node has an image. A node whose images stay inside the AIG all the way
around the rotation group lies on a closed orbit; an orbit of length 1 is a node that sigma
leaves unchanged. Such orbits are the parts of the circuit that have rotation structure. For each
one we report its length, the support size of its nodes and the MFFC size (ANDs that only the
orbit uses, an upper bound on what rebuilding the orbit could remove).

  python area/area_v2/tools/aig_rotation_probe.py out/large/ex297/pareto/ex297_016.aig ...
"""
from math import gcd
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import tt  # noqa: E402


def read_aig(path):
    """(n inputs, outputs, ands) of a binary combinational AIGER file; ands[i] = (lhs, rhs0, rhs1)."""
    data = Path(path).read_bytes()
    pos = data.index(b"\n") + 1
    head = data[:pos].split()
    if head[0] != b"aig":
        raise ValueError("binary AIGER expected")
    M, I, L, O, A = map(int, head[1:6])
    if L:
        raise ValueError("latches are not supported")
    outs = []
    for _ in range(O):
        end = data.index(b"\n", pos)
        outs.append(int(data[pos:end]))
        pos = end + 1

    def varint():
        nonlocal pos
        x, shift = 0, 0
        while True:
            b = data[pos]
            pos += 1
            x |= (b & 0x7F) << shift
            if not b & 0x80:
                return x
            shift += 7
    ands = []
    for i in range(A):
        lhs = 2 * (I + i + 1)
        r0 = lhs - varint()
        r1 = r0 - varint()
        ands.append((lhs, r0, r1))
    return I, outs, ands


def simulate(n, ands):
    m = tt.full(n)
    val = {0: 0}
    for i in range(n):
        val[i + 1] = tt.var(i, n)
    for lhs, a, b in ands:
        va = val[a >> 1] ^ (m if a & 1 else 0)
        vb = val[b >> 1] ^ (m if b & 1 else 0)
        val[lhs >> 1] = va & vb
    return val


def mffc_sizes(n, outs, ands, nodes):
    """Size of the MFFC of each node set in `nodes` (ANDs freed if the set is computed elsewhere)."""
    fan = {lhs >> 1: (a >> 1, b >> 1) for lhs, a, b in ands}
    refs = {}
    for lhs, a, b in ands:
        for c in (a >> 1, b >> 1):
            refs[c] = refs.get(c, 0) + 1
    for o in outs:
        refs[o >> 1] = refs.get(o >> 1, 0) + 1

    def mffc(group):
        r = dict(refs)
        freed = set()
        stack = list(group)
        for g in group:          # the group's own uses from outside stay; we free their cones
            freed.add(g)
        while stack:
            v = stack.pop()
            for c in fan.get(v, ()):
                if c not in fan:
                    continue
                r[c] -= 1
                if r[c] == 0 and c not in freed:
                    freed.add(c)
                    stack.append(c)
        return len(freed)
    return [mffc(g) for g in nodes]


def rotations(n):
    """(name, order) for all-input rotations and contiguous block rotations by one step."""
    out = []
    for s in range(1, n):
        if gcd(s, n) == s:
            out.append((f"all rot{s}", [(i + s) % n for i in range(n)]))
    for L in range(4, n):
        for a in range(n - L + 1):
            order = list(range(n))
            for i in range(L):
                order[a + i] = a + (i + 1) % L
            out.append((f"x{a}..x{a + L - 1} rot1", order))
    return out


def probe(path, min_support=5, top=5):
    """Closed orbits of nodes (support >= min_support, touched by the rotation), the largest MFFC
    first. Returns (n, ANDs, candidate nodes, orbits, rows) with rows = (MFFC, rotation, orbit
    length, support, drives an output)."""
    n, outs, ands = read_aig(path)
    m = tt.full(n)
    val = simulate(n, ands)
    nodes = [lhs >> 1 for lhs, _, _ in ands]
    smask = {v: sum(1 << j for j in tt.support(val[v], n)) for v in nodes}
    big = [v for v in nodes if smask[v].bit_count() >= min_support]
    po = {o >> 1 for o in outs}
    index = {}
    for v in nodes:
        t = val[v]
        index.setdefault(min(t, m ^ t), v)
    found = {}
    for name, order in rotations(n):
        moved = sum(1 << i for i in range(n) if order[i] != i)
        image = {}
        for v in big:
            if not smask[v] & moved:            # untouched by this rotation: trivially fixed
                continue
            t = tt.permute(val[v], n, order)
            h = index.get(min(t, m ^ t))
            if h is not None:
                image[v] = h
        seen = set()
        for v in image:
            if v in seen:
                continue
            orbit, u = [v], image[v]
            while u != v and u in image and len(orbit) <= n:
                orbit.append(u)
                u = image[u]
            if u == v:
                seen.update(orbit)
                key = frozenset(orbit)
                if key not in found:            # the same nodes under several rotations: keep the first
                    found[key] = (name, orbit)
    found = list(found.values())
    sizes = mffc_sizes(n, outs, ands, [o for _, o in found]) if found else []
    rows = sorted(((s, name, len(o), max(smask[v].bit_count() for v in o), any(v in po for v in o))
                   for (name, o), s in zip(found, sizes)), reverse=True)
    return n, len(ands), len(big), len(found), rows[:top]


if __name__ == "__main__":
    for p in sys.argv[1:]:
        n, A, big, nfound, rows = probe(p)
        desc = "; ".join(f"{name}: orbit {length}, support {sp}, MFFC {s}{' (output)' if out else ''}"
                         for s, name, length, sp, out in rows) or "none"
        print(f"{Path(p).name}: n={n} A={A}, nodes with support>=5: {big}, closed orbits {nfound}; largest: {desc}",
              flush=True)
