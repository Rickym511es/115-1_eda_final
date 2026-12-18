"""Exact gate constructions for truth-table structure screening."""
import functools
import itertools
from collections import Counter, defaultdict

from arithmetic_roots import AdderTree


class Gates(AdderTree):
    def mux(self, s, lo, hi):
        if lo == hi:
            return lo
        if lo == hi ^ 1:
            return self.xor(s, lo)
        return self.either(self.both(s ^ 1, lo), self.both(s, hi))

    def union(self, terms):
        if not terms:
            return 0
        while len(terms) > 1:
            terms = [self.either(x, y) for x, y in zip(terms[::2], terms[1::2])] + (terms[-1:] if len(terms) % 2 else [])
        return terms[0]

    def plus(self, a, b):
        carry = 0
        out = []
        for x, y in zip(a,b):
            p = self.xor(x,y)
            out.append(self.xor(p,carry))
            carry = self.either(self.both(x,y),self.both(p,carry))
        return out

    def less(self, a, b):
        result = 0
        for x, y in zip(a, b):
            # The highest differing bit determines the comparison.
            if x != y:
                result = self.mux(self.xor(x,y), result, y)
        return result

    def rom(self, address, words, width, chunk):
        """Joint output lookup. None entries are unreachable and are filled per subtable."""
        vectors = [[None if w is None else (w >> j) & 1 for w in words] for j in range(width)]
        pos = 0
        sizes = itertools.repeat(chunk) if isinstance(chunk,int) else iter(chunk)
        while pos < len(address):
            pins = address[pos:pos+next(sizes)]
            m = 1 << len(pins)
            @functools.lru_cache(None)
            def selector(mask):
                stack = [(mask >> i) & 1 for i in range(m)]
                for pin in pins:
                    stack = [self.mux(pin, x, y) for x, y in zip(stack[::2], stack[1::2])]
                return stack[0]

            @functools.lru_cache(None)
            def logic(children):
                known = [x for x in children if x is not None]
                if not known:
                    return None
                default = Counter(known).most_common(1)[0][0]
                values = [default if x is None else x for x in children]
                if len(set(values)) == 1:
                    return default
                if m == 2:
                    return self.mux(pins[0], *values)
                # Complementary cofactors use the same circuit followed by an inverter.
                phase = values[0] & 1
                groups = defaultdict(int)
                for i, x in enumerate(values):
                    groups[x ^ phase] |= 1 << i
                terms = [self.both(selector(mask), x) for x, mask in groups.items() if x]
                return self.union(sorted(terms)) ^ phase

            vectors = [[logic(tuple(vec[i:i+m])) for i in range(0,len(vec),m)] for vec in vectors]
            pos += len(pins)
        return [vec[0] if vec[0] is not None else 0 for vec in vectors]


def rot(v,s,n):
    s %= n
    return ((v << s) & ((1 << n)-1)) | (v >> (n-s))


def rotate_word(bits, count):
    count %= len(bits)
    return bits[-count:] + bits[:-count] if count else bits


def canonical_rom(g, values, step, chunk):
    n = len(g.inputs)
    indices = list(range(0,n,step))
    table = [None] * len(values)
    for x, y in enumerate(values):
        k = min(indices, key=lambda i:rot(x,i,n))
        table[rot(x,k,n)] = rot(y,k,n)
    tag_bits = (len(indices)-1).bit_length()
    leaves = [(rotate_word(g.inputs,k), [(j>>i)&1 for i in range(tag_bits)]) for j,k in enumerate(indices)]
    while len(leaves)>1:
        nxt=[]
        for (a,ta),(b,tb) in zip(leaves[::2],leaves[1::2]):
            choose=g.less(b,a)
            nxt.append(([g.mux(choose,x,y) for x,y in zip(a,b)], [g.mux(choose,x,y) for x,y in zip(ta,tb)]))
        leaves=nxt+(leaves[-1:] if len(leaves)%2 else [])
    address, tag=leaves[0]
    out=g.rom(address,table,n,chunk)
    for i,s in enumerate(tag):
        shifted=rotate_word(out, -(step<<i))
        out=[g.mux(s,x,y) for x,y in zip(out,shifted)]
    return out


def offset_rom(g, values, nout, block, chunk):
    """Address the baseline per block, and an exact modular residual for each entry."""
    n=len(g.inputs)
    mask=(1<<nout)-1
    half=len(values)//2
    deltas=[x^y for x,y in zip(values[:half],values[half:])]
    low=values[:half]
    base=low[::1<<block]
    diff=[(y-base[i>>block])&mask for i,y in enumerate(low)]
    a=g.rom(g.inputs[block:-1],base,nout,chunk)
    d=g.rom(g.inputs[:-1],diff,nout,chunk)
    correction=g.rom(g.inputs[:-1],deltas,nout,chunk)
    return [g.xor(x,g.both(g.inputs[-1],e)) for x,e in zip(g.plus(a,d),correction)]


class Balanced(Gates):
    def less(self, a, b):
        groups=[(self.both(x ^ 1, y), self.either(x ^ 1, y)) for x,y in zip(a,b)]
        while len(groups)>1:
            nxt=[]
            for (g0,p0),(g1,p1) in zip(groups[::2],groups[1::2]):
                nxt.append((self.either(g1,self.both(p1,g0)),self.both(p0,p1)))
            groups=nxt+(groups[-1:] if len(groups)%2 else [])
        return groups[0][0]


