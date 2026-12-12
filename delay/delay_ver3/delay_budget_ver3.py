#!/usr/bin/env python3
"""Delay optimization under an area budget, using the tuned recipes in pareto.csv.

For each input AIG (area A0):
  repeat up to --steps times:
     apply every recipe to the current AIG
     keep results with area <= A0 * (1 + budget); pick the lowest level (tie: smaller area)
     stop when the level no longer drops
Every budget in --budgets is run; for each one the script writes a handoff folder
(per benchmark: Pareto set of inputs + kept outputs, CEC-verified, ex2NN_LLL.aig)
and, if --vbs is given, the contest score against the published VBS.

Plots (written automatically): <report>/plots/<case>.png and <report>/plots/overview.png
  showing, per benchmark, the input Pareto curve, the curve after delay optimization
  for each budget, and the VBS.  To only (re)draw plots from an earlier run:
  python3 delay_budget.py --inputs "team_init/*.aig" --budgets 10 \
      --vbs contest/results/pareto_tables --report delay_team --plot-only

Usage (all settings come from the SETTINGS block below; flags override them):
  python3 delay_budget.py --inputs "team_init/*.aig" --recipes delay_recipes.csv \
      --vbs contest/results/pareto_tables --report delay_out

Speed controls (see SETTINGS):
  max_per_case  for big AIGs (above full_below_area ANDs) only the N shallowest input
                points of each benchmark are optimized; small AIGs are always optimized
                (skipped points still go into the output curve unchanged)
  time_limit    stop starting new optimization steps after this many minutes;
                everything found so far is still verified and written
  input_time    at most this many seconds of optimization per input point
"""
import argparse, csv, glob, os, re, shutil, subprocess, tempfile, time
from multiprocessing import Pool

HOME = os.path.expanduser("~")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
STATS = re.compile(r"and\s*=\s*(\d+)\s+lev\s*=\s*(\d+)")
NAME = re.compile(r"(ex\d+)_\d+\.aig$")
# Extra moves for --extra-moves. The 10 % budget filter is applied afterwards, so
# aggressive moves are safe to try: over-budget results are simply discarded.
EXTRA_MOVES = [
    ("x_ifgK8",   "&get; &dch; &if -g -K 8 -C 16; &put"),          # aggressive delay
    ("x_sopb",    "&get; &sopb -C 16; &dch; &if -g; &put"),
    ("x_ds_ifg",  "&get; &deepsyn -T {T} -S {S}; &dch; &if -g; &put"),   # shrink, then pull depth
    ("x_ds_ifgK8", "&get; &deepsyn -T {T} -S {S}; &dch; &if -g -K 8; &put"),
    ("x_rw_ifg",  "&get; &rewire -T {T} -S {S}; &dch; &if -g; &put"),
    ("x_dc2",     "&get; &dc2; &put"),                              # level-safe area recovery
    ("x_dch_dc2", "&get; &dch; &if -g; &dc2; &put"),
]
# =====================================================================================
# SETTINGS: edit the values here, or override any of them on the command line
# (e.g. --time-limit 60). Flag names are the same with '-' instead of '_'.
# =====================================================================================
SETTINGS = dict(
    budgets=[10],          # area limit in %, relative to each input point (several = several runs)
    steps=5,               # max greedy steps per input point
    extra_moves=True,      # also try the 7 EXTRA_MOVES (turn off with --no-extra-moves)
    extra_max_area=20000,  # skip EXTRA_MOVES on AIGs bigger than this (they are slow there)
    plateau=2,             # allowed consecutive "same level, smaller area" steps
    ls_time=3,             # seconds for &deepsyn / &rewire inside EXTRA_MOVES
    timeout=120,           # max seconds of one ABC run
    # ---- speed ----
    max_per_case=3,        # for big AIGs: optimize only the N shallowest points per benchmark (0 = all)
    full_below_area=3000,  # AIGs with at most this many ANDs are ALWAYS optimized (they are cheap,
                           # and deep-but-small points are where "shrink, then pull back" starts)
    time_limit=0,          # total minutes for the optimization phase (0 = no limit)
    input_time=0,          # max seconds of optimization per input point (0 = no limit)
    # ---- candidates ----
    keep_candidates=True,  # every AIG produced during the search (also over-budget ones and the
                           # ones not picked by the greedy step) may enter the final Pareto front
                           # if it improves it; the greedy path itself still obeys the budget
    workers=6,             # parallel ABC processes
)
# =====================================================================================
ARGS = None


