"""Deterministic, benchmark-independent rewrites on combinational binary AIGs."""
from collections import Counter
from heapq import heapify, heappop, heappush
from io import BytesIO

from .logic import AIG


def decode(data):
    """Read the symbol-free combinational format emitted by logic.AIG.binary."""
    src = BytesIO(data)
    tag, m, n, latches, count, size = src.readline().split()
    if tag != b"aig" or int(latches) or int(m) != int(n) + int(size):
        raise ValueError("expected combinational AIG")
    g = AIG(int(n))
    out = [int(src.readline()) for _ in range(int(count))]

    def delta():
        z = shift = 0
        while True:
            b = src.read(1)[0]
            z |= (b & 127) << shift
            if b < 128:
                return z
            shift += 7

    for i in range(g.n+1, int(m)+1):
        b = 2*i - delta()
        a = b - delta()
        if not 0 < a < b < 2*i or g.AND(a, b) != 2*i:
            raise ValueError("expected a structurally hashed seed")
    if src.read() or any(not 0 <= v < 2*len(g.nodes) for v in out):
        raise ValueError("invalid AIG or unexpected trailing data")
    return g, out


def rebuild(net, rule):
    """Visit each AND in topological order, retaining only reachable nodes on export."""
    old, out = net
    g = AIG(old.n)
    mapped = [0] + g.x

    def get(v):
        return mapped[v >> 1] ^ (v & 1)

    for i in range(old.n+1, len(old.nodes)):
        mapped.append(rule(g, get, i))
    return g, [get(v) for v in out]


def compact(net):
    g, out = net
    return decode(g.binary(out))


def fanouts(net):
    g, out = net
    refs = Counter(v >> 1 for v in out)
    refs.update(v >> 1 for node in g.nodes[g.n+1:] for v in node)
    return refs


def xor_pair(g, i):
    """Recognize ~(a & b) & ~(~a & ~b), allowing complemented a or b."""
    a, b = g.nodes[i]
    if a & b & 1 and min(a, b) >> 1 > g.n:
        x, y = g.nodes[a >> 1]
        u, v = g.nodes[b >> 1]
        if x ^ u == 1 and y ^ v == 1:
            return x, y
    return None


def balance(net, limit, share=False):
    """Reassociate AND and parity trees. Limit controls expansion across shared nodes."""
    old, _ = net
    refs = fanouts(net)
    parity = {i: pair for i in range(old.n+1, len(old.nodes))
              if (pair := xor_pair(old, i))}

    def rule(g, get, i):
        xor = i in parity
        op = g.XOR if xor else g.AND
        todo = list(parity[i] if xor else old.nodes[i])
        args = []
        sign = 0
        while todo:
            v = todo.pop()
            k = v >> 1
            if k > old.n and len(todo)+len(args) < 48:
                if xor and k in parity and refs[k] <= 2*limit:
                    sign ^= v & 1
                    todo.extend(parity[k])
                    continue
                if not xor and not v & 1 and refs[k] <= limit:
                    todo.extend(old.nodes[k])
                    continue
            args.append(get(v))
        if len(args) == 2:
            return op(*args) ^ sign
        heap = [(g.depth[v >> 1], v) for v in args]
        heapify(heap)
        while len(heap) > 1:
            _, a = heappop(heap)
            # Reuse an already computed pair if this saves an AND.
            if share:
                for j, (_, b) in enumerate(heap[:8]):
                    if (min(a, b), max(a, b)) in g.cache:
                        heap[j] = (-1, b)
                        heapify(heap)
                        break
            _, b = heappop(heap)
            z = op(a, b)
            heappush(heap, (g.depth[z >> 1], z))
        return heap[0][1] ^ sign

    return compact(rebuild(net, rule))


def slack(net):
    """Maximum additional levels at a node without changing the output depth."""
    g, out = net
    top = max(g.depth[v >> 1] for v in out)
    req = [top] * len(g.nodes)
    for i in range(len(g.nodes)-1, g.n, -1):
        for a in g.nodes[i]:
            req[a >> 1] = min(req[a >> 1], req[i]-1)
    return [t-d for t, d in zip(req, g.depth)]


