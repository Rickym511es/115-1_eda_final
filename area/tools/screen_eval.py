#!/usr/bin/env python3
"""Screen-level evaluation of screen v3 against the original screen (worklist Step 10).

For every circuit and configuration this measures what the screen adds before any Area search:
  I   the original inputs: the teammates' Pareto AIGs (out/<category>/<bench>/pareto) for the 15
      test circuits, or area/data/github_in / data/pipeline/roots when that local data exists;
      for other circuits, proxy inputs from fixed ABC recipes on the truth table (labelled proxy)
  S   the screen AIGs that pass CEC (strash, CEC, &dc3, CEC; both versions judged separately),
      are not the same AIG as an earlier start (lib.aig_hash) and are not dominated by an input
      (L_in <= L and A_in <= A), exactly the rule of run_flow.structural_starts
L0 and A0 come from I (the shallowest input and its smallest area) and stay fixed across
configurations. Q is lib.quality with alpha = 1.
  screen gain  Q(I u S) - Q(I), "output" counts every point (shallower ones at L0, as
               lib.quality does), "archive" only points with L >= L0
  net gain     screen gain of a configuration minus that of the original screen ("off")
The Area search itself (online.py v2b) needs the local kNN pool and split, so its gain is not
measured here.

Configurations: off (the original screen only); every other configuration is the original screen
plus screen v3 with the named methods, e.g. "shannon", "shannon+davio", "all" (= shannon+davio+legacy_sub).

  python area/tools/screen_eval.py --out area/data/screen_eval/dev \
      --bench ex265 ex275 --configs off base shannon shannon+davio all -j 4 --seconds 60
"""
import argparse
import csv
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
import json
import math
import multiprocessing
import os
from pathlib import Path
import platform
import shutil
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
V2 = HERE.parent
ROOT = V2.parent
sys.path[:0] = [str(V2), str(HERE)]
import library as lib  # noqa: E402
import screen_solver  # noqa: E402
import structure_screen as legacy  # noqa: E402

TEST = {"small": ["ex275", "ex276", "ex277", "ex278", "ex212"],
        "medium": ["ex262", "ex281", "ex282", "ex246", "ex200"],
        "large": ["ex273", "ex293", "ex252", "ex226", "ex297"]}
CATEGORY = {b: c for c, bs in TEST.items() for b in bs}
# Known roles from structure_screen.py (the split file itself is local data, not in git).
KNOWN = {**{b: "train" for b in ("ex211", "ex213", "ex214", "ex215", "ex218", "ex219", "ex206", "ex207",
                                  "ex295", "ex296", "ex298", "ex299")},
         **{b: "validation" for b in ("ex216", "ex217", "ex227")}, **{b: "test" for b in CATEGORY}}
# Proxy inputs: each construction once (fast ones first, PROXY_SECONDS at most), then each
# post-process on its AIG. A construction that runs out of time is left out.
PROXY = {"bdd": "collapse; strash", "mux": "collapse; muxes; strash", "sopfx": "collapse; sop; fx; strash"}
POST = {"dc2": "dc2", "c2rs": "compress2rs", "dc2bal": "dc2; balance", "rs2": "resyn2"}
PROXY_SECONDS = 180


def role(bench):
    try:
        return lib.split().get(bench, "unlabelled")
    except OSError:
        return KNOWN.get(bench, "unlabelled (train/validation)")


def truth_path(bench):
    return ROOT / "benchmarks/truth" / f"{bench}.truth"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=1))
    os.replace(tmp, path)


# ------------------------------------------------------------------------------ compiling

def compile_blif(bench, blif, store):
    """strash; CEC; &dc3; CEC, as structure_screen.compile_job; results cached by BLIF hash."""
    key = sha(blif.encode())[:16]
    meta = store / bench / f"{key}.json"
    if meta.exists():
        return json.loads(meta.read_text())
    t0 = time.time()
    out = {"key": key}
    with tempfile.TemporaryDirectory() as td:
        shutil.copyfile(truth_path(bench), os.path.join(td, "spec.truth"))
        Path(td, "in.blif").write_text(blif)
        legacy.abc("read_blif in.blif; strash; &get; &w raw.aig", td)
        versions = [("raw", "raw.aig")]
        if os.path.exists(os.path.join(td, "raw.aig")):
            L, A, cec = legacy.verified(td, "raw.aig")
        else:
            L, A, cec = "", "", "FAIL"
        out["raw"] = {"L": L, "A": A, "cec": cec}
        if cec == "ok":
            legacy.abc("&r raw.aig; &dc3; &w dc3.aig", td)
            if os.path.exists(os.path.join(td, "dc3.aig")):
                dL, dA, dcec = legacy.verified(td, "dc3.aig")
            else:
                dL, dA, dcec = "", "", "FAIL"
            out["dc3"] = {"L": dL, "A": dA, "cec": dcec}
            versions.append(("dc3", "dc3.aig"))
        else:
            out["dc3"] = {"L": "", "A": "", "cec": "skip"}
        for name, file in versions:
            if out[name]["cec"] == "ok":
                dst = store / bench / f"{key}_{name}.aig"
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(os.path.join(td, file), dst)
                out[name]["path"] = str(dst)
                out[name]["hash"] = lib.aig_hash(str(dst))
    out["seconds"] = round(time.time() - t0, 2)
    atomic_json(meta, out)
    return out


