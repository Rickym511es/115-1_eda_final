"""Truth-table primitives on Python ints, shared by the extended structure screen.

A single-output function of k variables is an int whose bit r is the value at row r; bit j of r
is variable j. This is the order of benchmarks/truth/*.truth (the rightmost character is row 0)
and of structure_screen.table(). Only the 2^k low bits are valid, so every complement goes
through `neg`, which applies the mask of valid bits. A multi-output table is a tuple of such ints,
output 0 first.

Two kinds of cofactor are provided:
  cofactor(f, j, k, v)   removes variable j: the result has k-1 variables, in the original order
                         with j left out (variables above j move down by one)
  fix(f, j, k, v)        keeps all k variables: the result no longer depends on variable j
"""
import functools
import itertools


def rows(k):
    return 1 << k


@functools.lru_cache(None)
def full(k):
    """The mask of the 2^k valid bits (the constant-1 function)."""
    return (1 << (1 << k)) - 1


def neg(f, k):
    return f ^ full(k)


@functools.lru_cache(None)
def var(j, k):
    """The table of variable j among k variables: 2^j zeros, 2^j ones, repeated."""
    if not 0 <= j < k:
        raise ValueError(f"variable {j} out of range for {k} variables")
    s = 1 << j
    v = ((1 << s) - 1) << s
    width = 2 * s
    while width < (1 << k):
        v |= v << width
        width *= 2
    return v


def bit(f, r):
    return (f >> r) & 1


def popcount(f):
    return f.bit_count()


def is_const(f, k):
    return f == 0 or f == full(k)


# ------------------------------------------------------------------------------ cofactors

def fix(f, j, k, v):
    """F with variable j fixed to v, as a k-variable table (independent of variable j)."""
    s = 1 << j
    m = var(j, k)
    if v:
        hi = f & m
        return hi | (hi >> s)
    lo = f & (full(k) ^ m)
    return lo | (lo << s)


def _pack(f, j, k):
    """f is nonzero only where variable j is 0; pack those rows into a (k-1)-variable table."""
    for level in range(j, k - 1):
        size = 1 << level                  # current block size; blocks sit at period 2*size
        odd = var(level + 1, k)            # blocks with an odd index move down by `size`
        f = (f & (full(k) ^ odd)) | ((f & odd) >> size)
    return f


def cofactor(f, j, k, v):
    """F with variable j fixed to v, as a (k-1)-variable table in the remaining order."""
    if j == k - 1:
        return (f >> (1 << j)) if v else f & full(k - 1)
    m = var(j, k)
    part = ((f & m) >> (1 << j)) if v else f & (full(k) ^ m)
    return _pack(part, j, k)


def cofactors(f, j, k):
    """(F0, F1, D) of variable j with D = F0 XOR F1, all on the same k-1 remaining variables."""
    f0 = cofactor(f, j, k, 0)
    f1 = cofactor(f, j, k, 1)
    return f0, f1, f0 ^ f1


def depends(f, j, k):
    s = 1 << j
    return ((f ^ (f >> s)) & (full(k) ^ var(j, k))) != 0


def support(f, k):
    return [j for j in range(k) if depends(f, j, k)]


def joint_support(fs, k):
    return [j for j in range(k) if any(depends(f, j, k) for f in fs)]


def shrink(fs, k, keep=None):
    """Remove every variable outside `keep` (default: outside the joint support).
    Returns (tables, kept variable indices in order). The removed variables must not matter."""
    keep = joint_support(fs, k) if keep is None else sorted(keep)
    out = list(fs)
    kk = k
    for j in reversed(range(k)):
        if j not in keep:
            out = [cofactor(f, j, kk, 0) for f in out]
            kk -= 1
    return tuple(out), keep


def restrict(f, k, assignment):
    """Fix several variables {j: value}; the result keeps all k variables (independent of them)."""
    for j, v in assignment.items():
        f = fix(f, j, k, v)
    return f


def expand(f, k, positions, n):
    """Embed a k-variable table into n variables: local variable i becomes variable positions[i];
    the other variables do not matter. The inverse of shrink for a function of those variables."""
    if k == 0:
        return full(n) if f & 1 else 0
    out = 0
    bits = [var(p, n) for p in positions]
    for r in range(1 << k):
        if (f >> r) & 1:
            term = full(n)
            for i, b in enumerate(bits):
                term &= b if (r >> i) & 1 else (full(n) ^ b)
            out |= term
    return out


# ------------------------------------------------------------------------------ permutations

def swap(f, i, j, k):
    """Exchange variables i and j."""
    if i == j:
        return f
    if i > j:
        i, j = j, i
    d = (1 << j) - (1 << i)
    m = var(i, k) & (full(k) ^ var(j, k))        # rows with x_i = 1 and x_j = 0
    t = ((f >> d) ^ f) & m
    return f ^ t ^ (t << d)


def permute(f, k, order):
    """New variable i is old variable order[i] (order is a permutation of range(k))."""
    pos = list(range(k))          # pos[i]: old variable currently held at position i
    where = list(range(k))        # where[old]: current position of old variable
    for i, want in enumerate(order):
        p = where[want]
        if p != i:
            f = swap(f, i, p, k)
            other = pos[i]
            pos[i], pos[p] = want, other
            where[want], where[other] = i, p
    return f


def flip(f, j, k):
    """F(x XOR e_j): complement variable j."""
    s = 1 << j
    m = var(j, k)
    return ((f & m) >> s) | ((f & (full(k) ^ m)) << s)


def flip_mask(f, mask, k):
    for j in range(k):
        if (mask >> j) & 1:
            f = flip(f, j, k)
    return f


def slices(f, k, top):
    """The 2^top subtables of the low k-top variables, one per value of the top `top` variables."""
    low = k - top
    m = full(low)
    return [(f >> (b << low)) & m for b in range(1 << top)]


def join(parts, low):
    """Inverse of slices: parts[b] is the subtable for value b of the new top variables."""
    out = 0
    for b, p in enumerate(parts):
        out |= p << (b << low)
    return out


# ------------------------------------------------------------------------------ multi-output

def from_truth_lines(lines):
    """benchmarks/truth lines (output 0 first, rightmost character = row 0) -> (k, tables)."""
    tables = tuple(int(line, 2) for line in lines)
    k = (len(lines[0]) - 1).bit_length()
    if len(lines[0]) != 1 << k:
        raise ValueError("truth table length is not a power of two")
    return k, tables


def read_truth(path):
    with open(path, "rb") as fh:
        lines = [ln.strip() for ln in fh.read().split()]
    return from_truth_lines(lines)


def to_words(tables, k):
    """Row-major words (bit j = output j) as used by structure_screen and Gates.rom."""
    n = 1 << k
    cols = [format(t, f"0{n}b")[::-1] for t in tables]
    words = [0] * n
    for j, c in enumerate(cols):
        b = 1 << j
        for r in itertools.compress(range(n), map(int, c)):
            words[r] |= b
    return words


def from_words(words, width):
    out = []
    for j in range(width):
        t = 0
        for r, w in enumerate(words):
            if (w >> j) & 1:
                t |= 1 << r
        out.append(t)
    return tuple(out)


def evaluate_rows(fn, k):
    """Reference: build a table by evaluating fn(row) -> 0/1 on every row."""
    t = 0
    for r in range(1 << k):
        if fn(r):
            t |= 1 << r
    return t
