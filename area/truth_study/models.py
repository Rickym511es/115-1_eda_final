"""Independent, case-specific hypotheses. No synthesis software or netlist inputs."""
import math
import struct

from .logic import bits


def exp_code(i):
    x = struct.unpack(">f", (i << 16).to_bytes(4, "big"))[0]
    if math.isnan(x):
        return 0x7fc0
    if x > 90:
        return 0x7f80
    v = math.exp(x)
    if v < 2**-126:
        return 0
    e = math.frexp(v)[1] - 1
    return min(0x7f80, ((126 + e) << 7) + round(v * 2**(7-e)))


def ex200(g):
    # E=118..133 maps one-to-one to the bottom four bits of E.
    x = g.x
    table = [exp_code((s << 15) | ((e if e >= 6 else e+16) + 112) << 7 | f)
             for s in range(2) for e in range(16) for f in range(128)]
    z = g.rom(x[:11] + [x[15]], [v ^ 0x3f80 for v in table], 15, 5)
    z = [v ^ b for v, b in zip(z, bits(0x3f80, 15))]
    nan = g.ge(x[:15], 0x7f81)
    low = g.ge(x[7:15], 118) ^ 1
    high = g.ge(x[7:15], 134)
    enabled = g.OR(low, high) ^ 1
    inf = g.AND(high, g.OR(nan, x[15] ^ 1))
    default = [0]*6 + [nan] + [g.OR(low, inf)]*7 + [inf]
    return [g.OR(d, g.AND(enabled, v)) for d, v in zip(default, z)] + [0]


# ex200 as arithmetic: exp(x) = 2^t with t = x*log2(e). In 118 <= E <= 133, x = Ms 2^(sa-16)
# with Ms = +-(128+f) and sa = E-118. T = floor(t 2^F) is split into n = floor(t) (8 bits, two's
# complement) and the F fraction bits r; the output mantissa RNE(2^(7+r)) - 128 is a staircase of r.
EXP_F, EXP_K, EXP_DROP, EXP_H = 15, 17, 3, 8
EXP_C = round(2**EXP_K / math.log(2))           # log2(e) to 17 fraction bits, 189097
EXP_W = EXP_K + 10                              # |Ms*C| < 2^(K+9)


def naf(c):
    """Non-adjacent form of c > 0: (position, +1 or -1) digits."""
    out, j = [], 0
    while c:
        if c & 1:
            d = 2 - (c & 3)
            out.append((j, d))
            c -= d
        c >>= 1
        j += 1
    return out


def exp_rows():
    """NAF digits of C and the constant row: Ms C = sum of +-((128+f) XOR s) rows + const[s]."""
    digits = naf(EXP_C)
    a0 = sum(-255 << j for j, d in digits if d < 0)          # -(X<<j) = (~X)<<j - 255<<j
    mask = (1 << EXP_W) - 1
    return digits, (a0 & mask, (a0 - 255*EXP_C) & mask)      # s adds (1-256) C


def exp_fixed(i):
    """(n, r) exactly as the datapath of ex200_arith computes them, for 118 <= E <= 133."""
    digits, const = exp_rows()
    s, f, sa = i >> 15, i & 127, (i >> 7 & 255) - 118
    X = (f ^ (127 if s else 0)) | (1-s) << 7
    mask, keep = (1 << EXP_W) - 1, -(1 << EXP_DROP)
    v = sum(((X if d > 0 else X ^ 255) << j) & keep for j, d in digits) + (const[s] & keep)
    v &= mask
    if s:
        v |= ~mask
    T = (v << sa >> (16 + EXP_K - EXP_F)) & ((1 << (EXP_F + 8)) - 1)
    return T >> EXP_F, T & ((1 << EXP_F) - 1)


