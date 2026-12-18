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