def init_worker(a):
    global ARGS
    ARGS = a


def abc(cmd, timeout=None):
    try:
        return ANSI.sub("", subprocess.run([ARGS.abc, "-c", f"source {ARGS.rc}; {cmd}"],
                        capture_output=True, text=True, timeout=timeout or ARGS.timeout).stdout)
    except subprocess.TimeoutExpired:
        return ""


def stats(text):
    m = STATS.findall(text)
    return (int(m[-1][1]), int(m[-1][0])) if m else None


def run_recipe(job, timeout=None):
    src, rid, cmd, dst = job
    s = stats(abc(f"read {src}; strash; {cmd}; print_stats; write {dst}", timeout))
    return (rid, s, dst) if s and os.path.exists(dst) else None


def time_left(input_start):
    """Seconds this input may still use (None = unlimited)."""
    left = []
    if ARGS.deadline:
        left.append(ARGS.deadline - time.time())
    if ARGS.input_time:
        left.append(input_start + ARGS.input_time - time.time())
    return min(left) if left else None


def descend(job):
    """Greedy descent of one input under one budget. Returns list of kept steps."""
    src, L0, A0, budget, recipes, work = job
    limit = A0 * (1 + budget / 100.0)
    # extra moves (deepsyn / rewire ...) are slow on huge AIGs: skip them above a size limit
    use_extra = ARGS.extra_moves and A0 <= ARGS.extra_max_area
    moves = list(recipes) + (EXTRA_MOVES if use_extra else [])
    cur, curL, curA, chain, steps = src, L0, A0, [], []
    cands = []                                 # every valid AIG seen (for the final Pareto front)
    flat = 0                                   # consecutive same-level (area-only) steps
    start, cut = time.time(), False
    for step in range(ARGS.steps):
        best = None
        for rid, cmd in moves:
            left = time_left(start)
            if left is not None and left < 2:
                cut = True                     # out of time: keep what we have
                break
            cmd = cmd.format(T=ARGS.ls_time, S=(step * 13 + 7) % 100 + 1)
            dst = os.path.join(work, f"{os.path.basename(src)[:-4]}_b{budget}_s{step}_{rid}.aig")
            to = ARGS.timeout if left is None else max(2, min(ARGS.timeout, int(left)))
            r = run_recipe((cur, rid, cmd, dst), to)
            if r and ARGS.keep_candidates:
                cands.append((r[1][0], r[1][1], r[2], ">".join(chain + [rid])))
            if r and r[1][1] <= limit and (best is None or r[1] < best[1]):
                best = r
        if best is None:
            break
        if best[1][0] < curL:
            flat = 0                           # level dropped: always accept
        elif (best[1][0] == curL and best[1][1] < curA * 0.995 and flat < ARGS.plateau):
            flat += 1                          # same level, smaller area: frees budget
        else:
            break
        cur, (curL, curA) = best[2], best[1]
        chain.append(best[0])
        steps.append((curL, curA, cur, ">".join(chain)))
        if cut:
            break
    return src, L0, A0, budget, steps, round(time.time() - start, 1), cut, cands


def cec_ok(case, aig):
    tt = os.path.join(ARGS.truth, f"{case}.truth")
    out = subprocess.run([ARGS.abc, "-c", f"read_truth -xf {tt}; st; &get; &cec -t {aig}"],
                         capture_output=True, text=True, timeout=600).stdout
    return "Networks are equivalent" in out


def pareto(points):
    best = {}
    for p in points:
        if p[0] not in best or p[1] < best[p[0]][1]:
            best[p[0]] = p
    out, m = [], float("inf")
    for lv in sorted(best):
        if best[lv][1] < m:
            out.append(best[lv]); m = best[lv][1]
    return out


def load_vbs(path):
    v = {}
    for line in open(path):
        f = line.split()
        if f and f[0].isdigit():
            v[int(f[0])] = int(f[-1])
    return v