def realize(g, vals, step, bits, chunk):
    n=len(g.inputs)
    shifts=list(range(0,n,step))
    assert all(vals[rot(x,step,n)]==rot(y,step,n) for x,y in enumerate(vals))
    reps=[None]*len(vals)
    for x,y in enumerate(vals):
        k=min(shifts,key=lambda s:rot(x,s,n)>>(n-bits))
        j=rot(x,k,n)
        assert reps[j] in (None,rot(y,k,n))
        reps[j]=rot(y,k,n)
    variants=[rotate_word(g.inputs,s) for s in shifts]
    grants=[[] for _ in shifts]
    for i,x in enumerate(variants):
        for j in range(i):
            win=g.less(x[-bits:],variants[j][-bits:])
            grants[i].append(win)
            grants[j].append(win^1)
    select=[g.union([v^1 for v in conds])^1 for conds in grants]
    def combine(choices):
        return [g.union([g.both(s,z) for s,z in zip(select,values)]) for values in zip(*choices)]
    address=combine(variants)
    canonical=g.rom(address,reps,n,chunk)
    return combine([rotate_word(canonical,-s) for s in shifts])


def partial_rotation(g,vals,shifts,bits,k):
    n=len(g.inputs)
    reps=[None]*len(vals)
    for x,y in enumerate(vals):
        s=min(shifts,key=lambda s:rot(x,s,n)>>(n-bits))
        addr=rot(x,s,n); z=rot(y,s,n)
        assert reps[addr] in (z,None)
        reps[addr]=z
    vx=[rotate_word(g.inputs,s) for s in shifts]
    if len(vx)==2:
        grant=g.less(vx[1][-bits:],vx[0][-bits:])
        addr=[g.mux(grant,a,b) for a,b in zip(*vx)]
        mid=g.rom(addr,reps,n,k)
        return [g.mux(grant,a,b) for a,b in zip(mid,rotate_word(mid,-shifts[1]))]
    grants=[[] for _ in vx]
    for i,x in enumerate(vx):
        for j in range(i):
            win=g.less(x[-bits:],vx[j][-bits:])
            grants[i].append(win);grants[j].append(win^1)
    select=[g.union([v^1 for v in conds])^1 for conds in grants]
    def combine(parts):
        return [g.union([g.both(s,x) for s,x in zip(select,col)]) for col in zip(*parts)]
    m=g.rom(combine(vx),reps,n,k)
    return combine([rotate_word(m,-s) for s in shifts])


def square_root(g, mode):
    bits=list(g.inputs)
    if len(bits)%2:
        bits.append(0)
    w=len(bits)//2
    q=[]; rem=[0]
    if mode=="threshold":
        def ge(k):
            out=1
            for i,b in enumerate(bits):
                out=g.both(b,out) if (k>>i)&1 else g.either(b,out)
            return out if k<1<<len(bits) else 0
        cmp=[ge(k*k) for k in range((1<<w)+1)]
        return [g.union([g.both(cmp[k],cmp[k+(1<<j)]^1) for k in range(1<<j,1<<w,2<<j)]) for j in range(w)]
    for j in range(w):
        count=j+3
        pair=bits[2*(w-j-1):2*(w-j)]
        if mode=="nonrestoring":
            sign=rem[-1]
            data=(pair+rem+[sign]*count)[:count]
            add=([1,1]+[g.xor(v,sign^1) for v in q]+[sign^1]*count)[:count]
            rem=g.plus(data,add)
            q=[rem[-1]^1]+q
        else:
            data=(pair+rem+[0]*count)[:count]
            trial=([1,0]+q+[0]*count)[:count]
            carry=1
            diff=[]
            for x,y in zip(data,trial):
                p=g.xor(x,y^1)
                diff.append(g.xor(p,carry))
                carry=g.either(g.both(x,y^1),g.both(p,carry))
            rem=[g.mux(carry,a,b) for a,b in zip(data[:j+2],diff[:j+2])]
            q=[carry]+q
    return q


def swappable(words, n):
    groups=[]
    for i in range(n):
        for group in groups:
            j=group[0]; mask=(1<<i)|(1<<j)
            if all(words[x]==words[x^mask] for x in range(len(words)) if x&(1<<i) and not x&(1<<j)):
                group.append(i)
                break
        else:
            groups.append([i])
    return groups


def count_rom(g, words, groups, width):
    ports=[]; desc=[]
    for group in groups:
        vals=[g.inputs[i] for i in group]
        size=len(group).bit_length()
        counts=vals if len(vals)==1 else g.compress([vals]+[[] for _ in range(size-1)])
        desc.append((sum(1<<i for i in group),len(ports)))
        ports.extend(counts)
    reduced=[None]*(1<<len(ports))
    for i,word in enumerate(words):
        addr=sum((mask&i).bit_count()<<s for mask,s in desc)
        assert reduced[addr] in (None,word)
        reduced[addr]=word
    return g.rom(ports,reduced,width,3)
