"""Action library and shared helpers of the staged experiments (docs/strategy_check.pdf, Sec. 3).

An action is a reproducible ABC script with a family, a time limit and a seed policy. The
library is frozen after the command screening (stage S0); probes (tools/probe_actions.py) and
the online scheduler (online.py) use the same definitions, so a measured outcome and an
online run of the same action are the same experiment.

Direction rules (area_strategy.pdf, Sec. 2): a result must have fewer ANDs than its parent.
Same depth is legal for every action; deeper is legal only for a ladder action within its cap
(no cap for a free ladder); shallower results are logged as "shallower" and, by the strategy's
rule, not archived (strategy_check.pdf, item 1 measures what keeping them would add).
"""
import hashlib
import math
import os
import re
import subprocess
import tempfile
import time

ANSI = re.compile(r"\x1b\[[0-9;]*m")
# The strategy's contract: upstream ABC ff1075f9 (docs/strategy_check.pdf, Sec. 5); override with $ABC.
ABC = os.environ.get("ABC", "/opt/abc-ff1075f9/abc")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, "area/data/pipeline")          # local: roots of the 85 circuits
POOL = os.path.join(REPO, "area/pool")                   # committed: split and kNN pool


def split_rows():
    """bench -> row of pool/split.csv (set: train / validation / test; stage: the order
    in which training circuits are used), docs/strategy_check.pdf Sec. 5."""
    import csv
    with open(os.path.join(POOL, "split.csv"), newline="") as stream:
        return {r["bench"]: r for r in csv.DictReader(stream)}


def split():
    """bench -> train / validation / test."""
    return {b: r["set"] for b, r in split_rows().items()}


def bench_set(name, stages=("subset1",)):
    """Circuits of one role: "test", "validation", or "train" restricted to the given stages."""
    return sorted(b for b, r in split_rows().items()
                  if r["set"] == name and (name != "train" or r["stage"] in stages))


def roots_dir(bench):
    """Use the bundled first-round starts (area/starts) for test cases, local training inputs
    otherwise."""
    test = os.path.join(REPO, "area/starts", bench)
    return test if split().get(bench) == "test" else os.path.join(PIPE, "roots", bench)


OVERHEAD = 2.0       # seconds of ABC start-up and CEC charged to every action (item 6b)
KILL_FACTOR, KILL_EXTRA = 1.5, 30