# ------------------------------------------------------------------------------ inputs

def original_inputs(bench, store):
    """(source, [paths]) of the original inputs I."""
    try:
        local = sorted(Path(lib.roots_dir(bench)).glob("*.aig"))
    except OSError:
        local = []
    if local:
        return "local roots", local
    if bench in CATEGORY:
        return "team pareto", sorted((ROOT / "out" / CATEGORY[bench] / bench / "pareto").glob("*.aig"))
    folder = store / "proxy_inputs" / bench
    if not folder.exists():
        tmpdir = folder.with_name(folder.name + f".{os.getpid()}.tmp")
        tmpdir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as td:
            shutil.copyfile(truth_path(bench), os.path.join(td, "spec.truth"))
            for c, cs in PROXY.items():
                legacy.abc(f"read_truth -xf spec.truth; {cs}; &get; &w {c}.aig", td, timeout=PROXY_SECONDS)
                if not Path(td, f"{c}.aig").exists():
                    continue
                for p, ps in POST.items():
                    legacy.abc(f"&r {c}.aig; &put; {ps}; &get; &w {c}_{p}.aig", td, timeout=PROXY_SECONDS)
                    src = Path(td, f"{c}_{p}.aig")
                    if src.exists():
                        shutil.copyfile(src, tmpdir / src.name)
        if not folder.exists():
            os.replace(tmpdir, folder)
        else:
            shutil.rmtree(tmpdir, ignore_errors=True)
    return "proxy (ABC recipes)", sorted(folder.glob("*.aig"))


def measure_inputs(bench, store):
    meta = store / "inputs" / f"{bench}.json"
    if meta.exists():
        return json.loads(meta.read_text())
    t0 = time.time()
    source, paths = original_inputs(bench, store)
    rows = []
    with tempfile.TemporaryDirectory() as td:
        shutil.copyfile(truth_path(bench), os.path.join(td, "spec.truth"))
        for p in paths:
            local = os.path.join(td, "in.aig")
            shutil.copyfile(p, local)
            L, A, cec = legacy.verified(td, "in.aig")
            rows.append({"path": str(p), "L": L, "A": A, "cec": cec, "hash": lib.aig_hash(str(p))})
    data = {"bench": bench, "source": source, "truth_sha256": sha(truth_path(bench).read_bytes()),
            "inputs": rows, "seconds": round(time.time() - t0, 2)}
    atomic_json(meta, data)
    return data


# ------------------------------------------------------------------------------ one task

def methods_of(config):
    return frozenset() if config == "off" else screen_solver.parse_methods(config.replace("+", ","))


def bench_tasks(bench, configs, store, seconds, options=None):
    """All configurations of one circuit in one process (they share compiled AIGs)."""
    measure_inputs(bench, store)
    return [task(bench, c, store, seconds, options) for c in configs]


def task(bench, config, store, seconds, options=None):
    """Build and compile one screen configuration of one circuit; the result is stored as JSON."""
    meta = store / "runs" / f"{bench}__{config}.json"
    if meta.exists():
        return json.loads(meta.read_text())
    measure_inputs(bench, store)
    t0 = time.time()
    if config == "off":
        cands = legacy.candidates(bench)
        info = {}
    else:
        cands, info = legacy.extended_candidates(bench, methods_of(config), seconds, **(options or {}))
    built = time.time() - t0
    rows = []
    t1 = time.time()
    for kind, cfg, gates, depth, blif in cands:
        res = compile_blif(bench, blif, store / "compiled")
        rows.append({"kind": kind, "config": cfg, "gates": gates, "depth": depth, **res})
    data = {"bench": bench, "config": config, "build_seconds": round(built, 2),
            "compile_seconds": round(time.time() - t1, 2), "candidates": rows, "info": info}
    atomic_json(meta, data)
    return data


# ------------------------------------------------------------------------------ metrics

