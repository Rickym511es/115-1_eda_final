# Area optimization

**This is v10, the earlier curve.py flow, kept for reference (2026-12-18).** The current area
flow (structure screen + kNN-scheduled Area search) is one level up: see the
[area README](../README.md). Paths below are relative to the repository root.

This folder holds the area part of the project: given the AIGs the teammates produce for a
benchmark (a delay/area curve), make them smaller (fewer AND nodes) without changing their
function. Only ABC and its built-in commands are used; the scripts decide which commands
to run, on which AIG, for how long, and which results to keep.

Only the current strategy is kept here. The earlier versions (single-AIG strategies, the
operator benchmark, curve versions 1-3, the structure experiments), their results and why
they were replaced are written up in [HISTORY.md](HISTORY.md) (in Chinese).

## Layout

```
area/
  README.md          this file
  HISTORY.md         development history: earlier versions, results, why they were replaced
  common.py          shared helpers: run ABC, read sizes, check equivalence, write CSV
  curve.py           the strategy: improve a whole delay/area curve (version 10)
  tools/
    make_curve.py    a stand-in input curve for one benchmark (until the teammates' AIGs arrive)
    plot_curve.py    charts of one curve.py run
    run_batch.py     curve.py on several benchmarks, a few at a time
    analyze_batch.py contest scores, tables and charts of a batch
    animate_run.py   process chart and step-by-step animation of a batch
    animate_run.html the page template of the animation
  charts/
    ex204_curve.png      current result on ex204: input, result and best-known curves
    ex204_progress.png   the same run over time: actions, time and savings per action kind
    team*/               the batches on the teammates' AIGs, one folder per version
                         (overview, scores, gains; compare: against the previous version)
    gh_v7/ ... gh_v10/   versions 7 to 10 on the GitHub inputs: out/*/pareto and
                         delay_output_aig/ together (compare: against the previous version;
                         process.png and process.html: what every worker did, step by step)
    gh_old_v9/ ... gh_old_v11/   the earlier branch from version 8 (HISTORY.md 5.9-5.11)
    history/             the figures of HISTORY.md
  docs/              PDFs for our own reading (not in git)
  data/              everything the scripts generate (not in git)
    curves/<bench>/input/   the input curve
    curves/<bench>/run*/    curve.py results: front/, nodes.csv, actions.csv, charts
```

## The strategy (`curve.py`)

- **Press.** Every point of the curve is pressed down with the level-preserving SAT-based
  commands `&rrr2`, `&rrr2 -Y 1`, `&rrr2 -X 2` and `&eslim3` (`&transduction -l` as well
  on AIGs of at most 500 ANDs). These were the only commands that kept saving area in the
  operator benchmark.
- **Curve value (version 5).** An action is worth how much it lowers the curve value
  `phi = mean over levels L of log a(L)`, where `a(L)` is the smallest AIG within `L`
  levels and `L` runs from the shallowest point to 2x the deepest input (`--depth-span`).
  This is the log form of the contest score, without needing the best-known table: a point
  that covers many levels is worth more, and a lineage behind the curve is worth something
  only if it may get below it.
- **Every point pressed once (version 6).** Before the curve value decides, each point
  of the working curve gets one press. Version 5 skipped the shallow end entirely: a
  shallow point is the smallest AIG of one level only, while the smallest point covers
  dozens, so its value was always lower (ex200 5512/14 and ex281 2498/14 never got pressed).
- **No double work (version 7).** A lineage within 1 % of a point that is no deeper is
  a twin of it and only keeps the small `FLOOR` chance (on ex297 such lineages took 29 of
  53 minutes of pressing in version 5); two `&rrr2` variants never run on the same AIG at
  the same time.
- **Pull left, then press (version 8).** A point of the output curve is remapped to
  fewer levels (`&dch; &if -g`, or `&sopb`) and pressed once (`&rrr2 -Y 1`) to win back
  the area the remapping added. The result is predicted from the level and AND ratios
  seen so far on the benchmark and valued by the curve value like any other action, so
  the scheduler pulls the small deep points that have a wide, high step to their left.
  Each op runs once per point; a result the curve does not dominate becomes a new point,
  a dominated one is deleted.
