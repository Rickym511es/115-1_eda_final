#!/usr/bin/env python3
"""Final attempt (2026-12-12): does the structure screen help the flat-deep-end type
("shallow compressed, deep not": ex212, ex226, ex297) on training and validation circuits?

The screen was written on the test circuits (first in tmp/deep_area_probe_01, outside the
repository; its snapshot is structural_roots/v1, read by structural_inputs.py). The constructions
now live in tools/structural_networks.py, and the integrated runner (run_flow.py) uses
candidates() and compile_job(). This tool applies the same constructions, unchanged, to
training and validation circuits:
  grouped    ROM of the whole table with chunks of 1 or 3 address bits, or the offset ROM
             (blocks 1/3/5/7, chunks 1/3); the best by (gates, depth) before ABC, as
             rom_probe.py picks it (ex226)
  rotate     only if f(rot(x, s)) = rot(f(x), s) for a step s (exhaustive check): canonical ROM,
             chunks 1-4, best by (gates, depth) (rom_probe.py)
  parallel   same check: parallel orbit selection, best by (gates, depth) (rotation_depth.py, ex297)
  partial    same check: partial rotation sets, the area front by depth (short_rotation.py)
  count_rom  only if inputs are swappable in groups (survey.py)
  sqrt       only if f = isqrt (survey.py: nonrestoring, restoring, threshold)
  product    only if f matches a product or square template (arithmetic_roots.py)
Each candidate is compiled (read_blif; strash), CEC-checked against the truth table, then run
through &dc3 and checked again, as verify.py does; both versions are kept.

Screen v3 (2026-12-17, tools/screen_solver.py): extended_candidates() adds recursive Shannon,
unate and Davio splits, output dependency, DSD, ACD, generalized symmetry and near-symmetry with
exact correction, each switched on by name (--methods). candidates() itself is unchanged. Since
2026-12-18 the flow (run_flow.py, run_area_round.py) and this tool run shannon,davio by default;
--methods none / --screen-methods none gives the original screen exactly.

Rule fixed before the run:
  cases      the 15 training/validation circuits of the three flat-deep-end types:
             ex21x (211 213 214 215 218 219, val 216 217), ex206 ex207 (val ex227),
             ex295 ex296 ex298 ex299; no test circuit
  reference  the smallest AIG of any earlier run on the circuit: stage tables, online validation
             runs, eslim_long, deep_ops, deep_chain, deep_chain2, and the inputs
  helps      a verified candidate has fewer ANDs than the reference
  progress   the screen helps on at least 2 of the 15 circuits

Run inside WSL from the repository root:
  python3 area/area_v2/tools/structure_screen.py --out area/area_v2/data/redo/structure_screen -j 16
"""
import argparse
import csv
import glob
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
V2 = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(V2))
sys.path.insert(0, V2)
sys.path.insert(0, HERE)
import library as lib  # noqa: E402
from arithmetic_roots import AdderTree, matching_models  # noqa: E402
from structural_networks import (Balanced, canonical_rom, count_rom, offset_rom, partial_rotation,
                                 realize, rot, square_root, swappable)
import screen_solver  # noqa: E402
import tt  # noqa: E402

CASES = ["ex211", "ex213", "ex214", "ex215", "ex218", "ex219", "ex216", "ex217",
         "ex206", "ex207", "ex227", "ex295", "ex296", "ex298", "ex299"]
TYPE = {**{b: "ex212 type" for b in CASES[:8]}, "ex206": "ex226 type", "ex207": "ex226 type",
        "ex227": "ex226 type", **{b: "ex297 type" for b in CASES[11:]}}
FIELDS = ["bench", "set", "type", "kind", "config", "build_s", "pre_L", "pre_A", "L", "A", "cec",
          "dc3_L", "dc3_A", "dc3_cec", "compile_s", "ref_L", "ref_A"]


def table(bench):
    lines = open(os.path.join(REPO, "benchmarks/truth", bench + ".truth"), "rb").read().splitlines()
    words = [sum((v == 49) << i for i, v in enumerate(c)) for c in zip(*(r[::-1] for r in lines))]
    return lines, words, (len(words) - 1).bit_length(), len(lines)