def exp_staircase():
    """f thresholds of overflow and underflow at E = 133, and the 256-word table
    base | theta << 8 with mantissa + 128*carry = base[r >> 7] + (r mod 128 > theta[r >> 7])."""
    region = [i for i in range(1 << 16) if 118 <= i >> 7 & 255 <= 133]
    limits = []
    for s, special in ((0, 0x7f80), (1, 0)):
        hits = [i for i in region if exp_code(i) == special]
        found = sorted(i & 127 for i in hits)
        assert all(i >> 7 & 255 == 133 and i >> 15 == s for i in hits)
        assert found == list(range(found[0], 128))
        limits.append(found[0])
    stairs = {}
    for i in region:
        if i >> 7 & 255 == 133 and (i & 127) >= limits[i >> 15]:
            continue
        n, r = exp_fixed(i)
        code = exp_code(i)
        carry = ((code >> 7) - 127 - n) % 256
        assert carry < 2 and not (carry and code & 127)
        m = (code & 127) + 128*carry
        assert stairs.setdefault(r, m) == m              # the mantissa depends on r alone
    low = EXP_F - EXP_H
    top = (1 << low) - 1
    buckets = [[] for _ in range(1 << EXP_H)]
    for r, m in stairs.items():
        buckets[r >> low].append((r & top, m))
    table, last = [], 0
    for points in buckets:
        values = sorted({m for _, m in points})
        base, theta = (values[0] if values else last), top      # theta = top: never steps
        if len(values) == 2:
            assert values[1] == values[0] + 1
            lo = max(r for r, m in points if m == values[0])
            hi = min(r for r, m in points if m == values[1]) - 1
            assert lo <= hi
            # Any theta in [lo, hi] works: take the one with the most trailing ones.
            theta = next((((lo + 1) >> z) + ((lo + 1) % (1 << z) > 0) << z) - 1
                         for z in range(low + 1, -1, -1)
                         if (((lo + 1) >> z) + ((lo + 1) % (1 << z) > 0) << z) - 1 <= hi)
        else:
            assert len(values) <= 1
        table.append(base | theta << 8)
        last = values[-1] if values else last
    return limits, table


def greater(g, a, b):
    """a > b for unsigned words, LSB first."""
    c = 0
    for x, y in zip(a, b):
        y ^= 1
        c = g.OR(g.AND(x, y), g.AND(c, g.OR(x, y)))
    return c


def ex200_arith(g):
    """The same function as ex200 with a constant multiplier, a shifter and a 256-word staircase
    table instead of the 4096-word ROM. Deeper, with about a third of the ANDs."""
    x = g.x
    f, e, s = x[0:7], x[7:15], x[15]
    (over, under), table = exp_staircase()
    digits, const = exp_rows()
    sa = g.add(e[0:4], bits(10, 4))                     # E - 118 for E = 118..133
    b = [g.XOR(v, s) for v in f] + [s ^ 1]
    cols = [[] for _ in range(EXP_W)]
    for j, d in digits:
        for k in range(8):
            if EXP_DROP <= j + k < EXP_W:
                cols[j + k].append(b[k] if d > 0 else b[k] ^ 1)
    for p in range(EXP_DROP, EXP_W):
        v0, v1 = const[0] >> p & 1, const[1] >> p & 1
        lit = v0 if v0 == v1 else (s if v1 else s ^ 1)
        if lit:
            cols[p].append(lit)
    V = g.sum_columns(cols[EXP_DROP:])
    R = 16 + EXP_K - EXP_F
    top = R + EXP_F + 8

    def vbit(q):
        return 0 if q < EXP_DROP else V[q - EXP_DROP] if q < EXP_W else s

    vec = {p: vbit(p) for p in range(R - 15, top)}
    for j in range(4):                                  # shift left by sa, 1, 2, 4, 8
        d = 1 << j
        vec = {p: g.mux(sa[j], vec[p], vec[p - d]) for p in range(R + 2*d - 16, top)}
    T = [vec[p] for p in range(R, top)]
    r, n = T[:EXP_F], T[EXP_F:]
    low = EXP_F - EXP_H
    word = g.rom(r[low:], table, 8 + low, 4)
    carry = greater(g, r[:low], word[8:])
    m = []
    for v in word[:8]:
        m.append(g.XOR(v, carry))
        carry = g.AND(v, carry)
    expo = g.add(n, bits(127, 8), m[7])
    at133 = g.AND(g.AND(sa[0], sa[1]), g.AND(sa[2], sa[3]))
    ovf = g.AND(at133, g.AND(s ^ 1, g.ge(f, over)))
    unf = g.AND(at133, g.AND(s, g.ge(f, under)))
    keep = g.OR(ovf, unf) ^ 1
    z = [g.AND(v, keep) for v in m[:7]] + [g.OR(ovf, g.AND(v, keep)) for v in expo]
    # Outside 118..133: the constant outputs of ex200.
    nan = g.ge(x[:15], 0x7f81)
    low_e = g.ge(x[7:15], 118) ^ 1
    high = g.ge(x[7:15], 134)
    enabled = g.OR(low_e, high) ^ 1
    inf = g.AND(high, g.OR(nan, s ^ 1))
    default = [0]*6 + [nan] + [g.OR(low_e, inf)]*7 + [inf]
    return [g.OR(d, g.AND(enabled, v)) for d, v in zip(default, z)] + [0]