- **Pulls predicted in two steps (version 10).** A pull either removes a level or it does
  not, and one that keeps its depth also keeps its AND count (126 of 300 pulls in versions 8
  and 9; on ex297 they took about a quarter of the worker time). The model first draws
  whether a pull removes a level, with the share seen for that op on this benchmark (prior:
  the pulls of versions 8 and 9, weight 2); a draw that keeps the depth is worth nothing.
  Only then are the level and AND ratios drawn, from the pulls that removed a level.
- **Deeper results within the counted levels (version 9).** A result of an extension, a
  ladder step, a try or a pull that the working curve does not dominate is accepted if it
  lies within the levels the curve value counts (`L <= L_max`): it joins the curve and gets
  pressed. Deeper than `L_max` it stays in the output curve as a trial point (with the small
  `FLOOR` chance); a dominated result is dropped. The depth teammate and the pull press
  levels back, so a trade of levels for area is worth taking within that range. Up to
  version 8 a deeper result had to lie below a tangent at the smallest point, relaxed by a
  price per level measured with `&sopb`; on ex252, ex281 and ex297 that price was off and
  every deep result became a trial point, although pulls brought such points back.
- **Thompson sampling.** Each step draws a gain for every candidate action from a Gaussian
  gain model (prior from measurements, shrinkage weight 2, decay 0.5 per repeat), turns it
  into the drop of the curve value its result would cause, and runs the best drop per
  second.
- **Ladder.** `--ladder-workers` (default 2 of 8) are reserved for moves to the right.
  They work, in turn, on depth caps +25 %, +50 %, +100 % of the smallest point (from the
  smallest AIG within the cap: `&rrr2 -M m -Y 1`, then `&eslim3`) and on a free step (from
  the smallest AIG met: `&rrr2 -M -1 -Y 1`, then `&eslim3 -D 0`), each run with a new seed.
  The free step is a lottery: its median saving is under 1 %, but a few runs saved 10-58 %
  (ex252 in version 8: 308/24 -> 163/35). When no step can run, the ladder's worker takes
  the scheduler's picks until one can (version 10).
- **Output.** The Pareto front of every AIG met, so the depth teammate also gets the small
  deep ones.

The full model with its parameters is in the docstring of `curve.py` and in
`docs/strategy.pdf` (built from `docs/strategy.tex` with pdflatex).

## Result of version 4 (ex204, 40 min, 8 workers; ANDs/levels)

| | points |
|---|---|
| input (16 AIGs, 7 build methods) | 4011/14, 3977/15, 1851/16, 1745/22, 1666/23 |
| **result** | 2666/14, **1280/15**, 1196/19, 1191/20, 1169/24, 1157/26, 1126/27, 1122/40, 1116/71 |
| best known (contest) | 1233/14, 1192/15, 904/16, 810/17, 772/19, 764/20, 636/24, 612/27, 587/29 |

Every result point passed `cec` against the truth table. At 15 levels the result is 1.07x
the best known; the smallest area stays near 1100 while the best known reaches 587/29.
HISTORY.md, sections 3 to 5, explains why this gap is structural.

## Running

ABC runs inside WSL (Ubuntu); run the Python scripts there, from the repository root:

```bash
python3 area/v10/tools/make_curve.py --from-truth ex204
python3 area/v10/curve.py area/v10/data/curves/ex204/input --budget 2400 -j 8 --out area/v10/data/curves/ex204/run_v4
```

On the teammates' AIGs (`out/<size>/<bench>/pareto` on main), several at once:

```bash
python3 area/v10/tools/run_batch.py out/small/ex212/pareto out/medium/ex281/pareto --name team --budget 1200 --jobs 3
```

The area part reads both teammates' outputs on GitHub main as its input curve: the initial
AIGs (`out/<size>/<bench>/pareto`) and the depth teammate's results (`delay_output_aig/`),
copied into one folder per benchmark. The delay module itself is not run or changed here.

The chart scripts need matplotlib, which is installed for the Windows Python only:

```bash
python area/v10/tools/plot_curve.py area/v10/data/curves/ex204/run_v4
python area/v10/tools/analyze_batch.py --name team
python area/v10/tools/animate_run.py --name gh_v9 --baseline gh_v8
```

`animate_run.py` writes `process.html`, a page to open in a browser: pick a benchmark, play
or step through the run, and see which point every worker picked (and why), where each
result went, and which results were dropped.

Every result is checked against the benchmark's truth table with
`read_truth -xf exNNN.truth; cec -n file.aig`, and the outcome is written to `nodes.csv`.
