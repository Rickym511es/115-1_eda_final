#!/usr/bin/env python3
"""Pick the useful AIGs out of a big pile of initial AIGs.

Input files can have any name as long as the basename STARTS with the benchmark
id, e.g. ex275_dsd__gdc2.aig, ex275_sopfx.aig (any folder layout).
For every benchmark the script keeps only the Pareto-optimal AIGs in
(level, area) -- the others are both deeper and bigger than some other AIG --
optionally CEC-checks them, and copies them as  <out>/ex275_LLL.aig  (contest
naming), which is what delay_budget.py / tune_delay.py / compare.py expect.

Usage:
  python3 select_inputs.py --inputs "team_repo/out/*/*/*.aig" --out team_init --workers 6
  python3 select_inputs.py --inputs "team_repo/out/*/*/*.aig" --out team_init \
      --cases ex260 ex265 ex280 ex285          # only some benchmarks
  python3 select_inputs.py --inputs "delay_team_A/handoff_10pct/*.aig" \
      "delay_team_A2/handoff_10pct/*.aig" --out delay_final \
      --vbs contest/results/pareto_tables          # also score + plot
Outputs:
  <out>/ex2NN_LLL.aig      selected AIGs
  <out>_manifest.csv       every input file with its level/area and whether it was kept
  <out>/plots/             (with --vbs) per-benchmark Pareto plots + overview.png:
                           one curve per source folder, the merged curve, and the VBS
"""
import argparse, csv, glob, os, re, shutil, subprocess, time
from multiprocessing import Pool

HOME = os.path.expanduser("~")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
STATS = re.compile(r"and\s*=\s*(\d+)\s+lev\s*=\s*(\d+)")
CASE = re.compile(r"^(ex\d+)")
ARGS = None


def init_worker(a):
    global ARGS
    ARGS = a


def stats(path):
    try:
        out = subprocess.run([ARGS.abc, "-c", f"read {path}; strash; print_stats"],
                             capture_output=True, text=True, timeout=120).stdout
    except subprocess.TimeoutExpired:
        return path, None
    m = STATS.findall(ANSI.sub("", out))
    return path, ((int(m[-1][1]), int(m[-1][0])) if m else None)


def cec(job):
    case, path = job
    tt = os.path.join(ARGS.truth, f"{case}.truth")
    try:
        out = subprocess.run([ARGS.abc, "-c", f"read_truth -xf {tt}; st; &get; &cec -t {path}"],
                             capture_output=True, text=True, timeout=600).stdout
    except subprocess.TimeoutExpired:
        out = ""
    return path, "Networks are equivalent" in out


def pareto_pts(pts):
    best = {}
    for L, A in pts:
        best[L] = min(A, best.get(L, A))
    out, m = [], float("inf")
    for L in sorted(best):
        if best[L] < m:
            out.append((L, best[L])); m = best[L]
    return out


def load_vbs(path):
    v = {}
    for line in open(path):
        f = line.split()
        if f and f[0].isdigit():
            v[int(f[0])] = int(f[-1])
    return v