def accelerate(net, span, margin):
    """Split a late internal signal and compute both residual branches in parallel."""
    old, _ = net
    room = slack(net)

    def rule(g, get, i):
        a, b = old.nodes[i]
        best = g.AND(get(a), get(b))
        if room[i] > margin or old.depth[i] < 4:
            return best
        path = 2*i
        for step in range(1, span+1):
            u, v = old.nodes[path >> 1]
            path = max((u, v), key=lambda t: g.depth[get(t) >> 1])
            pivot = path >> 1
            if pivot <= old.n:
                break
            if step < 3:
                continue
            # Only nodes downstream of the pivot need new logic.
            memo = {pivot: (0, 1)}

            def cof(t):
                j, inv = t >> 1, t & 1
                if j not in memo:
                    if old.depth[j] <= old.depth[pivot]:
                        return get(t), get(t)
                    x, y = old.nodes[j]
                    x0, x1 = cof(x)
                    y0, y1 = cof(y)
                    memo[j] = g.AND(x0, y0), g.AND(x1, y1)
                lo, hi = memo[j]
                return lo ^ inv, hi ^ inv

            lo, hi = cof(2*i)
            s = get(2*pivot)
            alt = g.mux(s, lo, hi)
            if g.depth[alt >> 1] < g.depth[best >> 1]:
                best = alt
        return best

    return compact(rebuild(net, rule))


