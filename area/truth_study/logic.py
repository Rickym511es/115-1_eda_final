"""Small standalone AND/inverter builder. A literal's low bit indicates negation."""
from functools import lru_cache


def bits(x, n):
    return [(x >> j) & 1 for j in range(n)]


class AIG:
    def __init__(self, n):
        self.n = n
        self.x = list(range(2, 2 * n + 1, 2))
        self.nodes = [None] * (n + 1)
        self.cache = {}
        self.depth = [0] * (n + 1)

    def AND(self, a, b):
        if a == b or b == 1:
            return a
        if a == 1:
            return b
        if not a or not b or a ^ b == 1:
            return 0
        key = min(a, b), max(a, b)
        if key not in self.cache:
            self.cache[key] = 2 * len(self.nodes)
            self.nodes.append(key)
            self.depth.append(1 + max(self.depth[a // 2], self.depth[b // 2]))
        return self.cache[key]

    def OR(self, a, b):
        return self.AND(a ^ 1, b ^ 1) ^ 1

    def XOR(self, a, b):
        return self.AND(self.OR(a, b), self.AND(a, b) ^ 1)

    def mux(self, s, a, b):
        if a == b:
            return a
        if a ^ b == 1:
            return self.XOR(s, a)
        return self.OR(self.AND(s ^ 1, a), self.AND(s, b))

    def any(self, items):
        a = list(dict.fromkeys(items))
        while len(a) > 1:
            a = [self.OR(x, y) for x, y in zip(a[::2], a[1::2])] + a[len(a)//2*2:]
        return a[0] if a else 0

    def ge(self, x, k):
        if k <= 0:
            return 1
        if k >= 1 << len(x):
            return 0
        c = 1
        for i, a in enumerate(x):
            c = (self.AND if k >> i & 1 else self.OR)(a, c)
        return c

    def add(self, x, y, c=0):
        assert len(x) == len(y)
        z = []
        for a, b in zip(x, y):
            p = self.XOR(a, b)
            z.append(self.XOR(p, c))
            c = self.OR(self.AND(a, b), self.AND(p, c))
        return z

    def sum_columns(self, columns):
        # Reduce three similar-arrival bits at a time, throwing away overflow.
        result = []
        for j, col in enumerate(columns):
            while len(col) >= 2:
                col.sort(key=lambda v: self.depth[v >> 1], reverse=True)
                a, b = col.pop(), col.pop()
                c = col.pop() if col else 0
                p = self.XOR(a, b)
                col.append(self.XOR(p, c))
                if j + 1 < len(columns):
                    columns[j+1].append(self.OR(self.AND(a, b), self.AND(p, c)))
            result.append(col[0] if col else 0)
        return result

    def lut(self, x, words, width):
        """Shared reduced multiplexer trees, address bit 0 tested last."""
        assert len(words) == 1 << len(x)
        out = []
        for j in range(width):
            a = [(v >> j) & 1 for v in words]
            for s in x:
                a = [self.mux(s, lo, hi) for lo, hi in zip(a[::2], a[1::2])]
            out.append(a[0])
        return out

    def rom(self, x, data, width, low):
        """Decode high address once. Share identical low-address functions."""
        n = 1 << low
        assert len(data) == 1 << len(x)

        @lru_cache(None)
        def decode(start, stop, value):
            if stop == start:
                return 1
            if stop == start + 1:
                return x[start] ^ (1 - value)
            mid = (start + stop) // 2
            return self.AND(decode(start, mid, value % (1 << (mid-start))),
                            decode(mid, stop, value >> (mid-start)))

        @lru_cache(None)
        def fn(mask, k):
            if not mask:
                return 0
            if mask == (1 << (1 << k)) - 1:
                return 1
            if mask & 1:
                return fn(mask ^ ((1 << (1 << k))-1), k) ^ 1
            half = 1 << (k-1)
            return self.mux(x[k-1], fn(mask % (1 << half), k-1), fn(mask >> half, k-1))

        out = []
        for j in range(width):
            groups = {}
            for a in range(0, len(data), n):
                mask = sum(((v >> j) & 1) << i for i, v in enumerate(data[a:a+n]))
                if mask:
                    groups.setdefault(mask, []).append(decode(low, len(x), a >> low))
            out.append(self.any(self.AND(fn(mask, low), self.any(g)) for mask, g in groups.items()))
        return out

    def live(self, outputs):
        used = {v >> 1 for v in outputs}
        for i in range(len(self.nodes)-1, self.n, -1):
            if i in used:
                used.update(v >> 1 for v in self.nodes[i])
        return sorted(i for i in used if i > self.n)

    def measure(self, outputs):
        return len(self.live(outputs)), max(self.depth[v >> 1] for v in outputs)

    def binary(self, outputs):
        """Serialize reachable nodes in topological order, no latches."""
        live = self.live(outputs)
        last = self.n + len(live)
        mapping = {v: i for i, v in enumerate(live, self.n + 1)}

        def remap(v):
            return 2 * mapping.get(v >> 1, v >> 1) + (v & 1)

        data = bytearray(f"aig {last} {self.n} 0 {len(outputs)} {len(live)}\n", "ascii")
        for v in outputs:
            data.extend(f"{remap(v)}\n".encode("ascii"))
        for i in live:
            a, b = sorted(map(remap, self.nodes[i]))
            for value in (2 * mapping[i] - b, b - a):
                while value >= 128:
                    data.append(128 | (value & 127))
                    value >>= 7
                data.append(value)
        return bytes(data)


def verify(data, lines):
    """Re-read the serialized circuit and simulate all assignments bit-parallel."""
    import io
    stream = io.BytesIO(data)
    tag, *counts = stream.readline().split()
    last, n, latch, m, count = map(int, counts)
    if (tag != b"aig" or latch or last != n + count or m != len(lines)
            or n != len(lines[0]).bit_length()-1 or 1 << n != len(lines[0])):
        raise ValueError("AIG header does not match the truth table")
    output = [int(stream.readline()) for _ in range(m)]
    mask = (1 << (1 << n)) - 1
    levels = [0] * (n + 1)
    vals = [0] + [(mask // (1 + (1 << (1 << i)))) << (1 << i) for i in range(n)]

    def val(v):
        return vals[v >> 1] ^ (mask if v & 1 else 0)

    def delta():
        k = result = 0
        while True:
            b = stream.read(1)[0]
            result |= (b & 127) << k
            if b < 128:
                return result
            k += 7

    for j in range(n+1, last+1):
        b = 2*j - delta()
        a = b - delta()
        if not 0 <= a < b < 2*j:
            raise ValueError("invalid AND inputs")
        levels.append(1 + max(levels[a >> 1], levels[b >> 1]))
        vals.append(val(a) & val(b))
    if stream.read() or any(v < 0 or v >> 1 > last for v in output):
        raise ValueError("unexpected AIG payload or output literal")
    diff = 0
    for v, line in zip(output, lines):
        diff |= val(v) ^ int(line, 2)
    if diff:
        raise ValueError(f"{diff.bit_count()} bad rows, first at {(diff & -diff).bit_length()-1}")
    return count, max(levels[v >> 1] for v in output)