def rotation_step(words, n, w):
    return next((s for s in range(1, n) if n % s == 0 and w == n
                 and all(words[rot(x, s, n)] == rot(y, s, n) for x, y in enumerate(words))), None)


def cost(g, out):
    return len(g.gates), max(g.depth[x >> 1] for x in out)


def candidates(bench):
    """(kind, config, gates, depth, blif text) of every construction the screen keeps."""
    lines, words, n, w = table(bench)
    keep = []

    def best_of(kind, configs, make):
        best = None
        for cfg in configs:
            g = Balanced(n)
            out = make(g, cfg)
            c = cost(g, out)
            if best is None or c < best[0]:
                best = (c, cfg, g, out)
        if best:
            keep.append((kind, best[1], best[2], best[3]))

    step = rotation_step(words, n, w)

    def grouped(g, cfg):
        mode, b, k = cfg
        return g.rom(g.inputs, words, w, k) if mode == "plain" else offset_rom(g, words, w, b, k)
    best_of("grouped", [("plain", 0, k) for k in (1, 3)]
            + [("offset", b, k) for b in (1, 3, 5, 7) for k in (1, 3)], grouped)
    if step:
        best_of("rotate", [k for k in (1, 2, 3, 4)], lambda g, k: canonical_rom(g, words, step, k))
        best_of("parallel", [(bits, f, r) for bits in sorted({4, 6, 8, 10, n}) if bits <= n
                             for f, r in ((3, 3), (3, 4), (4, 3), (4, 4))],
                lambda g, c: realize(g, words, step, c[0], (c[1],) + (c[2],) * n))
        points = []
        for count in (2, 3, 5, 7):
            if count * step > n:
                continue
            for bits in (1, 2, 4):
                g = Balanced(n)
                out = partial_rotation(g, words, list(range(0, step * count, step)), bits, 3)
                points.append((cost(g, out)[1], cost(g, out)[0], (count, bits), g, out))
        best = float("inf")
        for depth, area, cfg, g, out in sorted(points, key=lambda p: p[:3]):
            if area < best:
                best = area
                keep.append(("partial", cfg, g, out))
    groups = swappable(words, n)
    if any(len(x) > 1 for x in groups):
        g = Balanced(n)
        keep.append(("count_rom", "", g, count_rom(g, words, groups, w)))
    if w == (n + 1) // 2 and all(v == math.isqrt(i) for i, v in enumerate(words)):
        for mode in ("nonrestoring", "restoring", "threshold"):
            g = Balanced(n)
            keep.append(("sqrt", mode, g, square_root(g, mode)))
    for model in matching_models(lines):
        g = AdderTree(n)
        keep.append(("product", model, g, g.product(model)))
    out = []
    for kind, cfg, g, outputs in keep:
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "candidate.blif"
            g.write_blif(path, outputs)
            text = path.read_text()
        gates, depth = cost(g, outputs)
        out.append((kind, str(cfg), gates, depth, text))
    return out


def extended_candidates(bench, methods, seconds=60.0, cache=None, **options):
    """Screen v3 candidates, verified by simulation on every row: ([(kind, config, gates, depth,
    blif)], info). kind is "v3_<top method>", config the construction summary. Empty when no
    method is on. The screen depends only on the truth table: with `cache` (a directory), a
    second call for the same table and settings reads the stored result instead of rebuilding."""
    methods = frozenset(methods or ())
    if not methods:
        return [], {}
    path = os.path.join(REPO, "benchmarks/truth", bench + ".truth")
    digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
    cfg = screen_solver.Config(methods=methods, time_limit=seconds, **options)
    key = hashlib.sha256(repr((digest, cfg.key(), cfg.time_limit, cfg.emit)).encode()).hexdigest()[:16]
    stored = os.path.join(cache, f"{bench}_{key}.json") if cache else None
    if stored and os.path.exists(stored):
        data = json.load(open(stored))
        return [tuple(x) for x in data["candidates"]], data["info"]
    t0 = time.time()
    k, tables = tt.read_truth(path)
    solver, cands, emitted = screen_solver.solve_tables(tables, k, cfg)
    out = [(f"v3_{c.method}", f"{c.tag} src={c.src or '-'} used={'+'.join(sorted(c.used)) or 'base'}",
            c.area, c.depth, solver.g.blif(c.outs)) for c in emitted]
    info = {"bench": bench, "truth_sha256": digest, "methods": sorted(methods), "seconds": round(time.time() - t0, 2),
            "time_limit": seconds, "states": solver.states, "verified": len(cands), "emitted": len(out),
            "stats": solver.stats}
    if stored:
        os.makedirs(cache, exist_ok=True)
        json.dump({"candidates": out, "info": info}, open(stored, "w"))
    return out, info