def score(points, vbs):
    s = []
    for L, b in vbs.items():
        c = [a for lv, a, *_ in points if lv <= L]
        s.append(min(100, 100 * b // min(c)) if c else 0)
    return sum(s) / len(s)


def make_plots(cases, input_fronts, fronts, outdir):
    """input_fronts[case] = [(L, A)], fronts[budget][case] = [(L, A)]."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("(matplotlib not installed: sudo apt install python3-matplotlib)")
        return
    os.makedirs(outdir, exist_ok=True)
    colors = ["tab:red", "tab:green", "tab:purple", "tab:orange", "tab:brown", "tab:pink"]

    def draw(ax, c, small=False):
        if ARGS.vbs:
            v = load_vbs(os.path.join(ARGS.vbs, f"{c}.txt"))
            ax.step(list(v.values()), list(v), where="post", color="black", lw=1.2, label="VBS")
        f = input_fronts.get(c, [])
        ax.plot([a for _, a in f], [l for l, _ in f], "o--", color="tab:blue", ms=3 if small else 5,
                label="input")
        for i, (b, fr) in enumerate(fronts.items()):
            g = fr.get(c, [])
            ax.plot([a for _, a in g], [l for l, _ in g], "o-", color=colors[i % len(colors)],
                    ms=3 if small else 5, label=f"after delay ({b:g}%)")
        ax.set_title(c, fontsize=9 if small else 12)
        ax.grid(alpha=0.3)
        if not small:
            ax.set_xlabel("Area (AND nodes)")
            ax.set_ylabel("Delay (levels)")
            ax.legend(fontsize=8)

    for c in cases:
        fig, ax = plt.subplots(figsize=(6.5, 4.5))
        draw(ax, c)
        fig.tight_layout()
        fig.savefig(os.path.join(outdir, f"{c}.png"), dpi=120)
        plt.close(fig)
    n = len(cases)
    cols = min(4, n)
    rows = (n + cols - 1) // cols
    fig, axes = plt.subplots(rows, cols, figsize=(4 * cols, 3.2 * rows), squeeze=False)
    for k, c in enumerate(cases):
        draw(axes[k // cols][k % cols], c, small=True)
    for k in range(n, rows * cols):
        axes[k // cols][k % cols].axis("off")
    h, l = axes[0][0].get_legend_handles_labels()
    fig.legend(h, l, loc="upper center", ncol=len(l), fontsize=9)
    fig.supxlabel("Area (AND nodes)")
    fig.supylabel("Delay (levels)")
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(os.path.join(outdir, "overview.png"), dpi=110)
    plt.close(fig)
    print(f"plots: {outdir}/<case>.png and {outdir}/overview.png")


def main():
    global ARGS
    p = argparse.ArgumentParser()
    p.add_argument("--abc", default=f"{HOME}/iwls/abc/abc")
    p.add_argument("--rc", default=f"{HOME}/iwls/abc/abc.rc")
    p.add_argument("--truth", default=f"{HOME}/iwls/contest/benchmarks/truth")
    p.add_argument("--inputs", nargs="+", required=True)
    p.add_argument("--recipes", default=None, help="pareto.csv from tune_delay.py")
    S = SETTINGS
    p.add_argument("--budgets", nargs="+", type=float, default=S["budgets"],
                   help="max area increase in %% (relative to each input)")
    p.add_argument("--steps", type=int, default=S["steps"], help="max greedy steps per input")
    p.add_argument("--extra-moves", action=argparse.BooleanOptionalAction, default=S["extra_moves"],
                   help="also try aggressive delay moves and shrink-then-delay moves")
    p.add_argument("--extra-max-area", type=int, default=S["extra_max_area"],
                   help="only use --extra-moves on AIGs with at most this many AND nodes")
    p.add_argument("--plateau", type=int, default=S["plateau"],
                   help="allow up to N consecutive steps that keep the level but cut area "
                        "(frees budget for later delay steps)")
    p.add_argument("--ls-time", type=int, default=S["ls_time"], help="time limit (s) for deepsyn/rewire moves")
    p.add_argument("--vbs", default=None, help="contest results/pareto_tables, for scoring")
    p.add_argument("--workers", type=int, default=S["workers"])
    p.add_argument("--timeout", type=int, default=S["timeout"], help="max seconds of one ABC run")
    p.add_argument("--max-per-case", type=int, default=S["max_per_case"],
                   help="for AIGs above --full-below-area: optimize only the N shallowest per benchmark (0 = all)")
    p.add_argument("--full-below-area", type=int, default=S["full_below_area"],
                   help="AIGs with at most this many ANDs are always optimized")
    p.add_argument("--time-limit", type=float, default=S["time_limit"],
                   help="minutes for the optimization phase (0 = no limit)")
    p.add_argument("--input-time", type=float, default=S["input_time"],
                   help="max seconds of optimization per input point (0 = no limit)")
    p.add_argument("--keep-candidates", action=argparse.BooleanOptionalAction,
                   default=S["keep_candidates"],
                   help="let every AIG found during the search (also over-budget ones) enter the "
                        "final Pareto front if it improves it")
    p.add_argument("--report", default="budget_report")
    p.add_argument("--plot-only", action="store_true",
                   help="skip optimization; redraw plots from <report>/handoff_<budget>pct")
    p.add_argument("--recipes-optional", action="store_true", help=argparse.SUPPRESS)
    ARGS = p.parse_args()
    ARGS.deadline = None
    init_worker(ARGS)

    recipes, seen = [], set()
    for r in (csv.DictReader(open(ARGS.recipes)) if ARGS.recipes else []):
        if r["cmd"] not in seen:                       # drop duplicate recipes
            seen.add(r["cmd"]); recipes.append((f"t{r['trial']}", r["cmd"]))
    files = sorted(f for pat in ARGS.inputs for f in glob.glob(pat))
    inputs = []
    for f in files:
        s = stats(abc(f"read {f}; strash; print_stats"))
        if s:
            inputs.append((f, *s))
    cases = sorted({NAME.search(f).group(1) for f, _, _ in inputs})
    input_fronts = {c: [(L, A) for L, A, *_ in pareto([(L0, A0, f, "input") for f, L0, A0 in inputs
                                                       if NAME.search(f).group(1) == c])]
                    for c in cases}
    if ARGS.plot_only:
        fronts = {}
        for b in ARGS.budgets:
            hand = os.path.join(ARGS.report, f"handoff_{b:g}pct")
            fr = {}
            for f in sorted(glob.glob(os.path.join(hand, "ex*_*.aig"))):
                s_ = stats(abc(f"read {f}; strash; print_stats"))
                if s_:
                    fr.setdefault(NAME.search(f).group(1), []).append(s_)
            fronts[b] = {c: [(L, A) for L, A, *_ in pareto([(L, A) for L, A in v])] for c, v in fr.items()}
        if ARGS.vbs:
            print(f"{'case':<7}{'input':>8}" + "".join(f"{f'{b:g}%':>8}" for b in ARGS.budgets))
            for c in cases:
                v = load_vbs(os.path.join(ARGS.vbs, f"{c}.txt"))
                print(f"{c:<7}{score(input_fronts[c], v):>8.1f}" +
                      "".join(f"{score(fronts[b].get(c, []), v):>8.1f}" for b in ARGS.budgets))
        make_plots(cases, input_fronts, fronts, os.path.join(ARGS.report, "plots"))
        return
    if not recipes:
        p.error("--recipes is required (unless --plot-only)")
    # rank of every input inside its benchmark: 0 = shallowest (then smallest)
    rank = {}
    for c in cases:
        mine = sorted((L0, A0, f) for f, L0, A0 in inputs if NAME.search(f).group(1) == c)
        for r, (_, _, f) in enumerate(mine):
            rank[f] = r
    chosen = [x for x in inputs if not ARGS.max_per_case or rank[x[0]] < ARGS.max_per_case
              or x[2] <= ARGS.full_below_area]
    # shallow points first (they matter most); within the same rank, big AIGs first so the
    # slow ones start early and the workers finish together
    chosen.sort(key=lambda x: (rank[x[0]], -x[2]))
    print(f"{len(inputs)} inputs, {len(chosen)} optimized "
          f"(max_per_case={ARGS.max_per_case or 'all'} above {ARGS.full_below_area} ANDs), "
          f"{len(recipes)} distinct recipes, "
          f"budgets {ARGS.budgets} %, time limit "
          f"{f'{ARGS.time_limit:g} min' if ARGS.time_limit else 'none'}, "
          f"per input {f'{ARGS.input_time:g} s' if ARGS.input_time else 'none'}", flush=True)

    work = tempfile.mkdtemp(prefix="budget_")
    t0 = time.time()
    ARGS.deadline = t0 + ARGS.time_limit * 60 if ARGS.time_limit else None
    with Pool(ARGS.workers, initializer=init_worker, initargs=(ARGS,)) as pool:
        jobs = [(f, L0, A0, b, recipes, work) for f, L0, A0 in chosen for b in ARGS.budgets]
        results = pool.map(descend, jobs, chunksize=1)
    n_cut = sum(1 for r in results if r[6])
    print(f"descent done in {time.time() - t0:.0f}s"
          + (f"; {n_cut} of {len(results)} input runs were cut by the time limit" if n_cut else ""),
          flush=True)

    os.makedirs(ARGS.report, exist_ok=True)
    rows, table, fronts, n_from_cand = [], {}, {}, {}
    for b in ARGS.budgets:
        hand = os.path.join(ARGS.report, f"handoff_{b:g}pct")
        shutil.rmtree(hand, ignore_errors=True); os.makedirs(hand)
        dLs, dAs = [], []
        pts = {c: [] for c in cases}
        for f, L0, A0 in inputs:
            pts[NAME.search(f).group(1)].append((L0, A0, f, "input"))
        for src, L0, A0, bb, steps, _sec, _cut, cands in results:
            if bb != b:
                continue
            for L, A, path, chain in cands:              # discarded candidates: chain marked with '*'
                pts[NAME.search(src).group(1)].append((L, A, path, "*" + chain))
            case = NAME.search(src).group(1)
            fL, fA = (steps[-1][0], steps[-1][1]) if steps else (L0, A0)
            dLs.append(fL - L0); dAs.append(100 * (fA - A0) / A0)
            for L, A, path, chain in steps:              # every step is a candidate point
                pts[case].append((L, A, path, chain))
                rows.append({"budget_pct": b, "case": case, "source": os.path.basename(src),
                             "L0": L0, "A0": A0, "level": L, "area": A, "chain": chain})
        scores = {}
        fronts[b] = {}
        for c in cases:
            front = pareto(pts[c])
            fronts[b][c] = [(L, A) for L, A, *_ in front]
            n_from_cand[b] = n_from_cand.get(b, 0) + sum(1 for *_, ch in front if ch.startswith("*"))
            for L, A, path, chain in front:
                if chain != "input" and not cec_ok(c, path):
                    print(f"  !! CEC FAILED {c} {chain}"); continue
                shutil.copy(path, os.path.join(hand, f"{c}_{L:03d}.aig"))
            if ARGS.vbs:
                scores[c] = score(front, load_vbs(os.path.join(ARGS.vbs, f"{c}.txt")))
        table[b] = (sum(dLs) / len(dLs), sum(dAs) / len(dAs), scores)

    base = {}
    if ARGS.vbs:
        for c in cases:
            fr = pareto([(L0, A0, f, "input") for f, L0, A0 in inputs if NAME.search(f).group(1) == c])
            base[c] = score(fr, load_vbs(os.path.join(ARGS.vbs, f"{c}.txt")))
    with open(os.path.join(ARGS.report, "steps.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["budget_pct"])
        w.writeheader(); w.writerows(rows)
    with open(os.path.join(ARGS.report, "summary.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["budget_pct", "avg_dL", "avg_dA_pct"] + ([f"score_{c}" for c in cases] + ["score_avg"] if ARGS.vbs else []))
        if ARGS.vbs:
            w.writerow(["input", 0, 0] + [round(base[c], 1) for c in cases] + [round(sum(base.values()) / len(cases), 2)])
        for b, (dL, dA, sc) in table.items():
            w.writerow([b, round(dL, 3), round(dA, 2)] +
                       ([round(sc[c], 1) for c in cases] + [round(sum(sc.values()) / len(cases), 2)] if ARGS.vbs else []))

    print(f"\n{'budget':>8}{'avg dL':>9}{'avg dA%':>9}" + (f"{'score':>9}" if ARGS.vbs else ""))
    if ARGS.vbs:
        print(f"{'input':>8}{'':>9}{'':>9}{sum(base.values()) / len(cases):>9.2f}")
    for b, (dL, dA, sc) in table.items():
        print(f"{b:>7g}%{dL:>9.2f}{dA:>9.2f}" + (f"{sum(sc.values()) / len(cases):>9.2f}" if ARGS.vbs else ""))
    if ARGS.keep_candidates:
        print("points on the final front that came from extra candidates (not on a greedy path): "
              + ", ".join(f"{b:g}%: {n}" for b, n in n_from_cand.items()))
    print(f"\nhandoff folders: {ARGS.report}/handoff_<budget>pct/   tables: summary.csv, steps.csv")
    make_plots(cases, input_fronts, fronts, os.path.join(ARGS.report, "plots"))
    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