def versions(run):
    """(L, A, path, hash, kind, config, version) of every version that passed CEC."""
    out = []
    for c in run["candidates"]:
        for v in ("raw", "dc3"):
            r = c.get(v, {})
            if r.get("cec") == "ok":
                out.append((int(r["L"]), int(r["A"]), r["path"], r["hash"], c["kind"], c["config"], v))
    return out


def pareto(points):
    best = []
    for p in sorted(points, key=lambda p: (p[0], p[1])):
        if not best or p[1] < best[-1][1]:
            best.append(p)
    return best


def admitted(inputs, cand):
    """run_flow.structural_starts: not the same AIG as an earlier start, not dominated by I."""
    seen = {x[3] for x in inputs}
    out = []
    for c in cand:
        if c[3] in seen or any(l <= c[0] and a <= c[1] for l, a, *_ in inputs):
            continue
        seen.add(c[3])
        out.append(c)
    return out


def evaluate(bench, config, store):
    inp = json.loads((store / "inputs" / f"{bench}.json").read_text())
    I = [(int(r["L"]), int(r["A"]), r["path"], r["hash"], "input", "", "") for r in inp["inputs"] if r["cec"] == "ok"]
    off = json.loads((store / "runs" / f"{bench}__off.json").read_text())
    runs = [off] if config == "off" else [off, json.loads((store / "runs" / f"{bench}__{config}.json").read_text())]
    cand = [v for r in runs for v in versions(r)]
    S = admitted(I, cand)
    L0 = min(p[0] for p in I)
    A0 = min(p[1] for p in I if p[0] == L0)
    qI = lib.quality([p[:2] for p in I], L0, A0)
    q_out = lib.quality([p[:2] for p in I + S], L0, A0)
    q_arc = lib.quality([p[:2] for p in I + [s for s in S if s[0] >= L0]], L0, A0)
    front = pareto(I + S)
    allp = I + S
    minp = min(allp, key=lambda p: (p[1], p[0]))
    at_l0 = min(p[1] for p in allp if p[0] <= L0)
    v3 = runs[-1] if config != "off" else {"candidates": [], "info": {}}
    per = {}
    v3cand = versions(v3)
    v3hashes = {c[3] for c in v3cand}
    for c in v3["candidates"]:
        m = c["kind"].replace("v3_", "")
        d = per.setdefault(m, {"emitted": 0, "cec_ok": 0, "added": 0, "front": 0})
        d["emitted"] += 1
        d["cec_ok"] += sum(c.get(v, {}).get("cec") == "ok" for v in ("raw", "dc3"))
    for s in S:
        if s[4].startswith("v3_") and s[3] in v3hashes:
            per[s[4][3:]]["added"] += 1
    for p in front:
        if p[4].startswith("v3_"):
            per[p[4][3:]]["front"] += 1
    # attribution by every method a candidate used anywhere in its construction ("used=...")
    for c in v3["candidates"]:
        used = c["config"].rsplit("used=", 1)[-1].split("+") if "used=" in c["config"] else []
        oks = sum(c.get(v, {}).get("cec") == "ok" for v in ("raw", "dc3"))
        hashes = {c.get(v, {}).get("hash") for v in ("raw", "dc3")}
        for m in used:
            d = per.setdefault("used:" + m, {"emitted": 0, "cec_ok": 0, "added": 0, "front": 0})
            d["emitted"] += 1
            d["cec_ok"] += oks
            d["added"] += sum(1 for s in S if s[3] in hashes and s[4].startswith("v3_"))
            d["front"] += sum(1 for p in front if p[3] in hashes and p[4].startswith("v3_"))
    info = v3.get("info", {})
    return {
        "bench": bench, "set": role(bench), "inputs": inp["source"], "config": config,
        "L0": L0, "A0": A0, "Q_I": round(qI, 6),
        "dQ_output": round(q_out - qI, 6), "dQ_archive": round(q_arc - qI, 6),
        "candidates": sum(len(r["candidates"]) for r in runs),
        "cec_ok": len(cand), "added": len(S), "added_v3": sum(1 for s in S if s[4].startswith("v3_")),
        "front_points": sum(1 for p in front if p[4] != "input"),
        "front_v3": sum(1 for p in front if p[4].startswith("v3_")),
        "shallower": sum(1 for s in S if s[0] < L0),
        "minA": minp[1], "minA_L": minp[0], "minA_source": minp[4], "bestA_at_L0": at_l0,
        "screen_seconds": round(sum(r["build_seconds"] for r in runs), 2),
        "compile_seconds": round(sum(r["compile_seconds"] for r in runs), 2),
        "solver_states": info.get("states", ""), "per_method": per,
        "stats": info.get("stats", {}),
    }