def ex212(g):
    x = g.x
    e = x[7:15]
    zero, high = g.ge(e, 64) ^ 1, g.ge(e, 191)
    nan = g.ge(x[:15], 0x7f81)
    delta = [round(t/128)-128 if t < 32768 else round(t/256)
             for t in (u*u for u in range(128, 256))]
    z = g.rom(x[:7], delta, 8, 3)
    c = z[7]
    exp = [c ^ 1] + g.add(e[:6] + [e[6] ^ 1], [0]*7, c)
    frac = [g.AND(v, g.OR(zero, high) ^ 1) for v in z[:7]]
    frac[6] = g.OR(frac[6], nan)
    return frac + [g.OR(high, g.AND(zero ^ 1, v)) for v in exp] + [0]


def sin_code(i):
    x = struct.unpack(">e", i.to_bytes(2, "big"))[0]
    if not math.isfinite(x):
        return 0x7e00
    s = struct.unpack(">f", struct.pack(">f", math.sin(x)))[0]
    code = int.from_bytes(struct.pack(">e", s), "big")
    return code & 0x8000 if code & 0x7fff < 1024 else code


def ex226(g):
    # Positive half only. XOR against the identity or a common leading pattern.
    x = g.x
    boundary = 0x3800
    small = g.ge(x[:15], boundary) ^ 1
    valid = g.ge(x[:15], 0x7c00) ^ 1
    passthrough = g.AND(small, g.any(x[10:15]))
    delta = [0] * 32768
    for i in range(0x29c5, 0x7c00):
        delta[i] = sin_code(i) ^ (i if i < boundary else 0x3b00)
    z = g.rom(x[:15], delta, 16, 3)
    large = g.AND(valid, small ^ 1)
    mag = []
    for j in range(15):
        base = g.AND(passthrough, x[j])
        if 0x3b00 >> j & 1:
            base = g.OR(base, large)
        if 0x7e00 >> j & 1:
            base = g.OR(base, valid ^ 1)
        mag.append(g.XOR(base, z[j]))
    return mag + [g.AND(valid, g.XOR(x[15], z[15]))]