def score(pts, vbs):
    s = []
    for L, b in vbs.items():
        c = [a for l, a in pts if l <= L]
        s.append(min(100, 100 * b // min(c)) if c else 0)
    return sum(s) / len(s)


def report(rows, outdir):
    """Scores per source folder and for the merged set, plus Pareto plots."""
    srcs = sorted({os.path.dirname(r["file"]) for r in rows})
    cases = sorted({r["case"] for r in rows})
    per = {s: {c: pareto_pts([(r["level"], r["area"]) for r in rows
                              if r["case"] == c and os.path.dirname(r["file"]) == s and r["level"] != ""])
               for c in cases} for s in srcs}
    merged = {c: pareto_pts([(r["level"], r["area"]) for r in rows
                             if r["case"] == c and r["selected_as"].endswith(".aig")]) for c in cases}
    vbs = {c: load_vbs(os.path.join(ARGS.vbs, f"{c}.txt")) for c in cases}
    def label(s):                              # "delay_team_A/handoff_10pct" -> "delay_team_A"
        parts = [p for p in s.split("/") if p and p != "."]
        keep = [p for p in parts if not p.startswith("handoff")] or parts
        return keep[-1] if keep else s
    short = {s: label(s) for s in srcs}
    if len(set(short.values())) < len(srcs):
        short = {s: s for s in srcs}
    print("\nScores vs VBS (a source scores 0 on benchmarks it does not contain):")
    w = max(12, max(len(short[s]) for s in srcs) + 2)
    print(f"{'case':<7}" + "".join(f"{short[s]:>{w}}" for s in srcs) + f"{'MERGED':>10}")
    tot = {s: 0 for s in srcs}; tm = 0
    for c in cases:
        line = f"{c:<7}"
        for s in srcs:
            v = score(per[s][c], vbs[c]) if per[s][c] else 0
            tot[s] += v; line += f"{v:>{w}.1f}"
        m = score(merged[c], vbs[c]); tm += m
        print(line + f"{m:>10.1f}")
    print(f"{'AVG':<7}" + "".join(f"{tot[s] / len(cases):>{w}.2f}" for s in srcs) + f"{tm / len(cases):>10.2f}")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("(matplotlib not installed: sudo apt install python3-matplotlib)")
        return
    os.makedirs(outdir, exist_ok=True)
    colors = ["tab:blue", "tab:orange", "tab:green", "tab:purple", "tab:brown", "tab:pink", "tab:olive"]

    def draw(ax, c, small):
        v = vbs[c]
        ax.step(list(v.values()), list(v), where="post", color="black", lw=1.2, label="VBS")
        for i, s in enumerate(srcs):
            f = per[s][c]
            if f:
                ax.plot([a for _, a in f], [l for l, _ in f], "o--", color=colors[i % len(colors)],
                        ms=2.5 if small else 4, lw=0.9, alpha=0.8, label=short[s])
        m = merged[c]
        ax.plot([a for _, a in m], [l for l, _ in m], "o-", color="tab:red", ms=3.5 if small else 6,
                lw=2, label="merged")
        ax.set_title(f"{c}  (score {score(m, v):.1f})", fontsize=9 if small else 12)
        ax.grid(alpha=0.3)
        if not small:
            ax.set_xlabel("Area (AND nodes)"); ax.set_ylabel("Delay (levels)"); ax.legend(fontsize=7)

    for c in cases:
        fig, ax = plt.subplots(figsize=(7, 4.8)); draw(ax, c, False)
        fig.tight_layout(); fig.savefig(os.path.join(outdir, f"{c}.png"), dpi=120); plt.close(fig)
    n = len(cases); cols = min(4, n); rws = (n + cols - 1) // cols
    fig, axes = plt.subplots(rws, cols, figsize=(4.2 * cols, 3.3 * rws), squeeze=False)
    for k, c in enumerate(cases):
        draw(axes[k // cols][k % cols], c, True)
    for k in range(n, rws * cols):
        axes[k // cols][k % cols].axis("off")
    h, l = axes[0][0].get_legend_handles_labels()
    for a in axes.flat:                                  # collect legend entries from all panels
        for hh, ll in zip(*a.get_legend_handles_labels()):
            if ll not in l:
                h.append(hh); l.append(ll)
    fig.legend(h, l, loc="upper center", ncol=min(len(l), 6), fontsize=8)
    fig.supxlabel("Area (AND nodes)"); fig.supylabel("Delay (levels)")
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(os.path.join(outdir, "overview.png"), dpi=110); plt.close(fig)
    print(f"plots: {outdir}/<case>.png and {outdir}/overview.png")


def main():
    global ARGS
    p = argparse.ArgumentParser()
    p.add_argument("--abc", default=f"{HOME}/iwls/abc/abc")
    p.add_argument("--truth", default=f"{HOME}/iwls/contest/benchmarks/truth")
    p.add_argument("--inputs", nargs="+", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--cases", nargs="*", default=None, help="only these benchmarks")
    p.add_argument("--no-cec", action="store_true", help="skip CEC of the selected AIGs")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--vbs", default=None,
                   help="contest results/pareto_tables: print scores and draw Pareto plots")
    ARGS = p.parse_args()
    init_worker(ARGS)

    files = sorted({f for pat in ARGS.inputs for f in glob.glob(pat)})
    files = [f for f in files if CASE.match(os.path.basename(f))]
    if ARGS.cases:
        want = set(ARGS.cases)
        files = [f for f in files if CASE.match(os.path.basename(f)).group(1) in want]
    print(f"{len(files)} AIG files found", flush=True)
    if not files:
        print("No matching AIG files. Check the --inputs pattern and the --cases names.")
        return

    t0 = time.time()
    with Pool(ARGS.workers, initializer=init_worker, initargs=(ARGS,)) as pool:
        st = dict(pool.imap_unordered(stats, files, chunksize=8))
        print(f"read level/area of all files in {time.time() - t0:.0f}s", flush=True)

        by_case = {}
        for f in files:
            if st.get(f):
                by_case.setdefault(CASE.match(os.path.basename(f)).group(1), []).append((*st[f], f))
        chosen = {}
        for case, pts in by_case.items():
            best = {}
            for L, A, f in pts:                       # one AIG per level: the smallest
                if L not in best or A < best[L][1]:
                    best[L] = (L, A, f)
            min_area = float("inf")
            for L in sorted(best):                    # keep only non-dominated levels
                if best[L][1] < min_area:
                    chosen[best[L][2]] = case
                    min_area = best[L][1]

        ok = {f: True for f in chosen}
        if not ARGS.no_cec:
            ok = dict(pool.map(cec, [(c, f) for f, c in chosen.items()]))

    shutil.rmtree(ARGS.out, ignore_errors=True)
    os.makedirs(ARGS.out)
    rows, bad = [], 0
    for f in files:
        s = st.get(f)
        case = CASE.match(os.path.basename(f)).group(1)
        kept = ""
        if f in chosen:
            if ok.get(f):
                kept = f"{case}_{s[0]:03d}.aig"
                shutil.copy(f, os.path.join(ARGS.out, kept))
            else:
                kept = "CEC FAILED (not copied)"
                bad += 1
        rows.append({"case": case, "file": f, "level": s[0] if s else "", "area": s[1] if s else "",
                     "selected_as": kept})
    with open(ARGS.out.rstrip("/") + "_manifest.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (r["case"], r["level"] or 0, r["area"] or 0)))

    n_sel = sum(1 for r in rows if r["selected_as"].endswith(".aig"))
    print(f"{len(by_case)} benchmarks, {len(files)} files -> {n_sel} Pareto AIGs selected "
          f"(avg {n_sel / max(1, len(by_case)):.1f} per benchmark)")
    if bad:
        print(f"!! {bad} selected AIGs FAILED CEC and were skipped -- tell the teammate")
    print(f"selected AIGs: {ARGS.out}/    full list: {ARGS.out.rstrip('/')}_manifest.csv")

    if ARGS.vbs:
        report(rows, os.path.join(ARGS.out, "plots"))


if __name__ == "__main__":
    main()