def merge(net):
    """Replace functionally equal or opposite internal signals with a shallower one."""
    old, outputs = net
    mask = (1 << (1 << old.n))-1
    vals = [0] + [(mask // (1+(1 << (1 << i)))) << (1 << i) for i in range(old.n)]
    g = AIG(old.n)
    mapped = [0] + g.x + [None]*(len(old.nodes)-old.n-1)
    table = {v: mapped[j] for j, v in enumerate(vals)}
    vals += [None] * (len(old.nodes)-len(vals))

    def get(v):
        return mapped[v >> 1] ^ (v & 1)

    def truth(v):
        z = vals[v >> 1]
        return z ^ mask if v & 1 else z

    for i in sorted(range(old.n+1, len(old.nodes)), key=old.depth.__getitem__):
        a, b = old.nodes[i]
        vals[i] = value = truth(a) & truth(b)
        inv = value & 1
        key = value ^ mask if inv else value
        if key not in table:
            table[key] = g.AND(get(a), get(b)) ^ inv
        mapped[i] = table[key] ^ inv
    return compact((g, [get(v) for v in outputs]))


def muxes(g):
    """Map positive node index to (select literal, low branch, high branch)."""
    found = {}
    for i in range(g.n+1, len(g.nodes)):
        a, b = g.nodes[i]
        if not (a & b & 1) or min(a, b) >> 1 <= g.n or xor_pair(g, i):
            continue
        left, right = g.nodes[a >> 1], g.nodes[b >> 1]
        for j, s in enumerate(left):
            if (s ^ 1) in right:
                lo = right[1-right.index(s ^ 1)] ^ 1
                hi = left[1-j] ^ 1
                if s & 1:
                    lo, hi = hi, lo
                found[i] = (s & ~1, lo, hi)
                break
    return found


def pack_muxes(net, mode):
    """Implement two adjacent mux stages with a shared 2-to-4 decoder or swap them."""
    old, _ = net
    mux = muxes(old)

    def rule(g, get, i):
        a, b = old.nodes[i]
        base = g.AND(get(a), get(b))
        if i not in mux:
            return base
        s, x, y = mux[i]
        left, right = mux.get(x >> 1), mux.get(y >> 1)
        if not left or not right or left[0] != right[0]:
            return base
        t = get(left[0])
        s = get(s)
        u, v = (get(z) ^ (x & 1) for z in left[1:])
        w, z = (get(k) ^ (y & 1) for k in right[1:])
        if mode == "swap":
            return g.mux(t, g.mux(s, u, w), g.mux(s, v, z))
        terms = [g.AND(d, g.AND(s ^ (j < 2), t ^ (1-j%2)))
                 for j, d in enumerate((u, v, w, z))]
        fast = g.any(terms)
        return fast if g.depth[fast >> 1] < g.depth[base >> 1] else base

    return compact(rebuild(net, rule))


def factor(net, width):
    """Rebuild local associative cones, preferring shared pairs over short paths."""
    old, _ = net
    refs = fanouts(net)
    groups = {}
    freq = Counter()
    from itertools import combinations
    for i in range(old.n+1, len(old.nodes)):
        a, b = old.nodes[i]
        leaves = []
        for v in (a, b):
            k = v >> 1
            if not v & 1 and k in groups and refs[k] <= 2 and len(groups[k]) < width:
                leaves.extend(groups[k])
            else:
                leaves.append(v)
        group = tuple(sorted(set(leaves)))
        groups[i] = group
        freq.update(combinations(group, 2))

    def rule(g, get, i):
        terms = list(groups[i])
        while len(terms) > 2:
            pair = max(combinations(terms, 2), key=lambda p: freq[p])
            if freq[pair] < 2:
                break
            for v in pair:
                terms.remove(v)
            yield g.AND(*(get(v) for v in pair))
        yield from map(get, terms)

    def build(g, get, i):
        xs = list(rule(g, get, i))
        while len(xs) > 1:
            xs.sort(key=lambda a: g.depth[a >> 1], reverse=True)
            xs.append(g.AND(xs.pop(), xs.pop()))
        return xs[0]

    return compact(rebuild(net, build))


def recode(net, lower, upper):
    """Try a positive Davio cover for muxes in one band of logic levels."""
    old, _ = net
    mux = muxes(old)

    def rule(g, get, i):
        if i in mux and lower <= old.depth[i] <= upper:
            s, a, b = map(get, mux[i])
            return g.XOR(a, g.AND(s, g.XOR(a, b)))
        a, b = old.nodes[i]
        return g.AND(get(a), get(b))

    return compact(rebuild(net, rule))


def split_outputs(net, levels, top_only=False, pins=1):
    """Lift a shared, late control to a local cone root by Shannon expansion."""
    old, out = net
    refs = fanouts(net)
    g = AIG(old.n)
    cache = {}
    target = max(out, key=lambda v: old.depth[v >> 1])

    def branch(v, pivot, bit):
        k, sign = v >> 1, v & 1
        if k == pivot:
            return bit ^ sign
        if k <= old.n:
            return v
        if old.depth[k] <= old.depth[pivot]:
            pivot = bit = 0
        key = k, pivot, bit
        if key not in cache:
            a, b = old.nodes[k]
            cache[key] = g.AND(branch(a, pivot, bit), branch(b, pivot, bit))
        return cache[key] ^ sign

    def split(v):
        if top_only and v != target:
            return branch(v, 0, 0)
        top = old.depth[v >> 1]
        floor = max(1, top-levels)
        if top <= floor:
            return branch(v, 0, 0)
        cone = Counter()
        todo = [v]
        while todo:
            k = todo.pop() >> 1
            if old.depth[k] < floor:
                continue
            cone[k] += 1
            if cone[k] == 1:
                todo.extend(old.nodes[k])
        candidates = [k for k in cone if old.depth[k] == floor] if top_only else [
            k for k in cone if cone[k] > 1]
        if not candidates:
            return branch(v, 0, 0)
        pivot = max(candidates, key=lambda k: (cone[k], refs[k], -old.depth[k]))
        if pins > 1:
            # Cut on independent, same-level signals. Rebuild only their fanout
            # paths in this output cone, preserving the rest of the DAG.
            cuts = sorted(candidates, key=lambda k: (-cone[k], -refs[k], k))[:pins]
            if len(cuts) < pins:
                return branch(v, 0, 0)
            values = []
            for word in range(1 << pins):
                partial = {p: (word >> i) & 1 for i, p in enumerate(cuts)}

                def evaluate(t):
                    k, inv = t >> 1, t & 1
                    if k not in partial:
                        if old.depth[k] <= floor:
                            return branch(t, 0, 0)
                        a, b = old.nodes[k]
                        partial[k] = g.AND(evaluate(a), evaluate(b))
                    return partial[k] ^ inv

                values.append(evaluate(v))
            for p in cuts:
                s = branch(2*p, 0, 0)
                values = [g.mux(s, a, b) for a, b in zip(values[::2], values[1::2])]
            return values[0]
        return g.mux(branch(2*pivot, 0, 0), branch(v, pivot, 0), branch(v, pivot, 1))

    return compact((g, [split(v) for v in out]))