def ex246(g):
    def normalize(x):
        # Return F' and E'+1. A nonzero number has value (4+F')*2**(E'-17).
        f, e = x[:2], x[2:7]
        normal = g.any(e)
        frac = [g.AND(normal, f[0]), g.mux(normal, g.AND(*f), f[1])]
        biased = g.add(e + [0], [0]*6, g.OR(normal, f[1]))
        return frac, biased, g.any(x[:7]), g.ge(x[:7], 127)

    a, u, nz1, na = normalize(g.x[:8])
    b, v, nz2, nb = normalize(g.x[8:])
    nan = g.OR(na, nb)
    nz = g.AND(nz1, nz2)
    r = g.add(u + [0], v + [0])
    p = [(4+i%4)*(4+i//4) for i in range(16)]
    normal = [round(t/4) if t < 32 else 4 + round(t/8) for t in p]
    frac = g.lut(a+b, normal, 4)
    # For r>=18, code=4*(r-18)+normal. Clamp overshoots to 126.
    e = g.add(r[:6], bits(-17, 6), frac[3])
    normal_range = g.ge(r, 18)
    overflow = g.OR(e[5], g.AND(g.ge(e, 31), g.AND(*frac[:2])))
    sat = g.OR(r[6], g.AND(normal_range, overflow))
    z = [g.AND(normal_range, t) for t in frac[:2] + e[:5]]
    for k in range(14, 18):
        tiny = g.lut(a+b, [round(t / (1 << (20-k))) for t in p], 3)
        eq = g.AND(g.ge(r, k), g.ge(r, k+1) ^ 1)
        for j, t in enumerate(tiny):
            z[j] = g.OR(z[j], g.AND(eq, t))
    mag = [g.OR(nan, g.AND(nz, g.mux(sat, t, int(j != 0)))) for j, t in enumerate(z)]
    return mag + [g.AND(nan ^ 1, g.XOR(g.x[7], g.x[15]))]


def ex252(g):
    cols = [[] for _ in range(6)]
    for i in range(0, 8, 2):
        for j in range(2):
            for k in range(2):
                cols[j+k].append(g.AND(g.x[i+j], g.x[8+i+k]))
    dot = g.sum_columns(cols)
    enc = [0, 40, 48, 52] + [48 + 2*t for t in range(4, 8)]
    enc += [56+t for t in range(8, 16)] + [64+round(t/2) for t in range(16, 32)]
    enc += [72+round(t/4) for t in range(32, 37)]
    return g.lut(dot, enc+[0]*(64-len(enc)), 7) + [0]


def ex262(g):
    cols = [[] for _ in range(12)]
    for i in range(6):
        for j in range(6):
            t = g.AND(g.x[i], g.x[6+j])
            cols[i+j].append(t ^ ((i == 5) != (j == 5)))
    # -2*(2^5+...+2^9) mod 4096
    cols[6].append(1)
    cols[11].append(1)
    return g.sum_columns(cols)


def ex273(g):
    cols = [[] for _ in range(28)]
    for i, a in enumerate(g.x):
        cols[2*i].append(a)
        for j in range(i):
            cols[i+j+1].append(g.AND(a, g.x[j]))
    return g.sum_columns(cols)


def sqrt_threshold(g, x):
    n = len(x)//2
    ge = [g.ge(x, k*k) for k in range((1 << n)+1)]
    return [g.any(g.AND(ge[k], ge[k+(1 << j)] ^ 1)
                  for k in range(1 << j, 1 << n, 2 << j)) for j in range(n)]


def sqrt_delta(g, prefix):
    # After consuming P, q=floor(sqrt(P)), D=floor(P/2)-q(q+1)/2.
    x = g.x
    top = x[-2*prefix:]
    q = sqrt_threshold(g, top)
    def delta(p):
        r = math.isqrt(p)
        return p//2 - r*(r+1)//2
    d = g.lut(top, [delta(p) for p in range(1 << len(top))], prefix)
    for j in range(len(top), len(x), 2):
        a, b = x[-j-2:-j]
        take = g.AND(d[-1] ^ 1, g.any(d[:-1] + [x[-j], a, b]))
        if j+2 < len(x):
            # D' = 4D + 2*(P mod 2) + b + (take ? ~q : q).
            add = [g.XOR(v, take) for v in q] + [take]
            d = g.add([b, x[-j]] + d[:-1], add)
        q = [take] + q
    return q


def prefix_switch(g, block):
    n = g.n
    def prefix(x):
        result = []
        for i, v in enumerate(x):
            if i % block == 0:
                local = 0
                base = result[-1] if result else 0
            local = g.XOR(local, v)
            result.append(g.XOR(base, local))
        return result
    p = prefix(g.x)
    t = [g.mux(p[i], g.x[(i+1) % n], g.x[-1-i]) for i in range(n)]
    q = prefix(t)
    return [g.OR(g.AND(q[i-1] if i else 0, t[i]), g.AND(q[i], t[(i+2) % n]))
            for i in range(n)]


def ex293(g):
    def barrel(control, direction):
        a = g.x
        for k, c in enumerate(control):
            a = [g.mux(c, t, a[(j - direction * (1 << k)) % 15]) for j, t in enumerate(a)]
        return a
    l, h = g.x[:4], g.x[11:]
    a, b = barrel(l, 1), barrel(h, -1)
    c = barrel([g.XOR(s, t) for s, t in zip(l, h)], 1)
    z = [g.OR(r, g.XOR(s, t)) for r, s, t in zip(c, a, b)]
    return [g.XOR(t, g.AND(z[(j+1)%15] ^ 1, z[(j+2)%15])) for j, t in enumerate(z)]


def rol(x, k, n):
    return ((x << k) | (x >> (n-k))) & ((1 << n)-1)


def spread(x):
    return sum(((x >> i) & 1) << (2*i) for i in range(7))


def ex297(g, words, low=3):
    # Reduce by the even-bit necklace alone. The shifts are unique for
    # nonconstant 7-bit words, since 7 is prime. Keep 127 as a separate bank.
    even, odd = g.x[::2], g.x[1::2]
    reps = sorted({min(rol(u, s, 7) for s in range(7)) for u in range(1, 128)})
    assert len(reps) == 19
    controls = []
    for u in range(128):
        v, s = min((rol(u, k, 7), k) for k in range(7))
        controls.append((reps.index(v) if u else 0) * 8 + s)
    ctrl = g.lut(even, controls, 8)
    for j, sel in enumerate(ctrl[:3]):
        odd = [g.mux(sel, a, odd[(i-(1 << j)) % 7]) for i, a in enumerate(odd)]
    table = [words[spread(u) | (spread(v) << 1)] for u in reps for v in range(128)]
    z = g.rom(odd + ctrl[3:], table + [0]*(4096-len(table)), 14, low)
    for j, sel in enumerate(ctrl[:3]):
        z = [g.mux(sel, a, z[(i+(2 << j)) % 14]) for i, a in enumerate(z)]
    return [g.mux(g.any(even), v, a) for v, a in zip(g.x, z)]