FIELDS = ["bench", "set", "inputs", "config", "L0", "A0", "Q_I", "dQ_output", "dQ_archive", "candidates",
          "cec_ok", "added", "added_v3", "front_points", "front_v3", "shallower", "minA", "minA_L",
          "minA_source", "bestA_at_L0", "screen_seconds", "compile_seconds", "solver_states"]


def report(rows, out, configs):
    with open(out / "summary.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    mrows = []
    for r in rows:
        methods = set(r["per_method"]) | set(r["stats"])
        for m in sorted(methods):
            st = r["stats"].get(m, {})
            pm = r["per_method"].get(m, {})
            mrows.append({"bench": r["bench"], "config": r["config"], "method": m, "hit": st.get("hit", ""),
                          "built": st.get("built", ""), "emitted": pm.get("emitted", 0),
                          "cec_ok": pm.get("cec_ok", 0), "added": pm.get("added", 0), "front": pm.get("front", 0)})
    with open(out / "methods.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["bench", "config", "method", "hit", "built", "emitted", "cec_ok",
                                           "added", "front"])
        w.writeheader()
        w.writerows(mrows)
    base = {r["bench"]: r for r in rows if r["config"] == "off"}
    lines = ["| config | circuits | better | same | worse | sum dQx1e3 (output) | net vs off x1e3 | "
             "weighted AND reduction | min-AND reduction (mean) | screen s (mean) |", "|" + "---|" * 10]
    for c in configs:
        rs = [r for r in rows if r["config"] == c]
        if not rs:
            continue
        net = [r["dQ_output"] - base[r["bench"]]["dQ_output"] for r in rs if r["bench"] in base]
        better = sum(x > 1e-9 for x in net)
        worse = sum(x < -1e-9 for x in net)
        red = [100 * (1 - r["minA"] / base[r["bench"]]["minA"]) for r in rs if r["bench"] in base]
        wred = [100 * (1 - math.exp(-x)) for x in net]
        lines.append(f"| {c} | {len(rs)} | {better} | {len(net) - better - worse} | {worse} | "
                     f"{1e3 * sum(r['dQ_output'] for r in rs):.1f} | {1e3 * sum(net):+.1f} | "
                     f"{sum(wred) / max(len(wred), 1):+.2f}% | {sum(red) / max(len(red), 1):+.2f}% | "
                     f"{sum(r['screen_seconds'] for r in rs) / len(rs):.1f} |")
    (out / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--bench", nargs="+", required=True)
    ap.add_argument("--configs", nargs="+", default=["off", "all"])
    ap.add_argument("--seconds", type=float, default=60.0, help="screen v3 time limit per circuit")
    ap.add_argument("--max-depth", type=int, help="screen v3 split/ACD/correction levels (default 2)")
    ap.add_argument("--vars-per-level", type=int, help="screen v3 split variables per state (default 2)")
    ap.add_argument("-j", type=int, default=4)
    ap.add_argument("--report-only", action="store_true")
    args = ap.parse_args()
    if "off" not in args.configs:
        args.configs.insert(0, "off")
    for c in args.configs:
        methods_of(c)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    options = {k: v for k, v in (("max_depth", args.max_depth), ("vars_per_level", args.vars_per_level))
               if v is not None}
    abc_bin = Path(lib.ABC)
    (out / "run.json").write_text(json.dumps({
        "bench": args.bench, "configs": args.configs, "seconds": args.seconds, "options": options, "jobs": args.j,
        "abc": str(abc_bin), "abc_sha256": sha(abc_bin.read_bytes()) if abc_bin.is_file() else "",
        "python": sys.version, "platform": platform.platform(), "seed": "none (deterministic up to the time limit)",
        "command": " ".join(sys.argv)}, indent=2) + "\n")
    if not args.report_only:
        # fork: Python 3.14's default forkserver fails on WSL1
        with ProcessPoolExecutor(args.j, mp_context=multiprocessing.get_context("fork")) as ex:
            jobs = {ex.submit(bench_tasks, b, args.configs, out, args.seconds, options): b for b in args.bench}
            for f in as_completed(jobs):
                for r in f.result():
                    print(f"{r['bench']} {r['config']}: {len(r['candidates'])} candidates, build "
                          f"{r['build_seconds']} s, compile {r['compile_seconds']} s", flush=True)
    rows = [evaluate(b, c, out) for b in args.bench for c in args.configs
            if (out / "runs" / f"{b}__{c}.json").exists()]
    (out / "evaluation.json").write_text(json.dumps(rows, indent=1))
    report(rows, out, args.configs)


if __name__ == "__main__":
    main()