class Action:
    """One configured action. `cap` is None for press actions, a fraction of the start depth
    for a capped ladder step, or "free" for a ladder step without a cap."""

    def __init__(self, name, family, template, limit, deterministic=False, cap=None):
        self.name, self.family, self.template = name, family, template
        self.limit, self.deterministic, self.cap = limit, deterministic, cap

    def depth_cap(self, levels):
        if self.family != "ladder" or self.cap == "free":
            return None
        return levels + max(1, round(levels * self.cap))

    def script(self, levels, seed, prefix=""):
        growth = 0
        cap = self.depth_cap(levels)
        if cap is not None:
            growth = max(1, int(100 * (cap / levels - 1)))   # &rrr2 -M is in percent
        half = max(10, self.limit // 2)
        return self.template.format(t=self.limit, half=half, seed=seed, growth=growth,
                                    prefix=prefix)

    def seeds(self, count, offset=0):
        """Seeds tried per start, in order; offset shifts them for replicate runs."""
        return [1] if self.deterministic else list(range(1 + offset, count + 1 + offset))


# The library frozen after the corrected S0 (strategy_check.pdf, Sec. 5, "P and S0 results"):
# forward selection to 98% of the value on root starts and on pilot-front starts, united, gives
# five press actions and four free ladder steps; the strategy's four ladder steps are capped
# &rrr2 -M runs finished by the best depth-keeping mode of S0 (&eslim2 -D 1; ABC ff1075f9 has
# no &eslim3), the free one by the best free mode (&eslim2 -D 2). {t}: time limit, {half}: half
# of it for two-stage ladder steps, {seed}: seed, {growth}: allowed depth growth in percent.
LIBRARY = {}


def define(name, family, template, limit, deterministic=False, cap=None):
    LIBRARY[name] = Action(name, family, template, limit, deterministic, cap)


# Only dc3 and resyn3rs take no seed; S2 measures the seed noise of the others.
define("dc3", "press", "&dc3", 10, deterministic=True)
define("resyn3rs", "press", "&resyn3rs", 10, deterministic=True)
define("rrr2 -Y1", "press", "&rrr2 -Y 1 -R {seed} -T {t}", 60)
define("eslim2 -D1", "press", "&eslim2 -D 1 -T {t} -N {seed} -V 0", 60)
define("eslim2 -D1 -v", "press", "&eslim2 -D 1 -v -T {t} -N {seed} -V 0", 60)
define("ladder+25%", "ladder",
       "&rrr2 -M {growth} -Y 1 -R {seed} -T {half}; &eslim2 -D 1 -T {half} -N {seed} -V 0", 120,
       cap=0.25)
define("ladder+50%", "ladder",
       "&rrr2 -M {growth} -Y 1 -R {seed} -T {half}; &eslim2 -D 1 -T {half} -N {seed} -V 0", 120,
       cap=0.50)
define("ladder+100%", "ladder",
       "&rrr2 -M {growth} -Y 1 -R {seed} -T {half}; &eslim2 -D 1 -T {half} -N {seed} -V 0", 120,
       cap=1.00)
define("ladder free", "ladder",
       "&rrr2 -M -1 -Y 1 -R {seed} -T {half}; &eslim2 -D 2 -T {half} -N {seed} -V 0", 120,
       cap="free")
define("deepsyn", "ladder", "&deepsyn -T {t} -S {seed}", 60, cap="free")
define("eslim2 -D2", "ladder", "&eslim2 -D 2 -T {t} -N {seed} -V 0", 60, cap="free")
define("eslim2 -D0", "ladder", "&eslim2 -D 0 -T {t} -N {seed} -V 0", 60, cap="free")
define("transtoch2", "ladder", "&transtoch2 -T {t} -R {seed} -o -V 0", 60, cap="free")


def stats_from_output(text):
    """(levels, ands, inputs, outputs) from the last `&ps` line of an ABC log, or None."""
    last = None
    for line in ANSI.sub("", text).splitlines():
        a = re.search(r"and\s*=\s*(\d+)", line)
        l = re.search(r"lev\s*=\s*(\d+)", line)
        io = re.search(r"i/o\s*=\s*(\d+)\s*/\s*(\d+)", line)
        if a and l:
            last = (int(l.group(1)), int(a.group(1)),
                    int(io.group(1)) if io else 0, int(io.group(2)) if io else 0)
    return last


def aig_stats(path):
    out = subprocess.run([ABC, "-q", f"&r {path}; &ps"], capture_output=True, text=True,
                         timeout=300, cwd=tempfile.gettempdir()).stdout
    return stats_from_output(out)


def aig_hash(path):
    """Hash of an AIGER file without its symbol table and comment. ABC writes the time into
    the comment, so two writes of one AIG differ as files: the snapshot and the live screen
    root, the teammates' delay_/init_ copies, or two actions with the same result."""
    with open(path, "rb") as fh:
        data = fh.read()
    try:
        pos = data.index(b"\n") + 1
        head = data[:pos].split()
        kind, (i, l, o, a) = head[0], map(int, head[2:6])
        if kind not in (b"aig", b"aag") or any(int(x) for x in head[6:]):
            raise ValueError("not a plain combinational AIGER file")
        for _ in range(l + o + (i + a if kind == b"aag" else 0)):
            pos = data.index(b"\n", pos) + 1
        if kind == b"aig":
            for _ in range(2 * a):      # binary AND section: two delta varints per gate
                while data[pos] & 0x80:
                    pos += 1
                pos += 1
        data = data[:pos]
    except (ValueError, IndexError):
        pass                            # unexpected layout: hash the whole file
    return hashlib.sha1(data).hexdigest()[:12]


def check(truth, path, timeout=600):
    """The contest's second check form: much faster than `cec -n` on large circuits."""
    try:
        out = subprocess.run([ABC, "-q", f"read_truth -xf {truth}; st; &get; &cec -t {path}"],
                             capture_output=True, text=True, timeout=timeout,
                             cwd=tempfile.gettempdir()).stdout
    except subprocess.TimeoutExpired:
        return "timeout"
    return "ok" if "Networks are equivalent" in ANSI.sub("", out) else "FAIL"


def run_action(action, start, levels, out, seed, truth, extra=""):
    """Run `action` on the AIG `start` (with `levels` levels) and write the result to `out`.
    Returns a dict with L, A, status (ok/failed/killed), cec and seconds (ABC plus CEC)."""
    body = action.script(levels, seed, prefix=out[:-4] + "_ck")
    with tempfile.NamedTemporaryFile("w", suffix=".abc", delete=False) as fh:
        fh.write(f"&r {start}\n{body}\n{extra}&ps\n&w {out}\n")
        tmp = fh.name
    t0 = time.time()
    status, res = "ok", None
    try:
        run = subprocess.run([ABC, "-f", tmp], capture_output=True, text=True,
                             timeout=action.limit * KILL_FACTOR + KILL_EXTRA,
                             cwd=tempfile.gettempdir())
        res = stats_from_output(run.stdout + run.stderr)
        if res is None or not os.path.exists(out):
            status = "failed"
    except subprocess.TimeoutExpired:
        status = "killed"
    os.unlink(tmp)
    cec = check(truth, out) if status == "ok" else ""
    if cec and cec != "ok":
        status = "cec " + cec
    return {"L": res[0] if res and status == "ok" else "",
            "A": res[1] if res and status == "ok" else "",
            "status": status, "cec": cec, "seconds": round(time.time() - t0, 2)}


def direction(action, levels, ands, new_levels, new_ands):
    """How a result relates to its parent under the strategy's rules."""
    if new_ands >= ands:
        return "no gain"
    if new_levels == levels:
        return "same depth"
    if new_levels < levels:
        return "shallower"
    cap = action.depth_cap(levels)
    if action.family == "ladder" and (cap is None or new_levels <= cap):
        return "deeper"
    return "illegal"


LEGAL = ("same depth", "deeper")


def pareto(points):
    """Non-dominated (levels, ands) points, sorted by levels."""
    best = []
    for l, a in sorted(set(points)):
        if not best or a < best[-1][1]:
            best.append((l, a))
    return best


def quality(points, L0, A0, alpha=1.0):
    """Q(F) of area_strategy.pdf, Eq. (1): sum over depths d >= L0 of (1-r) r^(d-L0)
    log((A0+1)/(a_F(d)+1)) with h = alpha * max(1, L0). Points shallower than L0 count at L0."""
    r = 2 ** (-1 / (alpha * max(1, L0)))
    stair = pareto([(max(l, L0), a) for l, a in points])
    total = 0.0
    for i, (l, a) in enumerate(stair):
        w = r ** (l - L0) - (r ** (stair[i + 1][0] - L0) if i + 1 < len(stair) else 0.0)
        total += w * math.log((A0 + 1) / (a + 1))
    return total


def gain(points, extra, L0, A0):
    """Delta Q of adding the points `extra` to the front `points`."""
    if not extra:
        return 0.0
    return quality(list(points) + list(extra), L0, A0) - quality(points, L0, A0)


class Staircase:
    """The front's staircase, to value one extra point in O(front) (same value as `gain`)."""

    def __init__(self, points, L0, A0, alpha=1.0):
        self.L0, self.A0 = L0, A0
        self.r = 2 ** (-1 / (alpha * max(1, L0)))
        st = pareto([(max(l, L0), a) for l, a in points])
        segs = []
        if not st or st[0][0] > L0:
            segs.append((L0, st[0][0] if st else math.inf, A0))
        for i, (l, a) in enumerate(st):
            segs.append((l, st[i + 1][0] if i + 1 < len(st) else math.inf, a))
        self.segs = segs

    def gain(self, levels, ands):
        L0, r = self.L0, self.r
        lo = max(levels, L0)
        total = 0.0
        for start, end, value in self.segs:
            if end <= lo:
                continue
            if value <= ands:
                break
            s = max(start, lo)
            w = r ** (s - L0) - (0.0 if end == math.inf else r ** (end - L0))
            total += w * math.log((value + 1) / (ands + 1))
        return total
