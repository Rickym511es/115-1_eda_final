"""Produce per-depth AIGs strictly from the truth-study seed of each benchmark."""
import argparse
import csv
from hashlib import sha256
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from truth_study.initial import BENCHES, CACHE, TABLES
from truth_study.logic import verify
from truth_study.rewrite import (
    accelerate, balance, decode, factor, merge, pack_muxes, recode, split_outputs,
)


def seed(bench, lines):
    """Use the minimum-AND seed, breaking ties by depth then filename."""
    files = sorted(CACHE.glob(f"{bench}_*.aig"))
    if not files:
        raise FileNotFoundError(f"missing truth-study seed for {bench}")
    return min(files, key=lambda path: verify(path.read_bytes(), lines))


def trials(root):
    """One recipe list, with no circuit-specific options or truth-table remapping."""
    yield "seed", root
    base = merge(root)
    yield "merge", base
    for width in (4, 8):
        yield f"factor{width}", factor(base, width)
    for limit, shared in ((1, False), (2, False), (4, True)):
        yield f"balance{limit}", balance(base, limit, shared)
    fast = pack_muxes(base, "fast")
    yield "mux_decode", fast
    yield "mux_swap", pack_muxes(base, "swap")
    for span, margin in ((3, 0), (4, 0), (5, 1), (6, 2)):
        yield f"lookahead{span}_{margin}", accelerate(base, span, margin)
    yield "balance_lookahead", accelerate(balance(base, 1), 5, 0)
    stage = accelerate(fast, 6, 2)
    yield "decode_lookahead", stage
    yield "double_lookahead", accelerate(stage, 6, 2)
    for k in (3, 4, 6, 8):
        yield f"shared_cut{k}", split_outputs(base, k)
    for k in (2, 3, 4, 5, 7, 10, 12):
        yield f"critical_cut{k}", split_outputs(base, k, top_only=True)
    for pins in (2, 3):
        for k in (3, 5, 9, 11):
            yield f"critical_cut{k}x{pins}", split_outputs(base, k, top_only=True, pins=pins)
    for low, high in ((2, 2), (4, 4), (2, 4)):
        yield f"davio{low}_{high}", recode(base, low, high)


def explore(root):
    # A/L always measured on the reachable DAG. Keep the cheapest graph per level.
    best = {}

    def offer(label, net):
        graph, outputs = net
        a, l = graph.measure(outputs)
        if l not in best or a < best[l][0]:
            best[l] = a, label, graph.binary(outputs)

    for name, candidate in trials(root):
        offer(name, candidate)
    # Recover common logic on promising results. All cases use the same criteria.
    shallow = min(best)
    small = min(best, key=lambda l: (best[l][0], l))
    for level in sorted({shallow, small, *front_levels(best)}):
        _, label, data = best[level]
        net = merge(decode(data))
        offer(label + "+merge", net)
        factored = factor(net, 6)
        offer(label + "+factor", factored)
        offer(label + "+balance", balance(net, 1))
        if level == small:
            for i in range(2, 5):
                factored = factor(factored, 6)
                offer(f"{label}+factor{i}", factored)
                offer(f"{label}+factor{i}+balance", balance(factored, 1))
    return best


def front_levels(best):
    front = []
    minimum = float("inf")
    for level, (area, _, _) in sorted(best.items()):
        if area < minimum:
            minimum = area
            front.append(level)
    return front


def choose(best, target=6):
    """Keep the whole front. Fill thin fronts with close alternatives for later search."""
    front = front_levels(best)
    keep = set(front)
    extras = set(best) - keep
    while extras and len(keep) < target:
        def cost(l):
            area = best[l][0]
            ref = min(best[d][0] for d in front if d <= l)
            return area/ref, l
        pick = min(extras, key=cost)
        keep.add(pick)
        extras.remove(pick)
    return sorted(keep)


def build(bench, out):
    lines = (TABLES / f"{bench}.truth").read_bytes().split()
    parent = seed(bench, lines)
    data = parent.read_bytes()
    best = explore(decode(data))
    front = front_levels(best)
    chosen = choose(best)
    if len(chosen) < 6:
        raise ValueError(f"{bench}: fewer than six verified depth choices available")
    print(bench, parent.name, "L:A", " ".join(
        f"{l}:{best[l][0]}" + ("*" if l in front else "") for l in chosen), flush=True)
    rows = []
    folder = out / bench
    folder.mkdir()
    for l in chosen:
        area, recipe, raw = best[l]
        path = folder / f"{bench}_L{l}_A{area}.aig"
        path.write_bytes(raw)
        if verify(path.read_bytes(), lines) != (area, l):
            raise ValueError(f"wrong metrics for {path}")
        rows.append(dict(bench=bench, L=l, A=area, pareto=int(l in front), recipe=recipe,
                         seed=parent.name, seed_sha256=sha256(data).hexdigest(),
                         rows=len(lines[0]), bad_rows=0, aig=path.relative_to(out).as_posix(),
                         sha256=sha256(raw).hexdigest()))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new directory for the verified starts")
    parser.add_argument("--bench", nargs="+", choices=BENCHES, default=BENCHES)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    rows = [r for bench in dict.fromkeys(args.bench) for r in build(bench, args.out)]
    with (args.out / "manifest.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} verified AIGs, {sum(r['pareto'] for r in rows)} on local fronts")


if __name__ == "__main__":
    main()
