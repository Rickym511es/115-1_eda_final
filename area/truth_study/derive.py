"""Reproduce two reverse-engineering steps from .truth bits, without an AIG."""
from itertools import product
from run import read


def prefix_fit(case):
    # Pack all assignments into one Python integer per Boolean function.
    n, lines, _ = read(case)
    mask = (1 << (1 << n)) - 1
    x = [mask // ((1 << (1 << k)) + 1) << (1 << k) for k in range(n)]
    y = [int(line, 2) for line in lines]
    print(f"ex{case}")
    print("y0 support", [j for j, t in enumerate(x) if (y[0] ^ (y[0] << (1 << j))) & t])
    p, t = 0, []
    for i in range(n):
        p ^= x[i]
        t.append((~p & x[(i+1) % n]) | (p & x[-1-i]))
    assert y[0] == t[0] & t[2]
    # Solve for each y in the span of all t_i*t_j over GF(2).
    basis = {}

    def reduce_vec(v, terms):
        while v and v.bit_length() in basis:
            old, indices = basis[v.bit_length()]
            v ^= old
            terms ^= indices
        return v, terms

    for i in range(n):
        for j in range(i+1):
            v, terms = reduce_vec(t[i] & t[j], {(j, i)})
            if v:
                basis[v.bit_length()] = v, terms
    for i, value in enumerate(y):
        left, terms = reduce_vec(value, set())
        assert left == 0
        print(f" y{i} =", " ^ ".join(f"t{a}*t{b}" for a, b in sorted(terms)))
        # The two last indices wrap around, so equal products may cancel.
        j = (i+2) % n
        expect = {(i, j) if i <= j else (j, i)}
        for k in range(i):
            expect ^= {(k, i), (min(k, j), max(k, j))}
        assert terms == expect


def rotation_fit():
    n, _, words = read(293)
    print("ex293")
    print("word changes by input bit", [sum(v != words[i ^ (1 << k)]
          for i, v in enumerate(words)) // 2 for k in range(n)])

    def rot(v, s):
        return ((v | (v << 15)) >> (-s % 15)) & 32767

    # When both outside nibbles vanish, try a two-tap correction of the input.
    core = range(0, 1 << 11, 16)
    pairs = [(a, b) for a, b in product(range(n), repeat=2)
             if all(words[v] == v ^ (~rot(v, a) & rot(v, b)) for v in core)]
    print("neighbor rotations", pairs)
    assert len(pairs) == 1
    a, b = pairs[0]
    inv = {v ^ (~rot(v, a) & rot(v, b)): v for v in range(1 << n)}
    assert len(inv) == 1 << n
    z = [inv[v] for v in words]
    # Test possible shifts in the OR-of-XOR form. No fitted residuals.
    labels = ["0", "L", "-L", "H", "-H", "L^H", "-(L^H)", "L+H", "L-H", "H-L"]

    def agrees(i, j, k):
        for v, goal in enumerate(z):
            l, h = v & 15, v >> 11
            s = [0, l, -l, h, -h, l ^ h, -(l ^ h), l+h, l-h, h-l]
            if rot(v, s[i]) | (rot(v, s[j]) ^ rot(v, s[k])) != goal:
                return False
        return True

    print("matching (outer, xor1, xor2)", [(labels[i], labels[j], labels[k])
          for i, j, k in product(range(len(labels)), repeat=3) if j < k and agrees(i, j, k)])


if __name__ == "__main__":
    prefix_fit(281)
    prefix_fit(282)
    rotation_fit()