def abc(script, work, timeout=900):
    try:
        r = subprocess.run([lib.ABC, "-s", "-q", script], cwd=work, text=True, capture_output=True,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        return "timeout"      # no "Networks are equivalent": the version is not kept
    return r.stdout + r.stderr


def verified(work, name):
    log = abc(f"&r {name}; &ps; read_truth -xf spec.truth; st; &get; &cec -t {name}", work)
    st = lib.stats_from_output(log)
    return (st[0], st[1], "ok" if "Networks are equivalent" in log else "FAIL") if st else ("", "", "FAIL")


def compile_job(bench, kind, cfg, blif, dest):
    """Compile one candidate, check it, run &dc3, check again; keep the verified AIGs."""
    t0 = time.time()
    with tempfile.TemporaryDirectory() as td:
        shutil.copyfile(os.path.join(REPO, "benchmarks/truth", bench + ".truth"),
                        os.path.join(td, "spec.truth"))
        open(os.path.join(td, "in.blif"), "w").write(blif)
        abc("read_blif in.blif; strash; &get; &w raw.aig", td)
        L, A, cec = verified(td, "raw.aig") if os.path.exists(os.path.join(td, "raw.aig")) else ("", "", "FAIL")
        dL = dA = ""
        dcec = "skip"
        if cec == "ok":
            abc("&r raw.aig; &dc3; &w dc3.aig", td)
            dL, dA, dcec = verified(td, "dc3.aig") if os.path.exists(os.path.join(td, "dc3.aig")) else ("", "", "FAIL")
        tag = f"{kind}_{cfg}".replace(" ", "").replace("(", "").replace(")", "").replace(",", "-").replace("'", "")
        os.makedirs(os.path.join(dest, bench), exist_ok=True)
        if cec == "ok":
            shutil.copyfile(os.path.join(td, "raw.aig"), os.path.join(dest, bench, f"{tag}_L{L}_A{A}.aig"))
        if dcec == "ok":
            shutil.copyfile(os.path.join(td, "dc3.aig"), os.path.join(dest, bench, f"{tag}_dc3_L{dL}_A{dA}.aig"))
    return L, A, cec, dL, dA, dcec, round(time.time() - t0, 1)


def reference(bench):
    """Smallest (A, L) of any earlier run on the circuit, and every input."""
    redo = os.path.join(V2, "data/redo")
    pts = []

    def rows(path):
        return list(csv.DictReader(open(path))) if os.path.exists(path) else []
    for s in ("S2", "S3", "S4"):
        pts += [(int(r["A"]), int(r["L"])) for r in rows(os.path.join(redo, "stages", s + ".csv"))
                if r["bench"] == bench and r["cec"] == "ok" and r["A"]]
    for s in ("snapshots", "val_snapshots"):
        for r in rows(os.path.join(redo, "stages", s + ".csv")):
            if r["bench"] == bench:
                pts += [(int(a), int(l)) for l, a in (p.split(":") for p in r["front"].split(";"))]
    for f in glob.glob(os.path.join(redo, "online", "val_v2", bench + "_*", "nodes.csv")):
        pts += [(int(r["A"]), int(r["L"])) for r in rows(f)]
    for study in ("eslim_long", "deep_ops", "deep_chain", "deep_chain2"):
        pts += [(int(r["A"]), int(r["L"])) for r in rows(os.path.join(redo, study, "results.csv"))
                if r["bench"] == bench and r.get("cec") in ("ok", "start") and r["A"]]
    for f in glob.glob(os.path.join(lib.roots_dir(bench), "*.aig")):
        st = lib.aig_stats(f)
        if st:
            pts.append((st[1], st[0]))
    return min(pts)


def reference_inputs(bench):
    """For a test circuit only its inputs: earlier test runs are not used as a reference."""
    pts = [(st[1], st[0]) for st in (lib.aig_stats(f) for f in
                                     glob.glob(os.path.join(lib.roots_dir(bench), "*.aig"))) if st]
    return min(pts)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--bench", nargs="+", default=CASES)
    ap.add_argument("-j", type=int, default=16)
    ap.add_argument("--measure-test", action="store_true",
                    help="apply the fixed screen to test circuits (measurement only; nothing is chosen)")
    ap.add_argument("--methods", default=",".join(sorted(screen_solver.DEFAULT_METHODS)),
                    help="screen v3 methods (default shannon,davio): none for the original screen, "
                         "all, or a comma list of " + ",".join(screen_solver.METHODS))
    ap.add_argument("--seconds", type=float, default=60.0, help="screen v3 time limit per circuit")
    args = ap.parse_args()
    methods = screen_solver.parse_methods(args.methods)
    if any(lib.split().get(b) == "test" for b in args.bench) and not args.measure_test:
        sys.exit("test circuits are screened only with --measure-test")
    os.makedirs(args.out, exist_ok=True)
    dest = os.path.join(args.out, "aig")
    split = lib.split()
    jobs, rows = [], []
    with ThreadPoolExecutor(args.j) as ex:
        for b in args.bench:
            t0 = time.time()
            cands = candidates(b)
            extra = extended_candidates(b, methods, args.seconds)[0]
            built = round(time.time() - t0, 1)
            ref = reference(b) if split[b] != "test" else reference_inputs(b)
            print(f"{b}: {len(cands)} + {len(extra)} candidates built in {built} s; reference {ref[0]}/{ref[1]}",
                  flush=True)
            for n, (kind, cfg, gates, depth, blif) in enumerate(cands + extra):
                name = cfg if n < len(cands) else str(n - len(cands))   # v3 summaries are not file names
                row = {"bench": b, "set": split[b], "type": TYPE.get(b, ""), "kind": kind, "config": cfg,
                       "build_s": built, "pre_L": depth, "pre_A": gates, "ref_L": ref[1], "ref_A": ref[0]}
                jobs.append((ex.submit(compile_job, b, kind, name, blif, dest), row))
        for fut, row in [(f, r) for f, r in jobs]:
            L, A, cec, dL, dA, dcec, sec = fut.result()
            row.update(L=L, A=A, cec=cec, dc3_L=dL, dc3_A=dA, dc3_cec=dcec, compile_s=sec)
            rows.append(row)
            print(f"  {row['bench']} {row['kind']} {row['config']}: {A}/{L} ({cec}), dc3 {dA}/{dL} ({dcec}), "
                  f"reference {row['ref_A']}/{row['ref_L']}", flush=True)
    with open(os.path.join(args.out, "results.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    report(rows)


def report(rows):
    print("\n== smallest verified candidate per circuit against the reference (A/L)")
    helped = 0
    for b in dict.fromkeys(r["bench"] for r in rows):
        mine = [r for r in rows if r["bench"] == b]
        ref = (int(mine[0]["ref_A"]), int(mine[0]["ref_L"]))
        cand = [(int(r["A"]), int(r["L"]), r["kind"]) for r in mine if r["cec"] == "ok"]
        cand += [(int(r["dc3_A"]), int(r["dc3_L"]), r["kind"] + "+dc3") for r in mine if r["dc3_cec"] == "ok"]
        best = min(cand) if cand else None
        ok = best is not None and best[0] < ref[0]
        helped += ok
        print(f"{b} {mine[0]['set']:10s} {mine[0]['type']:10s} reference {ref[0]:>6d}/{ref[1]:<3d} "
              + (f"screen {best[0]:>6d}/{best[1]:<3d} {best[2]:16s} {100 * (best[0] / ref[0] - 1):+6.1f}%"
                 if best else "screen none") + ("  HELPS" if ok else ""))
    print(f"helps on {helped} of {len({r['bench'] for r in rows})} circuits; "
          f"progress (rule: at least 2): {'yes' if helped >= 2 else 'no'}")


if __name__ == "__main__":
    main()
