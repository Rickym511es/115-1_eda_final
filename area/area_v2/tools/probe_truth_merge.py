"""Merge equal or complemented Boolean functions in a combinational binary AIGER.

Use full PI truth tables for this small-input experiment. Process shallower nodes
first, retain one exact representative per function up to inversion, then remove
unreachable nodes. Check each changed output network with ABC against its .truth.
"""
import argparse
import csv
import os
from pathlib import Path
import resource
import shutil
import tempfile
import time

from probe_truth_sharing import GIVEN, TRUTH, header, run


def read_varint(stream):
    value = shift = 0
    while True:
        byte = stream.read(1)[0]
        value |= (byte & 127) << shift
        if byte < 128:
            return value
        shift += 7


def varint(value):
    result = bytearray()
    while value >= 128:
        result.append((value & 127) | 128)
        value >>= 7
    result.append(value)
    return result


def merge(src, dst):
    n, m, area = header(src)
    if n > 16:
        raise ValueError("This full truth-table probe is limited to 16 PIs.")
    edges = [(0, 0)] * (n + 1)
    depths = [0] * (n + 1)
    with src.open("rb") as f:
        fields = f.readline().split()
        assert int(fields[1]) == n + area and not any(int(x) for x in fields[6:])
        outputs = [int(f.readline()) for _ in range(m)]
        for ident in range(n + 1, n + area + 1):
            p = 2 * ident - read_varint(f)
            q = p - read_varint(f)
            edges.append((p, q))
            depths.append(1 + max(depths[p >> 1], depths[q >> 1]))

    full = (1 << (1 << n)) - 1
    # The truth table of representative literal 2*i is stored with its actual phase.
    # The lookup key always has zero in its least significant bit.
    patterns = [0] + [(full // ((1 << (1 << j)) + 1)) << (1 << j) for j in range(n)]
    reps = {v: i * 2 for i, v in enumerate(patterns)}
    remap = [2*i for i in range(n+1)] + [0]*area
    gates = [(0, 0)] * (n+1)
    def translate(lit):
        return remap[lit >> 1] ^ (lit & 1)
    def truth(lit):
        bits = patterns[lit >> 1]
        return full ^ bits if lit & 1 else bits
    for i in sorted(range(n + 1, len(edges)), key=depths.__getitem__):
        p, q = map(translate, edges[i])
        value = truth(p) & truth(q)
        phase = value & 1
        canonical = full ^ value if phase else value
        if canonical not in reps:
            reps[canonical] = 2 * len(gates) ^ phase
            gates.append((p, q))
            patterns.append(value)
        remap[i] = reps[canonical] ^ phase
    outputs = list(map(translate, outputs))
    live = {lit >> 1 for lit in outputs}
    for i in range(len(gates)-1, n, -1):
        if i in live:
            live.update(lit >> 1 for lit in gates[i])
    compact = {i:i for i in range(n+1)}
    kept = sorted(i for i in live if i > n)
    compact.update({old:new for new,old in enumerate(kept, n+1)})
    def pack(lit):
        return 2*compact[lit >> 1] + (lit & 1)
    levels = [0] * (n+1)
    with dst.open("wb") as f:
        f.write(f"aig {n+len(kept)} {n} 0 {m} {len(kept)}\n".encode())
        for lit in outputs:
            f.write(f"{pack(lit)}\n".encode())
        for i in kept:
            p, q = sorted(map(pack, gates[i]), reverse=True)
            levels.append(1+max(levels[p >> 1], levels[q >> 1]))
            f.write(varint(2*compact[i]-p) + varint(p-q))
    return len(kept), max(levels[pack(lit) >> 1] for lit in outputs)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--abc", default="/opt/abc-ff1075f9/abc")
    args = p.parse_args()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    os.nice(19)
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    with (args.out / "results.csv").open("w", newline="") as f, tempfile.TemporaryDirectory(dir=args.out) as tmp:
        report = csv.writer(f)
        report.writerow(["bench","start","start_A","start_L","A","L","merge_seconds","cec","file"])
        for folder in sorted(GIVEN.glob("ex*")):
            if not folder.is_dir():
                continue
            src = min(folder.glob("*.aig"), key=lambda p:(header(p)[2], int(p.stem.split("_")[-1]), p.name))
            area, depth = header(src)[2], int(src.stem.split("_")[-1])
            dst = Path(tmp) / "merged.aig"
            t0 = time.monotonic()
            after, level = merge(src, dst)
            elapsed = round(time.monotonic()-t0, 3)
            shutil.copyfile(TRUTH/(folder.name+".truth"), Path(tmp)/"spec.truth")
            log, status, _ = run(args.abc, "read_truth -xf spec.truth; strash; &get; &cec -t merged.aig", tmp, 10)
            cec = "pass" if status == "ok" and "Networks are equivalent" in log else "unverified"
            saved = ""
            if cec == "pass" and (after < area or level < depth):
                saved = f"{folder.name}_merged_L{level}_A{after}.aig"
                shutil.copyfile(dst, args.out/saved)
            report.writerow([folder.name,src.name,area,depth,after,level,elapsed,cec,saved])
            f.flush()
            print(folder.name, area, depth, after, level, cec, flush=True)


if __name__ == "__main__":
    main()
